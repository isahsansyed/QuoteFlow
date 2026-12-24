"""Services (rate card) endpoints — thin routes over CatalogService.

Read-only and demo-readable, exactly as Node: there are no service
write routes to guard. Sync endpoints: they do work and wait on
nothing (architecture doc §2, rule 11).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import get_owner, get_plan_gate, get_read_mode, get_store
from app.core.constants import DataMode
from app.core.security import require_live_access
from app.domain.models import OwnerId, service_record
from app.repositories.base import WorkspaceStore
from app.schemas.services import ServiceCreate, ServiceListQuery, ServicePatch
from app.services.plan_gate import PlanGate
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


@router.post("/services", status_code=201)
def create_service(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
    payload: ServiceCreate,
) -> dict[str, Any]:
    """Add a rate-card service (live only, plan-gated count)."""
    if gate is not None:
        gate.check_limit("rate_card_services", len(store.services.list(owner_id)))
    service = CatalogService(store.services).create_service(
        owner_id, payload.model_dump()
    )
    return {"ok": True, "service": service_record(service)}


@router.patch("/services/{service_id}")
def update_service(
    service_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    payload: ServicePatch,
) -> dict[str, Any]:
    """Edit/deactivate a service; only sent fields change."""
    changes = {
        k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None
    }
    service = CatalogService(store.services).update_service(
        owner_id, service_id, changes
    )
    return {"ok": True, "service": service_record(service)}


@router.delete("/services/{service_id}")
def delete_service(
    service_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
) -> dict[str, Any]:
    """Soft-delete a service (decision #13)."""
    service = CatalogService(store.services).delete_service(owner_id, service_id)
    return {"ok": True, "deleted": True, "service": service_record(service)}
