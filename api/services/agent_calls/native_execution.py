"""Start one fenced Native child and observe it in bounded worker turns."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from dify_agent.protocol import (
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunEventsResponse,
    RunFailedEvent,
    RunSucceededEvent,
)

from libs.datetime_utils import naive_utc_now

from .contracts import AgentCallError, CallStatus, DispatchInput, MessageKind, ParentScope, TerminalResult
from .service import AgentCallService

type NativeTerminal = RunSucceededEvent | RunFailedEvent | RunCancelledEvent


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


@dataclass(frozen=True, slots=True)
class NativeCallWork:
    """Server-resolved scope, with the dispatch token kept out of queue messages."""

    scope: ParentScope
    status: CallStatus
    dispatch_token: str | None
    execution_ref: str | None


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

    _TERMINAL_GRACE = timedelta(minutes=1)

    def __init__(
        self,
        *,
        calls: AgentCallService,
        work: NativeWorkReader,
        runtime: NativeChildRuntime,
        events: NativeRunEvents,
        clock: Callable[[], datetime] = naive_utc_now,
    ) -> None:
        self._calls = calls
        self._work = work
        self._runtime = runtime
        self._events = events
        self._clock = clock

    def start(self, call_id: str) -> NativePoll | None:
        """Submit at most once. A duplicate delivery may observe an already-started run."""
        work = self._work.get_native_work(call_id)
        if work is None:
            return None
        if work.status == CallStatus.RUNNING and work.execution_ref is not None:
            return NativePoll(call_id)
        if work.status != CallStatus.QUEUED:
            return None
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
            self._calls.record_uncertain(work.scope, call_id, permit.dispatch_token, "native_submission_unknown")
            return None
        return self.bind_started(call_id, execution_ref)

    def bind_started(self, call_id: str, execution_ref: str) -> NativePoll | None:
        """Replay only the durable binding when the worker already knows the accepted run."""
        try:
            work = self._work.get_native_work(call_id)
            if work is None or work.dispatch_token is None:
                return None
            if work.status == CallStatus.RUNNING:
                return NativePoll(call_id) if work.execution_ref == execution_ref else None
            if work.status != CallStatus.DISPATCHING or work.execution_ref is not None:
                return None
            self._calls.record_started(work.scope, call_id, work.dispatch_token, execution_ref)
        except Exception as exc:
            raise NativeBindingPendingError(execution_ref) from exc
        return NativePoll(call_id)

    def observe(self, poll: NativePoll) -> NativePoll | None:
        """Read a single page, recording progress or committing the backend's actual terminal."""
        work = self._work.get_native_work(poll.call_id)
        if (
            work is None
            or work.status != CallStatus.RUNNING
            or work.execution_ref is None
            or work.dispatch_token is None
        ):
            return None
        try:
            attempt = self._calls.get_dispatch(work.scope, poll.call_id, work.dispatch_token)
        except AgentCallError:
            return None
        boundary = min(
            value for value in (attempt.deadline_at, attempt.stop_requested_at, attempt.parent_closed_at) if value
        )
        now = self._clock()
        try:
            page = self._events.read(work.execution_ref, after=poll.cursor)
        except NativeObservationUnavailableError as exc:
            if exc.run_missing or now >= boundary + self._TERMINAL_GRACE:
                self._uncertain(attempt, "native_outcome_unavailable")
                return None
            return self._cancel_if_needed(attempt, poll, now >= boundary)
        if page.run_id != work.execution_ref or any(event.run_id != work.execution_ref for event in page.events):
            self._uncertain(attempt, "native_execution_mismatch")
            return None
        for event in page.events:
            if isinstance(event, RunSucceededEvent | RunFailedEvent | RunCancelledEvent):
                try:
                    self._runtime.record_terminal(attempt, event)
                except NativeObservationUnavailableError:
                    if now < boundary + self._TERMINAL_GRACE:
                        return poll
                    self._uncertain(attempt, "native_checkpoint_unavailable")
                    return None
                self._calls.finish_call(work.scope, poll.call_id, work.dispatch_token, _terminal(event))
                return None
            if isinstance(event, PydanticAIStreamRunEvent) and event.agent_message_delta and event.id is not None:
                self._calls.append_child_message(
                    work.scope,
                    poll.call_id,
                    work.dispatch_token,
                    f"native-progress:{event.id}",
                    MessageKind.PROGRESS,
                    {"text": event.agent_message_delta},
                )
        next_poll = replace(poll, cursor=page.next_cursor or poll.cursor)
        # Drain a backlog before losing the opportunity to observe a terminal.
        if page.events:
            return self._cancel_if_needed(attempt, next_poll, now >= boundary)
        if now >= boundary + self._TERMINAL_GRACE:
            self._uncertain(attempt, "native_terminal_unconfirmed")
            return None
        return self._cancel_if_needed(attempt, next_poll, now >= boundary)

    def _cancel_if_needed(self, attempt: DispatchInput, poll: NativePoll, due: bool) -> NativePoll:
        """Apply existing stop intent only to this native run and keep observing until confirmed."""
        if not due or poll.stop_sent or attempt.execution_ref is None:
            return poll
        if attempt.stop_requested_at is None:
            self._calls.request_stop(attempt.scope, poll.call_id)
        return replace(poll, stop_sent=self._events.request_stop(attempt.execution_ref))

    def _uncertain(self, attempt: DispatchInput, reason: str) -> None:
        self._calls.record_uncertain(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token, reason)


def _terminal(event: NativeTerminal) -> TerminalResult:
    """Project an authoritative backend terminal without exposing transport details."""
    key = f"native:{event.id or event.type}"
    if isinstance(event, RunSucceededEvent):
        return TerminalResult(key, CallStatus.SUCCEEDED, event.data.output)
    if isinstance(event, RunCancelledEvent):
        return TerminalResult(key, CallStatus.STOPPED, reason="native_cancelled")
    return TerminalResult(key, CallStatus.FAILED, reason="native_execution_failed")
