"""Post-parity fix #10: overlap/identity checks before token spend."""

from pathlib import Path

import pytest

from app.core.constants import SINGLE_OWNER_ID
from app.core.exceptions import ConflictError, ValidationFailed
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore
from app.services.bookings import BookingService, CreateBookingInput
from app.services.confirmations import ConfirmationAction, ConfirmationService

OWNER = OwnerId(SINGLE_OWNER_ID)
PAYLOAD = {
    "quote_id": "QT-2026-001",
    "client_email": "elena@northstarlogistics.example",
    "start_iso": "2026-12-22T17:30:00.000Z",
    "end_iso": "2026-12-22T18:30:00.000Z",
    "timezone": "Asia/Karachi",
    "meeting_type": "Kickoff Call",
    "client_id": None,
    "deposit_paid": False,
    "notes": "",
    "dispatch_to_n8n": False,
}


def _service(tmp_path: Path) -> tuple[BookingService, ConfirmationService]:
    store = FileStore(tmp_path / "store.json")
    confirmations = ConfirmationService()
    return (
        BookingService(store.bookings, store.clients, store.quotes, confirmations),
        confirmations,
    )


def _input(token: str, **overrides: object) -> CreateBookingInput:
    fields = {
        "confirmation_token": token,
        "client_id": None,
        "client_email": PAYLOAD["client_email"],
        "quote_id": "QT-2026-001",
        "start_iso": PAYLOAD["start_iso"],
        "end_iso": PAYLOAD["end_iso"],
        "timezone": "Asia/Karachi",
        "meeting_type": "Kickoff Call",
        "deposit_paid": False,
        "notes": "",
        "dispatch_to_n8n": False,
    }
    fields.update(overrides)
    return CreateBookingInput(**fields)  # type: ignore[arg-type]


def test_overlap_rejected_409_and_token_stays_live(tmp_path: Path) -> None:
    """Seed booking 17:00-18:00 overlaps; same token retries open slot."""
    service, confirmations = _service(tmp_path)
    issued = confirmations.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD)
    with pytest.raises(ConflictError) as err:
        service.create_booking(
            OWNER, _input(issued.confirmation_token), sheets_configured=False
        )
    assert err.value.status_code == 409
    assert err.value.details["conflicts"][0]["booking_id"] == "BK-2026-001"
    # Token not spent: a corrected slot needs a new confirmation for
    # the new payload, but the original token still verifies.
    confirmations.verify(
        issued.confirmation_token, ConfirmationAction.BOOK_CALENDAR_SLOT, PAYLOAD
    )


def test_identity_mismatch_rejected_422(tmp_path: Path) -> None:
    """Email of another client cannot book Elena's quote."""
    service, confirmations = _service(tmp_path)
    payload = {
        **PAYLOAD,
        "client_email": "m.chen@veridianhealth.example",
        "start_iso": "2027-02-01T10:00:00.000Z",
        "end_iso": "2027-02-01T11:00:00.000Z",
    }
    issued = confirmations.issue(ConfirmationAction.BOOK_CALENDAR_SLOT, payload)
    with pytest.raises(ValidationFailed) as err:
        service.create_booking(
            OWNER,
            _input(
                issued.confirmation_token,
                client_email=payload["client_email"],
                start_iso=payload["start_iso"],
                end_iso=payload["end_iso"],
            ),
            sheets_configured=False,
        )
    assert err.value.status_code == 422
