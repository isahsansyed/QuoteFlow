"""Unit: demo assistant intents, live agent parse, proposal stub."""

import asyncio
import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import IntegrationError
from app.domain.models import (
    ExecutionMode,
    OwnerId,
    Quote,
    QuoteStatus,
)
from app.repositories.file_store import FileStore
from app.services.demo_assistant import DemoAssistant
from app.services.integrations import IntegrationsService, N8nAgentError
from app.services.proposal import ProposalService

NOW = 1_767_000_000_000  # fixed clock; seed bookings partly upcoming


def _demo(message: str, snapshot: Any = None) -> str:
    result = DemoAssistant(clock=lambda: NOW).answer("sess-1", message, snapshot)
    assert result["mode"] == "demo"
    return str(result["reply"])


def test_demo_summary_and_disclaimer() -> None:
    reply = _demo("hello")
    assert "$8,065.75" in reply
    assert "answered locally" in reply


def test_demo_send_is_simulation_only() -> None:
    reply = _demo("send email for QT-2026-005")
    assert "no real email will be sent" in reply
    assert "not sent" not in reply.split("Demo simulation")[0]


def test_demo_draft_labelled_not_sent() -> None:
    reply = _demo("draft follow-up for QT-2026-005")
    assert "(not sent)" in reply
    assert "Priya Nair" in reply


def test_demo_plural_intents_match() -> None:
    assert "Demo Clients" in _demo("list clients")
    assert "Demo Bookings" in _demo("show bookings")
    assert "Rate Card" in _demo("show services and prices")


def test_demo_malformed_snapshot_records_dropped() -> None:
    reply = _demo("summary", {"quotes": [None, 5], "clients": [None]})
    assert "Workspace Summary" in reply


def test_demo_snapshot_empty_bookings_stays_empty() -> None:
    reply = _demo("show booking list", {"bookings": []})
    assert "0 upcoming, 0 total" in reply
    assert "No bookings" in reply


def _agent_service(handler: Any) -> IntegrationsService:
    return IntegrationsService(transport=httpx.MockTransport(handler))


def _settings(**extra: Any) -> Settings:
    return Settings(
        DEMO_MODE="false",
        N8N_WEBHOOK_URL="https://n8n.example/webhook/dummy",
        **extra,
    )


def test_live_agent_success_session_override() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body == {"session_id": "sess-1", "message": "hi"}
        return httpx.Response(
            200, json={"session_id": "sess-2", "reply": "  hello back  "}
        )

    result = asyncio.run(
        _agent_service(handler).call_agent(_settings(), "sess-1", "hi")
    )
    assert result["reply"] == "hello back"
    assert result["session_id"] == "sess-2"
    assert result["source"] == "n8n_live"
    assert list(result) == ["ok", "session_id", "reply", "source", "latency_ms"]


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"output": "from output"}, "from output"),
        ([{"text": "from list"}], "from list"),
        ({"reply": {"a": 1}}, '{\n  "a": 1\n}'),
        ({"reply": 5, "output": "ignored"}, None),  # Node candidate semantics
        ({"reply": "   "}, None),
        ({}, None),
    ],
)
def test_live_agent_reply_shapes(payload: Any, expected: str | None) -> None:
    service = _agent_service(lambda _r: httpx.Response(200, json=payload))
    if expected is None:
        with pytest.raises(N8nAgentError) as caught:
            asyncio.run(service.call_agent(_settings(), "sess-1", "hi"))
        assert caught.value.http_status == 502
    else:
        result = asyncio.run(service.call_agent(_settings(), "sess-1", "hi"))
        assert result["reply"] == expected


def test_live_agent_plain_text_reply() -> None:
    service = _agent_service(lambda _r: httpx.Response(200, text=" plain "))
    result = asyncio.run(service.call_agent(_settings(), "sess-1", "hi"))
    assert result["reply"] == "plain"
    assert result["session_id"] == "sess-1"


def test_live_agent_http_error_and_timeout() -> None:
    service = _agent_service(lambda _r: httpx.Response(500, text="boom"))
    with pytest.raises(N8nAgentError) as caught:
        asyncio.run(service.call_agent(_settings(), "sess-1", "hi"))
    assert caught.value.http_status == 502
    assert "HTTP 500" in str(caught.value)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    service = _agent_service(slow)
    with pytest.raises(N8nAgentError) as caught:
        asyncio.run(
            service.call_agent(_settings(N8N_TIMEOUT_SECONDS="2"), "sess-1", "hi")
        )
    assert caught.value.http_status == 504
    assert "timed out after 2 seconds" in str(caught.value)


def test_live_agent_unconfigured_503() -> None:
    service = IntegrationsService()
    with pytest.raises(N8nAgentError) as caught:
        asyncio.run(service.call_agent(Settings(DEMO_MODE="false"), "sess-1", "hi"))
    assert caught.value.http_status == 503


def test_proposal_placeholders_without_links(tmp_path: Any) -> None:
    store = FileStore(tmp_path / "store.json")
    owner = OwnerId("owner")
    store.quotes.add(
        owner,
        Quote(
            quote_id="QT-2027-001",
            created_at="2027-01-01T00:00:00.000Z",
            client_id="CLI-404",
            service_id="SRV-404",
            units=Decimal(1),
            discount_pct=Decimal(0),
            market_adj_usd=Decimal(0),
            subtotal_usd=Decimal("100"),
            tax_usd=Decimal("10"),
            total_usd=Decimal("110"),
            status=QuoteStatus.DRAFT,
            valid_until="2027-02-01",
            doc_url="",
            notes="",
            execution_mode=ExecutionMode.DEMO,
        ),
    )
    service = ProposalService(
        store.quotes, store.clients, store.services, store.bookings
    )
    with pytest.raises(IntegrationError) as caught:
        service.generate(owner, "qt-2027-001", docs_configured=False)
    placeholders = caught.value.details["placeholders"]
    assert caught.value.status_code == 503
    assert placeholders["{{client_name}}"] == ""
    assert placeholders["{{service_name}}"] == "SRV-404"
    assert placeholders["{{tax_rate_pct}}"] == "10%"
    assert placeholders["{{booking_id}}"] == "Pending"
    assert placeholders["{{start_iso}}"] == "TBD"
