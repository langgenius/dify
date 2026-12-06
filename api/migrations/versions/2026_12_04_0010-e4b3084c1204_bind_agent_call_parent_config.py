"""Bind minimal frozen delegation authority to each Parent run.

Revision ID: e4b3084c1204
Revises: c3082comp1202
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

from models.types import AdjustedJSON

revision = "e4b3084c1204"
down_revision = "c3082comp1202"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add nullable authority without granting delegation to legacy Parent rows.

    Preconditions: the preceding Call/Composer schema exists. Postconditions:
    old registrations have no bound config and fail closed in the policy loader;
    runtime producers can register their exact effective configuration atomically.
    """
    op.add_column("agent_call_parent_runs", sa.Column("config", AdjustedJSON(), nullable=True))


def downgrade() -> None:
    """Drop only the new authority column, leaving existing lifecycle data intact."""
    op.drop_column("agent_call_parent_runs", "config")
