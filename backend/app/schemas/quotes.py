"""Quote boundary schemas mirroring Node's Zod quote schemas.

Pydantic validates here and only here; services receive primitives
and domain objects. Node answers the first Zod issue as
``400 {"ok": false, "error": msg}`` with no code field, so parse
helpers map Pydantic errors back to the exact Zod messages.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from app.core.exceptions import ValidationFailed
from app.schemas.clients import CreateClientRequest, Trimmed

_VALID_UNTIL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _number(value: Any) -> Any:
    """Zod z.number(): JSON numbers only, never bool/string."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("invalid_number")
    return Decimal(str(value))


Number = Annotated[Decimal, BeforeValidator(_number)]


def _boolean(value: Any) -> Any:
    """Zod z.boolean(): strict JSON boolean only."""
    if not isinstance(value, bool):
        raise ValueError("invalid_boolean")
    return value


Boolean = Annotated[bool, BeforeValidator(_boolean)]


def _valid_until(value: Any) -> Any:
    """Strict YYYY-MM-DD calendar date (post-parity fix #3).

    Node's JS Date refine rolled 2026-02-30 over into March and
    stored the impossible date verbatim; now it is rejected with
    Node's own calendar message as a 400.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not _VALID_UNTIL_RE.match(text):
        raise ValueError("valid_until_format")
    year, month, day = (int(part) for part in text.split("-"))
    try:
        date(year, month, day)
    except ValueError:
        raise ValueError("valid_until_calendar") from None
    return text


ValidUntil = Annotated[str, BeforeValidator(_valid_until)]


def _optional_trimmed(value: Any) -> Any:
    """Zod .optional(): absent is fine, explicit null is not."""
    if value is None:
        raise ValueError("invalid_string_null")
    return value.strip() if isinstance(value, str) else value


OptionalTrimmed = Annotated[str | None, BeforeValidator(_optional_trimmed)]


def _optional_client(value: Any) -> Any:
    """Zod .optional() object: explicit null rejected like Node."""
    if value is None:
        raise ValueError("invalid_object_null")
    return value


OptionalClient = Annotated[
    CreateClientRequest | None, BeforeValidator(_optional_client)
]


class CalculateQuoteRequest(BaseModel):
    """POST /quotes/calculate body; field order matches Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    service_id: Annotated[Trimmed, Field(min_length=1)]
    units: Number
    discount_pct: Annotated[Number, Field(ge=0, le=100)] = Decimal(0)
    market_adj_usd: Number = Decimal(0)


