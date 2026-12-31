"""Add conversation_agent_contexts table for cross-turn Chatflow AgentLoop prefix caching."""

import sqlalchemy as sa
from alembic import op

from models.types import LongText, StringUUID

revision = "c1d4e7f902a1"
down_revision = "b97ca84e2931"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_agent_contexts",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("conversation_id", StringUUID(), nullable=False),
        sa.Column("context_id", sa.String(length=128), nullable=False),
        sa.Column("epoch", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("system_prompt_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("canonical_tools_digest", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("entries_json", LongText(), nullable=False),
        sa.Column("committed_entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_message_id", StringUUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="conversation_agent_context_pkey"),
        sa.UniqueConstraint(
            "tenant_id",
            "app_id",
            "conversation_id",
            "context_id",
            name="conversation_agent_contexts_scope_uk",
        ),
    )


def downgrade() -> None:
    op.drop_table("conversation_agent_contexts")
