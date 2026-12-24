"""Booking boundary schemas (Node shapes, post-parity fix #7).

Availability and create inputs live here. Instants may carry ``Z``
or a numeric offset (``+05:00``) — both name an absolute moment and
are compared as UTC; the ``timezone`` field must be a real IANA name
and is stored/echoed for display and the future Calendar event, it
never shifts the overlap comparison, and no working-hours window
constrains availability (that is a product decision, not assumed).
Pydantic validates at the boundary only; parse failures answer
``400 {"ok": false, "error": msg}`` with no code field.
"""

import re
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
)

from app.core.exceptions import ValidationFailed
from app.schemas.clients import Email, Trimmed
from app.schemas.quotes import Boolean, OptionalTrimmed

# ISO instant with an explicit zone: literal Z or a numeric offset
# with colon (+05:00). Node's Zod datetime() rejected offsets even
# though they name the same instant (fix #7); a missing zone, a
# space separator, and +0500 without colon stay rejected.
_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _check_datetime(value: Any) -> Any:
    """Strict ISO instant shape and a real calendar date/offset."""
    if not isinstance(value, str):
        return value
    if not _DATETIME_RE.match(value):
        raise ValueError("invalid_datetime")
    try:
        # Fractional seconds beyond microseconds are truncated by both
        # JS Date (to milliseconds) and Python here; the service layer
        # compares at millisecond precision, as Node does.
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        offset = parsed.utcoffset()
        if offset is not None and abs(offset.total_seconds()) >= 24 * 3600:
            raise ValueError("invalid_datetime")
    except ValueError:
        raise ValueError("invalid_datetime") from None
    return value


InstantDateTime = Annotated[str, BeforeValidator(_check_datetime)]
# Back-compat alias for the confirmation schema import.
UtcDateTime = InstantDateTime


@lru_cache(maxsize=1)
def _iana_timezones() -> frozenset[str]:
    """IANA names this host knows (zoneinfo database)."""
    return frozenset(available_timezones())


def _check_timezone(value: str) -> str:
    """A real IANA timezone name, not just 2-64 characters (#7)."""
    if value not in _iana_timezones():
        raise ValueError("invalid_timezone")
    return value


IanaTimezone = Annotated[
    Trimmed, Field(min_length=2, max_length=64), AfterValidator(_check_timezone)
]


class CreateBookingRequest(BaseModel):
    """POST /bookings body; field order matches Node's Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    confirmation_token: Annotated[Trimmed, Field(min_length=1)]
    client_id: OptionalTrimmed = None
    client_email: Email
    quote_id: Annotated[Trimmed, Field(min_length=1)]
    start_iso: InstantDateTime
    end_iso: InstantDateTime
    timezone: IanaTimezone
    meeting_type: Annotated[Trimmed, Field(min_length=2, max_length=100)]
    deposit_paid: Boolean = False
    notes: Annotated[Trimmed, Field(max_length=2000)] = ""
    dispatch_to_n8n: Boolean = False


class AvailabilityRequest(BaseModel):
    """POST /bookings/availability body; field order matches Zod."""

    model_config = ConfigDict(strict=True, extra="ignore")

    start_iso: InstantDateTime
    end_iso: InstantDateTime
    timezone: IanaTimezone


def _js_type(value: Any) -> str:
    """JavaScript typeof name, as Zod/Express phrase it in errors."""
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


_MAX_LENGTHS = {"timezone": 64, "meeting_type": 100, "notes": 2000}
_MIN_LENGTHS = {
    "confirmation_token": 1,
    "quote_id": 1,
    "timezone": 2,
    "meeting_type": 2,
}
_BOOLEAN_FIELDS = {"deposit_paid", "dispatch_to_n8n"}


def _node_message(error: Any, payload: dict[str, Any]) -> str:
    """One Pydantic error -> the message Node's Zod would produce."""
    field = str(error["loc"][0]) if error["loc"] else ""
    kind = str(error["type"])
    ctx_error = str((error.get("ctx") or {}).get("error", ""))
    if "invalid_datetime" in ctx_error:
        return "Invalid ISO datetime"
    if "invalid_timezone" in ctx_error:
        return (
            f'Invalid timezone "{payload.get(field)}": expected an '
            'IANA timezone name such as "Asia/Karachi" or "UTC".'
        )
    if "invalid_email" in ctx_error:
        return "Invalid email address"
    if "invalid_string_null" in ctx_error:
        return "Invalid input: expected string, received null"
    if kind == "missing":
        return "Invalid input: expected string, received undefined"
    if kind == "value_error" and field in _BOOLEAN_FIELDS:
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


def _parse[ModelT: BaseModel](
    model: type[ModelT], payload: Any, fallback: str
) -> ModelT:
    """Validate a raw JSON body, raising Node-shaped 400 on failure.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, which Node's error handler answers as malformed
    JSON; arrays reach Zod and fail as expected-object. Both shapes
    are replicated here.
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
        return model.model_validate(payload)
    except ValidationError as err:
        errors = err.errors()
        message = _node_message(errors[0], payload) if errors else fallback
        raise ValidationFailed(message, status_code=400, include_code=False) from err


def parse_availability(payload: Any) -> AvailabilityRequest:
    """Validate an availability body (fix #7 timezone contract)."""
    return _parse(AvailabilityRequest, payload, "Invalid time range")


def parse_create_booking(payload: Any) -> CreateBookingRequest:
    """Validate a create body (Node shape, fix #7 timezone rules)."""
    return _parse(CreateBookingRequest, payload, "Invalid booking payload")
