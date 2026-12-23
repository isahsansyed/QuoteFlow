"""JSON file implementation of every repository protocol (doc §5).

One file, partitioned by owner_id; each mutation rewrites it atomically
(temp file + rename) under a lock, so sync thread-pool endpoints cannot
interleave a read-modify-write. Parity with Node's store.ts: a missing
file starts from seed, a corrupt file falls back to seed with a loud
warning, and a failed persist warns and keeps serving from memory.
A Node-shaped store.json (top-level collections) loads as the single
owner's workspace; we persist an owners-partitioned shape.
"""

import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeVar

from app.core.constants import DEMO_OWNER_ID, SINGLE_OWNER_ID
from app.core.exceptions import ConflictError, NotFoundError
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
from app.repositories import seed
from app.repositories.ids import IdHighWaterMarks, next_id, sync_marks

logger = logging.getLogger(__name__)

T = TypeVar("T")
STORE_VERSION = 1
_SEEDED_OWNERS = frozenset({SINGLE_OWNER_ID, DEMO_OWNER_ID})


@dataclass
class _Workspace:
    """One owner's records; the unit of isolation."""

    services: list[RateCardService] = field(default_factory=list)
    clients: list[Client] = field(default_factory=list)
    quotes: list[Quote] = field(default_factory=list)
    bookings: list[Booking] = field(default_factory=list)
    activity: list[ActivityEvent] = field(default_factory=list)
    settings: PortalSettings = field(default_factory=PortalSettings)
    marks: IdHighWaterMarks = field(default_factory=IdHighWaterMarks)


def _seeded_workspace() -> _Workspace:
    """Fresh copy of the demo seed (Node's initial in-memory state)."""
    workspace = _Workspace(
        services=list(seed.SEED_SERVICES),
        clients=list(seed.SEED_CLIENTS),
        quotes=list(seed.SEED_QUOTES),
        bookings=list(seed.SEED_BOOKINGS),
        settings=seed.SEED_SETTINGS,
    )
    for aggregate in ("services", "clients", "quotes", "bookings"):
        sync_marks(workspace.marks, aggregate, _ids_of(workspace, aggregate))
    return workspace


def _ids_of(workspace: _Workspace, aggregate: str) -> list[str]:
    """All record ids in one collection, for ID generation."""
    id_field = {
        "services": "service_id",
        "clients": "client_id",
        "quotes": "quote_id",
        "bookings": "booking_id",
    }[aggregate]
    return [getattr(r, id_field) for r in getattr(workspace, aggregate)]


