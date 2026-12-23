"""GET /api/health — exact parity with Node (server.ts health route).

Sync endpoint: it does a little work and waits on nothing
(architecture doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_integrations
from app.core.clock import now_iso
from app.core.config import Settings, get_settings
from app.core.constants import SERVICE_NAME, DataMode
from app.core.security import is_live_request
from app.services.integrations import IntegrationsService

router = APIRouter(tags=["health"])


@router.get("/health")
def health(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    integrations: Annotated[IntegrationsService, Depends(get_integrations)],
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
        # Node adds Sheets fields for live requests only, from the
        # same probe state as /sheets/status — never faked Connected.
        sheets = integrations.sheets_status(settings)
        body["sheets_configured"] = sheets["configured"]
        body["sheets_status"] = sheets["status"]
        body["last_sheets_synced_at"] = sheets["last_synced_at"]
    return body