class CreateQuoteRequest(BaseModel):
    """POST /quotes body; field order matches Node's Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    client_id: OptionalTrimmed = None
    new_client: OptionalClient = None
    service_id: Annotated[Trimmed, Field(min_length=1)]
    units: Number
    discount_pct: Annotated[Number, Field(ge=0, le=100)] = Decimal(0)
    market_adj_usd: Number = Decimal(0)
    valid_until: ValidUntil
    notes: Annotated[Trimmed, Field(max_length=2000)] = ""
    market_notes: Annotated[OptionalTrimmed, Field(max_length=2000)] = None
    dispatch_to_n8n: Boolean = False


class UpdateQuoteStatusRequest(BaseModel):
    """PATCH /quotes/{id}/status body (Node updateQuoteStatusSchema)."""

    model_config = ConfigDict(strict=True, extra="ignore")

    status: Literal["Draft", "Sent", "Approved"]
    reason: Annotated[OptionalTrimmed, Field(max_length=500)] = None


_CUSTOM_MESSAGES = {
    ("full_name", "too_short"): "Full name must be at least 2 characters",
    ("email", "value_error"): "Please provide a valid email address",
    ("timezone", "too_short"): "Timezone is required",
    ("valid_until", "valid_until_format"): (
        "valid_until must be a valid YYYY-MM-DD date"
    ),
    ("valid_until", "valid_until_calendar"): (
        "valid_until is not a valid calendar date"
    ),
}
_MAX_LENGTHS = {
    "full_name": 120,
    "company": 120,
    "email": 160,
    "phone": 40,
    "timezone": 64,
    "preferred_currency": 8,
    "notes": 2000,
    "market_notes": 2000,
    "reason": 500,
}
_MIN_LENGTHS = {
    "full_name": 2,
    "timezone": 2,
    "preferred_currency": 3,
    "service_id": 1,
}
_NUMBER_FIELDS = {"units", "discount_pct", "market_adj_usd"}
_STRING_FIELDS = {
    "client_id",
    "service_id",
    "valid_until",
    "notes",
    "market_notes",
    "reason",
    "full_name",
    "company",
    "email",
    "phone",
    "timezone",
    "preferred_currency",
    "status",
}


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


def _field_value(payload: dict[str, Any], loc: tuple[Any, ...]) -> Any:
    """Raw payload value at a Pydantic error location."""
    value: Any = payload
    for part in loc:
        if not isinstance(value, dict):
            return None
        value = value.get(str(part))
    return value


def _node_message(error: Any, payload: dict[str, Any]) -> str:
    """One Pydantic error -> the message Node's Zod would produce."""
    loc = tuple(error["loc"])
    field = str(loc[-1]) if loc else ""
    kind = str(error["type"])
    ctx_error = str((error.get("ctx") or {}).get("error", ""))
    for marker in ("valid_until_format", "valid_until_calendar"):
        if marker in ctx_error:
            return _CUSTOM_MESSAGES[(field, marker)]
    if (field, kind) in _CUSTOM_MESSAGES:
        return _CUSTOM_MESSAGES[(field, kind)]
    value = _field_value(payload, loc)
    if kind == "missing":
        expected = "number" if field in _NUMBER_FIELDS else "string"
        return f"Invalid input: expected {expected}, received undefined"
    if kind == "value_error" and field in _NUMBER_FIELDS:
        return f"Invalid input: expected number, received {_js_type(value)}"
    if "invalid_string_null" in ctx_error:
        return "Invalid input: expected string, received null"
    if "invalid_object_null" in ctx_error:
        return "Invalid input: expected object, received null"
    if kind == "value_error" and field == "dispatch_to_n8n":
        return f"Invalid input: expected boolean, received {_js_type(value)}"
    if kind == "string_type":
        return f"Invalid input: expected string, received {_js_type(value)}"
    if kind == "model_type":
        return f"Invalid input: expected object, received {_js_type(value)}"
    if kind == "too_long":
        return f"Too big: expected string to have <={_MAX_LENGTHS[field]} characters"
    if kind == "too_short":
        return f"Too small: expected string to have >={_MIN_LENGTHS[field]} characters"
    if kind == "greater_than_equal":
        return "Too small: expected number to be >=0"
    if kind == "less_than_equal":
        return "Too big: expected number to be <=100"
    if kind == "literal_error" and field == "status" and loc == ("status",):
        return 'Invalid option: expected one of "Draft"|"Sent"|"Approved"'
    if kind == "literal_error":
        return 'Invalid option: expected one of "Active"|"Lead"'
    return str(error["msg"])


def _parse[ModelT: BaseModel](
    model: type[ModelT], payload: Any, fallback: str
) -> ModelT:
    """Validate a raw JSON body, raising Node-shaped 400 on failure."""
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValidationFailed(
            f"Invalid input: expected object, received {_js_type(payload)}",
            status_code=400,
            include_code=False,
        )
    try:
        return model.model_validate(payload)
    except ValidationError as err:
        errors = err.errors()
        message = _node_message(errors[0], payload) if errors else fallback
        raise ValidationFailed(message, status_code=400, include_code=False) from err


def parse_calculate_quote(payload: Any) -> CalculateQuoteRequest:
    """Validate a calculate body exactly as Node's schema."""
    return _parse(CalculateQuoteRequest, payload, "Invalid calculation input")


def parse_create_quote(payload: Any) -> CreateQuoteRequest:
    """Validate a create body exactly as Node's createQuoteSchema."""
    return _parse(CreateQuoteRequest, payload, "Invalid quote payload")


def parse_update_quote_status(payload: Any) -> UpdateQuoteStatusRequest:
    """Validate a status body exactly as Node's schema."""
    return _parse(UpdateQuoteStatusRequest, payload, "Invalid status")
