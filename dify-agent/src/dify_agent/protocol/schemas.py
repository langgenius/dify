"""Data-only HTTP protocol for native Pydantic AI module runs.

Composition names resolve through a server-owned registry. Each module receives
current JSON Config and restored JSON State through deps.layers[name]; Config
and live services are never persisted. Snapshot v2 is keyed by name and has no
ordering or generic lifecycle state. Terminal events include a state snapshot
after native capability cleanup on success, failure and cancellation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, ClassVar, Final, Literal, TypeAlias

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_ai.messages import AgentStreamEvent

from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot, tool_call_digest


DIFY_AGENT_MODEL_LAYER_ID: Final[str] = "llm"
DIFY_AGENT_HISTORY_LAYER_ID: Final[str] = "history"
DIFY_AGENT_OUTPUT_LAYER_ID: Final[str] = "output"
AgentCallInputGapReason = Literal["parent_input_timeout", "parent_input_unavailable", "parent_input_unconfirmed"]
RunStatus = Literal["running", "succeeded", "failed", "cancelled"]
RunEventType = Literal[
    "run_started",
    "pydantic_ai_event",
    "run_succeeded",
    "run_failed",
    "run_cancelled",
]


class RunFailureType(StrEnum):
    """Stable machine-readable categories for failed Dify Agent runs.

    Run-limit failures cover Dify Agent's model-request budget and run wall-clock
    deadline; provider and model-request timeouts retain their own error category.
    ``BINDING_LOST`` identifies an unavailable retained execution environment.
    ``MODEL_INVOKE_*`` groups closed model-runtime failures across direct and
    delegated ``agent_call_child`` runs, including distinct model-not-found,
    quota-exceeded, rate-limit, and model-timeout categories. Open-ended
    provider, knowledge retrieval, and internal scheduler failures remain
    unclassified (``None``), with diagnostics in ``error``.
    """

    AGENT_RUN_LIMIT_EXCEEDED = "agent_run_limit_exceeded"
    BINDING_LOST = "binding_lost"
    MODEL_INVOKE_AUTHORIZATION_ERROR = "model_invoke_authorization_error"
    MODEL_INVOKE_BAD_REQUEST_ERROR = "model_invoke_bad_request_error"
    MODEL_INVOKE_CONNECTION_ERROR = "model_invoke_connection_error"
    MODEL_INVOKE_MODEL_NOT_FOUND_ERROR = "model_invoke_model_not_found_error"
    MODEL_INVOKE_QUOTA_EXCEEDED_ERROR = "model_invoke_quota_exceeded_error"
    MODEL_INVOKE_RATE_LIMIT_ERROR = "model_invoke_rate_limit_error"
    MODEL_INVOKE_SERVER_UNAVAILABLE_ERROR = "model_invoke_server_unavailable_error"
    MODEL_INVOKE_TIMEOUT_ERROR = "model_invoke_timeout_error"


def utc_now() -> datetime:
    """Return the timezone-aware timestamp format used by public schemas."""
    return datetime.now(timezone.utc)


class RunLayerSpec(BaseModel):
    """One registered module and its current JSON configuration."""

    name: str = Field(min_length=1)
    config: dict[str, JsonValue] = Field(default_factory=dict)
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class RunComposition(BaseModel):
    """Module configuration; instruction order is not a public contract."""

    schema_version: Literal[2] = 2
    layers: list[RunLayerSpec]
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class CreateRunRequest(BaseModel):
    """Create a run using current Config and an optional state-only snapshot.

    The model slot is named llm; history and output are optional reserved slots.
    Product binding/workspace lifecycle and state storage are owned by the API caller.
    Native capabilities always release operation resources at run exit.
    Explicit initial tool reservations continue a caller-owned execution quota;
    ordinary runs restoring only session state start with fresh reservations.

    An optional nonblank idempotency key is preserved verbatim. Within run
    retention, the same key and normalized request (excluding the key) replay
    the original run and its current status; a different request conflicts.
    """

    composition: RunComposition
    idempotency_key: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    session_snapshot: SessionSnapshot | None = None
    initial_tool_call_limits: dict[str, ToolCallLimitSnapshot] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    @field_validator("initial_tool_call_limits")
    @classmethod
    def validate_initial_tool_call_limits(
        cls, value: dict[str, ToolCallLimitSnapshot]
    ) -> dict[str, ToolCallLimitSnapshot]:
        """Require one detached, valid snapshot per inherited tool identity."""
        validated: dict[str, ToolCallLimitSnapshot] = {}
        for digest, snapshot in value.items():
            if digest != tool_call_digest(snapshot.tool_identity):
                raise ValueError("initial tool call limit key must match the tool identity digest")
            # A frozen snapshot still contains a mutable call_ids mapping.
            # Revalidate instances supplied by in-process callers as well as JSON.
            validated[digest] = ToolCallLimitSnapshot.model_validate(snapshot.model_dump())
        return validated

    @field_validator("idempotency_key")
    @classmethod
    def idempotency_key_must_not_be_blank(cls, value: str | None) -> str | None:
        """Reject blank keys without changing nonblank caller-provided keys."""
        if value is not None and not value.strip():
            raise ValueError("idempotency_key must not be blank")
        return value


class CancelRunRequest(BaseModel):
    """Request body for cancelling a run.

    Runtime cancellation is intentionally a separate protocol operation from
    failed execution so API callers can distinguish user/operator cancellation
    from model, tool, or infrastructure failures.
    """

    reason: str | None = None
    message: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class CreateRunResponse(BaseModel):
    """Accepted run id and current status, including completed idempotent replays."""

    run_id: str
    status: RunStatus

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class CancelRunResponse(BaseModel):
    """Response returned after a cancel request is accepted."""

    run_id: str
    status: Literal["cancelled"]

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class RunStatusResponse(BaseModel):
    """Current server-side status for one run."""

    run_id: str
    status: RunStatus
    created_at: datetime
    updated_at: datetime
    error: str | None = None
    error_type: RunFailureType | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class EmptyRunEventData(BaseModel):
    """Typed empty payload for lifecycle events that carry no extra data."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class AgentRunUsage(BaseModel):
    """Complete model usage reported for one Agent run.

    Pricing fields default to zero so events from older Agent backend versions that contain only
    token counts remain valid when a new consumer replays persisted Redis streams.
    """

    prompt_tokens: int = 0
    prompt_unit_price: Decimal = Decimal(0)
    prompt_price_unit: Decimal = Decimal(0)
    prompt_price: Decimal = Decimal(0)
    completion_tokens: int = 0
    completion_unit_price: Decimal = Decimal(0)
    completion_price_unit: Decimal = Decimal(0)
    completion_price: Decimal = Decimal(0)
    total_tokens: int = 0
    total_price: Decimal = Decimal(0)
    currency: str = "USD"
    latency: float = 0.0
    time_to_first_token: float | None = None
    time_to_generate: float | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _derive_total_tokens(self) -> AgentRunUsage:
        if self.total_tokens == 0 and (self.prompt_tokens > 0 or self.completion_tokens > 0):
            self.total_tokens = self.prompt_tokens + self.completion_tokens
        return self


