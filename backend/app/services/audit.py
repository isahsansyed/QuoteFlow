"""Audit log — newest first, capped at 200 entries.

Fix #17: the settings audit_logging_enabled toggle is enforced
via an injected provider (checked on every record, so flipping
the setting takes effect immediately). Entries still live only
in process memory and are not owner-bound; persistence waits
for the database phase.
"""

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.core.clock import now_iso
from app.core.constants import DataMode

MAX_ENTRIES = 200
DEFAULT_LIMIT = 50


class AuditStatus(StrEnum):
    """Outcome of the audited action (Node union)."""

    SUCCESS = "success"
    REJECTED = "rejected"
    ERROR = "error"


@dataclass(frozen=True)
class AuditEntry:
    """One audit record, Node field order."""

    id: str
    timestamp: str
    action: str
    resource_type: str
    resource_id: str
    status: AuditStatus
    mode: DataMode
    summary: str

    def record(self) -> dict[str, Any]:
        """JSON shape Node returns from GET /audit-logs."""
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "action": self.action,
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "status": self.status.value,
            "mode": self.mode.value,
            "summary": self.summary,
        }


class AuditLog:
    """App-wide audit trail (in-memory, Node parity)."""

    def __init__(
        self,
        clock: Callable[[], str] = now_iso,
        enabled_provider: Callable[[], bool] | None = None,
    ) -> None:
        """Clock/provider injectable for deterministic tests.

        No provider means always enabled (unit-test default); the
        app wires the owner's audit_logging_enabled setting.
        """
        self._clock = clock
        self._enabled_provider = enabled_provider
        self._entries: list[AuditEntry] = []
        self._lock = threading.Lock()

    def record(
        self,
        action: str,
        resource_type: str,
        resource_id: str,
        status: AuditStatus,
        mode: DataMode,
        summary: str,
    ) -> AuditEntry | None:
        """Prepend an entry (200 cap); None when logging is off."""
        if self._enabled_provider is not None and not self._enabled_provider():
            return None
        entry = AuditEntry(
            id=f"AUD-{secrets.token_hex(4).upper()}",
            timestamp=self._clock(),
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            status=status,
            mode=mode,
            summary=summary,
        )
        with self._lock:
            self._entries.insert(0, entry)
            del self._entries[MAX_ENTRIES:]
        return entry

    def logs(self, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
        """Newest first, at most min(limit, 200) — Node getAuditLogs."""
        with self._lock:
            return [e.record() for e in self._entries[: min(limit, MAX_ENTRIES)]]


class DbAuditLog(AuditLog):
    """Persisted audit trail bound to one authenticated owner.

    Same record/logs shape as the in-memory log; entries survive
    restarts and are only ever listed back to their owner
    (foundation slice 2, closing the fix #17 remainder).
    """

    def __init__(
        self,
        factory: Any,
        owner_id: str,
        clock: Callable[[], str] = now_iso,
        enabled_provider: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(clock=clock, enabled_provider=enabled_provider)
        self._factory = factory
        self._owner_id = owner_id

    def record(
        self,
        action: str,
        resource_type: str,
        resource_id: str,
        status: AuditStatus,
        mode: DataMode,
        summary: str,
    ) -> AuditEntry | None:
        """Persist one entry for this owner; None when logging off."""
        if self._enabled_provider is not None and not self._enabled_provider():
            return None
        from app.db.base import session_scope
        from app.db.models import AuditLogRow

        entry = AuditEntry(
            id=f"AUD-{secrets.token_hex(4).upper()}",
            timestamp=self._clock(),
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            status=status,
            mode=mode,
            summary=summary,
        )
        with session_scope(self._factory) as session:
            session.add(
                AuditLogRow(
                    owner_id=self._owner_id,
                    entry_id=entry.id,
                    timestamp=entry.timestamp,
                    action=entry.action,
                    resource_type=entry.resource_type,
                    resource_id=entry.resource_id,
                    status=entry.status.value,
                    mode=entry.mode.value,
                    summary=entry.summary,
                )
            )
            session.flush()
        return entry

    def logs(self, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
        """This owner's newest entries first, at most min(limit, 200)."""
        from sqlalchemy import select

        from app.db.base import session_scope
        from app.db.models import AuditLogRow

        with session_scope(self._factory) as session:
            rows = session.scalars(
                select(AuditLogRow)
                .where(
                    AuditLogRow.owner_id == self._owner_id,
                    AuditLogRow.deleted_at.is_(None),
                )
                .order_by(AuditLogRow.created_row_at.desc(), AuditLogRow.id.desc())
                .limit(min(limit, MAX_ENTRIES))
            ).all()
            return [
                {
                    "id": r.entry_id,
                    "timestamp": r.timestamp,
                    "action": r.action,
                    "resource_type": r.resource_type,
                    "resource_id": r.resource_id,
                    "status": r.status,
                    "mode": r.mode,
                    "summary": r.summary,
                }
                for r in rows
            ]


def record_audit_row(
    session: Any,
    owner_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    summary: str,
) -> None:
    """Persist one audit entry inside the caller's transaction.

    Used by auth bootstrap and super-admin actions (slice 3), where
    the entry must commit or roll back with the action itself —
    unlike DbAuditLog, which opens its own session.
    """
    from app.db.models import AuditLogRow

    session.add(
        AuditLogRow(
            owner_id=owner_id,
            entry_id=f"AUD-{secrets.token_hex(4).upper()}",
            timestamp=now_iso(),
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            status=AuditStatus.SUCCESS.value,
            mode=DataMode.LIVE.value,
            summary=summary,
        )
    )
    session.flush()
