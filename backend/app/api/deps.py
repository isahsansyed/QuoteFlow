"""Shared route dependencies: settings, store, owner resolution."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import read_data_mode, resolve_owner
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore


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
