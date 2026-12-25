"""Quote business logic over repository protocols (no HTTP/Pydantic).

Mirrors Node's quote routes: enriched list/get, deterministic
calculate preview, create (existing or inline new client), and
local status transitions. Proposal generation, email send, and
market research are separate components; Sheets/n8n dispatch report
honestly unavailable until the integrations component lands.
"""

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from app.core.clock import is_expired, now_iso
from app.core.constants import DataMode
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationFailed,
)
from app.domain.models import (
    Client,
    ExecutionMode,
    OwnerId,
    Quote,
    QuoteStatus,
    RateCardService,
    client_record,
    json_number,
    quote_record,
)
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
    SettingsRepository,
)
from app.services.audit import AuditLog, AuditStatus
from app.services.pricing import PricingInput, PricingResult, calculate_quote
from app.services.sheets import SHEETS_UNAVAILABLE_ERROR, sheets_sync_body

N8N_UNAVAILABLE_NOTE = (
    "Google Sheets was NOT updated (n8n dispatch is not available "
    "in the Python backend yet.). Saved locally in Demo Mode."
)
_ALLOWED_TRANSITIONS: dict[QuoteStatus, tuple[QuoteStatus, ...]] = {
    QuoteStatus.DRAFT: (QuoteStatus.SENT,),
    QuoteStatus.SENT: (QuoteStatus.DRAFT, QuoteStatus.APPROVED),
    QuoteStatus.APPROVED: (QuoteStatus.SENT,),
}


@dataclass(frozen=True)
class CreateQuoteInput:
    """Validated create fields; new_client is a domain client or None."""

    client_id: str | None
    new_client: Client | None
    service_id: str
    units: Decimal
    discount_pct: Decimal
    market_adj_usd: Decimal
    valid_until: str
    notes: str
    market_notes: str | None
    dispatch_to_n8n: bool


@dataclass(frozen=True)
class CreatedQuote:
    """Create outcome: enriched quote, calculation, sync reporting."""

    quote: dict[str, Any]
    calculation: dict[str, Any]
    sheets_sync: dict[str, Any]
    n8n_verification: str | None
    notice: str


def calculation_record(result: PricingResult) -> dict[str, Any]:
    """Calculation as Node's CalculationResult JSON, same order."""
    return {
        "base_rate_usd": json_number(result.base_rate_usd),
        "units": json_number(result.units),
        "base_amount_usd": json_number(result.base_amount_usd),
        "market_adj_usd": json_number(result.market_adj_usd),
        "gross_usd": json_number(result.gross_usd),
        "discount_pct": json_number(result.discount_pct),
        "discount_amt_usd": json_number(result.discount_amt_usd),
        "subtotal_usd": json_number(result.subtotal_usd),
        "tax_rate_pct": json_number(result.tax_rate_pct),
        "tax_usd": json_number(result.tax_usd),
        "total_usd": json_number(result.total_usd),
    }


