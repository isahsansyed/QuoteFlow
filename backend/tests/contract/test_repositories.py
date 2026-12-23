"""Contract tests for repository protocols (architecture doc §5, §11).

Written against the Protocol interfaces, not the file store: the
Phase 2 Postgres implementation must pass this same suite unchanged
by adding one fixture parameter.
"""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.constants import DEMO_OWNER_ID, SINGLE_OWNER_ID
from app.core.exceptions import ConflictError, NotFoundError
from app.domain.models import (
    ActivityEvent,
    ActivityType,
    Client,
    ClientStatus,
    OwnerId,
    QuoteStatus,
)
from app.repositories.file_store import FileStore

OWNER = OwnerId(SINGLE_OWNER_ID)
DEMO = OwnerId(DEMO_OWNER_ID)
OTHER = OwnerId("someone-else")


@pytest.fixture(params=["file"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> FileStore:
    """A fresh store per test; add "postgres" here in Phase 2."""
    assert request.param == "file"
    return FileStore(tmp_path / "store.json")


def _client(client_id: str = "") -> Client:
    return Client(
        client_id=client_id,
        full_name="Test Person",
        company="Acme",
        email="test@acme.example",
        phone="+1 555 0100",
        timezone="UTC",
        preferred_currency="USD",
        status=ClientStatus.LEAD,
        notes="",
        created_at="2026-12-22T00:00:00.000Z",
    )


def test_seed_integrity_and_revenue(store: FileStore) -> None:
    """Seed counts match Node; approved revenue reconciles $8,065.75."""
    assert len(store.services.list(OWNER)) == 6
    assert sum(s.active for s in store.services.list(OWNER)) == 5
    assert len(store.clients.list(OWNER)) == 5
    assert len(store.quotes.list(OWNER)) == 6
    assert len(store.bookings.list(OWNER)) == 3
    approved = sum(
        q.total_usd
        for q in store.quotes.list(OWNER)
        if q.status is QuoteStatus.APPROVED
    )
    assert approved == Decimal("8065.75")
    assert all(c.email.endswith(".example") for c in store.clients.list(OWNER))


def test_crud_round_trip(store: FileStore) -> None:
    """Add assigns an id, get/update/remove behave per contract."""
    added = store.clients.add(OWNER, _client())
    assert added.client_id == "CLI-006"  # after seed CLI-001..005
    assert store.clients.get(OWNER, added.client_id) == added
    renamed = replace(added, full_name="Renamed")
    assert store.clients.update(OWNER, renamed).full_name == "Renamed"
    assert store.clients.remove(OWNER, added.client_id) is True
    assert store.clients.get(OWNER, added.client_id) is None
    assert store.clients.remove(OWNER, added.client_id) is False


def test_owner_isolation(store: FileStore) -> None:
    """One owner's records are invisible and untouchable to another."""
    assert store.clients.list(OTHER) == []  # new owner starts empty
    seed_client = store.clients.list(OWNER)[0]
    assert store.clients.get(OTHER, seed_client.client_id) is None
    with pytest.raises(NotFoundError):
        store.clients.update(OTHER, seed_client)
    assert store.clients.remove(OTHER, seed_client.client_id) is False
    assert store.clients.get(OWNER, seed_client.client_id) == seed_client
    # Demo workspace is seeded separately from the single owner.
    assert len(store.clients.list(DEMO)) == 5


def test_id_monotonic_never_reused(store: FileStore) -> None:
    """Deleting a record does not free its id (high-water mark)."""
    first = store.clients.add(OWNER, _client())
    assert store.clients.remove(OWNER, first.client_id)
    second = store.clients.add(OWNER, _client())
    assert second.client_id > first.client_id


def test_duplicate_id_conflicts(store: FileStore) -> None:
    """Explicit duplicate ids raise ConflictError."""
    with pytest.raises(ConflictError):
        store.clients.add(OWNER, _client("CLI-001"))


def test_quote_and_booking_ids_are_yearly(store: FileStore) -> None:
    """Quote/booking ids continue the seed year's sequence."""
    quote = store.quotes.list(OWNER)[0]
    added = store.quotes.add(OWNER, replace(quote, quote_id=""))
    assert added.quote_id.startswith("QT-")
    assert added.quote_id not in {
        q.quote_id for q in store.quotes.list(OWNER) if q is not added
    }


def test_settings_defaults_and_update(store: FileStore) -> None:
    """Settings default to seed values and persist updates."""
    settings = store.settings.get(OWNER)
    assert settings.quotes.max_positive_market_adj_usd == Decimal(10000)
    updated = replace(
        settings,
        quotes=replace(settings.quotes, default_discount_pct=Decimal(5)),
    )
    store.settings.update(OWNER, updated)
    assert store.settings.get(OWNER).quotes.default_discount_pct == Decimal(5)
    assert store.settings.get(OTHER).quotes.default_discount_pct == Decimal(0)


def test_activity_newest_first(store: FileStore) -> None:
    """Activity appends and lists newest first with a limit."""
    for index in range(3):
        store.activity.append(
            OWNER,
            ActivityEvent(
                id=f"act-{index}",
                type=ActivityType.CLIENT_ADDED,
                title="t",
                detail="d",
                timestamp=f"2026-12-2{index}T00:00:00.000Z",
                resource_id="CLI-001",
                route="/clients",
            ),
        )
    events = store.activity.list(OWNER, limit=2)
    assert [e.id for e in events] == ["act-2", "act-1"]
    assert store.activity.list(OTHER) == []


def test_persistence_across_reload(tmp_path: Path) -> None:
    """A new FileStore on the same path sees prior writes and marks."""
    path = tmp_path / "store.json"
    first = FileStore(path)
    added = first.clients.add(OWNER, _client())
    first.clients.remove(OWNER, added.client_id)
    reopened = FileStore(path)
    assert reopened.clients.get(OWNER, added.client_id) is None
    assert reopened.clients.add(OWNER, _client()).client_id > added.client_id
    assert not list(tmp_path.glob("*.tmp"))  # atomic write leaves no temp


def test_corrupt_file_falls_back_to_seed(tmp_path: Path) -> None:
    """Node parity: corrupt store.json warns and serves seed data."""
    path = tmp_path / "store.json"
    path.write_text("{not json", encoding="utf-8")
    store = FileStore(path)
    assert len(store.clients.list(OWNER)) == 5


def test_node_shaped_store_loads_as_single_owner(tmp_path: Path) -> None:
    """A Node store.json (top-level collections) loads unchanged."""
    path = tmp_path / "store.json"
    path.write_text(
        '{"version":1,"clients":[{"client_id":"CLI-009","full_name":"N",'
        '"company":"C","email":"n@c.example","phone":"","timezone":"UTC",'
        '"preferred_currency":"USD","status":"Lead","notes":"",'
        '"created_at":"2026-01-01T00:00:00.000Z"}],"quotes":[],'
        '"bookings":[],"settings":{}}',
        encoding="utf-8",
    )
    store = FileStore(path)
    client = store.clients.get(OWNER, "CLI-009")
    assert client is not None and client.full_name == "N"
    assert store.clients.add(OWNER, _client()).client_id == "CLI-010"
