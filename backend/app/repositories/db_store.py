"""Postgres/SQLite implementation of every repository protocol.

Foundation slice 2: business entities live owner-scoped in the
database (Neon in production). Same contract as the file store —
foreign records are invisible, empty id gets the next monotonic
legacy id, duplicates clash, remove is a soft delete (decision
#13) and a removed id is never reissued because high-water marks
are computed over soft-deleted rows too.
"""

from dataclasses import asdict, fields, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, TypeVar, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ConflictError, NotFoundError
from app.db.base import session_scope
from app.db.models import (
    ActivityRow,
    BookingRow,
    ClientRow,
    QuoteRow,
    ServiceRow,
    SettingsRow,
)
from app.db.models import _Owned as _OwnedRow
from app.domain import models
from app.domain.models import (
    ActivityEvent,
    Booking,
    Client,
    OwnerId,
    PortalSettings,
    Quote,
    RateCardService,
)
from app.repositories.base import (
    ActivityRepository,
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
    SettingsRepository,
)
from app.repositories.ids import IdHighWaterMarks, next_id

T = TypeVar("T")
RowT = TypeVar("RowT", bound=_OwnedRow)


def _to_domain[T](cls: type[T], row: Any) -> T:
    """ORM row -> frozen dataclass, coercing Decimal/enum fields."""
    kwargs: dict[str, Any] = {}
    for f in fields(cls):  # type: ignore[arg-type]
        value = getattr(row, f.name)
        text = str(f.type)
        if value is not None and "Decimal" in text:
            value = Decimal(str(value))
        elif (
            value is not None
            and isinstance(f.type, type)
            and issubclass(f.type, StrEnum)
        ):
            value = f.type(value)
        kwargs[f.name] = value
    return cls(**kwargs)


def _apply(row: Any, record: Any) -> None:
    """Copy dataclass fields onto an ORM row (enums -> values)."""
    for f in fields(record):
        value = getattr(record, f.name)
        setattr(row, f.name, value.value if isinstance(value, StrEnum) else value)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _settings_from(payload: dict[str, Any]) -> PortalSettings:
    """Stored JSON -> PortalSettings, tolerant of missing groups."""
    groups: dict[str, Any] = {}
    for f in fields(PortalSettings):
        raw = payload.get(f.name)
        cls = f.type if isinstance(f.type, type) else getattr(models, str(f.type))
        if not isinstance(raw, dict):
            groups[f.name] = cls()
            continue
        kwargs: dict[str, Any] = {}
        for gf in fields(cls):
            if gf.name not in raw:
                continue
            value = raw[gf.name]
            if value is not None and "Decimal" in str(gf.type):
                value = Decimal(str(value))
            kwargs[gf.name] = value
        groups[f.name] = cls(**kwargs)
    return PortalSettings(**groups)


class _DbCollectionRepo[T, RowT]:
    """CRUD for one aggregate table, always filtered by owner."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        aggregate: str,
        id_field: str,
        cls: type[T],
        row_cls: type[RowT],
        *,
        prepend: bool = False,
    ) -> None:
        self._factory = factory
        self._aggregate = aggregate
        self._id_field = id_field
        self._cls = cls
        self._row_cls = row_cls
        self._prepend = prepend

    def _live(self, owner_id: OwnerId) -> Any:
        row = self._row_cls
        return select(row).where(
            cast(Any, row).owner_id == str(owner_id),
            cast(Any, row).deleted_at.is_(None),
        )

    def list(self, owner_id: OwnerId) -> list[T]:
        """All of the owner's live records, file-store order."""
        seq = cast(Any, self._row_cls).insert_seq
        order = seq.desc() if self._prepend else seq.asc()
        with session_scope(self._factory) as session:
            rows = session.scalars(self._live(owner_id).order_by(order)).all()
            return [_to_domain(self._cls, r) for r in rows]

    def get(self, owner_id: OwnerId, record_id: str) -> T | None:
        """One record, or None if missing, deleted, or foreign."""
        with session_scope(self._factory) as session:
            row = session.scalar(
                self._live(owner_id).where(
                    getattr(self._row_cls, self._id_field) == record_id
                )
            )
            return _to_domain(self._cls, row) if row else None

    def add(self, owner_id: OwnerId, record: T) -> T:
        """Insert; empty id gets next monotonic id, duplicates clash."""
        with session_scope(self._factory) as session:
            row_cls = self._row_cls
            all_ids = list(
                session.scalars(
                    select(getattr(row_cls, self._id_field)).where(
                        cast(Any, row_cls).owner_id == str(owner_id)
                    )
                ).all()
            )
            record_id = getattr(record, self._id_field)
            if not record_id:
                record_id = next_id(IdHighWaterMarks(), self._aggregate, all_ids)
                record = replace(record, **{self._id_field: record_id})  # type: ignore[type-var]
            elif record_id in all_ids:
                raise ConflictError(f"{self._aggregate[:-1]} {record_id} exists")
            seq = session.scalar(
                select(func.coalesce(func.max(cast(Any, row_cls).insert_seq), 0)).where(
                    cast(Any, row_cls).owner_id == str(owner_id)
                )
            )
            row = row_cls(owner_id=str(owner_id), insert_seq=int(seq or 0) + 1)  # type: ignore[call-arg]
            _apply(row, record)
            session.add(row)
            session.flush()
            return record

    def update(self, owner_id: OwnerId, record: T) -> T:
        """Replace a live record; missing/foreign raises NotFound."""
        with session_scope(self._factory) as session:
            row = session.scalar(
                self._live(owner_id).where(
                    getattr(self._row_cls, self._id_field)
                    == getattr(record, self._id_field)
                )
            )
            if row is None:
                raise NotFoundError(
                    f"{self._aggregate[:-1]} "
                    f"{getattr(record, self._id_field)} not found"
                )
            _apply(row, record)
            session.flush()
            return record

    def remove(self, owner_id: OwnerId, record_id: str) -> bool:
        """Soft-delete if present; the id is never reissued."""
        with session_scope(self._factory) as session:
            row = session.scalar(
                self._live(owner_id).where(
                    getattr(self._row_cls, self._id_field) == record_id
                )
            )
            if row is None:
                return False
            row.deleted_at = datetime.now(UTC)
            session.flush()
            return True


