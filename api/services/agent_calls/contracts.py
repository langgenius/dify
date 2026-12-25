from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import JsonValue


class ParentSurface(StrEnum):
    AGENT_APP = "agent_app"
    WORKFLOW = "workflow"


class PrincipalKind(StrEnum):
    ACCOUNT = "account"
    END_USER = "end_user"


class ParentEntryPoint(StrEnum):
    SERVICE_API = "service-api"
    MCP = "mcp"
    OPENAPI = "openapi"
    WEB_APP = "web-app"
    TRIGGER = "trigger"


class TargetKind(StrEnum):
    DIFY = "dify"
    TEMPORARY = "temporary"
    EXTERNAL = "external"


def native_call_idempotency_key(target_kind: TargetKind, call_id: str) -> str:
    """Use the same server-owned identity for a Native submission and read-only recovery."""
    match target_kind:
        case TargetKind.DIFY:
            return f"agent-call-native:{call_id}"
        case TargetKind.TEMPORARY:
            return f"agent-call-temporary:{call_id}"
        case _:
            raise ValueError("External Calls do not use native admissions")


class CallStatus(StrEnum):
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"
    NOT_EXECUTED = "not_executed"
    OUTCOME_UNKNOWN = "outcome_unknown"
    STOP_UNCONFIRMED = "stop_unconfirmed"


class MessageKind(StrEnum):
    SUPPLEMENT = "supplement"
    PROGRESS = "progress"
    NEEDS_INPUT = "needs_input"


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON_OBJECT = "json_object"
    JSON_ARRAY = "json_array"
    NUMBER = "number"
    BOOLEAN = "boolean"


_FENCED_JSON_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.IGNORECASE | re.DOTALL)


def output_format_instruction(output_format: OutputFormat | None) -> str | None:
    """Return a concise model-facing format contract when structured output is requested."""
    match output_format:
        case OutputFormat.JSON_OBJECT:
            return (
                "Output format requirement: respond with ONLY a single valid JSON object "
                '(for example {"key": "value"}), with no prose or markdown fences.'
            )
        case OutputFormat.JSON_ARRAY:
            return (
                "Output format requirement: respond with ONLY a single valid JSON array "
                "(for example [...]), with no prose or markdown fences."
            )
        case OutputFormat.NUMBER:
            return (
                "Output format requirement: respond with ONLY a single finite JSON number "
                "(for example 42 or 3.14), with no surrounding text or units."
            )
        case OutputFormat.BOOLEAN:
            return (
                "Output format requirement: respond with ONLY true or false "
                "(valid JSON boolean), with no surrounding text."
            )
        case _:
            return None


def _reject_non_finite(token: str) -> JsonValue:
    raise ValueError(f"Non-finite JSON constant not allowed: {token}")


def coerce_structured_output(value: JsonValue, expected: OutputFormat | None) -> JsonValue:
    """Parse a JSON string returned by a Native/Temporary run into the declared JSON value type.

    Returns the original value unchanged if parsing fails or the parsed JSON type does not
    match ``expected``, allowing downstream format validation to report ``output_format_invalid``.
    """
    if expected is None or expected == OutputFormat.TEXT or not isinstance(value, str):
        return value
    candidate = value.strip()
    if not candidate:
        return value
    fenced = _FENCED_JSON_RE.match(candidate)
    if fenced is not None:
        candidate = fenced.group(1).strip()
    try:
        parsed = json.loads(candidate, parse_constant=_reject_non_finite)
    except (TypeError, ValueError):
        return value
    match expected:
        case OutputFormat.JSON_OBJECT:
            return parsed if isinstance(parsed, dict) else value
        case OutputFormat.JSON_ARRAY:
            return parsed if isinstance(parsed, list) else value
        case OutputFormat.NUMBER:
            return (
                parsed
                if isinstance(parsed, int | float) and not isinstance(parsed, bool) and math.isfinite(parsed)
                else value
            )
        case OutputFormat.BOOLEAN:
            return parsed if isinstance(parsed, bool) else value
        case _:
            return value


class DeliveryKind(StrEnum):
    PENDING = "pending"
    ALREADY_IN_CONTEXT = "already_in_context"
    ACTIONABLE = "actionable"
    TERMINAL = "terminal"
    ENDED = "ended"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class ParentScope:
    """Authority derived from the authenticated runtime and its actual Parent execution."""

    tenant_id: str
    app_id: str
    root_run_id: str
    parent_run_id: str
    parent_agent_id: str
    principal_kind: PrincipalKind
    principal_id: str
    surface: ParentSurface
    conversation_id: str | None = None
    workflow_run_id: str | None = None
    parent_node_execution_id: str | None = None
    parent_call_id: str | None = None


@dataclass(frozen=True, slots=True)
class ParentRegistration:
    scope: ParentScope
    deadline_at: datetime
    config: ParentCallConfig | None = None
    dispatch_token: str | None = None
    app_task_id: str | None = None
    source_message_id: str | None = None


@dataclass(frozen=True, slots=True)
class Target:
    kind: TargetKind
    id: str


@dataclass(frozen=True, slots=True)
class TemporaryCallConfiguration:
    """Private immutable Parent runtime capture; adapters validate the supported runtime data schema."""

    configuration_id: str
    configuration_kind: str
    data: dict[str, JsonValue] = field(repr=False)


