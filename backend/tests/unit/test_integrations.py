"""Unit: status derivation matrix + n8n probe via mocked transport."""

import asyncio
from collections.abc import Callable

import httpx

from app.core.config import Settings
from app.core.constants import IntegrationStatus
from app.services.integrations import IntegrationsService, derive_status

COUNTS = {"services": 6, "clients": 5, "quotes": 6, "bookings": 3}


def _settings(**kw: str) -> Settings:
    return Settings(DEMO_MODE="false", ADMIN_API_KEY="k", **kw)  # type: ignore[arg-type]


def test_derive_status_matrix() -> None:
    assert derive_status(False, None) is IntegrationStatus.NOT_CONFIGURED
    assert derive_status(False, True) is IntegrationStatus.NOT_CONFIGURED
    assert derive_status(True, None) is IntegrationStatus.NOT_CHECKED
    assert derive_status(True, True) is IntegrationStatus.CONNECTED
    assert derive_status(True, False) is IntegrationStatus.CONNECTION_ERROR


def test_unconfigured_list_never_connected() -> None:
    items = IntegrationsService().status_list(_settings())
    assert [i["status"] for i in items] == ["Not configured"] * 7
    assert all(i["last_checked_at"] is None for i in items)


def test_configured_unprobed_is_not_checked_not_connected() -> None:
    settings = _settings(
        N8N_WEBHOOK_URL="https://n8n.example.com/webhook/secret-path",
        TAVILY_API_KEY="x",
    )
    items = {i["id"]: i for i in IntegrationsService().status_list(settings)}
    assert items["n8n_mcp_client"]["status"] == "Not checked"
    assert items["gmail"]["status"] == "Via n8n"  # delegated, honest (#18)
    assert items["tavily"]["status"] == "Not checked"  # direct key, no probe
    assert "secret-path" not in items["n8n_mcp_client"]["config_summary"]
    assert "n8n.example.com" in items["n8n_mcp_client"]["config_summary"]


def _probe(handler: Callable[[httpx.Request], httpx.Response]) -> tuple:
    service = IntegrationsService(transport=httpx.MockTransport(handler))
    settings = _settings(N8N_WEBHOOK_URL="https://n8n.example.com/webhook/x")
    result = asyncio.run(service.test_n8n(settings))
    return service, settings, result


def test_n8n_probe_success_connects_and_sticks() -> None:
    service, settings, result = _probe(
        lambda req: httpx.Response(200, json={"reply": "ok"})
    )
    assert result.status is IntegrationStatus.CONNECTED
    assert result.latency_ms is not None
    items = {i["id"]: i for i in service.status_list(settings)}
    assert items["n8n_mcp_client"]["status"] == "Connected"
    assert items["n8n_mcp_client"]["last_checked_at"] is not None
    assert items["gmail"]["status"] == "Via n8n"  # never mirrors probe (#18)


def test_n8n_probe_http_error() -> None:
    service, settings, result = _probe(lambda req: httpx.Response(500, text="boom"))
    assert result.status is IntegrationStatus.CONNECTION_ERROR
    assert "HTTP 500" in result.message
    items = {i["id"]: i for i in service.status_list(settings)}
    assert items["n8n_mcp_client"]["status"] == "Connection error"
    assert items["n8n_mcp_client"]["last_checked_at"] is not None  # failure time (#19)


def test_n8n_probe_empty_reply_is_error() -> None:
    _, _, result = _probe(lambda req: httpx.Response(200, json={}))
    assert result.status is IntegrationStatus.CONNECTION_ERROR
    assert "valid reply" in result.message


def test_n8n_probe_timeout() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    service, settings, result = _probe(handler)
    assert result.status is IntegrationStatus.CONNECTION_ERROR
    assert "timed out after 15 seconds" in result.message
    items = {i["id"]: i for i in service.status_list(settings)}
    assert items["n8n_mcp_client"]["last_error"] == "Timed out after 15s"


def test_n8n_probe_network_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    _, _, result = _probe(handler)
    assert result.status is IntegrationStatus.CONNECTION_ERROR
    assert result.message.startswith("Network error reaching n8n webhook.")


def test_n8n_invalid_url_records_connection_error() -> None:
    service = IntegrationsService()
    settings = _settings(N8N_WEBHOOK_URL="not a url")
    result = asyncio.run(service.test_n8n(settings))
    assert result.status is IntegrationStatus.CONNECTION_ERROR
    assert result.latency_ms is None
    items = {i["id"]: i for i in service.status_list(settings)}
    assert items["n8n_mcp_client"]["status"] == "Connection error"  # no stale (#19)
    assert items["n8n_mcp_client"]["last_checked_at"] is not None


def test_sheets_sync_configured_valid_creds_honest_unavailable() -> None:
    service = IntegrationsService()
    settings = _settings(
        GOOGLE_SPREADSHEET_ID="dummy-id-123456",
        GOOGLE_SERVICE_ACCOUNT_JSON=(
            '{"client_email":"a@b.example","private_key":"-----BEGIN'
            ' PRIVATE KEY-----\\nx\\n-----END PRIVATE KEY-----"}'
        ),
    )
    res = asyncio.run(service.sync_sheets(settings, COUNTS))
    assert res["ok"] is False
    assert res["status"] == "Connection error"
    assert "not available in the Python backend yet" in res["error"]
    status = service.sheets_status(settings)
    assert status["status"] == "Connection error"
    assert status["last_checked_at"] is not None  # failure time (#19)
