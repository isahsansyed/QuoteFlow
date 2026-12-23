"""Parity: quote send must match Node exactly (final route, 31/31).

Golden fixture captured live from Node in six modes: demo, live
without a configured key, live unconfigured, live dummy-unreachable,
live invalid webhook URL, and live against a local stub n8n that
replied SUCCESS / FAILED / no-marker / SUCCESS. The stub mode proves
the real success shape (status flip, idempotent replay, Approved
stays) without real Gmail/n8n credentials; replay here injects the
same replies through a mocked transport. Tokens, codes, expiry,
audit ids/timestamps, and fresh sent_at values are shape-asserted,
then normalised.
"""

import json
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories.file_store import FileStore
from app.repositories.seed import SEED_QUOTES

GOLDEN = json.loads(
    (Path(__file__).parent / "golden_quote_send.json").read_text(encoding="utf-8")
)
TEST_KEY = "parity-test-key-not-a-secret"
_SEED_SENT_AT = {q.sent_at for q in SEED_QUOTES if q.sent_at}
_ISO_MS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
_STUB_REPLIES = [
    "Email sent.\nRESULT: SUCCESS",
    "RESULT: FAILED - mailbox full",
    "All done, email dispatched!",
    "**RESULT: SUCCESS**",
]


def _client(tmp_path: Path, settings: Settings) -> TestClient:
    """App pinned to given settings with an isolated temp store."""
    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def _normalise(value: Any, key: str = "") -> Any:
    """Dynamic values -> placeholders, shapes asserted (Node parity)."""
    if isinstance(value, dict):
        return {k: _normalise(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalise(item, key) for item in value]
    if key == "confirmation_token":
        assert value == "<confirmation-token>" or re.fullmatch(
            r"cfm_[0-9a-f]{48}", str(value)
        ), value
        return "<confirmation-token>"
    if key == "verification_code":
        assert value == "<verification-code>" or re.fullmatch(r"\d{6}", str(value)), (
            value
        )
        return "<verification-code>"
    if key == "expires_at":
        assert value == "<expires-at>" or _ISO_MS.match(str(value)), value
        return "<expires-at>"
    if key == "timestamp":
        assert _ISO_MS.match(str(value)), value
        return "<iso>"
    if key == "id" and isinstance(value, str) and value.startswith("AUD-"):
        assert re.fullmatch(r"AUD-[0-9A-F]{8}", value), value
        return "<audit-id>"
    if key == "sent_at" and value not in _SEED_SENT_AT:
        assert _ISO_MS.match(str(value)), value
        return "<sent-at>"
    return value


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


def _substitute(value: Any, saved: dict[str, str]) -> Any:
    """Replace $token:name / $code:name with issued values."""
    if isinstance(value, str):
        for name, issued in saved.items():
            value = value.replace(f"${name}", issued)
        return value
    if isinstance(value, dict):
        return {k: _substitute(v, saved) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(item, saved) for item in value]
    return value


def _replay(client: TestClient, cases: list[dict[str, Any]]) -> None:
    """Run recorded requests in order, comparing status/body/order."""
    saved: dict[str, str] = {}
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
                json=_substitute(request["body"], saved),
                headers=headers,
            )
        else:
            response = client.request(
                request["method"], request["path"], headers=headers
            )
        assert response.status_code == case["status"], case["name"]
        body = response.json()
        if case.get("save_token"):
            name = case["save_token"]
            saved[f"token:{name}"] = body["confirmation_token"]
            if body.get("verification_code"):
                saved[f"code:{name}"] = body["verification_code"]
        _assert_key_order(body, case["body"], case["name"])
        assert _normalise(body) == _normalise(case["body"]), case["name"]


def _live_settings(**extra: str) -> Settings:
    return Settings(
        DEMO_MODE="false",
        ADMIN_API_KEY=TEST_KEY,
        RATE_LIMIT_MAX_REQUESTS="10000",
        **extra,
    )


def test_demo_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        Settings(
            DEMO_MODE="true",
            ADMIN_API_KEY=TEST_KEY,
            RATE_LIMIT_MAX_REQUESTS="10000",
        ),
    )
    _replay(client, GOLDEN["demo"])


def test_live_without_key_matches_node(tmp_path: Path) -> None:
    client = _client(tmp_path, Settings(DEMO_MODE="false"))
    _replay(client, GOLDEN["live_no_key_configured"])


def test_live_unconfigured_matches_node(tmp_path: Path) -> None:
    client = _client(tmp_path, _live_settings())
    _replay(client, GOLDEN["live"])


def test_live_dummy_unreachable_matches_node(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        _live_settings(N8N_WEBHOOK_URL="https://127.0.0.1:9/webhook/dummy"),
    )
    _replay(client, GOLDEN["live_dummy_unreachable"])


def test_live_invalid_url_matches_node(tmp_path: Path) -> None:
    client = _client(tmp_path, _live_settings(N8N_WEBHOOK_URL="not a url"))
    _replay(client, GOLDEN["live_invalid_url"])


def test_live_n8n_replies_matches_node(tmp_path: Path) -> None:
    """Stub-n8n success/failure shapes, replayed via mocked transport."""
    replies = list(_STUB_REPLIES)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"reply": replies.pop(0)})

    app = create_app(FileStore(tmp_path / "store.json"))
    app.dependency_overrides[get_settings] = lambda: _live_settings(
        N8N_WEBHOOK_URL="https://n8n.example/webhook/dummy"
    )
    app.state.integrations.transport = httpx.MockTransport(handler)
    _replay(TestClient(app), GOLDEN["live_n8n_replies"])
    assert replies == []
