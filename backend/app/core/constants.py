"""Shared constants: names, modes, error codes, header names.

Anything compared, branched on, or reused lives here exactly once
(architecture doc §2, rule 4) — never as a hardcoded string elsewhere.
"""

from decimal import Decimal
from enum import StrEnum

SERVICE_NAME = "QuoteFlow API"
API_PREFIX = "/api"
API_V1_PREFIX = "/api/v1"
ADMIN_KEY_HEADER = "x-admin-key"

# Phase 1 has one real workspace plus the public demo workspace;
# Phase 2 replaces these with the logged-in user's id (doc §5).
SINGLE_OWNER_ID = "owner"
DEMO_OWNER_ID = "demo"

# DEMO_MODE values that enable live mode, mirroring Node exactly
# (server/security.ts isLiveModeEnabledByEnv). Anything else — unset,
# "true", a typo — keeps demo mode enforced.
LIVE_MODE_VALUES = frozenset({"false", "0", "off"})

# Market-adjustment guardrail defaults, mirroring Node's settings seed
# (server/store.ts quotes settings). Settings may override per owner;
# the calculator itself never widens them.
DEFAULT_MAX_POSITIVE_ADJ_USD = Decimal(10000)
DEFAULT_MAX_NEGATIVE_ADJ_USD = Decimal(-5000)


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
    NOT_CHECKED = "Not checked"
    VIA_N8N = "Via n8n"
    CONNECTION_ERROR = "Connection error"


class ErrorCode(StrEnum):
    """Stable machine-readable error codes returned to clients."""

    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    FORBIDDEN = "FORBIDDEN"
    DEMO_MODE_READ_ONLY = "DEMO_MODE_READ_ONLY"
    ADMIN_KEY_NOT_CONFIGURED = "ADMIN_KEY_NOT_CONFIGURED"
    ADMIN_AUTH_FORBIDDEN = "ADMIN_AUTH_FORBIDDEN"
    INTEGRATION_NOT_CONFIGURED = "INTEGRATION_NOT_CONFIGURED"
    INTEGRATION_ERROR = "INTEGRATION_ERROR"
    INTEGRATION_TIMEOUT = "INTEGRATION_TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    REQUEST_IN_PROGRESS = "REQUEST_IN_PROGRESS"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    VERIFICATION_CODE_REQUIRED = "VERIFICATION_CODE_REQUIRED"
    VERIFICATION_CODE_INVALID = "VERIFICATION_CODE_INVALID"
    VERIFICATION_CODE_LOCKED = "VERIFICATION_CODE_LOCKED"
    CALENDAR_BOOKING_FAILED = "CALENDAR_BOOKING_FAILED"
    EMAIL_DELIVERY_FAILED = "EMAIL_DELIVERY_FAILED"
    GOOGLE_DOCS_NOT_CONFIGURED = "GOOGLE_DOCS_NOT_CONFIGURED"
    GOOGLE_DOCS_REQUIRES_FASTAPI_WORKER = "GOOGLE_DOCS_REQUIRES_FASTAPI_WORKER"
    AUTH_NOT_CONFIGURED = "AUTH_NOT_CONFIGURED"
    EMAIL_ALREADY_REGISTERED = "EMAIL_ALREADY_REGISTERED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    PLAN_LIMIT_REACHED = "PLAN_LIMIT_REACHED"
    FEATURE_NOT_IN_PLAN = "FEATURE_NOT_IN_PLAN"
    INVALID_TOKEN = "INVALID_TOKEN"


# Auth lifetimes (decision #15): short access JWT, rotating refresh.
ACCESS_TOKEN_TTL_MINUTES = 15
REFRESH_TOKEN_TTL_DAYS = 30
PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128
DISPLAY_NAME_MAX_LENGTH = 120

# Refresh-cookie transport (slice 3): httpOnly + Secure + SameSite,
# scoped to the auth routes so it rides no other request. The custom
# header requirement on cookie refresh/logout is the CSRF belt to
# SameSite's braces — cross-site forms cannot set custom headers.
REFRESH_COOKIE_NAME = "quoteflow_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
CLIENT_HEADER = "x-quoteflow-client"
CLIENT_HEADER_VALUE = "web"

# Email-change verification token lifetime (slice 4).
EMAIL_CHANGE_TTL_HOURS = 24

# Phase 3: per-user Google OAuth — minimal scopes only. Sheets/Drive
# deliberately not requested until a slice needs them.
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GOOGLE_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
)
OAUTH_COOKIE_NAME = "quoteflow_oauth"
OAUTH_COOKIE_PATH = "/api/v1/integrations/google"
OAUTH_STATE_TTL_MINUTES = 10
