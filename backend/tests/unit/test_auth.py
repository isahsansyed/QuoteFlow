"""Unit/API: foundation accounts — register, login, rotation, guards."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base, make_engine
from app.db.models import RefreshToken, User
from app.main import create_app
from app.repositories.file_store import FileStore
from app.services.auth import AuthService

PASSWORD = "correct horse battery"


@pytest.fixture()
def factory() -> sessionmaker[Session]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def client(factory: sessionmaker[Session], tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(FileStore(tmp_path / "store.json"), db_session_factory=factory)
    app.dependency_overrides[get_settings] = lambda: Settings(
        DATABASE_URL="sqlite://", JWT_SECRET="test-secret-for-unit-tests-0123456789"
    )
    with TestClient(app) as test_client:
        yield test_client


def _register(client: TestClient, email: str = "Ahsan@Example.com") -> dict:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _login(client: TestClient, email: str = "ahsan@example.com") -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_register_login_me_envelope(client: TestClient) -> None:
    user = _register(client)
    assert user["email"] == "ahsan@example.com"  # normalised lowercase
    assert user["role"] == "user" and user["plan"] == "free"
    assert "password" not in str(user)
    tokens = _login(client)
    assert tokens["token_type"] == "bearer" and tokens["expires_in"] == 900
    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["ok"] is True
    assert me.json()["data"]["id"] == user["id"]


def test_duplicate_and_weak_password_and_bad_email(client: TestClient) -> None:
    _register(client)
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"email": "ahsan@example.com", "password": PASSWORD},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"
    weak = client.post(
        "/api/v1/auth/register",
        json={"email": "b@example.com", "password": "short"},
    )
    assert weak.status_code == 422
    assert weak.json()["error"]["code"] == "VALIDATION_FAILED"
    bad = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": PASSWORD},
    )
    assert bad.status_code == 422


def test_login_failures_are_generic(client: TestClient) -> None:
    _register(client)
    wrong = client.post(
        "/api/v1/auth/login",
        json={"email": "ahsan@example.com", "password": "wrong password x"},
    )
    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "ghost@example.com", "password": PASSWORD},
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"] == unknown.json()["error"]


def test_refresh_rotates_and_reuse_revokes_family(client: TestClient) -> None:
    _register(client)
    first = _login(client)
    rotated = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )
    assert rotated.status_code == 200
    second = rotated.json()["data"]
    assert second["refresh_token"] != first["refresh_token"]
    # Reusing the revoked first token kills the whole family.
    reuse = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )
    assert reuse.status_code == 401
    killed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}
    )
    assert killed.status_code == 401


def test_logout_revokes_and_is_idempotent(client: TestClient) -> None:
    _register(client)
    tokens = _login(client)
    for _ in range(2):
        out = client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": tokens["refresh_token"]},
        )
        assert out.status_code == 200
    refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401


def test_me_requires_valid_bearer(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_TOKEN"


def test_suspended_and_deleted_cannot_login(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    _register(client)
    with factory() as session:
        user = session.scalar(select(User))
        assert user is not None
        user.is_active = False
        session.commit()
    suspended = client.post(
        "/api/v1/auth/login",
        json={"email": "ahsan@example.com", "password": PASSWORD},
    )
    assert suspended.status_code == 401
    with factory() as session:
        user = session.scalar(select(User))
        assert user is not None
        user.is_active = True
        user.deleted_at = datetime.now(UTC)
        session.commit()
    deleted = client.post(
        "/api/v1/auth/login",
        json={"email": "ahsan@example.com", "password": PASSWORD},
    )
    assert deleted.status_code == 401
    # Soft-deleted email stays taken (documented decision).
    again = client.post(
        "/api/v1/auth/register",
        json={"email": "ahsan@example.com", "password": PASSWORD},
    )
    assert again.status_code == 409


def test_expired_refresh_rejected(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    _register(client)
    tokens = _login(client)
    with factory() as session:
        row = session.scalar(select(RefreshToken))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(days=1)
        session.commit()
    expired = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert expired.status_code == 401


def test_admin_guard_and_metadata_only(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    _register(client)
    tokens = _login(client)
    forbidden = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert forbidden.status_code == 403
    with factory() as session:
        AuthService("x").create_super_admin(session, "admin@example.com", PASSWORD)
        session.commit()
    admin_tokens = _login(client, "admin@example.com")
    listing = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_tokens['access_token']}"},
    )
    assert listing.status_code == 200
    rows = listing.json()["data"]
    assert {row["email"] for row in rows} == {
        "ahsan@example.com",
        "admin@example.com",
    }
    assert all("password" not in str(row) for row in rows)


def test_unconfigured_auth_is_honest_503(tmp_path: Path) -> None:
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: Settings()
    with TestClient(app) as bare:
        response = bare.post(
            "/api/v1/auth/login",
            json={"email": "a@example.com", "password": PASSWORD},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "AUTH_NOT_CONFIGURED"
        health = bare.get("/api/health")
        assert health.status_code == 200  # demo unaffected
