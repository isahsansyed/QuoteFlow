"""GET /api/health — exact parity with Node (server.ts health route).

Sync endpoint: it does a little work and waits on nothing
(architecture doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.core.clock import now_iso
from app.core.config import Settings, get_settings
from app.core.constants import SERVICE_NAME, DataMode, IntegrationStatus
from app.core.security import is_live_request

router = APIRouter(tags=["health"])


@router.get("/health")
def health(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Report service, data/request mode, and demo/live flags."""
    live = is_live_request(request, settings)
    body: dict[str, Any] = {
        "ok": True,
        "service": SERVICE_NAME,
        "data_mode": settings.data_mode if live else DataMode.DEMO,
        "request_mode": DataMode.LIVE if live else DataMode.DEMO,
        "demo_mode_enforced": not settings.live_mode_enabled_by_env,
        "live_mode_available": (
            settings.live_mode_enabled_by_env and settings.admin_key_configured
        ),
        "admin_key_enforced": settings.admin_key_configured,
        "timestamp": now_iso(),
    }
    if live:
        # Node adds Sheets fields for live requests only. No probe has
        # run in this skeleton, so status stays truthful: unprobed is
        # "Checking…", unconfigured is "Not configured" — never faked.
        body["sheets_configured"] = settings.sheets_configured
        body["sheets_status"] = (
            IntegrationStatus.CHECKING
            if settings.sheets_configured
            else IntegrationStatus.NOT_CONFIGURED
        )
        body["last_sheets_synced_at"] = None
    return body
