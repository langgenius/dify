"""Persist shared Agent draft CRDT and private Build checkout baseline.

Revision ID: a14c92d86e51
Revises: 0e655babba65
"""

import sqlalchemy as sa
from alembic import op

from models.types import LongText

revision = "a14c92d86e51"
down_revision = "0e655babba65"
branch_labels = None
depends_on = None


def upgrade():
    """Add nullable checkpoints without changing existing draft contents."""
    with op.batch_alter_table("agent_config_drafts") as batch_op:
        batch_op.add_column(sa.Column("collaboration_snapshot", LongText(), nullable=True))
        batch_op.add_column(sa.Column("build_base_fingerprint", sa.String(64), nullable=True))


def downgrade():
    """Remove collaboration metadata while retaining materialized Agent drafts."""
    with op.batch_alter_table("agent_config_drafts") as batch_op:
        batch_op.drop_column("build_base_fingerprint")
        batch_op.drop_column("collaboration_snapshot")
