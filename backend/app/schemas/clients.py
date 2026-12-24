"""Client boundary schemas mirroring Node's Zod create/update schemas.

Pydantic validates here and only here; services receive domain objects.
Node answers the first Zod issue as ``400 {"ok": false, "error": msg}``
with no code field, so parse helpers map Pydantic errors back to the
exact Zod messages (custom ones verbatim, defaults reproduced).
"""

import re
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from app.core.exceptions import ValidationFailed
from app.domain.models import Client, ClientStatus

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def _trim(value: Any) -> Any:
    """Zod .trim(): strip strings before any length/format check."""
    return value.strip() if isinstance(value, str) else value


Trimmed = Annotated[str, BeforeValidator(_trim)]


def _check_email(value: str) -> str:
    """Zod .email() with Node's custom message (raised via mapping)."""
    if not isinstance(value, str) or not _EMAIL_RE.match(value.strip()):
        raise ValueError("invalid_email")
    return value


Email = Annotated[Trimmed, BeforeValidator(_check_email)]


class CreateClientRequest(BaseModel):
    """POST /clients body; field order matches Node's Zod schema."""

    model_config = ConfigDict(strict=True, extra="ignore")

    full_name: Annotated[Trimmed, Field(min_length=2, max_length=120)]
    company: Annotated[Trimmed, Field(max_length=120)] = ""
    email: Annotated[Email, Field(max_length=160)]
    phone: Annotated[Trimmed, Field(max_length=40)] = ""
    timezone: Annotated[Trimmed, Field(min_length=2, max_length=64)]
    preferred_currency: Annotated[Trimmed, Field(min_length=3, max_length=8)] = "USD"
    status: Literal["Active", "Lead"] = "Lead"
    notes: Annotated[Trimmed, Field(max_length=2000)] = ""


class UpdateClientRequest(BaseModel):
    """PATCH /clients/{id} body — only sent fields change.

    Post-parity fix #1 (2026-12-23): Node's Zod .partial() kept field
    defaults, so an empty PATCH reset company/phone/currency/status/
    notes (Active flipped to Lead). Now every field is optional with
    no default; the route applies ``model_dump(exclude_unset=True)``.
    Explicit null is still rejected, as Node rejected it.
    """

    model_config = ConfigDict(strict=True, extra="ignore")

    full_name: Annotated[Trimmed, Field(min_length=2, max_length=120)] | None = None
    company: Annotated[Trimmed, Field(max_length=120)] | None = None
    email: Annotated[Email, Field(max_length=160)] | None = None
    phone: Annotated[Trimmed, Field(max_length=40)] | None = None
    timezone: Annotated[Trimmed, Field(min_length=2, max_length=64)] | None = None
    preferred_currency: Annotated[Trimmed, Field(min_length=3, max_length=8)] | None = (
        None
    )
    status: Literal["Active", "Lead"] | None = None
    notes: Annotated[Trimmed, Field(max_length=2000)] | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_nulls(cls, data: Any) -> Any:
        """Node partial schema: absent is fine, explicit null is not."""
        if isinstance(data, dict):
            for field in cls.model_fields:
                if field in data and data[field] is None:
                    raise ValueError(f"null_field:{field}")
        return data


_CUSTOM_MESSAGES = {
    ("full_name", "too_short"): "Full name must be at least 2 characters",
    ("email", "value_error"): "Please provide a valid email address",
    ("timezone", "too_short"): "Timezone is required",
}
_MAX_LENGTHS = {
    "full_name": 120,
    "company": 120,
    "email": 160,
    "phone": 40,
    "timezone": 64,
    "preferred_currency": 8,
    "notes": 2000,
}
_MIN_LENGTHS = {"full_name": 2, "timezone": 2, "preferred_currency": 3}


def _js_type(value: Any) -> str:
    """JavaScript typeof name, as Zod phrases it in type errors."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "array"
    return "object"


def _node_message(error: Any, payload: dict[str, Any]) -> str:
    """One Pydantic error -> the message Node's Zod would produce."""
    field = str(error["loc"][0]) if error["loc"] else ""
    kind = str(error["type"])
    ctx_error = str((error.get("ctx") or {}).get("error", ""))
    if "null_field:" in ctx_error:
        return "Invalid input: expected string, received null"
    if (field, kind) in _CUSTOM_MESSAGES:
        return _CUSTOM_MESSAGES[(field, kind)]
    if kind == "missing":
        return "Invalid input: expected string, received undefined"
    if kind == "string_type":
        return (
            f"Invalid input: expected string, received {_js_type(payload.get(field))}"
        )
    if kind == "too_long":
        return f"Too big: expected string to have <={_MAX_LENGTHS[field]} characters"
    if kind == "too_short":
        return f"Too small: expected string to have >={_MIN_LENGTHS[field]} characters"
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


def parse_create_client(payload: Any) -> CreateClientRequest:
    """Validate a create body exactly as Node's createClientSchema."""
    return _parse(CreateClientRequest, payload, "Invalid client payload")


def parse_update_client(payload: Any) -> UpdateClientRequest:
    """Validate an update body exactly as Node's updateClientSchema."""
    return _parse(UpdateClientRequest, payload, "Invalid update payload")


def client_from_create(request: CreateClientRequest, created_at: str) -> Client:
    """Map a validated create request to a domain client (id assigned)."""
    return Client(
        client_id="",
        full_name=request.full_name,
        company=request.company,
        email=request.email,
        phone=request.phone,
        timezone=request.timezone,
        preferred_currency=request.preferred_currency,
        status=ClientStatus(request.status),
        notes=request.notes,
        created_at=created_at,
    )
