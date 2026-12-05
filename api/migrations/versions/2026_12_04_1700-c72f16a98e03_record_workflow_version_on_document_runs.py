"""Record the published workflow version used by a document run.

Revision ID: c72f16a98e03
Revises: 8af1e75bc931
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "c72f16a98e03"
down_revision = "8af1e75bc931"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_pipeline_execution_logs", sa.Column("workflow_id", StringUUID(), nullable=True))


def downgrade() -> None:
    op.drop_column("document_pipeline_execution_logs", "workflow_id")
