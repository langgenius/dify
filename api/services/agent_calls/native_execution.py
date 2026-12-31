"""Start one fenced Native child and observe it in bounded worker turns."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from dify_agent.protocol import (
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunEventsResponse,
    RunFailedEvent,
    RunFailureType,
    RunSucceededEvent,
)

from libs.datetime_utils import naive_utc_now

from .contracts import (
    AgentCallError,
    CallStatus,
    DispatchInput,
    OutputFormat,
    TerminalResult,
    coerce_structured_output,
    native_call_idempotency_key,
)
from .scheduling import TERMINAL_GRACE, CallWork, NativeCallScheduling
from .service import AgentCallService

type NativeTerminal = RunSucceededEvent | RunFailedEvent | RunCancelledEvent

_UNCERTAIN = (CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED)
_OBSERVABLE = (CallStatus.RUNNING, *_UNCERTAIN)

# Only structured RunFailureType categories map to durable native failure reasons.
_NATIVE_FAILURE_REASONS: Mapping[RunFailureType, str] = {
    RunFailureType.AGENT_RUN_LIMIT_EXCEEDED: "native_agent_run_limit_exceeded",
    RunFailureType.BINDING_LOST: "native_binding_lost",
    RunFailureType.MODEL_INVOKE_AUTHORIZATION_ERROR: "native_model_authorization_failed",
    RunFailureType.MODEL_INVOKE_BAD_REQUEST_ERROR: "native_model_request_invalid",
    RunFailureType.MODEL_INVOKE_CONNECTION_ERROR: "native_model_connection_failed",
    RunFailureType.MODEL_INVOKE_MODEL_NOT_FOUND_ERROR: "native_model_not_found",
    RunFailureType.MODEL_INVOKE_QUOTA_EXCEEDED_ERROR: "native_model_quota_exceeded",
    RunFailureType.MODEL_INVOKE_RATE_LIMIT_ERROR: "native_model_rate_limited",
    RunFailureType.MODEL_INVOKE_SERVER_UNAVAILABLE_ERROR: "native_model_unavailable",
    RunFailureType.MODEL_INVOKE_TIMEOUT_ERROR: "native_model_provider_timeout",
}


class NativeChildUnavailableError(AgentCallError):
    """Preparation failed before submitting a native run."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class NativeObservationUnavailableError(AgentCallError):
    """The backend did not supply authoritative events."""

    def __init__(self, *, run_missing: bool = False) -> None:
        self.run_missing = run_missing
        super().__init__("native_observation_unavailable")


class NativeBindingPendingError(AgentCallError):
    """Submission was accepted, but the exact runner still needs durable binding."""

    def __init__(self, execution_ref: str) -> None:
        self.execution_ref = execution_ref
        super().__init__("native_start_binding_pending")


NativeCallWork = CallWork


@dataclass(frozen=True, slots=True)
class NativePoll:
    """A continuation of observation for a known native run."""

    call_id: str
    cursor: str = "0-0"
    stop_sent: bool = False


class NativeWorkReader(Protocol):
    def get_native_work(self, call_id: str) -> NativeCallWork | None: ...


class NativeChildRuntime(Protocol):
    def start(self, attempt: DispatchInput) -> str: ...
    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None: ...


class NativeRunEvents(Protocol):
    def read(self, execution_ref: str, *, after: str) -> RunEventsResponse: ...
    def request_stop(self, execution_ref: str) -> bool: ...


