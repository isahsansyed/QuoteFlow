"""Quotes endpoints — thin routes over QuoteService (Node parity).

Reads and calculate are demo-readable; create/status/proposal/send
require live access. Send is async because it waits on the n8n
Gmail workflow (decision #5); the rest do work and wait on nothing.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    body_or_empty,
    get_audit,
    get_confirmations,
    get_google_service,
    get_idempotency,
    get_integrations,
    get_owner,
    get_plan_gate,
    get_read_mode,
    get_store,
)
from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import mode_for_owner, require_live_access
from app.domain.models import OwnerId, QuoteStatus, service_record
from app.repositories.base import WorkspaceStore
from app.schemas.clients import client_from_create
from app.schemas.quote_send import parse_send_quote
from app.schemas.quotes import (
    parse_calculate_quote,
    parse_create_quote,
    parse_update_quote_status,
)
from app.services.audit import AuditLog
from app.services.confirmations import ConfirmationService
from app.services.google_oauth import GoogleOAuthService
from app.services.idempotency import IdempotencyStore
from app.services.integrations import IntegrationsService
from app.services.plan_gate import PlanGate
from app.services.proposal import ProposalService
from app.services.quote_send import QuoteSendService, SendQuoteInput
from app.services.quotes import CreateQuoteInput, QuoteService

router = APIRouter(tags=["quotes"])


def _service(store: WorkspaceStore, audit: AuditLog | None = None) -> QuoteService:
    """Wire the service to the store's repositories."""
    return QuoteService(
        store.quotes,
        store.clients,
        store.services,
        store.bookings,
        store.settings,
        audit,
    )


@router.get("/quotes")
def list_quotes(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    search: str = "",
    status: str = "all",
) -> dict[str, Any]:
    """List enriched quotes; search/status filter as Node does."""
    rows = _service(store).list_quotes(owner_id, search, status.strip())
    return {"ok": True, "data_mode": mode.value, "quotes": rows}


