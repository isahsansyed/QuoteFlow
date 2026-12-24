"""Login UI roles + normalization (slice 3)

Revision ID: a7c3e91d4b20
Revises: 53ac85b7d96d

- users.display_name for registration/profile.
- Composite FKs quotes/bookings -> clients/services/quotes on
  (owner_id, legacy_id): a row can never reference another owner's
  record. settings.payload stays JSON (one grouped document per
  owner, never queried by key — normalization review, slice 3).
- Partial unique index: one active client per email per owner.
- FK on refresh_tokens.replaced_by_id; owner list indexes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e91d4b20"
down_revision: str | Sequence[str] | None = "53ac85b7d96d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WHERE = sa.text("deleted_at IS NULL AND email <> ''")


def upgrade() -> None:
    """Apply the migration."""
    op.add_column(
        "users",
        sa.Column(
            "display_name", sa.String(length=120), nullable=False, server_default=""
        ),
    )
    with op.batch_alter_table("refresh_tokens") as batch:
        batch.create_foreign_key(
            "fk_refresh_tokens_replaced_by",
            "refresh_tokens",
            ["replaced_by_id"],
            ["id"],
            ondelete="SET NULL",
        )
    with op.batch_alter_table("quotes") as batch:
        batch.create_foreign_key(
            "fk_quotes_owner_client",
            "clients",
            ["owner_id", "client_id"],
            ["owner_id", "client_id"],
        )
        batch.create_foreign_key(
            "fk_quotes_owner_service",
            "services",
            ["owner_id", "service_id"],
            ["owner_id", "service_id"],
        )
    with op.batch_alter_table("bookings") as batch:
        batch.create_foreign_key(
            "fk_bookings_owner_quote",
            "quotes",
            ["owner_id", "quote_id"],
            ["owner_id", "quote_id"],
        )
        batch.create_foreign_key(
            "fk_bookings_owner_client",
            "clients",
            ["owner_id", "client_id"],
            ["owner_id", "client_id"],
        )
    op.create_index(
        "uq_clients_owner_email_active",
        "clients",
        ["owner_id", "email"],
        unique=True,
        sqlite_where=_WHERE,
        postgresql_where=_WHERE,
    )
    op.create_index("ix_quotes_owner_status", "quotes", ["owner_id", "status"])
    op.create_index("ix_bookings_owner_start", "bookings", ["owner_id", "start_iso"])


def downgrade() -> None:
    """Revert the migration."""
    op.drop_index("ix_bookings_owner_start", table_name="bookings")
    op.drop_index("ix_quotes_owner_status", table_name="quotes")
    op.drop_index("uq_clients_owner_email_active", table_name="clients")
    with op.batch_alter_table("bookings") as batch:
        batch.drop_constraint("fk_bookings_owner_client", type_="foreignkey")
        batch.drop_constraint("fk_bookings_owner_quote", type_="foreignkey")
    with op.batch_alter_table("quotes") as batch:
        batch.drop_constraint("fk_quotes_owner_service", type_="foreignkey")
        batch.drop_constraint("fk_quotes_owner_client", type_="foreignkey")
    with op.batch_alter_table("refresh_tokens") as batch:
        batch.drop_constraint("fk_refresh_tokens_replaced_by", type_="foreignkey")
    op.drop_column("users", "display_name")
