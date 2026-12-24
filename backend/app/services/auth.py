"""Accounts and tokens: Argon2id passwords, JWT access, rotating refresh.

Decision #15 (own auth). Refresh tokens are stored hashed, rotate on
every use, and reuse of a revoked token revokes its whole family.
Login failures are generic so accounts cannot be enumerated.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.constants import (
    ACCESS_TOKEN_TTL_MINUTES,
    REFRESH_TOKEN_TTL_DAYS,
    ErrorCode,
)
from app.core.exceptions import AuthRequired, ConflictError
from app.db.models import (
    Plan,
    RefreshToken,
    ServiceRow,
    SettingsRow,
    User,
    UserRole,
)
from app.repositories.seed import SEED_SERVICES
from app.services.audit import record_audit_row

_hasher = PasswordHasher()
# Verified against when the email is unknown, so timing stays flat.
_DUMMY_HASH = _hasher.hash("quoteflow-timing-equaliser")
_GENERIC_LOGIN_ERROR = "Invalid email or password."
_INVALID_TOKEN_ERROR = "Invalid or expired token."


@dataclass(frozen=True)
class TokenPair:
    """Fresh access + refresh tokens for one session."""

    access_token: str
    refresh_token: str
    expires_in: int


@dataclass(frozen=True)
class LoginResult:
    """The authenticated user plus their fresh token pair."""

    user: User
    pair: TokenPair


def normalize_email(email: str) -> str:
    """Emails are stored and compared lowercase, whitespace-trimmed."""
    return email.strip().lower()


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _aware(moment: datetime) -> datetime:
    """SQLite returns naive datetimes; stored values are always UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class AuthService:
    """Register/login/refresh/logout against the users table."""

    def __init__(self, jwt_secret: str, super_admin_email: str | None = None) -> None:
        """Hold the signing secret; never logged or returned.

        ``super_admin_email`` is the one fixed bootstrap admin
        (SUPER_ADMIN_EMAIL env, slice 3); unset disables promotion.
        """
        self._secret = jwt_secret
        self._super_admin_email = (
            normalize_email(super_admin_email) if super_admin_email else None
        )

    # -- account creation -------------------------------------------------
    def register(
        self, session: Session, email: str, password: str, display_name: str = ""
    ) -> User:
        """Create a free user account; duplicate email is a 409.

        Soft-deleted emails stay taken until an admin restore/purge
        policy exists, so a new account cannot inherit an identity.
        """
        normalized = normalize_email(email)
        existing = session.scalar(select(User).where(User.email == normalized))
        if existing is not None:
            raise ConflictError(
                "An account with this email already exists.",
                code=ErrorCode.EMAIL_ALREADY_REGISTERED,
            )
        user = User(
            email=normalized,
            display_name=display_name.strip(),
            password_hash=_hasher.hash(password),
            role=UserRole.USER.value,
            plan=Plan.FREE.value,
        )
        session.add(user)
        session.flush()
        self._seed_workspace(session, user)
        self._bootstrap_super_admin(session, user)
        return user

    def _bootstrap_super_admin(self, session: Session, user: User) -> None:
        """Promote the one fixed SUPER_ADMIN_EMAIL account (slice 3).

        Runs on register and on login (for an account created before
        the env was set). Nobody else can self-promote: the register
        payload carries no role, and this checks the operator-set
        env value only. Promotion is audited under the account.
        """
        if (
            self._super_admin_email is None
            or user.email != self._super_admin_email
            or user.role == UserRole.SUPER_ADMIN.value
        ):
            return
        user.role = UserRole.SUPER_ADMIN.value
        session.flush()
        record_audit_row(
            session,
            user.id,
            "auth.super_admin_bootstrapped",
            "user",
            user.id,
            "Super admin role granted via SUPER_ADMIN_EMAIL bootstrap.",
        )

    @staticmethod
    def _seed_workspace(session: Session, user: User) -> None:
        """New workspace: rate-card template + default settings.

        Clients/quotes/bookings start empty — a new freelancer must
        never inherit demo records. The seeded services are the
        owner's own editable copy (legacy SRV-xx ids, owner-scoped).
        """
        for seq, service in enumerate(SEED_SERVICES, start=1):
            session.add(
                ServiceRow(
                    owner_id=user.id,
                    insert_seq=seq,
                    service_id=service.service_id,
                    service_name=service.service_name,
                    category=service.category,
                    unit=service.unit,
                    base_rate_usd=service.base_rate_usd,
                    min_units=service.min_units,
                    tax_rate_pct=service.tax_rate_pct,
                    default_duration_hrs=service.default_duration_hrs,
                    active=service.active,
                )
            )
        session.add(SettingsRow(owner_id=user.id, payload={}))
        session.flush()

    def create_super_admin(self, session: Session, email: str, password: str) -> User:
        """Operator-only bootstrap: create or promote the super admin."""
        normalized = normalize_email(email)
        user = session.scalar(select(User).where(User.email == normalized))
        if user is None:
            user = User(email=normalized, password_hash=_hasher.hash(password))
            session.add(user)
        user.role = UserRole.SUPER_ADMIN.value
        user.is_active = True
        user.deleted_at = None
        session.flush()
        return user

    # -- login / tokens ----------------------------------------------------
    def login(
        self,
        session: Session,
        email: str,
        password: str,
        *,
        require_super_admin: bool = False,
    ) -> LoginResult:
        """Verify credentials; every failure is the same generic 401.

        ``require_super_admin`` backs /admin/login: a normal user with
        correct credentials gets the identical generic error, so the
        admin entry point enumerates neither accounts nor roles.
        """
        user = session.scalar(select(User).where(User.email == normalize_email(email)))
        password_ok = self._verify(password, user)
        if (
            user is None
            or not password_ok
            or not user.is_active
            or user.deleted_at is not None
        ):
            raise AuthRequired(_GENERIC_LOGIN_ERROR, code=ErrorCode.INVALID_CREDENTIALS)
        self._bootstrap_super_admin(session, user)
        if require_super_admin and user.role != UserRole.SUPER_ADMIN.value:
            raise AuthRequired(_GENERIC_LOGIN_ERROR, code=ErrorCode.INVALID_CREDENTIALS)
        pair = self._issue(session, user, family_id=str(uuid.uuid4()))
        return LoginResult(user=user, pair=pair)

    def refresh(self, session: Session, raw_token: str) -> LoginResult:
        """Rotate a refresh token; reuse revokes the whole family."""
        row = session.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == _hash_token(raw_token)
            )
        )
        now = datetime.now(UTC)
        if row is None:
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        if row.revoked_at is not None:
            # A revoked token presented again means it leaked: kill
            # every token in the family, including the current one.
            session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == row.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            # Commit now: the caller's transaction rolls back on the
            # 401, and the family kill must survive it.
            session.commit()
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        if _aware(row.expires_at) <= now:
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        user = session.get(User, row.user_id)
        if user is None or not user.is_active or user.deleted_at is not None:
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        row.revoked_at = now
        pair = self._issue(session, user, family_id=row.family_id)
        row.replaced_by_id = session.scalar(
            select(RefreshToken.id).where(
                RefreshToken.token_hash == _hash_token(pair.refresh_token)
            )
        )
        return LoginResult(user=user, pair=pair)

    def logout(self, session: Session, raw_token: str) -> None:
        """Revoke the presented refresh token; unknown tokens are fine."""
        row = session.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == _hash_token(raw_token)
            )
        )
        if row is not None and row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            session.flush()

    # -- access tokens ------------------------------------------------------
    def user_from_access_token(self, session: Session, token: str) -> User:
        """Resolve a Bearer access token to its active user, else 401."""
        try:
            claims = jwt.decode(token, self._secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            raise AuthRequired(
                _INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN
            ) from None
        if claims.get("type") != "access":
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        user = session.get(User, str(claims.get("sub", "")))
        if user is None or not user.is_active or user.deleted_at is not None:
            raise AuthRequired(_INVALID_TOKEN_ERROR, code=ErrorCode.INVALID_TOKEN)
        return user

    # -- internals ------------------------------------------------------------
    @staticmethod
    def _verify(password: str, user: User | None) -> bool:
        try:
            return _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
        except VerifyMismatchError:
            return False

    def _issue(self, session: Session, user: User, family_id: str) -> TokenPair:
        now = datetime.now(UTC)
        raw_refresh = secrets.token_urlsafe(48)
        session.add(
            RefreshToken(
                user_id=user.id,
                token_hash=_hash_token(raw_refresh),
                family_id=family_id,
                expires_at=now + timedelta(days=REFRESH_TOKEN_TTL_DAYS),
            )
        )
        session.flush()
        access = jwt.encode(
            {
                "sub": user.id,
                "role": user.role,
                "type": "access",
                "iat": now,
                "exp": now + timedelta(minutes=ACCESS_TOKEN_TTL_MINUTES),
                "jti": str(uuid.uuid4()),
            },
            self._secret,
            algorithm="HS256",
        )
        return TokenPair(
            access_token=access,
            refresh_token=raw_refresh,
            expires_in=ACCESS_TOKEN_TTL_MINUTES * 60,
        )
