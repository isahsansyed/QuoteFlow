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
    def rate_limit_max_per_min(self) -> int | float:
        """Node: Number(RATE_LIMIT_MAX_REQUESTS) || 120, verbatim.

        Unset/blank/non-numeric/zero fall back to 120; a fractional
        or negative value survives as-is (flagged post-parity).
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
        if value == 0 or value != value:  # Node || treats 0/NaN as unset
            return 120
        return int(value) if value.is_integer() else value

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
