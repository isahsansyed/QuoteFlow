"""Timestamp helpers matching Node's Date shapes (src/utils/date.ts)."""

from datetime import UTC, datetime


def now_iso() -> str:
    """Current UTC time as ISO-8601 with millis and Z (Node parity)."""
    now = datetime.now(UTC)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def is_expired(valid_until: str) -> bool:
    """Node isDateExpired: date-only values expire at end of day UTC."""
    try:
        parsed = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
    except ValueError:
        return False
    if len(valid_until) == 10:
        parsed = parsed.replace(hour=23, minute=59, second=59, tzinfo=UTC)
    elif parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed < datetime.now(UTC)


def now_ms() -> int:
    """Current epoch milliseconds (Node Date.now())."""
    return int(datetime.now(UTC).timestamp() * 1000)
