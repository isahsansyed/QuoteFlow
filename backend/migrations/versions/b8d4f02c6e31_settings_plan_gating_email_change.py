"""Settings, plan gating, email change (slice 4)

Revision ID: b8d4f02c6e31
Revises: a7c3e91d4b20

- feature_flags: admin-god free/paid toggles + limits per feature.
- usage_counters: per-owner/feature/month usage (AI assistant).
- email_change_tokens: hashed expiring verification tokens.
- email_outbox: pending mail the Google/mail phase will deliver;
  nothing is claimed sent until a transport exists.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f02c6e31"
down_revision: str | Sequence[str] | None = "a7c3e91d4b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply the migration."""
    op.create_table(
        "feature_flags",
        sa.Column("key", sa.String(length=60), primary_key=True),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("free_enabled", sa.Boolean(), nullable=False),
        sa.Column("free_limit", sa.Integer(), nullable=False),
        sa.Column("paid_enabled", sa.Boolean(), nullable=False),
        sa.Column("paid_limit", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "usage_counters",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "owner_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("feature_key", sa.String(length=60), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", "feature_key", "period"),
    )
    op.create_index("ix_usage_counters_owner_id", "usage_counters", ["owner_id"])
    op.create_table(
        "email_change_tokens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("new_email", sa.String(length=320), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_email_change_tokens_user_id", "email_change_tokens", ["user_id"]
    )
    op.create_index(
        "ix_email_change_tokens_token_hash", "email_change_tokens", ["token_hash"]
    )
    op.create_table(
        "email_outbox",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=60), nullable=False),
        sa.Column("to_email", sa.String(length=320), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_email_outbox_user_id", "email_outbox", ["user_id"])


def downgrade() -> None:
    """Revert the migration."""
    op.drop_index("ix_email_outbox_user_id", table_name="email_outbox")
    op.drop_table("email_outbox")
    op.drop_index("ix_email_change_tokens_token_hash", table_name="email_change_tokens")
    op.drop_index("ix_email_change_tokens_user_id", table_name="email_change_tokens")
    op.drop_table("email_change_tokens")
    op.drop_index("ix_usage_counters_owner_id", table_name="usage_counters")
    op.drop_table("usage_counters")
    op.drop_table("feature_flags")
