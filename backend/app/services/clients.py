"""Client business logic over repository protocols (no HTTP/Pydantic).

Mirrors Node's client routes: search/status filtering, quote/booking
counts, case-insensitive id lookup, duplicate-email conflicts, and
Sheets-sync reporting. Errors carry Node's exact messages and shapes.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.core.clock import now_iso
from app.core.exceptions import ConflictError, NotFoundError
from app.domain.models import (
    Booking,
    Client,
    ClientStatus,
    OwnerId,
    Quote,
    QuoteStatus,
    RateCardService,
    client_record,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
)

SHEETS_SKIPPED_NOTICE = (
    "Saved to local store. Configure Google Sheets credentials for live persistence."
)
SHEETS_UNAVAILABLE_ERROR = (
    "Google Sheets sync is not available in the Python backend yet."
)


def _json_number(value: Decimal) -> int | float:
    """Decimal -> JSON number as Node serialises it (2, not 2.0)."""
    return int(value) if value == value.to_integral_value() else float(value)


def _is_expired(valid_until: str) -> bool:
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


@dataclass(frozen=True)
class SheetsSync:
    """Outcome of the Sheets write Node attempts after a local save."""

    body: dict[str, Any]
    notice: str | None


def _sheets_sync(sheets_configured: bool, *, created: bool) -> SheetsSync:
    """Truthful sync report until the integrations component lands.

    Unconfigured matches Node's skipped result exactly. Configured
    cannot sync yet, so it reports failure honestly instead of
    claiming a sync that never happened (flagged deviation).
    """
    if not sheets_configured:
        return SheetsSync(
            body={"ok": True, "synced": False, "skipped": True},
            notice=SHEETS_SKIPPED_NOTICE if created else None,
        )
    verb = "write" if created else "update"
    return SheetsSync(
        body={"ok": False, "synced": False, "error": SHEETS_UNAVAILABLE_ERROR},
        notice=f"Saved locally, but Google Sheets {verb} FAILED: "
        f"{SHEETS_UNAVAILABLE_ERROR}",
    )


class ClientService:
    """Clients slice: list/get/create/update with Node parity."""

    def __init__(
        self,
        clients: ClientRepository,
        quotes: QuoteRepository,
        bookings: BookingRepository,
        services: ServiceRepository,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._clients = clients
        self._quotes = quotes
        self._bookings = bookings
        self._services = services

    def list_clients(
        self, owner_id: OwnerId, search: str, status: str
    ) -> list[dict[str, Any]]:
        """Filtered clients enriched with quote/booking counts."""
        needle = search.strip().lower()
        quotes = self._quotes.list(owner_id)
        bookings = self._bookings.list(owner_id)
        result = []
        for client in self._clients.list(owner_id):
            if needle and not any(
                needle in value.lower()
                for value in (
                    client.full_name,
                    client.company,
                    client.email,
                    client.client_id,
                )
            ):
                continue
            if status in (ClientStatus.ACTIVE, ClientStatus.LEAD) and (
                client.status != status
            ):
                continue
            result.append(
                {
                    "client": client,
                    "quotes_count": sum(
                        q.client_id == client.client_id for q in quotes
                    ),
                    "bookings_count": sum(
                        b.client_id == client.client_id for b in bookings
                    ),
                }
            )
        return result

    def find(self, owner_id: OwnerId, client_id: str) -> Client:
        """Case-insensitive lookup; Node 404 shape when absent."""
        for client in self._clients.list(owner_id):
            if client.client_id.lower() == client_id.lower():
                return client
        raise NotFoundError(f'Client "{client_id}" not found.', include_code=False)

    def get_client(
        self, owner_id: OwnerId, client_id: str
    ) -> tuple[Client, list[dict[str, Any]], list[dict[str, Any]]]:
        """One client with enriched quotes and bookings (Node shape)."""
        client = self.find(owner_id, client_id)
        services = {s.service_id: s for s in self._services.list(owner_id)}
        bookings = self._bookings.list(owner_id)
        quotes = [
            self._enrich_quote(q, client, services, bookings)
            for q in self._quotes.list(owner_id)
            if q.client_id == client.client_id
        ]
        enriched_bookings = [
            self._enrich_booking(b, client, owner_id)
            for b in bookings
            if b.client_id == client.client_id
        ]
        return client, quotes, enriched_bookings

    def _enrich_quote(
        self,
        quote: Quote,
        client: Client,
        services: dict[str, RateCardService],
        bookings: list[Booking],
    ) -> dict[str, Any]:
        """Node enrichQuoteFrom fields, appended in Node's order."""
        service = services.get(quote.service_id)
        linked = next((b for b in bookings if b.quote_id == quote.quote_id), None)
        return {
            "quote_id": quote.quote_id,
            "created_at": quote.created_at,
            "client_id": quote.client_id,
            "service_id": quote.service_id,
            "units": _json_number(quote.units),
            "discount_pct": _json_number(quote.discount_pct),
            "market_adj_usd": _json_number(quote.market_adj_usd),
            "subtotal_usd": _json_number(quote.subtotal_usd),
            "tax_usd": _json_number(quote.tax_usd),
            "total_usd": _json_number(quote.total_usd),
            "status": quote.status.value,
            "valid_until": quote.valid_until,
            "doc_url": quote.doc_url,
            "notes": quote.notes,
            **({"market_notes": quote.market_notes} if quote.market_notes else {}),
            **({"sent_at": quote.sent_at} if quote.sent_at else {}),
            **({"approved_at": quote.approved_at} if quote.approved_at else {}),
            "execution_mode": quote.execution_mode.value,
            "client_name": client.full_name,
            "client_company": client.company,
            "client_email": client.email,
            "service_name": service.service_name if service else quote.service_id,
            "service_unit": service.unit if service else "unit",
            "base_rate_usd": _json_number(service.base_rate_usd) if service else 0,
            "tax_rate_pct": _json_number(service.tax_rate_pct) if service else 10,
            "is_expired": quote.status != QuoteStatus.APPROVED
            and _is_expired(quote.valid_until),
            "booking_id": linked.booking_id if linked else None,
        }

    def _enrich_booking(
        self, booking: Booking, client: Client, owner_id: OwnerId
    ) -> dict[str, Any]:
        """Node enrichBookingFrom fields, appended in Node's order."""
        quote = self._quotes.get(owner_id, booking.quote_id)
        return {
            "booking_id": booking.booking_id,
            "quote_id": booking.quote_id,
            "client_id": booking.client_id,
            "calendar_event_id": booking.calendar_event_id,
            "start_iso": booking.start_iso,
            "end_iso": booking.end_iso,
            "timezone": booking.timezone,
            "meeting_type": booking.meeting_type,
            "status": booking.status.value,
            "deposit_paid": booking.deposit_paid,
            "notes": booking.notes,
            "created_at": booking.created_at,
            "execution_mode": booking.execution_mode.value,
            "client_name": client.full_name,
            "client_company": client.company,
            "client_email": client.email,
            "quote_total_usd": _json_number(quote.total_usd) if quote else None,
            "quote_status": quote.status.value if quote else None,
        }

    def create_client(
        self, owner_id: OwnerId, client: Client, sheets_configured: bool
    ) -> tuple[Client, SheetsSync]:
        """Insert, rejecting duplicate emails as Node does (409)."""
        for existing in self._clients.list(owner_id):
            if existing.email.lower() == client.email.lower():
                raise ConflictError(
                    f'A client with email "{client.email}" already exists '
                    f"({existing.client_id}).",
                    include_code=False,
                    details={"existing_client": client_record(existing)},
                )
        created = self._clients.add(owner_id, replace(client, created_at=now_iso()))
        return created, _sheets_sync(sheets_configured, created=True)

    def update_client(
        self,
        owner_id: OwnerId,
        client_id: str,
        changes: dict[str, Any],
        sheets_configured: bool,
    ) -> tuple[Client, SheetsSync]:
        """Apply validated changes; duplicate email conflicts (409)."""
        existing = self.find(owner_id, client_id)
        email = changes.get("email")
        if email:
            for other in self._clients.list(owner_id):
                if (
                    other.client_id != existing.client_id
                    and other.email.lower() == str(email).lower()
                ):
                    raise ConflictError(
                        f"Another client ({other.client_id}) already uses "
                        f'email "{email}".',
                        include_code=False,
                    )
        if "status" in changes:
            changes = {**changes, "status": ClientStatus(str(changes["status"]))}
        updated = self._clients.update(owner_id, replace(existing, **changes))
        return updated, _sheets_sync(sheets_configured, created=False)
