"""Install the Dify Builder schema after the main migration history.

Revision ID: 430a56d97885
Revises: f8b6e2c4a901
Create Date: 2026-11-23 11:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

from models.types import AdjustedJSON, LongText, StringUUID

revision = "430a56d97885"
down_revision = "f8b6e2c4a901"
branch_labels = None
depends_on = None


def _create_builder_storage() -> None:
    """Install Builder sessions, runs, conversation history and saved test inputs in the Builder migration."""
    op.create_table(
        "dify_builder_sessions",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("owner_account_id", StringUUID(), nullable=False),
        sa.Column("entry_mode", sa.String(length=50), nullable=False),
        sa.Column("current_state", sa.String(length=50), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_session_pkey"),
    )
    op.create_index("dify_builder_session_tenant_idx", "dify_builder_sessions", ["tenant_id"])
    op.create_index("dify_builder_session_app_idx", "dify_builder_sessions", ["app_id"])

    op.create_table(
        "dify_builder_session_commits",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=50), nullable=False),
        sa.Column("context", AdjustedJSON(), nullable=False),
        sa.Column("actor", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_session_commit_pkey"),
    )
    op.create_index("dify_builder_session_commit_session_idx", "dify_builder_session_commits", ["session_id"])

    op.create_table(
        "dify_builder_snapshots",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("hash", sa.String(length=255), nullable=False),
        sa.Column("graph", AdjustedJSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_snapshot_pkey"),
    )
    op.create_index("dify_builder_snapshot_session_idx", "dify_builder_snapshots", ["session_id"])

    op.create_table(
        "dify_builder_checkpoints",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("state", sa.String(length=50), nullable=False),
        sa.Column("snapshot_id", StringUUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_checkpoint_pkey"),
    )
    op.create_index("dify_builder_checkpoint_session_idx", "dify_builder_checkpoints", ["session_id"])

    op.create_table(
        "dify_builder_runs",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("kind", sa.String(length=50), nullable=False),
        sa.Column("dify_run_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("per_node", AdjustedJSON(), nullable=True),
        sa.Column("culprit_node_id", sa.String(length=255), nullable=True),
        sa.Column("inputs_ref", sa.String(length=255), nullable=True),
        sa.Column("tokens", sa.Integer(), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("immutable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("verification", AdjustedJSON(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="dify_builder_run_pkey"),
    )
    op.create_index("dify_builder_run_session_idx", "dify_builder_runs", ["session_id"])

    op.create_table(
        "dify_builder_conversation_items",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=50), nullable=False),
        sa.Column("payload", AdjustedJSON(), nullable=False),
        sa.Column("at_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_conversation_item_pkey"),
        sa.UniqueConstraint("session_id", "seq", name="dify_builder_conversation_item_session_seq_key"),
    )
    op.create_index("dify_builder_conversation_item_session_idx", "dify_builder_conversation_items", ["session_id"])

    op.create_table(
        "dify_builder_test_inputs",
        sa.Column("id", StringUUID(), nullable=False),
        sa.Column("session_id", StringUUID(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("inputs", AdjustedJSON(), nullable=False),
        sa.Column("start_schema_hash", sa.String(length=255), nullable=False),
        sa.Column("http_fixtures", AdjustedJSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dify_builder_test_input_pkey"),
    )
    op.create_index("dify_builder_test_input_session_idx", "dify_builder_test_inputs", ["session_id"])


def _drop_builder_storage() -> None:
    """Remove Builder sessions, runs, conversation history and saved test inputs in the Builder migration."""
    op.drop_index("dify_builder_test_input_session_idx", table_name="dify_builder_test_inputs")
    op.drop_table("dify_builder_test_inputs")

    op.drop_index("dify_builder_conversation_item_session_idx", table_name="dify_builder_conversation_items")
    op.drop_table("dify_builder_conversation_items")

    op.drop_index("dify_builder_run_session_idx", table_name="dify_builder_runs")
    op.drop_table("dify_builder_runs")

    op.drop_index("dify_builder_checkpoint_session_idx", table_name="dify_builder_checkpoints")
    op.drop_table("dify_builder_checkpoints")

    op.drop_index("dify_builder_snapshot_session_idx", table_name="dify_builder_snapshots")
    op.drop_table("dify_builder_snapshots")

    op.drop_index("dify_builder_session_commit_session_idx", table_name="dify_builder_session_commits")
    op.drop_table("dify_builder_session_commits")

    op.drop_index("dify_builder_session_app_idx", table_name="dify_builder_sessions")
    op.drop_index("dify_builder_session_tenant_idx", table_name="dify_builder_sessions")
    op.drop_table("dify_builder_sessions")


def _create_cognition_policies() -> None:
    """Install workspace Builder cognition policies and their revisions in the Builder migration."""
    op.create_table(
        "dify_builder_cognition_policies",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("policy", sa.JSON(), nullable=False),
        sa.Column("updated_by", StringUUID(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name="builder_cognition_policy_pkey"),
        sa.CheckConstraint("revision > 0", name="builder_cognition_policy_revision"),
    )


def _drop_cognition_policies() -> None:
    """Remove workspace Builder cognition policies and their revisions in the Builder migration."""
    op.drop_table("dify_builder_cognition_policies")


def _create_material_receipts() -> None:
    """Install conversation-local Builder input and attachment receipts in the Builder migration."""
    op.create_table(
        "dify_builder_material",
        sa.Column("id", StringUUID, nullable=False),
        sa.Column("tenant_id", StringUUID, nullable=False),
        sa.Column("owner_account_id", StringUUID, nullable=False),
        sa.Column("app_id", StringUUID, nullable=False),
        sa.Column("session_id", StringUUID, nullable=False),
        sa.Column("task_id", sa.String(255), nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("client_turn_id", sa.String(128), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("text", LongText, nullable=False),
        sa.Column("uploads", AdjustedJSON, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("test_candidate", sa.Boolean, nullable=False),
        sa.Column("consumed_version", sa.Integer, nullable=True),
        sa.PrimaryKeyConstraint("id", name="dify_builder_material_pkey"),
        sa.UniqueConstraint("session_id", "client_turn_id", name="builder_material_turn_unique"),
        sa.UniqueConstraint("session_id", "seq", name="builder_material_seq_unique"),
    )
    op.create_index(
        "builder_material_owner_idx", "dify_builder_material", ["tenant_id", "owner_account_id", "app_id", "session_id"]
    )


def _drop_material_receipts() -> None:
    """Remove conversation-local Builder input and attachment receipts in the Builder migration."""
    op.drop_index("builder_material_owner_idx", table_name="dify_builder_material")
    op.drop_table("dify_builder_material")


def _create_workflow_writers() -> None:
    """Install workflow writer fences in the Builder migration."""
    op.create_table(
        "dify_builder_workflow_writers",
        sa.Column("tenant_id", StringUUID, nullable=False),
        sa.Column("app_id", StringUUID, nullable=False),
        sa.Column("session_id", StringUUID, nullable=False),
        sa.Column("token", sa.String(255), nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "app_id", name="builder_workflow_writer_pkey"),
    )
    op.create_index("builder_workflow_writer_session_idx", "dify_builder_workflow_writers", ["session_id"])


def _drop_workflow_writers() -> None:
    """Remove workflow writer fences in the Builder migration."""
    op.drop_index("builder_workflow_writer_session_idx", table_name="dify_builder_workflow_writers")
    op.drop_table("dify_builder_workflow_writers")


def _create_fix_intents() -> None:
    """Install durable Fix intents and the originating run task reference in the Builder migration."""
    op.add_column("dify_builder_runs", sa.Column("origin_task_id", sa.String(255), nullable=True))
    op.create_table(
        "dify_builder_fix_intents",
        sa.Column("id", StringUUID, nullable=False),
        sa.Column("tenant_id", StringUUID, nullable=False),
        sa.Column("owner_account_id", StringUUID, nullable=False),
        sa.Column("app_id", StringUUID, nullable=False),
        sa.Column("session_id", StringUUID, nullable=False),
        sa.Column("target_task_id", sa.String(255), nullable=False),
        sa.Column("client_action_id", sa.String(128), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("source", AdjustedJSON, nullable=False),
        sa.Column("model_config", AdjustedJSON, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("decision_id", sa.String(128), nullable=True),
        sa.Column("decision_kind", sa.String(32), nullable=True),
        sa.Column("enqueue", sa.String(16), nullable=False),
        sa.Column("command_id", StringUUID, nullable=True),
        sa.Column("activated_version", sa.Integer, nullable=True),
        sa.Column("response", AdjustedJSON, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("id", name="dify_builder_fix_intent_pkey"),
        sa.UniqueConstraint("session_id", "client_action_id", name="builder_fix_intent_action_unique"),
        sa.UniqueConstraint("session_id", "decision_id", name="builder_fix_intent_decision_unique"),
    )
    op.create_index(
        "builder_fix_intent_owner_idx",
        "dify_builder_fix_intents",
        ["tenant_id", "owner_account_id", "app_id", "session_id"],
    )


def _drop_fix_intents() -> None:
    """Remove durable Fix intents and the originating run task reference in the Builder migration."""
    op.drop_index("builder_fix_intent_owner_idx", table_name="dify_builder_fix_intents")
    op.drop_table("dify_builder_fix_intents")
    op.drop_column("dify_builder_runs", "origin_task_id")


def upgrade() -> None:
    """Install the Builder storage used for draft generation and debugging."""
    _create_builder_storage()
    _create_cognition_policies()
    _create_material_receipts()
    _create_workflow_writers()
    _create_fix_intents()


def downgrade() -> None:
    """Remove Builder storage from a quiesced database and restore the main schema."""
    _drop_fix_intents()
    _drop_workflow_writers()
    _drop_material_receipts()
    _drop_cognition_policies()
    _drop_builder_storage()
