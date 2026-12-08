"""record when an ended KnowledgeFS staged upload's file was removed

Revision ID: b4f1e2a7c903
Revises: 3cf8b601ae72
Create Date: 2026-12-08 12:00:00.000000

Existing aborted and expired rows start with no release time, so the cleanup task removes
their files once more, except where KnowledgeFS opened an upload session and may hold the file.
Removing a file that is already gone does nothing.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b4f1e2a7c903"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_fs_staged_uploads", schema=None) as batch_op:
        batch_op.add_column(sa.Column("file_released_at", sa.DateTime(), nullable=True))
        batch_op.create_index(
            "kfs_staged_upload_file_release_idx",
            ["status", "file_released_at", "id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("knowledge_fs_staged_uploads", schema=None) as batch_op:
        batch_op.drop_index("kfs_staged_upload_file_release_idx")
        batch_op.drop_column("file_released_at")
