"""Per-user Google OAuth credentials (Phase 3)

Revision ID: c9e5a1b7d340
Revises: b8d4f02c6e31

integration_credentials: one active row per owner+provider, tokens
Fernet-encrypted at rest, linked_email is the only admin-visible
field (decision #17), soft delete on disconnect.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e5a1b7d340"
down_revision: str | Sequence[str] | None = "b8d4f02c6e31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply the migration."""
    op.create_table(
        "integration_credentials",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "owner_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("linked_email", sa.String(length=320), nullable=False),
        sa.Column("access_token_encrypted", sa.Text(), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_integration_credentials_owner_id",
        "integration_credentials",
        ["owner_id"],
    )
    op.create_index(
        "uq_integration_owner_provider_active",
        "integration_credentials",
        ["owner_id", "provider"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Revert the migration."""
    op.drop_index(
        "uq_integration_owner_provider_active",
        table_name="integration_credentials",
    )
    op.drop_index(
        "ix_integration_credentials_owner_id",
        table_name="integration_credentials",
    )
    op.drop_table("integration_credentials")
