"""Unit/API: Phase 3 per-user Google OAuth, mocked Google transport.

Proves the flow shape and state transitions only — real Google
delivery stays unproven until Ahsan's Cloud app credentials exist.
Tokens must be encrypted at rest, admin sees the linked address
only, and Gmail/Calendar success is claimed only on Google's reply.
"""

import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base, make_engine
from app.db.models import EmailOutbox, IntegrationCredential
from app.main import create_app
from app.repositories.file_store import FileStore
from app.services.google_oauth import GoogleOAuthService

PASSWORD = "correct horse battery"
FERNET_KEY = Fernet.generate_key().decode()
CALLS: list[httpx.Request] = []


def _handler(request: httpx.Request) -> httpx.Response:
    CALLS.append(request)
    url = str(request.url)
    if "oauth2.googleapis.com/token" in url:
        body = parse_qs(request.content.decode())
        if body.get("grant_type") == ["refresh_token"]:
            return httpx.Response(
                200, json={"access_token": "access-refreshed", "expires_in": 3600}
            )
        assert body.get("code_verifier"), "PKCE verifier must be sent"
        return httpx.Response(
            200,
            json={
                "access_token": "access-1",
                "refresh_token": "refresh-1",
                "expires_in": 3600,
                "scope": "openid gmail.send calendar.events",
            },
        )
    if "userinfo" in url:
        return httpx.Response(200, json={"email": "Owner@Gmail.example"})
    if "gmail.googleapis.com" in url:
        return httpx.Response(200, json={"id": "gmail-msg-1"})
    if "calendar/v3" in url:
        return httpx.Response(201, json={"id": "cal-event-1"})
    if "revoke" in url:
        return httpx.Response(200, json={})
    return httpx.Response(404, json={})


@pytest.fixture()
def factory() -> sessionmaker[Session]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "DATABASE_URL": "sqlite://",
        "JWT_SECRET": "unit-test-jwt-secret-not-real",
        "SUPER_ADMIN_EMAIL": "admin@example.com",
        "GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
        "GOOGLE_CLIENT_SECRET": "unit-test-google-secret",
        "GOOGLE_REDIRECT_URI": "http://testserver/api/v1/integrations/google/callback",
        "INTEGRATION_ENCRYPTION_KEY": FERNET_KEY,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def client(factory: sessionmaker[Session], tmp_path: Path) -> Iterator[TestClient]:
    CALLS.clear()
    app = create_app(FileStore(tmp_path / "store.json"), db_session_factory=factory)
    app.dependency_overrides[get_settings] = lambda: _settings()
    app.state.google_transport = httpx.MockTransport(_handler)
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


