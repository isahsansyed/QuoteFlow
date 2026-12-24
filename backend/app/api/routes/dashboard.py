"""Dashboard endpoints — thin routes over DashboardService.

Demo-readable like Node: demo/wrong-key callers see the seed
dataset, a live request the live workspace (owner resolution in
deps). Sync endpoints: they do work and wait on nothing
(architecture doc §2, rule 11). Node refreshes the Sheets cache
first on live requests; Sheets is an integrations component and
unconfigured here, so there is nothing to refresh yet.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import get_owner, get_read_mode, get_store
from app.core.clock import now_ms
from app.core.constants import DataMode
from app.domain.models import OwnerId
from app.repositories.base import WorkspaceStore
from app.services.dashboard import DashboardService

router = APIRouter(tags=["dashboard"])


def _service(store: WorkspaceStore) -> DashboardService:
    """Wire the service to the store's repositories."""
    return DashboardService(store.services, store.clients, store.quotes, store.bookings)


@router.get("/dashboard/summary")
def dashboard_summary(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """Counts and approved revenue for this request's dataset."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "summary": _service(store).summary(owner_id, now_ms()),
    }


@router.get("/dashboard/analytics")
def dashboard_analytics(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """Monthly performance and status distribution (Node shape)."""
    return {
        "ok": True,
        "data_mode": mode.value,
        **_service(store).analytics(owner_id),
    }


@router.get("/dashboard/activity")
def dashboard_activity(
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """Recent activity derived from records, as Node derives it."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "derived_from_records": True,
        "activity": _service(store).activity(owner_id),
    }
