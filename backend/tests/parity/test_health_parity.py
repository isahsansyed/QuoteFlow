"""Parity: FastAPI health response must match Node's recorded response.

The golden fixture was captured from the live Node server in demo mode
(DEMO_MODE=true, no ADMIN_API_KEY). Only the timestamp value is
normalised — its shape is still asserted.
"""

import json
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_health_demo.json").read_text(encoding="utf-8")
)
TIMESTAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _demo_client() -> TestClient:
    """Test client pinned to demo settings, whatever the host env says."""
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        DEMO_MODE="true", ADMIN_API_KEY=None
    )
    return TestClient(app)


def test_health_matches_node_golden_response() -> None:
    """Status, keys, order, and values equal Node's, timestamp aside."""
    response = _demo_client().get("/api/health")

    assert response.status_code == GOLDEN["_status_code"]
    body: dict[str, Any] = response.json()
    expected: dict[str, Any] = GOLDEN["body"]
    assert list(body) == list(expected)
    assert TIMESTAMP_SHAPE.match(body.pop("timestamp"))
    expected.pop("timestamp")
    assert body == expected
