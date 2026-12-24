"""Demo/live guard — exact parity with Node server/security.ts.

A request is live ONLY when DEMO_MODE is explicitly disabled in the
environment AND ADMIN_API_KEY is configured and matches X-Admin-Key.
Write routes depend on require_live_access; reads resolve an owner.
"""

import secrets
from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.constants import (
    ADMIN_KEY_HEADER,
    API_PREFIX,
    DEMO_OWNER_ID,
    SINGLE_OWNER_ID,
    DataMode,
    ErrorCode,
)
from app.core.exceptions import ForbiddenError
from app.domain.models import OwnerId
from app.services.audit import AuditLog, AuditStatus

DEMO_WRITE_MESSAGE = (
    "Demo mode is active: server writes and external actions "
    "(Sheets, Gmail, Calendar, n8n) are disabled. "
    "Use the interactive browser demo instead."
)
ADMIN_NOT_CONFIGURED_MESSAGE = (
    "Live mode requires ADMIN_API_KEY to be configured on the server. "
    "Rejecting request to protect live data."
)
ADMIN_MISSING_KEY_MESSAGE = (
    "Demo mode is active: a valid X-Admin-Key is required for "
    "live writes and external actions."
)
ADMIN_INVALID_KEY_MESSAGE = "Invalid administrative access key."


def _provided_key(request: Request) -> str:
    """The caller's X-Admin-Key header, trimmed (Node parity)."""
    return request.headers.get(ADMIN_KEY_HEADER, "").strip()


def is_valid_admin_key(request: Request, settings: Settings) -> bool:
    """Timing-safe admin-key comparison; unconfigured never matches."""
    configured = settings.admin_api_key
    provided = _provided_key(request)
    if configured is None or not provided:
        return False
    return secrets.compare_digest(configured.get_secret_value().strip(), provided)


def is_live_request(request: Request, settings: Settings) -> bool:
    """True only when demo is off by env AND the admin key matches."""
    return (
        settings.live_mode_enabled_by_env
        and settings.admin_key_configured
        and is_valid_admin_key(request, settings)
    )


def resolve_owner(request: Request, settings: Settings) -> OwnerId:
    """Live requests see the single owner's workspace; others demo."""
    if is_live_request(request, settings):
        return OwnerId(SINGLE_OWNER_ID)
    return OwnerId(DEMO_OWNER_ID)


def read_data_mode(request: Request, settings: Settings) -> DataMode:
    """Node dataset.mode: live requests report getDataMode(), else demo."""
    if is_live_request(request, settings):
        return settings.data_mode
    return DataMode.DEMO


def _audit_guard_rejection(
    request: Request, resource_type: str, resource_id: str, summary: str
) -> None:
    """Audit every guard rejection (fix #17: not-configured too).

    Action is "<METHOD> <mount-stripped path>", as Express req.path
    reads inside the /api router (e.g. "GET /audit-logs").
    """
    audit: AuditLog | None = getattr(request.app.state, "audit", None)
    if audit is None:
        return
    path = request.url.path
    if path.startswith(API_PREFIX):
        path = path[len(API_PREFIX) :] or "/"
    audit.record(
        f"{request.method} {path}",
        resource_type,
        resource_id,
        AuditStatus.REJECTED,
        DataMode.DEMO,
        summary,
    )


def require_live_access(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> OwnerId:
    """Guard write routes exactly as Node requireLiveAccess (403s)."""
    if not settings.live_mode_enabled_by_env:
        _audit_guard_rejection(
            request,
            "demo_guard",
            "demo_mode",
            "Blocked write/action request while server DEMO_MODE is enabled",
        )
        raise ForbiddenError(DEMO_WRITE_MESSAGE, code=ErrorCode.DEMO_MODE_READ_ONLY)
    if not settings.admin_key_configured:
        _audit_guard_rejection(
            request,
            "auth",
            "admin_guard",
            "Blocked write/action request: ADMIN_API_KEY is not "
            "configured on the server",
        )
        raise ForbiddenError(
            ADMIN_NOT_CONFIGURED_MESSAGE,
            code=ErrorCode.ADMIN_KEY_NOT_CONFIGURED,
        )
    if not is_valid_admin_key(request, settings):
        if _provided_key(request):
            _audit_guard_rejection(
                request,
                "auth",
                "admin_guard",
                "Blocked write/action request with invalid X-Admin-Key",
            )
            raise ForbiddenError(
                ADMIN_INVALID_KEY_MESSAGE, code=ErrorCode.ADMIN_AUTH_FORBIDDEN
            )
        _audit_guard_rejection(
            request,
            "auth",
            "admin_guard",
            "Blocked write/action request missing X-Admin-Key header",
        )
        raise ForbiddenError(
            ADMIN_MISSING_KEY_MESSAGE, code=ErrorCode.DEMO_MODE_READ_ONLY
        )
    return OwnerId(SINGLE_OWNER_ID)
