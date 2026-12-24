"""Unit: dashboard derivation edge cases Node parity depends on."""

from decimal import Decimal
from typing import Any

from app.domain.models import (
    Booking,
    BookingStatus,
    Client,
    ClientStatus,
    ExecutionMode,
    OwnerId,
    Quote,
    QuoteStatus,
    RateCardService,
)
from app.services.dashboard import DashboardService

OWNER = OwnerId("owner")


class _Repo:
    """Minimal list-only repository fake."""

    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def list(self, owner_id: OwnerId) -> list[Any]:
        return list(self._rows)


def _quote(**over: Any) -> Quote:
    base: dict[str, Any] = {
        "quote_id": "QT-2026-001",
        "created_at": "2026-11-04T16:15:00.000Z",
        "client_id": "CLI-001",
        "service_id": "SRV-01",
        "units": Decimal(1),
        "discount_pct": Decimal(0),
        "market_adj_usd": Decimal(0),
        "subtotal_usd": Decimal("100"),
        "tax_usd": Decimal(0),
        "total_usd": Decimal("1234.5"),
        "status": QuoteStatus.APPROVED,
        "valid_until": "2027-01-31",
        "doc_url": "",
        "notes": "",
        "execution_mode": ExecutionMode.DEMO,
        "sent_at": "2026-12-01T10:00:00.000Z",
        "approved_at": "2026-12-02T10:00:00.000Z",
    }
    return Quote(**{**base, **over})


def _client(**over: Any) -> Client:
    base: dict[str, Any] = {
        "client_id": "CLI-001",
        "full_name": "Probe Person",
        "company": "",
        "email": "probe@example.com",
        "phone": "",
        "timezone": "UTC",
        "preferred_currency": "USD",
        "status": ClientStatus.ACTIVE,
        "notes": "",
        "created_at": "2026-11-01T09:00:00.000Z",
    }
    return Client(**{**base, **over})


def _booking(**over: Any) -> Booking:
    base: dict[str, Any] = {
        "booking_id": "BK-2026-001",
        "quote_id": "QT-2026-001",
        "client_id": "CLI-001",
        "calendar_event_id": "evt",
        "start_iso": "2027-01-15T10:00:00.000Z",
        "end_iso": "2027-01-15T11:00:00.000Z",
        "timezone": "UTC",
        "meeting_type": "Kickoff Call",
        "status": BookingStatus.CONFIRMED,
        "deposit_paid": False,
        "notes": "",
        "created_at": "2026-12-03T10:00:00.000Z",
        "execution_mode": ExecutionMode.DEMO,
    }
    return Booking(**{**base, **over})


def _service(
    quotes: list[Quote],
    bookings: list[Booking] | None = None,
    clients: list[Client] | None = None,
) -> DashboardService:
    return DashboardService(
        _Repo(
            [
                RateCardService(
                    "SRV-01",
                    "Svc",
                    "Cat",
                    "unit",
                    Decimal(1),
                    Decimal(1),
                    Decimal(0),
                    Decimal(1),
                    True,
                )
            ]
        ),  # type: ignore[arg-type]
        _Repo(clients if clients is not None else [_client()]),  # type: ignore[arg-type]
        _Repo(quotes),  # type: ignore[arg-type]
        _Repo(bookings or []),  # type: ignore[arg-type]
    )


def test_analytics_buckets_each_event_in_its_own_month() -> None:
    """#16: created Nov; sent/approved/revenue Dec, not Nov."""
    result = _service([_quote()]).analytics(OWNER)
    assert result["monthly_performance"] == [
        {
            "month": "Nov 2026",
            "created": 1,
            "sent": 0,
            "approved": 0,
            "revenue_usd": 0,
        },
        {
            "month": "Dec 2026",
            "created": 0,
            "sent": 1,
            "approved": 1,
            "revenue_usd": 1234.5,
        },
    ]
    assert result["total_approved_revenue_usd"] == 1234.5


def test_analytics_unparseable_created_at_no_nan_bucket() -> None:
    """#16: no NaN-NaN bucket; sent/approved months still count."""
    result = _service([_quote(created_at="not-a-date")]).analytics(OWNER)
    months = [m["month"] for m in result["monthly_performance"]]
    assert months == ["Dec 2026"]
    assert result["monthly_performance"][0]["created"] == 0
    assert result["monthly_performance"][0]["approved"] == 1


def test_summary_upcoming_excludes_cancelled_and_past() -> None:
    """Upcoming is non-cancelled with start >= now, boundary incl."""
    now_ms = 1800007200000  # 2027-01-15T10:00:00.000Z
    bookings = [
        _booking(),
        _booking(booking_id="BK-2026-002", status=BookingStatus.CANCELLED),
        _booking(booking_id="BK-2026-003", start_iso="2027-01-15T09:59:59.999Z"),
        _booking(booking_id="BK-2026-004", start_iso="garbage"),
    ]
    summary = _service([_quote()], bookings).summary(OWNER, now_ms)
    assert summary["upcoming_bookings"] == 1
    assert summary["approved_revenue_usd"] == 1234.5


def test_activity_derivation_labels_and_money() -> None:
    """Empty company: bare name, no (); bare status for client."""
    events = _service([_quote()], [_booking()]).activity(OWNER)
    by_id = {e["id"]: e for e in events}
    assert by_id["act-client-CLI-001"]["detail"] == "Active"
    assert by_id["act-qc-QT-2026-001"]["detail"] == ("Probe Person · $1,234.50")
    assert by_id["act-qs-QT-2026-001"]["detail"] == ("Delivered to probe@example.com")
    assert by_id["act-bk-BK-2026-001"]["title"] == "Kickoff Call (Confirmed)"
    stamps = [e["timestamp"] for e in events]
    assert stamps == sorted(stamps, reverse=True)


def test_activity_dedupes_and_drops_unparseable() -> None:
    """Same type/resource/timestamp collapses; bad ts dropped."""
    dup = _client(created_at="2026-11-01T09:00:00.000Z")
    bad = _client(client_id="CLI-002", created_at="garbage")
    events = _service([], clients=[_client(), dup, bad]).activity(OWNER)
    assert [e["id"] for e in events] == ["act-client-CLI-001"]
