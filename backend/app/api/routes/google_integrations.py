"""Per-user Google connect/status/disconnect under /api/v1 (Phase 3).

Connect is authenticated and returns Google's authorization URL; the
callback is Google's browser redirect, bound to the starting user by
the signed state cookie (CSRF + PKCE). Demo/anonymous callers never
reach a credential: status/connect/disconnect require Bearer auth.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.deps import get_current_user, get_google_service
from app.api.responses import envelope
from app.core.constants import OAUTH_COOKIE_NAME, OAUTH_COOKIE_PATH
from app.core.exceptions import IntegrationError
from app.db.models import User
from app.services.google_oauth import GoogleOAuthService

router = APIRouter(tags=["google-integrations"])


def _app_origin(request: Request, service: GoogleOAuthService) -> str:
    """Public origin for redirects/mail links (redirect URI's host)."""
    return service.app_origin or str(request.base_url).rstrip("/")


@router.get("/integrations/google/status")
def google_status(
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoogleOAuthService, Depends(get_google_service)],
) -> JSONResponse:
    """This user's Google connection state; address only."""
    return envelope(service.status(user.id))


@router.post("/integrations/google/connect")
def google_connect(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoogleOAuthService, Depends(get_google_service)],
) -> JSONResponse:
    """Start OAuth: authorization URL + signed state cookie."""
    url, cookie = service.begin_connect(user.id)
    response = envelope({"authorization_url": url})
    response.set_cookie(
        OAUTH_COOKIE_NAME,
        cookie,
        max_age=600,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path=OAUTH_COOKIE_PATH,
    )
    return response


@router.get("/integrations/google/callback")
def google_callback(
    request: Request,
    service: Annotated[GoogleOAuthService, Depends(get_google_service)],
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """Google redirect target; lands back on the Integrations page."""
    origin = _app_origin(request, service)
    failure = RedirectResponse(f"{origin}/integrations?google=error", status_code=303)
    failure.delete_cookie(OAUTH_COOKIE_NAME, path=OAUTH_COOKIE_PATH)
    if error or not code or not state:
        return failure
    cookie = request.cookies.get(OAUTH_COOKIE_NAME, "")
    try:
        payload = service.verify_state(cookie, state)
        row = service.complete_connect(
            str(payload["user_id"]), code, str(payload["verifier"])
        )
    except IntegrationError:
        return failure
    # If the super admin just connected, pending system mail can go.
    service.deliver_outbox(origin)
    success = RedirectResponse(
        f"{origin}/integrations?google=connected", status_code=303
    )
    success.delete_cookie(OAUTH_COOKIE_NAME, path=OAUTH_COOKIE_PATH)
    _ = row
    return success


@router.post("/integrations/google/disconnect")
def google_disconnect(
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoogleOAuthService, Depends(get_google_service)],
) -> JSONResponse:
    """Revoke + soft-delete this user's Google credential."""
    disconnected = service.disconnect(user.id)
    return envelope({"disconnected": disconnected, **service.status(user.id)})
