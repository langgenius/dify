"""Durable Agent Call ownership, continuation claims and delivery records.

Historical identifiers are soft references. Repositories enforce the trusted
tenant and Parent owner chain within the same transaction as conditional writes.
JSON values are immutable snapshots; an absent SQL value and JSON null must not
be used to infer whether a Call has reached a terminal state.
"""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from pydantic import JsonValue
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from libs.datetime_utils import naive_utc_now
from models.base import TypeBase
from models.types import AdjustedJSON, StringUUID

_CALL_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


class AgentCallParentRun(TypeBase, kw_only=True):
    """Persist the actual Parent execution and serialize its lifecycle writes."""

    __tablename__ = "agent_call_parent_runs"
    __table_args__ = (
        sa.Index("agent_call_parent_native_run_uq", "native_run_id", unique=True),
        sa.Index("agent_call_parent_root_idx", "tenant_id", "root_run_id"),
        sa.Index("agent_call_parent_ancestor_idx", "tenant_id", "parent_call_id"),
        sa.Index("agent_call_parent_app_task_idx", "tenant_id", "app_id", "app_task_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(StringUUID)
    app_id: Mapped[str] = mapped_column(StringUUID)
    root_run_id: Mapped[str] = mapped_column(StringUUID)
    parent_agent_id: Mapped[str] = mapped_column(StringUUID)
    principal_kind: Mapped[str] = mapped_column(sa.String(32))
    principal_id: Mapped[str] = mapped_column(StringUUID)
    surface: Mapped[str] = mapped_column(sa.String(32))
    deadline_at: Mapped[datetime] = mapped_column(_CALL_DATETIME)
    conversation_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    workflow_run_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    parent_node_execution_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    parent_call_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    closed_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    # The model may submit its output before the API checkpoints the run and closes descendants.
    output_sealed_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    config: Mapped[dict[str, JsonValue] | None] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    native_run_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    app_task_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    source_message_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    trace_run_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    trace_invocation_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    trace_capture_agent: Mapped[bool | None] = mapped_column(sa.Boolean, default=None)
    trace_capture_content: Mapped[bool | None] = mapped_column(sa.Boolean, default=None)


class AgentCallContext(TypeBase, kw_only=True):
    """Keep a stable child snapshot and fence its single active continuation."""

    __tablename__ = "agent_call_contexts"
    __table_args__ = (
        sa.Index("agent_call_context_conversation_idx", "tenant_id", "app_id", "conversation_id"),
        sa.Index("agent_call_context_node_idx", "tenant_id", "workflow_run_id", "parent_node_execution_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(StringUUID)
    app_id: Mapped[str] = mapped_column(StringUUID)
    parent_agent_id: Mapped[str] = mapped_column(StringUUID)
    principal_kind: Mapped[str] = mapped_column(sa.String(32))
    principal_id: Mapped[str] = mapped_column(StringUUID)
    surface: Mapped[str] = mapped_column(sa.String(32))
    target_kind: Mapped[str] = mapped_column(sa.String(32))
    target_id: Mapped[str] = mapped_column(StringUUID)
    conversation_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    workflow_run_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    parent_node_execution_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    snapshot_id: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    active_call_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    generation: Mapped[int] = mapped_column(sa.Integer, default=0)
    last_checkpoint_call_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    native_checkpoint_fingerprint: Mapped[str | None] = mapped_column(sa.String(64), default=None)


class AgentCall(TypeBase, kw_only=True):
    """Persist one accepted Call and distinguish stored, offered and acked output."""

    __tablename__ = "agent_calls"
    __table_args__ = (
        sa.UniqueConstraint("tenant_id", "parent_run_id", "idempotency_digest", name="agent_call_admission_key_uq"),
        sa.Index("agent_call_parent_created_idx", "tenant_id", "parent_run_id", "created_at"),
        sa.Index("agent_call_root_created_idx", "tenant_id", "root_run_id", "created_at"),
        sa.Index("agent_call_context_created_idx", "tenant_id", "context_id", "created_at"),
        sa.Index("agent_call_queue_order_idx", "tenant_id", "status", "created_at", "id"),
        sa.Index("agent_call_borrower_idx", "tenant_id", "capacity_parent_call_id", "dispatch_lease_until"),
        sa.Index("agent_call_poll_due_idx", "target_kind", "status", "next_poll_at", "id"),
        sa.Index("agent_call_dispatch_due_idx", "target_kind", "status", "dispatch_lease_until", "id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(StringUUID)
    parent_run_id: Mapped[str] = mapped_column(StringUUID)
    root_run_id: Mapped[str] = mapped_column(StringUUID)
    target_kind: Mapped[str] = mapped_column(sa.String(32))
    target_id: Mapped[str] = mapped_column(StringUUID)
    idempotency_digest: Mapped[str] = mapped_column(sa.String(64))
    request_fingerprint: Mapped[str] = mapped_column(sa.String(64))
    status: Mapped[str] = mapped_column(sa.String(32))
    # Only named temporary Calls carry a label. Legacy and unnamed Calls retain NULL.
    task_name: Mapped[str | None] = mapped_column(sa.String(64), default=None, repr=False)
    context_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    context_generation: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    previous_call_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    snapshot_id: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    input_data: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    log_input: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    output_format: Mapped[str | None] = mapped_column(sa.String(32), default=None)
    # Ordered output positions only. AgentCallFile remains the authority for file delivery.
    output_file_slots: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(
        AdjustedJSON(), nullable=True, default=None, repr=False
    )
    material_ids: Mapped[list[str]] = mapped_column(AdjustedJSON(), default_factory=list, repr=False)
    dispatch_token: Mapped[str | None] = mapped_column(StringUUID, default=None)
    execution_ref: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    stop_requested_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    stop_confirmed_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    stop_requested_reason: Mapped[str | None] = mapped_column(sa.String(96), default=None)
    stop_confirmed_source: Mapped[str | None] = mapped_column(sa.String(96), default=None)
    last_execution_state: Mapped[str | None] = mapped_column(sa.String(96), default=None)
    deadline_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    wait_ended_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    wait_ended_reason: Mapped[str | None] = mapped_column(sa.String(96), default=None)
    dispatch_lease_until: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    capacity_parent_call_id: Mapped[str | None] = mapped_column(StringUUID, default=None)
    next_poll_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    poll_token: Mapped[str | None] = mapped_column(StringUUID, default=None)
    event_cursor: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    external_supplement_sequence: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    # The timestamp seals native input before terminal publication. A positive
    # sequence additionally identifies a question that closed with a gap.
    input_closed_sequence: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    input_closed_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    cancel_dispatched_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    terminal_key: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    terminal_message_sequence: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    terminal_fingerprint: Mapped[str | None] = mapped_column(sa.String(64), default=None)
    terminal_reason: Mapped[str | None] = mapped_column(sa.String(96), default=None)
    output_data: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    log_output: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    terminal_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    delivery_token: Mapped[str | None] = mapped_column(StringUUID, default=None)
    delivery_offered_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    delivery_consumed_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    delivery_checkpoint: Mapped[str | None] = mapped_column(sa.String(255), default=None)
    created_at: Mapped[datetime] = mapped_column(_CALL_DATETIME, default_factory=naive_utc_now)


class AgentCallMessage(TypeBase, kw_only=True):
    """Append one ordered, idempotent message or event without rewriting history."""

    __tablename__ = "agent_call_messages"
    __table_args__ = (
        sa.UniqueConstraint("tenant_id", "call_id", "sequence", name="agent_call_message_sequence_uq"),
        sa.UniqueConstraint("tenant_id", "call_id", "message_key_digest", name="agent_call_message_key_uq"),
    )

    id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(StringUUID)
    call_id: Mapped[str] = mapped_column(StringUUID)
    sequence: Mapped[int] = mapped_column(sa.Integer)
    message_key: Mapped[str] = mapped_column(sa.String(255))
    message_key_digest: Mapped[str] = mapped_column(sa.String(64))
    fingerprint: Mapped[str] = mapped_column(sa.String(64))
    kind: Mapped[str] = mapped_column(sa.String(32))
    payload: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    log_payload: Mapped[JsonValue] = mapped_column(AdjustedJSON(), nullable=True, default=None, repr=False)
    material_ids: Mapped[list[str] | None] = mapped_column(AdjustedJSON(), default=None, repr=False)
    question_seen_at: Mapped[datetime | None] = mapped_column(_CALL_DATETIME, default=None)
    question_sequence: Mapped[int | None] = mapped_column(sa.Integer, default=None)
    unavailable: Mapped[bool] = mapped_column(sa.Boolean, default=False, server_default=sa.false())
    created_at: Mapped[datetime] = mapped_column(_CALL_DATETIME, default_factory=naive_utc_now)


class AgentCallFile(TypeBase, kw_only=True):
    """Associate a durable ToolFile with the Call that delivered it."""

    __tablename__ = "agent_call_files"
    __table_args__ = (
        sa.UniqueConstraint("tenant_id", "call_id", "file_id", name="agent_call_file_owner_uq"),
        sa.Index("agent_call_file_lookup_idx", "tenant_id", "file_id"),
    )

    id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(StringUUID)
    call_id: Mapped[str] = mapped_column(StringUUID)
    file_id: Mapped[str] = mapped_column(StringUUID)
    name: Mapped[str] = mapped_column(sa.String(255))
    mime_type: Mapped[str] = mapped_column(sa.String(255))
    size: Mapped[int] = mapped_column(sa.Integer)
    source_url: Mapped[str | None] = mapped_column(sa.String(2048), default=None)
    created_at: Mapped[datetime] = mapped_column(_CALL_DATETIME, default_factory=naive_utc_now)


class AgentCallExecutionUsage(TypeBase, kw_only=True):
    """Observed Native usage for one underlying execution, independent of charging."""

    __tablename__ = "agent_call_execution_usage"

    tenant_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    execution_id: Mapped[str] = mapped_column(StringUUID, primary_key=True)
    call_id: Mapped[str] = mapped_column(StringUUID)
    prompt_tokens: Mapped[int] = mapped_column(sa.BigInteger)
    completion_tokens: Mapped[int] = mapped_column(sa.BigInteger)
    total_tokens: Mapped[int] = mapped_column(sa.BigInteger)
    cost: Mapped[Decimal | None] = mapped_column(sa.Numeric(38, 18), default=None)
    currency: Mapped[str | None] = mapped_column(sa.String(16), default=None)
