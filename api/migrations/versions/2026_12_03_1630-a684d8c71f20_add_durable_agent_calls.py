"""Add durable Agent Call ownership, continuation and delivery records.

Revision ID: a684d8c71f20
Revises: 3d9a6f1c2b84
Create Date: 2026-12-03 16:30:00

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from models.types import AdjustedJSON, StringUUID

revision = "a684d8c71f20"
down_revision = "3d9a6f1c2b84"
branch_labels = None
depends_on = None

_CALL_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def upgrade() -> None:
    """Add the four Call tables without changing existing runtime data.

    Preconditions: the predecessor is applied and no Agent Call tables exist.
    Postconditions: admission and ordered append keys are unique; historical
    owner references remain soft and JSON null remains a valid payload value.
    """
    op.create_table(
        "agent_call_parent_runs",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("root_run_id", StringUUID(), nullable=False),
        sa.Column("parent_agent_id", StringUUID(), nullable=False),
        sa.Column("principal_kind", sa.String(length=32), nullable=False),
        sa.Column("principal_id", StringUUID(), nullable=False),
        sa.Column("surface", sa.String(length=32), nullable=False),
        sa.Column("deadline_at", _CALL_DATETIME, nullable=False),
        sa.Column("conversation_id", StringUUID(), nullable=True),
        sa.Column("workflow_run_id", StringUUID(), nullable=True),
        sa.Column("parent_node_execution_id", StringUUID(), nullable=True),
        sa.Column("parent_call_id", StringUUID(), nullable=True),
        sa.Column("closed_at", _CALL_DATETIME, nullable=True),
        sa.PrimaryKeyConstraint("id", name="agent_call_parent_runs_pkey"),
    )
    op.create_index("agent_call_parent_root_idx", "agent_call_parent_runs", ["tenant_id", "root_run_id"], unique=False)
    op.create_index(
        "agent_call_parent_ancestor_idx", "agent_call_parent_runs", ["tenant_id", "parent_call_id"], unique=False
    )
    op.create_table(
        "agent_call_contexts",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("parent_agent_id", StringUUID(), nullable=False),
        sa.Column("principal_kind", sa.String(length=32), nullable=False),
        sa.Column("principal_id", StringUUID(), nullable=False),
        sa.Column("surface", sa.String(length=32), nullable=False),
        sa.Column("target_kind", sa.String(length=32), nullable=False),
        sa.Column("target_id", StringUUID(), nullable=False),
        sa.Column("conversation_id", StringUUID(), nullable=True),
        sa.Column("workflow_run_id", StringUUID(), nullable=True),
        sa.Column("parent_node_execution_id", StringUUID(), nullable=True),
        sa.Column("snapshot_id", sa.String(length=255), nullable=True),
        sa.Column("active_call_id", StringUUID(), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="agent_call_contexts_pkey"),
    )
    op.create_index(
        "agent_call_context_conversation_idx",
        "agent_call_contexts",
        ["tenant_id", "app_id", "conversation_id"],
        unique=False,
    )
    op.create_index(
        "agent_call_context_node_idx",
        "agent_call_contexts",
        ["tenant_id", "workflow_run_id", "parent_node_execution_id"],
        unique=False,
    )
    op.create_table(
        "agent_calls",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("parent_run_id", StringUUID(), nullable=False),
        sa.Column("root_run_id", StringUUID(), nullable=False),
        sa.Column("target_kind", sa.String(length=32), nullable=False),
        sa.Column("target_id", StringUUID(), nullable=False),
        sa.Column("idempotency_digest", sa.String(length=64), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("context_id", StringUUID(), nullable=True),
        sa.Column("context_generation", sa.Integer(), nullable=True),
        sa.Column("previous_call_id", StringUUID(), nullable=True),
        sa.Column("snapshot_id", sa.String(length=255), nullable=True),
        sa.Column("input_data", AdjustedJSON(), nullable=True),
        sa.Column("material_ids", AdjustedJSON(), nullable=False),
        sa.Column("dispatch_token", StringUUID(), nullable=True),
        sa.Column("execution_ref", sa.String(length=255), nullable=True),
        sa.Column("stop_requested_at", _CALL_DATETIME, nullable=True),
        sa.Column("stop_confirmed_at", _CALL_DATETIME, nullable=True),
        sa.Column("terminal_key", sa.String(length=255), nullable=True),
        sa.Column("terminal_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("terminal_reason", sa.String(length=96), nullable=True),
        sa.Column("output_data", AdjustedJSON(), nullable=True),
        sa.Column("terminal_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_token", StringUUID(), nullable=True),
        sa.Column("delivery_offered_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_consumed_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_checkpoint", sa.String(length=255), nullable=True),
        sa.Column("created_at", _CALL_DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id", name="agent_calls_pkey"),
        sa.UniqueConstraint("tenant_id", "parent_run_id", "idempotency_digest", name="agent_call_admission_key_uq"),
    )
    op.create_index(
        "agent_call_parent_created_idx", "agent_calls", ["tenant_id", "parent_run_id", "created_at"], unique=False
    )
    op.create_index(
        "agent_call_root_created_idx", "agent_calls", ["tenant_id", "root_run_id", "created_at"], unique=False
    )
    op.create_index(
        "agent_call_context_created_idx", "agent_calls", ["tenant_id", "context_id", "created_at"], unique=False
    )
    op.create_table(
        "agent_call_messages",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("call_id", StringUUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("message_key", sa.String(length=255), nullable=False),
        sa.Column("message_key_digest", sa.String(length=64), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("payload", AdjustedJSON(), nullable=True),
        sa.Column("created_at", _CALL_DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id", name="agent_call_messages_pkey"),
        sa.UniqueConstraint("tenant_id", "call_id", "sequence", name="agent_call_message_sequence_uq"),
        sa.UniqueConstraint("tenant_id", "call_id", "message_key_digest", name="agent_call_message_key_uq"),
    )


def downgrade() -> None:
    """Remove only the Call schema, preserving every predecessor table.

    Preconditions: no caller relies on retained Call history. Postconditions:
    the predecessor schema is restored; downgrading intentionally deletes all
    rows in these four new tables.
    """
    op.drop_table("agent_call_messages")
    op.drop_index("agent_call_context_created_idx", table_name="agent_calls")
    op.drop_index("agent_call_root_created_idx", table_name="agent_calls")
    op.drop_index("agent_call_parent_created_idx", table_name="agent_calls")
    op.drop_table("agent_calls")
    op.drop_index("agent_call_context_node_idx", table_name="agent_call_contexts")
    op.drop_index("agent_call_context_conversation_idx", table_name="agent_call_contexts")
    op.drop_table("agent_call_contexts")
    op.drop_index("agent_call_parent_ancestor_idx", table_name="agent_call_parent_runs")
    op.drop_index("agent_call_parent_root_idx", table_name="agent_call_parent_runs")
    op.drop_table("agent_call_parent_runs")
