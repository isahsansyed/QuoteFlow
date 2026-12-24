"""Dashboard summary/analytics/activity, derived as Node derives.

Node computes all three per request from the request's dataset
(seed for demo visitors, live workspace for a live request) and
activity is derived from records, never stored — so this service
derives too and ignores the stored ActivityRepository events.
Post-parity #16 fixed: analytics buckets created by created_at,
sent by sent_at and approved/revenue by approved_at (falling back
to created_at for legacy rows missing those stamps); a quote whose
relevant timestamp does not parse is left out of that monthly count
instead of a "NaN-NaN" bucket. Activity dedupes on
type|resource|timestamp and title|detail|timestamp, newest first,
limit 12, dropping events whose timestamp does not parse.
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.domain.models import (
    BookingStatus,
    OwnerId,
    QuoteStatus,
    json_number,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
)
from app.services.bookings import parse_instant_ms

ACTIVITY_LIMIT = 12
_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)  # fmt: skip


def _cents(value: Decimal) -> int | float:
    """Node Math.round(x * 100) / 100 on a Decimal total."""
    return json_number(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _money(value: Decimal) -> str:
    """Node `$${total.toLocaleString('en-US', {minimumFractionDigits: 2})}`."""
    return f"${value:,.2f}"


class DashboardService:
    """Dashboard slice: summary, analytics, derived activity."""

    def __init__(
        self,
        services: ServiceRepository,
        clients: ClientRepository,
        quotes: QuoteRepository,
        bookings: BookingRepository,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._services = services
        self._clients = clients
        self._quotes = quotes
        self._bookings = bookings

    def summary(self, owner_id: OwnerId, now_ms: int) -> dict[str, Any]:
        """Counts plus approved revenue; upcoming vs the given now."""
        services = self._services.list(owner_id)
        quotes = self._quotes.list(owner_id)
        upcoming = 0
        for booking in self._bookings.list(owner_id):
            start_ms = parse_instant_ms(booking.start_iso)
            if (
                booking.status != BookingStatus.CANCELLED
                and start_ms is not None
                and start_ms >= now_ms
            ):
                upcoming += 1
        return {
            "active_services": sum(s.active for s in services),
            "total_services": len(services),
            "total_clients": len(self._clients.list(owner_id)),
            "total_quotes": len(quotes),
            "quotes_sent": sum(q.status == QuoteStatus.SENT for q in quotes),
            "approved_quotes": sum(q.status == QuoteStatus.APPROVED for q in quotes),
            "upcoming_bookings": upcoming,
            "approved_revenue_usd": _cents(
                sum(
                    (q.total_usd for q in quotes if q.status == QuoteStatus.APPROVED),
                    Decimal(0),
                )
            ),
        }

    def analytics(self, owner_id: OwnerId) -> dict[str, Any]:
        """Monthly buckets; each event in its own month (#16)."""
        quotes = self._quotes.list(owner_id)
        buckets: dict[str, dict[str, Any]] = {}

        def bucket_for(stamp: str | None) -> dict[str, Any] | None:
            ms = parse_instant_ms(stamp) if stamp else None
            if ms is None:
                return None
            moment = datetime.fromtimestamp(ms / 1000, tz=UTC)
            key = f"{moment.year}-{moment.month:02d}"
            return buckets.setdefault(
                key,
                {
                    "month": f"{_MONTHS[moment.month - 1]} {moment.year}",
                    "created": 0,
                    "sent": 0,
                    "approved": 0,
                    "revenue": Decimal(0),
                },
            )

        for quote in quotes:
            created = bucket_for(quote.created_at)
            if created is not None:
                created["created"] += 1
            if quote.status in (QuoteStatus.SENT, QuoteStatus.APPROVED):
                sent = bucket_for(quote.sent_at or quote.created_at)
                if sent is not None:
                    sent["sent"] += 1
            if quote.status == QuoteStatus.APPROVED:
                approved = bucket_for(quote.approved_at or quote.created_at)
                if approved is not None:
                    approved["approved"] += 1
                    approved["revenue"] = Decimal(
                        str(_cents(approved["revenue"] + quote.total_usd))
                    )
        monthly = [
            {
                "month": buckets[key]["month"],
                "created": buckets[key]["created"],
                "sent": buckets[key]["sent"],
                "approved": buckets[key]["approved"],
                "revenue_usd": _cents(buckets[key]["revenue"]),
            }
            for key in sorted(buckets)
        ]
        return {
            "monthly_performance": monthly,
            "status_distribution": [
                {
                    "status": status.value,
                    "count": sum(q.status == status for q in quotes),
                }
                for status in (
                    QuoteStatus.DRAFT,
                    QuoteStatus.SENT,
                    QuoteStatus.APPROVED,
                )
            ],
            "total_approved_revenue_usd": _cents(
                sum(
                    (q.total_usd for q in quotes if q.status == QuoteStatus.APPROVED),
                    Decimal(0),
                )
            ),
        }

    def activity(self, owner_id: OwnerId) -> list[dict[str, Any]]:
        """Activity derived from records, deduped, newest first."""
        clients = self._clients.list(owner_id)
        by_id = {c.client_id: c for c in clients}
        events: list[dict[str, Any]] = []
        for client in clients:
            events.append(
                {
                    "id": f"act-client-{client.client_id}",
                    "type": "client_added",
                    "title": f"Client added: {client.full_name}",
                    "detail": (
                        f"{client.company} · {client.status.value}"
                        if client.company
                        else client.status.value
                    ),
                    "timestamp": client.created_at,
                    "resource_id": client.client_id,
                    "route": "/clients",
                }
            )
        for quote in self._quotes.list(owner_id):
            quote_client = by_id.get(quote.client_id)
            if quote_client and quote_client.company:
                label = f"{quote_client.full_name} ({quote_client.company})"
            elif quote_client:
                label = quote_client.full_name
            else:
                label = quote.client_id
            events.append(
                {
                    "id": f"act-qc-{quote.quote_id}",
                    "type": "quote_created",
                    "title": f"Quote {quote.quote_id} created",
                    "detail": f"{label} · {_money(quote.total_usd)}",
                    "timestamp": quote.created_at,
                    "resource_id": quote.quote_id,
                    "route": "/quotes",
                }
            )
            if quote.sent_at:
                events.append(
                    {
                        "id": f"act-qs-{quote.quote_id}",
                        "type": "quote_sent",
                        "title": f"Quote {quote.quote_id} sent",
                        "detail": "Delivered to "
                        + (
                            quote_client.email
                            if quote_client and quote_client.email
                            else label
                        ),
                        "timestamp": quote.sent_at,
                        "resource_id": quote.quote_id,
                        "route": "/quotes",
                    }
                )
            if quote.approved_at:
                events.append(
                    {
                        "id": f"act-qa-{quote.quote_id}",
                        "type": "quote_approved",
                        "title": f"Quote {quote.quote_id} approved",
                        "detail": f"{label} · {_money(quote.total_usd)}",
                        "timestamp": quote.approved_at,
                        "resource_id": quote.quote_id,
                        "route": "/quotes",
                    }
                )
        for booking in self._bookings.list(owner_id):
            booking_client = by_id.get(booking.client_id)
            events.append(
                {
                    "id": f"act-bk-{booking.booking_id}",
                    "type": "booking_confirmed",
                    "title": f"{booking.meeting_type} ({booking.status.value})",
                    "detail": (
                        booking_client.full_name
                        if booking_client and booking_client.full_name
                        else booking.client_id
                    )
                    + f" · {booking.quote_id}",
                    "timestamp": booking.created_at,
                    "resource_id": booking.booking_id,
                    "route": "/bookings",
                }
            )
        return _dedupe_and_sort(events)


def _dedupe_and_sort(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Node deduplicateAndSortActivity: two keys, stable, limit 12."""
    seen: set[str] = set()
    valid: list[tuple[int, dict[str, Any]]] = []
    for event in events:
        ts = parse_instant_ms(event["timestamp"])
        if ts is None:
            continue
        dedupe_key = f"{event['type']}|{event['resource_id'].lower()}|{ts}"
        content_key = (
            f"{event['title'].strip().lower()}|{event['detail'].strip().lower()}|{ts}"
        )
        if dedupe_key in seen or content_key in seen:
            continue
        seen.add(dedupe_key)
        seen.add(content_key)
        valid.append((ts, event))
    valid.sort(key=lambda item: -item[0])  # stable, as JS sort
    return [event for _ts, event in valid[:ACTIVITY_LIMIT]]
