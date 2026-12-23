"""Parity: FastAPI dashboard must match Node exactly.

Golden fixture captured live from Node in three modes (see
golden_dashboard_audit.json). The live sequence mutates state, so
cases replay in recorded order; only dashboard cases are compared
here (audit cases have their own test), other cases assert status
so the sequence stays honest. Summary upcoming_bookings is
time-dependent, so replay pins now_ms to the capture instant.
Activity timestamps of records created during the sequence are
shape-asserted, and that one list is compared order-insensitively
(creation milliseconds differ between captures).
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.routes import dashboard as dashboard_routes
from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_dashboard_audit.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
NEW_RESOURCES = {"CLI-006", "CLI-007", "QT-2026-007", "BK-2026-004"}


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


def _normalise_activity(body: dict[str, Any]) -> dict[str, Any]:
    """Shape-assert new-record timestamps; sort that list by id."""
    if "activity" not in body:
        return body
    events = []
    for event in body["activity"]:
        event = dict(event)
        if event["resource_id"] in NEW_RESOURCES:
            assert TIMESTAMP_RE.match(event["timestamp"]), event
            event["timestamp"] = "<timestamp>"
        events.append(event)
    return {**body, "activity": sorted(events, key=lambda e: e["id"])}


def _replay(client: TestClient, cases: list[dict[str, Any]]) -> None:
    """Run recorded requests in order, comparing dashboard bodies."""
    token = ""
    for case in cases:
        request = case["request"]
        headers = {"content-type": "application/json"}
        if case.get("auth") == "key":
            headers["x-admin-key"] = TEST_KEY
        elif case.get("auth") == "wrong":
            headers["x-admin-key"] = "wrong-key"
        body = request.get("body")
        if isinstance(body, dict) and body.get("confirmation_token") == "$token":
            body = {**body, "confirmation_token": token}
        response = client.request(
            request["method"], request["path"], json=body, headers=headers
        )
        if case["kind"] == "audit":
            continue  # audit route lands in the next commit; own test
        assert response.status_code == case["status"], case["name"]
        if case["name"] == "confirmations_issue":
            token = response.json()["confirmation_token"]
        if case["kind"] != "dashboard":
            continue
        actual = _normalise_activity(response.json())
        expected = _normalise_activity(case["body"])
        _assert_key_order(actual, expected, case["name"])
        assert actual == expected, case["name"]


@pytest.fixture(autouse=True)
def _pin_now(monkeypatch: pytest.MonkeyPatch) -> None:
    """Upcoming-bookings replayed at the capture instant."""
    monkeypatch.setattr(dashboard_routes, "now_ms", lambda: GOLDEN["captured_at_ms"])


def test_dashboard_demo_matches_node(tmp_path: Path) -> None:
    """Demo seed summary/analytics/activity equal Node, key or not."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["demo"])


def test_dashboard_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false, no key: seed dataset, as Node serves it."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_dashboard_live_matches_node(tmp_path: Path) -> None:
    """Dataset split, then after-write summary/activity, equal Node."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])
