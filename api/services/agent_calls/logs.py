"""Safe handoff history shared by live Thinking and authorized Call log readers."""

import json
import logging
from datetime import datetime
from enum import StrEnum
from time import monotonic
from typing import Protocol, get_args
from uuid import UUID

from dify_agent.protocol import AgentCallInputGapReason
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from enums import IconType

from .contracts import CallStatus, InvalidAgentCallError, ParentScope, TargetKind
from .files import CallFileVariableType
from .log_privacy import sanitize_log_payload

logger = logging.getLogger(__name__)

CALL_TOOL_NAMES = frozenset(
    {
        "call_agent",
        "continue_agent_call",
        "query_agent_call",
        "wait_agent_call",
        "supplement_agent_call",
        "stop_agent_call",
    }
)


class PreviewCallStatus(BaseModel):
    """Only execution identities and lifecycle facts, never the contents of a handoff."""

    call_id: str
    node_id: str
    node_execution_id: str = Field(description="Persisted Workflow node execution record ID.")
    graph_node_execution_id: str | None = Field(description="Graph attempt ID used by the live stream, when retained.")
    status: CallStatus = Field(
        description="Child lifecycle, independent of the parent result. A stop request is not confirmation."
    )
    stop_requested_at: datetime | None
    stop_confirmed_at: datetime | None
    terminal_at: datetime | None


class PreviewCallStatusPage(BaseModel):
    """One ordered read of an admitted draft run. Start each fresh poll without a cursor."""

    workflow_run_id: str
    items: list[PreviewCallStatus]
    next_call_id: str | None = Field(
        description="Pass as after_call_id for the next page of this poll. Null on the last page."
    )


class CallLogStatus(StrEnum):
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    RUNNING = "running"
    INPUT_REQUIRED = "input_required"
    AUTHORIZATION_REQUIRED = "authorization_required"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"
    NOT_EXECUTED = "not_executed"
    OUTCOME_UNKNOWN = "outcome_unknown"
    STOP_UNCONFIRMED = "stop_unconfirmed"


class CallReplyState(StrEnum):
    PENDING = "pending"
    RECEIVED = "received"
    NO_REPLY = "no_reply"


class CallLogMessageRole(StrEnum):
    PARENT = "parent"
    SUBAGENT = "subagent"


class CallLogMessageType(StrEnum):
    SUPPLEMENT = "supplement"
    PROGRESS = "progress"
    NEEDS_INPUT = "needs_input"
    INPUT_REQUIRED = "input_required"
    INPUT_UNAVAILABLE = "input_unavailable"
    AUTHORIZATION_REQUIRED = "authorization_required"


class CallLogAuthorization(BaseModel):
    """Retained provider action with an optional verified help path."""

    reason: str | None = None
    path: str | None = None
    path_available: bool


class CallLogStatusDetails(BaseModel):
    """Independent lifecycle facts; business replies are only in Input, Output and Messages."""

    lifecycle_status: CallStatus
    reason: str | None = None
    last_execution_state: str | None = None
    wait_ended_reason: str | None = None
    stop_requested_reason: str | None = None
    stop_confirmed_source: str | None = None
    deadline_at: datetime | None = None
    wait_ended_at: datetime | None = None
    stop_requested_at: datetime | None = None
    cancel_dispatched_at: datetime | None = None
    stop_confirmed_at: datetime | None = None
    terminal_at: datetime | None = None
    authorization: CallLogAuthorization | None = None


class CallLogMessage(BaseModel):
    sequence: int
    role: CallLogMessageRole
    type: CallLogMessageType
    payload: JsonValue = None
    created_at: datetime


class CallLogFile(BaseModel):
    """A delivered reference; its separate file endpoint always reauthorizes reads."""

    reference: str
    name: str
    mime_type: str
    size: int
    source_url: str | None = None
    variable_name: str | None = Field(default=None, exclude_if=lambda value: value is None)
    variable_type: CallFileVariableType | None = Field(default=None, exclude_if=lambda value: value is None)