@dataclass(frozen=True, slots=True)
class ParentCallConfig:
    """Minimal delegation authority captured from the actual server-selected Parent configuration.

    This contains neither a Soul nor caller-provided tool arguments. The
    producer freezes the exact effective configuration and explicit upload
    grants once, including when a debug draft can later change in place.
    """

    configuration_id: str
    configured_targets: frozenset[Target]
    allow_temporary: bool
    granted_upload_ids: frozenset[str] = frozenset()
    entry_point: ParentEntryPoint | None = None
    temporary_configuration: TemporaryCallConfiguration | None = None


@dataclass(frozen=True, slots=True)
class AdmissionRequest:
    idempotency_key: str
    target: Target
    input_data: JsonValue
    material_ids: tuple[str, ...] = ()
    previous_call_id: str | None = None
    output_format: OutputFormat | None = None
    task_name: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AdmissionReceipt:
    call_id: str
    context_id: str | None


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    snapshot_id: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class QueuedCall:
    """Detached policy inputs; a fresh Native Call has no pin, including legacy preflight-only pins."""

    call_id: str
    target: Target
    material_ids: tuple[str, ...]
    pinned_snapshot_id: str | None


@dataclass(frozen=True, slots=True)
class DispatchPermit:
    """A single durable claim. No second permit is issued for the same Call."""

    call_id: str
    dispatch_token: str
    target: Target
    snapshot_id: str
    context_id: str | None


@dataclass(frozen=True, slots=True)
class DispatchInput:
    """Detached exact-attempt runner input; an execution reference means submission already started."""

    scope: ParentScope
    permit: DispatchPermit
    input_data: JsonValue
    material_ids: tuple[str, ...]
    output_format: OutputFormat | None
    previous_call_id: str | None
    context_generation: int | None
    deadline_at: datetime
    execution_ref: str | None
    stop_requested_at: datetime | None
    parent_closed_at: datetime | None
    temporary_configuration: TemporaryCallConfiguration | None = None
    cancel_dispatched_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class TerminalResult:
    key: str
    status: CallStatus
    output_data: JsonValue = None
    reason: str | None = None
    confirmation_source: str | None = None
    execution_state: str | None = None


@dataclass(frozen=True, slots=True)
class CallView:
    call_id: str
    context_id: str | None
    previous_call_id: str | None
    target: Target
    snapshot_id: str | None
    status: CallStatus
    input_data: JsonValue
    output_data: JsonValue
    execution_ref: str | None
    stop_requested_at: datetime | None
    stop_confirmed_at: datetime | None
    terminal_at: datetime | None
    terminal_reason: str | None
    delivery_offered_at: datetime | None
    delivery_consumed_at: datetime | None
    parent_closed_at: datetime | None
    output_format: OutputFormat | None = None
    deadline_at: datetime | None = None
    wait_ended_at: datetime | None = None
    wait_ended_reason: str | None = None
    stop_requested_reason: str | None = None
    stop_confirmed_source: str | None = None
    last_execution_state: str | None = None
    cancel_dispatched_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class CallMessage:
    sequence: int
    message_key: str
    kind: MessageKind
    payload: JsonValue
    created_at: datetime
    material_ids: tuple[str, ...] = ()
    question_sequence: int | None = None
    unavailable: bool = False
    question_seen: bool = False


@dataclass(frozen=True, slots=True)
class ResultOffer:
    call_id: str
    delivery_token: str
    result: TerminalResult
    partial_events: tuple[CallMessage, ...] = ()


@dataclass(frozen=True, slots=True)
class CallEventPage:
    call_id: str
    items: tuple[CallMessage, ...]
    next_sequence: int
    has_more: bool
    closed: bool = False


@dataclass(frozen=True, slots=True)
class CallDelivery:
    """One exact Call observation; an offer remains unconsumed until durable checkpoint acknowledgement."""

    kind: DeliveryKind
    call_id: str
    sequence: int
    message: CallMessage | None = None
    offer: ResultOffer | None = None
    consumed: bool = False
    reason: str | None = None
    status: CallStatus | None = None


class ParentDeliveryState(StrEnum):
    READY = "ready"
    SETTLING = "settling"
    REVIEW = "review"
    SEALED = "sealed"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class ParentDelivery:
    """A Parent's next model inputs, or the decision at its final output boundary."""

    state: ParentDeliveryState
    questions: tuple[CallDelivery, ...] = ()
    next_question_id: str | None = None
    has_calls: bool = False
    offers: tuple[ResultOffer, ...] = ()


class AgentCallError(Exception):
    pass


class InvalidAgentCallError(AgentCallError):
    pass


class CallNotFoundError(AgentCallError):
    """The Call or its Parent scope is inaccessible to the caller."""


class ParentNotActiveError(AgentCallError):
    pass


class IdempotencyConflictError(AgentCallError):
    pass


class ContextBusyError(AgentCallError):
    pass


class InvalidCallStateError(AgentCallError):
    pass


class AdmissionDeniedError(AgentCallError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class CallPolicyUnavailableError(AgentCallError):
    """A required runtime policy source could not provide authoritative facts."""
