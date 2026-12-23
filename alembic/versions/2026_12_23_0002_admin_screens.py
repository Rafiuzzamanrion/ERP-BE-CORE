"""admin screens

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23
"""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# What the nightly cleaning may delete (ADR-023).
CLEANED = (
    "refresh_tokens",
    "two_factor_challenges",
    "one_time_links",
    "outbox_events",
    "processed_events",
)


def upgrade() -> None:
    op.add_column("tenants", sa.Column("logo_url", sa.String(500)))
    op.add_column("tenants", sa.Column("logo_public_id", sa.String(255)))
    op.add_column(
        "tenants",
        sa.Column("locale", sa.String(8), nullable=False, server_default="en"),
    )
    op.alter_column("tenants", "locale", server_default=None)
    op.add_column("users", sa.Column("avatar_url", sa.String(500)))
    op.add_column("users", sa.Column("avatar_public_id", sa.String(255)))
    op.add_column("plans", sa.Column("max_users", sa.Integer()))
    op.add_column("memberships", sa.Column("invited_at", sa.DateTime(timezone=True)))
    for table in CLEANED:
        op.execute(f"GRANT DELETE ON {table} TO erp_app")


def downgrade() -> None:
    for table in CLEANED:
        op.execute(f"REVOKE DELETE ON {table} FROM erp_app")
    op.drop_column("memberships", "invited_at")
    op.drop_column("plans", "max_users")
    op.drop_column("users", "avatar_public_id")
    op.drop_column("users", "avatar_url")
    op.drop_column("tenants", "locale")
    op.drop_column("tenants", "logo_public_id")
    op.drop_column("tenants", "logo_url")
