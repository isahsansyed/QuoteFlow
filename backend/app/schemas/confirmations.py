"""Confirmation boundary schema mirroring Node's Zod request schema.

Node accepts any of the three actions with an arbitrary record
payload — it does not validate the payload against the action — so
parity keeps that shape (flagged post-parity). Parse failures map to
Node's first Zod issue as ``400 {"ok": false, "error": msg}``.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.exceptions import ValidationFailed

_ACTION_MESSAGE = (
    "Invalid option: expected one of "
    '"send_quote_email"|"book_calendar_slot"|"agent_action"'
)


class ConfirmationRequest(BaseModel):
    """POST /confirmations body; field order matches Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    action: Literal["send_quote_email", "book_calendar_slot", "agent_action"]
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


def parse_confirmation(payload: Any) -> ConfirmationRequest:
    """Validate a confirmation body exactly as Node's schema.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, answered as malformed JSON; arrays reach Zod and
    fail as expected-object. Both shapes are replicated here.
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
    try:
        return ConfirmationRequest.model_validate(payload)
    except ValidationError as err:
        errors = err.errors()
        first: dict[str, Any] = dict(errors[0]) if errors else {}
        field = str(first["loc"][0]) if first.get("loc") else ""
        if field == "payload":
            received = (
                "undefined"
                if "payload" not in payload
                else _js_type(payload["payload"])
            )
            message = f"Invalid input: expected record, received {received}"
        else:
            message = _ACTION_MESSAGE
        raise ValidationFailed(message, status_code=400, include_code=False) from err
