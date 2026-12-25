"""Sheets/integrations status + test routes — Node parity.

Status reads are sync (config + last probe state only); sync/test
are async because probes wait on the network (decision #5).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import get_audit, get_google_service, get_integrations, get_store
from app.core.config import Settings, get_settings
from app.core.constants import (
    DEMO_OWNER_ID,
    DataMode,
    IntegrationStatus,
)
from app.core.exceptions import QuoteFlowError
from app.core.security import (
    authenticated_owner,
    is_live_request,
    require_live_access,
    resolve_owner,
)
from app.domain.models import OwnerId
from app.repositories.base import WorkspaceStore
from app.services.audit import AuditLog, AuditStatus
from app.services.google_oauth import GoogleOAuthService
from app.services.integrations import IntegrationsService, ProbeResult

router = APIRouter(tags=["integrations"])


def _counts(store: WorkspaceStore, owner: str) -> dict[str, int]:
    """Node currentCounts / seed row_counts."""
    oid = OwnerId(owner)
    return {
        "services": len(store.services.list(oid)),
        "clients": len(store.clients.list(oid)),
        "quotes": len(store.quotes.list(oid)),
        "bookings": len(store.bookings.list(oid)),
    }


def _google_linked_email(
    request: Request, settings: Settings, google: GoogleOAuthService
) -> str | None:
    """Per-user Google connection, for legacy status cards/gates."""
    owner = authenticated_owner(request, settings)
    if owner is None:
        return None
    status = google.status(str(owner))
    return status["linked_email"] if status["connected"] else None


@router.get("/sheets/status")
def sheets_status(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
) -> dict[str, Any]:
    """One shape both modes (#19); demo values are honest nulls."""
    if not is_live_request(request, settings):
        return {
            "ok": True,
            "data_mode": "demo",
            "request_mode": "demo",
            "configured": False,
            "status": "Demo Mode",
            "spreadsheet_id_masked": "Not configured",
            "last_synced_at": None,
            "last_checked_at": None,
            "latency_ms": None,
            "last_error": None,
            "cache_ttl_ms": 0,
            "tab_headers": {},
            "credential_source": "none",
            "row_counts": _counts(store, DEMO_OWNER_ID),
        }
    return {
        "ok": True,
        "data_mode": settings.data_mode.value,
        "request_mode": "live",
        **integrations.sheets_status(settings),
        "row_counts": _counts(store, str(resolve_owner(request, settings))),
    }


@router.post("/sheets/sync")
async def sheets_sync(
    owner: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    audit: Annotated[AuditLog, Depends(get_audit)],
) -> JSONResponse:
    """Forced sync; 200 ok / 503 not configured / 502 error (Node)."""
    result = await integrations.sync_sheets(settings, _counts(store, str(owner)))
    audit.record(
        "sync_google_sheets",
        "integration",
        "google_sheets",
        AuditStatus.SUCCESS if result["ok"] else AuditStatus.ERROR,
        DataMode.LIVE if result["ok"] else settings.data_mode,
        result["message"],
    )
    code = (
        200 if result["ok"] else (503 if result["status"] == "Not configured" else 502)
    )
    return JSONResponse(
        status_code=code,
        content={**result, "data_mode": settings.data_mode.value},
    )


@router.get("/integrations/status")
def integrations_status(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    google: Annotated[GoogleOAuthService, Depends(get_google_service)],
) -> dict[str, Any]:
    """checked_at is the last probe attempt, never response time."""
    if not is_live_request(request, settings):
        return {
            "ok": True,
            "data_mode": "demo",
            "request_mode": "demo",
            "integrations": integrations.demo_status_list(),
            "checked_at": None,
        }
    return {
        "ok": True,
        "data_mode": settings.data_mode.value,
        "request_mode": "live",
        "integrations": integrations.status_list(
            settings, _google_linked_email(request, settings, google)
        ),
        "checked_at": integrations.last_probe_at(),
    }


@router.post("/integrations/test/{integration_id}")
async def test_integration(
    integration_id: str,
    owner: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
    google: Annotated[GoogleOAuthService, Depends(get_google_service)],
    audit: Annotated[AuditLog, Depends(get_audit)],
) -> JSONResponse:
    """Probe one integration; failures get real HTTP codes (#18)."""
    if integration_id == "n8n_mcp_client":
        result = await integrations.test_n8n(settings)
        mode = DataMode.LIVE
    elif integration_id == "google_sheets":
        result = await integrations.test_sheets(settings, _counts(store, str(owner)))
        mode = DataMode.LIVE if result.status.value == "Connected" else DataMode.DEMO
    elif integration_id in ("gmail", "google_calendar") and google.connected(
        str(owner)
    ):
        # Per-user Google: lightweight userinfo probe, honest result.
        try:
            linked = google.probe(str(owner))
            result = ProbeResult(
                IntegrationStatus.CONNECTED,
                integrations.clock(),
                f"Connected via your Google account ({linked}).",
            )
        except QuoteFlowError as err:
            result = ProbeResult(
                IntegrationStatus.CONNECTION_ERROR,
                integrations.clock(),
                err.message,
            )
        mode = DataMode.LIVE
    elif integration_id == "google_calendar":
        result = await integrations.test_calendar(settings)
        mode = DataMode.LIVE if result.status.value == "Connected" else DataMode.DEMO
    else:
        audit.record(
            f"test_integration:{integration_id}",
            "integration",
            integration_id,
            AuditStatus.ERROR,
            DataMode.LIVE,
            "Direct connection test is not supported for "
            f'integration "{integration_id}".',
        )
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": (
                    "Direct connection test is not supported for "
                    f'integration "{integration_id}".'
                ),
            },
        )
    audit.record(
        f"test_integration:{integration_id}",
        "integration",
        integration_id,
        AuditStatus.SUCCESS
        if result.status.value == "Connected"
        else AuditStatus.ERROR,
        mode,
        result.message,
    )
    code = (
        200
        if result.status is IntegrationStatus.CONNECTED
        else 503
        if result.status is IntegrationStatus.NOT_CONFIGURED
        else 502
    )
    return JSONResponse(status_code=code, content=result.body(integration_id))
