"""Unit: audit log cap, limit, order, shape, toggle (fix #17)."""

import re

from app.core.constants import DataMode
from app.services.audit import AuditLog, AuditStatus


def _record(log: AuditLog, n: int) -> None:
    log.record(
        f"action_{n}",
        "client",
        f"CLI-{n:03d}",
        AuditStatus.SUCCESS,
        DataMode.DEMO,
        f"entry {n}",
    )


def test_newest_first_and_shape() -> None:
    """Entries prepend; id/timestamp/key order match Node."""
    log = AuditLog(clock=lambda: "2026-12-23T08:00:00.000Z")
    _record(log, 1)
    _record(log, 2)
    logs = log.logs()
    assert [entry["action"] for entry in logs] == ["action_2", "action_1"]
    assert list(logs[0]) == [
        "id",
        "timestamp",
        "action",
        "resource_type",
        "resource_id",
        "status",
        "mode",
        "summary",
    ]
    assert re.match(r"^AUD-[0-9A-F]{8}$", logs[0]["id"])
    assert logs[0]["timestamp"] == "2026-12-23T08:00:00.000Z"
    assert logs[0]["status"] == "success"
    assert logs[0]["mode"] == "demo"


def test_cap_200_and_limit() -> None:
    """Node trims to 200 stored; logs(limit) caps at min(limit, 200)."""
    log = AuditLog()
    for n in range(205):
        _record(log, n)
    assert len(log.logs(500)) == 200
    assert log.logs(500)[0]["action"] == "action_204"
    assert log.logs(500)[-1]["action"] == "action_5"
    assert len(log.logs()) == 50
    assert len(log.logs(2)) == 2


def test_toggle_enforced() -> None:
    """Fix #17: provider off suppresses recording; on resumes."""
    enabled = {"on": True}
    log = AuditLog(enabled_provider=lambda: enabled["on"])
    _record(log, 1)
    enabled["on"] = False
    assert (
        log.record(
            "action_off",
            "client",
            "CLI-002",
            AuditStatus.SUCCESS,
            DataMode.DEMO,
            "suppressed",
        )
        is None
    )
    enabled["on"] = True
    _record(log, 3)
    assert [e["action"] for e in log.logs()] == ["action_3", "action_1"]
