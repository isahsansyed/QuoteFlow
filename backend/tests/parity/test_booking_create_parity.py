"""Parity: FastAPI confirmations + booking create must match Node.

Golden fixture captured live from Node (demo + live without key +
live with throwaway key, Sheets/n8n unconfigured), replayed in
recorded order because creates and token consumption mutate state.
Only genuinely variable values are normalised — confirmation tokens,
verification codes, expiry/created timestamps, generated booking ids
and demo event ids — each with a shape assertion, and generated ids
must stay consistent across replayed responses.
"""

import json
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore
from app.repositories.seed import SEED_BOOKINGS

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_booking_create.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"
_SEED_BOOKING_IDS = {b.booking_id for b in SEED_BOOKINGS}
_SEED_EVENT_IDS = {b.calendar_event_id for b in SEED_BOOKINGS}
_SEED_CREATED = {b.created_at for b in SEED_BOOKINGS}
_ISO_MS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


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


class _Normalizer:
    """Replace dynamic values with placeholders, asserting shapes."""

    def __init__(self) -> None:
        self._booking_ids: dict[str, str] = {}
        self._event_ids: dict[str, str] = {}

    def normalize(self, value: Any, key: str = "") -> Any:
        """One value -> comparable form (dicts/lists recurse)."""
        if isinstance(value, dict):
            return {k: self.normalize(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.normalize(item, key) for item in value]
        if key == "confirmation_token":
            assert value == "<confirmation-token>" or re.fullmatch(
                r"cfm_[0-9a-f]{48}", str(value)
            ), value
            return "<confirmation-token>"
        if key == "verification_code":
            assert value == "<verification-code>" or re.fullmatch(
                r"\d{6}", str(value)
            ), value
            return "<verification-code>"
        if key == "expires_at":
            assert value == "<expires-at>" or _ISO_MS.match(str(value)), value
            return "<expires-at>"
        if key == "booking_id" and value not in _SEED_BOOKING_IDS:
            assert re.fullmatch(r"BK-\d{4}-\d{3,}", str(value)), value
            return self._mapped(self._booking_ids, str(value), "<booking-id>")
        if key == "calendar_event_id" and value not in _SEED_EVENT_IDS:
            assert re.fullmatch(r"local-event-[0-9a-z]+-\d+", str(value)), value
            return self._mapped(self._event_ids, str(value), "<event-id>")
        if key == "created_at" and value not in _SEED_CREATED:
            assert _ISO_MS.match(str(value)), value
            return "<created-at>"
        return value

    @staticmethod
    def _mapped(mapping: dict[str, str], value: str, placeholder: str) -> str:
        """Same generated id -> same placeholder slot, in first-seen order."""
        if value not in mapping:
            mapping[value] = f"{placeholder[:-1]}-{len(mapping) + 1}>"
        return mapping[value]


def _substitute(value: Any, tokens: dict[str, str]) -> Any:
    """Replace $token:name placeholders with issued token values."""
    if isinstance(value, str):
        for name, token in tokens.items():
            value = value.replace(f"$token:{name}", token)
        return value
    if isinstance(value, dict):
        return {k: _substitute(v, tokens) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(item, tokens) for item in value]
    return value


def _replay(client: TestClient, cases: list[dict[str, Any]]) -> None:
    """Run recorded requests in order, comparing status/body/order."""
    tokens: dict[str, str] = {}
    actual_norm = _Normalizer()
    expected_norm = _Normalizer()
    for case in cases:
        request = case["request"]
        headers = {"content-type": "application/json"}
        auth = case.get("auth", "none")
        if auth == "key":
            headers["x-admin-key"] = TEST_KEY
        elif auth == "wrong":
            headers["x-admin-key"] = "wrong-key"
        if case.get("idempotency_key"):
            headers["idempotency-key"] = case["idempotency_key"]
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
                json=_substitute(request.get("body"), tokens),
                headers=headers,
            )
        assert response.status_code == case["status"], case["name"]
        body = response.json()
        if case.get("save_token"):
            tokens[case["save_token"]] = body["confirmation_token"]
        _assert_key_order(body, case["body"], case["name"])
        assert actual_norm.normalize(body) == expected_norm.normalize(case["body"]), (
            case["name"]
        )


