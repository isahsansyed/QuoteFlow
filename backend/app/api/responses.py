"""Phase 2 envelope helpers for /api/v1 routes (doc §4).

Existing /api routes keep Node's exact shapes; only new v1 routes
use {ok, data, meta} / {ok, error:{code,message,details}, meta}.
"""

import uuid
from typing import Any

from fastapi.responses import JSONResponse


def envelope(data: Any, status_code: int = 200) -> JSONResponse:
    """Wrap a successful v1 payload."""
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": True,
            "data": data,
            "meta": {"request_id": str(uuid.uuid4())},
        },
    )


def envelope_error(
    status_code: int, code: str, message: str, details: dict[str, Any]
) -> JSONResponse:
    """Wrap a v1 error; details never carry secrets or stack traces."""
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": False,
            "error": {"code": code, "message": message, "details": details},
            "meta": {"request_id": str(uuid.uuid4())},
        },
    )
