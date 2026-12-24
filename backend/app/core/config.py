"""Application settings — the only place environment variables are read.

Mirrors Node semantics exactly (server/security.ts, server/store.ts):
demo mode is ON by default; live mode is eligible only when DEMO_MODE
is explicitly "false", "0", or "off".
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.constants import LIVE_MODE_VALUES, DataMode


class Settings(BaseSettings):
    """Environment-backed settings; secrets are never logged or returned."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    demo_mode: str = Field(default="true", alias="DEMO_MODE")
    store_path: Path = Field(default=Path("data/store.json"), alias="STORE_PATH")
    # Built frontend (vite build output). Default: <repo>/dist, since
    # this file lives at backend/app/core/config.py. Override when the
    # backend is deployed without the repo layout around it.
    frontend_dist_path: Path = Field(
        default=Path(__file__).resolve().parents[3] / "dist",
        alias="FRONTEND_DIST_PATH",
    )
    admin_api_key: SecretStr | None = Field(default=None, alias="ADMIN_API_KEY")
    google_spreadsheet_id: str | None = Field(
        default=None, alias="GOOGLE_SPREADSHEET_ID"
    )
    google_calendar_id: str | None = Field(default=None, alias="GOOGLE_CALENDAR_ID")
    google_service_account_json: SecretStr | None = Field(
        default=None, alias="GOOGLE_SERVICE_ACCOUNT_JSON"
    )
    google_service_account_file: str | None = Field(
        default=None, alias="GOOGLE_SERVICE_ACCOUNT_FILE"
    )
    rate_limit_max_requests: str | None = Field(
        default=None, alias="RATE_LIMIT_MAX_REQUESTS"
    )
    # Integration config detection only (names mirror Node env reads);
    # values are secrets/identifiers and are never returned raw.
    n8n_webhook_url: SecretStr | None = Field(default=None, alias="N8N_WEBHOOK_URL")
    n8n_api_key: SecretStr | None = Field(default=None, alias="N8N_API_KEY")
    google_proposal_template_id: str | None = Field(
        default=None, alias="GOOGLE_PROPOSAL_TEMPLATE_ID"
    )
    tavily_api_key: SecretStr | None = Field(default=None, alias="TAVILY_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    sheets_cache_ttl_ms: str | None = Field(default=None, alias="SHEETS_CACHE_TTL_MS")
    app_env: str | None = Field(default=None, alias="APP_ENV")
    # Foundation phase (decisions #15-#16): Neon Postgres + own auth.
    # Both must be set or /api/v1/auth answers an honest 503; the
    # demo and existing /api routes never need them.
    database_url: SecretStr | None = Field(default=None, alias="DATABASE_URL")
    jwt_secret: SecretStr | None = Field(default=None, alias="JWT_SECRET")
    # Slice 3: the one fixed super-admin email (operator-set in host
    # env, never in chat/git). That account is promoted on
    # register/login; unset means no bootstrap promotion.
    super_admin_email: str | None = Field(default=None, alias="SUPER_ADMIN_EMAIL")
    # Phase 3: per-user Google OAuth. Client id/secret come from the
    # Google Cloud app Ahsan registers; the encryption key protects
    # stored Google tokens at rest. All three live in host env only.
    google_client_id: str | None = Field(default=None, alias="GOOGLE_CLIENT_ID")
    google_client_secret: SecretStr | None = Field(
        default=None, alias="GOOGLE_CLIENT_SECRET"
    )
    google_redirect_uri: str = Field(
        default=(
            "https://quoteflow-python.onrender.com/api/v1/integrations/google/callback"
        ),
        alias="GOOGLE_REDIRECT_URI",
    )
    integration_encryption_key: SecretStr | None = Field(
        default=None, alias="INTEGRATION_ENCRYPTION_KEY"
    )
    n8n_timeout_seconds: str | None = Field(default=None, alias="N8N_TIMEOUT_SECONDS")

    @property
    def live_mode_enabled_by_env(self) -> bool:
        """True only when DEMO_MODE explicitly disables demo mode."""
        return self.demo_mode.strip().lower() in LIVE_MODE_VALUES

    @property
    def admin_key_configured(self) -> bool:
        """True when a non-blank ADMIN_API_KEY is set."""
        return bool(
            self.admin_api_key and self.admin_api_key.get_secret_value().strip()
        )

    @property
    def _service_account_configured(self) -> bool:
        """True when a Google service account is supplied either way."""
        json_credentials = (
            self.google_service_account_json.get_secret_value().strip()
            if self.google_service_account_json
            else ""
        )
        return bool(json_credentials) or bool(
            (self.google_service_account_file or "").strip()
        )

    @property
    def sheets_configured(self) -> bool:
        """True when Sheets has a spreadsheet ID and credentials (Node parity)."""
        return (
            bool((self.google_spreadsheet_id or "").strip())
            and self._service_account_configured
        )

    @property
    def calendar_configured(self) -> bool:
        """True when Calendar has an ID and credentials (Node parity)."""
        return (
            bool((self.google_calendar_id or "").strip())
            and self._service_account_configured
        )

    @property
    def service_account_configured(self) -> bool:
        """True when a Google service account env var is set (Node)."""
        return self._service_account_configured

    @property
    def credential_source(self) -> str:
        """Which env var supplied Google credentials (Node getSheetsStatus)."""
        if (
            self.google_service_account_json
            and self.google_service_account_json.get_secret_value().strip()
        ):
            return "GOOGLE_SERVICE_ACCOUNT_JSON"
        if (self.google_service_account_file or "").strip():
            return "GOOGLE_SERVICE_ACCOUNT_FILE"
        return "none"

    @property
    def n8n_configured(self) -> bool:
        """True when N8N_WEBHOOK_URL is non-blank (Node getN8nWebhookUrl)."""
        return bool(
            self.n8n_webhook_url and self.n8n_webhook_url.get_secret_value().strip()
        )

    @property
    def docs_configured(self) -> bool:
        """Proposal template + service account (Node getIntegrationsStatusList)."""
        return bool((self.google_proposal_template_id or "").strip()) and (
            self._service_account_configured
        )

    @property
    def n8n_timeout_ms(self) -> float:
        """Node callN8nAgent default timeout: env seconds, else 60s."""
        try:
            seconds = float((self.n8n_timeout_seconds or "").strip())
        except ValueError:
            return 60_000
        return seconds * 1000 if seconds > 0 else 60_000

    @property
    def tavily_direct_configured(self) -> bool:
        """True when TAVILY_API_KEY is set directly (Node)."""
        return bool(
            self.tavily_api_key and self.tavily_api_key.get_secret_value().strip()
        )

    @property
    def gemini_direct_configured(self) -> bool:
        """True when GEMINI_API_KEY is set directly (Node)."""
        return bool(
            self.gemini_api_key and self.gemini_api_key.get_secret_value().strip()
        )

    @property
    def sheets_cache_ttl(self) -> int:
        """Node getCacheTtlMs: env 5s..600s honoured, else 90s."""
        try:
            value = float((self.sheets_cache_ttl_ms or "").strip())
        except ValueError:
            return 90_000
        if 5_000 <= value <= 600_000:
            return round(value)
        return 90_000

    @property
    def rate_limit_max_per_min(self) -> int:
        """Positive-integer rate limit; anything else falls back to 120.

        Fix #14: Node's Number(env) || 120 let fractional, negative,
        and infinite values through verbatim. Only a positive whole
        number is a meaningful per-minute limit.
        """
        raw = (self.rate_limit_max_requests or "").strip()
        if not raw:
            return 120
        try:
            value = float(raw)
        except ValueError:
            try:
                value = float(int(raw, 16)) if raw.lower().startswith("0x") else 0.0
            except ValueError:
                return 120
        if value <= 0 or not value.is_integer():  # covers NaN/Infinity
            return 120
        return int(value)

    @property
    def auth_configured(self) -> bool:
        """True when DATABASE_URL and JWT_SECRET are both non-blank."""
        return bool(
            self.database_url
            and self.database_url.get_secret_value().strip()
            and self.jwt_secret
            and self.jwt_secret.get_secret_value().strip()
        )

    @property
    def google_oauth_configured(self) -> bool:
        """True when Google OAuth + token encryption are all set."""
        return bool(
            (self.google_client_id or "").strip()
            and self.google_client_secret
            and self.google_client_secret.get_secret_value().strip()
            and self.integration_encryption_key
            and self.integration_encryption_key.get_secret_value().strip()
        )

    @property
    def data_mode(self) -> DataMode:
        """Live only when demo is off AND Sheets is configured (Node parity)."""
        if not self.live_mode_enabled_by_env:
            return DataMode.DEMO
        return DataMode.LIVE if self.sheets_configured else DataMode.DEMO


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once from the environment."""
    return Settings()
