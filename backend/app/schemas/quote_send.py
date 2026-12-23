"""Quote-send boundary schema mirroring Node's sendQuoteEmailSchema.

Pydantic validates at the boundary only; parse failures map back to
Node's first Zod issue as ``400 {"ok": false, "error": msg}`` with no
code field. Field order matches the Zod schema, so the first issue
surfaces in Node's order too.
"""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.exceptions import ValidationFailed
from app.schemas.clients import Email, Trimmed
from app.schemas.quotes import Boolean, OptionalTrimmed


class SendQuoteRequest(BaseModel):
    """POST /quotes/{id}/send body; field order matches Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    confirmation_token: Annotated[Trimmed, Field(min_length=1)]
    verification_code: Annotated[OptionalTrimmed, Field(max_length=16)] = None
    recipient_email: Email
    subject: Annotated[Trimmed, Field(min_length=3, max_length=200)]
    custom_message: Annotated[OptionalTrimmed, Field(max_length=2000)] = None
    # Live external actions require explicit intent: never by default.
    dispatch_to_n8n: Boolean = False


_MAX_LENGTHS = {"verification_code": 16, "subject": 200, "custom_message": 2000}
_MIN_LENGTHS = {"confirmation_token": 1, "subject": 3}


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


def _node_message(error: Any, payload: dict[str, Any]) -> str:
    """One Pydantic error -> the message Node's Zod would produce."""
    field = str(error["loc"][0]) if error["loc"] else ""
    kind = str(error["type"])
    ctx_error = str((error.get("ctx") or {}).get("error", ""))
    if "invalid_email" in ctx_error:
        if not isinstance(payload.get(field), str):
            return (
                "Invalid input: expected string, received "
                f"{_js_type(payload.get(field))}"
            )
        return "Invalid email address"
    if "invalid_string_null" in ctx_error:
        return "Invalid input: expected string, received null"
    if kind == "missing":
        return "Invalid input: expected string, received undefined"
    if kind == "value_error" and field == "dispatch_to_n8n":
        return (
            f"Invalid input: expected boolean, received {_js_type(payload.get(field))}"
        )
    if kind == "string_type":
        return (
            f"Invalid input: expected string, received {_js_type(payload.get(field))}"
        )
    if kind == "too_long":
        return f"Too big: expected string to have <={_MAX_LENGTHS[field]} characters"
    if kind == "too_short":
        return f"Too small: expected string to have >={_MIN_LENGTHS[field]} characters"
    return str(error["msg"])


def parse_send_quote(payload: Any) -> SendQuoteRequest:
    """Validate a send body exactly as Node's sendQuoteEmailSchema.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, answered as malformed JSON; arrays reach Zod
    and fail as expected-object. Both shapes are replicated here.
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
        return SendQuoteRequest.model_validate(payload)
    except ValidationError as err:
        errors = err.errors()
        message = (
            _node_message(errors[0], payload) if errors else "Invalid email payload"
        )
        raise ValidationFailed(message, status_code=400, include_code=False) from err
