"""ORM models: users and refresh tokens (foundation slice 1).

Soft delete everywhere (decision #13): ``deleted_at`` hides a row
from normal queries; nothing is hard-deleted. Business entities
move here owner-scoped in the next slice.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class UserRole(StrEnum):
    """Account role; super admin manages accounts, never content (#17)."""

    USER = "user"
    SUPER_ADMIN = "super_admin"


class Plan(StrEnum):
    """Billing plan flag; payment itself is a later phase."""

    FREE = "free"
    PAID = "paid"


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    """One freelancer account = one workspace owner."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default=UserRole.USER.value)
    plan: Mapped[str] = mapped_column(String(20), default=Plan.FREE.value)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(back_populates="user")


class RefreshToken(Base):
    """Hashed rotating refresh token; family id enables reuse detection."""

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    family_id: Mapped[str] = mapped_column(String(36), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    replaced_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    user: Mapped[User] = relationship(back_populates="refresh_tokens")


# -- Business entities (foundation slice 2): owner-scoped, soft-deleted.
# Legacy string ids (CLI-001, QT-2026-001, ...) are preserved per owner:
# unique(owner_id, <id>), so two freelancers can both have CLI-001 and
# neither can see the other's. Money is Numeric -> Decimal, never float.


class _Owned:
    """Shared columns for one owner's business record."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    insert_seq: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_row_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now
    )
    updated_row_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ServiceRow(_Owned, Base):
    """Rate-card service row (domain: RateCardService)."""

    __tablename__ = "services"
    __table_args__ = (UniqueConstraint("owner_id", "service_id"),)

    service_id: Mapped[str] = mapped_column(String(32))
    service_name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(60))
    base_rate_usd: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    min_units: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    tax_rate_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4))
    default_duration_hrs: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ClientRow(_Owned, Base):
    """Client/lead row (domain: Client)."""

    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("owner_id", "client_id"),
        # One active client per email per owner (empty email exempt);
        # soft-deleted rows free the address again.
        Index(
            "uq_clients_owner_email_active",
            "owner_id",
            "email",
            unique=True,
            sqlite_where=text("deleted_at IS NULL AND email <> ''"),
            postgresql_where=text("deleted_at IS NULL AND email <> ''"),
        ),
    )

    client_id: Mapped[str] = mapped_column(String(32))
    full_name: Mapped[str] = mapped_column(String(255))
    company: Mapped[str] = mapped_column(String(255), default="")
    email: Mapped[str] = mapped_column(String(320), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    preferred_currency: Mapped[str] = mapped_column(String(12), default="USD")
    status: Mapped[str] = mapped_column(String(20))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40))


class QuoteRow(_Owned, Base):
    """Quote row (domain: Quote); market_notes kept as text/JSON-safe."""

    __tablename__ = "quotes"
    __table_args__ = (
        UniqueConstraint("owner_id", "quote_id"),
        # Composite FKs: a quote can never reference another owner's
        # client/service, even if application code errs (slice 3
        # normalization review).
        ForeignKeyConstraint(
            ["owner_id", "client_id"], ["clients.owner_id", "clients.client_id"]
        ),
        ForeignKeyConstraint(
            ["owner_id", "service_id"], ["services.owner_id", "services.service_id"]
        ),
        Index("ix_quotes_owner_status", "owner_id", "status"),
    )

    quote_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[str] = mapped_column(String(40))
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    service_id: Mapped[str] = mapped_column(String(32))
    units: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    discount_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4))
    market_adj_usd: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    subtotal_usd: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    tax_usd: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    total_usd: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    status: Mapped[str] = mapped_column(String(20))
    valid_until: Mapped[str] = mapped_column(String(40))
    doc_url: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    execution_mode: Mapped[str] = mapped_column(String(20))
    market_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    approved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class BookingRow(_Owned, Base):
    """Booking row (domain: Booking)."""

    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("owner_id", "booking_id"),
        ForeignKeyConstraint(
            ["owner_id", "quote_id"], ["quotes.owner_id", "quotes.quote_id"]
        ),
        ForeignKeyConstraint(
            ["owner_id", "client_id"], ["clients.owner_id", "clients.client_id"]
        ),
        Index("ix_bookings_owner_start", "owner_id", "start_iso"),
    )

    booking_id: Mapped[str] = mapped_column(String(32))
    quote_id: Mapped[str] = mapped_column(String(32), index=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    calendar_event_id: Mapped[str] = mapped_column(String(160), default="")
    start_iso: Mapped[str] = mapped_column(String(40))
    end_iso: Mapped[str] = mapped_column(String(40))
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    meeting_type: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(20))
    deposit_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40))
    execution_mode: Mapped[str] = mapped_column(String(20))


