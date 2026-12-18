"""Preserve declared output variable positions on an Agent Call.

Revision ID: d3142f1214
Revises: c7d3137e1214
"""

import sqlalchemy as sa
from alembic import op

from models.types import AdjustedJSON

revision = "d3142f1214"
down_revision = "c7d3137e1214"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave the optional grouping unset for previously published files."""
    op.add_column("agent_calls", sa.Column("output_file_slots", AdjustedJSON(), nullable=True))


def downgrade() -> None:
    """Discard grouping metadata while preserving file deliveries."""
    op.drop_column("agent_calls", "output_file_slots")