class CallLogSummary(BaseModel):
    call_id: str
    target_kind: TargetKind
    target_id: str
    task_name: str | None = Field(
        default=None,
        description="Temporary assignment name, limited by the server to 64 Unicode code points.",
        exclude_if=lambda value: value is None,
    )
    task_title: str | None = Field(
        default=None,
        description="First line of the original temporary task for display when no explicit task name was supplied.",
        exclude_if=lambda value: value is None,
    )
    context_id: str | None = None
    previous_call_id: str | None = None
    created_at: datetime
    last_sequence: int = 0
    status: CallLogStatus
    reply_state: CallReplyState
    status_details: CallLogStatusDetails


_NATIVE_FAILURE_MESSAGES = {
    "native_model_provider_timeout": "Model provider request timed out. The Agent execution terminated.",
    "native_model_rate_limited": "The model provider rate limit was reached.",
    "native_model_quota_exceeded": "The available model quota was exhausted.",
    "native_model_authorization_failed": "The model request was not authorized.",
    "native_model_unavailable": "The model provider is unavailable.",
    "native_model_not_found": "The configured model could not be found.",
    "native_model_connection_failed": "The Agent could not connect to the model provider.",
    "native_model_request_invalid": "The model provider rejected the request as invalid.",
    "native_agent_run_limit_exceeded": "The Agent reached its execution limit.",
    "native_binding_lost": "The Agent lost access to its execution workspace.",
}

_EXTERNAL_FAILURE_MESSAGES = {
    "external_task_failed": "The external Agent reported that the task failed.",
    "external_task_rejected": "The external Agent rejected the task.",
    "authentication_failed": "The external Agent could not authenticate the request.",
    "permission_denied": "The external Agent denied access to the task.",
    "credential_unavailable": "The credentials for the external Agent are unavailable.",
    "rate_limited": "The external Agent's rate limit was reached.",
    "network_failure": "The connection to the external Agent failed.",
    "deadline_exceeded": "The request to the external Agent timed out.",
    "invalid_response": "The external Agent returned an invalid response.",
    "remote_request_failed": "The request to the external Agent failed.",
    "external_file_handoff_unconfirmed": "Delivery of the external Agent's files could not be confirmed.",
    "external_file_store_failed": "A file returned by the external Agent could not be saved.",
    "file_fetch_failed": "A file returned by the external Agent could not be retrieved.",
    "file_io_deadline_exceeded": "The external Agent's file transfer timed out.",
    "file_too_large": "A file returned by the external Agent exceeded the size limit.",
    "file_total_too_large": "The external Agent's files exceeded the total size limit.",
    "too_many_files": "The external Agent returned too many files.",
}


def call_error_message(detail: CallLogSummary) -> str | None:
    """Explain only an admitted Call's confirmed failure. Never interpolate diagnostics or a wait/stop reason."""
    if detail.status != CallLogStatus.FAILED or detail.status_details.lifecycle_status != CallStatus.FAILED:
        return None
    reason = detail.status_details.reason
    if not reason:
        return None
    if reason == "output_format_invalid":
        return "The Agent's output did not match the requested format."
    if detail.target_kind == TargetKind.EXTERNAL:
        return _EXTERNAL_FAILURE_MESSAGES.get(reason)
    if detail.target_kind in (TargetKind.DIFY, TargetKind.TEMPORARY):
        return _NATIVE_FAILURE_MESSAGES.get(reason)
    return None


def call_status_message(summary: CallLogSummary) -> str | None:
    """Explain only recorded outcomes. A request or a timeout alone cannot confirm a stop."""
    match summary.status:
        case CallLogStatus.STOPPED:
            reason = summary.status_details.stop_requested_reason
            if reason in {"parent_closed", "app_stopped", "workflow_ended"}:
                return "Stopped because the parent run ended."
            if reason == "deadline_exceeded":
                return "Stopped because the execution deadline was reached."
            return "The Agent execution was stopped."
        case CallLogStatus.STOP_UNCONFIRMED:
            return "A stop was requested, but no confirmation was received."
        case CallLogStatus.NOT_EXECUTED:
            return "The Agent did not start."
        case CallLogStatus.OUTCOME_UNKNOWN:
            return "The execution outcome could not be confirmed."
        case CallLogStatus.FAILED:
            return call_error_message(summary) or "The Agent execution failed."
        case _:
            return None


