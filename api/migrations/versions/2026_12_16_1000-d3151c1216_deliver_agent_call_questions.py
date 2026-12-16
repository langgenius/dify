"""Record Parent submission and child question delivery independently of terminal ACKs.

Revision ID: d3151c1216
Revises: d3142f1214
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "d3151c1216"
down_revision = "d3142f1214"
branch_labels = None
depends_on = None


def upgrade() -> None:
    timestamp = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")
    op.add_column("agent_call_parent_runs", sa.Column("output_sealed_at", timestamp, nullable=True))
    op.add_column("agent_calls", sa.Column("input_closed_sequence", sa.Integer(), nullable=True))
    op.add_column("agent_calls", sa.Column("input_closed_at", timestamp, nullable=True))
    op.add_column("agent_call_messages", sa.Column("question_seen_at", timestamp, nullable=True))
    op.add_column("agent_call_messages", sa.Column("question_sequence", sa.Integer(), nullable=True))
    op.add_column(
        "agent_call_messages", sa.Column("unavailable", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("agent_call_messages", "unavailable")
    op.drop_column("agent_call_messages", "question_sequence")
    op.drop_column("agent_call_messages", "question_seen_at")
    op.drop_column("agent_calls", "input_closed_at")
    op.drop_column("agent_calls", "input_closed_sequence")
    op.drop_column("agent_call_parent_runs", "output_sealed_at")
