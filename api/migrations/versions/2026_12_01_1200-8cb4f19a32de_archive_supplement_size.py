"""Track the stored size of offload supplements independently of immutable manifest metrics."""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "8cb4f19a32de"
down_revision = "c3025byoa1124"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "workflow_run_archive_bundles",
        sa.Column("app_purge_prepared", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("workflow_run_archive_bundles", sa.Column("purging_app_id", StringUUID(), nullable=True))
    op.add_column(
        "workflow_run_archive_bundles",
        sa.Column("supplement_bytes", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
    )


def downgrade():
    op.drop_column("workflow_run_archive_bundles", "supplement_bytes")
    op.drop_column("workflow_run_archive_bundles", "purging_app_id")
    op.drop_column("workflow_run_archive_bundles", "app_purge_prepared")
