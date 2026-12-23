"""Domain exceptions — business language, no HTTP knowledge.

Services raise these; the single central handler in app.main maps them
to HTTP status + body (architecture doc §4). Phase 1 error bodies keep
Node's shape: {"ok": false, "code": ..., "error": ...}.
"""

from typing import Any

from app.core.constants import ErrorCode


class QuoteFlowError(Exception):
    """Base class for every expected, client-safe failure."""

    status_code = 500
    code = ErrorCode.INTEGRATION_ERROR

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        include_code: bool = True,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Store a user-safe message, stable code, and optional details.

        ``status_code``/``include_code`` exist for Phase 1 parity:
        some Node routes answer 400 with no ``code`` field at all.
        """
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.include_code = include_code
        self.details = details or {}


class ValidationFailed(QuoteFlowError):
    """Input broke a business rule (e.g. discount above the cap)."""

    status_code = 422
    code = ErrorCode.VALIDATION_FAILED


class NotFoundError(QuoteFlowError):
    """The requested record does not exist (or is not the caller's)."""

    status_code = 404
    code = ErrorCode.NOT_FOUND


class ConflictError(QuoteFlowError):
    """The request clashes with existing state (e.g. duplicate email)."""

    status_code = 409
    code = ErrorCode.CONFLICT


class AuthRequired(QuoteFlowError):
    """Authentication is missing or invalid."""

    status_code = 401
    code = ErrorCode.AUTH_REQUIRED


class ForbiddenError(QuoteFlowError):
    """Authenticated, but not allowed (e.g. a demo-mode write attempt)."""

    status_code = 403
    code = ErrorCode.FORBIDDEN


class IntegrationNotConfigured(QuoteFlowError):
    """A required integration has no credentials configured."""

    status_code = 503
    code = ErrorCode.INTEGRATION_NOT_CONFIGURED


class IntegrationError(QuoteFlowError):
    """An external vendor call failed."""

    status_code = 502
    code = ErrorCode.INTEGRATION_ERROR


class IntegrationTimeout(QuoteFlowError):
    """An external vendor call timed out."""

    status_code = 504
    code = ErrorCode.INTEGRATION_TIMEOUT


class RateLimited(QuoteFlowError):
    """Too many requests; retry later."""

    status_code = 429
    code = ErrorCode.RATE_LIMITED
