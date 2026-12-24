"""Shared route dependencies: settings, store, owner resolution."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.constants import DataMode, ErrorCode
from app.core.exceptions import (
    AuthRequired,
    ForbiddenError,
    IntegrationNotConfigured,
)
from app.core.security import (
    authenticated_owner,
    read_data_mode,
    resolve_owner,
)
from app.db.base import session_scope
from app.db.models import User, UserRole
from app.domain.models import OwnerId
from app.repositories.base import WorkspaceStore
from app.repositories.db_store import DbStore
from app.services.audit import AuditLog, DbAuditLog
from app.services.auth import AuthService
from app.services.confirmations import ConfirmationService
from app.services.demo_assistant import DemoAssistant
from app.services.google_oauth import GoogleOAuthService
from app.services.idempotency import IdempotencyStore
from app.services.integrations import IntegrationsService
from app.services.plan_gate import PlanGate


def get_store(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorkspaceStore:
    """DB store for a Bearer user; file store for demo/legacy.

    Authenticated requests read/write only their own owner-scoped
    rows; anonymous demo and the legacy ADMIN_API_KEY single-owner
    path keep the file store exactly as before (slice 2 wiring).
    """
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is not None and authenticated_owner(request, settings) is not None:
        return DbStore(factory)
    store: WorkspaceStore = request.app.state.store
    return store


def get_owner(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> OwnerId:
    """Workspace for this request: single owner live, demo otherwise."""
    return resolve_owner(request, settings)


def get_read_mode(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> DataMode:
    """data_mode value Node reports on read responses."""
    return read_data_mode(request, settings)


def get_confirmations(request: Request) -> ConfirmationService:
    """App-wide confirmation tokens (in-memory, Node parity)."""
    service: ConfirmationService = request.app.state.confirmations
    return service


def get_idempotency(request: Request) -> IdempotencyStore:
    """App-wide idempotency cache/locks (in-memory, Node parity)."""
    store: IdempotencyStore = request.app.state.idempotency
    return store


def get_audit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuditLog:
    """Owner-bound persisted audit for Bearer users; else in-memory."""
    factory = getattr(request.app.state, "db_session_factory", None)
    owner = authenticated_owner(request, settings)
    if factory is not None and owner is not None:
        db_store = DbStore(factory)
        return DbAuditLog(
            factory,
            str(owner),
            enabled_provider=lambda: (
                db_store.settings.get(owner).security.audit_logging_enabled
            ),
        )
    audit: AuditLog = request.app.state.audit
    return audit


def body_or_empty(request: Request, payload: Any) -> Any:
    """No request body reads as {} in Express; JSON null stays null."""
    length = request.headers.get("content-length")
    if payload is None and (length is None or length == "0"):
        return {}
    return payload


def get_integrations(request: Request) -> IntegrationsService:
    """App-wide integration probe state (in-memory, Node parity)."""
    service: IntegrationsService = request.app.state.integrations
    return service


def get_demo_assistant(request: Request) -> DemoAssistant:
    """App-wide demo assistant (clock injectable for parity tests)."""
    service: DemoAssistant = request.app.state.demo_assistant
    return service


# -- Foundation phase: accounts (decisions #15-#17) -------------------


def get_session_factory(request: Request) -> sessionmaker[Session]:
    """DB session factory, or honest 503 when auth is not configured."""
    factory: sessionmaker[Session] | None = request.app.state.db_session_factory
    if factory is None:
        raise IntegrationNotConfigured(
            "Accounts are not configured on this deployment.",
            code=ErrorCode.AUTH_NOT_CONFIGURED,
        )
    return factory


def get_auth_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    """Auth service bound to JWT_SECRET, or honest 503 without it."""
    if not settings.auth_configured or settings.jwt_secret is None:
        raise IntegrationNotConfigured(
            "Accounts are not configured on this deployment.",
            code=ErrorCode.AUTH_NOT_CONFIGURED,
        )
    return AuthService(
        settings.jwt_secret.get_secret_value(), settings.super_admin_email
    )


@contextmanager
def db_session(request: Request) -> Iterator[Session]:
    """Transactional session for one auth/admin request."""
    with session_scope(get_session_factory(request)) as session:
        yield session


def get_current_user(
    request: Request,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> User:
    """The logged-in user from the Bearer token — owner_id source.

    Identity comes only from the verified token, never the body.
    """
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthRequired("Authentication required.", code=ErrorCode.AUTH_REQUIRED)
    with db_session(request) as session:
        user = auth.user_from_access_token(session, token.strip())
        session.expunge(user)
        return user


def require_super_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Super-admin guard skeleton: accounts/plans only, never content."""
    if user.role != UserRole.SUPER_ADMIN.value:
        raise ForbiddenError("Super admin access required.", code=ErrorCode.FORBIDDEN)
    return user


def get_plan_gate(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlanGate | None:
    """Plan gate for a Bearer user; None for demo/legacy (parity)."""
    factory = getattr(request.app.state, "db_session_factory", None)
    owner = authenticated_owner(request, settings)
    if factory is None or owner is None:
        return None
    return PlanGate(factory, str(owner))


def get_google_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> GoogleOAuthService:
    """Google OAuth service; transport injectable for tests."""
    factory = getattr(request.app.state, "db_session_factory", None)
    transport = getattr(request.app.state, "google_transport", None)
    return GoogleOAuthService(settings, factory, transport)
