"""Super-admin boundary schemas (accounts/plans only, decision #17)."""

from typing import Literal

from pydantic import BaseModel


class AdminUserPatch(BaseModel):
    """Plan / suspension / soft-delete toggles for one account.

    Every field optional; at least one must be sent. Role is absent
    on purpose — promotion happens only via SUPER_ADMIN_EMAIL
    bootstrap or the operator script, never through this API.
    """

    plan: Literal["free", "paid"] | None = None
    is_active: bool | None = None
    deleted: bool | None = None
