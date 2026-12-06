"""Bind a Call Parent to its runner and retain the requested output constraint.

Revision ID: b4087c1204ab
Revises: e4b3084c1204, 3cf8b601ae72
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "b4087c1204ab"
down_revision = ("e4b3084c1204", "3cf8b601ae72")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add nullable facts while retaining existing Parent and Call registrations."""
    op.add_column("agent_call_parent_runs", sa.Column("native_run_id", StringUUID, nullable=True))
    op.create_index("agent_call_parent_native_run_uq", "agent_call_parent_runs", ["native_run_id"], unique=True)
    op.add_column("agent_calls", sa.Column("output_format", sa.String(32), nullable=True))


def downgrade() -> None:
    """Remove only fields introduced by this migration."""
    op.drop_column("agent_calls", "output_format")
    op.drop_index("agent_call_parent_native_run_uq", table_name="agent_call_parent_runs")
    op.drop_column("agent_call_parent_runs", "native_run_id")
