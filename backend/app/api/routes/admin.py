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
from app.db.models import EmailChangeToken, FeatureFlag, IntegrationCredential, User
from app.schemas.admin import AdminFeaturePatch, AdminUserPatch
from app.services.audit import record_audit_row
from app.services.plan_gate import ensure_feature_defaults, feature_view

router = APIRouter(tags=["admin"])


def _admin_user_view(
    user: User,
    pending_email: str | None = None,
    linked_google_email: str | None = None,
) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "plan": user.plan,
        "is_active": user.is_active,
        # Address only, decision #17; never tokens or content.
        "linked_google_email": linked_google_email,
        # Pending email-change address only (slice 4, decision #17).
        "pending_email": pending_email,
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
        now = datetime.now(UTC)
        pending = {
            row.user_id: row.new_email
            for row in session.scalars(
                select(EmailChangeToken).where(
                    EmailChangeToken.used_at.is_(None),
                    EmailChangeToken.expires_at > now,
                )
            ).all()
        }
        linked = {
            row.owner_id: row.linked_email
            for row in session.scalars(
                select(IntegrationCredential).where(
                    IntegrationCredential.provider == "google",
                    IntegrationCredential.deleted_at.is_(None),
                    IntegrationCredential.revoked_at.is_(None),
                )
            ).all()
        }
        view = [
            _admin_user_view(user, pending.get(user.id), linked.get(user.id))
            for user in users
        ]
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


@router.get("/admin/features")
def list_features(
    request: Request,
    _admin: Annotated[User, Depends(require_super_admin)],
) -> JSONResponse:
    """Every gateable feature with free/paid toggles and limits."""
    with db_session(request) as session:
        ensure_feature_defaults(session)
        flags = session.scalars(select(FeatureFlag).order_by(FeatureFlag.key)).all()
        view = [feature_view(flag) for flag in flags]
    return envelope(view)


@router.patch("/admin/features/{key}")
def patch_feature(
    request: Request,
    key: str,
    payload: AdminFeaturePatch,
    admin: Annotated[User, Depends(require_super_admin)],
) -> JSONResponse:
    """Admin-god: move a feature free<->paid, change limits (audited).

    Enforcement reads feature_flags fresh per request, so the change
    is effective on the very next gated call.
    """
    changes = payload.model_dump(exclude_unset=True)
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ValidationFailed("No changes supplied.")
    with db_session(request) as session:
        ensure_feature_defaults(session)
        flag = session.get(FeatureFlag, key)
        if flag is None:
            raise NotFoundError("Feature not found.")
        applied = []
        for field, value in changes.items():
            if getattr(flag, field) != value:
                setattr(flag, field, value)
                applied.append(f"{field}={value}")
        session.flush()
        if applied:
            record_audit_row(
                session,
                admin.id,
                "admin.feature_updated",
                "feature_flag",
                flag.key,
                f"Admin updated feature {flag.key}: {', '.join(applied)}.",
            )
        view = feature_view(flag)
    return envelope(view)
