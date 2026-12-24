"""Unit: send prompt, RESULT parser, mocked-transport outcomes.

Success is claimed only on an explicit RESULT: SUCCESS marker;
figures in the prompt come only from the stored quote/rate card and
no meeting/doc link is invented. Real Gmail/n8n delivery remains
unproven without real credentials — the stub replies here and in
the golden fixture prove shape and state transitions only.
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.domain.models import Booking, BookingStatus, ExecutionMode
from app.main import create_app
from app.repositories.seed import SEED_QUOTES
from app.services.quote_send import build_send_prompt, parse_action_result

TEST_KEY = "unit-test-key-not-a-secret"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("RESULT: SUCCESS", (True, None)),
        ("- **RESULT:** SUCCESS, email sent", (True, None)),
        ("done\nresult: success", (True, None)),
        ("All done. RESULT: SUCCESS thanks", (True, None)),
        (
            "RESULT: FAILED - mailbox full",
            (False, "mailbox full"),
        ),
        (
            "RESULT: FAILED",
            (False, "The n8n agent reported RESULT: FAILED without a reason."),
        ),
        (
            "RESULT: MAYBE",
            (False, 'Unexpected RESULT marker value: "MAYBE".'),
        ),
        (
            "Email dispatched!",
            (False, "The workflow did not confirm the action completed."),
        ),
        ("", (False, "The workflow did not confirm the action completed.")),
        # A later FAILED line overrides an earlier SUCCESS (Node loop).
        ("RESULT: SUCCESS\nRESULT: FAILED - bounced", (False, "bounced")),
        ("RESULT: FAILED - bounced\nRESULT: SUCCESS", (True, None)),
    ],
)
def test_parse_action_result(reply: str, expected: tuple[bool, str | None]) -> None:
    assert parse_action_result(reply) == expected


def _enriched(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "client_name": "Elena Rostova",
        "service_name": "AI Automation Workflow (n8n)",
        "service_unit": "project",
        "base_rate_usd": 1200,
        "tax_rate_pct": 10,
    }
    base.update(overrides)
    return base


def _booking(**overrides: Any) -> Booking:
    fields: dict[str, Any] = {
        "booking_id": "BK-2026-001",
        "quote_id": "QT-2026-001",
        "client_id": "CLI-001",
        "calendar_event_id": "demo-event-901a4f",
        "start_iso": "2026-12-22T17:00:00.000Z",
        "end_iso": "2026-12-22T18:00:00.000Z",
        "timezone": "America/Los_Angeles",
        "meeting_type": "Project Kickoff",
        "status": BookingStatus.CONFIRMED,
        "deposit_paid": True,
        "notes": "Review schema.",
        "created_at": "2026-12-14T16:10:00.000Z",
        "execution_mode": ExecutionMode.DEMO,
    }
    fields.update(overrides)
    return Booking(**fields)


def test_prompt_exact_figures_and_meeting_without_invented_link() -> None:
    quote = SEED_QUOTES[0]  # QT-2026-001: 2 x $1,200, 5% off, +$150
    prompt = build_send_prompt(
        quote,
        _enriched(),
        [_booking()],
        "elena@northstarlogistics.example",
        "Your proposal",
        None,
    )
    assert 'Greeting: "Dear Elena,"' in prompt
    assert "Units: 2 (project)" in prompt
    assert "Amount (USD): $2,400.00" in prompt
    assert "Discount (5%): -$120.00" in prompt
    assert "Market Adjustment: +$150.00" in prompt
    assert "Subtotal: $2,422.50" in prompt
    assert "Tax (10%): $242.25" in prompt
    assert "Total: $2,664.75" in prompt
    assert 'Valid Until: "2026-10-18"' in prompt
    assert "Kickoff Meeting Details" in prompt
    assert "22 Dec 2026, 9:00 AM (America/Los_Angeles)" in prompt
    assert 'Calendar Event ID: "demo-event-901a4f"' in prompt
    assert "do NOT invent a Zoom link" in prompt
    assert "Proposal Document link" not in prompt
    assert "join the scheduled meeting" in prompt


def test_prompt_meeting_link_from_notes_and_doc_url() -> None:
    quote = SEED_QUOTES[0]
    from dataclasses import replace

    quote = replace(quote, doc_url="https://docs.example/proposal")
    prompt = build_send_prompt(
        quote,
        _enriched(),
        [_booking(notes="Join https://meet.example/abc now")],
        "elena@northstarlogistics.example",
        "Your proposal",
        'Note "quoted"\nsecond line',
    )
    assert 'Meeting Link: "https://meet.example/abc".' in prompt
    assert 'Proposal Document link: "https://docs.example/proposal".' in prompt
    # Sanitized: quotes/newlines cannot break out of the prompt field.
    assert "Additional note: \"Note 'quoted' second line\"." in prompt


def test_prompt_cancelled_booking_and_no_booking() -> None:
    quote = SEED_QUOTES[0]
    cancelled = build_send_prompt(
        quote,
        _enriched(),
        [_booking(status=BookingStatus.CANCELLED)],
        "elena@northstarlogistics.example",
        "Your proposal",
        None,
    )
    assert "Kickoff Meeting Details" not in cancelled
    assert "reply to confirm or schedule a kickoff call" in cancelled


def _client(tmp_path: Path, settings: Settings, handler: Any) -> TestClient:
    from app.repositories.file_store import FileStore

    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.integrations.transport = httpx.MockTransport(handler)
    return TestClient(app)


def _issue(client: TestClient, bound: dict[str, Any]) -> tuple[str, str]:
    response = client.post(
        "/api/confirmations",
        json={"action": "send_quote_email", "payload": bound},
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 201
    body = response.json()
    return body["confirmation_token"], body["verification_code"]


_BOUND = {
    "quote_id": "QT-2026-006",
    "recipient_email": "m.chen@veridianhealth.example",
    "total_usd": 627,
    "subject": "Your proposal",
    "custom_message": None,
    "dispatch_to_n8n": True,
}


def _send_body(token: str, code: str) -> dict[str, Any]:
    return {
        "confirmation_token": token,
        "verification_code": code,
        "recipient_email": "m.chen@veridianhealth.example",
        "subject": "Your proposal",
        "dispatch_to_n8n": True,
    }


def test_success_sheets_configured_reports_honestly(tmp_path: Path) -> None:
    prompts: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        prompts.append(json.loads(request.content))
        return httpx.Response(200, json={"reply": "RESULT: SUCCESS"})

    settings = Settings(
        DEMO_MODE="false",
        ADMIN_API_KEY=TEST_KEY,
        N8N_WEBHOOK_URL="https://n8n.example/webhook/dummy",
        GOOGLE_SPREADSHEET_ID="sheet-id",
        GOOGLE_SERVICE_ACCOUNT_FILE="/tmp/not-a-real-credential.json",
    )
    client = _client(tmp_path, settings, handler)
    token, code = _issue(client, _BOUND)
    response = client.post(
        "/api/quotes/QT-2026-006/send",
        json=_send_body(token, code),
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["quote"]["status"] == "Sent"
    assert body["sheets_sync"]["ok"] is False
    assert "not available in the Python backend yet" in body["sheets_sync"]["error"]
    assert body["message"].startswith("Email sent via n8n, but Google Sheets")
    assert prompts[0]["session_id"].startswith("qf-send-QT-2026-006-")
    assert "Total: $627.00" in prompts[0]["message"]


def test_timeout_maps_to_502_status_unchanged(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    settings = Settings(
        DEMO_MODE="false",
        ADMIN_API_KEY=TEST_KEY,
        N8N_WEBHOOK_URL="https://n8n.example/webhook/dummy",
    )
    client = _client(tmp_path, settings, handler)
    token, code = _issue(client, _BOUND)
    response = client.post(
        "/api/quotes/QT-2026-006/send",
        json=_send_body(token, code),
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 502
    assert response.json()["code"] == "EMAIL_DELIVERY_FAILED"
    assert "timed out after 45 seconds" in response.json()["error"]
    assert 'Quote status remains "Draft"' in response.json()["error"]
    quote = client.get(
        "/api/quotes/QT-2026-006", headers={"x-admin-key": TEST_KEY}
    ).json()["quote"]
    assert quote["status"] == "Draft"


def test_in_progress_duplicate_409(tmp_path: Path) -> None:
    settings = Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY)
    from app.repositories.file_store import FileStore

    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.idempotency.begin(
        "send_quote_email",
        "dup-1",
        "in progress",
        {"quote_id": "QT-2026-006", "body": {}},
    )
    client = TestClient(app)
    response = client.post(
        "/api/quotes/QT-2026-006/send",
        json={},
        headers={"x-admin-key": TEST_KEY, "idempotency-key": "dup-1"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "REQUEST_IN_PROGRESS"
    assert "duplicate send-email request" in response.json()["error"]


def test_decimal_figures_in_prompt() -> None:
    quote = SEED_QUOTES[5]  # QT-2026-006 Draft, 6 hours x $95
    assert quote.total_usd == Decimal("627")
    prompt = build_send_prompt(
        quote,
        _enriched(
            client_name="Marcus Chen",
            service_name="API & Database Audit",
            service_unit="hour",
            base_rate_usd=95,
        ),
        [],
        "m.chen@veridianhealth.example",
        "Your proposal",
        None,
    )
    assert "Units: 6 (hour)" in prompt
    assert "Amount (USD): $570.00" in prompt
    assert "Discount" not in prompt
    assert "Market Adjustment" not in prompt
