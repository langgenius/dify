"""Add plan-based seat status to workspace memberships.

Revision ID: ac8c9eb20f2d
Revises: bd78540f31e2
"""

import sqlalchemy as sa
from alembic import op

revision = "ac8c9eb20f2d"
down_revision = "bd78540f31e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Existing memberships and inserts from older writers start active."""
    op.add_column("tenant_account_joins", sa.Column("status", sa.String(16), nullable=False, server_default="active"))


def downgrade() -> None:
    """Discard seat status without deleting memberships or changing roles."""
    op.drop_column("tenant_account_joins", "status")