class RunSucceededEventData(BaseModel):
    """Terminal final output and state captured after capability cleanup."""

    output: JsonValue
    session_snapshot: SessionSnapshot
    usage: AgentRunUsage | None = None
    agent_call_input_gap_reason: AgentCallInputGapReason | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class RunFailedEventData(BaseModel):
    """Terminal failure payload shown to polling and SSE consumers.

    ``error_type=None`` leaves a failure unclassified; diagnostic details remain
    in ``error`` and must not be interpreted as machine-readable categories.
    """

    error: str
    error_type: RunFailureType | None = None
    session_snapshot: SessionSnapshot | None = None
    usage: AgentRunUsage | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class RunCancelledEventData(BaseModel):
    """Terminal cancellation payload for explicit user/operator cancellation."""

    reason: str | None = None
    message: str | None = None
    session_snapshot: SessionSnapshot | None = None
    usage: AgentRunUsage | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class BaseRunEvent(BaseModel):
    """Shared append-only event envelope visible through polling and SSE."""

    id: str | None = None
    run_id: str
    created_at: datetime = Field(default_factory=utc_now)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class RunStartedEvent(BaseRunEvent):
    """Run lifecycle event emitted before runtime execution starts."""

    type: Literal["run_started"] = "run_started"
    data: EmptyRunEventData = Field(default_factory=EmptyRunEventData)


