"""Account routes under /api/v1/auth (envelope shapes, decision #4).

Without DATABASE_URL + JWT_SECRET every route answers an honest
503 AUTH_NOT_CONFIGURED; the public demo never needs an account.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import db_session, get_auth_service, get_current_user
from app.api.responses import envelope
from app.db.models import User
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest
from app.services.auth import AuthService, TokenPair

router = APIRouter(tags=["auth"])


def _user_view(user: User) -> dict[str, Any]:
    """Account metadata safe to return; never the password hash."""
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "plan": user.plan,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
    }


def _token_view(pair: TokenPair) -> dict[str, Any]:
    return {
        "access_token": pair.access_token,
        "refresh_token": pair.refresh_token,
        "token_type": "bearer",
        "expires_in": pair.expires_in,
    }


@router.post("/auth/register", status_code=201)
def register(
    request: Request,
    payload: RegisterRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Create a free account; login is a separate explicit step."""
    with db_session(request) as session:
        user = auth.register(session, payload.email, payload.password)
        view = _user_view(user)
    return envelope(view, status_code=201)


@router.post("/auth/login")
def login(
    request: Request,
    payload: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Exchange credentials for an access + rotating refresh pair."""
    with db_session(request) as session:
        pair = auth.login(session, payload.email, payload.password)
    return envelope(_token_view(pair))


@router.post("/auth/refresh")
def refresh(
    request: Request,
    payload: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Rotate the refresh token; the presented one dies immediately."""
    with db_session(request) as session:
        pair = auth.refresh(session, payload.refresh_token)
    return envelope(_token_view(pair))


@router.post("/auth/logout")
def logout(
    request: Request,
    payload: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Revoke the refresh token; safe to call twice."""
    with db_session(request) as session:
        auth.logout(session, payload.refresh_token)
    return envelope({"logged_out": True})


@router.get("/auth/me")
def me(user: Annotated[User, Depends(get_current_user)]) -> JSONResponse:
    """The caller's own account, resolved from the Bearer token."""
    return envelope(_user_view(user))
