"""Auth boundary schemas (Pydantic at the edge only, decision #6)."""

import re

from pydantic import BaseModel, Field, field_validator

from app.core.constants import (
    DISPLAY_NAME_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    """New account: name, email, password of at least 10 characters.

    No role/plan fields exist here on purpose — nobody self-promotes;
    the fixed super-admin email is promoted server-side (slice 3).
    """

    display_name: str = Field(default="", max_length=DISPLAY_NAME_MAX_LENGTH)
    email: str = Field(max_length=320)
    password: str = Field(
        min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH
    )

    @field_validator("display_name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("email")
    @classmethod
    def _email_shape(cls, value: str) -> str:
        if not _EMAIL.match(value.strip()):
            raise ValueError("email is not a valid email address")
        return value


class LoginRequest(BaseModel):
    """Credentials; shape errors stay generic at the service layer."""

    email: str = Field(max_length=320)
    password: str = Field(max_length=PASSWORD_MAX_LENGTH)


class RefreshRequest(BaseModel):
    """Optional body refresh token for non-browser clients.

    The web UI never sends this: its token rides the httpOnly cookie.
    """

    refresh_token: str | None = Field(default=None, max_length=512)
