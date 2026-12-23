"""Idempotency-Key store — port of Node server/security.ts.

A successful response replays for 24 hours under the same scope+key
(before any body validation, exactly as Node), a duplicate still in
flight answers 409, and failures are never cached. In-memory like
Node; the key is not bound to the request payload in Node either
(flagged post-parity).
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.constants import ErrorCode
from app.core.exceptions import ConflictError

IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
IN_FLIGHT_TTL_SECONDS = 2 * 60


@dataclass(frozen=True)
class CachedResponse:
    """A stored successful response ready to replay verbatim."""

    status_code: int
    body: dict[str, Any]
    created_at: float


class IdempotencyStore:
    """Scope+key response cache with in-flight locks (Node parity)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        """Start empty, like a fresh Node process."""
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, CachedResponse] = {}
        self._in_flight: dict[str, float] = {}

    def begin(
        self, scope: str, key: str | None, in_progress_message: str
    ) -> CachedResponse | None:
        """Replay hit, 409 if in flight, else claim the key.

        Returns the cached response when one exists; otherwise marks
        the key in flight and returns None so the caller proceeds and
        later calls ``save`` (success) and ``release`` (always).
        """
        if not key:
            return None
        full_key = f"{scope}:{key}"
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
                else:
                    return cached
            started_at = self._in_flight.get(full_key)
            if started_at is not None and now - started_at < IN_FLIGHT_TTL_SECONDS:
                raise ConflictError(
                    in_progress_message, code=ErrorCode.REQUEST_IN_PROGRESS
                )
            self._in_flight[full_key] = now
            return None

    def save(
        self, scope: str, key: str | None, status_code: int, body: dict[str, Any]
    ) -> None:
        """Cache a successful response for replay (Node saveIdempotent)."""
        if not key:
            return
        full_key = f"{scope}:{key}"
        with self._lock:
            self._in_flight.pop(full_key, None)
            self._cache[full_key] = CachedResponse(status_code, body, self._clock())

    def release(self, scope: str, key: str | None) -> None:
        """Drop the in-flight lock; failures stay uncached (Node)."""
        if not key:
            return
        with self._lock:
            self._in_flight.pop(f"{scope}:{key}", None)
