"""Persist workflow run ownership routes for standalone execution."""

import sqlalchemy as sa
from alembic import op

import models.types

revision = "f4a9c2e18b7d"
down_revision = "ec871bc14da2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the workflow_run_routes ownership table without altering workflow_runs."""
    op.create_table(
        "workflow_run_routes",
        sa.Column("workflow_run_id", models.types.StringUUID(), nullable=False),
        sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
        sa.Column("app_id", models.types.StringUUID(), nullable=False),
        sa.Column("workflow_id", models.types.StringUUID(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("task_id", models.types.StringUUID(), nullable=False),
        sa.Column("attempt_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("backend", sa.String(32), nullable=False, server_default="standalone"),
        sa.Column("runner_endpoint", sa.String(255), nullable=False, server_default=""),
        sa.Column("runner_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("runner_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("workflow_run_id", name="workflow_run_routes_pkey"),
    )
    op.create_index("workflow_run_routes_task_idx", "workflow_run_routes", ["tenant_id", "app_id", "task_id"])


def downgrade() -> None:
    """Remove persisted run route ownership metadata."""
    op.drop_index("workflow_run_routes_task_idx", table_name="workflow_run_routes")
    op.drop_table("workflow_run_routes")
