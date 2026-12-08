"""Add explicit workflow upload grants."""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "b51302fa5938"
down_revision = "c3f1a9b2e6d4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workflow_upload_grants",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column(
            "app_id",
            StringUUID(),
            sa.ForeignKey("apps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id",
            StringUUID(),
            sa.ForeignKey("upload_files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("audience", sa.String(36), nullable=False),
        sa.Column("batch_id", StringUUID(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "app_id", "file_id", "audience"),
    )
    op.create_index("ix_workflow_upload_grants_batch_id", "workflow_upload_grants", ["batch_id"])


def downgrade():
    op.drop_table("workflow_upload_grants")
