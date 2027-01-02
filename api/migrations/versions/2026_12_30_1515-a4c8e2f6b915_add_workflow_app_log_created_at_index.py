"""Add the index that serves the newest-first workflow log list.

Revision ID: a4c8e2f6b915
Revises: 2c85aed4013a
Create Date: 2026-12-30 15:15:00
"""

from alembic import op

from migrations.postgresql_online_v1 import IndexSpec, create_indexes, drop_indexes

revision = "a4c8e2f6b915"
down_revision = "2c85aed4013a"
branch_labels = None
depends_on = None

TABLE = "workflow_app_logs"
INDEX = "workflow_app_log_app_created_at_idx"
COLUMNS = ("tenant_id", "app_id", "created_at")
_INDEX = IndexSpec(TABLE, INDEX, COLUMNS)


def _emit_offline_index_notice() -> None:
    if op.get_context().as_sql:
        op.execute(
            f"-- Executing in offline mode: cannot inspect existing indexes on {TABLE}.\n"
            f"-- Please check whether {INDEX} already exists (or is INVALID from an\n"
            "-- interrupted concurrent build) before running this script."
        )


def upgrade() -> None:
    _emit_offline_index_notice()
    if op.get_bind().dialect.name == "postgresql":
        create_indexes(op, _INDEX)
    else:
        op.create_index(INDEX, TABLE, list(COLUMNS))


def downgrade() -> None:
    _emit_offline_index_notice()
    if op.get_bind().dialect.name == "postgresql":
        drop_indexes(op, _INDEX)
    else:
        op.drop_index(INDEX, table_name=TABLE)
