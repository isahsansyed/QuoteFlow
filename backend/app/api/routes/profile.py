"""Profile + workspace settings routes under /api/v1 (slice 4).

Profile: display name, password change (other sessions revoked),
email change with verification token + outbox (delivery pending the
Google/mail phase — stated honestly, token never returned), and
password-confirmed own-account soft delete.

Workspace settings: business branding (logo URL only) and booking
working-hours groups in the owner's settings document, plus the
quote tax-rate override. Custom branding is plan-gated.
"""

from dataclasses import asdict, replace
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    db_session,
    get_auth_service,
    get_current_user,
    get_google_service,
    get_plan_gate,
)
from app.api.responses import envelope
from app.core.exceptions import ValidationFailed
from app.db.models import User
from app.domain.models import OwnerId, json_number
from app.repositories.db_store import DbStore
from app.schemas.profile import (
    AccountDelete,
    EmailChangeRequest,
    EmailChangeVerify,
    PasswordChange,
    ProfilePatch,
    WorkspaceSettingsPatch,
)
from app.services.auth import AuthService
from app.services.google_oauth import GoogleOAuthService
from app.services.plan_gate import PlanGate

router = APIRouter(tags=["profile"])


def _profile_view(request: Request, auth: AuthService, user: User) -> dict[str, Any]:
    with db_session(request) as session:
        fresh = session.get(User, user.id) or user
        pending = auth.pending_email(session, fresh)
        return {
            "id": fresh.id,
            "email": fresh.email,
            "pending_email": pending,
            "display_name": fresh.display_name,
            "role": fresh.role,
            "plan": fresh.plan,
            "is_active": fresh.is_active,
            "created_at": fresh.created_at.isoformat(),
        }


