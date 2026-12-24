"""Settings endpoints — thin routes over SettingsService.

GET is demo-readable (seed settings for demo visitors, live settings
for a live request) and reports data_mode/request_mode; the two
env-derived security fields are null unless the request is live
(fix #14). PATCH is live-guarded, rejects unknown/empty bodies, and
answers {ok, data_mode, settings, sheets_sync} like other writes
(fix #15). Sync endpoints: they do work and wait on nothing
(doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request

from app.api.deps import (
    body_or_empty,
    get_audit,
    get_owner,
    get_read_mode,
    get_store,
)
from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import (
    is_live_request,
    mode_for_owner,
    require_live_access,
)
from app.domain.models import OwnerId, portal_settings_record
from app.repositories.base import WorkspaceStore
from app.schemas.settings import parse_settings_patch
from app.services.audit import AuditLog
from app.services.settings import SettingsService
from app.services.sheets import SHEETS_UNAVAILABLE_ERROR, sheets_sync_body

router = APIRouter(tags=["settings"])


@router.get("/settings")
def get_settings_route(
    request: Request,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Settings for this request's dataset, env overlay applied."""
    live = is_live_request(request, settings)
    current = SettingsService(store.settings).get_settings(
        owner_id,
        settings.live_mode_enabled_by_env and settings.admin_key_configured,
        settings.rate_limit_max_per_min,
    )
    return {
        "ok": True,
        "data_mode": mode.value,
        "request_mode": "live" if live else "demo",
        "settings": portal_settings_record(current, security_posture=live),
    }


@router.patch("/settings")
def update_settings_route(
    request: Request,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    audit: Annotated[AuditLog, Depends(get_audit)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Grouped partial update (live only); Node guard runs first."""
    parsed = parse_settings_patch(body_or_empty(request, payload))
    updated = SettingsService(store.settings, audit).update_settings(
        owner_id,
        parsed.changes(),
        settings.live_mode_enabled_by_env and settings.admin_key_configured,
        settings.rate_limit_max_per_min,
        mode_for_owner(owner_id, settings),
    )
    sync = sheets_sync_body(settings.sheets_configured)
    body: dict[str, Any] = {
        "ok": True,
        "data_mode": mode_for_owner(owner_id, settings).value,
        "settings": portal_settings_record(updated),
        "sheets_sync": sync,
    }
    if not sync["ok"]:  # Node omits notice when sync is skipped
        body["notice"] = (
            "Settings saved locally, but Google Sheets update "
            f"FAILED: {SHEETS_UNAVAILABLE_ERROR}"
        )
    return body
