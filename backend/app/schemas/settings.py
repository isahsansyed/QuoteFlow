"""Settings boundary schema mirroring Node's settingsPatchSchema.

Every group and field is optional with no defaults, so a PATCH merges
only what was sent — unlike the clients PATCH, there is no defaults
reset here. Fix #15: unknown keys (including the env-derived
security.admin_key_enforced / rate_limit_max_per_min) are rejected
with a field-named 400 instead of silently stripped, and a PATCH
with no known field at all is rejected instead of a no-op success.
Explicit null is rejected everywhere, as in Node. Parse failures map
to ``400 {"ok": false, "error": msg}`` with no code field.
"""

from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from app.core.exceptions import ValidationFailed
from app.schemas.quotes import OptionalTrimmed


def _optional_group(value: Any) -> Any:
    """Zod .optional() object: explicit null rejected like Node."""
    if value is None:
        raise ValueError("invalid_object_null")
    return value


def _optional_boolean(value: Any) -> Any:
    """Zod z.boolean().optional(): strict boolean, null rejected."""
    if not isinstance(value, bool):
        raise ValueError("invalid_boolean")
    return value


def _optional_number(value: Any) -> Any:
    """Zod z.number().optional(): JSON numbers only, null rejected."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("invalid_number")
    return Decimal(str(value))


def _optional_int(value: Any) -> Any:
    """Zod z.number().int().optional(): integral JSON numbers only."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("invalid_number")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("invalid_int")
    return int(value)


OptBoolean = Annotated[bool | None, BeforeValidator(_optional_boolean)]
OptNumber = Annotated[Decimal | None, BeforeValidator(_optional_number)]
OptInt = Annotated[int | None, BeforeValidator(_optional_int)]


class GeneralPatch(BaseModel):
    """general group; field order matches Node's Zod schema."""

    model_config = ConfigDict(strict=True, extra="forbid")

    app_name: Annotated[OptionalTrimmed, Field(min_length=1, max_length=60)] = None
    default_currency: Annotated[OptionalTrimmed, Field(min_length=3, max_length=8)] = (
        None
    )
    default_timezone: Annotated[OptionalTrimmed, Field(min_length=2, max_length=64)] = (
        None
    )
    default_quote_validity_days: Annotated[OptInt, Field(ge=1, le=365)] = None
    show_tax_breakdown: OptBoolean = None


class QuotesPatch(BaseModel):
    """quotes group; caps feed the pricing guardrails."""

    model_config = ConfigDict(strict=True, extra="forbid")

    default_discount_pct: Annotated[OptNumber, Field(ge=0, le=100)] = None
    currency_locale: Annotated[OptionalTrimmed, Field(min_length=2, max_length=20)] = (
        None
    )
    auto_flag_expired: OptBoolean = None
    max_positive_market_adj_usd: Annotated[OptNumber, Field(ge=0, le=100000)] = None
    max_negative_market_adj_usd: Annotated[OptNumber, Field(ge=-100000, le=0)] = None


class AiPatch(BaseModel):
    """ai group; assistant_enabled gates Node's /agent route."""

    model_config = ConfigDict(strict=True, extra="forbid")

    assistant_enabled: OptBoolean = None
    persist_session_in_browser: OptBoolean = None
    allow_drawer_shortcut: OptBoolean = None


class SecurityPatch(BaseModel):
    """security group; only the three toggles are patchable in Node."""

    model_config = ConfigDict(strict=True, extra="forbid")

    require_email_confirmation: OptBoolean = None
    require_booking_confirmation: OptBoolean = None
    audit_logging_enabled: OptBoolean = None