class PydanticAIStreamRunEvent(BaseRunEvent):
    """Pydantic AI stream event with optional Dify Agent semantic annotations."""

    type: Literal["pydantic_ai_event"] = "pydantic_ai_event"
    # Keep runtime validation against Pydantic AI's event union while exposing
    # its evolving payload as a generic object in OpenAPI. New event variants
    # can otherwise produce schemas that FastAPI's OpenAPI model cannot validate.
    data: Annotated[AgentStreamEvent, WithJsonSchema({"type": "object", "additionalProperties": True})]
    agent_message_delta: str | None = None


class RunSucceededEvent(BaseRunEvent):
    """Terminal success event carrying the complete successful run result."""

    type: Literal["run_succeeded"] = "run_succeeded"
    data: RunSucceededEventData
    # Empty summaries are omitted so legacy terminal event bytes remain unchanged.
    tool_call_limits: dict[str, ToolCallLimitSnapshot] = Field(default_factory=dict, exclude_if=lambda value: not value)


class RunFailedEvent(BaseRunEvent):
    """Terminal failure event atomically committed with the failed run status."""

    type: Literal["run_failed"] = "run_failed"
    data: RunFailedEventData
    # Empty summaries are omitted so legacy terminal event bytes remain unchanged.
    tool_call_limits: dict[str, ToolCallLimitSnapshot] = Field(default_factory=dict, exclude_if=lambda value: not value)


class RunCancelledEvent(BaseRunEvent):
    """Terminal cancellation event emitted after an explicit cancel request."""

    type: Literal["run_cancelled"] = "run_cancelled"
    data: RunCancelledEventData = Field(default_factory=RunCancelledEventData)
    # Empty summaries are omitted so legacy terminal event bytes remain unchanged.
    tool_call_limits: dict[str, ToolCallLimitSnapshot] = Field(default_factory=dict, exclude_if=lambda value: not value)


RunEvent: TypeAlias = Annotated[
    RunStartedEvent | PydanticAIStreamRunEvent | RunSucceededEvent | RunFailedEvent | RunCancelledEvent,
    Field(discriminator="type"),
]
RUN_EVENT_ADAPTER: TypeAdapter[RunEvent] = TypeAdapter(RunEvent)


class RunEventsResponse(BaseModel):
    """Cursor-paginated event log response."""

    run_id: str
    events: list[RunEvent]
    next_cursor: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


__all__ = [
    "BaseRunEvent",
    "AgentCallInputGapReason",
    "AgentRunUsage",
    "CancelRunRequest",
    "CancelRunResponse",
    "CreateRunRequest",
    "CreateRunResponse",
    "DIFY_AGENT_HISTORY_LAYER_ID",
    "DIFY_AGENT_MODEL_LAYER_ID",
    "DIFY_AGENT_OUTPUT_LAYER_ID",
    "EmptyRunEventData",
    "PydanticAIStreamRunEvent",
    "RUN_EVENT_ADAPTER",
    "RunCancelledEvent",
    "RunCancelledEventData",
    "RunComposition",
    "RunEvent",
    "RunEventType",
    "RunEventsResponse",
    "RunFailedEvent",
    "RunFailedEventData",
    "RunFailureType",
    "RunStartedEvent",
    "RunStatus",
    "RunStatusResponse",
    "RunSucceededEvent",
    "RunSucceededEventData",
    "RunLayerSpec",
    "SessionSnapshot",
    "utc_now",
]
