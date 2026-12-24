"""Services (rate card) endpoints — thin routes over CatalogService.

Read-only and demo-readable, exactly as Node: there are no service
write routes to guard. Sync endpoints: they do work and wait on
nothing (architecture doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import get_owner, get_read_mode, get_store
from app.core.constants import DataMode
from app.domain.models import OwnerId, service_record
from app.repositories.base import WorkspaceStore
from app.schemas.services import ServiceListQuery
from app.services.rate_card import CatalogService

router = APIRouter(tags=["services"])


@router.get("/services")
def list_services(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
    query: Annotated[ServiceListQuery, Depends()],
) -> dict[str, Any]:
    """List services with categories; filters as Node does."""
    categories, rows = CatalogService(store.services).list_services(
        owner_id, query.search, query.category, query.status
    )
    return {
        "ok": True,
        "data_mode": mode.value,
        "categories": categories,
        "services": [service_record(row) for row in rows],
    }


@router.get("/services/{service_id}")
def get_service(
    service_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One service by id (case-insensitive, Node parity)."""
    service = CatalogService(store.services).get_service(owner_id, service_id)
    return {
        "ok": True,
        "data_mode": mode.value,
        "service": service_record(service),
    }
