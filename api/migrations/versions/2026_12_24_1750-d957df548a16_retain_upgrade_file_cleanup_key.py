"""Retain pending upgrade blob deletions across storage failures.

Revision ID: d957df548a16
Revises: f4073687493a
"""

import sqlalchemy as sa
from alembic import op

revision = "d957df548a16"
down_revision = "f4073687493a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Keep the file key until storage acknowledges the deletion."""
    op.add_column("knowledge_fs_upgrade_file_leases", sa.Column("pending_blob_key", sa.String(255), nullable=True))


def downgrade() -> None:
    """Remove the pending key from upgrade file leases."""
    op.drop_column("knowledge_fs_upgrade_file_leases", "pending_blob_key")