class SettingsPatchRequest(BaseModel):
    """PATCH /settings body; group order matches Node's Zod schema."""

    model_config = ConfigDict(strict=True, extra="forbid")

    general: Annotated[GeneralPatch | None, BeforeValidator(_optional_group)] = None
    quotes: Annotated[QuotesPatch | None, BeforeValidator(_optional_group)] = None
    ai: Annotated[AiPatch | None, BeforeValidator(_optional_group)] = None
    security: Annotated[SecurityPatch | None, BeforeValidator(_optional_group)] = None

    def changes(self) -> dict[str, dict[str, Any]]:
        """Only sent groups/fields; empty groups carry no change."""
        return {
            group: fields
            for group, fields in self.model_dump(exclude_none=True).items()
            if fields
        }


_STRING_LIMITS = {
    ("general", "app_name"): (1, 60),
    ("general", "default_currency"): (3, 8),
    ("general", "default_timezone"): (2, 64),
    ("quotes", "currency_locale"): (2, 20),
}
_NUMBER_LIMITS = {
    ("general", "default_quote_validity_days"): (1, 365),
    ("quotes", "default_discount_pct"): (0, 100),
    ("quotes", "max_positive_market_adj_usd"): (0, 100000),
    ("quotes", "max_negative_market_adj_usd"): (-100000, 0),
}
_BOOLEAN_FIELDS = {
    "show_tax_breakdown",
    "auto_flag_expired",
    "assistant_enabled",
    "persist_session_in_browser",
    "allow_drawer_shortcut",
    "require_email_confirmation",
    "require_booking_confirmation",
    "audit_logging_enabled",
}
_GROUP_FIELDS = {"general", "quotes", "ai", "security"}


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
    key = (str(loc[0]), field) if len(loc) == 2 else ("", field)
    kind = str(error["type"])
    ctx_error = str((error.get("ctx") or {}).get("error", ""))
    value = _field_value(payload, loc)
    if kind == "extra_forbidden":
        return f"Unknown settings field: {'.'.join(str(part) for part in loc)}"
    if "invalid_object_null" in ctx_error:
        return "Invalid input: expected object, received null"
    if "invalid_string_null" in ctx_error:
        return "Invalid input: expected string, received null"
    if "invalid_int" in ctx_error:
        return "Invalid input: expected int, received number"
    if "invalid_number" in ctx_error:
        return f"Invalid input: expected number, received {_js_type(value)}"
    if "invalid_boolean" in ctx_error:
        return f"Invalid input: expected boolean, received {_js_type(value)}"
    if kind == "model_type" or field in _GROUP_FIELDS:
        return f"Invalid input: expected object, received {_js_type(value)}"
    if kind == "string_type":
        return f"Invalid input: expected string, received {_js_type(value)}"
    if kind == "too_long":
        return f"Too big: expected string to have <={_STRING_LIMITS[key][1]} characters"
    if kind == "too_short":
        return (
            f"Too small: expected string to have >={_STRING_LIMITS[key][0]} characters"
        )
    if kind == "greater_than_equal":
        return f"Too small: expected number to be >={_NUMBER_LIMITS[key][0]}"
    if kind == "less_than_equal":
        return f"Too big: expected number to be <={_NUMBER_LIMITS[key][1]}"
    if kind == "value_error" and field in _BOOLEAN_FIELDS:
        return f"Invalid input: expected boolean, received {_js_type(value)}"
    return str(error["msg"])


def parse_settings_patch(payload: Any) -> SettingsPatchRequest:
    """Validate a PATCH body exactly as Node's settingsPatchSchema.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, which Node answers as malformed JSON; arrays
    reach Zod and fail as expected-object. Both shapes replicated.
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
        parsed = SettingsPatchRequest.model_validate(payload)
    except ValidationError as err:
        errors = err.errors()
        message = _node_message(errors[0], payload) if errors else "Invalid settings"
        raise ValidationFailed(message, status_code=400, include_code=False) from err
    if not parsed.changes():
        raise ValidationFailed(
            "No settings fields provided: send at least one known "
            "field to update.",
            status_code=400,
            include_code=False,
        )
    return parsed