def test_booking_create_demo_matches_node(tmp_path: Path) -> None:
    """Demo guard + malformed-before-guard equal Node's demo answers."""
    client = _client(tmp_path, Settings(DEMO_MODE="true", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["demo"])


def test_booking_create_live_without_configured_key_matches_node(
    tmp_path: Path,
) -> None:
    """DEMO_MODE=false but no ADMIN_API_KEY: both routes 403 as Node."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=None))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_booking_create_live_matches_node(tmp_path: Path) -> None:
    """Guards, validation, tokens, resolution, idempotency = Node."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    _replay(client, GOLDEN["live"])


_PAYLOAD = {
    "quote_id": "QT-2026-001",
    "client_email": "elena@northstarlogistics.example",
    "start_iso": "2027-02-01T10:00:00.000Z",
    "end_iso": "2027-02-01T11:00:00.000Z",
    "timezone": "Asia/Karachi",
    "meeting_type": "Kickoff Call",
}


def _issue_booking_token(
    client: TestClient, payload: dict[str, Any] | None = None
) -> str:
    """Issue a booking confirmation token through the API."""
    response = client.post(
        "/api/confirmations",
        json={"action": "book_calendar_slot", "payload": payload or _PAYLOAD},
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 201
    token: str = response.json()["confirmation_token"]
    return token


def test_dispatch_to_n8n_fails_honestly_without_booking(tmp_path: Path) -> None:
    """Dispatch true: honest failure, never a claimed dispatch.

    502 CALENDAR_BOOKING_FAILED, no booking record, token NOT consumed
    (fix #23: dispatch validated before spending it); the failure is
    not idempotency-cached, so the same key may retry locally.
    """
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    headers = {"x-admin-key": TEST_KEY, "idempotency-key": "dispatch-retry-1"}
    before = client.get("/api/bookings", headers=headers).json()["bookings"]

    token = _issue_booking_token(client, {**_PAYLOAD, "dispatch_to_n8n": True})
    response = client.post(
        "/api/bookings",
        json={"confirmation_token": token, **_PAYLOAD, "dispatch_to_n8n": True},
        headers=headers,
    )
    assert response.status_code == 502
    body = response.json()
    assert list(body) == ["ok", "code", "error"]
    assert body["code"] == "CALENDAR_BOOKING_FAILED"
    assert "not available in the Python backend yet" in body["error"]
    assert "No booking record was created" in body["error"]
    after = client.get("/api/bookings", headers=headers).json()["bookings"]
    assert len(after) == len(before)

    reuse = client.post(
        "/api/bookings",
        json={"confirmation_token": token, **_PAYLOAD, "dispatch_to_n8n": True},
        headers={"x-admin-key": TEST_KEY},
    )
    # Token still live (fix #23): same honest 502, not a 403 reuse.
    assert reuse.status_code == 502
    assert reuse.json()["code"] == "CALENDAR_BOOKING_FAILED"

    retry = client.post(
        "/api/bookings",
        json={"confirmation_token": _issue_booking_token(client), **_PAYLOAD},
        headers=headers,
    )
    assert retry.status_code == 201


def test_configured_sheets_reports_unavailable_honestly(tmp_path: Path) -> None:
    """Configured Sheets: local save, honest sync failure (no claim)."""
    settings = Settings(
        DEMO_MODE="false",
        ADMIN_API_KEY=TEST_KEY,
        GOOGLE_SPREADSHEET_ID="sheet-id",
        GOOGLE_SERVICE_ACCOUNT_FILE="/tmp/not-a-real-credential.json",
    )
    client = _client(tmp_path, settings)
    response = client.post(
        "/api/bookings",
        json={"confirmation_token": _issue_booking_token(client), **_PAYLOAD},
        headers={"x-admin-key": TEST_KEY},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["execution_mode"] == "local"
    assert body["n8n_reply"] is None
    assert body["booking"]["status"] == "Pending"
    assert body["sheets_sync"]["ok"] is False
    assert "not available in the Python backend yet" in body["sheets_sync"]["error"]
    assert "Google Sheets write FAILED" in body["message"]


def test_no_body_reads_as_empty_object(tmp_path: Path) -> None:
    """Express req.body is {} with no body; schema errors, not malformed."""
    client = _client(tmp_path, Settings(DEMO_MODE="false", ADMIN_API_KEY=TEST_KEY))
    headers = {"x-admin-key": TEST_KEY}
    confirmations = client.post("/api/confirmations", headers=headers)
    assert confirmations.status_code == 400
    assert "Invalid option" in confirmations.json()["error"]
    bookings = client.post("/api/bookings", headers=headers)
    assert bookings.status_code == 400
    assert bookings.json()["error"] == (
        "Invalid input: expected string, received undefined"
    )
