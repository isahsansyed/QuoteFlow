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


def test_conflicts_keep_store_order_not_start_order() -> None:
    """Node filters the stored list; it does not sort conflicts."""
    later = _booking("BK-2", "2027-01-01T12:00:00.000Z", "2027-01-01T13:00:00.000Z")
    earlier = _booking("BK-1", "2027-01-01T10:00:00.000Z", "2027-01-01T11:00:00.000Z")
    conflicts = find_conflicts(
        [later, earlier], _ms("2027-01-01T09:00:00Z"), _ms("2027-01-01T14:00:00Z")
    )
    assert [b.booking_id for b in conflicts] == ["BK-2", "BK-1"]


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
