"""Persist scoped Agent file ownership and Call deliveries.

Revision ID: e3092fd61106
Revises: e3090ba12106
"""

import sqlalchemy as sa
from alembic import op

from models.types import AdjustedJSON, StringUUID

revision = "e3092fd61106"
down_revision = "e3090ba12106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tool_files", sa.Column("agent_run_id", StringUUID(), nullable=True))
    op.create_index("tool_file_agent_run_idx", "tool_files", ["tenant_id", "agent_run_id"])
    op.add_column("agent_call_messages", sa.Column("material_ids", AdjustedJSON(), nullable=True))
    op.create_table(
        "agent_call_files",
        sa.Column("id", StringUUID(), primary_key=True),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("call_id", StringUUID(), nullable=False),
        sa.Column("file_id", StringUUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("source_url", sa.String(2048), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "call_id", "file_id", name="agent_call_file_owner_uq"),
    )
    op.create_index("agent_call_file_lookup_idx", "agent_call_files", ["tenant_id", "file_id"])


def downgrade() -> None:
    op.drop_index("agent_call_file_lookup_idx", table_name="agent_call_files")
    op.drop_table("agent_call_files")
    op.drop_column("agent_call_messages", "material_ids")
    op.drop_index("tool_file_agent_run_idx", table_name="tool_files")
    op.drop_column("tool_files", "agent_run_id")
