"""Parity: FastAPI services slice must match Node's recorded responses.

Golden fixture captured live from Node (demo + live, Sheets
unconfigured). Services are read-only in Node, so no case mutates
state and nothing needs normalising.
"""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_services.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"


def _client(tmp_path: Path, settings: Settings) -> TestClient:
    """App pinned to given settings with an isolated temp store."""
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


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
    """Run recorded requests, comparing status/body/key order."""
    for case in cases:
        headers = {}
        auth = case.get("auth", "none")
        if auth == "key":
            headers["x-admin-key"] = TEST_KEY
        elif auth == "wrong":
            headers["x-admin-key"] = "wrong-key"
        response = client.request(
            case["request"]["method"], case["request"]["path"], headers=headers
        )
        assert response.status_code == case["status"], case["name"]
        body = response.json()
        _assert_key_order(body, case["body"], case["name"])
        assert body == case["body"], case["name"]


def test_services_demo_matches_node(tmp_path: Path) -> None:
    """Demo reads (filters, get, 404) equal Node's demo responses."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["demo"])


def test_services_live_matches_node(tmp_path: Path) -> None:
    """Live reads with/without key equal Node's (reads stay open)."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])
