"""Parity: FastAPI bookings read/availability must match Node.

Golden fixture captured live from Node (demo + live, Sheets/Calendar
unconfigured). No case mutates state — booking create is out of this
slice — so nothing needs normalising.
"""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_bookings.json").read_text(encoding="utf-8")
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


def test_bookings_demo_matches_node(tmp_path: Path) -> None:
    """Demo reads + availability guard equal Node's demo responses."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["demo"])


def test_bookings_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false but no ADMIN_API_KEY: reads open, guard 403s."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_bookings_live_matches_node(tmp_path: Path) -> None:
    """Live reads/availability, overlaps, and validation equal Node."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])


def test_configured_calendar_reports_unavailable_honestly(
    tmp_path: Path,
) -> None:
    """Configured Calendar is never claimed checked until integrations."""
    settings = Settings(
        DEMO_MODE="false",
        ADMIN_API_KEY=TEST_KEY,
        GOOGLE_CALENDAR_ID="calendar@example.com",
        GOOGLE_SERVICE_ACCOUNT_FILE="/tmp/not-a-real-credential.json",
    )
    client = _client(tmp_path, settings)
    response = client.post(
        "/api/bookings/availability",
        json={
            "start_iso": "2027-01-01T10:00:00Z",
            "end_iso": "2027-01-01T11:00:00Z",
            "timezone": "UTC",
        },
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["checked_source"] == "local_bookings"
    assert body["calendar_busy_count"] == 0
    assert "not available in the Python backend yet" in body["message"]


def test_booking_create_route_absent_in_this_slice(tmp_path: Path) -> None:
    """Option B scope: no POST /bookings until the create component."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    response = client.post("/api/bookings", json={}, headers={"x-admin-key": TEST_KEY})
    assert response.status_code == 405
