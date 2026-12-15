"""Add per-app API log-deletion toggle and durable app_log_deletion_tasks table.

Revision ID: 9f4e2c1a7b38
Revises: b7e4c9a21f58
Create Date: 2026-12-09 16:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import models.types

_PRECISE_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")

# revision identifiers, used by Alembic.
revision = "9f4e2c1a7b38"
down_revision = "b7e4c9a21f58"
branch_labels = None
depends_on = None


def _is_pg(conn: sa.Connection) -> bool:
    return conn.dialect.name == "postgresql"


def upgrade():
    conn = op.get_bind()
    is_pg = _is_pg(conn)
    inspector = sa.inspect(conn) if not op.get_context().as_sql else None

    existing_app_columns = {col["name"] for col in inspector.get_columns("apps")} if inspector is not None else set()
    if inspector is None or "enable_api_log_deletion" not in existing_app_columns:
        with op.batch_alter_table("apps", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "enable_api_log_deletion",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )

    existing_tables = set(inspector.get_table_names()) if inspector is not None else set()
    table_already_existed = inspector is not None and "app_log_deletion_tasks" in existing_tables
    if not table_already_existed:
        timestamp_default = sa.text("CURRENT_TIMESTAMP(0)") if is_pg else sa.func.current_timestamp()
        precise_timestamp_default = (
            sa.text("CURRENT_TIMESTAMP(6)") if conn.dialect.name == "mysql" else timestamp_default
        )
        status_default = sa.text("'pending'::character varying") if is_pg else sa.text("'pending'")

        op.create_table(
            "app_log_deletion_tasks",
            sa.Column("id", models.types.StringUUID(), nullable=False),
            sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
            sa.Column("app_id", models.types.StringUUID(), nullable=False),
            sa.Column("log_kind", sa.String(length=32), nullable=False),
            sa.Column("actor_type", sa.String(length=32), nullable=False),
            sa.Column("requested_by", models.types.StringUUID(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default=status_default),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("filters_snapshot", models.types.AdjustedJSON(), nullable=False),
            sa.Column("cutoff_at", _PRECISE_DATETIME, nullable=False),
            sa.Column("estimated_count", sa.Integer(), nullable=True),
            sa.Column("deleted_log_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("deleted_row_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("skipped_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("last_cursor", sa.String(length=255), nullable=True),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("claim_token", sa.String(length=64), nullable=True),
            sa.Column("lease_expires_at", _PRECISE_DATETIME, nullable=True),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("error_message", models.types.LongText(), nullable=True),
            sa.Column("created_at", _PRECISE_DATETIME, nullable=False, server_default=precise_timestamp_default),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=timestamp_default),
            sa.PrimaryKeyConstraint("id", name="app_log_deletion_task_pkey"),
        )

    existing_indexes = (
        {idx["name"] for idx in inspector.get_indexes("app_log_deletion_tasks")}
        if inspector is not None and table_already_existed
        else set()
    )
    if inspector is None or "app_log_deletion_task_tenant_app_created_idx" not in existing_indexes:
        op.create_index(
            "app_log_deletion_task_tenant_app_created_idx",
            "app_log_deletion_tasks",
            ["tenant_id", "app_id", "created_at"],
            unique=False,
        )
    if inspector is None or "app_log_deletion_task_status_lease_idx" not in existing_indexes:
        op.create_index(
            "app_log_deletion_task_status_lease_idx",
            "app_log_deletion_tasks",
            ["status", "lease_expires_at"],
            unique=False,
        )
    if is_pg and (inspector is None or "uq_app_log_deletion_active_app" not in existing_indexes):
        op.create_index(
            "uq_app_log_deletion_active_app",
            "app_log_deletion_tasks",
            ["tenant_id", "app_id"],
            unique=True,
            postgresql_where=sa.text("status IN ('pending', 'processing')"),
        )


def downgrade():
    conn = op.get_bind()
    is_pg = _is_pg(conn)
    inspector = sa.inspect(conn) if not op.get_context().as_sql else None

    existing_tables = set(inspector.get_table_names()) if inspector is not None else set()
    if inspector is None or "app_log_deletion_tasks" in existing_tables:
        existing_indexes = (
            {idx["name"] for idx in inspector.get_indexes("app_log_deletion_tasks")} if inspector is not None else None
        )
        if is_pg and (existing_indexes is None or "uq_app_log_deletion_active_app" in existing_indexes):
            op.drop_index("uq_app_log_deletion_active_app", table_name="app_log_deletion_tasks")
        if existing_indexes is None or "app_log_deletion_task_status_lease_idx" in existing_indexes:
            op.drop_index("app_log_deletion_task_status_lease_idx", table_name="app_log_deletion_tasks")
        if existing_indexes is None or "app_log_deletion_task_tenant_app_created_idx" in existing_indexes:
            op.drop_index("app_log_deletion_task_tenant_app_created_idx", table_name="app_log_deletion_tasks")
        op.drop_table("app_log_deletion_tasks")

    existing_app_columns = {col["name"] for col in inspector.get_columns("apps")} if inspector is not None else set()
    if inspector is None or "enable_api_log_deletion" in existing_app_columns:
        with op.batch_alter_table("apps", schema=None) as batch_op:
            batch_op.drop_column("enable_api_log_deletion")
