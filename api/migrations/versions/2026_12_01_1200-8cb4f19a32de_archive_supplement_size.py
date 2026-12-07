"""Track the stored size of offload supplements independently of immutable manifest metrics."""

import sqlalchemy as sa
from alembic import op

revision = "8cb4f19a32de"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "workflow_run_archive_bundles",
        sa.Column("supplement_bytes", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
    )


def downgrade():
    op.drop_column("workflow_run_archive_bundles", "supplement_bytes")
