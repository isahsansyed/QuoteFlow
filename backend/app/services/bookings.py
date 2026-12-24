"""Booking logic over repository protocols (Node parity).

Enriched list sorted by start, case-insensitive get, local-overlap
availability, and create guarded by a confirmation token. Google
Calendar free/busy and n8n dispatch are integrations components;
until they land both report honestly unavailable rather than claimed.
Dispatch failure keeps Node's semantics: token consumed, 502, and no
booking record created (no partial state).
"""

import itertools
import re
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.clock import now_iso
from app.core.constants import DataMode, ErrorCode
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    IntegrationError,
    NotFoundError,
    ValidationFailed,
)
from app.domain.models import (
    Booking,
    BookingStatus,
    Client,
    ExecutionMode,
    OwnerId,
    Quote,
    booking_record,
    json_number,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    SettingsRepository,
)
from app.services.audit import AuditLog, AuditStatus
from app.services.confirmations import ConfirmationAction, ConfirmationService
from app.services.google_oauth import GoogleOAuthService
from app.services.sheets import SHEETS_UNAVAILABLE_ERROR, sheets_sync_body

CALENDAR_UNAVAILABLE_NOTE = (
    "Google Calendar check unavailable (Google Calendar check is not "
    "available in the Python backend yet); checked local bookings only."
)
OPEN_LOCAL_MESSAGE = (
    "Slot is open against known bookings (configure GOOGLE_CALENDAR_ID "
    "for live Google Calendar check)."
)
LOCAL_BOOKING_MESSAGE = "Booking recorded locally (not written to Google Calendar)."
N8N_UNAVAILABLE_ERROR = (
    "Google Calendar booking could not be confirmed via n8n "
    "(n8n dispatch is not available in the Python backend yet). "
    "No booking record was created to avoid partial state."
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
    """Local overlaps sorted by start instant (fix #9).

    Node returned conflicts in store order; now chronological, ties
    by booking id. Cancelled bookings never conflict; bookings whose
    stored dates do not parse are skipped; touching slots
    (end == start) are open because both comparisons are strict.
    """
    conflicts: list[tuple[int, str, Booking]] = []
    for booking in bookings:
        if booking.status is BookingStatus.CANCELLED:
            continue
        booked_start = parse_instant_ms(booking.start_iso)
        booked_end = parse_instant_ms(booking.end_iso)
        if booked_start is None or booked_end is None:
            continue
        if start_ms < booked_end and end_ms > booked_start:
            conflicts.append((booked_start, booking.booking_id, booking))
    conflicts.sort(key=lambda item: (item[0], item[1]))
    return [booking for _, _, booking in conflicts]


def _date_bound_ms(value: str, field: str, end_of_day: bool) -> int | None:
    """A from/to bound -> epoch ms; date-only ``to`` covers its day."""
    text = value.strip()
    if not text:
        return None
    parsed = parse_instant_ms(text)
    if parsed is None:
        raise ValidationFailed(
            f'Invalid {field} date "{value}": expected an ISO date or datetime.',
            status_code=400,
            include_code=False,
        )
    if end_of_day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return parsed + 86_400_000 - 1
    return parsed


@dataclass(frozen=True)
class Availability:
    """Availability outcome in Node's response field order."""

    available: bool
    checked_source: str
    conflicts: list[dict[str, Any]]
    calendar_busy_count: int
    message: str
    # Slice 4: only set for logged-in owners with working-hours rules;
    # demo/legacy responses keep the exact Node shape (None omitted).
    within_working_hours: bool | None = None


@dataclass(frozen=True)
class CreateBookingInput:
    """Validated create fields (boundary schema already applied)."""

    confirmation_token: str
    client_id: str | None
    client_email: str
    quote_id: str
    start_iso: str
    end_iso: str
    timezone: str
    meeting_type: str
    deposit_paid: bool
    notes: str
    dispatch_to_n8n: bool


@dataclass(frozen=True)
class CreatedBooking:
    """Create outcome in Node's response field order."""

    execution_mode: str
    booking: dict[str, Any]
    sheets_sync: dict[str, Any]
    n8n_reply: str | None
    message: str


_EVENT_COUNTER = itertools.count(1)


def _local_event_id(existing: set[str]) -> str:
    """Collision-checked local event id (fix #13).

    ``local-event-<epoch millis base36>-<counter>``; the counter
    separates same-millisecond creates and the loop skips any id a
    stored booking already carries (e.g. after a restart).
    """
    millis = int(time.time() * 1000)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    encoded = ""
    while millis:
        millis, remainder = divmod(millis, 36)
        encoded = digits[remainder] + encoded
    while True:
        candidate = f"local-event-{encoded or '0'}-{next(_EVENT_COUNTER)}"
        if candidate not in existing:
            return candidate


class BookingService:
    """Bookings slice: list/get/availability/create (Node parity)."""

    def __init__(
        self,
        bookings: BookingRepository,
        clients: ClientRepository,
        quotes: QuoteRepository,
        confirmations: ConfirmationService | None = None,
        audit: AuditLog | None = None,
        settings_repo: SettingsRepository | None = None,
        enforce_owner_rules: bool = False,
        google: GoogleOAuthService | None = None,
    ) -> None:
        """Depend on protocols only; file today, Postgres later.

        ``enforce_owner_rules`` (slice 4, logged-in owners only)
        turns on working-hours/buffer checks and the owner's
        confirmation toggle; demo/legacy keep parity behaviour.
        """
        self._bookings = bookings
        self._clients = clients
        self._quotes = quotes
        self._confirmations = confirmations or ConfirmationService()
        self._audit = audit or AuditLog()
        self._settings_repo = settings_repo
        self._enforce = enforce_owner_rules and settings_repo is not None
        self._google = google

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

    def list_bookings(
        self,
        owner_id: OwnerId,
        search: str = "",
        status: str = "all",
        client_id: str = "",
        date_from: str = "",
        date_to: str = "",
        sort: str = "asc",
    ) -> list[dict[str, Any]]:
        """Enriched bookings, filtered and sorted (fix #8).

        Node ignored every query parameter; now ``search`` matches
        booking/quote/client ids, client name/company/email and
        meeting type, ``status``/``client_id`` filter exactly
        (case-insensitive), ``from``/``to`` bound the start instant
        (a date-only ``to`` includes that whole UTC day), and
        ``sort`` is ``asc`` (default) or ``desc``. Invalid filter
        values answer a field-named 400 instead of silently doing
        nothing. Bookings with unparseable stored starts sort last
        in both directions (ties break by booking id) and are
        excluded only when a date bound is given. The Sheets-cache
        refresh Node's list performed lands with integrations; get
        and list read the same local store until then.
        """
        wanted_status = status.strip().lower()
        if wanted_status not in ("all", *(s.value.lower() for s in BookingStatus)):
            raise ValidationFailed(
                f'Invalid status "{status}": expected one of '
                '"Confirmed", "Pending", "Cancelled" or "all".',
                status_code=400,
                include_code=False,
            )
        direction = sort.strip().lower()
        if direction not in ("asc", "desc"):
            raise ValidationFailed(
                f'Invalid sort "{sort}": expected "asc" or "desc".',
                status_code=400,
                include_code=False,
            )
        from_ms = _date_bound_ms(date_from, "from", end_of_day=False)
        to_ms = _date_bound_ms(date_to, "to", end_of_day=True)
        if from_ms is not None and to_ms is not None and from_ms > to_ms:
            raise ValidationFailed(
                '"from" must not be after "to".',
                status_code=400,
                include_code=False,
            )
        needle = search.strip().lower()
        wanted_client = client_id.strip().lower()
        rows = []
        for booking in self._bookings.list(owner_id):
            if wanted_status != "all" and booking.status.value.lower() != wanted_status:
                continue
            if wanted_client and booking.client_id.lower() != wanted_client:
                continue
            start_ms = parse_instant_ms(booking.start_iso)
            if from_ms is not None and (start_ms is None or start_ms < from_ms):
                continue
            if to_ms is not None and (start_ms is None or start_ms > to_ms):
                continue
            row = self._enrich(owner_id, booking)
            if (
                needle
                and needle
                not in " ".join(
                    str(row[field])
                    for field in (
                        "booking_id",
                        "quote_id",
                        "client_id",
                        "client_name",
                        "client_company",
                        "client_email",
                        "meeting_type",
                    )
                ).lower()
            ):
                continue
            rows.append((start_ms, booking.booking_id, row))
        sign = 1 if direction == "asc" else -1
        rows.sort(
            key=lambda item: (
                item[0] is None,
                sign * (item[0] or 0),
                item[1],
            )
        )
        return [row for _, _, row in rows]

    def get_booking(self, owner_id: OwnerId, booking_id: str) -> dict[str, Any]:
        """One enriched booking by case-insensitive id, or Node 404."""
        for booking in self._bookings.list(owner_id):
            if booking.booking_id.lower() == booking_id.lower():
                return self._enrich(owner_id, booking)
        raise NotFoundError(f'Booking "{booking_id}" not found.', include_code=False)

    def _within_working_hours(
        self, owner_id: OwnerId, start_ms: int, end_ms: int
    ) -> bool:
        """Working days/hours in the owner's timezone (slice 4)."""
        assert self._settings_repo is not None
        settings = self._settings_repo.get(owner_id)
        try:
            tz = ZoneInfo(settings.general.default_timezone)
        except (ZoneInfoNotFoundError, ValueError):
            tz = ZoneInfo("UTC")
        start = datetime.fromtimestamp(start_ms / 1000, UTC).astimezone(tz)
        end = datetime.fromtimestamp(end_ms / 1000, UTC).astimezone(tz)
        days = {d.strip() for d in settings.booking.working_days.split(",")}
        day_keys = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        if day_keys[start.weekday()] not in days:
            return False
        if start.date() != end.date():
            return False
        return (
            start.strftime("%H:%M") >= settings.booking.working_hours_start
            and end.strftime("%H:%M") <= settings.booking.working_hours_end
            and end > start
        )

    def _conflicts(
        self, owner_id: OwnerId, start_ms: int, end_ms: int
    ) -> list[Booking]:
        """Overlaps, expanded by the owner's buffer when enforced."""
        buffer_ms = 0
        if self._enforce and self._settings_repo is not None:
            buffer_ms = self._settings_repo.get(owner_id).booking.buffer_mins * 60_000
        return find_conflicts(
            self._bookings.list(owner_id), start_ms - buffer_ms, end_ms + buffer_ms
        )

    def check_availability(
        self,
        owner_id: OwnerId,
        start_iso: str,
        end_iso: str,
        calendar_configured: bool,
    ) -> Availability:
        """Local-overlap availability with Node's messages and shape.

        Instants compare as absolute UTC time (fix #7): an offset
        form and its Z form are the same moment. The validated IANA
        timezone is for display/Calendar forwarding and never shifts
        the comparison; no working-hours window narrows availability.
        """
        start_ms = parse_instant_ms(start_iso)
        end_ms = parse_instant_ms(end_iso)
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            raise ValidationFailed(
                "End date/time must be strictly after start date/time.",
                status_code=422,
                include_code=False,
            )
        conflicts = self._conflicts(owner_id, start_ms, end_ms)
        within = (
            self._within_working_hours(owner_id, start_ms, end_ms)
            if self._enforce
            else None
        )
        if within is False:
            message = (
                "Slot is outside your working hours. Adjust the time "
                "or your booking settings."
            )
            return Availability(
                available=False,
                checked_source="local_bookings",
                conflicts=[self._enrich(owner_id, b) for b in conflicts],
                calendar_busy_count=0,
                message=message,
                within_working_hours=False,
            )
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
            within_working_hours=within,
        )

    def _find_quote(self, owner_id: OwnerId, quote_id: str) -> Quote:
        """Case-insensitive quote lookup; Node 404 shape when absent."""
        for quote in self._quotes.list(owner_id):
            if quote.quote_id.lower() == quote_id.lower():
                return quote
        raise NotFoundError(
            f'Associated quote "{quote_id}" not found.', include_code=False
        )

    def _resolve_client(
        self, owner_id: OwnerId, inp: CreateBookingInput, quote: Quote
    ) -> Client:
        """One consistent identity: the quote's own client.

        Post-parity fix #10: a supplied client_id and the client
        email must both agree with the quote's client; no silent
        fall-through to a different person.
        """
        client = next(
            (c for c in self._clients.list(owner_id) if c.client_id == quote.client_id),
            None,
        )
        if client is None:
            raise NotFoundError(
                f"No client found matching {inp.client_email}.",
                include_code=False,
            )
        if inp.client_id and inp.client_id.lower() != client.client_id.lower():
            raise ValidationFailed(
                f'Client "{inp.client_id}" does not match quote '
                f'"{quote.quote_id}" client "{client.client_id}".',
                status_code=422,
                include_code=False,
            )
        if inp.client_email.lower() != client.email.lower():
            raise ValidationFailed(
                f'Client email "{inp.client_email}" does not match quote '
                f'"{quote.quote_id}" client email.',
                status_code=422,
                include_code=False,
            )
        return client

    def create_booking(
        self,
        owner_id: OwnerId,
        inp: CreateBookingInput,
        sheets_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
    ) -> CreatedBooking:
        """Create a local Pending booking after token verification.

        Identity, overlap, and dispatch availability are re-checked
        before the confirmation token is consumed (fixes #10/#23), so
        a rejected slot can be corrected and retried with the same
        token. The bound payload is the full create shape. Quote
        status restriction remains a product decision for Ahsan.
        """
        start_ms = parse_instant_ms(inp.start_iso)
        end_ms = parse_instant_ms(inp.end_iso)
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            raise ValidationFailed(
                "End date/time must be after start date/time.",
                status_code=422,
                include_code=False,
            )
        quote = self._find_quote(owner_id, inp.quote_id)
        bound_payload = {
            "quote_id": quote.quote_id,
            "client_id": inp.client_id.upper() if inp.client_id else None,
            "client_email": inp.client_email,
            "start_iso": inp.start_iso,
            "end_iso": inp.end_iso,
            "timezone": inp.timezone,
            "meeting_type": inp.meeting_type,
            "deposit_paid": inp.deposit_paid,
            "notes": inp.notes,
            "dispatch_to_n8n": inp.dispatch_to_n8n,
        }
        confirmation_required = True
        if self._enforce and self._settings_repo is not None:
            confirmation_required = self._settings_repo.get(
                owner_id
            ).security.require_booking_confirmation
        try:
            # Token validity first (Node order), without spending it:
            # identity/overlap rejection below must stay retryable.
            # Slice 4: owner toggle off skips the confirmation step.
            if confirmation_required:
                self._confirmations.verify(
                    inp.confirmation_token,
                    ConfirmationAction.BOOK_CALENDAR_SLOT,
                    bound_payload,
                )
        except ForbiddenError as err:
            self._audit.record(
                "book_calendar_slot",
                "booking",
                quote.quote_id,
                AuditStatus.REJECTED,
                data_mode,
                err.message,
            )
            raise
        try:
            client = self._resolve_client(owner_id, inp, quote)
            if self._enforce and not self._within_working_hours(
                owner_id, start_ms, end_ms
            ):
                raise ValidationFailed(
                    "Requested slot is outside your working hours. "
                    "Adjust the time or your booking settings.",
                    status_code=422,
                    include_code=False,
                )
            conflicts = self._conflicts(owner_id, start_ms, end_ms)
            if conflicts:
                raise ConflictError(
                    "Requested slot overlaps "
                    f"{len(conflicts)} existing booking(s); "
                    "choose another time.",
                    include_code=False,
                    details={
                        "conflicts": [self._enrich(owner_id, b) for b in conflicts]
                    },
                )
        except (ValidationFailed, ConflictError) as err:
            self._audit.record(
                "book_calendar_slot",
                "booking",
                quote.quote_id,
                AuditStatus.REJECTED,
                data_mode,
                err.message,
            )
            raise
        google_connected = (
            inp.dispatch_to_n8n
            and self._enforce
            and self._google is not None
            and self._google.connected(str(owner_id))
        )
        if inp.dispatch_to_n8n and not google_connected and not self._enforce:
            # Legacy path: dispatch is not built; fail before consuming
            # the token (fix #23). Never a local save dressed as success.
            self._audit.record(
                "book_calendar_slot",
                "booking",
                quote.quote_id,
                AuditStatus.ERROR,
                DataMode.LIVE,
                "Calendar booking via n8n failed: n8n dispatch is "
                "not available in the Python backend yet",
            )
            raise IntegrationError(
                N8N_UNAVAILABLE_ERROR, code=ErrorCode.CALENDAR_BOOKING_FAILED
            )
        # Authenticated + dispatch + not connected: honest local
        # fallback (Phase 3) — saved locally, message says so.
        try:
            if confirmation_required:
                self._confirmations.consume(
                    inp.confirmation_token,
                    ConfirmationAction.BOOK_CALENDAR_SLOT,
                    bound_payload,
                )
        except ForbiddenError as err:
            self._audit.record(
                "book_calendar_slot",
                "booking",
                quote.quote_id,
                AuditStatus.REJECTED,
                data_mode,
                err.message,
            )
            raise
        calendar_event_id = ""
        execution_mode = ExecutionMode.LOCAL
        if google_connected:
            assert self._google is not None
            try:
                calendar_event_id = self._google.create_calendar_event(
                    str(owner_id),
                    summary=f"{inp.meeting_type or 'Kickoff Meeting'} — "
                    f"{client.full_name}",
                    start_iso=inp.start_iso,
                    end_iso=inp.end_iso,
                    timezone=inp.timezone,
                    description=inp.notes
                    or f"Quote {quote.quote_id} booking via QuoteFlow.",
                    attendee_email=client.email,
                )
            except IntegrationError as err:
                self._audit.record(
                    "book_calendar_slot",
                    "booking",
                    quote.quote_id,
                    AuditStatus.ERROR,
                    DataMode.LIVE,
                    f"Google Calendar booking failed: {err.message}",
                )
                raise IntegrationError(
                    "Google Calendar event was NOT created: "
                    f"{err.message} No booking record was created.",
                    code=ErrorCode.CALENDAR_BOOKING_FAILED,
                ) from None
            execution_mode = ExecutionMode.GOOGLE_LIVE
        booking = self._bookings.add(
            owner_id,
            Booking(
                booking_id="",
                quote_id=quote.quote_id,
                client_id=client.client_id,
                calendar_event_id=calendar_event_id
                or _local_event_id(
                    {b.calendar_event_id for b in self._bookings.list(owner_id)}
                ),
                start_iso=inp.start_iso,
                end_iso=inp.end_iso,
                timezone=inp.timezone,
                meeting_type=inp.meeting_type,
                status=(
                    BookingStatus.CONFIRMED
                    if execution_mode is ExecutionMode.GOOGLE_LIVE
                    else BookingStatus.PENDING
                ),
                deposit_paid=inp.deposit_paid,
                notes=inp.notes,
                created_at=now_iso(),
                execution_mode=execution_mode,
            ),
        )
        sync = sheets_sync_body(sheets_configured)
        self._audit.record(
            "book_calendar_slot",
            "booking",
            booking.booking_id,
            AuditStatus.SUCCESS if sync["ok"] else AuditStatus.ERROR,
            data_mode,
            f"Booked {booking.meeting_type} for {client.full_name} "
            f"({booking.start_iso}) [event={booking.calendar_event_id}, "
            f"sheets={'skipped' if sync.get('skipped') else 'failed'}]",
        )
        if execution_mode is ExecutionMode.GOOGLE_LIVE:
            message = "Booking created in your Google Calendar."
        elif inp.dispatch_to_n8n and self._enforce:
            message = (
                "Booking recorded locally — Google is not connected, "
                "so nothing was written to Google Calendar."
            )
        else:
            message = LOCAL_BOOKING_MESSAGE
        if sheets_configured:
            message = (
                f"{message} Google Sheets write FAILED: {SHEETS_UNAVAILABLE_ERROR}"
            )
        return CreatedBooking(
            execution_mode=execution_mode.value,
            booking=self._enrich(owner_id, booking),
            sheets_sync=sync,
            n8n_reply=None,
            message=message,
        )
