"""App factory: wire routers and the central exception handler only."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes import health
from app.core.constants import API_PREFIX, SERVICE_NAME
from app.core.exceptions import QuoteFlowError


async def quoteflow_error_handler(
    _request: Request, exc: QuoteFlowError
) -> JSONResponse:
    """Map a domain exception to Node's Phase 1 error body shape."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"ok": False, "code": exc.code, "error": exc.message},
    )


def create_app() -> FastAPI:
    """Build the FastAPI application."""
    app = FastAPI(title=SERVICE_NAME)
    app.include_router(health.router, prefix=API_PREFIX)
    app.add_exception_handler(QuoteFlowError, quoteflow_error_handler)  # type: ignore[arg-type]
    return app


app = create_app()