def _jsonable(value: Any) -> Any:
    """Dataclass/dict/list/Decimal/enum -> plain JSON values."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _from_dict[T](cls: type[T], raw: dict[str, Any]) -> T:
    """Build a dataclass from JSON, coercing Decimal/enum/nested fields."""
    hints = {f.name: f.type for f in fields(cls)}  # type: ignore[arg-type]
    kwargs: dict[str, Any] = {}
    for name, hint in hints.items():
        if name not in raw:
            continue
        value = raw[name]
        text = str(hint)
        if value is not None and "Decimal" in text:
            value = Decimal(str(value))
        elif value is not None:
            nested = getattr(models, text.split("|")[0].strip(), None)
            if isinstance(nested, type) and issubclass(nested, StrEnum):
                value = nested(value)
            elif isinstance(value, dict) and isinstance(nested, type):
                value = _from_dict(nested, value)
        kwargs[name] = value
    if cls is Quote and "seed_layout" not in raw:
        # Node store.json: seed records order sent_at before
        # execution_mode, API-created ones after it (parity layout).
        keys = list(raw)
        kwargs["seed_layout"] = (
            "sent_at" in keys
            and "execution_mode" in keys
            and keys.index("sent_at") < keys.index("execution_mode")
        )
    return cls(**kwargs)


class FileStore:
    """Owns the JSON file and hands out per-aggregate repositories."""

    def __init__(self, path: Path) -> None:
        """Load existing state, or start from seed (Node parity)."""
        self._path = path
        self._lock = threading.RLock()
        self._workspaces: dict[str, _Workspace] = {}
        self._load()
        self.services = _CollectionRepo(self, "services", "service_id", RateCardService)
        self.clients = _CollectionRepo(
            self, "clients", "client_id", Client, prepend=True
        )
        self.quotes = _CollectionRepo(self, "quotes", "quote_id", Quote, prepend=True)
        self.bookings = _CollectionRepo(self, "bookings", "booking_id", Booking)
        self.settings = _SettingsRepo(self)
        self.activity = _ActivityRepo(self)

    # -- workspace access -------------------------------------------------
    def _workspace(self, owner_id: OwnerId) -> _Workspace:
        """Owner's workspace, seeded for Phase 1 owners, empty otherwise."""
        key = str(owner_id)
        if key not in self._workspaces:
            self._workspaces[key] = (
                _seeded_workspace() if key in _SEEDED_OWNERS else _Workspace()
            )
        return self._workspaces[key]

    # -- persistence --------------------------------------------------------
    def _load(self) -> None:
        """Read store.json; corrupt/missing falls back to seed (Node)."""
        try:
            raw_text = self._path.read_text(encoding="utf-8")
            if not raw_text.strip():
                return
            parsed = json.loads(raw_text)
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as err:
            logger.warning(
                "Failed to load %s — falling back to in-memory seed data: %s",
                self._path,
                err,
            )
            return
        owners = parsed.get("owners") if isinstance(parsed, dict) else None
        if not isinstance(owners, dict):
            owners = {SINGLE_OWNER_ID: parsed}  # Node-shaped store.json
        for owner_id, data in owners.items():
            if isinstance(data, dict):
                self._workspaces[str(owner_id)] = self._parse_workspace(data)

    @staticmethod
    def _parse_workspace(data: dict[str, Any]) -> _Workspace:
        """One owner's JSON dict -> workspace, tolerant like Node's load."""
        workspace = _Workspace(
            services=[
                _from_dict(RateCardService, r) for r in data.get("services") or []
            ],
            clients=[_from_dict(Client, r) for r in data.get("clients") or []],
            quotes=[_from_dict(Quote, r) for r in data.get("quotes") or []],
            bookings=[_from_dict(Booking, r) for r in data.get("bookings") or []],
            activity=[_from_dict(ActivityEvent, r) for r in data.get("activity") or []],
            marks=IdHighWaterMarks.from_dict(data.get("id_high_water")),
        )
        if isinstance(data.get("settings"), dict):
            workspace.settings = _from_dict(PortalSettings, data["settings"])
        for aggregate in ("services", "clients", "quotes", "bookings"):
            sync_marks(workspace.marks, aggregate, _ids_of(workspace, aggregate))
        return workspace

    def _persist(self) -> None:
        """Atomic rewrite: temp file in same dir, fsync, rename."""
        payload = {
            "version": STORE_VERSION,
            "updated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "owners": {
                owner_id: {
                    "services": _jsonable([asdict(r) for r in ws.services]),
                    "clients": _jsonable([asdict(r) for r in ws.clients]),
                    "quotes": _jsonable([asdict(r) for r in ws.quotes]),
                    "bookings": _jsonable([asdict(r) for r in ws.bookings]),
                    "activity": _jsonable([asdict(r) for r in ws.activity]),
                    "settings": _jsonable(asdict(ws.settings)),
                    "id_high_water": ws.marks.to_dict(),
                }
                for owner_id, ws in self._workspaces.items()
            },
        }
        tmp = self._path.with_suffix(f".{os.getpid()}.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)
        except OSError as err:
            tmp.unlink(missing_ok=True)
            logger.warning(
                "Failed to persist %s — continuing with in-memory state: %s",
                self._path,
                err,
            )


class _CollectionRepo[T]:
    """CRUD for one aggregate collection inside the file store."""

    def __init__(
        self,
        store: FileStore,
        aggregate: str,
        id_field: str,
        cls: type[T],
        *,
        prepend: bool = False,
    ) -> None:
        self._store = store
        self._aggregate = aggregate
        self._id_field = id_field
        self._cls = cls
        # Node unshifts new clients/quotes (newest first), pushes bookings.
        self._prepend = prepend

    def _records(self, owner_id: OwnerId) -> list[T]:
        workspace = self._store._workspace(owner_id)
        records: list[T] = getattr(workspace, self._aggregate)
        return records

    def list(self, owner_id: OwnerId) -> list[T]:
        """All of the owner's records, insertion order (Node parity)."""
        with self._store._lock:
            return list(self._records(owner_id))

    def get(self, owner_id: OwnerId, record_id: str) -> T | None:
        """One record, or None if missing or another owner's."""
        with self._store._lock:
            return next(
                (
                    r
                    for r in self._records(owner_id)
                    if getattr(r, self._id_field) == record_id
                ),
                None,
            )

    def add(self, owner_id: OwnerId, record: T) -> T:
        """Insert; empty id gets the next monotonic id, duplicates clash."""
        with self._store._lock:
            workspace = self._store._workspace(owner_id)
            records = self._records(owner_id)
            record_id = getattr(record, self._id_field)
            if not record_id:
                record_id = next_id(
                    workspace.marks,
                    self._aggregate,
                    _ids_of(workspace, self._aggregate),
                )
                record = replace(record, **{self._id_field: record_id})  # type: ignore[type-var]
            elif any(getattr(r, self._id_field) == record_id for r in records):
                raise ConflictError(f"{self._aggregate[:-1]} {record_id} exists")
            else:
                sync_marks(
                    workspace.marks,
                    self._aggregate,
                    _ids_of(workspace, self._aggregate) + [record_id],
                )
            records.insert(0, record) if self._prepend else records.append(record)
            self._store._persist()
            return record

    def update(self, owner_id: OwnerId, record: T) -> T:
        """Replace an existing record; missing/foreign raises NotFound."""
        with self._store._lock:
            records = self._records(owner_id)
            record_id = getattr(record, self._id_field)
            for index, existing in enumerate(records):
                if getattr(existing, self._id_field) == record_id:
                    records[index] = record
                    self._store._persist()
                    return record
            raise NotFoundError(f"{self._aggregate[:-1]} {record_id} not found")

    def remove(self, owner_id: OwnerId, record_id: str) -> bool:
        """Delete if present; the id is never reissued (high-water mark)."""
        with self._store._lock:
            records = self._records(owner_id)
            kept = [r for r in records if getattr(r, self._id_field) != record_id]
            if len(kept) == len(records):
                return False
            records[:] = kept
            self._store._persist()
            return True


class _SettingsRepo:
    """SettingsRepository over the file store."""

    def __init__(self, store: FileStore) -> None:
        self._store = store

    def get(self, owner_id: OwnerId) -> PortalSettings:
        """Owner's settings, seed defaults when none stored."""
        with self._store._lock:
            return self._store._workspace(owner_id).settings

    def update(self, owner_id: OwnerId, settings: PortalSettings) -> PortalSettings:
        """Replace and persist the owner's settings."""
        with self._store._lock:
            self._store._workspace(owner_id).settings = settings
            self._store._persist()
            return settings


class _ActivityRepo:
    """ActivityRepository over the file store, newest first."""

    def __init__(self, store: FileStore) -> None:
        self._store = store

    def list(self, owner_id: OwnerId, limit: int = 12) -> list[ActivityEvent]:
        """Most recent events first (Node activity limit is 12)."""
        with self._store._lock:
            events = self._store._workspace(owner_id).activity
            return sorted(events, key=lambda e: e.timestamp, reverse=True)[:limit]

    def append(self, owner_id: OwnerId, event: ActivityEvent) -> ActivityEvent:
        """Store one event; caller supplies the id (Node derives it)."""
        with self._store._lock:
            self._store._workspace(owner_id).activity.append(event)
            self._store._persist()
            return event