class AgentStopMetadata(BaseModel):
    """Only strict boolean stop flags affect the visible outcome. Ignore unrelated message fields."""

    model_config = ConfigDict(strict=True, frozen=True, hide_input_in_errors=True)

    agent_stop_confirmed: bool = False
    agent_stop_requested: bool = False

    @classmethod
    def from_storage(cls, metadata: JsonValue) -> "AgentStopMetadata":
        """A missing or malformed envelope cannot be treated as positive evidence of a stop."""
        try:
            return cls.model_validate(metadata)
        except ValidationError:
            return cls()


def agent_log_outcome(error: str | None, metadata: AgentStopMetadata) -> tuple[bool, str | None]:
    """Translate machine-only terminal codes for admitted messages, preserving the original reply."""
    if error == "native_run_failed":
        return False, "The Agent execution failed."
    if error == "native_run_stopped" or metadata.agent_stop_confirmed:
        return True, "The Agent execution was stopped."
    if not error and metadata.agent_stop_requested:
        return False, "A stop was requested for this Agent run."
    return False, error


class CallTargetIcon(BaseModel):
    """Display-only icon of an admitted target. Uploaded images use a signed URL."""

    icon_type: IconType
    icon: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None


class CallInputGap(BaseModel):
    """Display data for a native child that concluded without the requested input."""

    reason: AgentCallInputGapReason
    completed_work: str
    missing_input: str
    artifacts: list[JsonValue]


def call_input_gap(summary: CallLogSummary, output: JsonValue) -> CallInputGap | None:
    """Project only an authoritative native gap, never a lookalike business reply.

    The terminal reason comes from the child runtime. Decode the original output
    before bounding individual fields so truncation cannot break a JSON envelope.
    Malformed or mismatched payloads leave the original log presentation intact.
    """
    reason = summary.status_details.reason
    if (
        summary.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY)
        or summary.status_details.lifecycle_status != CallStatus.SUCCEEDED
        or reason not in get_args(AgentCallInputGapReason)
    ):
        return None
    try:
        value = json.loads(output) if isinstance(output, str) else output
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if not isinstance(value, dict) or value.get("reason") != reason:
            return None
        return CallInputGap.model_validate(sanitize_log_payload(value), strict=True)
    except (ValueError, RecursionError):
        return None


class CallLogExchange(CallLogSummary):
    """Handoff fields shared by runtime Thinking and admitted Console Call logs."""

    status_message: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Safe explanation of a recorded abnormal outcome, independent of the business output.",
    )
    target_name: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description="Display name of the configured Dify target."
    )
    target_icon: CallTargetIcon | None = Field(default=None, exclude_if=lambda value: value is None)
    input_gap: CallInputGap | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Present only when a native child ended without the requested input. Output stays unchanged.",
    )
    input: JsonValue = None
    output: JsonValue = None
    messages: list[CallLogMessage] = Field(default_factory=list)
    has_more: bool = False
    next_sequence: int = 0


class CallLogDetail(CallLogExchange):
    files: list[CallLogFile] = Field(default_factory=list)


class CallLogPage(BaseModel):
    items: list[CallLogSummary] = Field(default_factory=list)
    next_call_id: str | None = None


class AgentCallLogStore(Protocol):
    """Read only handoffs owned by the exact preauthorized Parent scopes.

    Only authorized Console logs may project the original temporary task
    title. Live Thinking must not pull input from an earlier turn.
    """

    def list_direct(
        self,
        scopes: tuple[ParentScope, ...],
        *,
        limit: int,
        after_call_id: str | None,
        historical: bool,
        include_task_titles: bool,
    ) -> CallLogPage: ...

    def detail(
        self, scope: ParentScope, call_id: str, *, after_sequence: int, limit: int, include_task_titles: bool
    ) -> CallLogDetail: ...


