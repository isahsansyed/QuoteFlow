"""Account routes under /api/v1/auth (envelope shapes, decision #4).

Without DATABASE_URL + JWT_SECRET every route answers an honest
503 AUTH_NOT_CONFIGURED; the public demo never needs an account.

Slice 3 token transport: the refresh token rides only an httpOnly
Secure SameSite=Lax cookie scoped to this path; the access JWT is
returned in the body for the frontend to hold in memory. Cookie
refresh/logout additionally require the X-QuoteFlow-Client header
(CSRF: cross-site forms cannot set custom headers). Non-browser
clients may present the refresh token in the body instead.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import db_session, get_auth_service, get_current_user
from app.api.responses import envelope
from app.core.constants import (
    CLIENT_HEADER,
    CLIENT_HEADER_VALUE,
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    REFRESH_TOKEN_TTL_DAYS,
    ErrorCode,
)
from app.core.exceptions import AuthRequired
from app.db.models import User
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest
from app.services.auth import AuthService, LoginResult

router = APIRouter(tags=["auth"])


def user_view(user: User) -> dict[str, Any]:
    """Account metadata safe to return; never the password hash."""
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "plan": user.plan,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
    }


def _cookie_secure(request: Request) -> bool:
    """Secure flag on HTTPS (incl. Render's forwarded proto).

    Plain-HTTP localhost dev cannot store Secure cookies in some
    clients; production is always HTTPS, so the flag is always on
    there. Documented slice 3 tradeoff.
    """
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return forwarded == "https" or request.url.scheme == "https"


def _session_response(request: Request, result: LoginResult) -> JSONResponse:
    """Access token + user in body; refresh token only in the cookie."""
    response = envelope(
        {
            "access_token": result.pair.access_token,
            "token_type": "bearer",
            "expires_in": result.pair.expires_in,
            "user": user_view(result.user),
        }
    )
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        result.pair.refresh_token,
        max_age=REFRESH_TOKEN_TTL_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
    )
    return response


def _presented_refresh_token(request: Request, payload: RefreshRequest) -> str:
    """Body token (non-browser) or cookie token (web, header-gated)."""
    if payload.refresh_token:
        return payload.refresh_token
    cookie_token = request.cookies.get(REFRESH_COOKIE_NAME, "")
    if cookie_token and request.headers.get(CLIENT_HEADER) == CLIENT_HEADER_VALUE:
        return cookie_token
    raise AuthRequired("Invalid or expired token.", code=ErrorCode.INVALID_TOKEN)


@router.post("/auth/register", status_code=201)
def register(
    request: Request,
    payload: RegisterRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Create a free account; login is a separate explicit step."""
    with db_session(request) as session:
        user = auth.register(
            session, payload.email, payload.password, payload.display_name
        )
        view = user_view(user)
    return envelope(view, status_code=201)


@router.post("/auth/login")
def login(
    request: Request,
    payload: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Exchange credentials for an access token + refresh cookie."""
    with db_session(request) as session:
        result = auth.login(session, payload.email, payload.password)
        session.expunge(result.user)
    return _session_response(request, result)


@router.post("/auth/admin/login")
def admin_login(
    request: Request,
    payload: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Super-admin entry point; non-admins get the generic 401.

    The separate URL is UX only — protection is the server-side role
    check here and on every /admin endpoint (slice 3 decision).
    """
    with db_session(request) as session:
        result = auth.login(
            session, payload.email, payload.password, require_super_admin=True
        )
        session.expunge(result.user)
    return _session_response(request, result)


@router.post("/auth/refresh")
def refresh(
    request: Request,
    payload: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Rotate the refresh token; the presented one dies immediately."""
    raw_token = _presented_refresh_token(request, payload)
    with db_session(request) as session:
        result = auth.refresh(session, raw_token)
        session.expunge(result.user)
    return _session_response(request, result)


@router.post("/auth/logout")
def logout(
    request: Request,
    payload: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Revoke the refresh token and clear the cookie; idempotent."""
    try:
        raw_token = _presented_refresh_token(request, payload)
    except AuthRequired:
        raw_token = ""
    if raw_token:
        with db_session(request) as session:
            auth.logout(session, raw_token)
    response = envelope({"logged_out": True})
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
    )
    return response


@router.get("/auth/me")
def me(user: Annotated[User, Depends(get_current_user)]) -> JSONResponse:
    """The caller's own account, resolved from the Bearer token."""
    return envelope(user_view(user))
