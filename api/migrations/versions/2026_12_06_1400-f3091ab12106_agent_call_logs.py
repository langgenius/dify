"""Retain sanitized Agent Call log content and its source message identity.

Revision ID: f3091ab12106
Revises: e3092fd61106
"""

import sqlalchemy as sa
from alembic import op

from models.types import AdjustedJSON, StringUUID

revision = "f3091ab12106"
down_revision = "e3092fd61106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_call_parent_runs", sa.Column("source_message_id", StringUUID(), nullable=True))
    op.add_column("agent_calls", sa.Column("log_input", AdjustedJSON(), nullable=True))
    op.add_column("agent_calls", sa.Column("log_output", AdjustedJSON(), nullable=True))
    op.add_column("agent_call_messages", sa.Column("log_payload", AdjustedJSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_call_messages", "log_payload")
    op.drop_column("agent_calls", "log_output")
    op.drop_column("agent_calls", "log_input")
    op.drop_column("agent_call_parent_runs", "source_message_id")
