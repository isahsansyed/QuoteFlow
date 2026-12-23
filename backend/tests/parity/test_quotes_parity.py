"""Parity: FastAPI quotes slice must match Node's recorded responses.

Golden fixture captured live from Node (demo + live, Sheets/n8n
unconfigured). Cases replay in recorded order because live creates
and status transitions mutate state (QT-2026-007...). Only generated
timestamps of new records are normalised; their shape is asserted.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_quotes.json").read_text(encoding="utf-8")
)
TIMESTAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
TEST_KEY = "parity-test-key-not-a-secret"
_NEW_QUOTES = ("QT-2026-007", "QT-2026-008", "QT-2026-009")


def _client(tmp_path: Path, settings: Settings) -> TestClient:
    """App pinned to given settings with an isolated temp store."""
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def _normalise(obj: Any) -> Any:
    """Replace generated timestamps, asserting their shape."""
    if isinstance(obj, dict):
        generated = (
            obj.get("quote_id") in _NEW_QUOTES or obj.get("client_id") == "CLI-006"
        )
        return {
            key: (
                "<timestamp>"
                if generated
                and key in ("created_at", "sent_at", "approved_at")
                and TIMESTAMP_SHAPE.match(str(value))
                else _normalise(value)
            )
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [_normalise(item) for item in obj]
    return obj


def _assert_key_order(actual: Any, expected: Any, path: str = "") -> None:
    """Dict key order must match Node's at every level."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        assert list(actual) == list(expected), f"key order at {path}"
        for key in expected:
            _assert_key_order(actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert len(actual) == len(expected), path
        for index, item in enumerate(expected):
            _assert_key_order(actual[index], item, f"{path}[{index}]")


def _replay(client: TestClient, cases: list[dict[str, Any]]) -> None:
    """Run recorded requests in order, comparing status/body/order."""
    for case in cases:
        request = case["request"]
        headers = dict(case.get("headers") or {})
        auth = case.get("auth")
        if auth == "key":
            headers["x-admin-key"] = TEST_KEY
        elif auth == "wrong":
            headers["x-admin-key"] = "wrong-key"
        response = client.request(
            request["method"],
            request["path"],
            json=request.get("body"),
            headers=headers,
        )
        assert response.status_code == case["status"], case["name"]
        body = _normalise(response.json())
        expected = _normalise(case["body"])
        _assert_key_order(body, expected, case["name"])
        assert body == expected, case["name"]


def test_quotes_demo_matches_node(tmp_path: Path) -> None:
    """Demo reads/calculate + 403 write guard equal Node's demo."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["demo"])


def test_quotes_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false but no ADMIN_API_KEY: writes still rejected."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_quotes_live_matches_node(tmp_path: Path) -> None:
    """Full live sequence: create, idempotency, transitions, errors."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])


def test_dispatch_to_n8n_reports_unavailable_honestly(tmp_path: Path) -> None:
    """dispatch_to_n8n saves locally, never claims an n8n dispatch."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    response = client.post(
        "/api/quotes",
        json={
            "client_id": "CLI-001",
            "service_id": "SRV-02",
            "units": 1,
            "valid_until": "2027-01-31",
            "dispatch_to_n8n": True,
        },
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["execution_mode"] == "demo"
    assert "not available in the Python backend yet" in body["n8n_verification"]
    assert "did NOT confirm" in body["notice"]


@pytest.mark.parametrize("method", ["post", "patch"])
def test_demo_guard_blocks_writes(tmp_path: Path, method: str) -> None:
    """Demo writes never reach the store (guard before validation)."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    path = "/api/quotes" if method == "post" else "/api/quotes/QT-2026-006/status"
    response = getattr(client, method)(path, json={"bogus": True})
    assert response.status_code == 403
    assert response.json()["code"] == "DEMO_MODE_READ_ONLY"
