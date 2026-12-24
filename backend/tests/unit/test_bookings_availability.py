"""Unit tests for pure booking availability overlap logic."""

from app.domain.models import Booking, BookingStatus, ExecutionMode
from app.services.bookings import find_conflicts, parse_instant_ms


def _booking(
    booking_id: str,
    start_iso: str,
    end_iso: str,
    status: BookingStatus = BookingStatus.CONFIRMED,
) -> Booking:
    """Minimal booking for overlap checks."""
    return Booking(
        booking_id=booking_id,
        quote_id="QT-2026-001",
        client_id="CLI-001",
        calendar_event_id="demo-event",
        start_iso=start_iso,
        end_iso=end_iso,
        timezone="UTC",
        meeting_type="Call",
        status=status,
        deposit_paid=False,
        notes="",
        created_at="2026-12-01T00:00:00.000Z",
        execution_mode=ExecutionMode.DEMO,
    )


def _ms(value: str) -> int:
    """Parse or fail the test loudly."""
    parsed = parse_instant_ms(value)
    assert parsed is not None
    return parsed


def test_touching_slots_do_not_conflict() -> None:
    """End == start on either side is open (strict comparisons)."""
    booking = _booking("BK-1", "2027-01-01T10:00:00.000Z", "2027-01-01T11:00:00.000Z")
    assert (
        find_conflicts(
            [booking], _ms("2027-01-01T09:00:00Z"), _ms("2027-01-01T10:00:00Z")
        )
        == []
    )
    assert (
        find_conflicts(
            [booking], _ms("2027-01-01T11:00:00Z"), _ms("2027-01-01T12:00:00Z")
        )
        == []
    )


def test_one_millisecond_overlap_conflicts() -> None:
    """Comparison precision is milliseconds, as JS Date getTime."""
    booking = _booking("BK-1", "2027-01-01T10:00:00.000Z", "2027-01-01T11:00:00.000Z")
    conflicts = find_conflicts(
        [booking],
        _ms("2027-01-01T10:59:59.999Z"),
        _ms("2027-01-01T11:30:00.000Z"),
    )
    assert [b.booking_id for b in conflicts] == ["BK-1"]


def test_cancelled_and_invalid_bookings_are_ignored() -> None:
    """Node skips Cancelled and unparseable stored dates."""
    cancelled = _booking(
        "BK-1",
        "2027-01-01T10:00:00.000Z",
        "2027-01-01T11:00:00.000Z",
        BookingStatus.CANCELLED,
    )
    invalid = _booking("BK-2", "not-a-date", "also-not-a-date")
    pending = _booking(
        "BK-3",
        "2027-01-01T10:00:00.000Z",
        "2027-01-01T11:00:00.000Z",
        BookingStatus.PENDING,
    )
    conflicts = find_conflicts(
        [cancelled, invalid, pending],
        _ms("2027-01-01T10:30:00Z"),
        _ms("2027-01-01T10:45:00Z"),
    )
    assert [b.booking_id for b in conflicts] == ["BK-3"]


def test_conflicts_sorted_by_start_not_store_order() -> None:
    """Fix #9: conflicts come back chronologically."""
    later = _booking("BK-2", "2027-01-01T12:00:00.000Z", "2027-01-01T13:00:00.000Z")
    earlier = _booking("BK-1", "2027-01-01T10:00:00.000Z", "2027-01-01T11:00:00.000Z")
    conflicts = find_conflicts(
        [later, earlier], _ms("2027-01-01T09:00:00Z"), _ms("2027-01-01T14:00:00Z")
    )
    assert [b.booking_id for b in conflicts] == ["BK-1", "BK-2"]


def test_offsets_compare_as_absolute_instants() -> None:
    """Stored offset times overlap the same UTC window."""
    booking = _booking("BK-1", "2027-01-01T15:00:00+05:00", "2027-01-01T16:00:00+05:00")
    assert parse_instant_ms(booking.start_iso) == _ms("2027-01-01T10:00:00Z")
    conflicts = find_conflicts(
        [booking], _ms("2027-01-01T10:30:00Z"), _ms("2027-01-01T10:45:00Z")
    )
    assert [b.booking_id for b in conflicts] == ["BK-1"]


def test_parse_instant_rejects_impossible_values() -> None:
    """Impossible calendar/clock values do not parse."""
    assert parse_instant_ms("2027-02-30T10:00:00Z") is None
    assert parse_instant_ms("2027-01-01T24:00:00Z") is None
    assert parse_instant_ms("2027-01-01T10:00:00+24:00") is None
    assert parse_instant_ms("garbage") is None