class NativeAgentCallWorker:
    """Use the durable Call claim for submission and native events for outcomes."""

    def __init__(
        self,
        *,
        calls: AgentCallService,
        work: NativeWorkReader,
        runtime: NativeChildRuntime,
        events: NativeRunEvents,
        clock: Callable[[], datetime] = naive_utc_now,
        scheduling: NativeCallScheduling | None = None,
        find_execution: Callable[[str], str | None] | None = None,
    ) -> None:
        self._calls = calls
        self._work = work
        self._runtime = runtime
        self._events = events
        self._clock = clock
        self._scheduling = scheduling
        self._find_execution = find_execution

    def due_recovery(self) -> tuple[str, ...]:
        """Find wakeups independently of the previous worker or broker delivery."""
        return self._scheduling.due(self._clock()) if self._scheduling is not None else ()

    def start(self, call_id: str) -> NativePoll | None:
        """Submit at most once. A duplicate delivery may observe an already-started run."""
        work = self._work.get_native_work(call_id)
        if work is None:
            return None
        if work.status in _OBSERVABLE and work.execution_ref is not None:
            return NativePoll(call_id)
        if work.status != CallStatus.QUEUED:
            return self._recover_submission(call_id, work)
        permit = self._calls.dispatch(work.scope, call_id)
        if permit is None:
            return None
        try:
            attempt = self._calls.get_dispatch(work.scope, call_id, permit.dispatch_token)
        except AgentCallError:
            self._calls.reject_dispatch(work.scope, call_id, permit.dispatch_token, "parent_not_active")
            return None
        try:
            execution_ref = self._runtime.start(attempt)
        except NativeChildUnavailableError as exc:
            self._calls.reject_dispatch(work.scope, call_id, permit.dispatch_token, exc.reason)
            return None
        except Exception:
            # A lost create response does not justify a second submission.
            self._calls.record_uncertain(
                work.scope, call_id, permit.dispatch_token, "native_submission_unknown", submission_only=True
            )
            if self._scheduling is not None and self._find_execution is not None:
                current = self._work.get_native_work(call_id)
                if current is not None:
                    if current.execution_ref is not None and current.status in _OBSERVABLE:
                        return NativePoll(call_id)
                    return self._recover_submission(call_id, current)
            return None
        return self.bind_started(call_id, execution_ref)

    def _recover_submission(self, call_id: str, work: NativeCallWork) -> NativePoll | None:
        """Resolve a fenced missing receipt by looking up its original key without a second submit."""
        scheduling = self._scheduling
        now = self._clock()
        if (
            scheduling is None
            or self._find_execution is None
            or work.dispatch_token is None
            or work.status not in (CallStatus.DISPATCHING, *_UNCERTAIN)
            or not scheduling.reserve_submission_lookup(call_id, now)
        ):
            return None
        deadline_due = work.deadline_at is not None and work.deadline_at <= now
        stop_requested = work.stop_requested_at is not None
        if deadline_due and not stop_requested:
            self._calls.request_stop(work.scope, call_id, reason="deadline_exceeded")
            stop_requested = True
        try:
            execution_ref = self._find_execution(native_call_idempotency_key(work.target_kind, call_id))
        except NativeObservationUnavailableError:
            execution_ref = None
        if execution_ref is not None:
            return self.bind_started(call_id, execution_ref)
        if work.status == CallStatus.DISPATCHING or (stop_requested and work.status == CallStatus.OUTCOME_UNKNOWN):
            self._calls.record_uncertain(
                work.scope, call_id, work.dispatch_token, "native_submission_unknown", submission_only=True
            )
        return None

    def bind_started(self, call_id: str, execution_ref: str) -> NativePoll | None:
        """Replay only the durable binding when the worker already knows the accepted run."""
        try:
            work = self._work.get_native_work(call_id)
            if work is None or work.dispatch_token is None:
                return None
            if work.execution_ref is not None:
                return (
                    NativePoll(call_id) if work.status in _OBSERVABLE and work.execution_ref == execution_ref else None
                )
            if work.status not in (CallStatus.DISPATCHING, *_UNCERTAIN):
                return None
            self._calls.record_started(work.scope, call_id, work.dispatch_token, execution_ref)
        except Exception as exc:
            raise NativeBindingPendingError(execution_ref) from exc
        return NativePoll(call_id)

    def observe(self, poll: NativePoll) -> NativePoll | None:
        """Read one page using the durable cursor and an expiring worker reservation."""
        scheduling = self._scheduling
        if scheduling is None:
            return self._observe(poll)
        lease = scheduling.claim_observation(poll.call_id, self._clock())
        if lease is None:
            return None
        next_poll: NativePoll | None = None
        try:
            next_poll = self._observe(NativePoll(lease.call_id, lease.cursor, lease.stop_sent))
        finally:
            scheduling.finish_observation(
                lease,
                self._clock(),
                cursor=next_poll.cursor if next_poll is not None else lease.cursor,
                retry_immediately=next_poll is not None,
            )
        return next_poll

    def _observe(self, poll: NativePoll) -> NativePoll | None:
        """Record actual events; transport acknowledgement never settles cancellation."""
        work = self._work.get_native_work(poll.call_id)
        if work is None or work.status not in _OBSERVABLE or work.execution_ref is None or work.dispatch_token is None:
            return None
        try:
            attempt = self._calls.get_dispatch(work.scope, poll.call_id, work.dispatch_token)
        except AgentCallError:
            return None
        now = self._clock()
        if now >= attempt.deadline_at and attempt.stop_requested_at is None and attempt.parent_closed_at is None:
            self._calls.request_stop(attempt.scope, poll.call_id, reason="deadline_exceeded")
            attempt = replace(attempt, stop_requested_at=now)
        boundary = min(
            value for value in (attempt.deadline_at, attempt.stop_requested_at, attempt.parent_closed_at) if value
        )
        try:
            page = self._events.read(work.execution_ref, after=poll.cursor)
        except NativeObservationUnavailableError as exc:
            if exc.run_missing or now >= boundary + TERMINAL_GRACE:
                self._cancel_if_needed(attempt, poll, now >= boundary)
                self._uncertain(attempt, "native_outcome_unavailable")
                return None
            return self._cancel_if_needed(attempt, poll, now >= boundary)
        if page.run_id != work.execution_ref or any(event.run_id != work.execution_ref for event in page.events):
            self._cancel_if_needed(attempt, poll, now >= boundary)
            self._uncertain(attempt, "native_execution_mismatch")
            return None
        pending_deltas: list[tuple[str, str]] = []

        def flush_progress() -> None:
            """Commit one page of visible deltas before recording its terminal or advancing the cursor."""
            if pending_deltas:
                self._calls.append_native_progress(work.scope, poll.call_id, work.dispatch_token, tuple(pending_deltas))

        for event in page.events:
            if isinstance(event, RunSucceededEvent | RunFailedEvent | RunCancelledEvent):
                flush_progress()
                try:
                    self._runtime.record_terminal(attempt, event)
                except NativeObservationUnavailableError:
                    if now < boundary + TERMINAL_GRACE:
                        return poll
                    self._uncertain(attempt, "native_checkpoint_unavailable")
                    return None
                self._calls.finish_call(
                    work.scope,
                    poll.call_id,
                    work.dispatch_token,
                    _terminal(event, expected_output_format=attempt.output_format),
                )
                return None
            if isinstance(event, PydanticAIStreamRunEvent) and event.agent_message_delta and event.id is not None:
                pending_deltas.append((event.id, event.agent_message_delta))
        flush_progress()
        next_poll = replace(poll, cursor=page.next_cursor or poll.cursor)
        # Drain a backlog before losing the opportunity to observe a terminal.
        if page.events:
            return self._cancel_if_needed(attempt, next_poll, now >= boundary)
        if now >= boundary + TERMINAL_GRACE:
            self._cancel_if_needed(attempt, next_poll, True)
            self._uncertain(attempt, "native_terminal_unconfirmed")
            return None
        return self._cancel_if_needed(attempt, next_poll, now >= boundary)

    def _cancel_if_needed(self, attempt: DispatchInput, poll: NativePoll, due: bool) -> NativePoll:
        """Apply existing stop intent only to this native run and keep observing until confirmed."""
        if not due or poll.stop_sent or attempt.execution_ref is None:
            return poll
        if attempt.stop_requested_at is None:
            self._calls.request_stop(attempt.scope, poll.call_id)
        accepted = self._events.request_stop(attempt.execution_ref)
        if accepted:
            self._calls.record_cancel_dispatched(attempt.scope, poll.call_id, attempt.permit.dispatch_token)
        return replace(poll, stop_sent=accepted)

    def _uncertain(self, attempt: DispatchInput, reason: str) -> None:
        self._calls.record_uncertain(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token, reason)


