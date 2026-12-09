"""Add independent Agent quota status.

Revision ID: d4e8a91c2b3f
Revises: bd78540f31e2
Create Date: 2026-12-03 15:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e8a91c2b3f"
down_revision = "bd78540f31e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add Agent quota_status without rebuilding the generated roster name column."""
    op.add_column(
        "agents",
        sa.Column(
            "quota_status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'normal'"),
            comment="Quota availability state, independent of lifecycle archival and publication.",
        ),
    )


def downgrade() -> None:
    """Remove agents.quota_status."""
    op.drop_column("agents", "quota_status")
