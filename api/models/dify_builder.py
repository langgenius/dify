from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from libs.uuid_utils import uuidv7

from .base import TypeBase
from .types import AdjustedJSON, StringUUID


class BuilderRowIdentity:
    """Preserve ORM object identity instead of TypeBase's inherited dataclass equality."""

    __eq__ = object.__eq__
    __hash__ = object.__hash__
    __repr__ = object.__repr__


class DifyBuilderSession(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Session Model

    Durable state for a single dify-builder conversation: which app/tenant
    it belongs to, the entry mode it was started in, its current FSM state,
    and the `version` column used as the CAS counter for
    `Repository.compare_and_advance`.
    """

    __tablename__ = "dify_builder_sessions"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_session_pkey"),
        sa.Index("dify_builder_session_tenant_idx", "tenant_id"),
        sa.Index("dify_builder_session_app_idx", "app_id"),
    )

    # Allocation stays at INSERT; the repository can supply a domain ID before flush.
    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    app_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    owner_account_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    entry_mode: Mapped[str] = mapped_column(String(50), nullable=False)
    current_state: Mapped[str] = mapped_column(String(50), nullable=False)
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("1"), default=None)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        default=None,
    )


class DifyBuilderWorkflowWriter(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """One expiring command owner per tenant/App, independent of conversation history."""

    __tablename__ = "dify_builder_workflow_writers"
    __table_args__ = (sa.Index("builder_workflow_writer_session_idx", "session_id"),)
    tenant_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    app_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    token: Mapped[str] = mapped_column(String(255), nullable=False)
    generation: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DifyBuilderSessionCommit(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Session Commit Model

    One immutable row per session version, carrying the serialized
    `DifyBuilderContext` (`context`) as of that version. The latest commit by
    `version` for a given `session_id` is the session's current context.
    """

    __tablename__ = "dify_builder_session_commits"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_session_commit_pkey"),
        sa.Index("dify_builder_session_commit_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(50), nullable=False)
    context: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)
    actor: Mapped[str] = mapped_column(String(50), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderSnapshot(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Snapshot Model

    A content-addressed snapshot of a workflow graph (`hash` + `graph`)
    captured during a dify_builder session, referenced by checkpoints.
    """

    __tablename__ = "dify_builder_snapshots"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_snapshot_pkey"),
        sa.Index("dify_builder_snapshot_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    hash: Mapped[str] = mapped_column(String(255), nullable=False)
    graph: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderCheckpoint(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Checkpoint Model

    A named point in a dify_builder session's history (`state`) pinned to a
    `DifyBuilderSnapshot` (`snapshot_id`, no FK per house style).
    """

    __tablename__ = "dify_builder_checkpoints"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_checkpoint_pkey"),
        sa.Index("dify_builder_checkpoint_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    state: Mapped[str] = mapped_column(String(50), nullable=False)
    snapshot_id: Mapped[str] = mapped_column(StringUUID, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderRun(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Run Model

    A single execution (verify/publish/etc.) driven by the dify_builder, including
    per-node results and whether the row is `immutable` once finalized.
    """

    __tablename__ = "dify_builder_runs"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_run_pkey"),
        sa.Index("dify_builder_run_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    # Logical business task; NULL preserves legacy evidence without inventing lineage.
    origin_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    dify_run_id: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    per_node: Mapped[list[dict] | None] = mapped_column(AdjustedJSON, nullable=True, default=None)
    verification: Mapped[dict | None] = mapped_column(AdjustedJSON, nullable=True, default=None)
    culprit_node_id: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    # Launch-failure text captured when a verify run throws before any node runs.
    error: Mapped[str | None] = mapped_column(sa.Text, nullable=True, default=None)
    inputs_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    tokens: Mapped[int | None] = mapped_column(sa.Integer, nullable=True, default=None)
    elapsed_ms: Mapped[int | None] = mapped_column(sa.Integer, nullable=True, default=None)
    immutable: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("false"), default=None)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderFixIntent(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """Independent intake: preparing a Fix never advances an active Session CAS."""

    __tablename__ = "dify_builder_fix_intents"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_fix_intent_pkey"),
        sa.UniqueConstraint("session_id", "client_action_id", name="builder_fix_intent_action_unique"),
        sa.UniqueConstraint("session_id", "decision_id", name="builder_fix_intent_decision_unique"),
        sa.Index("builder_fix_intent_owner_idx", "tenant_id", "owner_account_id", "app_id", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    owner_account_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    app_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    target_task_id: Mapped[str] = mapped_column(String(255), nullable=False)
    client_action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)
    model_config: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    decision_id: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
    decision_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    enqueue: Mapped[str] = mapped_column(String(16), nullable=False, default="unreserved")
    command_id: Mapped[str | None] = mapped_column(StringUUID, nullable=True, default=None)
    activated_version: Mapped[int | None] = mapped_column(sa.Integer, nullable=True, default=None)
    response: Mapped[dict | None] = mapped_column(AdjustedJSON, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderConversationItem(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Conversation Item Model

    One ordered message/event (`seq`) in a dify_builder session's conversation
    log. `(session_id, seq)` is unique — the DB is the seq-authority.
    """

    __tablename__ = "dify_builder_conversation_items"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_conversation_item_pkey"),
        sa.UniqueConstraint("session_id", "seq", name="dify_builder_conversation_item_session_seq_key"),
        sa.Index("dify_builder_conversation_item_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    seq: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)
    at_version: Mapped[int] = mapped_column(sa.Integer, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )


class DifyBuilderTestInput(BuilderRowIdentity, TypeBase, kw_only=True, eq=False, repr=False):
    """
    DifyBuilder Test Input Model

    A saved set of workflow test inputs (`inputs`) captured during a dify_builder
    session, keyed to the workflow's start-schema shape (`start_schema_hash`)
    so stale inputs can be detected.
    """

    __tablename__ = "dify_builder_test_inputs"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="dify_builder_test_input_pkey"),
        sa.Index("dify_builder_test_input_session_idx", "session_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, insert_default=lambda: str(uuidv7()), default=None)
    session_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    inputs: Mapped[dict] = mapped_column(AdjustedJSON, nullable=False)
    start_schema_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    http_fixtures: Mapped[dict | None] = mapped_column(AdjustedJSON, nullable=True, default=None)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), default=None
    )
