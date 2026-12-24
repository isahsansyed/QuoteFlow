"""Parity: audit log must match Node exactly.

Same golden fixture/sequence as the dashboard test; only audit
cases are compared here, other cases assert status so the write
sequence that produces the entries stays honest. Entry ids and
timestamps are shape-asserted; the local-event id inside the
booking summary is normalised. Fix #17: the sequence proves
the audit_logging_enabled toggle is enforced (writes after it is
switched off add no entries) and ?limit=2 returns two entries.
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
    (Path(__file__).parent / "golden_dashboard_audit.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"
AUDIT_ID_RE = re.compile(r"^AUD-[0-9A-F]{8}$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
EVENT_RE = re.compile(r"event=local-event-[a-z0-9]+-\d+")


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


def _normalise(body: dict[str, Any]) -> dict[str, Any]:
    """Shape-assert volatile audit fields, then placeholder them."""
    if "logs" not in body:
        return body
    logs = []
    for log in body["logs"]:
        assert AUDIT_ID_RE.match(log["id"]), log
        assert TIMESTAMP_RE.match(log["timestamp"]), log
        logs.append(
            {
                **log,
                "id": "<audit-id>",
                "timestamp": "<timestamp>",
                "summary": EVENT_RE.sub("event=<local-event>", log["summary"]),
            }
        )
    return {**body, "logs": logs}


def _replay(client: TestClient, cases: list[dict[str, Any]]) -> None:
    """Run recorded requests in order, comparing audit bodies."""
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
        assert response.status_code == case["status"], case["name"]
        if case["name"] == "confirmations_issue":
            token = response.json()["confirmation_token"]
        if case["kind"] != "audit":
            continue
        actual = _normalise(response.json())
        expected = _normalise(case["body"])
        _assert_key_order(actual, expected, case["name"])
        assert actual == expected, case["name"]


def test_audit_demo_matches_node(tmp_path: Path) -> None:
    """Demo audit-logs is guard-blocked, key or not, as Node."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["demo"])


def test_audit_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """No configured key: not-configured guard, no entry recorded."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_audit_live_matches_node(tmp_path: Path) -> None:
    """Guard rejections then full write sequence equal Node's log."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])
