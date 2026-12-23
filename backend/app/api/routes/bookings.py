"""Bookings read/availability endpoints — thin routes (Node parity).

List/get are demo-readable; availability requires live access in
Node even though it only reads, so the guard stays. Booking create
is a later component and is intentionally absent from this slice.
Sync endpoints: they do work and wait on nothing (doc §2).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.api.deps import get_owner, get_read_mode, get_store
from app.core.config import Settings, get_settings
from app.core.constants import DataMode
from app.core.security import require_live_access
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore
from app.schemas.bookings import parse_availability
from app.services.bookings import BookingService

router = APIRouter(tags=["bookings"])


def _service(store: FileStore) -> BookingService:
    """Wire the service to the store's repositories."""
    return BookingService(store.bookings, store.clients, store.quotes)


@router.get("/bookings")
def list_bookings(
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """List enriched bookings by start time; query params ignored."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "bookings": _service(store).list_bookings(owner_id),
    }


@router.get("/bookings/{booking_id}")
def get_booking(
    booking_id: str,
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(get_owner)],
    mode: Annotated[DataMode, Depends(get_read_mode)],
) -> dict[str, Any]:
    """One enriched booking by id (case-insensitive, Node parity)."""
    return {
        "ok": True,
        "data_mode": mode.value,
        "booking": _service(store).get_booking(owner_id, booking_id),
    }


@router.post("/bookings/availability")
def check_availability(
    store: Annotated[FileStore, Depends(get_store)],
    owner_id: Annotated[OwnerId, Depends(require_live_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    """Local-overlap availability; live-guarded exactly as Node."""
    parsed = parse_availability(payload)
    result = _service(store).check_availability(
        owner_id,
        parsed.start_iso,
        parsed.end_iso,
        settings.calendar_configured,
    )
    return {
        "ok": True,
        "available": result.available,
        "checked_source": result.checked_source,
        "conflicts": result.conflicts,
        "calendar_busy_count": result.calendar_busy_count,
        "message": result.message,
    }
