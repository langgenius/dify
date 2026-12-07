"""Bind delegated traces and usage to trusted executions.

Revision ID: a3093tr1207
Revises: f3091ab12106
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "a3093tr1207"
down_revision = "f3091ab12106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("trace_run_id", "trace_invocation_id"):
        op.add_column("agent_call_parent_runs", sa.Column(name, StringUUID(), nullable=True))
    for name in ("trace_capture_agent", "trace_capture_content"):
        op.add_column("agent_call_parent_runs", sa.Column(name, sa.Boolean(), nullable=True))
    for name in ("call_capture_enabled", "call_capture_content"):
        op.add_column("application_trace_runs", sa.Column(name, sa.Boolean(), nullable=True))
    op.add_column("application_trace_invocations", sa.Column("agent_call_id", StringUUID(), nullable=True))
    op.create_table(
        "agent_call_execution_usage",
        sa.Column("tenant_id", StringUUID(), primary_key=True),
        sa.Column("execution_id", StringUUID(), primary_key=True),
        sa.Column("call_id", StringUUID(), nullable=False),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost", sa.Numeric(38, 18), nullable=True),
        sa.Column("currency", sa.String(16), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("agent_call_execution_usage")
    op.drop_column("application_trace_invocations", "agent_call_id")
    for name in ("call_capture_content", "call_capture_enabled"):
        op.drop_column("application_trace_runs", name)
    for name in ("trace_capture_content", "trace_capture_agent", "trace_invocation_id", "trace_run_id"):
        op.drop_column("agent_call_parent_runs", name)
