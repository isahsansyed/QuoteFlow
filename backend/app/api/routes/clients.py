"""Clients endpoints — thin routes over ClientService (Node parity).

Reads are demo-readable; writes require live access. Sync endpoints:
they do work and wait on nothing (architecture doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from app.api.deps import get_audit, get_owner, get_plan_gate, get_read_mode, get_store
from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import mode_for_owner, require_live_access
from app.domain.models import OwnerId, client_record
from app.repositories.base import WorkspaceStore
from app.schemas.clients import (
    client_from_create,
    parse_create_client,
    parse_update_client,
)
from app.services.audit import AuditLog
from app.services.clients import ClientService
from app.services.plan_gate import PlanGate

router = APIRouter(tags=["clients"])


def _service(store: WorkspaceStore, audit: AuditLog | None = None) -> ClientService:
    """Wire the service to the store's repositories."""
    return ClientService(
        store.clients, store.quotes, store.bookings, store.services, audit
    )


@router.get("/clients")
def list_clients(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    search: str = "",
    status: str = "all",
) -> dict[str, Any]:
    """List clients with counts; search/status filter as Node does."""
    rows = _service(store).list_clients(owner_id, search, status)
    return {
        "ok": True,
        "data_mode": mode.value,
        "clients": [
            {
                **client_record(row["client"]),
                "quotes_count": row["quotes_count"],
                "bookings_count": row["bookings_count"],
            }
            for row in rows
        ],
    }


@router.get("/clients/{client_id}")
def get_client(
    client_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One client plus enriched quotes and bookings."""
    client, quotes, bookings = _service(store).get_client(owner_id, client_id)
    return {
        "ok": True,
        "data_mode": mode.value,
        "client": client_record(client),
        "quotes": quotes,
        "bookings": bookings,
    }


@router.post("/clients", status_code=201)
def create_client(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    payload: Annotated[Any, Body()] = None,
) -> JSONResponse:
    """Create a client (live only); duplicate email conflicts."""
    if gate is not None:
        gate.check_limit("clients", len(store.clients.list(owner_id)))
    parsed = parse_create_client(payload)
    client, sync = _service(store, audit).create_client(
        owner_id,
        client_from_create(parsed, created_at=""),
        settings.sheets_configured,
        mode_for_owner(owner_id, settings),
    )
    return JSONResponse(
        status_code=201,
        content={
            "ok": True,
            "data_mode": mode_for_owner(owner_id, settings).value,
            "client": client_record(client),
            "sheets_sync": sync.body,
            "last_sheets_synced_at": None,
            "notice": sync.notice,
        },
    )


@router.patch("/clients/{client_id}")
def update_client(
    client_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Update a client (live only); Node checks existence first."""
    service = _service(store, audit)
    service.find(owner_id, client_id)  # Node 404 before validation
    parsed = parse_update_client(payload)
    changes = parsed.model_dump(exclude_unset=True)
    client, sync = service.update_client(
        owner_id,
        client_id,
        changes,
        settings.sheets_configured,
        mode_for_owner(owner_id, settings),
    )
    body: dict[str, Any] = {
        "ok": True,
        "data_mode": mode_for_owner(owner_id, settings).value,
        "client": client_record(client),
        "sheets_sync": sync.body,
    }
    if sync.notice is not None:  # Node omits notice when sync skipped
        body["notice"] = sync.notice
    return body
