"""Super-admin boundary schemas (accounts/plans only, decision #17)."""

from typing import Literal

from pydantic import BaseModel, Field


class AdminUserPatch(BaseModel):
    """Plan / suspension / soft-delete toggles for one account.

    Every field optional; at least one must be sent. Role is absent
    on purpose — promotion happens only via SUPER_ADMIN_EMAIL
    bootstrap or the operator script, never through this API.
    """

    plan: Literal["free", "paid"] | None = None
    is_active: bool | None = None
    deleted: bool | None = None


class AdminFeaturePatch(BaseModel):
    """Admin-god edit of one feature's free/paid toggle + limits.

    ``-1`` means unlimited; limits below -1 are rejected. At least
    one field must be sent.
    """

    free_enabled: bool | None = None
    free_limit: int | None = Field(default=None, ge=-1, le=1000000)
    paid_enabled: bool | None = None
    paid_limit: int | None = Field(default=None, ge=-1, le=1000000)
