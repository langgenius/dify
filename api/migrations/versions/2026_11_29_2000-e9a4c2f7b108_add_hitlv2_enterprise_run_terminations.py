"""Add Enterprise HITL run termination tombstones to serialize :prepare and :expire.

Revision ID: e9a4c2f7b108
Revises: d61ff8db9e24
"""

import sqlalchemy as sa
from alembic import op

import models

revision = "e9a4c2f7b108"
down_revision = "d61ff8db9e24"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "hitlv2_enterprise_run_terminations",
        sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
        sa.Column("app_id", models.types.StringUUID(), nullable=False),
        sa.Column("workflow_run_id", models.types.StringUUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "app_id",
            "workflow_run_id",
            name="hitlv2_enterprise_run_terminations_pkey",
        ),
    )


def downgrade():
    op.drop_table("hitlv2_enterprise_run_terminations")
