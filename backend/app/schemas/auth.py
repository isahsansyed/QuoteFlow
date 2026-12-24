"""Auth boundary schemas (Pydantic at the edge only, decision #6)."""

import re

from pydantic import BaseModel, Field, field_validator

from app.core.constants import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    """New account: email plus a password of at least 10 characters."""

    email: str = Field(max_length=320)
    password: str = Field(
        min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH
    )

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
    """The opaque refresh token issued at login/last refresh."""

    refresh_token: str = Field(min_length=1, max_length=512)
