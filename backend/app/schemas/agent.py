"""Agent boundary schema mirroring Node's Zod agentRequestSchema.

session_id/message are trimmed before length checks; unknown fields
(including demo_snapshot, which the route reads raw) are stripped
from the parsed result, as Zod does. Failures map to Node's first
Zod issue as ``400 {"ok": false, "error": msg}``.
"""

from dataclasses import dataclass
from typing import Any

from app.core.exceptions import ValidationFailed


@dataclass(frozen=True)
class AgentRequest:
    """POST /agent parsed body (demo_snapshot stays raw, Node parity)."""

    session_id: str
    message: str
    demo_snapshot: Any = None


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


def _field(payload: dict[str, Any], name: str, minimum: int, maximum: int) -> str:
    """One trimmed string field with Zod's exact first-issue messages."""
    if name not in payload:
        raise ValidationFailed(
            "Invalid input: expected string, received undefined",
            status_code=400,
            include_code=False,
        )
    value = payload[name]
    if not isinstance(value, str):
        raise ValidationFailed(
            f"Invalid input: expected string, received {_js_type(value)}",
            status_code=400,
            include_code=False,
        )
    trimmed = value.strip()
    if len(trimmed) < minimum:
        raise ValidationFailed(
            f"Too small: expected string to have >={minimum} characters",
            status_code=400,
            include_code=False,
        )
    if len(trimmed) > maximum:
        raise ValidationFailed(
            f"Too big: expected string to have <={maximum} characters",
            status_code=400,
            include_code=False,
        )
    return trimmed


def parse_agent(payload: Any) -> AgentRequest:
    """Validate an agent body exactly as Node's schema.

    Express's JSON parser (strict mode) rejects primitive bodies
    before routing, answered as malformed JSON; arrays reach Zod
    and fail as expected-object. Field order is schema order, so
    session_id issues surface before message issues.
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
    return AgentRequest(
        session_id=_field(payload, "session_id", 4, 128),
        message=_field(payload, "message", 1, 4000),
        demo_snapshot=payload.get("demo_snapshot"),
    )
