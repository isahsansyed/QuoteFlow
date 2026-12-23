"""GET /api/health — exact parity with Node (server.ts health route).

Sync endpoint: it does a little work and waits on nothing
(architecture doc §2, rule 11).
"""

import secrets
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.core.constants import (
    ADMIN_KEY_HEADER,
    SERVICE_NAME,
    DataMode,
    IntegrationStatus,
)

router = APIRouter(tags=["health"])


def _is_live_request(request: Request, settings: Settings) -> bool:
    """Live only when demo is off by env AND the admin key matches."""
    if not (settings.live_mode_enabled_by_env and settings.admin_key_configured):
        return False
    configured = settings.admin_api_key
    provided = request.headers.get(ADMIN_KEY_HEADER, "").strip()
    if configured is None or not provided:
        return False
    return secrets.compare_digest(configured.get_secret_value().strip(), provided)


def _timestamp_now() -> str:
    """Current UTC time in Node's toISOString() shape (millis, Z)."""
    now = datetime.now(UTC)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


@router.get("/health")
def health(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Report service, data/request mode, and demo/live flags."""
    live = _is_live_request(request, settings)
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
        "timestamp": _timestamp_now(),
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