def _terminal(event: NativeTerminal, *, expected_output_format: OutputFormat | None = None) -> TerminalResult:
    """Project an authoritative backend terminal without exposing transport details.

    Preconditions: ``event`` is a validated ``RunSucceededEvent``,
    ``RunFailedEvent``, or ``RunCancelledEvent``.
    Postconditions: returns a ``TerminalResult`` whose failure reason is derived
    strictly from ``event.data.error_type`` via ``_NATIVE_FAILURE_REASONS``
    (defaulting to ``"native_execution_failed"`` when unclassified) without
    inspecting or exposing diagnostic ``error`` text.
    """
    key = f"native:{event.id or event.type}"
    if isinstance(event, RunSucceededEvent):
        output = coerce_structured_output(event.data.output, expected_output_format)
        # Only the trusted runtime can identify an unanswered question. A normal
        # business reply may have exactly the same JSON shape.
        return TerminalResult(key, CallStatus.SUCCEEDED, output, reason=event.data.agent_call_input_gap_reason)
    if isinstance(event, RunCancelledEvent):
        return TerminalResult(
            key,
            CallStatus.STOPPED,
            reason="native_cancelled",
            confirmation_source="native_run_event",
            execution_state="cancelled",
        )
    reason = (
        _NATIVE_FAILURE_REASONS.get(event.data.error_type, "native_execution_failed")
        if event.data.error_type is not None
        else "native_execution_failed"
    )
    return TerminalResult(key, CallStatus.FAILED, reason=reason)
