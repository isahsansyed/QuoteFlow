"""Timestamp helper matching Node's Date.toISOString() shape."""

from datetime import UTC, datetime


def now_iso() -> str:
    """Current UTC time as ISO-8601 with millis and Z (Node parity)."""
    now = datetime.now(UTC)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
