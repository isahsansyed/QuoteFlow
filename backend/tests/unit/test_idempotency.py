"""Unit: idempotency store — replay, in-flight, expiry (Node rules)."""

import pytest

from app.core.constants import ErrorCode
from app.core.exceptions import ConflictError
from app.services.idempotency import IdempotencyStore


class _Clock:
    """Manually advanced clock for TTL tests."""

    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


def test_no_key_never_caches_or_blocks() -> None:
    """Missing Idempotency-Key: every request proceeds (Node)."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("create_booking", None, "dup") is None
    store.save("create_booking", None, 201, {"ok": True})
    assert store.begin("create_booking", None, "dup") is None
    store.release("create_booking", None)


def test_saved_response_replays_and_scopes_are_separate() -> None:
    """Same scope+key replays; another scope with same key does not."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("create_booking", "k1", "dup") is None
    store.save("create_booking", "k1", 201, {"ok": True, "n": 1})
    cached = store.begin("create_booking", "k1", "dup")
    assert cached is not None
    assert cached.status_code == 201
    assert cached.body == {"ok": True, "n": 1}
    assert store.begin("create_quote", "k1", "dup") is None


def test_in_flight_duplicate_conflicts_until_release() -> None:
    """Second begin while in flight: 409 REQUEST_IN_PROGRESS."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("create_booking", "k1", "already running") is None
    with pytest.raises(ConflictError) as err:
        store.begin("create_booking", "k1", "already running")
    assert err.value.code is ErrorCode.REQUEST_IN_PROGRESS
    assert err.value.message == "already running"
    store.release("create_booking", "k1")
    assert store.begin("create_booking", "k1", "already running") is None


def test_in_flight_lock_expires_after_two_minutes() -> None:
    """Stale in-flight lock (Node 2 min) no longer blocks."""
    clock = _Clock()
    store = IdempotencyStore(clock=clock)
    assert store.begin("create_booking", "k1", "dup") is None
    clock.now += 119
    with pytest.raises(ConflictError):
        store.begin("create_booking", "k1", "dup")
    clock.now += 1
    assert store.begin("create_booking", "k1", "dup") is None


def test_cached_response_expires_after_24_hours() -> None:
    """Replay window is 24h; at exactly 24h Node still replays."""
    clock = _Clock()
    store = IdempotencyStore(clock=clock)
    store.begin("create_booking", "k1", "dup")
    store.save("create_booking", "k1", 201, {"ok": True})
    clock.now += 24 * 60 * 60
    assert store.begin("create_booking", "k1", "dup") is not None
    clock.now += 1
    assert store.begin("create_booking", "k1", "dup") is None


def test_failure_release_leaves_key_reusable() -> None:
    """Failures are not cached: release then retry proceeds."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("create_booking", "k1", "dup") is None
    store.release("create_booking", "k1")  # handler failed, no save
    assert store.begin("create_booking", "k1", "dup") is None


def test_key_reused_with_different_payload_conflicts() -> None:
    """Fix #12: same key + different body is 409, not a replay."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("create_booking", "k1", "dup", {"a": 1}) is None
    store.save("create_booking", "k1", 201, {"ok": True})
    assert store.begin("create_booking", "k1", "dup", {"a": 1}) is not None
    with pytest.raises(ConflictError) as err:
        store.begin("create_booking", "k1", "dup", {"a": 2})
    assert err.value.code is ErrorCode.IDEMPOTENCY_KEY_REUSED
    with pytest.raises(ConflictError):
        store.begin("create_booking", "k1", "dup", {})


def test_in_flight_key_with_different_payload_conflicts() -> None:
    """Fix #12: in-flight key reused for another payload is 409."""
    store = IdempotencyStore(clock=_Clock())
    assert store.begin("send_quote_email", "k1", "dup", {"a": 1}) is None
    with pytest.raises(ConflictError) as err:
        store.begin("send_quote_email", "k1", "dup", {"a": 2})
    assert err.value.code is ErrorCode.IDEMPOTENCY_KEY_REUSED
