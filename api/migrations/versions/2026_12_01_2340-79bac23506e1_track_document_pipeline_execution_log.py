"""Track the current pipeline execution log on its document.

Revision ID: 79bac23506e1
Revises: 6ef794ace1e2
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "79bac23506e1"
down_revision = "6ef794ace1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("pipeline_execution_log_id", StringUUID(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "pipeline_execution_log_id")
