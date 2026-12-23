"""Audit log — port of Node server/security.ts recordAudit.

In-memory, newest first, capped at 200 entries, exactly as Node:
a restart loses the log and entries are not owner-bound (Phase 2
must persist and bind them). The settings audit_logging_enabled
toggle is not enforced anywhere in Node — recording happens
regardless; replicated and flagged on the post-parity list.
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

    def __init__(self, clock: Callable[[], str] = now_iso) -> None:
        """Clock injectable so expiry/order tests stay deterministic."""
        self._clock = clock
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
    ) -> AuditEntry:
        """Prepend an entry, trimming to Node's 200 cap."""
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
