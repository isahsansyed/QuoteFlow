"""Bookings endpoints — thin routes over BookingService.

List/get/availability are reads with the dataset split (fix #9):
live requests check the owner's bookings, everyone else the demo
seed — live bookings never leak to demo callers. Create requires
live access and checks idempotency before body validation, exactly
as Node. Sync endpoints: they wait on nothing (doc §2).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    body_or_empty,
    get_audit,
    get_confirmations,
    get_google_service,
    get_idempotency,
    get_owner,
    get_plan_gate,
    get_read_mode,
    get_store,
)
from app.core.config import Settings, get_settings
from app.core.constants import SINGLE_OWNER_ID, DataMode
from app.core.security import mode_for_owner, require_live_access
from app.domain.models import OwnerId
from app.repositories.base import WorkspaceStore
from app.schemas.bookings import parse_availability, parse_create_booking
from app.services.audit import AuditLog
from app.services.bookings import BookingService, CreateBookingInput
from app.services.confirmations import ConfirmationService
from app.services.google_oauth import GoogleOAuthService
from app.services.idempotency import IdempotencyStore
from app.services.plan_gate import PlanGate

router = APIRouter(tags=["bookings"])


def _service(
    store: WorkspaceStore,
    confirmations: ConfirmationService | None = None,
    audit: AuditLog | None = None,
    gate: PlanGate | None = None,
    google: GoogleOAuthService | None = None,
) -> BookingService:
    """Wire the service; owner rules enforce for Bearer users."""
    return BookingService(
        store.bookings,
        store.clients,
        store.quotes,
        confirmations,
        audit,
        settings_repo=store.settings,
        enforce_owner_rules=gate is not None,
        google=google if gate is not None else None,
    )


@router.get("/bookings")
def list_bookings(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    search: str = "",
    status: str = "all",
    client_id: str = "",
    date_from: Annotated[str, Query(alias="from")] = "",
    date_to: Annotated[str, Query(alias="to")] = "",
    sort: str = "asc",
) -> dict[str, Any]:
    """List enriched bookings; search/status/client/date/sort (#8)."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "bookings": _service(store).list_bookings(
            owner_id, search, status, client_id, date_from, date_to, sort
        ),
    }


@router.get("/bookings/{booking_id}")
def get_booking(
    booking_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One enriched booking by id (case-insensitive, Node parity)."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "booking": _service(store).get_booking(owner_id, booking_id),
    }


@router.post("/bookings/availability")
def check_availability(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    settings: Annotated[Settings, Depends(get_settings)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Local-overlap availability read (fix #9 dataset split).

    Read-only, so no live guard: demo callers check the demo seed,
    live callers their own bookings, and ``data_mode`` says which.
    """
    parsed = parse_availability(payload)
    result = _service(store, gate=gate).check_availability(
        owner_id,
        parsed.start_iso,
        parsed.end_iso,
        settings.calendar_configured and owner_id == SINGLE_OWNER_ID,
    )
    body: dict[str, Any] = {
        "ok": True,
        "data_mode": mode.value,
        "available": result.available,
        "checked_source": result.checked_source,
        "conflicts": result.conflicts,
        "calendar_busy_count": result.calendar_busy_count,
        "message": result.message,
    }
    if result.within_working_hours is not None:
        body["within_working_hours"] = result.within_working_hours
    return body


@router.post("/bookings", status_code=201)
def create_booking(
    request: Request,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    confirmations: Annotated[ConfirmationService, Depends(get_confirmations)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    google: Annotated[GoogleOAuthService, Depends(get_google_service)],
    payload: Annotated[Any, Body()] = None,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    """Create a booking (live only); Idempotency-Key replays first."""
    cached = idempotency.begin(
        "create_booking",
        idempotency_key,
        "A duplicate booking request with this Idempotency-Key is already in progress.",
        body_or_empty(request, payload),
    )
    if cached is not None:
        return JSONResponse(status_code=cached.status_code, content=cached.body)
    try:
        if gate is not None:
            from datetime import UTC, datetime

            month = datetime.now(UTC).strftime("%Y-%m")
            gate.check_limit(
                "bookings_per_month",
                sum(
                    1
                    for b in store.bookings.list(owner_id)
                    if b.created_at.startswith(month)
                ),
            )
        parsed = parse_create_booking(body_or_empty(request, payload))
        created = _service(store, confirmations, audit, gate, google).create_booking(
            owner_id,
            CreateBookingInput(
                confirmation_token=parsed.confirmation_token,
                client_id=parsed.client_id,
                client_email=parsed.client_email,
                quote_id=parsed.quote_id,
                start_iso=parsed.start_iso,
                end_iso=parsed.end_iso,
                timezone=parsed.timezone,
                meeting_type=parsed.meeting_type,
                deposit_paid=parsed.deposit_paid,
                notes=parsed.notes,
                dispatch_to_n8n=parsed.dispatch_to_n8n,
            ),
            settings.sheets_configured,
            mode_for_owner(owner_id, settings),
        )
        body: dict[str, Any] = {
            "ok": True,
            "execution_mode": created.execution_mode,
            "booking": created.booking,
            "sheets_sync": created.sheets_sync,
            "n8n_reply": created.n8n_reply,
            "message": created.message,
        }
        idempotency.save("create_booking", idempotency_key, 201, body)
        return JSONResponse(status_code=201, content=body)
    finally:
        idempotency.release("create_booking", idempotency_key)
