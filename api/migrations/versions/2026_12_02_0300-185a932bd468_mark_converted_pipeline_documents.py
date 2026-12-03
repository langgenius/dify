"""Protect converted documents upgraded before offline cleanup markers were backfilled.

Revision ID: 185a932bd468
Revises: 7d9a412fe637
"""

import sqlalchemy as sa
from alembic import op

revision = "185a932bd468"
down_revision = "7d9a412fe637"
branch_labels = None
depends_on = None


def upgrade() -> None:
    docs = sa.table(
        "documents",
        sa.column("id"),
        sa.column("created_from"),
        sa.column("pipeline_execution_log_id"),
        sa.column("pipeline_upload_cleanup_ids"),
    )
    logs = sa.table("document_pipeline_execution_logs", sa.column("id"), sa.column("document_id"))
    # Keep converted WEB/API rows on the trusted column even when no candidate could be verified.
    op.execute(
        docs.update()
        .where(
            docs.c.created_from != op.inline_literal("rag-pipeline"),
            docs.c.pipeline_execution_log_id.is_(None),
            docs.c.pipeline_upload_cleanup_ids.is_(None),
            sa.exists(sa.select(logs.c.id).where(logs.c.document_id == docs.c.id)),
        )
        .values(pipeline_upload_cleanup_ids=op.inline_literal("{}"))
    )


def downgrade() -> None:
    # These markers also represent live cleanup ownership and must survive downgrade.
    pass
