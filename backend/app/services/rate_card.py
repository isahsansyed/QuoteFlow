"""Rate-card business logic over the ServiceRepository protocol.

Mirrors Node's services routes: search/category/status filtering,
the always-complete sorted category list, and case-insensitive id
lookup. Slice 4 adds owner CRUD (create/edit/deactivate/soft
delete) behind the live guard. Named rate_card to avoid clashing
with the services package itself.
"""

from dataclasses import replace
from typing import Any

from app.core.exceptions import NotFoundError, ValidationFailed
from app.domain.models import OwnerId, RateCardService
from app.repositories.base import ServiceRepository


class CatalogService:
    """List/get rate-card services for one owner (Node parity)."""

    def __init__(self, services: ServiceRepository) -> None:
        """Wire the service to its repository protocol."""
        self._services = services

    def list_services(
        self, owner_id: OwnerId, search: str, category: str, status: str
    ) -> tuple[list[str], list[RateCardService]]:
        """Filtered services plus every category, sorted (Node shape).

        ``search``/``status`` arrive trimmed + lowercased and
        ``category`` trimmed + lowercased (schemas.services), so
        ``all``/``ALL`` both skip the category filter (fix #2).
        Unknown status values filter nothing.
        """
        all_services = self._services.list(owner_id)
        rows = all_services
        if search:
            rows = [
                s
                for s in rows
                if search in s.service_name.lower()
                or search in s.service_id.lower()
                or search in s.category.lower()
            ]
        if category and category != "all":
            rows = [s for s in rows if s.category.lower() == category.lower()]
        if status == "active":
            rows = [s for s in rows if s.active]
        elif status == "inactive":
            rows = [s for s in rows if not s.active]
        categories = sorted({s.category for s in all_services})
        return categories, rows

    def get_service(self, owner_id: OwnerId, service_id: str) -> RateCardService:
        """One service by case-insensitive id, or Node's 404 shape."""
        for service in self._services.list(owner_id):
            if service.service_id.lower() == service_id.lower():
                return service
        raise NotFoundError(f'Service "{service_id}" not found.', include_code=False)

    # -- CRUD (slice 4) ---------------------------------------------------
    def create_service(
        self, owner_id: OwnerId, fields: dict[str, Any]
    ) -> RateCardService:
        """Add a service; the repository assigns the SRV-xx id."""
        return self._services.add(owner_id, RateCardService(service_id="", **fields))

    def update_service(
        self, owner_id: OwnerId, service_id: str, changes: dict[str, Any]
    ) -> RateCardService:
        """Partial edit (incl. deactivate via active=false)."""
        if not changes:
            raise ValidationFailed("No changes supplied.", include_code=False)
        current = self.get_service(owner_id, service_id)
        return self._services.update(owner_id, replace(current, **changes))

    def delete_service(self, owner_id: OwnerId, service_id: str) -> RateCardService:
        """Soft-delete; existing quotes keep their stored figures."""
        current = self.get_service(owner_id, service_id)
        self._services.remove(owner_id, current.service_id)
        return current
