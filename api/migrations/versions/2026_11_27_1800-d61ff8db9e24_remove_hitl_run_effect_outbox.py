"""Remove the Dify-to-Enterprise HITL outbox; Enterprise reconciles form status.

Revision ID: d61ff8db9e24
Revises: c79e3a5d210b
"""

import sqlalchemy as sa
from alembic import op

revision = "d61ff8db9e24"
down_revision = "c79e3a5d210b"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("hitlv2_forms") as batch:
        batch.drop_index("hitlv2_forms_run_effect_idx")
        batch.drop_column("run_effect_pending")


def downgrade():
    with op.batch_alter_table("hitlv2_forms") as batch:
        batch.add_column(sa.Column("run_effect_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.create_index("hitlv2_forms_run_effect_idx", ["run_gateway", "run_effect_pending", "id"])
