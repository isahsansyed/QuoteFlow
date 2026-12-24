"""Profile + workspace-settings boundary schemas (slice 4)."""

import re
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.core.constants import (
    DISPLAY_NAME_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}


class ProfilePatch(BaseModel):
    """Display-name edit; email changes go through verification."""

    display_name: str = Field(min_length=1, max_length=DISPLAY_NAME_MAX_LENGTH)

    @field_validator("display_name")
    @classmethod
    def _trim(cls, value: str) -> str:
        """Trim; whitespace-only names are invalid."""
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("display_name must not be blank")
        return trimmed


class PasswordChange(BaseModel):
    """Current + new password (min length as registration)."""

    current_password: str = Field(max_length=PASSWORD_MAX_LENGTH)
    new_password: str = Field(
        min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH
    )


class EmailChangeRequest(BaseModel):
    """New email + current password; verification token follows."""

    new_email: str = Field(max_length=320)
    password: str = Field(max_length=PASSWORD_MAX_LENGTH)

    @field_validator("new_email")
    @classmethod
    def _email_shape(cls, value: str) -> str:
        """Same address shape as registration."""
        if not _EMAIL.match(value.strip()):
            raise ValueError("new_email is not a valid email address")
        return value.strip()


class EmailChangeVerify(BaseModel):
    """The raw token from the verification email (delivery phase)."""

    token: str = Field(min_length=10, max_length=200)


class AccountDelete(BaseModel):
    """Password-confirmed own-account soft delete."""

    password: str = Field(max_length=PASSWORD_MAX_LENGTH)


class BusinessPatch(BaseModel):
    """Branding group; logo is a URL only (no upload storage yet)."""

    business_name: str | None = Field(default=None, max_length=120)
    logo_url: str | None = Field(default=None, max_length=500)
    email_signature: str | None = Field(default=None, max_length=1000)

    @field_validator("logo_url")
    @classmethod
    def _logo_url_shape(cls, value: str | None) -> str | None:
        """Empty clears it; otherwise it must be an http(s) URL."""
        if value is None:
            return None
        trimmed = value.strip()
        if trimmed and not trimmed.startswith(("https://", "http://")):
            raise ValueError("logo_url must start with https:// or http://")
        return trimmed


class BookingPatch(BaseModel):
    """Working-hours group enforced for logged-in owners."""

    working_days: str | None = Field(default=None, max_length=40)
    working_hours_start: str | None = Field(default=None, max_length=5)
    working_hours_end: str | None = Field(default=None, max_length=5)
    default_duration_mins: int | None = Field(default=None, ge=5, le=1440)
    buffer_mins: int | None = Field(default=None, ge=0, le=720)

    @field_validator("working_days")
    @classmethod
    def _days_shape(cls, value: str | None) -> str | None:
        """Comma list of mon..sun keys, at least one day."""
        if value is None:
            return None
        days = [d.strip().lower() for d in value.split(",") if d.strip()]
        if not days or any(d not in _DAYS for d in days):
            raise ValueError("working_days must list mon,tue,wed,thu,fri,sat,sun")
        return ",".join(dict.fromkeys(days))

    @field_validator("working_hours_start", "working_hours_end")
    @classmethod
    def _time_shape(cls, value: str | None) -> str | None:
        """HH:MM 24-hour."""
        if value is not None and not _TIME.match(value):
            raise ValueError("working hours must be HH:MM (24-hour)")
        return value


class WorkspaceSettingsPatch(BaseModel):
    """PATCH /workspace/settings: business/booking/tax override."""

    business: BusinessPatch | None = None
    booking: BookingPatch | None = None
    default_tax_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)
    clear_default_tax_rate: bool = False