@router.get("/profile")
def get_profile(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Own account incl. pending email-change address, if any."""
    return envelope(_profile_view(request, auth, user))


@router.patch("/profile")
def patch_profile(
    request: Request,
    payload: ProfilePatch,
    user: Annotated[User, Depends(get_current_user)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Display-name edit."""
    with db_session(request) as session:
        fresh = session.get(User, user.id)
        assert fresh is not None
        auth.update_display_name(session, fresh, payload.display_name)
    return envelope(_profile_view(request, auth, user))


@router.post("/profile/password")
def change_password(
    request: Request,
    payload: PasswordChange,
    user: Annotated[User, Depends(get_current_user)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Change password; other sessions revoked, caller re-issued.

    The fresh refresh token rides the same httpOnly cookie as login;
    the body carries only the new access token.
    """
    from app.api.routes.auth import _cookie_secure
    from app.core.constants import (
        REFRESH_COOKIE_NAME,
        REFRESH_COOKIE_PATH,
        REFRESH_TOKEN_TTL_DAYS,
    )

    with db_session(request) as session:
        fresh = session.get(User, user.id)
        assert fresh is not None
        pair = auth.change_password(
            session, fresh, payload.current_password, payload.new_password
        )
    response = envelope(
        {
            "access_token": pair.access_token,
            "token_type": "bearer",
            "expires_in": pair.expires_in,
            "other_sessions_revoked": True,
        }
    )
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        pair.refresh_token,
        max_age=REFRESH_TOKEN_TTL_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
    )
    return response


@router.post("/profile/email-change")
def request_email_change(
    request: Request,
    payload: EmailChangeRequest,
    user: Annotated[User, Depends(get_current_user)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
    google: Annotated[GoogleOAuthService, Depends(get_google_service)],
) -> JSONResponse:
    """Queue a verification email; old email stays until verified.

    Delivery is attempted from the super admin's connected Gmail
    (system sender, Phase 3); without it the outbox row stays
    honestly pending. The token is never returned here.
    """
    with db_session(request) as session:
        fresh = session.get(User, user.id)
        assert fresh is not None
        pending = auth.request_email_change(
            session, fresh, payload.new_email, payload.password
        )
    origin = google.app_origin or str(request.base_url).rstrip("/")
    delivered = google.deliver_outbox(origin) > 0
    return envelope(
        {
            "pending_email": pending,
            "delivery": "sent" if delivered else "pending",
            "message": (
                "Verification email sent. Your current email stays "
                "active until the new one is verified."
                if delivered
                else "Verification email queued. It will be sent once "
                "the admin connects Google; your current email stays "
                "active until the new one is verified."
            ),
        }
    )


@router.post("/profile/email-change/verify")
def verify_email_change(
    request: Request,
    payload: EmailChangeVerify,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Consume the verification token from the email link."""
    with db_session(request) as session:
        user = auth.verify_email_change(session, payload.token)
        view = {"email": user.email, "verified": True}
    return envelope(view)


@router.delete("/profile")
def delete_profile(
    request: Request,
    payload: AccountDelete,
    user: Annotated[User, Depends(get_current_user)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> JSONResponse:
    """Soft-delete own account; data retained, admin can restore."""
    with db_session(request) as session:
        fresh = session.get(User, user.id)
        assert fresh is not None
        auth.delete_own_account(session, fresh, payload.password)
    return envelope({"deleted": True, "soft_delete": True})


def _workspace_view(store: DbStore, owner: OwnerId) -> dict[str, Any]:
    settings = store.settings.get(owner)
    return {
        "business": asdict(settings.business),
        "booking": asdict(settings.booking),
        "general": {
            "app_name": settings.general.app_name,
            "default_currency": settings.general.default_currency,
            "default_timezone": settings.general.default_timezone,
            "default_quote_validity_days": (
                settings.general.default_quote_validity_days
            ),
        },
        "quotes": {
            "default_discount_pct": json_number(settings.quotes.default_discount_pct),
            "default_tax_rate_pct": (
                json_number(settings.quotes.default_tax_rate_pct)
                if settings.quotes.default_tax_rate_pct is not None
                else None
            ),
            "max_positive_market_adj_usd": json_number(
                settings.quotes.max_positive_market_adj_usd
            ),
            "max_negative_market_adj_usd": json_number(
                settings.quotes.max_negative_market_adj_usd
            ),
        },
        "security": {
            "require_email_confirmation": (
                settings.security.require_email_confirmation
            ),
            "require_booking_confirmation": (
                settings.security.require_booking_confirmation
            ),
            "audit_logging_enabled": settings.security.audit_logging_enabled,
        },
    }


@router.get("/workspace/settings")
def get_workspace_settings(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
) -> JSONResponse:
    """Business/booking/tax settings for the caller's workspace."""
    from app.api.deps import get_session_factory

    store = DbStore(get_session_factory(request))
    return envelope(_workspace_view(store, OwnerId(user.id)))


@router.patch("/workspace/settings")
def patch_workspace_settings(
    request: Request,
    payload: WorkspaceSettingsPatch,
    user: Annotated[User, Depends(get_current_user)],
    gate: Annotated[PlanGate | None, Depends(get_plan_gate)],
) -> JSONResponse:
    """Partial business/booking update; branding is plan-gated."""
    from app.api.deps import get_session_factory

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise ValidationFailed("No changes supplied.")
    business_changes = {
        k: v for k, v in (changes.get("business") or {}).items() if v is not None
    }
    if business_changes.get("logo_url") or business_changes.get("email_signature"):
        assert gate is not None
        gate.check_enabled("custom_branding")
    store = DbStore(get_session_factory(request))
    owner = OwnerId(user.id)
    current = store.settings.get(owner)
    updated = current
    if business_changes:
        updated = replace(
            updated, business=replace(current.business, **business_changes)
        )
    booking_changes = {
        k: v for k, v in (changes.get("booking") or {}).items() if v is not None
    }
    if booking_changes:
        merged_booking = replace(current.booking, **booking_changes)
        if merged_booking.working_hours_start >= merged_booking.working_hours_end:
            raise ValidationFailed(
                "working_hours_start must be before working_hours_end."
            )
        updated = replace(updated, booking=merged_booking)
    if payload.clear_default_tax_rate:
        updated = replace(
            updated, quotes=replace(updated.quotes, default_tax_rate_pct=None)
        )
    elif "default_tax_rate_pct" in changes and payload.default_tax_rate_pct is not None:
        updated = replace(
            updated,
            quotes=replace(
                updated.quotes, default_tax_rate_pct=payload.default_tax_rate_pct
            ),
        )
    store.settings.update(owner, updated)
    return envelope(_workspace_view(store, owner))
