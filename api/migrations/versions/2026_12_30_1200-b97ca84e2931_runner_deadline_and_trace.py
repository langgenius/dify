"""Persist standalone execution deadlines and trace correlation across replicas."""

import sqlalchemy as sa
from alembic import op

revision = "b97ca84e2931"
down_revision = "f4a9c2e18b7d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workflow_run_routes", sa.Column("execution_deadline", sa.DateTime(), nullable=True))
    op.add_column("workflow_run_routes", sa.Column("trace_context", sa.Text(), nullable=True))
    op.create_index("workflow_run_routes_deadline_idx", "workflow_run_routes", ["execution_deadline"])


def downgrade() -> None:
    op.drop_index("workflow_run_routes_deadline_idx", table_name="workflow_run_routes")
    with op.batch_alter_table("workflow_run_routes") as batch:
        batch.drop_column("trace_context")
        batch.drop_column("execution_deadline")
