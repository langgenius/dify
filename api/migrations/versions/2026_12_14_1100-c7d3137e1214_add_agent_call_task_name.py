"""Add an optional display name to temporary Agent Calls.

Revision ID: c7d3137e1214
Revises: f41f02359a7d
"""

import sqlalchemy as sa
from alembic import op

revision = "c7d3137e1214"
down_revision = "f41f02359a7d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve existing Calls and leave their task names unset on upgrade."""
    op.add_column("agent_calls", sa.Column("task_name", sa.String(64), nullable=True))


def downgrade() -> None:
    """Remove the optional name and preserve the original Call records."""
    op.drop_column("agent_calls", "task_name")