class AgentCallLogs:
    """Project the exact Parent exchange after the caller admits its surface resource."""

    def __init__(self, store: AgentCallLogStore, *, include_task_titles: bool = True) -> None:
        self._store = store
        self._include_task_titles = include_task_titles

    def for_thinking(self) -> "AgentCallLogs":
        """Restrict a live stream to the current handoff, leaving the shared Console reader unchanged."""
        return AgentCallLogs(self._store, include_task_titles=False)

    def list_direct(
        self, scope: ParentScope, *, limit: int = 50, after_call_id: str | None = None, historical: bool = True
    ) -> CallLogPage:
        """List immediate Calls for one admitted Parent, optionally including active Thinking."""
        return self.list_direct_scopes((scope,), limit=limit, after_call_id=after_call_id, historical=historical)

    def list_direct_scopes(
        self,
        scopes: tuple[ParentScope, ...],
        *,
        limit: int = 50,
        after_call_id: str | None = None,
        historical: bool = True,
    ) -> CallLogPage:
        """Order several admitted attempts at the same Workflow node in one page."""
        if not 1 <= limit <= 100:
            raise InvalidAgentCallError("invalid_call_log_page")
        if after_call_id is not None:
            _require_id(after_call_id)
        if not scopes:
            return CallLogPage()
        return self._store.list_direct(
            scopes,
            limit=limit,
            after_call_id=after_call_id,
            historical=historical,
            include_task_titles=self._include_task_titles,
        )

    def detail(self, scope: ParentScope, call_id: str, *, after_sequence: int = 0, limit: int = 100) -> CallLogDetail:
        """Return one admitted Parent/Call exchange without granting nested or trace access."""
        _require_id(call_id)
        if not 1 <= limit <= 100 or not 0 <= after_sequence <= 2_147_483_647:
            raise InvalidAgentCallError("invalid_call_log_page")
        return self._store.detail(
            scope, call_id, after_sequence=after_sequence, limit=limit, include_task_titles=self._include_task_titles
        )


def _require_id(value: str) -> None:
    try:
        UUID(value)
    except ValueError as exc:
        raise InvalidAgentCallError("invalid_call_log_id") from exc


class AgentCallThinking:
    """Emit changed direct Calls and newly committed exchanges for one live Parent."""

    def __init__(self, logs: AgentCallLogs, scope: ParentScope) -> None:
        self._logs = logs.for_thinking()
        self._scope = scope
        self._previous: dict[str, tuple[CallLogSummary, int]] = {}
        self._next_refresh = 0.0

    def changes(self, *, force: bool = False) -> tuple[CallLogDetail, ...]:
        """Read changes from the durable ledger, limiting reads during rapid token streaming."""
        now = monotonic()
        if not force and now < self._next_refresh:
            return ()
        self._next_refresh = now + 0.25
        try:
            page = self._logs.list_direct(self._scope, limit=100, historical=False)
            tail = (
                self._logs.list_direct(self._scope, limit=100, after_call_id=page.next_call_id, historical=False).items
                if page.next_call_id is not None
                else []
            )
            changes: list[CallLogDetail] = []
            observed: dict[str, tuple[CallLogSummary, int]] = {}
            for item in (*page.items, *tail):
                old = self._previous.get(item.call_id)
                if old is None or old != (item, item.last_sequence):
                    detail = self._logs.detail(self._scope, item.call_id, after_sequence=old[1] if old else 0)
                    observed[item.call_id] = item, detail.next_sequence
                    changes.append(detail)
            self._previous.update(observed)
            return tuple(changes)
        except Exception:
            logger.warning("Could not refresh Agent Call Thinking for Parent %s", self._scope.parent_run_id)
            return ()
