"""Shared route dependencies: settings, store, owner resolution."""

from typing import Annotated, Any

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import read_data_mode, resolve_owner
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore
from app.services.audit import AuditLog
from app.services.confirmations import ConfirmationService
from app.services.demo_assistant import DemoAssistant
from app.services.idempotency import IdempotencyStore
from app.services.integrations import IntegrationsService


def get_store(request: Request) -> FileStore:
    """The app-wide file store; tests inject a temp one via factory."""
    store: FileStore = request.app.state.store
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


def get_audit(request: Request) -> AuditLog:
    """App-wide audit trail (in-memory, Node parity)."""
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
