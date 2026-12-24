"""Human confirmation tokens — port of Node server/security.ts.

A token binds the exact payload a human reviewed: it is single-use,
expires after five minutes, and consuming it with changed parameters
fails. State is in-memory; Phase 2 must also bind tokens to the
owning user (post-parity #11 remainder). ``send_quote_email`` tokens
additionally carry a 6-digit verification code; booking tokens do not.
Consumed/locked tokens stay as tombstones until after expiry so reuse
is reported honestly instead of as invalid-or-expired (fix #11).
"""

import hashlib
import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from app.core.constants import ErrorCode
from app.core.exceptions import ForbiddenError

CONFIRMATION_TTL_SECONDS = 5 * 60
MAX_VERIFICATION_ATTEMPTS = 5


class ConfirmationAction(StrEnum):
    """Actions a confirmation token can authorise (Node enum)."""

    SEND_QUOTE_EMAIL = "send_quote_email"
    BOOK_CALENDAR_SLOT = "book_calendar_slot"


@dataclass(frozen=True)
class IssuedConfirmation:
    """What POST /confirmations returns (Node field order)."""

    confirmation_token: str
    verification_code: str | None
    expires_at: str
    action: ConfirmationAction
    bound_summary: dict[str, Any]


@dataclass
class _PendingConfirmation:
    """One issued token awaiting consumption."""

    action: ConfirmationAction
    payload_hash: str
    summary: dict[str, Any]
    verification_code: str | None
    failed_attempts: int
    expires_at: float
    used: bool = False
    locked: bool = False


def _normalize(value: Any) -> Any:
    """Canonical form: dict keys sorted recursively, lists in order."""
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize(value[key]) for key in sorted(value)}
    if isinstance(value, float) and value.is_integer():
        return int(value)  # JS JSON.stringify prints 1, not 1.0
    return value


def canonical_hash(payload: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON payload, as Node computes it."""
    text = json.dumps(_normalize(payload), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso(epoch_seconds: float) -> str:
    """Epoch seconds -> Node Date ISO string (millis, Z)."""
    moment = datetime.fromtimestamp(epoch_seconds, UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


class ConfirmationService:
    """Issue/consume confirmation tokens; clock injectable for tests."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        """Start empty, like a fresh Node process."""
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, _PendingConfirmation] = {}

    def issue(
        self, action: ConfirmationAction, payload: dict[str, Any]
    ) -> IssuedConfirmation:
        """Mint a token bound to ``payload`` (Node issueConfirmationToken)."""
        now = self._clock()
        with self._lock:
            # Tombstones (used/locked/expired) are kept one extra TTL
            # so reuse/expiry can be reported accurately (fix #11).
            expired = [
                token
                for token, record in self._pending.items()
                if record.expires_at + CONFIRMATION_TTL_SECONDS < now
            ]
            for token in expired:
                del self._pending[token]
            token = f"cfm_{secrets.token_hex(24)}"
            code = (
                str(secrets.randbelow(900_000) + 100_000)
                if action is ConfirmationAction.SEND_QUOTE_EMAIL
                else None
            )
            expires_at = now + CONFIRMATION_TTL_SECONDS
            self._pending[token] = _PendingConfirmation(
                action=action,
                payload_hash=canonical_hash(payload),
                summary=payload,
                verification_code=code,
                failed_attempts=0,
                expires_at=expires_at,
            )
        return IssuedConfirmation(
            confirmation_token=token,
            verification_code=code,
            expires_at=_iso(expires_at),
            action=action,
            bound_summary=payload,
        )

    def verify(
        self,
        token: str,
        expected_action: ConfirmationAction,
        payload: dict[str, Any],
        verification_code: str | None = None,
    ) -> None:
        """Check a token without consuming it (pre-flight checks)."""
        self._consume(token, expected_action, payload, verification_code, False)

    def consume(
        self,
        token: str,
        expected_action: ConfirmationAction,
        payload: dict[str, Any],
        verification_code: str | None = None,
    ) -> None:
        """Consume a token or raise Node's 403 reason/code verbatim.

        Mismatched action/payload and wrong verification codes do not
        consume the token (the human may correct and retry); success
        leaves a tombstone, so reuse is reported as already used.
        """
        self._consume(token, expected_action, payload, verification_code, True)

    def _consume(
        self,
        token: str,
        expected_action: ConfirmationAction,
        payload: dict[str, Any],
        verification_code: str | None,
        spend: bool,
    ) -> None:
        """Shared verify/consume path; spend=False leaves token live."""
        with self._lock:
            record = self._pending.get(token) if token else None
            if record is None:
                raise ForbiddenError(
                    "Confirmation token is invalid or has expired. Please re-confirm.",
                    code=ErrorCode.CONFIRMATION_REQUIRED,
                )
            if record.used:
                raise ForbiddenError(
                    "Confirmation token has already been used and cannot be replayed.",
                    code=ErrorCode.CONFIRMATION_REQUIRED,
                )
            if record.locked:
                raise ForbiddenError(
                    "Too many incorrect approval codes. Please request "
                    "a new confirmation code.",
                    code=ErrorCode.VERIFICATION_CODE_LOCKED,
                )
            if self._clock() > record.expires_at:
                raise ForbiddenError(
                    "Confirmation token has expired. Please review and confirm again.",
                    code=ErrorCode.CONFIRMATION_REQUIRED,
                )
            if record.action is not expected_action:
                raise ForbiddenError(
                    "Confirmation token does not match the requested action type.",
                    code=ErrorCode.CONFIRMATION_REQUIRED,
                )
            if record.payload_hash != canonical_hash(payload):
                raise ForbiddenError(
                    "Action parameters changed after confirmation. "
                    "Please confirm the updated details.",
                    code=ErrorCode.CONFIRMATION_REQUIRED,
                )
            if record.verification_code is not None:
                # Checked on verify too (fix #23): a wrong code counts
                # an attempt even when the token is not spent yet.
                self._check_code(token, record, verification_code)
            if spend:
                record.used = True

    def _check_code(
        self,
        token: str,
        record: _PendingConfirmation,
        provided: str | None,
    ) -> None:
        """6-digit code gate for send_quote_email (Node parity)."""
        assert record.verification_code is not None
        cleaned = re.sub(r"\s+", "", provided or "")
        if not cleaned:
            raise ForbiddenError(
                "Please enter the 6-digit approval code before "
                "sending this quote email.",
                code=ErrorCode.VERIFICATION_CODE_REQUIRED,
            )
        if not secrets.compare_digest(record.verification_code, cleaned):
            record.failed_attempts += 1
            if record.failed_attempts >= MAX_VERIFICATION_ATTEMPTS:
                record.locked = True
                raise ForbiddenError(
                    "Too many incorrect approval codes. Please request "
                    "a new confirmation code.",
                    code=ErrorCode.VERIFICATION_CODE_LOCKED,
                )
            remaining = MAX_VERIFICATION_ATTEMPTS - record.failed_attempts
            raise ForbiddenError(
                f"Incorrect approval code. {remaining} attempt(s) remaining.",
                code=ErrorCode.VERIFICATION_CODE_INVALID,
            )
