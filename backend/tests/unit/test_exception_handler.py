"""Unit: the central handler maps domain exceptions to HTTP + Node body."""

import asyncio
import json

from fastapi import Request

from app.core.exceptions import NotFoundError, ValidationFailed
from app.main import quoteflow_error_handler


def _request() -> Request:
    """A minimal ASGI request; the handler does not read it."""
    return Request({"type": "http", "method": "GET", "path": "/api/health"})


def test_not_found_maps_to_404_with_node_error_shape() -> None:
    """NotFoundError → 404 and {"ok": false, "code": ..., "error": ...}."""
    response = asyncio.run(
        quoteflow_error_handler(_request(), NotFoundError('Quote "QT-1" not found.'))
    )
    assert response.status_code == 404
    assert json.loads(bytes(response.body)) == {
        "ok": False,
        "code": "NOT_FOUND",
        "error": 'Quote "QT-1" not found.',
    }


def test_validation_failed_maps_to_422() -> None:
    """ValidationFailed → 422 with its stable code."""
    response = asyncio.run(
        quoteflow_error_handler(_request(), ValidationFailed("Discount too high."))
    )
    assert response.status_code == 422
    assert json.loads(bytes(response.body))["code"] == "VALIDATION_FAILED"
