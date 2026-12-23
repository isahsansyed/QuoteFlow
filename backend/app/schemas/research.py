"""Research boundary schema mirroring Node's Zod researchSchema.

Fields are trimmed before length checks; unknown fields are
stripped, as Zod does. Failures map to Node's first Zod issue as
``400 {"ok": false, "error": msg}`` with no code.
"""

from dataclasses import dataclass
from typing import Any

from app.core.exceptions import ValidationFailed


@dataclass(frozen=True)
class ResearchRequest:
    """POST /research/market-rate parsed body (Node parity)."""

    service_id: str
    region_context: str | None = None
    notes: str | None = None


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


def _fail(message: str) -> ValidationFailed:
    """Node's research validation body: 400, no code field."""
    return ValidationFailed(message, status_code=400, include_code=False)


def _string_field(
    payload: dict[str, Any], name: str, minimum: int, maximum: int | None
) -> str:
    """One required trimmed string field, Zod messages exact."""
    if name not in payload:
        raise _fail("Invalid input: expected string, received undefined")
    value = payload[name]
    if not isinstance(value, str):
        raise _fail(f"Invalid input: expected string, received {_js_type(value)}")
    trimmed = value.strip()
    if len(trimmed) < minimum:
        raise _fail(f"Too small: expected string to have >={minimum} characters")
    if maximum is not None and len(trimmed) > maximum:
        raise _fail(f"Too big: expected string to have <={maximum} characters")
    return trimmed


def _optional_field(payload: dict[str, Any], name: str, maximum: int) -> str | None:
    """One optional trimmed string field; absent stays None (Node)."""
    if name not in payload:
        return None
    return _string_field(payload, name, 0, maximum)


def parse_research(payload: Any) -> ResearchRequest:
    """Validate a research body exactly as Node's schema.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, answered as malformed JSON; arrays reach Zod
    and fail as expected-object. Field order is schema order, so
    service_id issues surface before region/notes issues.
    """
    if payload is None or not isinstance(payload, (dict, list)):
        raise _fail("Malformed JSON request body.")
    if isinstance(payload, list):
        raise _fail("Invalid input: expected object, received array")
    return ResearchRequest(
        service_id=_string_field(payload, "service_id", 1, None),
        region_context=_optional_field(payload, "region_context", 200),
        notes=_optional_field(payload, "notes", 1000),
    )
