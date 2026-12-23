"""Rate-card business logic over the ServiceRepository protocol.

Mirrors Node's services routes: search/category/status filtering,
the always-complete sorted category list, and case-insensitive id
lookup. Read-only, like Node — there are no service write routes.
Named rate_card to avoid clashing with the services package itself.
"""

from app.core.exceptions import NotFoundError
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
        ``category`` trimmed only (schemas.services). Unknown status
        values filter nothing; only exact ``all`` skips the category
        filter, so ``ALL`` matches no category — Node parity.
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
