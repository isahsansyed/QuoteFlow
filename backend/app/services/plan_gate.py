"""Plan gating: feature_flags table is the admin-god control (slice 4).

The super admin moves any feature free<->paid and edits limits from
the admin UI; enforcement reads the table fresh on every gated
request, so a change takes effect immediately. ``-1`` means
unlimited. The super admin is never gated; demo/legacy single-owner
requests never reach here (parity).
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.constants import ErrorCode
from app.core.exceptions import ForbiddenError
from app.db.base import session_scope
from app.db.models import FeatureFlag, Plan, UsageCounter, User, UserRole

UNLIMITED = -1

# key -> (label, free_enabled, free_limit, paid_enabled, paid_limit)
FEATURE_DEFAULTS: dict[str, tuple[str, bool, int, bool, int]] = {
    "clients": ("Clients", True, 10, True, UNLIMITED),
    "quotes_per_month": ("Quotes per month", True, 10, True, UNLIMITED),
    "bookings_per_month": ("Bookings per month", True, 10, True, UNLIMITED),
    "rate_card_services": ("Rate card services", True, 6, True, UNLIMITED),
    "ai_assistant": ("AI assistant messages / month", True, 20, True, UNLIMITED),
    "market_research": ("Market research", False, 0, True, UNLIMITED),
    "custom_branding": (
        "Custom branding (logo + signature)",
        False,
        0,
        True,
        UNLIMITED,
    ),
}


def ensure_feature_defaults(session: Session) -> None:
    """Seed any missing feature rows; never overwrite admin edits."""
    existing = set(session.scalars(select(FeatureFlag.key)).all())
    for key, (label, fe, fl, pe, pl) in FEATURE_DEFAULTS.items():
        if key not in existing:
            session.add(
                FeatureFlag(
                    key=key,
                    label=label,
                    free_enabled=fe,
                    free_limit=fl,
                    paid_enabled=pe,
                    paid_limit=pl,
                )
            )
    session.flush()


def feature_view(flag: FeatureFlag) -> dict[str, object]:
    """Admin/UI shape for one feature row."""
    return {
        "key": flag.key,
        "label": flag.label,
        "free_enabled": flag.free_enabled,
        "free_limit": flag.free_limit,
        "paid_enabled": flag.paid_enabled,
        "paid_limit": flag.paid_limit,
    }


class PlanGate:
    """Gate checks for one authenticated user against feature_flags."""

    def __init__(self, factory: sessionmaker[Session], user_id: str) -> None:
        """Bind to the DB factory and the caller's user id."""
        self._factory = factory
        self._user_id = user_id

    def _flag_and_user(self, session: Session, key: str) -> tuple[FeatureFlag, User]:
        ensure_feature_defaults(session)
        flag = session.get(FeatureFlag, key)
        user = session.get(User, self._user_id)
        if flag is None or user is None:  # pragma: no cover - seeded above
            raise ForbiddenError("Feature unavailable.", code=ErrorCode.FORBIDDEN)
        return flag, user

    @staticmethod
    def _plan_values(flag: FeatureFlag, user: User) -> tuple[bool, int]:
        if user.plan == Plan.PAID.value:
            return flag.paid_enabled, flag.paid_limit
        return flag.free_enabled, flag.free_limit

    def check_enabled(self, key: str) -> None:
        """403 FEATURE_NOT_IN_PLAN when the user's plan excludes it."""
        with session_scope(self._factory) as session:
            flag, user = self._flag_and_user(session, key)
            if user.role == UserRole.SUPER_ADMIN.value:
                return
            enabled, _ = self._plan_values(flag, user)
            if not enabled:
                raise ForbiddenError(
                    f"{flag.label} is not included in your "
                    f"{user.plan} plan. Upgrade to paid to unlock it.",
                    code=ErrorCode.FEATURE_NOT_IN_PLAN,
                    details={"feature": key, "plan": user.plan},
                )

    def is_enabled(self, key: str) -> bool:
        """Boolean feature check without raising (e.g. signature)."""
        with session_scope(self._factory) as session:
            flag, user = self._flag_and_user(session, key)
            if user.role == UserRole.SUPER_ADMIN.value:
                return True
            enabled, _ = self._plan_values(flag, user)
            return enabled

    def check_limit(self, key: str, current_count: int) -> None:
        """403 when creating one more would exceed the plan limit."""
        with session_scope(self._factory) as session:
            flag, user = self._flag_and_user(session, key)
            if user.role == UserRole.SUPER_ADMIN.value:
                return
            enabled, limit = self._plan_values(flag, user)
            if not enabled:
                raise ForbiddenError(
                    f"{flag.label} is not included in your "
                    f"{user.plan} plan. Upgrade to paid to unlock it.",
                    code=ErrorCode.FEATURE_NOT_IN_PLAN,
                    details={"feature": key, "plan": user.plan},
                )
            if limit != UNLIMITED and current_count >= limit:
                raise ForbiddenError(
                    f"You have reached your {user.plan} plan limit for "
                    f"{flag.label.lower()} ({limit}). Upgrade to paid "
                    "for more.",
                    code=ErrorCode.PLAN_LIMIT_REACHED,
                    details={"feature": key, "plan": user.plan, "limit": limit},
                )

    def check_and_count_usage(self, key: str) -> None:
        """Monthly usage gate: check the counter, then increment it."""
        period = datetime.now(UTC).strftime("%Y-%m")
        with session_scope(self._factory) as session:
            flag, user = self._flag_and_user(session, key)
            if user.role == UserRole.SUPER_ADMIN.value:
                return
            enabled, limit = self._plan_values(flag, user)
            if not enabled:
                raise ForbiddenError(
                    f"{flag.label} is not included in your "
                    f"{user.plan} plan. Upgrade to paid to unlock it.",
                    code=ErrorCode.FEATURE_NOT_IN_PLAN,
                    details={"feature": key, "plan": user.plan},
                )
            row = session.scalar(
                select(UsageCounter).where(
                    UsageCounter.owner_id == self._user_id,
                    UsageCounter.feature_key == key,
                    UsageCounter.period == period,
                )
            )
            used = row.count if row else 0
            if limit != UNLIMITED and used >= limit:
                raise ForbiddenError(
                    f"You have reached your {user.plan} plan limit for "
                    f"{flag.label.lower()} ({limit}). Upgrade to paid "
                    "for more.",
                    code=ErrorCode.PLAN_LIMIT_REACHED,
                    details={"feature": key, "plan": user.plan, "limit": limit},
                )
            if row is None:
                session.add(
                    UsageCounter(
                        owner_id=self._user_id,
                        feature_key=key,
                        period=period,
                        count=1,
                    )
                )
            else:
                row.count += 1
            session.flush()
