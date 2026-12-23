"""Client business logic over repository protocols (no HTTP/Pydantic).

Mirrors Node's client routes: search/status filtering, quote/booking
counts, case-insensitive id lookup, duplicate-email conflicts, and
Sheets-sync reporting. Errors carry Node's exact messages and shapes.
"""

from dataclasses import dataclass, replace
from typing import Any

from app.core.clock import is_expired, now_iso
from app.core.constants import DataMode
from app.core.exceptions import ConflictError, NotFoundError
from app.domain.models import (
    Booking,
    Client,
    ClientStatus,
    OwnerId,
    Quote,
    QuoteStatus,
    RateCardService,
    booking_record,
    client_record,
    json_number,
    quote_record,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
)
from app.services.audit import AuditLog, AuditStatus
from app.services.sheets import SHEETS_UNAVAILABLE_ERROR, sheets_sync_body

SHEETS_SKIPPED_NOTICE = (
    "Saved to local store. Configure Google Sheets credentials for live persistence."
)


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
            body=sheets_sync_body(False),
            notice=SHEETS_SKIPPED_NOTICE if created else None,
        )
    verb = "write" if created else "update"
    return SheetsSync(
        body=sheets_sync_body(True),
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
        audit: AuditLog | None = None,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._clients = clients
        self._quotes = quotes
        self._bookings = bookings
        self._services = services
        self._audit = audit or AuditLog()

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
            **quote_record(quote),
            "client_name": client.full_name,
            "client_company": client.company,
            "client_email": client.email,
            "service_name": service.service_name if service else quote.service_id,
            "service_unit": service.unit if service else "unit",
            "base_rate_usd": json_number(service.base_rate_usd) if service else 0,
            "tax_rate_pct": json_number(service.tax_rate_pct) if service else 10,
            "is_expired": quote.status != QuoteStatus.APPROVED
            and is_expired(quote.valid_until),
            "booking_id": linked.booking_id if linked else None,
        }

    def _enrich_booking(
        self, booking: Booking, client: Client, owner_id: OwnerId
    ) -> dict[str, Any]:
        """Node enrichBookingFrom fields, appended in Node's order."""
        quote = self._quotes.get(owner_id, booking.quote_id)
        return {
            **booking_record(booking),
            "client_name": client.full_name,
            "client_company": client.company,
            "client_email": client.email,
            "quote_total_usd": json_number(quote.total_usd) if quote else None,
            "quote_status": quote.status.value if quote else None,
        }

    def _audit_write(
        self,
        action: str,
        client: Client,
        sync: SheetsSync,
        verb: str,
        data_mode: DataMode,
    ) -> None:
        """Node create/update_client audit entry (synced unreachable)."""
        if sync.body.get("skipped"):
            summary = f"{verb} client {client.full_name} locally"
        else:
            summary = (
                f"{verb} client {client.full_name} locally; "
                f"Google Sheets write FAILED: {sync.body.get('error')}"
            )
        self._audit.record(
            action,
            "client",
            client.client_id,
            AuditStatus.SUCCESS if sync.body["ok"] else AuditStatus.ERROR,
            data_mode,
            summary,
        )

    def create_client(
        self,
        owner_id: OwnerId,
        client: Client,
        sheets_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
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
        sync = _sheets_sync(sheets_configured, created=True)
        self._audit_write("create_client", created, sync, "Created", data_mode)
        return created, sync

    def update_client(
        self,
        owner_id: OwnerId,
        client_id: str,
        changes: dict[str, Any],
        sheets_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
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
        sync = _sheets_sync(sheets_configured, created=False)
        self._audit_write("update_client", updated, sync, "Updated", data_mode)
        return updated, sync
