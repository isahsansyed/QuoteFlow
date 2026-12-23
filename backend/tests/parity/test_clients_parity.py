"""Parity: FastAPI clients slice must match Node's recorded responses.

Golden fixture captured live from Node (demo + live, Sheets
unconfigured). Cases replay in recorded order because live creates
mutate state (CLI-006...). Only created_at of new clients is
normalised; its shape is asserted.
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
    (Path(__file__).parent / "golden_clients.json").read_text(encoding="utf-8")
)
TIMESTAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
TEST_KEY = "parity-test-key-not-a-secret"


def _client(tmp_path: Path, settings: Settings) -> TestClient:
    """App pinned to given settings with an isolated temp store."""
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def _normalise(obj: Any) -> Any:
    """Replace generated created_at values, asserting their shape."""
    if isinstance(obj, dict):
        return {
            key: (
                "<timestamp>"
                if key == "created_at"
                and obj.get("client_id") in ("CLI-006", "CLI-007", "CLI-008")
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
        headers = {}
        auth = case.get("auth", "key")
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
        _assert_key_order(body, case["body"], case["name"])
        assert body == case["body"], case["name"]


def test_clients_demo_matches_node(tmp_path: Path) -> None:
    """Demo reads + 403 write guard equal Node's demo responses."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["demo"])


def test_clients_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false but no ADMIN_API_KEY: Node's 403 exactly."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_clients_live_matches_node(tmp_path: Path) -> None:
    """Full live sequence: auth, create, conflicts, patch, validation."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])
    _replay(client, GOLDEN["live_validation"])


def test_malformed_json_matches_node(tmp_path: Path) -> None:
    """Unparseable body: Node's 400 malformed-JSON shape."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    response = client.post(
        "/api/clients",
        content=b"{oops",
        headers={
            "x-admin-key": TEST_KEY,
            "content-type": "application/json",
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "ok": False,
        "error": "Malformed JSON request body.",
    }


@pytest.mark.parametrize("method", ["post", "patch"])
def test_demo_guard_blocks_writes(tmp_path: Path, method: str) -> None:
    """Demo writes never reach the store (guard before validation)."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=None))
    path = "/api/clients" if method == "post" else "/api/clients/CLI-001"
    response = getattr(client, method)(path, json={"bogus": True})
    assert response.status_code == 403
    assert response.json()["code"] == "DEMO_MODE_READ_ONLY"