class _DbSettingsRepo:
    """SettingsRepository over the settings table (JSON payload)."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def get(self, owner_id: OwnerId) -> PortalSettings:
        """Owner's settings, defaults when none stored yet."""
        with session_scope(self._factory) as session:
            row = session.get(SettingsRow, str(owner_id))
            if row is None or row.deleted_at is not None:
                return PortalSettings()
            return _settings_from(row.payload or {})

    def update(self, owner_id: OwnerId, settings: PortalSettings) -> PortalSettings:
        """Replace and persist the owner's settings."""
        with session_scope(self._factory) as session:
            row = session.get(SettingsRow, str(owner_id))
            payload = _jsonable(asdict(settings))
            if row is None:
                session.add(SettingsRow(owner_id=str(owner_id), payload=payload))
            else:
                row.payload = payload
                row.deleted_at = None
            session.flush()
            return settings


class _DbActivityRepo:
    """ActivityRepository over activity_events, newest first."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def list(self, owner_id: OwnerId, limit: int = 12) -> list[ActivityEvent]:
        """Most recent events first (Node activity limit is 12)."""
        with session_scope(self._factory) as session:
            rows = session.scalars(
                select(ActivityRow)
                .where(
                    ActivityRow.owner_id == str(owner_id),
                    ActivityRow.deleted_at.is_(None),
                )
                .order_by(ActivityRow.timestamp.desc())
                .limit(limit)
            ).all()
            return [
                ActivityEvent(
                    id=r.event_id,
                    type=models.ActivityType(r.type),
                    title=r.title,
                    detail=r.detail,
                    timestamp=r.timestamp,
                    resource_id=r.resource_id,
                    route=r.route,
                )
                for r in rows
            ]

    def append(self, owner_id: OwnerId, event: ActivityEvent) -> ActivityEvent:
        """Store one event; caller supplies the id (Node derives it)."""
        with session_scope(self._factory) as session:
            session.add(
                ActivityRow(
                    owner_id=str(owner_id),
                    event_id=event.id,
                    type=event.type.value,
                    title=event.title,
                    detail=event.detail,
                    timestamp=event.timestamp,
                    resource_id=event.resource_id,
                    route=event.route,
                )
            )
            session.flush()
            return event


class DbStore:
    """Per-aggregate DB repositories; same shape as FileStore."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.services: ServiceRepository = _DbCollectionRepo(
            factory, "services", "service_id", RateCardService, ServiceRow
        )
        self.clients: ClientRepository = _DbCollectionRepo(
            factory, "clients", "client_id", Client, ClientRow, prepend=True
        )
        self.quotes: QuoteRepository = _DbCollectionRepo(
            factory, "quotes", "quote_id", Quote, QuoteRow, prepend=True
        )
        self.bookings: BookingRepository = _DbCollectionRepo(
            factory, "bookings", "booking_id", Booking, BookingRow
        )
        self.settings: SettingsRepository = _DbSettingsRepo(factory)
        self.activity: ActivityRepository = _DbActivityRepo(factory)
