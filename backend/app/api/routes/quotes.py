"""Quotes endpoints — thin routes over QuoteService (Node parity).

Reads and calculate are demo-readable; create/status require live
access. Sync endpoints: they do work and wait on nothing (doc §2).
Proposal/send/research routes are separate components, not here.
"""

import threading
import time
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Request
from fastapi.responses import JSONResponse

from app.api.deps import get_owner, get_read_mode, get_store
from app.core.config import Settings, get_settings
from app.core.constants import DataMode, ErrorCode
from app.core.exceptions import ConflictError
from app.core.security import require_live_access
from app.domain.models import OwnerId, QuoteStatus, service_record
from app.repositories.file_store import FileStore
from app.schemas.clients import client_from_create
from app.schemas.quotes import (
    parse_calculate_quote,
    parse_create_quote,
    parse_update_quote_status,
)
from app.services.quotes import CreateQuoteInput, QuoteService

router = APIRouter(tags=["quotes"])

_IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60


def _service(store: FileStore) -> QuoteService:
    """Wire the service to the store's repositories."""
    return QuoteService(
        store.quotes, store.clients, store.services, store.bookings, store.settings
    )


@router.get("/quotes")
def list_quotes(
    store: Annotated[FileStore, Depends(get_store)],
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
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One enriched quote by id (case-insensitive, Node parity)."""
    quote = _service(store).get_quote(owner_id, quote_id)
    return {"ok": True, "data_mode": mode.value, "quote": quote}


@router.post("/quotes/calculate")
def calculate_quote(
    store: Annotated[FileStore, Depends(get_store)],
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


def _idempotency_state(request: Request) -> tuple[threading.Lock, dict[str, Any]]:
    """App-wide idempotency cache + in-flight set (Node in-memory)."""
    state = request.app.state
    if not hasattr(state, "idempotency_lock"):
        state.idempotency_lock = threading.Lock()
        state.idempotency_cache = {}
        state.idempotency_in_flight = set()
    return state.idempotency_lock, state.idempotency_cache


@router.post("/quotes", status_code=201)
def create_quote(
    request: Request,
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[Any, Body()] = None,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Create a Draft quote (live only); Idempotency-Key replays."""
    lock, cache = _idempotency_state(request)
    cache_key = f"create_quote:{idempotency_key}" if idempotency_key else None
    if cache_key:
        with lock:
            cached = cache.get(cache_key)
            if cached and time.time() - cached[0] < _IDEMPOTENCY_TTL_SECONDS:
                return JSONResponse(status_code=cached[1], content=cached[2])
            if cache_key in request.app.state.idempotency_in_flight:
                raise ConflictError(
                    "A duplicate quote creation request with this "
                    "Idempotency-Key is already in progress.",
                    code=ErrorCode.REQUEST_IN_PROGRESS,
                )
            request.app.state.idempotency_in_flight.add(cache_key)
    try:
        parsed = parse_create_quote(payload)
        created = _service(store).create_quote(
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
        )
        body: dict[str, Any] = {
            "ok": True,
            "data_mode": settings.data_mode.value,
            "execution_mode": "demo",
            "quote": created.quote,
            "calculation": created.calculation,
            "sheets_sync": created.sheets_sync,
        }
        if created.n8n_verification is not None:
            body["n8n_verification"] = created.n8n_verification
        body["notice"] = created.notice
        if cache_key:
            with lock:
                cache[cache_key] = (time.time(), 201, body)
        return JSONResponse(status_code=201, content=body)
    finally:
        if cache_key:
            with lock:
                request.app.state.idempotency_in_flight.discard(cache_key)


@router.patch("/quotes/{quote_id}/status")
def update_quote_status(
    quote_id: str,
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Local status transition (live only); Node 404s before parsing."""
    service = _service(store)
    service.find(owner_id, quote_id)  # Node checks existence first
    parsed = parse_update_quote_status(payload)
    quote, sync, notice = service.update_status(
        owner_id, quote_id, QuoteStatus(parsed.status), settings.sheets_configured
    )
    body: dict[str, Any] = {
        "ok": True,
        "data_mode": settings.data_mode.value,
        "quote": quote,
        "sheets_sync": sync,
    }
    if notice is not None:  # Node omits notice when sync is ok/skipped
        body["notice"] = notice
    return body