class SettingsRow(Base):
    """One owner's PortalSettings as JSON (grouped shape, doc §5)."""

    __tablename__ = "settings"

    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_row_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class AuditLogRow(Base):
    """Persisted, owner-bound audit entry (fix #17 remainder).

    ``owner_id`` is a plain indexed string, not an FK: guard
    rejections for demo/legacy callers carry no user account, and
    those entries must still be recordable. Authenticated entries
    carry the user id and are only ever listed back to that user.
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    entry_id: Mapped[str] = mapped_column(String(32), index=True)
    timestamp: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(255))
    resource_type: Mapped[str] = mapped_column(String(80))
    resource_id: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_row_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now
    )


class ActivityRow(_Owned, Base):
    """Dashboard activity event row (domain: ActivityEvent)."""

    __tablename__ = "activity_events"
    __table_args__ = (UniqueConstraint("owner_id", "event_id"),)

    event_id: Mapped[str] = mapped_column(String(80))
    type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(255))
    detail: Mapped[str] = mapped_column(Text, default="")
    timestamp: Mapped[str] = mapped_column(String(40))
    resource_id: Mapped[str] = mapped_column(String(80))
    route: Mapped[str] = mapped_column(String(160))


# -- Slice 4: plan gating + email change --------------------------------
# feature_flags is the admin-god table: the super admin moves any
# feature free<->paid and edits limits; enforcement reads it fresh.


class FeatureFlag(Base):
    """One gateable feature with per-plan enabled/limit (-1 = unlimited)."""

    __tablename__ = "feature_flags"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    label: Mapped[str] = mapped_column(String(160))
    free_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    free_limit: Mapped[int] = mapped_column(Integer, default=-1)
    paid_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    paid_limit: Mapped[int] = mapped_column(Integer, default=-1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class UsageCounter(Base):
    """Per-owner/feature/month usage (e.g. AI assistant calls)."""

    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("owner_id", "feature_key", "period"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    feature_key: Mapped[str] = mapped_column(String(60))
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM (UTC)
    count: Mapped[int] = mapped_column(Integer, default=0)


class EmailChangeToken(Base):
    """Hashed, expiring email-change verification token (slice 4).

    The raw token only ever leaves via the outbox delivery phase; it
    is never returned by the API or shown in the UI.
    """

    __tablename__ = "email_change_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    new_email: Mapped[str] = mapped_column(String(320))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EmailOutbox(Base):
    """Pending outbound email; Google/mail phase will deliver these.

    ``payload`` holds the delivery fields (including the raw
    verification token for email-change mail) server-side only; no
    API returns it. Status stays ``pending`` until a transport
    exists — never claimed sent.
    """

    __tablename__ = "email_outbox"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(60))
    to_email: Mapped[str] = mapped_column(String(320))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class IntegrationCredential(Base):
    """One owner's connected third-party account (Phase 3: Google).

    Tokens are Fernet-encrypted at rest; plaintext never leaves the
    Google service. ``linked_email`` is the only field the super
    admin ever sees (decision #17). Soft delete = disconnected.
    """

    __tablename__ = "integration_credentials"
    __table_args__ = (
        Index(
            "uq_integration_owner_provider_active",
            "owner_id",
            "provider",
            unique=True,
            sqlite_where=text("deleted_at IS NULL"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(40), default="google")
    linked_email: Mapped[str] = mapped_column(String(320))
    access_token_encrypted: Mapped[str] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    scopes: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
