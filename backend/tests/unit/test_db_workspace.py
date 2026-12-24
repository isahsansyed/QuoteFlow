"""Unit/API: slice 2 — owner-scoped DB workspace + isolation.

Two registered users must never see each other's records: lists
are scoped, foreign ids answer 404 (no existence leak), settings
and audit are per-user, and anonymous demo stays the seed dataset.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base, make_engine
from app.db.migrate import run_migrations
from app.main import create_app
from app.repositories.file_store import FileStore

PASSWORD = "correct-horse-42"


@pytest.fixture()
def factory() -> sessionmaker[Session]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def client(factory: sessionmaker[Session], tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(FileStore(tmp_path / "store.json"), db_session_factory=factory)
    app.dependency_overrides[get_settings] = lambda: Settings(
        DATABASE_URL="sqlite://", JWT_SECRET="test-secret-0123456789abcdef"
    )
    with TestClient(app) as test_client:
        yield test_client


def _auth(client: TestClient, email: str) -> dict[str, str]:
    assert (
        client.post(
            "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
        ).status_code
        == 201
    )
    tokens = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    ).json()["data"]
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _create_client(client: TestClient, headers: dict[str, str], email: str) -> dict:
    response = client.post(
        "/api/clients",
        headers=headers,
        json={
            "full_name": "Real Client",
            "company": "Acme",
            "email": email,
            "timezone": "Asia/Karachi",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_two_users_fully_isolated(client: TestClient) -> None:
    """B cannot read/update/list A's client; both may own CLI-001."""
    a = _auth(client, "a@example.com")
    b = _auth(client, "b@example.com")

    created = _create_client(client, a, "client@acme.example")
    assert created["data_mode"] == "live"
    client_id = created["client"]["client_id"]
    assert client_id == "CLI-001"  # fresh workspace, legacy ids

    # A sees it; B's list is empty and foreign id is a plain 404.
    assert len(client.get("/api/clients", headers=a).json()["clients"]) == 1
    assert client.get("/api/clients", headers=b).json()["clients"] == []
    assert client.get(f"/api/clients/{client_id}", headers=b).status_code == 404
    assert (
        client.patch(
            f"/api/clients/{client_id}", headers=b, json={"company": "Hijack"}
        ).status_code
        == 404
    )

    # B creating their own first client also gets CLI-001, scoped.
    own = _create_client(client, b, "other@beta.example")
    assert own["client"]["client_id"] == "CLI-001"
    assert len(client.get("/api/clients", headers=a).json()["clients"]) == 1

    # Seeded rate-card template per user; no demo clients/quotes.
    services = client.get("/api/services", headers=a).json()
    assert len(services["services"]) == 6
    assert client.get("/api/quotes", headers=a).json()["quotes"] == []
    assert client.get("/api/bookings", headers=a).json()["bookings"] == []


def test_settings_and_audit_per_user(client: TestClient) -> None:
    """Settings PATCH and audit entries never cross owners."""
    a = _auth(client, "a@example.com")
    b = _auth(client, "b@example.com")
    _create_client(client, a, "client@acme.example")

    patched = client.patch(
        "/api/settings", headers=a, json={"general": {"app_name": "A Studio"}}
    )
    assert patched.status_code == 200, patched.text
    assert (
        client.get("/api/settings", headers=a).json()["settings"]["general"]["app_name"]
        == "A Studio"
    )
    assert (
        client.get("/api/settings", headers=b).json()["settings"]["general"]["app_name"]
        == "QuoteFlow"
    )

    logs_a = client.get("/api/audit-logs", headers=a).json()["logs"]
    logs_b = client.get("/api/audit-logs", headers=b).json()["logs"]
    assert logs_a and all(e["mode"] == "live" for e in logs_a)
    assert logs_b == []


def test_anonymous_demo_unchanged(client: TestClient) -> None:
    """No Bearer: demo seed dataset and write guard exactly as before."""
    clients = client.get("/api/clients").json()["clients"]
    assert len(clients) == 5
    assert all(c["email"].endswith(".example") for c in clients)
    denied = client.post(
        "/api/clients",
        json={
            "full_name": "Nope",
            "email": "nope@acme.example",
            "timezone": "UTC",
        },
    )
    assert denied.status_code == 403


def test_auto_migrate_idempotent(tmp_path: Path) -> None:
    """run_migrations builds all tables; second run is a no-op."""
    url = f"sqlite:///{tmp_path / 'auto.db'}"
    assert run_migrations(url) is True
    assert run_migrations(url) is True
    engine = make_engine(url)
    from sqlalchemy import inspect

    tables = set(inspect(engine).get_table_names())
    assert {"users", "clients", "quotes", "bookings", "audit_logs"} <= tables


def test_auto_migrate_failure_is_honest(tmp_path: Path) -> None:
    """Bad DATABASE_URL returns False instead of raising/crashing."""
    assert run_migrations("sqlite:////nonexistent-dir-xyz/db.sqlite") is False
