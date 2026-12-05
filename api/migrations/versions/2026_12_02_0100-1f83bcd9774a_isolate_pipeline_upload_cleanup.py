"""Keep pipeline cleanup candidates separate from external datasource inputs.

Revision ID: 1f83bcd9774a
Revises: 79bac23506e1
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "1f83bcd9774a"
down_revision = "79bac23506e1"
branch_labels = None
depends_on = None


_CLEANUP_KEY = "_pending_upload_cleanup_ids"


def _source(value: str | None) -> dict | None:
    try:
        parsed = json.loads(value or "")
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _backfill_verified_candidates(connection: sa.Connection, docs: sa.TableClause, logs: sa.TableClause) -> None:
    """Only the difference from a recorded external source can be internal cleanup evidence."""
    selector = (
        sa.select(docs.c.id, docs.c.data_source_type, docs.c.data_source_info, docs.c.pipeline_execution_log_id)
        .where(
            sa.or_(
                docs.c.created_from == "rag-pipeline",
                docs.c.pipeline_execution_log_id.is_not(None),
                sa.exists(sa.select(logs.c.id).where(logs.c.document_id == docs.c.id)),
            ),
            docs.c.data_source_info.contains(_CLEANUP_KEY, autoescape=True),
        )
        .order_by(docs.c.id)
        .limit(200)
    )
    cursor = None
    while rows := connection.execute(selector if cursor is None else selector.where(docs.c.id > cursor)).all():
        cursor = rows[-1].id
        for doc_id, source_type, raw, marker in rows:
            source = _source(raw)
            if source is None or not isinstance(candidates := source.pop(_CLEANUP_KEY, None), list):
                continue
            history = connection.execute(
                sa.select(logs.c.id, logs.c.datasource_type, logs.c.datasource_info).where(logs.c.document_id == doc_id)
            ).all()
            if not history:
                continue
            supplied = set()
            matched = False
            for log_id, log_type, payload in history:
                snapshot = _source(payload)
                if snapshot is None:
                    break
                incoming = snapshot.pop(_CLEANUP_KEY, None)
                if isinstance(incoming, list):
                    supplied.update(item for item in incoming if isinstance(item, str))
                if log_type == source_type and snapshot == source and (marker is None or marker == log_id):
                    matched = True
            else:
                verified = list(
                    dict.fromkeys(
                        item for item in candidates if isinstance(item, str) and item and item not in supplied
                    )
                )
                if matched and verified:
                    connection.execute(
                        docs.update()
                        .where(docs.c.id == doc_id, docs.c.data_source_info == raw)
                        .values(pipeline_upload_cleanup_ids={"segments": verified})
                    )


def upgrade() -> None:
    op.add_column("documents", sa.Column("pipeline_upload_cleanup_ids", sa.JSON(), nullable=True))
    docs = sa.table(
        "documents",
        sa.column("id"),
        sa.column("created_from"),
        sa.column("pipeline_execution_log_id"),
        sa.column("data_source_type"),
        sa.column("data_source_info"),
        sa.column("pipeline_upload_cleanup_ids", sa.JSON()),
    )
    logs = sa.table(
        "document_pipeline_execution_logs",
        sa.column("id"),
        sa.column("document_id"),
        sa.column("datasource_type"),
        sa.column("datasource_info"),
    )
    if not op.get_context().as_sql:
        _backfill_verified_candidates(op.get_bind(), docs, logs)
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
    op.drop_column("documents", "pipeline_upload_cleanup_ids")
