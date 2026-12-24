"""App factory: wire routers, SPA serving, and the exception handler."""

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes import (
    agent,
    audit,
    bookings,
    clients,
    confirmations,
    dashboard,
    health,
    integrations,
    quotes,
    research,
    services,
    settings,
)
from app.api.spa import register_frontend
from app.core.config import get_settings
from app.core.constants import API_PREFIX, SERVICE_NAME, SINGLE_OWNER_ID
from app.core.exceptions import QuoteFlowError
from app.domain.models import OwnerId
from app.repositories.file_store import FileStore
from app.services.audit import AuditLog
from app.services.confirmations import ConfirmationService
from app.services.demo_assistant import DemoAssistant
from app.services.idempotency import IdempotencyStore
from app.services.integrations import IntegrationsService


async def quoteflow_error_handler(
    _request: Request, exc: QuoteFlowError
) -> JSONResponse:
    """Map a domain exception to Node's Phase 1 error body shape."""
    body: dict[str, Any] = {"ok": False}
    if exc.include_code:
        body["code"] = exc.code.value
    body["error"] = exc.message
    body.update(exc.details)
    return JSONResponse(status_code=exc.status_code, content=body)


async def request_validation_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Malformed JSON answers as Node does; other 422s stay Node-shaped."""
    if any(error["type"] == "json_invalid" for error in exc.errors()):
        message = "Malformed JSON request body."
    else:
        message = "Invalid request payload."
    return JSONResponse(status_code=400, content={"ok": False, "error": message})


def create_app(
    store: FileStore | None = None, frontend_dist: Path | None = None
) -> FastAPI:
    """Build the app; tests inject a temp store and/or frontend build."""
    app = FastAPI(title=SERVICE_NAME)
    app.state.store = store or FileStore(get_settings().store_path)
    app.state.confirmations = ConfirmationService()
    app.state.idempotency = IdempotencyStore()
    store = app.state.store
    app.state.audit = AuditLog(
        enabled_provider=lambda: (
            store.settings.get(OwnerId(SINGLE_OWNER_ID)).security.audit_logging_enabled
        )
    )
    app.state.integrations = IntegrationsService()
    app.state.demo_assistant = DemoAssistant()
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(clients.router, prefix=API_PREFIX)
    app.include_router(services.router, prefix=API_PREFIX)
    app.include_router(quotes.router, prefix=API_PREFIX)
    app.include_router(bookings.router, prefix=API_PREFIX)
    app.include_router(confirmations.router, prefix=API_PREFIX)
    app.include_router(settings.router, prefix=API_PREFIX)
    app.include_router(dashboard.router, prefix=API_PREFIX)
    app.include_router(audit.router, prefix=API_PREFIX)
    app.include_router(integrations.router, prefix=API_PREFIX)
    app.include_router(agent.router, prefix=API_PREFIX)
    app.include_router(research.router, prefix=API_PREFIX)
    # Last, so API routers win; the catch-all only sees what they did not.
    register_frontend(
        app,
        frontend_dist
        if frontend_dist is not None
        else get_settings().frontend_dist_path,
    )
    app.add_exception_handler(QuoteFlowError, quoteflow_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(
        RequestValidationError,
        request_validation_handler,  # type: ignore[arg-type]
    )
    return app


app = create_app()
