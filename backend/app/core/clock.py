"""Timestamp helpers matching Node's Date shapes (src/utils/date.ts)."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)  # fmt: skip
_INVALID = {"", "undefined", "null", "nan", "invalid date", "—", "-"}
_DATE_ONLY = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")
_SERIAL = re.compile(r"^\d{1,6}(\.\d+)?$")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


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


def _from_serial(serial: float) -> tuple[datetime, bool] | None:
    """Sheets/Excel serial -> instant (date.ts fromSheetsSerial)."""
    if not 1 <= serial <= 2_958_465 or int(serial) == 60:
        return None
    base = datetime(1899, 12, 31, tzinfo=UTC)
    if int(serial) >= 60:
        base = datetime(1899, 12, 30, tzinfo=UTC)
    moment = base + timedelta(milliseconds=round(serial * 86_400_000))
    return moment, abs(serial - int(serial)) < 1e-9


def parse_date(value: Any) -> tuple[datetime, bool] | None:
    """Node parseDate: (instant, is_date_only) or None when invalid.

    Covers the shapes stored records and demo snapshots carry: ISO
    date/date-time strings, Sheets serials, and unix timestamps.
    Naive date-times read as UTC (Node uses the server zone; stored
    records carry Z or an offset).
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number <= 0 or number != number:
            return None
        if number >= 1e11:
            return _EPOCH + timedelta(milliseconds=number), False
        if number >= 1e9:
            return _EPOCH + timedelta(seconds=number), False
        return _from_serial(number)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.lower() in _INVALID:
        return None
    match = _DATE_ONLY.match(text)
    if match:
        try:
            day = date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            return None
        if day.year < 1000:
            return None
        return datetime(day.year, day.month, day.day, tzinfo=UTC), True
    if _SERIAL.match(text):
        return _from_serial(float(text))
    if re.fullmatch(r"\d{10}", text):
        return _EPOCH + timedelta(seconds=int(text)), False
    if re.fullmatch(r"\d{12,15}", text):
        return _EPOCH + timedelta(milliseconds=int(text)), False
    normalized = (
        re.sub(r"\s+", "T", text, count=1)
        if re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2}", text)
        else text
    )
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed, False


def timestamp_ms(value: Any) -> int | None:
    """Node getTimestamp: epoch milliseconds or None."""
    parsed = parse_date(value)
    if parsed is None:
        return None
    return int((parsed[0] - _EPOCH).total_seconds() * 1000)


def is_expired_at(valid_until: Any, now_ms_value: int) -> bool:
    """Node isDateExpired against an explicit now (testable clock)."""
    parsed = parse_date(valid_until)
    if parsed is None:
        return False
    moment, date_only = parsed
    if date_only:
        moment = moment.replace(hour=23, minute=59, second=59, microsecond=999000)
    return int((moment - _EPOCH).total_seconds() * 1000) < now_ms_value


def _in_zone(moment: datetime, time_zone: str | None) -> datetime:
    """Convert to the display zone; invalid zone falls back to UTC.

    Node retries with the server zone; UTC is the deployment zone
    and the only deterministic choice here (flagged in the doc).
    """
    if not time_zone:
        return moment.astimezone(UTC)
    try:
        return moment.astimezone(ZoneInfo(time_zone))
    except (ZoneInfoNotFoundError, ValueError):
        return moment.astimezone(UTC)


def format_date(value: Any, time_zone: str | None = None) -> str:
    """Node formatDate: "18 Sep 2026", or "—" when unparseable."""
    parsed = parse_date(value)
    if parsed is None:
        return "—"
    moment, date_only = parsed
    shown = moment if date_only else _in_zone(moment, time_zone)
    return f"{shown.day} {_MONTHS[shown.month - 1]} {shown.year}"


def format_datetime(value: Any, time_zone: str | None = None) -> str:
    """Node formatDateTime: "24 Dec 2026, 2:00 PM" (en-US, 12-hour)."""
    parsed = parse_date(value)
    if parsed is None:
        return "—"
    moment, date_only = parsed
    if date_only:
        return format_date(value, time_zone)
    shown = _in_zone(moment, time_zone)
    hour12 = shown.hour % 12 or 12
    period = "AM" if shown.hour < 12 else "PM"
    return (
        f"{shown.day} {_MONTHS[shown.month - 1]} {shown.year}, "
        f"{hour12}:{shown.minute:02d} {period}"
    )
