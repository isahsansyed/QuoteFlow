"""Repository interfaces — one Protocol per aggregate (doc §5).

Services depend on these shapes, never on a concrete store, so file
today and Postgres in Phase 2 are a swap, not a rewrite. ``owner_id``
is in every signature from day one: Phase 1 passes the single/demo
owner, Phase 2 passes the logged-in user, isolation is structural.

Contract every implementation must honour (proven by contract tests):
- Records of one owner are invisible to another owner.
- ``add`` with an empty id assigns the next monotonic id (never
  reused, even after ``remove``); a duplicate id raises ConflictError.
- ``update`` of a missing/foreign record raises NotFoundError.
- ``get`` returns None for missing/foreign records (no existence leak).
"""

from typing import Protocol

from app.domain.models import (
    ActivityEvent,
    Booking,
    Client,
    OwnerId,
    PortalSettings,
    Quote,
    RateCardService,
)


class ServiceRepository(Protocol):
    """Persistence for rate-card services. Impls: file, Sheets, Postgres."""

    def list(self, owner_id: OwnerId) -> list[RateCardService]: ...
    def get(self, owner_id: OwnerId, service_id: str) -> RateCardService | None: ...
    def add(self, owner_id: OwnerId, service: RateCardService) -> RateCardService: ...
    def update(
        self, owner_id: OwnerId, service: RateCardService
    ) -> RateCardService: ...
    def remove(self, owner_id: OwnerId, service_id: str) -> bool: ...


class ClientRepository(Protocol):
    """Persistence for clients. Impls: file, Sheets, Postgres."""

    def list(self, owner_id: OwnerId) -> list[Client]: ...
    def get(self, owner_id: OwnerId, client_id: str) -> Client | None: ...
    def add(self, owner_id: OwnerId, client: Client) -> Client: ...
    def update(self, owner_id: OwnerId, client: Client) -> Client: ...
    def remove(self, owner_id: OwnerId, client_id: str) -> bool: ...


class QuoteRepository(Protocol):
    """Persistence for quotes. Impls: file, Sheets, Postgres."""

    def list(self, owner_id: OwnerId) -> list[Quote]: ...
    def get(self, owner_id: OwnerId, quote_id: str) -> Quote | None: ...
    def add(self, owner_id: OwnerId, quote: Quote) -> Quote: ...
    def update(self, owner_id: OwnerId, quote: Quote) -> Quote: ...
    def remove(self, owner_id: OwnerId, quote_id: str) -> bool: ...


class BookingRepository(Protocol):
    """Persistence for bookings. Impls: file, Sheets, Postgres."""

    def list(self, owner_id: OwnerId) -> list[Booking]: ...
    def get(self, owner_id: OwnerId, booking_id: str) -> Booking | None: ...
    def add(self, owner_id: OwnerId, booking: Booking) -> Booking: ...
    def update(self, owner_id: OwnerId, booking: Booking) -> Booking: ...
    def remove(self, owner_id: OwnerId, booking_id: str) -> bool: ...


class SettingsRepository(Protocol):
    """Persistence for owner settings; defaults when none stored yet."""

    def get(self, owner_id: OwnerId) -> PortalSettings: ...
    def update(self, owner_id: OwnerId, settings: PortalSettings) -> PortalSettings: ...


class ActivityRepository(Protocol):
    """Persistence for dashboard activity events, newest first."""

    def list(self, owner_id: OwnerId, limit: int = 12) -> list[ActivityEvent]: ...
    def append(self, owner_id: OwnerId, event: ActivityEvent) -> ActivityEvent: ...


class WorkspaceStore(Protocol):
    """One workspace's repositories: file store or DB store.

    Routes depend on this shape only; which implementation a
    request gets is decided in deps (authenticated -> DB owner
    workspace, demo/legacy admin-key -> file store).
    """

    services: ServiceRepository
    clients: ClientRepository
    quotes: QuoteRepository
    bookings: BookingRepository
    settings: SettingsRepository
    activity: ActivityRepository
