"""Idempotency-Key store — port of Node server/security.ts.

A successful response replays for 24 hours under the same scope+key
(before any body validation), a duplicate still in flight answers
409, and failures are never cached. In-memory like Node. Post-parity
fix #12: the key is bound to a hash of the request payload — reusing
it with a different payload answers 409 instead of replaying the
original response for a request that was never made.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.constants import ErrorCode
from app.core.exceptions import ConflictError
from app.services.confirmations import canonical_hash

IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
IN_FLIGHT_TTL_SECONDS = 2 * 60


@dataclass(frozen=True)
class CachedResponse:
    """A stored successful response ready to replay verbatim."""

    status_code: int
    body: dict[str, Any]
    created_at: float
    payload_hash: str = ""


def payload_hash(payload: Any) -> str:
    """Canonical hash binding an idempotency key to its request."""
    return canonical_hash({"payload": payload})


_REUSED_MESSAGE = (
    "This Idempotency-Key was already used with a different request "
    "payload. Use a new key for a new request."
)


class IdempotencyStore:
    """Scope+key response cache with in-flight locks (Node parity)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        """Start empty, like a fresh Node process."""
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, CachedResponse] = {}
        self._in_flight: dict[str, tuple[float, str]] = {}

    def begin(
        self,
        scope: str,
        key: str | None,
        in_progress_message: str,
        payload: Any = None,
    ) -> CachedResponse | None:
        """Replay hit, 409 if in flight/reused, else claim the key.

        Returns the cached response when one exists for the *same*
        payload; a different payload under the same key is a 409
        (fix #12). Otherwise marks the key in flight and returns None
        so the caller proceeds and later calls ``save``/``release``.
        """
        if not key:
            return None
        full_key = f"{scope}:{key}"
        digest = payload_hash(payload)
        now = self._clock()
        with self._lock:
            if len(self._cache) > 500:
                stale = [
                    k
                    for k, v in self._cache.items()
                    if now - v.created_at > IDEMPOTENCY_TTL_SECONDS
                ]
                for k in stale:
                    del self._cache[k]
            cached = self._cache.get(full_key)
            if cached is not None:
                if now - cached.created_at > IDEMPOTENCY_TTL_SECONDS:
                    del self._cache[full_key]
                elif cached.payload_hash != digest:
                    raise ConflictError(
                        _REUSED_MESSAGE, code=ErrorCode.IDEMPOTENCY_KEY_REUSED
                    )
                else:
                    return cached
            flight = self._in_flight.get(full_key)
            if flight is not None and now - flight[0] < IN_FLIGHT_TTL_SECONDS:
                if flight[1] != digest:
                    raise ConflictError(
                        _REUSED_MESSAGE, code=ErrorCode.IDEMPOTENCY_KEY_REUSED
                    )
                raise ConflictError(
                    in_progress_message, code=ErrorCode.REQUEST_IN_PROGRESS
                )
            self._in_flight[full_key] = (now, digest)
            return None

    def save(
        self, scope: str, key: str | None, status_code: int, body: dict[str, Any]
    ) -> None:
        """Cache a successful response for replay (Node saveIdempotent)."""
        if not key:
            return
        full_key = f"{scope}:{key}"
        with self._lock:
            flight = self._in_flight.pop(full_key, None)
            digest = flight[1] if flight is not None else payload_hash(None)
            self._cache[full_key] = CachedResponse(
                status_code, body, self._clock(), digest
            )

    def release(self, scope: str, key: str | None) -> None:
        """Drop the in-flight lock; failures stay uncached (Node)."""
        if not key:
            return
        with self._lock:
            self._in_flight.pop(f"{scope}:{key}", None)
