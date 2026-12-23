"""Booking read/availability logic over repository protocols.

Mirrors Node's booking read routes: enriched list sorted by start,
case-insensitive get, and local-overlap availability. Booking create
(confirmation token, idempotency, n8n dispatch) is a later component
and deliberately not here. Google Calendar free/busy is an
integrations component; until it lands, a configured Calendar is
reported honestly as unavailable rather than claimed as checked.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.exceptions import NotFoundError, ValidationFailed
from app.domain.models import (
    Booking,
    BookingStatus,
    OwnerId,
    booking_record,
    json_number,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
)

CALENDAR_UNAVAILABLE_NOTE = (
    "Google Calendar check unavailable (Google Calendar check is not "
    "available in the Python backend yet); checked local bookings only."
)
OPEN_LOCAL_MESSAGE = (
    "Slot is open against known bookings (configure GOOGLE_CALENDAR_ID "
    "for live Google Calendar check)."
)

_INSTANT_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})"
    r"(?:[T ](?P<time>\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)"
    r"(?P<zone>Z|[+-]\d{2}(?::?\d{2})?)?)?$"
)
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()


def parse_instant_ms(value: str) -> int | None:
    """ISO instant -> epoch milliseconds, or None when unparseable.

    Node compares ``new Date(...).getTime()`` values, so instants are
    compared as absolute time: offsets are honoured and the booking's
    display timezone never shifts the comparison. Fractional seconds
    truncate to milliseconds, as JS Date does. A missing offset is
    read as UTC (Node would use the server zone; stored records are
    expected to carry Z or an offset, as the seed and create do).
    """
    match = _INSTANT_RE.match(value.strip())
    if not match:
        return None
    try:
        day = date.fromisoformat(match.group("date"))
    except ValueError:
        return None
    time_part = match.group("time") or "00:00:00"
    hour, minute, *rest = time_part.split(":")
    second_text, dot, fraction = (rest[0] if rest else "0").partition(".")
    hour_i, minute_i, second_i = int(hour), int(minute), int(second_text)
    if hour_i > 23 or minute_i > 59 or second_i > 59:
        return None
    millis = int((fraction + "000")[:3]) if dot else 0
    epoch_ms = (
        (((day.toordinal() - _EPOCH_ORDINAL) * 24 + hour_i) * 60 + minute_i) * 60
        + second_i
    ) * 1000 + millis
    zone = match.group("zone")
    if zone and zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        digits = zone[1:].replace(":", "")
        offset_hour = int(digits[:2])
        offset_minute = int(digits[2:]) if len(digits) > 2 else 0
        if offset_hour > 23 or offset_minute > 59:
            return None
        epoch_ms -= sign * (offset_hour * 60 + offset_minute) * 60_000
    return epoch_ms


def find_conflicts(
    bookings: list[Booking], start_ms: int, end_ms: int
) -> list[Booking]:
    """Local overlaps in store order, exactly as Node filters them.

    Cancelled bookings never conflict; bookings whose stored dates do
    not parse are skipped; touching slots (end == start) are open
    because both comparisons are strict.
    """
    conflicts = []
    for booking in bookings:
        if booking.status is BookingStatus.CANCELLED:
            continue
        booked_start = parse_instant_ms(booking.start_iso)
        booked_end = parse_instant_ms(booking.end_iso)
        if booked_start is None or booked_end is None:
            continue
        if start_ms < booked_end and end_ms > booked_start:
            conflicts.append(booking)
    return conflicts


@dataclass(frozen=True)
class Availability:
    """Availability outcome in Node's response field order."""

    available: bool
    checked_source: str
    conflicts: list[dict[str, Any]]
    calendar_busy_count: int
    message: str


class BookingService:
    """Bookings slice: list/get/availability only (Node parity)."""

    def __init__(
        self,
        bookings: BookingRepository,
        clients: ClientRepository,
        quotes: QuoteRepository,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._bookings = bookings
        self._clients = clients
        self._quotes = quotes

    def _enrich(self, owner_id: OwnerId, booking: Booking) -> dict[str, Any]:
        """Node enrichBookingFrom fields, appended in Node's order."""
        client = self._clients.get(owner_id, booking.client_id)
        quote = self._quotes.get(owner_id, booking.quote_id)
        return {
            **booking_record(booking),
            "client_name": client.full_name if client else booking.client_id,
            "client_company": client.company if client else "",
            "client_email": client.email if client else "",
            "quote_total_usd": json_number(quote.total_usd) if quote else None,
            "quote_status": quote.status.value if quote else None,
        }

    def list_bookings(self, owner_id: OwnerId) -> list[dict[str, Any]]:
        """Enriched bookings sorted by start instant (Node parity).

        Node takes no search/status/sort parameters on this route;
        query strings are ignored. Bookings with unparseable starts
        sort last here (Node's NaN comparator leaves their place
        implementation-defined — flagged on the post-parity list).
        """
        bookings = sorted(
            self._bookings.list(owner_id),
            key=lambda b: (
                parse_instant_ms(b.start_iso) is None,
                parse_instant_ms(b.start_iso) or 0,
            ),
        )
        return [self._enrich(owner_id, booking) for booking in bookings]

    def get_booking(self, owner_id: OwnerId, booking_id: str) -> dict[str, Any]:
        """One enriched booking by case-insensitive id, or Node 404."""
        for booking in self._bookings.list(owner_id):
            if booking.booking_id.lower() == booking_id.lower():
                return self._enrich(owner_id, booking)
        raise NotFoundError(f'Booking "{booking_id}" not found.', include_code=False)

    def check_availability(
        self,
        owner_id: OwnerId,
        start_iso: str,
        end_iso: str,
        calendar_configured: bool,
    ) -> Availability:
        """Local-overlap availability with Node's messages and shape.

        The request timezone does not affect the local check in Node
        (it is only forwarded to Google Calendar), and no working
        hours or settings narrow the window.
        """
        start_ms = parse_instant_ms(start_iso)
        end_ms = parse_instant_ms(end_iso)
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            raise ValidationFailed(
                "End date/time must be strictly after start date/time.",
                status_code=422,
                include_code=False,
            )
        conflicts = find_conflicts(self._bookings.list(owner_id), start_ms, end_ms)
        if conflicts:
            message = (
                f"Found {len(conflicts)} local booking overlap(s) in this time window."
            )
        elif calendar_configured:
            # Calendar free/busy lands with integrations; say so
            # plainly instead of claiming a Google check happened.
            message = f"Slot is open in local bookings. {CALENDAR_UNAVAILABLE_NOTE}"
        else:
            message = OPEN_LOCAL_MESSAGE
        return Availability(
            available=not conflicts,
            checked_source="local_bookings",
            conflicts=[self._enrich(owner_id, booking) for booking in conflicts],
            calendar_busy_count=0,
            message=message,
        )
