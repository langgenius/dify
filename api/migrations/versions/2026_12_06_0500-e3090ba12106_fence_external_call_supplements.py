"""Fence external supplements on the original Call.

Revision ID: e3090ba12106
Revises: d7089be81204
Create Date: 2026-12-06 05:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "e3090ba12106"
down_revision = "d7089be81204"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve legacy Calls and add a nullable durable supplement cursor."""
    op.add_column("agent_calls", sa.Column("external_supplement_sequence", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Remove the cursor without rewriting historical messages."""
    op.drop_column("agent_calls", "external_supplement_sequence")
