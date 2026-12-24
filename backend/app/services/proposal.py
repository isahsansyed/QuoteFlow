"""Proposal route logic — an honest stub, generation not built.

Unconfigured Google Docs answers 503 with prepared template
placeholders; configured (template + JSON or file service
account) answers 501 saying generation is not built yet. No URL
is ever fabricated. Building real Docs generation is its own
component in the integrations phase.
"""

from typing import Any

from app.core.clock import format_date
from app.core.constants import DataMode, ErrorCode
from app.core.exceptions import IntegrationError, NotFoundError
from app.domain.models import OwnerId, json_number
from app.repositories.base import (
    BookingRepository,
    ClientRepository,
    QuoteRepository,
    ServiceRepository,
)
from app.services.audit import AuditLog, AuditStatus

NOT_CONFIGURED_ERROR = (
    "Connect Google Docs in Integrations to generate proposal "
    "documents. Prepared template placeholders below without "
    "generating or displaying a document URL."
)
NOT_IMPLEMENTED_ERROR = (
    "Google Docs is configured, but proposal document generation "
    "is not built yet. Prepared template placeholders below "
    "without generating or displaying a document URL."
)


class ProposalService:
    """Placeholder preparation only; generation is not built."""

    def __init__(
        self,
        quotes: QuoteRepository,
        clients: ClientRepository,
        services: ServiceRepository,
        bookings: BookingRepository,
        audit: AuditLog | None = None,
    ) -> None:
        """Depend on protocols only; file today, Postgres later."""
        self._quotes = quotes
        self._clients = clients
        self._services = services
        self._bookings = bookings
        self._audit = audit

    def generate(
        self,
        owner_id: OwnerId,
        quote_id: str,
        docs_configured: bool,
        data_mode: DataMode = DataMode.DEMO,
    ) -> dict[str, Any]:
        """Node proposal handler: 404, else 503/501 with placeholders.

        Raises IntegrationError carrying the placeholders in details
        so the central handler emits the exact body and key order
        (ok, code, error, placeholders). Both branches audit.
        """
        quote = next(
            (
                q
                for q in self._quotes.list(owner_id)
                if q.quote_id.lower() == quote_id.lower()
            ),
            None,
        )
        if quote is None:
            raise NotFoundError(f'Quote "{quote_id}" not found.', include_code=False)
        client = next(
            (c for c in self._clients.list(owner_id) if c.client_id == quote.client_id),
            None,
        )
        service = next(
            (
                s
                for s in self._services.list(owner_id)
                if s.service_id == quote.service_id
            ),
            None,
        )
        booking = next(
            (b for b in self._bookings.list(owner_id) if b.quote_id == quote.quote_id),
            None,
        )
        placeholders = {
            "{{quote_id}}": quote.quote_id,
            "{{created_at}}": format_date(quote.created_at),
            "{{valid_until}}": format_date(quote.valid_until),
            "{{client_name}}": client.full_name if client else "",
            "{{company}}": client.company if client else "",
            "{{email}}": client.email if client else "",
            "{{timezone}}": client.timezone if client else "",
            "{{service_name}}": service.service_name if service else quote.service_id,
            "{{service_id}}": quote.service_id,
            "{{units}}": str(json_number(quote.units)),
            "{{unit_label}}": service.unit if service else "unit",
            "{{market_adj_usd}}": f"${quote.market_adj_usd:.2f}",
            "{{discount_pct}}": f"{json_number(quote.discount_pct)}%",
            "{{subtotal_usd}}": f"${quote.subtotal_usd:.2f}",
            "{{tax_rate_pct}}": (
                f"{json_number(service.tax_rate_pct) if service else 10}%"
            ),
            "{{tax_usd}}": f"${quote.tax_usd:.2f}",
            "{{total_usd}}": f"${quote.total_usd:.2f}",
            "{{market_notes}}": quote.market_notes
            or "No external market notes attached.",
            "{{start_iso}}": booking.start_iso if booking else "TBD",
            "{{end_iso}}": booking.end_iso if booking else "TBD",
            "{{meeting_type}}": booking.meeting_type if booking else "Kickoff Call",
            "{{booking_id}}": booking.booking_id if booking else "Pending",
        }
        if not docs_configured:
            if self._audit is not None:
                self._audit.record(
                    "generate_proposal",
                    "quote",
                    quote.quote_id,
                    AuditStatus.REJECTED,
                    data_mode,
                    "Google Docs proposal not configured — returned "
                    "placeholder preview without fabricating URL",
                )
            raise IntegrationError(
                NOT_CONFIGURED_ERROR,
                code=ErrorCode.GOOGLE_DOCS_NOT_CONFIGURED,
                status_code=503,
                details={"placeholders": placeholders},
            )
        if self._audit is not None:
            self._audit.record(
                "generate_proposal",
                "quote",
                quote.quote_id,
                AuditStatus.REJECTED,
                data_mode,
                "Google Docs configured but proposal generation not "
                "built yet — returned placeholder preview without "
                "fabricating URL",
            )
        raise IntegrationError(
            NOT_IMPLEMENTED_ERROR,
            code=ErrorCode.GOOGLE_DOCS_REQUIRES_FASTAPI_WORKER,
            status_code=501,
            details={"placeholders": placeholders},
        )