def test_create_without_any_client_404s_before_token_consume() -> None:
    """Quote's client deleted: 404 before token consume, token kept."""
    from dataclasses import replace

    import pytest

    from app.core.exceptions import NotFoundError
    from app.domain.models import OwnerId
    from app.repositories.seed import SEED_CLIENTS, SEED_QUOTES
    from app.services.bookings import BookingService, CreateBookingInput
    from app.services.confirmations import ConfirmationAction, ConfirmationService

    class _Repo:
        """Minimal list repository for service unit tests."""

        def __init__(self, records: list) -> None:
            self.records = records

        def list(self, owner_id: OwnerId) -> list:
            return list(self.records)

        def get(self, owner_id: OwnerId, record_id: str):
            return (
                next((r for r in self.records if r.client_id == record_id), None)
                if self.records and hasattr(self.records[0], "client_id")
                else None
            )

        def add(self, owner_id: OwnerId, record):
            record = replace(record, booking_id="BK-2027-001")
            self.records.append(record)
            return record

    confirmations = ConfirmationService()
    payload = {
        "quote_id": "QT-2026-001",
        "client_email": "elena@northstarlogistics.example",
        "start_iso": "2027-02-01T10:00:00.000Z",
        "end_iso": "2027-02-01T11:00:00.000Z",
        "timezone": "Asia/Karachi",
        "meeting_type": "Kickoff Call",
        "client_id": None,
        "deposit_paid": False,
        "notes": "",
        "dispatch_to_n8n": False,
    }
    issued = confirmations.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, payload)
    clients = _Repo([])
    service = BookingService(
        _Repo([]), clients, _Repo(list(SEED_QUOTES)), confirmations
    )
    inp = CreateBookingInput(
        confirmation_token=issued.confirmation_token,
        client_id=None,
        client_email=payload["client_email"],
        quote_id=payload["quote_id"],
        start_iso=payload["start_iso"],
        end_iso=payload["end_iso"],
        timezone=payload["timezone"],
        meeting_type=payload["meeting_type"],
        deposit_paid=False,
        notes="",
        dispatch_to_n8n=False,
    )
    with pytest.raises(NotFoundError, match="No client found matching"):
        service.create_booking(OwnerId("owner"), inp, sheets_configured=False)
    # Token was not consumed: restoring the client lets it succeed.
    clients.records = list(SEED_CLIENTS)
    created = service.create_booking(OwnerId("owner"), inp, sheets_configured=False)
    assert created.booking["client_id"] == "CLI-001"


def test_timezone_contract_offsets_and_iana_names() -> None:
    """Fix #7: offsets accepted as instants, bogus zones rejected."""
    import re

    import pytest

    from app.core.exceptions import ValidationFailed
    from app.schemas.bookings import parse_availability

    ok = parse_availability(
        {
            "start_iso": "2027-01-01T15:00:00+05:00",
            "end_iso": "2027-01-01T11:00:00Z",
            "timezone": " Asia/Karachi ",
        }
    )
    assert ok.timezone == "Asia/Karachi"
    assert parse_instant_ms(ok.start_iso) == _ms("2027-01-01T10:00:00Z")
    for payload, message in [
        (
            {
                "start_iso": "2027-01-01T10:00:00Z",
                "end_iso": "2027-01-01T11:00:00Z",
                "timezone": "Not/AZone",
            },
            'Invalid timezone "Not/AZone"',
        ),
        (
            {
                "start_iso": "2027-01-01T15:00:00+0500",
                "end_iso": "2027-01-01T11:00:00Z",
                "timezone": "Asia/Karachi",
            },
            "Invalid ISO datetime",
        ),
        (
            {
                "start_iso": "2027-01-01T10:00:00+24:00",
                "end_iso": "2027-01-02T11:00:00Z",
                "timezone": "UTC",
            },
            "Invalid ISO datetime",
        ),
    ]:
        with pytest.raises(ValidationFailed, match=re.escape(message)):
            parse_availability(payload)


def test_list_filters_sort_and_invalid_start_placement() -> None:
    """Fix #8: filters work, invalid starts sort last both ways."""
    import pytest

    from app.core.exceptions import ValidationFailed
    from app.domain.models import OwnerId
    from app.repositories.seed import SEED_BOOKINGS, SEED_CLIENTS, SEED_QUOTES
    from app.services.bookings import BookingService

    class _Repo:
        def __init__(self, records: list) -> None:
            self.records = records

        def list(self, owner_id: OwnerId) -> list:
            return list(self.records)

        def get(self, owner_id: OwnerId, record_id: str):
            key = (
                "client_id"
                if self.records and hasattr(self.records[0], "full_name")
                else "quote_id"
            )
            return next((r for r in self.records if getattr(r, key) == record_id), None)

    from dataclasses import replace

    broken = replace(
        _booking("BK-9", "not-a-date", "also-bad"),
        client_id="CLI-999",
        quote_id="QT-999",
    )
    service = BookingService(
        _Repo([broken, *SEED_BOOKINGS]),
        _Repo(list(SEED_CLIENTS)),
        _Repo(list(SEED_QUOTES)),
    )
    owner = OwnerId("owner")
    ids = lambda rows: [r["booking_id"] for r in rows]  # noqa: E731
    assert ids(service.list_bookings(owner))[-1] == "BK-9"
    assert ids(service.list_bookings(owner, sort="desc"))[-1] == "BK-9"
    assert ids(service.list_bookings(owner, status="PENDING")) == ["BK-2026-002"]
    assert ids(service.list_bookings(owner, client_id="cli-005")) == ["BK-2026-002"]
    assert ids(service.list_bookings(owner, search="northstar")) == ["BK-2026-001"]
    assert ids(
        service.list_bookings(owner, date_from="2026-12-24", date_to="2026-12-24")
    ) == ["BK-2026-002"]
    for kwargs in (
        {"status": "Nope"},
        {"sort": "sideways"},
        {"date_from": "garbage"},
        {"date_from": "2027-01-02", "date_to": "2027-01-01"},
    ):
        with pytest.raises(ValidationFailed):
            service.list_bookings(owner, **kwargs)


def test_local_event_ids_unique_and_collision_checked() -> None:
    """Fix #13: same-millisecond ids differ; stored ids are skipped."""
    import re

    from app.services.bookings import _local_event_id

    ids = {_local_event_id(set()) for _ in range(50)}
    assert len(ids) == 50
    assert all(re.fullmatch(r"local-event-[0-9a-z]+-\d+", i) for i in ids)
    assert _local_event_id(ids) not in ids
