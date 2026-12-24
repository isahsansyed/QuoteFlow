"""Confirmation boundary schema with per-action payload validation.

Post-parity fix #11: Node accepted any record payload for any action,
so tokens could be issued that could never match the consume-side
bound payload, and ``agent_action`` tokens had no consumer at all.
Now the payload is validated (and normalised: trimmed, canonical
quote id) against the action at issue time, unknown fields are
rejected, and ``agent_action`` is refused honestly. Parse failures
map to ``400 {"ok": false, "error": msg}`` with no code field.
"""

import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from app.core.exceptions import ValidationFailed
from app.schemas.bookings import UtcDateTime
from app.schemas.clients import Email, Trimmed
from app.schemas.quotes import Boolean

_ACTION_MESSAGE = (
    'Invalid option: expected one of "send_quote_email"|"book_calendar_slot"'
)


def _canonical_id(value: Any) -> Any:
    """Trim + upper-case an id so it can match the canonical record."""
    return value.strip().upper() if isinstance(value, str) else value


CanonicalId = Annotated[str, BeforeValidator(_canonical_id)]


def _nullable_trimmed(value: Any) -> Any:
    """Optional text that may also be explicit null (bound default)."""
    return value.strip() if isinstance(value, str) else value


NullableTrimmed = Annotated[str | None, BeforeValidator(_nullable_trimmed)]


def _money(value: Any) -> Any:
    """A finite, non-negative JSON number (never a bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("invalid_money")
    if not math.isfinite(value) or value < 0:
        raise ValueError("invalid_money")
    return value


Money = Annotated[int | float, BeforeValidator(_money)]


class BookingConfirmationPayload(BaseModel):
    """Payload a book_calendar_slot token binds (full create shape)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    quote_id: Annotated[CanonicalId, Field(min_length=1)]
    client_id: NullableTrimmed = None
    client_email: Email
    start_iso: UtcDateTime
    end_iso: UtcDateTime
    timezone: Annotated[Trimmed, Field(min_length=2, max_length=64)]
    meeting_type: Annotated[Trimmed, Field(min_length=2, max_length=100)]
    deposit_paid: Boolean = False
    notes: Annotated[Trimmed, Field(max_length=2000)] = ""
    dispatch_to_n8n: Boolean = False


class SendConfirmationPayload(BaseModel):
    """Payload a send_quote_email token binds (full send shape)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    quote_id: Annotated[CanonicalId, Field(min_length=1)]
    recipient_email: Email
    total_usd: Money
    subject: Annotated[Trimmed, Field(min_length=3, max_length=200)]
    custom_message: Annotated[
        Annotated[str, Field(max_length=2000)] | None,
        BeforeValidator(_nullable_trimmed),
    ] = None
    dispatch_to_n8n: Boolean = False


_PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    "book_calendar_slot": BookingConfirmationPayload,
    "send_quote_email": SendConfirmationPayload,
}


class ConfirmationRequest(BaseModel):
    """POST /confirmations body after per-action validation."""

    model_config = ConfigDict(strict=True, extra="ignore")

    action: Literal["send_quote_email", "book_calendar_slot"]
    payload: dict[str, Any]


def _js_type(value: Any) -> str:
    """JavaScript typeof name, as Zod phrases it in type errors."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def _payload_error(err: ValidationError) -> str:
    """First payload issue as a clear, field-named 400 message."""
    errors = err.errors()
    first: dict[str, Any] = dict(errors[0]) if errors else {}
    field = str(first["loc"][0]) if first.get("loc") else ""
    kind = str(first.get("type", ""))
    if kind == "extra_forbidden":
        return f"payload.{field} is not a recognised confirmation field"
    if kind == "missing":
        return f"payload.{field} is required for this confirmation action"
    return f"payload.{field} is invalid for this confirmation action"


def parse_confirmation(payload: Any) -> ConfirmationRequest:
    """Validate a confirmation body, payload checked per action.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, answered as malformed JSON; arrays reach Zod and
    fail as expected-object. Both shapes are replicated here. The
    returned payload is normalised (trimmed, canonical quote id) with
    defaults filled, so the token binds the full create/send shape
    including deposit/notes/custom message/dispatch (fixes #10/#23).
    """
    if payload is None or not isinstance(payload, (dict, list)):
        raise ValidationFailed(
            "Malformed JSON request body.", status_code=400, include_code=False
        )
    if isinstance(payload, list):
        raise ValidationFailed(
            "Invalid input: expected object, received array",
            status_code=400,
            include_code=False,
        )
    action = payload.get("action")
    if action not in _PAYLOAD_MODELS:
        raise ValidationFailed(_ACTION_MESSAGE, status_code=400, include_code=False)
    raw_payload = payload.get("payload")
    if not isinstance(raw_payload, dict):
        received = "undefined" if "payload" not in payload else _js_type(raw_payload)
        raise ValidationFailed(
            f"Invalid input: expected record, received {received}",
            status_code=400,
            include_code=False,
        )
    model = _PAYLOAD_MODELS[action]
    try:
        validated = model.model_validate(raw_payload)
    except ValidationError as err:
        raise ValidationFailed(
            _payload_error(err), status_code=400, include_code=False
        ) from err
    normalised = validated.model_dump()
    if isinstance(normalised.get("client_id"), str):
        normalised["client_id"] = normalised["client_id"].upper()
    return ConfirmationRequest(action=action, payload=normalised)