@router.get("/quotes/{quote_id}")
def get_quote(
    quote_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One enriched quote by id (case-insensitive, Node parity)."""
    quote = _service(store).get_quote(owner_id, quote_id)
    return {"ok": True, "data_mode": mode.value, "quote": quote}


@router.post("/quotes/calculate")
def calculate_quote(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Deterministic preview; demo-readable like Node."""
    parsed = parse_calculate_quote(payload)
    service, calculation = _service(store).calculate(
        owner_id,
        parsed.service_id,
        parsed.units,
        parsed.discount_pct,
        parsed.market_adj_usd,
    )
    return {
        "ok": True,
        "data_mode": mode.value,
        "service": service_record(service),
        "calculation": calculation,
    }


@router.post("/quotes", status_code=201)
def create_quote(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    payload: Annotated[Any, Body()] = None,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Create a Draft quote (live only); Idempotency-Key replays."""
    cached = idempotency.begin(
        "create_quote",
        idempotency_key,
        "A duplicate quote creation request with this "
        "Idempotency-Key is already in progress.",
        payload,
    )
    if cached is not None:
        return JSONResponse(status_code=cached.status_code, content=cached.body)
    try:
        if gate is not None:
            from datetime import UTC, datetime

            month = datetime.now(UTC).strftime("%Y-%m")
            gate.check_limit(
                "quotes_per_month",
                sum(
                    1
                    for q in store.quotes.list(owner_id)
                    if q.created_at.startswith(month)
                ),
            )
        parsed = parse_create_quote(payload)
        created = _service(store, audit).create_quote(
            owner_id,
            CreateQuoteInput(
                client_id=parsed.client_id,
                new_client=(
                    client_from_create(parsed.new_client, created_at="")
                    if parsed.new_client is not None
                    else None
                ),
                service_id=parsed.service_id,
                units=parsed.units,
                discount_pct=parsed.discount_pct,
                market_adj_usd=parsed.market_adj_usd,
                valid_until=parsed.valid_until,
                notes=parsed.notes,
                market_notes=parsed.market_notes,
                dispatch_to_n8n=parsed.dispatch_to_n8n,
            ),
            settings.sheets_configured,
            mode_for_owner(owner_id, settings),
        )
        body: dict[str, Any] = {
            "ok": True,
            "data_mode": mode_for_owner(owner_id, settings).value,
            "execution_mode": "demo",
            "quote": created.quote,
            "calculation": created.calculation,
            "sheets_sync": created.sheets_sync,
        }
        if created.n8n_verification is not None:
            body["n8n_verification"] = created.n8n_verification
        body["notice"] = created.notice
        idempotency.save("create_quote", idempotency_key, 201, body)
        return JSONResponse(status_code=201, content=body)
    finally:
        idempotency.release("create_quote", idempotency_key)


@router.patch("/quotes/{quote_id}/status")
def update_quote_status(
    quote_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Local status transition (live only); Node 404s before parsing."""
    service = _service(store, audit)
    service.find(owner_id, quote_id)  # Node checks existence first
    parsed = parse_update_quote_status(payload)
    quote, sync, notice = service.update_status(
        owner_id,
        quote_id,
        QuoteStatus(parsed.status),
        settings.sheets_configured,
        mode_for_owner(owner_id, settings),
    )
    body: dict[str, Any] = {
        "ok": True,
        "data_mode": mode_for_owner(owner_id, settings).value,
        "quote": quote,
        "sheets_sync": sync,
    }
    if notice is not None:  # Node omits notice when sync is ok/skipped
        body["notice"] = notice
    return body


@router.post("/quotes/{quote_id}/proposal")
def generate_proposal(
    quote_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
) -> dict[str, Any]:
    """Proposal stub (live only): always 503/501, never a fake URL.

    The service raises with Node's exact body; the return annotation
    only satisfies FastAPI — no success path exists in Node either.
    """
    service = ProposalService(
        store.quotes, store.clients, store.services, store.bookings, audit
    )
    return service.generate(
        owner_id, quote_id, settings.docs_configured, mode_for_owner(owner_id, settings)
    )


@router.post("/quotes/{quote_id}/send")
async def send_quote(
    quote_id: str,
    request: Request,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency)],
    confirmations: Annotated[ConfirmationService, Depends(get_confirmations)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    google: Annotated[GoogleOAuthService, Depends(get_google_service)],
    payload: Annotated[Any, Body()] = None,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Send a quote email (live only); Gmail if connected, else n8n.

    Guard, then idempotency replay/lock, then quote 404, then schema,
    then token consumption inside the service. Only a confirmed
    success is cached for replay; failures may retry with a new token.
    """
    cached = idempotency.begin(
        "send_quote_email",
        idempotency_key,
        "A duplicate send-email request with this "
        "Idempotency-Key is already in progress.",
        {"quote_id": quote_id, "body": body_or_empty(request, payload)},
    )
    if cached is not None:
        return JSONResponse(status_code=cached.status_code, content=cached.body)
    try:
        service = QuoteSendService(
            _service(store, audit),
            store.quotes,
            store.bookings,
            confirmations,
            integrations,
            audit,
            settings_repo=store.settings,
            enforce_owner_rules=gate is not None,
            signature_allowed=(
                gate.is_enabled("custom_branding") if gate is not None else True
            ),
            google=google if gate is not None else None,
        )
        quote = service.find(owner_id, quote_id)  # Node 404s before parsing
        parsed = parse_send_quote(body_or_empty(request, payload))
        body = await service.send(
            owner_id,
            quote,
            SendQuoteInput(
                confirmation_token=parsed.confirmation_token,
                verification_code=parsed.verification_code,
                recipient_email=parsed.recipient_email,
                subject=parsed.subject,
                custom_message=parsed.custom_message,
                dispatch_to_n8n=parsed.dispatch_to_n8n,
            ),
            settings,
        )
        idempotency.save("send_quote_email", idempotency_key, 200, body)
        return JSONResponse(status_code=200, content=body)
    finally:
        idempotency.release("send_quote_email", idempotency_key)
