"""Slice 4: profile, workspace settings, plan gating, admin god."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base, make_engine
from app.db.models import EmailOutbox
from app.domain.models import ExecutionMode, Quote, QuoteStatus
from app.main import create_app
from app.repositories.file_store import FileStore
from app.services.quote_send import build_send_prompt

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new password"


@pytest.fixture()
def factory() -> sessionmaker[Session]:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def client(factory: sessionmaker[Session], tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(FileStore(tmp_path / "store.json"), db_session_factory=factory)
    app.dependency_overrides[get_settings] = lambda: Settings(
        DATABASE_URL="sqlite://",
        JWT_SECRET="test-secret-with-at-least-32-characters",
        SUPER_ADMIN_EMAIL="boss@example.com",
    )
    with TestClient(app) as test_client:
        yield test_client


def _register(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _headers(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def test_profile_name_password_and_sessions(client: TestClient) -> None:
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")
    patched = client.patch(
        "/api/v1/profile", json={"display_name": "  Ahsan  "}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["display_name"] == "Ahsan"

    wrong = client.post(
        "/api/v1/profile/password",
        json={"current_password": "nope nope nope", "new_password": NEW_PASSWORD},
        headers=headers,
    )
    assert wrong.status_code == 401

    changed = client.post(
        "/api/v1/profile/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.json()["data"]["other_sessions_revoked"] is True
    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": NEW_PASSWORD},
    )
    assert new_login.status_code == 200


def test_email_change_token_flow_and_outbox(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")
    requested = client.post(
        "/api/v1/profile/email-change",
        json={"new_email": "New@Example.com", "password": PASSWORD},
        headers=headers,
    )
    assert requested.status_code == 200
    data = requested.json()["data"]
    assert data["pending_email"] == "new@example.com"
    assert data["delivery"] == "pending"
    assert "token" not in str(data)

    profile = client.get("/api/v1/profile", headers=headers).json()["data"]
    assert profile["email"] == "user@example.com"  # old stays until verified
    assert profile["pending_email"] == "new@example.com"

    with factory() as session:
        outbox = session.scalar(select(EmailOutbox))
        assert outbox is not None and outbox.status == "pending"
        raw_token = outbox.payload["token"]

    bad = client.post("/api/v1/profile/email-change/verify", json={"token": "x" * 40})
    assert bad.status_code == 401
    verified = client.post(
        "/api/v1/profile/email-change/verify", json={"token": raw_token}
    )
    assert verified.status_code == 200
    assert verified.json()["data"]["email"] == "new@example.com"
    # Token is single-use.
    again = client.post(
        "/api/v1/profile/email-change/verify", json={"token": raw_token}
    )
    assert again.status_code == 401


def test_own_account_soft_delete(client: TestClient) -> None:
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")
    deleted = client.request(
        "DELETE", "/api/v1/profile", json={"password": PASSWORD}, headers=headers
    )
    assert deleted.status_code == 200
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    assert login.status_code == 401
    # Email stays taken (no identity inheritance).
    again = client.post(
        "/api/v1/auth/register",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    assert again.status_code == 409


def test_workspace_settings_and_branding_gate(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")

    view = client.get("/api/v1/workspace/settings", headers=headers)
    assert view.status_code == 200
    assert view.json()["data"]["booking"]["working_hours_start"] == "09:00"

    # Free plan: custom branding (signature/logo) is paid-only.
    blocked = client.patch(
        "/api/v1/workspace/settings",
        json={"business": {"email_signature": "Regards, User"}},
        headers=headers,
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "FEATURE_NOT_IN_PLAN"

    ok = client.patch(
        "/api/v1/workspace/settings",
        json={
            "business": {"business_name": "User Studio"},
            "booking": {"buffer_mins": 15, "default_duration_mins": 45},
            "default_tax_rate_pct": 5,
        },
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["business"]["business_name"] == "User Studio"
    assert data["booking"]["buffer_mins"] == 15
    assert data["quotes"]["default_tax_rate_pct"] == 5


def test_admin_god_feature_edit_takes_effect(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    admin = _headers(client, "boss@example.com")
    headers = _headers(client, "user@example.com")

    features = client.get("/api/v1/admin/features", headers=admin)
    assert features.status_code == 200
    keys = {f["key"] for f in features.json()["data"]}
    assert {"clients", "market_research", "custom_branding"} <= keys

    # Normal user cannot touch god controls.
    denied = client.patch(
        "/api/v1/admin/features/clients", json={"free_limit": 1}, headers=headers
    )
    assert denied.status_code == 403

    # Admin tightens free clients to 1; next creates hit the wall.
    patched = client.patch(
        "/api/v1/admin/features/clients", json={"free_limit": 1}, headers=admin
    )
    assert patched.status_code == 200
    first = client.post(
        "/api/clients",
        json={
            "full_name": "One",
            "company": "One Co",
            "email": "one@example.com",
            "timezone": "UTC",
        },
        headers=headers,
    )
    assert first.status_code == 201, first.text
    second = client.post(
        "/api/clients",
        json={
            "full_name": "Two",
            "company": "Two Co",
            "email": "two@example.com",
            "timezone": "UTC",
        },
        headers=headers,
    )
    assert second.status_code == 403
    assert second.json()["code"] == "PLAN_LIMIT_REACHED"

    # Admin opens branding to free; signature now saves.
    client.patch(
        "/api/v1/admin/features/custom_branding",
        json={"free_enabled": True},
        headers=admin,
    )
    saved = client.patch(
        "/api/v1/workspace/settings",
        json={"business": {"email_signature": "Regards, User"}},
        headers=headers,
    )
    assert saved.status_code == 200


def test_paid_user_not_gated_and_research_gate(client: TestClient) -> None:
    _register(client, "boss@example.com")
    user = _register(client, "user@example.com")
    admin = _headers(client, "boss@example.com")
    headers = _headers(client, "user@example.com")

    research = client.post(
        "/api/research/market-rate",
        json={"service_id": "SRV-01"},
        headers=headers,
    )
    assert research.status_code == 403
    assert research.json()["code"] == "FEATURE_NOT_IN_PLAN"

    client.patch(
        f"/api/v1/admin/users/{user['id']}", json={"plan": "paid"}, headers=admin
    )
    # Paid passes the gate (then fails honestly: n8n not configured).
    research = client.post(
        "/api/research/market-rate",
        json={"service_id": "SRV-01"},
        headers=headers,
    )
    assert research.status_code != 403


def test_services_crud_owner_scoped_and_gated(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    _register(client, "other@example.com")
    headers = _headers(client, "user@example.com")
    other = _headers(client, "other@example.com")

    # Free rate card is seeded at the limit (6): create is gated.
    blocked = client.post(
        "/api/services",
        json={
            "service_name": "Extra",
            "category": "AI",
            "unit": "project",
            "base_rate_usd": 500,
        },
        headers=headers,
    )
    assert blocked.status_code == 403

    # Edit + deactivate own service; other user edits only their copy.
    edited = client.patch(
        "/api/services/SRV-01",
        json={"base_rate_usd": 2600, "active": False},
        headers=headers,
    )
    assert edited.status_code == 200
    assert edited.json()["service"]["base_rate_usd"] == 2600
    assert edited.json()["service"]["active"] is False
    other_view = client.get("/api/services/SRV-01", headers=other)
    assert other_view.json()["service"]["base_rate_usd"] != 2600

    deleted = client.delete("/api/services/SRV-06", headers=headers)
    assert deleted.status_code == 200
    gone = client.get("/api/services/SRV-06", headers=headers)
    assert gone.status_code == 404
    # Now under the limit: create works and gets a fresh id.
    created = client.post(
        "/api/services",
        json={
            "service_name": "Extra",
            "category": "AI",
            "unit": "project",
            "base_rate_usd": 500,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["service"]["service_id"] == "SRV-07"


def test_working_hours_and_confirmation_toggle(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")

    # Owner timezone UTC, Mon-Fri 09:00-17:00 by default after patch.
    client.patch(
        "/api/settings",
        json={"general": {"default_timezone": "UTC"}},
        headers=headers,
    )
    client.patch(
        "/api/v1/workspace/settings",
        json={"booking": {"working_days": "mon,tue,wed,thu,fri"}},
        headers=headers,
    )
    # 2026-12-26 is a Saturday; 2026-12-28 is a Monday.
    saturday = client.post(
        "/api/bookings/availability",
        json={
            "start_iso": "2026-12-26T10:00:00Z",
            "end_iso": "2026-12-26T11:00:00Z",
            "timezone": "UTC",
        },
        headers=headers,
    )
    assert saturday.status_code == 200, saturday.text
    assert saturday.json()["available"] is False
    assert saturday.json()["within_working_hours"] is False

    monday = client.post(
        "/api/bookings/availability",
        json={
            "start_iso": "2026-12-28T10:00:00Z",
            "end_iso": "2026-12-28T11:00:00Z",
            "timezone": "UTC",
        },
        headers=headers,
    )
    assert monday.json()["available"] is True
    assert monday.json()["within_working_hours"] is True


def test_signature_in_send_prompt() -> None:
    quote = Quote(
        quote_id="QT-2026-001",
        created_at="2026-12-25T00:00:00Z",
        client_id="CLI-001",
        service_id="SRV-01",
        units=Decimal(1),
        discount_pct=Decimal(0),
        market_adj_usd=Decimal(0),
        subtotal_usd=Decimal(100),
        tax_usd=Decimal(0),
        total_usd=Decimal(100),
        status=QuoteStatus.DRAFT,
        valid_until="2027-01-25",
        doc_url="",
        notes="",
        execution_mode=ExecutionMode.LOCAL,
    )
    enriched = {
        "client_name": "Client One",
        "service_name": "Service",
        "service_unit": "project",
        "base_rate_usd": 100,
        "tax_rate_pct": 0,
    }
    prompt = build_send_prompt(
        quote,
        enriched,
        [],
        "client@example.com",
        "Quote",
        None,
        email_signature="Regards, Ahsan — User Studio",
        business_name="User Studio",
    )
    assert "Regards, Ahsan" in prompt
    plain = build_send_prompt(quote, enriched, [], "client@example.com", "Quote", None)
    assert "Best regards, QuoteFlow Team" in plain


def test_admin_sees_pending_email_address_only(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")
    admin = _headers(client, "boss@example.com")
    client.post(
        "/api/v1/profile/email-change",
        json={"new_email": "new@example.com", "password": PASSWORD},
        headers=headers,
    )
    users = client.get("/api/v1/admin/users", headers=admin).json()["data"]
    row = next(u for u in users if u["email"] == "user@example.com")
    assert row["pending_email"] == "new@example.com"
    assert "token" not in str(row)


def test_booking_confirmation_toggle_off_skips_token(client: TestClient) -> None:
    _register(client, "boss@example.com")
    _register(client, "user@example.com")
    headers = _headers(client, "user@example.com")
    client.patch(
        "/api/settings",
        json={
            "general": {"default_timezone": "UTC"},
            "security": {"require_booking_confirmation": False},
        },
        headers=headers,
    )
    created_client = client.post(
        "/api/clients",
        json={
            "full_name": "Client One",
            "company": "One Co",
            "email": "client@example.com",
            "timezone": "UTC",
        },
        headers=headers,
    ).json()["client"]
    quote = client.post(
        "/api/quotes",
        json={
            "client_id": created_client["client_id"],
            "service_id": "SRV-01",
            "units": 1,
            "valid_until": "2027-01-31",
        },
        headers=headers,
    )
    assert quote.status_code == 201, quote.text
    booking = client.post(
        "/api/bookings",
        json={
            "confirmation_token": "confirmation-disabled",
            "client_email": "client@example.com",
            "quote_id": quote.json()["quote"]["quote_id"],
            "start_iso": "2026-12-28T10:00:00Z",
            "end_iso": "2026-12-28T11:00:00Z",
            "timezone": "UTC",
            "meeting_type": "Kickoff",
        },
        headers=headers,
    )
    assert booking.status_code == 201, booking.text
