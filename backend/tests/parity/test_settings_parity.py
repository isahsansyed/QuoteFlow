"""Parity: FastAPI settings must match Node exactly.

Golden fixture captured live from Node in three modes (demo and live
with RATE_LIMIT_MAX_REQUESTS=450 as a non-secret dummy to prove the
env overlay; live without a configured key at the 120 default).
Live cases mutate settings, so they replay in recorded order;
nothing needs normalising.
"""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_settings.json").read_text(encoding="utf-8")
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
    """Run recorded requests in order, comparing status/body/order."""
    for case in cases:
        request = case["request"]
        headers = {"content-type": "application/json"}
        auth = case.get("auth", "none")
        if auth == "key":
            headers["x-admin-key"] = TEST_KEY
        elif auth == "wrong":
            headers["x-admin-key"] = "wrong-key"
        if "raw_body" in request:
            response = client.request(
                request["method"],
                request["path"],
                content=request["raw_body"],
                headers=headers,
            )
        elif request.get("no_body"):
            response = client.request(
                request["method"],
                request["path"],
                headers={k: v for k, v in headers.items() if k != "content-type"},
            )
        else:
            response = client.request(
                request["method"],
                request["path"],
                json=request.get("body"),
                headers=headers,
            )
        assert response.status_code == case["status"], case["name"]
        body = response.json()
        _assert_key_order(body, case["body"], case["name"])
        assert body == case["body"], case["name"]


def test_settings_demo_matches_node(tmp_path: Path) -> None:
    """Demo GET (seed + env overlay) and PATCH guard equal Node."""
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="true",
            ADMIN_API_KEY=TEST_KEY,
            RATE_LIMIT_MAX_REQUESTS="450",
        ),
    )
    _replay(client, GOLDEN["demo"])


def test_settings_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false, no key: seed GET, not-configured PATCH guard."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_settings_live_matches_node(tmp_path: Path) -> None:
    """Live partial merge, validation, and caps wiring equal Node."""
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="false",
            ADMIN_API_KEY=TEST_KEY,
            RATE_LIMIT_MAX_REQUESTS="450",
        ),
    )
    _replay(client, GOLDEN["live"])