def _connect(client: TestClient, headers: dict[str, str]) -> None:
    started = client.post("/api/v1/integrations/google/connect", headers=headers)
    assert started.status_code == 200, started.text
    url = started.json()["data"]["authorization_url"]
    params = parse_qs(urlparse(url).query)
    assert params["code_challenge_method"] == ["S256"]
    assert "gmail.send" in params["scope"][0]
    assert "spreadsheets" not in params["scope"][0]
    callback = client.get(
        "/api/v1/integrations/google/callback",
        params={"code": "auth-code", "state": params["state"][0]},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert "google=connected" in callback.headers["location"]


def test_connect_status_encryption_and_admin_address_only(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    headers = _auth(client, "owner@example.com")
    status = client.get("/api/v1/integrations/google/status", headers=headers)
    assert status.json()["data"]["connected"] is False

    _connect(client, headers)
    status = client.get("/api/v1/integrations/google/status", headers=headers)
    data = status.json()["data"]
    assert data["connected"] is True
    assert data["linked_email"] == "owner@gmail.example"
    assert "access-1" not in status.text

    with factory() as session:
        row = session.scalar(select(IntegrationCredential))
        assert row is not None
        assert row.access_token_encrypted != "access-1"
        assert "access-1" not in row.access_token_encrypted
        service = GoogleOAuthService(_settings(), factory)
        assert service.decrypt(row.access_token_encrypted) == "access-1"
        assert row.refresh_token_encrypted is not None
        assert service.decrypt(row.refresh_token_encrypted) == "refresh-1"

    admin = _auth(client, "admin@example.com")
    users = client.get("/api/v1/admin/users", headers=admin)
    assert users.status_code == 200
    linked = {u["email"]: u["linked_google_email"] for u in users.json()["data"]}
    assert linked["owner@example.com"] == "owner@gmail.example"
    assert "access-1" not in users.text and "refresh-1" not in users.text


def test_state_csrf_rejected(client: TestClient) -> None:
    headers = _auth(client, "owner@example.com")
    client.post("/api/v1/integrations/google/connect", headers=headers)
    callback = client.get(
        "/api/v1/integrations/google/callback",
        params={"code": "auth-code", "state": "forged-state"},
        follow_redirects=False,
    )
    assert "google=error" in callback.headers["location"]
    status = client.get("/api/v1/integrations/google/status", headers=headers)
    assert status.json()["data"]["connected"] is False


def test_unconfigured_honest_503(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    app = create_app(FileStore(tmp_path / "store.json"), db_session_factory=factory)
    app.dependency_overrides[get_settings] = lambda: _settings(
        GOOGLE_CLIENT_ID=None,
        GOOGLE_CLIENT_SECRET=None,
        INTEGRATION_ENCRYPTION_KEY=None,
    )
    with TestClient(app) as client:
        headers = _auth(client, "owner@example.com")
        status = client.get("/api/v1/integrations/google/status", headers=headers)
        assert status.json()["data"]["configured"] is False
        connect = client.post("/api/v1/integrations/google/connect", headers=headers)
        assert connect.status_code == 503
        assert connect.json()["error"]["code"] == "INTEGRATION_NOT_CONFIGURED"
        # Demo untouched.
        assert client.get("/api/health").status_code == 200
        assert len(client.get("/api/clients").json()["clients"]) == 5


def _workspace_with_quote(
    client: TestClient, headers: dict[str, str]
) -> tuple[str, str]:
    client.patch(
        "/api/settings",
        headers=headers,
        json={
            "general": {"default_timezone": "UTC"},
            "security": {
                "require_email_confirmation": False,
                "require_booking_confirmation": False,
            },
        },
    )
    created = client.post(
        "/api/clients",
        headers=headers,
        json={
            "full_name": "Real Client",
            "company": "Acme",
            "email": "client@example.com",
            "timezone": "UTC",
        },
    ).json()["client"]
    quote = client.post(
        "/api/quotes",
        headers=headers,
        json={
            "client_id": created["client_id"],
            "service_id": "SRV-01",
            "units": 1,
            "valid_until": "2027-01-31",
        },
    )
    assert quote.status_code == 201, quote.text
    return created["client_id"], quote.json()["quote"]["quote_id"]


def test_quote_send_via_owner_gmail_and_booking_calendar(
    client: TestClient,
) -> None:
    headers = _auth(client, "owner@example.com")
    _connect(client, headers)
    _, quote_id = _workspace_with_quote(client, headers)

    sent = client.post(
        f"/api/quotes/{quote_id}/send",
        headers=headers,
        json={
            "confirmation_token": "confirmation-disabled",
            "recipient_email": "client@example.com",
            "subject": "Your proposal",
            "dispatch_to_n8n": True,
        },
    )
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["execution_mode"] == "google_live"
    assert body["gmail_message_id"] == "gmail-msg-1"
    assert body["quote"]["status"] == "Sent"
    gmail_call = next(r for r in CALLS if "gmail.googleapis.com" in str(r.url))
    import json

    raw = json.loads(gmail_call.content)["raw"]
    decoded = base64.urlsafe_b64decode(raw).decode(errors="replace")
    assert "client@example.com" in decoded
    assert "$2,640.00" in decoded  # SRV-01 2400 + 10% tax, exact figure

    booking = client.post(
        "/api/bookings",
        headers=headers,
        json={
            "confirmation_token": "confirmation-disabled",
            "client_email": "client@example.com",
            "quote_id": quote_id,
            "start_iso": "2026-12-28T10:00:00Z",
            "end_iso": "2026-12-28T11:00:00Z",
            "timezone": "UTC",
            "meeting_type": "Kickoff",
            "dispatch_to_n8n": True,
        },
    )
    assert booking.status_code == 201, booking.text
    created = booking.json()
    assert created["execution_mode"] == "google_live"
    assert created["booking"]["calendar_event_id"] == "cal-event-1"
    assert created["booking"]["status"] == "Confirmed"


def test_booking_local_fallback_when_not_connected(client: TestClient) -> None:
    headers = _auth(client, "owner@example.com")
    _, quote_id = _workspace_with_quote(client, headers)
    booking = client.post(
        "/api/bookings",
        headers=headers,
        json={
            "confirmation_token": "confirmation-disabled",
            "client_email": "client@example.com",
            "quote_id": quote_id,
            "start_iso": "2026-12-28T10:00:00Z",
            "end_iso": "2026-12-28T11:00:00Z",
            "timezone": "UTC",
            "meeting_type": "Kickoff",
            "dispatch_to_n8n": True,
        },
    )
    assert booking.status_code == 201, booking.text
    assert booking.json()["execution_mode"] == "local"
    assert "not connected" in booking.json()["message"]


def test_disconnect_revokes_and_isolation(client: TestClient) -> None:
    a = _auth(client, "a@example.com")
    b = _auth(client, "b@example.com")
    _connect(client, a)
    # B never sees A's connection.
    status_b = client.get("/api/v1/integrations/google/status", headers=b)
    assert status_b.json()["data"]["connected"] is False

    gone = client.post("/api/v1/integrations/google/disconnect", headers=a)
    assert gone.json()["data"]["disconnected"] is True
    assert gone.json()["data"]["connected"] is False
    assert any("revoke" in str(r.url) for r in CALLS)


def test_expired_access_token_refreshes(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    headers = _auth(client, "owner@example.com")
    _connect(client, headers)
    with factory() as session:
        row = session.scalar(select(IntegrationCredential))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        session.commit()
    _, quote_id = _workspace_with_quote(client, headers)
    sent = client.post(
        f"/api/quotes/{quote_id}/send",
        headers=headers,
        json={
            "confirmation_token": "confirmation-disabled",
            "recipient_email": "client@example.com",
            "subject": "Your proposal",
            "dispatch_to_n8n": True,
        },
    )
    assert sent.status_code == 200, sent.text
    refresh_calls = [
        r
        for r in CALLS
        if "oauth2.googleapis.com/token" in str(r.url) and b"refresh_token" in r.content
    ]
    assert refresh_calls, "expired token must refresh before Gmail send"


def test_email_change_delivered_from_admin_gmail(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    admin = _auth(client, "admin@example.com")
    _connect(client, admin)
    user = _auth(client, "user@example.com")
    response = client.post(
        "/api/v1/profile/email-change",
        headers=user,
        json={"new_email": "new@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["delivery"] == "sent"
    with factory() as session:
        row = session.scalar(select(EmailOutbox))
        assert row is not None
        assert row.status == "sent" and row.sent_at is not None
        assert "token" not in row.payload  # raw token cleared after send
    gmail_call = next(r for r in CALLS if "gmail.googleapis.com" in str(r.url))
    import json

    decoded = base64.urlsafe_b64decode(json.loads(gmail_call.content)["raw"]).decode(
        errors="replace"
    )
    assert "new@example.com" in decoded
    assert "/verify-email?token=" in decoded


def test_connected_google_drives_legacy_status_test_and_send(
    client: TestClient,
) -> None:
    """Regression: connected Google must light legacy cards/gates."""
    headers = _auth(client, "owner@example.com")
    _connect(client, headers)
    _, quote_id = _workspace_with_quote(client, headers)

    status = client.get("/api/integrations/status", headers=headers)
    assert status.status_code == 200, status.text
    items = {i["id"]: i for i in status.json()["integrations"]}
    for key in ("gmail", "google_calendar"):
        assert items[key]["status"] == "Connected", items[key]
        assert items[key]["configured"] is True
        assert items[key]["supports_test"] is True
        assert "your Google account" in items[key]["config_summary"]
    # Others stay honest.
    assert items["google_sheets"]["status"] == "Not configured"
    assert items["n8n_mcp_client"]["status"] == "Not configured"

    for key in ("gmail", "google_calendar"):
        probe = client.post(f"/api/integrations/test/{key}", headers=headers)
        assert probe.status_code == 200, probe.text
        assert probe.json()["status"] == "Connected"

    # UI payload without the legacy n8n flag still sends via Gmail.
    sent = client.post(
        f"/api/quotes/{quote_id}/send",
        headers=headers,
        json={
            "confirmation_token": "confirmation-disabled",
            "recipient_email": "client@example.com",
            "subject": "Your proposal",
            "dispatch_to_n8n": False,
        },
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["execution_mode"] == "google_live"
