"""Super-admin accounts management (decision #17, slice 3 shell).

Admin sees accounts, plans, status, and email addresses — including
the linked Google email address once Phase 3 credentials exist
(null until then) — never private Gmail/Calendar content; no such
path exists here. Every action is audited under the admin.
"""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.deps import db_session, require_super_admin
from app.api.responses import envelope
from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.db.models import User
from app.schemas.admin import AdminUserPatch
from app.services.audit import record_audit_row

router = APIRouter(tags=["admin"])


def _admin_user_view(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "plan": user.plan,
        "is_active": user.is_active,
        # Address only, decision #17; populated by Phase 3 OAuth.
        "linked_google_email": None,
        "deleted_at": user.deleted_at.isoformat() if user.deleted_at else None,
        "created_at": user.created_at.isoformat(),
    }


@router.get("/admin/users")
def list_users(
    request: Request,
    _admin: Annotated[User, Depends(require_super_admin)],
) -> JSONResponse:
    """Every account's metadata, including soft-deleted (restore view)."""
    with db_session(request) as session:
        users = session.scalars(select(User).order_by(User.created_at)).all()
        view = [_admin_user_view(user) for user in users]
    return envelope(view)


@router.patch("/admin/users/{user_id}")
def patch_user(
    request: Request,
    user_id: str,
    payload: AdminUserPatch,
    admin: Annotated[User, Depends(require_super_admin)],
) -> JSONResponse:
    """Plan toggle, suspend/reactivate, soft-delete/restore (audited).

    An admin cannot suspend or delete themselves — that would lock
    the only operator out; plan changes on self are allowed.
    """
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise ValidationFailed("No changes supplied.")
    with db_session(request) as session:
        user = session.get(User, user_id)
        if user is None:
            raise NotFoundError("User not found.")
        if user.id == admin.id and (
            changes.get("is_active") is False or changes.get("deleted") is True
        ):
            raise ConflictError("You cannot suspend or delete your own account.")
        applied: list[str] = []
        if "plan" in changes and changes["plan"] != user.plan:
            user.plan = changes["plan"]
            applied.append(f"plan={changes['plan']}")
        if "is_active" in changes and changes["is_active"] != user.is_active:
            user.is_active = changes["is_active"]
            applied.append("reactivated" if user.is_active else "suspended")
        if "deleted" in changes:
            if changes["deleted"] and user.deleted_at is None:
                user.deleted_at = datetime.now(UTC)
                applied.append("soft-deleted")
            elif not changes["deleted"] and user.deleted_at is not None:
                user.deleted_at = None
                applied.append("restored")
        session.flush()
        if applied:
            record_audit_row(
                session,
                admin.id,
                "admin.user_updated",
                "user",
                user.id,
                f"Admin updated {user.email}: {', '.join(applied)}.",
            )
        view = _admin_user_view(user)
    return envelope(view)
