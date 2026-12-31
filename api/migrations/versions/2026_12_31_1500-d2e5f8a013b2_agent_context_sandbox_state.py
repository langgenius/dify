"""Add sandbox hibernation state columns to conversation_agent_contexts."""

import sqlalchemy as sa
from alembic import op

revision = "d2e5f8a013b2"
down_revision = "c1d4e7f902a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_agent_contexts", sa.Column("sandbox_state_key", sa.String(length=512), nullable=True))
    op.add_column(
        "conversation_agent_contexts",
        sa.Column("sandbox_status", sa.String(length=32), nullable=False, server_default="none"),
    )
    op.add_column("conversation_agent_contexts", sa.Column("sandbox_last_active_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversation_agent_contexts") as batch:
        batch.drop_column("sandbox_last_active_at")
        batch.drop_column("sandbox_status")
        batch.drop_column("sandbox_state_key")
