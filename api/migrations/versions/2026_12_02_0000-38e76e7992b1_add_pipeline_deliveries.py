"""Persist recoverable pipeline deliveries.

Revision ID: 38e76e7992b1
Revises: 79bac23506e1
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "38e76e7992b1"
down_revision = "79bac23506e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pipeline_deliveries",
        sa.Column("id", StringUUID(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=False),
    )
    op.create_index("pipeline_delivery_due_idx", "pipeline_deliveries", ["due_at", "id"])


def downgrade() -> None:
    op.drop_table("pipeline_deliveries")
