"""Parity: proposal stub + agent (golden updated for post-parity fixes).

Golden fixture captured live from Node in five modes: demo, live
without a configured key, live unconfigured, live dummy-configured
(template + service-account file, refused n8n webhook), and live
template+JSON-only (proposal 501 since fix #20; invalid webhook URL).
Demo-assistant time dependence (upcoming/expired) is pinned to the
fixture's captured_at_ms so the golden never rots. Latencies,
timestamps, and audit ids are shape-asserted, then normalised.
"""

import json
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_proposal_agent.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _client(tmp_path: Path, settings: Settings) -> TestClient:
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    captured = int(GOLDEN["captured_at_ms"])
    app.state.demo_assistant.clock = lambda: captured
    return TestClient(app)


def _normalise(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key in ("checked_at", "last_checked_at", "timestamp") and isinstance(
                item, str
            ):
                assert ISO.match(item), f"{key} shape: {item}"
                out[key] = "<iso>"
            elif key == "latency_ms":
                assert isinstance(item, int) and item >= 0
                out[key] = "<ms>"
            elif key == "id" and isinstance(item, str) and item.startswith("AUD-"):
                assert re.match(r"^AUD-[0-9A-F]{8}$", item)
                out[key] = "<audit-id>"
            else:
                out[key] = _normalise(item)
        return out
    if isinstance(value, list):
        return [_normalise(item) for item in value]
    return value


def _assert_key_order(actual: Any, expected: Any, path: str = "") -> None:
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
    for case in cases:
        request = case["request"]
        headers = {"content-type": "application/json"}
        if case.get("auth") == "key":
            headers["x-admin-key"] = TEST_KEY
        elif case.get("auth") == "wrong":
            headers["x-admin-key"] = "wrong-key"
        if "raw" in request:
            response = client.request(
                request["method"],
                request["path"],
                content=request["raw"],
                headers=headers,
            )
        elif "body" in request:
            response = client.request(
                request["method"],
                request["path"],
                json=request["body"],
                headers=headers,
            )
        else:
            response = client.request(
                request["method"], request["path"], headers=headers
            )
        assert response.status_code == case["status"], case["name"]
        body = _normalise(response.json())
        expected = _normalise(case["body"])
        _assert_key_order(body, expected, case["name"])
        assert body == expected, case["name"]


def test_demo_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY, RATE_LIMIT_MAX_REQUESTS="10000"
        ),
    )
    _replay(client, GOLDEN["demo"])


def test_live_without_key_matches_node(tmp_path: Path) -> None:
    client = _client(tmp_path, Settings(DEMO_MODE="false"))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_live_unconfigured_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY, RATE_LIMIT_MAX_REQUESTS="10000"
        ),
    )
    _replay(client, GOLDEN["live"])


def test_live_dummy_configured_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="false",
            ADMIN_API_KEY=TEST_KEY,
            RATE_LIMIT_MAX_REQUESTS="10000",
            GOOGLE_PROPOSAL_TEMPLATE_ID="dummy-template-id",
            GOOGLE_SERVICE_ACCOUNT_FILE="/tmp/no-such-service-account.json",
            N8N_WEBHOOK_URL="https://127.0.0.1:9/webhook/dummy",
        ),
    )
    _replay(client, GOLDEN["live_dummy_configured"])


def test_live_json_only_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="false",
            ADMIN_API_KEY=TEST_KEY,
            RATE_LIMIT_MAX_REQUESTS="10000",
            GOOGLE_PROPOSAL_TEMPLATE_ID="dummy-template-id",
            GOOGLE_SERVICE_ACCOUNT_JSON="{}",
            N8N_WEBHOOK_URL="not a url",
        ),
    )
    _replay(client, GOLDEN["live_json_only"])