class QuoteService:
    """Quotes slice: list/get/calculate/create/status (Node parity)."""

    def __init__(
        self,
        quotes: QuoteRepository,
        clients: ClientRepository,
        services: ServiceRepository,
        bookings: BookingRepository,
        settings: SettingsRepository,
        audit: AuditLog | None = None,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._quotes = quotes
        self._clients = clients
        self._services = services
        self._bookings = bookings
        self._settings = settings
        self._audit = audit or AuditLog()

    # -- reads ---------------------------------------------------------
    def list_quotes(
        self, owner_id: OwnerId, search: str, status: str
    ) -> list[dict[str, Any]]:
        """Enriched quotes; search/status filter exactly as Node."""
        needle = search.strip().lower()
        rows = [self._enrich(owner_id, q) for q in self._quotes.list(owner_id)]
        if needle:
            rows = [
                row
                for row in rows
                if needle in row["quote_id"].lower()
                or needle in row["client_name"].lower()
                or needle in row["client_company"].lower()
                or needle in row["service_name"].lower()
            ]
        if status in (QuoteStatus.DRAFT, QuoteStatus.SENT, QuoteStatus.APPROVED):
            rows = [row for row in rows if row["status"] == status]
        return rows

    def find(self, owner_id: OwnerId, quote_id: str) -> Quote:
        """Case-insensitive lookup; Node 404 shape when absent."""
        for quote in self._quotes.list(owner_id):
            if quote.quote_id.lower() == quote_id.lower():
                return quote
        raise NotFoundError(f'Quote "{quote_id}" not found.', include_code=False)

    def get_quote(self, owner_id: OwnerId, quote_id: str) -> dict[str, Any]:
        """One enriched quote (Node shape)."""
        return self._enrich(owner_id, self.find(owner_id, quote_id))

    def enrich_quote(self, owner_id: OwnerId, quote: Quote) -> dict[str, Any]:
        """Enriched record for an already-resolved quote (send flow)."""
        return self._enrich(owner_id, quote)

    def _enrich(self, owner_id: OwnerId, quote: Quote) -> dict[str, Any]:
        """Node enrichQuoteFrom fields, appended in Node's order."""
        client = self._clients.get(owner_id, quote.client_id)
        service = self._services.get(owner_id, quote.service_id)
        linked = next(
            (b for b in self._bookings.list(owner_id) if b.quote_id == quote.quote_id),
            None,
        )
        return {
            **quote_record(quote),
            "client_name": client.full_name if client else quote.client_id,
            "client_company": client.company if client else "",
            "client_email": client.email if client else "",
            "service_name": service.service_name if service else quote.service_id,
            "service_unit": service.unit if service else "unit",
            "base_rate_usd": json_number(service.base_rate_usd) if service else 0,
            "tax_rate_pct": json_number(service.tax_rate_pct) if service else 10,
            "is_expired": quote.status != QuoteStatus.APPROVED
            and is_expired(quote.valid_until),
            "booking_id": linked.booking_id if linked else None,
        }

    # -- calculate -----------------------------------------------------
    def _find_service(self, owner_id: OwnerId, service_id: str) -> RateCardService:
        """Case-insensitive service lookup; Node 404 shape."""
        for service in self._services.list(owner_id):
            if service.service_id.lower() == service_id.lower():
                return service
        raise NotFoundError(f'Service "{service_id}" not found.', include_code=False)

    def _calculate(
        self,
        owner_id: OwnerId,
        service: RateCardService,
        units: Decimal,
        discount_pct: Decimal,
        market_adj_usd: Decimal,
    ) -> PricingResult:
        """Pricing service with the owner's settings caps wired in."""
        quote_settings = self._settings.get(owner_id).quotes
        caps = quote_settings
        try:
            return calculate_quote(
                PricingInput(
                    base_rate_usd=service.base_rate_usd,
                    units=units,
                    min_units=service.min_units,
                    discount_pct=discount_pct,
                    market_adj_usd=market_adj_usd,
                    tax_rate_pct=(
                        quote_settings.default_tax_rate_pct
                        if quote_settings.default_tax_rate_pct is not None
                        else service.tax_rate_pct
                    ),
                    max_positive_adj_usd=caps.max_positive_market_adj_usd,
                    max_negative_adj_usd=caps.max_negative_market_adj_usd,
                )
            )
        except ValidationFailed as err:
            # Node calculator errors answer 422 with no code field.
            raise ValidationFailed(
                err.message, status_code=422, include_code=False
            ) from err

    def calculate(
        self,
        owner_id: OwnerId,
        service_id: str,
        units: Decimal,
        discount_pct: Decimal,
        market_adj_usd: Decimal,
    ) -> tuple[RateCardService, dict[str, Any]]:
        """Preview calculation; inactive services reject like create."""
        service = self._find_service(owner_id, service_id)
        if not service.active:
            raise ValidationFailed(
                f'Service "{service.service_id}" is inactive and cannot be quoted.',
                status_code=422,
                include_code=False,
            )
        result = self._calculate(owner_id, service, units, discount_pct, market_adj_usd)
        return service, calculation_record(result)

    # -- create --------------------------------------------------------
    def _resolve_client(
        self, owner_id: OwnerId, inp: CreateQuoteInput, sheets_configured: bool
    ) -> tuple[Client, str | None]:
        """Existing client, or inline-create one after calculation."""
        if inp.client_id:
            for client in self._clients.list(owner_id):
                if client.client_id.lower() == inp.client_id.lower():
                    return client, None
            raise NotFoundError(
                f'Client "{inp.client_id}" not found.', include_code=False
            )
        if inp.new_client is not None:
            for existing in self._clients.list(owner_id):
                if existing.email.lower() == inp.new_client.email.lower():
                    raise ConflictError(
                        f'Client with email "{inp.new_client.email}" already '
                        f"exists ({existing.client_id}). Select the existing "
                        "client instead.",
                        include_code=False,
                        details={"existing_client": client_record(existing)},
                    )
            created = self._clients.add(
                owner_id, replace(inp.new_client, created_at=now_iso())
            )
            client_error = (
                f'Client "{created.client_id}" Google Sheets write FAILED: '
                f"{SHEETS_UNAVAILABLE_ERROR}"
                if sheets_configured
                else None
            )
            return created, client_error
        raise ValidationFailed(
            "Either client_id or new_client details are required.",
            status_code=400,
            include_code=False,
        )

    def create_quote(
        self,
        owner_id: OwnerId,
        inp: CreateQuoteInput,
        sheets_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
    ) -> CreatedQuote:
        """Create a Draft quote with server-verified calculation."""
        service = self._find_service(owner_id, inp.service_id)
        if not service.active:
            raise ValidationFailed(
                f'Service "{service.service_id}" is inactive and cannot be quoted.',
                status_code=422,
                include_code=False,
            )
        # Calculate before persisting an inline client: a guardrail
        # rejection must not leave an orphan client or burn its ID.
        result = self._calculate(
            owner_id, service, inp.units, inp.discount_pct, inp.market_adj_usd
        )
        client, client_error = self._resolve_client(owner_id, inp, sheets_configured)
        quote = self._quotes.add(
            owner_id,
            Quote(
                quote_id="",
                created_at=now_iso(),
                client_id=client.client_id,
                service_id=service.service_id,
                units=result.units,
                discount_pct=result.discount_pct,
                market_adj_usd=result.market_adj_usd,
                subtotal_usd=result.subtotal_usd,
                tax_usd=result.tax_usd,
                total_usd=result.total_usd,
                status=QuoteStatus.DRAFT,
                valid_until=inp.valid_until,
                doc_url="",
                notes=inp.notes,
                execution_mode=ExecutionMode.DEMO,
                market_notes=inp.market_notes,
            ),
        )
        sync = sheets_sync_body(sheets_configured)
        if client_error and sync["ok"]:
            sync = {"ok": False, "synced": False, "error": client_error}
        live = data_mode is DataMode.LIVE
        if inp.dispatch_to_n8n:
            # n8n dispatch is a separate component; report honestly
            # in Node's failure shape instead of claiming a dispatch.
            base_notice = (
                "Saved to your workspace — n8n did NOT confirm Google Sheets update."
                if live
                else "Saved locally — n8n did NOT confirm Google Sheets "
                f"update. {N8N_UNAVAILABLE_NOTE}"
            )
            n8n_verification: str | None = N8N_UNAVAILABLE_NOTE
        else:
            base_notice = (
                "Saved to your workspace with server-verified "
                "deterministic calculation."
                if live
                else "Saved locally with server-verified deterministic "
                "calculation (n8n dispatch disabled)."
            )
            n8n_verification = None
        sheets_notice = (
            ""
            if not sheets_configured
            else f"Google Sheets write FAILED: {SHEETS_UNAVAILABLE_ERROR}"
        )
        notice = " ".join(
            part for part in (base_notice, client_error, sheets_notice) if part
        )
        # Fix #17: audit mode is the request's data mode, not a
        # hardcoded demo while execution is local.
        self._audit.record(
            "create_quote",
            "quote",
            quote.quote_id,
            AuditStatus.SUCCESS
            if sync["ok"] and not client_error
            else AuditStatus.ERROR,
            data_mode,
            f"Saved draft quote {quote.quote_id} "
            f"(${quote.total_usd:.2f}) for {client.full_name} "
            f"[mode={data_mode.value}, sheets="
            f"{'skipped' if sync.get('skipped') else 'failed'}]",
        )
        return CreatedQuote(
            quote=self._enrich(owner_id, quote),
            calculation=calculation_record(result),
            sheets_sync=sync,
            n8n_verification=n8n_verification,
            notice=notice,
        )

    # -- status --------------------------------------------------------
    def update_status(
        self,
        owner_id: OwnerId,
        quote_id: str,
        target: QuoteStatus,
        sheets_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
    ) -> tuple[dict[str, Any], dict[str, Any], str | None]:
        """Local status transition with Node's allowed-transition map."""
        current = self.find(owner_id, quote_id)
        if (
            current.status != target
            and target not in _ALLOWED_TRANSITIONS[current.status]
        ):
            raise ValidationFailed(
                f'Invalid status transition from "{current.status.value}" '
                f'to "{target.value}". Quotes must be marked Sent before '
                "Approved.",
                status_code=422,
                include_code=False,
            )
        now = now_iso()
        updated = self._quotes.update(
            owner_id,
            replace(
                current,
                status=target,
                sent_at=now
                if target is QuoteStatus.SENT and not current.sent_at
                else current.sent_at,
                approved_at=now
                if target is QuoteStatus.APPROVED
                else current.approved_at,
            ),
        )
        sync = sheets_sync_body(sheets_configured)
        notice = (
            None
            if sync["ok"]
            else f"Updated locally, but Google Sheets update FAILED: "
            f"{SHEETS_UNAVAILABLE_ERROR}"
        )
        suffix = "" if sync.get("skipped") else f" [sheets_err={sync.get('error')}]"
        self._audit.record(
            "update_quote_status",
            "quote",
            current.quote_id,
            AuditStatus.SUCCESS if sync["ok"] else AuditStatus.ERROR,
            data_mode,
            f"Quote {current.quote_id} moved from {current.status.value} "
            f"to {target.value}{suffix}",
        )
        return self._enrich(owner_id, updated), sync, notice
