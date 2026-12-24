"""Unit: confirmation tokens — expiry, single-use, payload binding."""

import pytest

from app.core.constants import ErrorCode
from app.core.exceptions import ForbiddenError
from app.services.confirmations import (
    ConfirmationAction,
    ConfirmationService,
    canonical_hash,
)

PAYLOAD = {"quote_id": "QT-2026-001", "meeting_type": "Kickoff Call"}


class _Clock:
    """Manually advanced clock for expiry tests."""

    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


def test_canonical_hash_ignores_key_order_recursively() -> None:
    """Shuffled keys hash identically; changed values do not."""
    left = {"b": {"d": 4, "c": [1, {"f": 6, "e": 5}]}, "a": 1.0}
    right = {"a": 1, "b": {"c": [1, {"e": 5, "f": 6}], "d": 4}}
    assert canonical_hash(left) == canonical_hash(right)
    assert canonical_hash(left) != canonical_hash({**right, "a": 2})


def test_issue_shape_booking_has_no_verification_code() -> None:
    """Booking token: cfm_ + 48 hex, 5-minute expiry, no 6-digit code."""
    clock = _Clock()
    service = ConfirmationService(clock=clock)
    issued = service.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    assert issued.confirmation_token.startswith("cfm_")
    assert len(issued.confirmation_token) == 52
    assert issued.verification_code is None
    assert issued.bound_summary == PAYLOAD


def test_consume_success_then_reuse_is_already_used() -> None:
    """Single-use: reuse reads already-used via tombstone (fix #11)."""
    service = ConfirmationService(clock=_Clock())
    issued = service.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    service.consume(
        issued.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
    )
    with pytest.raises(ForbiddenError) as err:
        service.consume(
            issued.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
        )
    assert err.value.code is ErrorCode.CONFIRMATION_REQUIRED
    assert "already been used" in err.value.message


def test_expiry_boundary_and_after() -> None:
    """Valid at exactly +5:00 (Node >), expired one second later."""
    clock = _Clock()
    service = ConfirmationService(clock=clock)
    first = service.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    clock.now += 300
    service.consume(
        first.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
    )
    second = service.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    clock.now += 301
    with pytest.raises(ForbiddenError) as err:
        service.consume(
            second.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
        )
    assert "has expired" in err.value.message


def test_action_and_payload_mismatch_do_not_consume() -> None:
    """Wrong action/payload fail but leave the token usable."""
    service = ConfirmationService(clock=_Clock())
    issued = service.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    with pytest.raises(ForbiddenError, match="action type"):
        service.consume(
            issued.confirmation_token, ConfirmationAction.SEND_QUOTE_EMAIL, PAYLOAD
        )
    with pytest.raises(ForbiddenError, match="parameters changed"):
        service.consume(
            issued.confirmation_token,
            ConfirmationAction.BOOK_CALENDAR_SLOT,
            {**PAYLOAD, "meeting_type": "Changed"},
        )
    service.consume(
        issued.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
    )


def test_send_email_verification_code_flow() -> None:
    """6-digit code: required, wrong counts down, correct consumes."""
    service = ConfirmationService(clock=_Clock())
    payload = {"quote_id": "QT-2026-001", "recipient_email": "a@b.example"}
    issued = service.issue(ConfirmationAction.SEND_QUOTE_EMAIL, payload)
    assert issued.verification_code is not None
    assert len(issued.verification_code) == 6
    with pytest.raises(ForbiddenError) as err:
        service.consume(
            issued.confirmation_token, ConfirmationAction.SEND_QUOTE_EMAIL, payload
        )
    assert err.value.code is ErrorCode.VERIFICATION_CODE_REQUIRED
    wrong = "000000" if issued.verification_code != "000000" else "111111"
    with pytest.raises(ForbiddenError) as err:
        service.consume(
            issued.confirmation_token,
            ConfirmationAction.SEND_QUOTE_EMAIL,
            payload,
            wrong,
        )
    assert err.value.code is ErrorCode.VERIFICATION_CODE_INVALID
    assert "4 attempt(s) remaining" in err.value.message
    spaced = " ".join(issued.verification_code)
    service.consume(
        issued.confirmation_token,
        ConfirmationAction.SEND_QUOTE_EMAIL,
        payload,
        spaced,
    )


def test_verification_code_locks_after_five_failures() -> None:
    """Fifth wrong code deletes the token (Node MAX attempts)."""
    service = ConfirmationService(clock=_Clock())
    payload = {"quote_id": "QT-2026-001"}
    issued = service.issue(ConfirmationAction.SEND_QUOTE_EMAIL, payload)
    wrong = "000000" if issued.verification_code != "000000" else "111111"
    for _ in range(4):
        with pytest.raises(ForbiddenError):
            service.consume(
                issued.confirmation_token,
                ConfirmationAction.SEND_QUOTE_EMAIL,
                payload,
                wrong,
            )
    with pytest.raises(ForbiddenError) as err:
        service.consume(
            issued.confirmation_token,
            ConfirmationAction.SEND_QUOTE_EMAIL,
            payload,
            wrong,
        )
    assert err.value.code is ErrorCode.VERIFICATION_CODE_LOCKED
    with pytest.raises(ForbiddenError, match="Too many incorrect"):
        service.consume(
            issued.confirmation_token,
            ConfirmationAction.SEND_QUOTE_EMAIL,
            payload,
            issued.verification_code,
        )


def test_parse_confirmation_validates_payload_per_action() -> None:
    """Fix #11: unmatchable payloads and agent_action are refused."""
    from app.core.exceptions import ValidationFailed
    from app.schemas.confirmations import parse_confirmation

    ok = parse_confirmation(
        {
            "action": "book_calendar_slot",
            "payload": {
                "quote_id": " qt-2026-001 ",
                "client_email": " a@b.example ",
                "start_iso": "2027-01-04T10:00:00.000Z",
                "end_iso": "2027-01-04T11:00:00.000Z",
                "timezone": "Asia/Karachi",
                "meeting_type": "Kickoff Call",
            },
        }
    )
    assert ok.payload["quote_id"] == "QT-2026-001"  # canonicalised
    assert ok.payload["client_email"] == "a@b.example"
    for body in (
        {"action": "agent_action", "payload": {}},
        {"action": "book_calendar_slot", "payload": {"quote_id": "QT-1"}},
        {
            "action": "send_quote_email",
            "payload": {
                "quote_id": "QT-1",
                "recipient_email": "not-an-email",
                "total_usd": 10,
                "subject": "Hello there",
            },
        },
        {
            "action": "send_quote_email",
            "payload": {
                "quote_id": "QT-1",
                "recipient_email": "a@b.example",
                "total_usd": -5,
                "subject": "Hello there",
            },
        },
        {
            "action": "book_calendar_slot",
            "payload": {
                "quote_id": "QT-1",
                "client_email": "a@b.example",
                "start_iso": "2027-01-04T10:00:00.000Z",
                "end_iso": "2027-01-04T11:00:00.000Z",
                "timezone": "Asia/Karachi",
                "meeting_type": "Kickoff Call",
                "surprise": True,
            },
        },
    ):
        with pytest.raises(ValidationFailed):
            parse_confirmation(body)
