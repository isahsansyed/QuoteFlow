"""Shared constants: names, modes, error codes, header names.

Anything compared, branched on, or reused lives here exactly once
(architecture doc §2, rule 4) — never as a hardcoded string elsewhere.
"""

from enum import StrEnum

SERVICE_NAME = "QuoteFlow API"
API_PREFIX = "/api"
ADMIN_KEY_HEADER = "x-admin-key"

# DEMO_MODE values that enable live mode, mirroring Node exactly
# (server/security.ts isLiveModeEnabledByEnv). Anything else — unset,
# "true", a typo — keeps demo mode enforced.
LIVE_MODE_VALUES = frozenset({"false", "0", "off"})


class DataMode(StrEnum):
    """Where the data served to a request comes from."""

    DEMO = "demo"
    LIVE = "live"


class IntegrationStatus(StrEnum):
    """Truthful integration status values (architecture doc §6)."""

    DEMO_MODE = "Demo Mode"
    CONNECTED = "Connected"
    NOT_CONFIGURED = "Not configured"
    CHECKING = "Checking…"
    CONNECTION_ERROR = "Connection error"


class ErrorCode(StrEnum):
    """Stable machine-readable error codes returned to clients."""

    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    FORBIDDEN = "FORBIDDEN"
    DEMO_MODE_READ_ONLY = "DEMO_MODE_READ_ONLY"
    INTEGRATION_NOT_CONFIGURED = "INTEGRATION_NOT_CONFIGURED"
    INTEGRATION_ERROR = "INTEGRATION_ERROR"
    INTEGRATION_TIMEOUT = "INTEGRATION_TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
