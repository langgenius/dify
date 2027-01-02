"""Add the consolidated Agent Call and Composer candidate schema.

Revision ID: bcb16993f42e
Revises: f4073687493a
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from models.types import AdjustedJSON, StringUUID

revision = "bcb16993f42e"
down_revision = "f4073687493a"
branch_labels = None
depends_on = None

_CALL_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def upgrade() -> None:
    """Create the final feature schema from main while preserving existing records."""
    op.create_table(
        "agent_call_parent_runs",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("root_run_id", StringUUID(), nullable=False),
        sa.Column("parent_agent_id", StringUUID(), nullable=False),
        sa.Column("principal_kind", sa.String(32), nullable=False),
        sa.Column("principal_id", StringUUID(), nullable=False),
        sa.Column("surface", sa.String(32), nullable=False),
        sa.Column("deadline_at", _CALL_DATETIME, nullable=False),
        sa.Column("conversation_id", StringUUID(), nullable=True),
        sa.Column("workflow_run_id", StringUUID(), nullable=True),
        sa.Column("parent_node_execution_id", StringUUID(), nullable=True),
        sa.Column("parent_call_id", StringUUID(), nullable=True),
        sa.Column("closed_at", _CALL_DATETIME, nullable=True),
        sa.Column("config", AdjustedJSON(), nullable=True),
        sa.Column("native_run_id", StringUUID(), nullable=True),
        sa.Column("app_task_id", StringUUID(), nullable=True),
        sa.Column("source_message_id", StringUUID(), nullable=True),
        sa.Column("trace_run_id", StringUUID(), nullable=True),
        sa.Column("trace_invocation_id", StringUUID(), nullable=True),
        sa.Column("trace_capture_agent", sa.Boolean(), nullable=True),
        sa.Column("trace_capture_content", sa.Boolean(), nullable=True),
        sa.Column("output_sealed_at", _CALL_DATETIME, nullable=True),
        sa.PrimaryKeyConstraint("id", name="agent_call_parent_runs_pkey"),
    )
    op.create_index("agent_call_parent_root_idx", "agent_call_parent_runs", ["tenant_id", "root_run_id"])
    op.create_index("agent_call_parent_ancestor_idx", "agent_call_parent_runs", ["tenant_id", "parent_call_id"])
    op.create_index("agent_call_parent_native_run_uq", "agent_call_parent_runs", ["native_run_id"], unique=True)
    op.create_index("agent_call_parent_app_task_idx", "agent_call_parent_runs", ["tenant_id", "app_id", "app_task_id"])

    op.create_table(
        "agent_call_contexts",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("parent_agent_id", StringUUID(), nullable=False),
        sa.Column("principal_kind", sa.String(32), nullable=False),
        sa.Column("principal_id", StringUUID(), nullable=False),
        sa.Column("surface", sa.String(32), nullable=False),
        sa.Column("target_kind", sa.String(32), nullable=False),
        sa.Column("target_id", StringUUID(), nullable=False),
        sa.Column("conversation_id", StringUUID(), nullable=True),
        sa.Column("workflow_run_id", StringUUID(), nullable=True),
        sa.Column("parent_node_execution_id", StringUUID(), nullable=True),
        sa.Column("snapshot_id", sa.String(255), nullable=True),
        sa.Column("active_call_id", StringUUID(), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("last_checkpoint_call_id", StringUUID(), nullable=True),
        sa.Column("native_checkpoint_fingerprint", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name="agent_call_contexts_pkey"),
    )
    op.create_index(
        "agent_call_context_conversation_idx", "agent_call_contexts", ["tenant_id", "app_id", "conversation_id"]
    )
    op.create_index(
        "agent_call_context_node_idx",
        "agent_call_contexts",
        ["tenant_id", "workflow_run_id", "parent_node_execution_id"],
    )

    op.create_table(
        "agent_calls",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("parent_run_id", StringUUID(), nullable=False),
        sa.Column("root_run_id", StringUUID(), nullable=False),
        sa.Column("target_kind", sa.String(32), nullable=False),
        sa.Column("target_id", StringUUID(), nullable=False),
        sa.Column("idempotency_digest", sa.String(64), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("context_id", StringUUID(), nullable=True),
        sa.Column("context_generation", sa.Integer(), nullable=True),
        sa.Column("previous_call_id", StringUUID(), nullable=True),
        sa.Column("snapshot_id", sa.String(255), nullable=True),
        sa.Column("input_data", AdjustedJSON(), nullable=True),
        sa.Column("material_ids", AdjustedJSON(), nullable=False),
        sa.Column("dispatch_token", StringUUID(), nullable=True),
        sa.Column("execution_ref", sa.String(255), nullable=True),
        sa.Column("stop_requested_at", _CALL_DATETIME, nullable=True),
        sa.Column("stop_confirmed_at", _CALL_DATETIME, nullable=True),
        sa.Column("terminal_key", sa.String(255), nullable=True),
        sa.Column("terminal_fingerprint", sa.String(64), nullable=True),
        sa.Column("terminal_reason", sa.String(96), nullable=True),
        sa.Column("output_data", AdjustedJSON(), nullable=True),
        sa.Column("terminal_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_token", StringUUID(), nullable=True),
        sa.Column("delivery_offered_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_consumed_at", _CALL_DATETIME, nullable=True),
        sa.Column("delivery_checkpoint", sa.String(255), nullable=True),
        sa.Column("created_at", _CALL_DATETIME, nullable=False),
        sa.Column("output_format", sa.String(32), nullable=True),
        sa.Column("deadline_at", _CALL_DATETIME, nullable=True),
        sa.Column("wait_ended_at", _CALL_DATETIME, nullable=True),
        sa.Column("wait_ended_reason", sa.String(96), nullable=True),
        sa.Column("stop_requested_reason", sa.String(96), nullable=True),
        sa.Column("stop_confirmed_source", sa.String(96), nullable=True),
        sa.Column("last_execution_state", sa.String(96), nullable=True),
        sa.Column("terminal_message_sequence", sa.Integer(), nullable=True),
        sa.Column("dispatch_lease_until", _CALL_DATETIME, nullable=True),
        sa.Column("capacity_parent_call_id", StringUUID(), nullable=True),
        sa.Column("next_poll_at", _CALL_DATETIME, nullable=True),
        sa.Column("poll_token", StringUUID(), nullable=True),
        sa.Column("event_cursor", sa.String(255), nullable=True),
        sa.Column("cancel_dispatched_at", _CALL_DATETIME, nullable=True),
        sa.Column("external_supplement_sequence", sa.Integer(), nullable=True),
        sa.Column("log_input", AdjustedJSON(), nullable=True),
        sa.Column("log_output", AdjustedJSON(), nullable=True),
        sa.Column("task_name", sa.String(64), nullable=True),
        sa.Column("output_file_slots", AdjustedJSON(), nullable=True),
        sa.Column("input_closed_sequence", sa.Integer(), nullable=True),
        sa.Column("input_closed_at", _CALL_DATETIME, nullable=True),
        sa.PrimaryKeyConstraint("id", name="agent_calls_pkey"),
        sa.UniqueConstraint("tenant_id", "parent_run_id", "idempotency_digest", name="agent_call_admission_key_uq"),
    )
    op.create_index("agent_call_parent_created_idx", "agent_calls", ["tenant_id", "parent_run_id", "created_at"])
    op.create_index("agent_call_root_created_idx", "agent_calls", ["tenant_id", "root_run_id", "created_at"])
    op.create_index("agent_call_context_created_idx", "agent_calls", ["tenant_id", "context_id", "created_at"])
    op.create_index("agent_call_queue_order_idx", "agent_calls", ["tenant_id", "status", "created_at", "id"])
    op.create_index(
        "agent_call_borrower_idx", "agent_calls", ["tenant_id", "capacity_parent_call_id", "dispatch_lease_until"]
    )
    op.create_index("agent_call_poll_due_idx", "agent_calls", ["target_kind", "status", "next_poll_at", "id"])
    op.create_index(
        "agent_call_dispatch_due_idx", "agent_calls", ["target_kind", "status", "dispatch_lease_until", "id"]
    )

    op.create_table(
        "agent_call_messages",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("call_id", StringUUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("message_key", sa.String(255), nullable=False),
        sa.Column("message_key_digest", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", AdjustedJSON(), nullable=True),
        sa.Column("created_at", _CALL_DATETIME, nullable=False),
        sa.Column("material_ids", AdjustedJSON(), nullable=True),
        sa.Column("log_payload", AdjustedJSON(), nullable=True),
        sa.Column("question_seen_at", _CALL_DATETIME, nullable=True),
        sa.Column("question_sequence", sa.Integer(), nullable=True),
        sa.Column("unavailable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("id", name="agent_call_messages_pkey"),
        sa.UniqueConstraint("tenant_id", "call_id", "sequence", name="agent_call_message_sequence_uq"),
        sa.UniqueConstraint("tenant_id", "call_id", "message_key_digest", name="agent_call_message_key_uq"),
    )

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

    op.create_table(
        "composer_draft_revisions",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("scope", sa.String(48), nullable=False),
        sa.Column("revision", StringUUID(), nullable=False),
        sa.Column("managed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "scope"),
    )
    op.create_table(
        "composer_candidate_operations",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("scope", sa.String(48), nullable=False),
        sa.Column("account_id", StringUUID(), nullable=False),
        sa.Column("operation_digest", sa.String(64), nullable=False),
        sa.Column("candidate_agent_id", StringUUID(), nullable=False),
        sa.Column("candidate_kind", sa.String(32), nullable=False),
        sa.Column("expected_revision", sa.String(36), nullable=False),
        sa.Column("result_revision", StringUUID(), nullable=False),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "scope", "account_id", "operation_digest"),
    )

    # Leave the short, exclusive-lock changes to existing tables until last.
    # PostgreSQL builds the large index after this revision has been stamped.
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute("SET LOCAL lock_timeout = '2s'")
    op.add_column("workflow_runs", sa.Column("agent_calls_closed_at", sa.DateTime(), nullable=True))
    op.add_column("tool_files", sa.Column("agent_run_id", StringUUID(), nullable=True))
    if not postgres:
        op.create_index("tool_file_agent_run_idx", "tool_files", ["tenant_id", "agent_run_id"])
    op.add_column("application_trace_runs", sa.Column("call_capture_enabled", sa.Boolean(), nullable=True))
    op.add_column("application_trace_runs", sa.Column("call_capture_content", sa.Boolean(), nullable=True))
    op.add_column("application_trace_invocations", sa.Column("agent_call_id", StringUUID(), nullable=True))


def downgrade() -> None:
    """Return to main's schema and drop the data stored only by this revision."""
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute("SET LOCAL lock_timeout = '2s'")
    op.drop_column("application_trace_invocations", "agent_call_id")
    op.drop_column("application_trace_runs", "call_capture_content")
    op.drop_column("application_trace_runs", "call_capture_enabled")
    if not postgres:
        op.drop_index("tool_file_agent_run_idx", table_name="tool_files")
    op.drop_column("tool_files", "agent_run_id")
    op.drop_column("workflow_runs", "agent_calls_closed_at")

    op.drop_table("composer_candidate_operations")
    op.drop_table("composer_draft_revisions")
    op.drop_table("agent_call_execution_usage")
    op.drop_table("agent_call_files")
    op.drop_table("agent_call_messages")
    op.drop_table("agent_calls")
    op.drop_table("agent_call_contexts")
    op.drop_table("agent_call_parent_runs")
