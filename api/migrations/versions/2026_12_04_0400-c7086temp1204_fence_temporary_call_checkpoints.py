"""Fence the first native checkpoint for each Temporary Call context.

Revision ID: c7086temp1204
Revises: b4087c1204ab
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "c7086temp1204"
down_revision = "b4087c1204ab"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve legacy contexts while adding nullable proof of their last saved native session."""
    op.add_column("agent_call_contexts", sa.Column("last_checkpoint_call_id", StringUUID(), nullable=True))
    op.add_column("agent_call_contexts", sa.Column("native_checkpoint_fingerprint", sa.String(64), nullable=True))


def downgrade() -> None:
    """Remove checkpoint receipts without modifying contexts, Calls or binding history."""
    op.drop_column("agent_call_contexts", "native_checkpoint_fingerprint")
    op.drop_column("agent_call_contexts", "last_checkpoint_call_id")
