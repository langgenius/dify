"""Exercise Native worker handoff with the durable Call repository."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from dify_agent.protocol import RunEventsResponse
from dify_agent.protocol.schemas import (
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunFailedEvent,
    RunFailedEventData,
    RunFailureType,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic_ai.messages import PartStartEvent, TextPart
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from repositories.agent_calls.scheduling import SqlAlchemyNativeCallScheduling
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    DispatchInput,
    DispatchPermit,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
)
from services.agent_calls.logs import AgentCallLogs
from services.agent_calls.native_execution import (
    NativeAgentCallWorker,
    NativeBindingPendingError,
    NativeChildUnavailableError,
    NativeObservationUnavailableError,
    NativePoll,
    NativeTerminal,
)
from services.agent_calls.service import AgentCallService


def _id() -> str:
    return str(uuid4())


class _Policy:
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.parent_run_id
        assert request.target.kind == TargetKind.DIFY
        return PolicyDecision(True, pinned_snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.parent_run_id
        return PolicyDecision(True, queued.pinned_snapshot_id or "published-at-dispatch")


@dataclass
class _Backend:
    run_id: str = field(default_factory=lambda: uuid4().hex)
    starts: list[DispatchInput] = field(default_factory=list)
    terminals: list[NativeTerminal] = field(default_factory=list)
    stops: list[str] = field(default_factory=list)
    pages: dict[str, RunEventsResponse] = field(default_factory=dict)
    reads: list[str] = field(default_factory=list)
    error: Exception | None = None
    read_error: NativeObservationUnavailableError | None = None
    checkpoint_unavailable: bool = False

    def start(self, attempt: DispatchInput) -> str:
        self.starts.append(attempt)
        if self.error is not None:
            raise self.error
        return self.run_id

    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None:
        assert attempt.execution_ref == self.run_id
        if self.checkpoint_unavailable:
            raise NativeObservationUnavailableError()
        self.terminals.append(event)

    def read(self, execution_ref: str, *, after: str) -> RunEventsResponse:
        assert execution_ref == self.run_id
        self.reads.append(after)
        if self.read_error is not None:
            raise self.read_error
        return self.pages.get(after, RunEventsResponse(run_id=self.run_id, events=[]))

    def request_stop(self, execution_ref: str) -> bool:
        self.stops.append(execution_ref)
        return True


@dataclass(frozen=True)
class _Harness:
    calls: AgentCallService
    worker: NativeAgentCallWorker
    backend: _Backend
    scope: ParentScope
    call_id: str


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session]) -> _Harness:
    repository = SqlAlchemyAgentCallRepository(sqlite_session_factory)
    calls = AgentCallService(repository, _Policy())
    backend = _Backend()
    worker = NativeAgentCallWorker(
        calls=calls,
        work=AgentCallRuntimeRegistration(sqlite_session_factory),
        runtime=backend,
        events=backend,
    )
    scope = ParentScope(
        _id(), _id(), _id(), _id(), _id(), PrincipalKind.ACCOUNT, _id(), ParentSurface.AGENT_APP, conversation_id=_id()
    )
    calls.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=1)))
    receipt = calls.admit(scope, AdmissionRequest("one", Target(TargetKind.DIFY, _id()), "only explicit input"))
    return _Harness(calls, worker, backend, scope, receipt.call_id)


def test_replayed_larger_native_page_appends_only_new_deltas(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """A retry before cursor persistence can see more events, including identical text at different IDs."""
    worker, backend = harness.worker, harness.backend
    poll = worker.start(harness.call_id)
    assert poll is not None
    deltas = [
        PydanticAIStreamRunEvent(
            id=event_id,
            run_id=backend.run_id,
            data=PartStartEvent(index=0, part=TextPart(content=text)),
            agent_message_delta=text,
        )
        for event_id, text in (("9-0", "First "), ("9-1", "part "), ("10-0", "part "), ("10-1", "last"))
    ]
    backend.pages[poll.cursor] = RunEventsResponse(run_id=backend.run_id, events=deltas[:2], next_cursor="9-1")
    assert worker.observe(poll) == NativePoll(harness.call_id, "9-1")
    # Simulate a committed first message followed by a crash before the cursor advanced.
    backend.pages[poll.cursor] = RunEventsResponse(run_id=backend.run_id, events=deltas[:3], next_cursor="10-0")
    assert worker.observe(poll) == NativePoll(harness.call_id, "10-0")
    assert worker.observe(poll) == NativePoll(harness.call_id, "10-0")
    # A slower reader of the first event must not add a stale prefix after the retry.
    backend.pages[poll.cursor] = RunEventsResponse(run_id=backend.run_id, events=deltas[:1], next_cursor="9-0")
    assert worker.observe(poll) == NativePoll(harness.call_id, "9-0")
    terminal = RunFailedEvent(
        id="11-0",
        run_id=backend.run_id,
        data=RunFailedEventData(error="failed", error_type=RunFailureType.MODEL_INVOKE_TIMEOUT_ERROR),
    )
    backend.pages[poll.cursor] = RunEventsResponse(
        run_id=backend.run_id, events=[*deltas, terminal], next_cursor=terminal.id
    )
    backend.checkpoint_unavailable = True
    assert worker.observe(poll) == poll
    backend.checkpoint_unavailable = False
    assert worker.observe(poll) is None

    detail = AgentCallLogs(SQLAlchemyAgentCallLogs(sqlite_session_factory)).detail(harness.scope, harness.call_id)
    assert detail.status_details.reason == "native_model_provider_timeout"
    assert [message.payload for message in detail.messages] == [
        {"text": "First part "},
        {"text": "part "},
        {"text": "last"},
    ]
    assert detail.output == {"text": "First part part last"}


def test_one_submit_and_replayed_progress_before_authoritative_output(harness: _Harness) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll == NativePoll(harness.call_id)
    assert harness.worker.start(harness.call_id) == poll
    (attempt,) = harness.backend.starts
    assert attempt.permit.snapshot_id == "published-at-dispatch"
    assert attempt.input_data == "only explicit input"

    run_id = harness.backend.run_id
    progress = PydanticAIStreamRunEvent(
        id="1-0",
        run_id=run_id,
        data=PartStartEvent(index=0, part=TextPart(content="Reading")),
        agent_message_delta="Reading",
    )
    terminal = RunSucceededEvent(
        id="2-0", run_id=run_id, data=RunSucceededEventData(output="Done", session_snapshot=SessionSnapshot())
    )
    harness.backend.pages["0-0"] = RunEventsResponse(run_id=run_id, events=[progress], next_cursor="1-0")
    harness.backend.pages["1-0"] = RunEventsResponse(run_id=run_id, events=[terminal], next_cursor="2-0")
    assert poll is not None
    next_poll = harness.worker.observe(poll)
    assert next_poll == NativePoll(harness.call_id, "1-0")
    assert harness.worker.observe(poll) == next_poll
    assert [message.payload for message in harness.calls.list_messages(harness.scope, harness.call_id)] == [
        {"text": "Reading"}
    ]
    assert next_poll is not None
    harness.backend.checkpoint_unavailable = True
    assert harness.worker.observe(next_poll) == next_poll
    assert harness.calls.get_call(harness.scope, harness.call_id).status == CallStatus.RUNNING
    harness.backend.checkpoint_unavailable = False
    assert harness.worker.observe(next_poll) is None
    assert harness.backend.terminals == [terminal]
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.execution_ref == run_id
    assert view.output_data == "Done"
    assert view.status == CallStatus.SUCCEEDED


@pytest.mark.parametrize(
    ("error", "status", "reason"),
    [
        (
            NativeChildUnavailableError("material_handoff_unavailable"),
            CallStatus.NOT_EXECUTED,
            "material_handoff_unavailable",
        ),
        (TimeoutError(), CallStatus.OUTCOME_UNKNOWN, "native_submission_unknown"),
    ],
)
def test_preparation_rejection_and_uncertain_submission_never_redispatch(
    harness: _Harness, error: Exception, status: CallStatus, reason: str
) -> None:
    harness.backend.error = error
    assert harness.worker.start(harness.call_id) is None
    assert harness.worker.start(harness.call_id) is None
    assert len(harness.backend.starts) == 1
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == status
    assert view.terminal_reason == reason


def test_closed_parent_can_observe_confirmation_of_its_exact_child_stop(harness: _Harness) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    harness.calls.close_parent(harness.scope)
    next_poll = harness.worker.observe(poll)
    assert next_poll == NativePoll(harness.call_id, stop_sent=True)
    assert harness.backend.stops == [harness.backend.run_id]
    assert harness.calls.get_call(harness.scope, harness.call_id).status == CallStatus.RUNNING

    terminal = RunCancelledEvent(id="1-0", run_id=harness.backend.run_id)
    harness.backend.pages["0-0"] = RunEventsResponse(
        run_id=harness.backend.run_id, events=[terminal], next_cursor="1-0"
    )
    assert next_poll is not None
    assert harness.worker.observe(next_poll) is None
    assert harness.calls.get_call(harness.scope, harness.call_id).status == CallStatus.STOPPED


@pytest.mark.parametrize("committed", [False, True])
def test_retry_binds_the_known_run_without_resubmitting(
    harness: _Harness, committed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = harness.calls.record_started

    def interrupted(scope: ParentScope, call_id: str, token: str, execution_ref: str) -> None:
        if committed:
            original(scope, call_id, token, execution_ref)
        raise TimeoutError("lost database response")

    monkeypatch.setattr(harness.calls, "record_started", interrupted)
    with pytest.raises(NativeBindingPendingError) as error:
        harness.worker.start(harness.call_id)
    assert error.value.execution_ref == harness.backend.run_id
    assert len(harness.backend.starts) == 1

    monkeypatch.setattr(harness.calls, "record_started", original)
    assert harness.worker.bind_started(harness.call_id, error.value.execution_ref) == NativePoll(harness.call_id)
    assert harness.calls.get_call(harness.scope, harness.call_id).execution_ref == harness.backend.run_id
    assert len(harness.backend.starts) == 1


def test_losing_the_backend_record_preserves_uncertainty_without_resubmission(harness: _Harness) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    harness.backend.read_error = NativeObservationUnavailableError(run_missing=True)

    assert harness.worker.observe(poll) is None
    assert harness.worker.start(harness.call_id) == NativePoll(harness.call_id)
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.OUTCOME_UNKNOWN
    assert view.execution_ref == harness.backend.run_id
    assert view.terminal_at is None
    assert len(harness.backend.starts) == 1


@pytest.mark.parametrize("wrong_identity", ["page", "event"])
def test_foreign_native_page_or_event_cannot_finish_this_call_or_change_another_call(
    harness: _Harness, wrong_identity: str
) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    other = harness.calls.admit(harness.scope, AdmissionRequest("other", Target(TargetKind.DIFY, _id()), "other input"))
    wrong_run = uuid4().hex
    terminal = RunSucceededEvent(
        id="1-0",
        run_id=wrong_run if wrong_identity == "event" else harness.backend.run_id,
        data=RunSucceededEventData(output="foreign output", session_snapshot=SessionSnapshot()),
    )
    harness.backend.pages[poll.cursor] = RunEventsResponse(
        run_id=wrong_run if wrong_identity == "page" else harness.backend.run_id, events=[terminal]
    )

    assert harness.worker.observe(poll) is None

    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.OUTCOME_UNKNOWN
    assert view.terminal_reason == "native_execution_mismatch"
    assert view.execution_ref == harness.backend.run_id
    assert view.output_data is None
    assert view.terminal_at is None
    assert harness.backend.terminals == []
    assert harness.calls.list_messages(harness.scope, harness.call_id) == ()
    untouched = harness.calls.get_call(harness.scope, other.call_id)
    assert untouched.status == CallStatus.QUEUED
    assert untouched.output_data is None


def _timed_worker(harness: _Harness, sessions: sessionmaker[Session], clock: datetime) -> NativeAgentCallWorker:
    return NativeAgentCallWorker(
        calls=harness.calls,
        work=AgentCallRuntimeRegistration(sessions),
        runtime=harness.backend,
        events=harness.backend,
        clock=lambda: clock,
    )


def test_transient_read_retries_same_cursor_and_stops_exactly_at_boundary_once(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    initial = harness.worker.start(harness.call_id)
    assert initial is not None
    harness.calls.request_stop(harness.scope, harness.call_id)
    boundary = harness.calls.get_call(harness.scope, harness.call_id).stop_requested_at
    assert boundary is not None
    poll = NativePoll(harness.call_id, "7-0")
    harness.backend.read_error = NativeObservationUnavailableError()
    before = _timed_worker(harness, sqlite_session_factory, boundary - timedelta(microseconds=1))
    assert before.observe(poll) == poll
    assert harness.backend.stops == []
    exact = _timed_worker(harness, sqlite_session_factory, boundary)

    stopped = exact.observe(poll)

    assert stopped == NativePoll(harness.call_id, "7-0", stop_sent=True)
    assert harness.backend.stops == [harness.backend.run_id]
    assert stopped is not None
    assert exact.observe(stopped) == stopped
    assert harness.backend.stops == [harness.backend.run_id]
    assert harness.calls.get_call(harness.scope, harness.call_id).status == CallStatus.RUNNING
    harness.backend.read_error = None
    terminal = RunCancelledEvent(id="8-0", run_id=harness.backend.run_id)
    harness.backend.pages["7-0"] = RunEventsResponse(
        run_id=harness.backend.run_id, events=[terminal], next_cursor="8-0"
    )
    assert exact.observe(stopped) is None
    assert harness.calls.get_call(harness.scope, harness.call_id).status == CallStatus.STOPPED


def test_authoritative_terminal_wins_over_elapsed_grace_without_an_extra_cancel(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    harness.calls.close_parent(harness.scope)
    boundary = harness.calls.get_call(harness.scope, harness.call_id).stop_requested_at
    assert boundary is not None
    terminal = RunSucceededEvent(
        id="2-0",
        run_id=harness.backend.run_id,
        data=RunSucceededEventData(output="late fact", session_snapshot=SessionSnapshot()),
    )
    harness.backend.pages[poll.cursor] = RunEventsResponse(run_id=harness.backend.run_id, events=[terminal])
    late = _timed_worker(harness, sqlite_session_factory, boundary + timedelta(minutes=2))

    assert late.observe(poll) is None

    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.SUCCEEDED
    assert view.output_data == "late fact"
    assert harness.backend.stops == []
    assert harness.calls.offer_result(harness.scope, harness.call_id) is None


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("read_error", "native_outcome_unavailable"),
        ("empty_page", "native_terminal_unconfirmed"),
        ("checkpoint", "native_checkpoint_unavailable"),
    ],
)
def test_elapsed_stop_grace_remains_unconfirmed_without_releasing_or_resubmitting(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], failure: str, reason: str
) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    harness.calls.request_stop(harness.scope, harness.call_id)
    boundary = harness.calls.get_call(harness.scope, harness.call_id).stop_requested_at
    assert boundary is not None
    if failure == "read_error":
        harness.backend.read_error = NativeObservationUnavailableError()
    elif failure == "checkpoint":
        harness.backend.checkpoint_unavailable = True
        terminal = RunSucceededEvent(
            id="2-0",
            run_id=harness.backend.run_id,
            data=RunSucceededEventData(output="not yet durable", session_snapshot=SessionSnapshot()),
        )
        harness.backend.pages[poll.cursor] = RunEventsResponse(run_id=harness.backend.run_id, events=[terminal])
    elapsed = _timed_worker(harness, sqlite_session_factory, boundary + timedelta(minutes=1))

    assert elapsed.observe(poll) is None

    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.STOP_UNCONFIRMED
    assert view.terminal_reason == reason
    assert view.terminal_at is None
    assert view.stop_confirmed_at is None
    assert elapsed.start(harness.call_id) == NativePoll(harness.call_id)
    assert harness.backend.stops == ([harness.backend.run_id] if failure != "checkpoint" else [])
    assert len(harness.backend.starts) == 1


def test_parent_close_between_claim_and_preparation_rejects_without_starting(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = harness.calls.get_dispatch

    def closed(scope: ParentScope, call_id: str, token: str) -> DispatchInput:
        harness.calls.close_parent(scope)
        return original(scope, call_id, token)

    monkeypatch.setattr(harness.calls, "get_dispatch", closed)

    assert harness.worker.start(harness.call_id) is None

    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.terminal_reason == "parent_not_active"
    assert view.execution_ref is None
    assert harness.worker.bind_started(harness.call_id, harness.backend.run_id) is None
    assert harness.calls.get_call(harness.scope, harness.call_id).execution_ref is None
    assert harness.backend.starts == []


def test_missing_work_and_wrong_known_runner_cannot_create_or_rebind(harness: _Harness) -> None:
    missing = _id()
    assert harness.worker.start(missing) is None
    assert harness.worker.bind_started(missing, harness.backend.run_id) is None
    assert harness.worker.observe(NativePoll(missing)) is None
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    assert harness.worker.bind_started(harness.call_id, uuid4().hex) is None
    assert harness.calls.get_call(harness.scope, harness.call_id).execution_ref == harness.backend.run_id
    assert len(harness.backend.starts) == 1


@pytest.mark.parametrize(
    ("error_type", "expected_reason"),
    [
        (RunFailureType.MODEL_INVOKE_TIMEOUT_ERROR, "native_model_provider_timeout"),
        (None, "native_execution_failed"),
    ],
)
def test_native_failure_remains_a_failed_fact_without_success_output(
    harness: _Harness, error_type: RunFailureType | None, expected_reason: str
) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None
    terminal = RunFailedEvent(
        id="1-0",
        run_id=harness.backend.run_id,
        data=RunFailedEventData(error="provider failed", error_type=error_type),
    )
    harness.backend.pages[poll.cursor] = RunEventsResponse(run_id=harness.backend.run_id, events=[terminal])

    assert harness.worker.observe(poll) is None

    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.FAILED
    assert view.terminal_reason == expected_reason
    assert view.output_data is None


@pytest.mark.parametrize("visible_immediately", [False, True])
def test_recovery_of_lost_submit_reads_original_admission_without_post(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], visible_immediately: bool
) -> None:
    calls = harness.calls
    lookup_keys: list[str] = []
    now = naive_utc_now()

    def lookup(key: str) -> str | None:
        lookup_keys.append(key)
        return harness.backend.run_id if visible_immediately or len(lookup_keys) > 1 else None

    scheduler = SqlAlchemyNativeCallScheduling(
        sqlite_session_factory, submission_lease=timedelta(seconds=30), retry_interval=timedelta(seconds=5)
    )
    worker = NativeAgentCallWorker(
        calls=calls,
        work=AgentCallRuntimeRegistration(sqlite_session_factory),
        runtime=harness.backend,
        events=harness.backend,
        clock=lambda: now,
        scheduling=scheduler,
        find_execution=lookup,
    )
    harness.backend.error = TimeoutError("response lost after accepted submit")
    poll = worker.start(harness.call_id)
    if not visible_immediately:
        assert poll is None
        assert worker.due_recovery() == ()
        now += timedelta(seconds=5)
        assert worker.due_recovery() == (harness.call_id,)
        poll = worker.start(harness.call_id)
    assert poll is not None
    assert lookup_keys == [f"agent-call-native:{harness.call_id}"] * (1 if visible_immediately else 2)
    assert len(harness.backend.starts) == 1
    calls.request_stop(harness.scope, harness.call_id)
    terminal = RunCancelledEvent(id="1-0", run_id=harness.backend.run_id)
    harness.backend.pages["0-0"] = RunEventsResponse(run_id=harness.backend.run_id, events=[terminal])
    assert worker.observe(poll) is None
    result = calls.get_call(harness.scope, harness.call_id)
    assert result.execution_ref == harness.backend.run_id
    assert result.status == CallStatus.STOPPED
    assert result.stop_confirmed_source == "native_run_event"


def test_late_read_only_miss_cannot_erase_a_concurrently_bound_receipt(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    permit = harness.calls.dispatch(harness.scope, harness.call_id)
    assert permit is not None
    now = naive_utc_now() + timedelta(seconds=2)

    def lookup(key: str) -> None:
        assert key == f"agent-call-native:{harness.call_id}"
        harness.calls.record_started(harness.scope, harness.call_id, permit.dispatch_token, harness.backend.run_id)

    scheduler = SqlAlchemyNativeCallScheduling(
        sqlite_session_factory, submission_lease=timedelta(seconds=1), retry_interval=timedelta(seconds=1)
    )
    worker = NativeAgentCallWorker(
        calls=harness.calls,
        work=AgentCallRuntimeRegistration(sqlite_session_factory),
        runtime=harness.backend,
        events=harness.backend,
        clock=lambda: now,
        scheduling=scheduler,
        find_execution=lookup,
    )
    assert worker.start(harness.call_id) is None
    result = harness.calls.get_call(harness.scope, harness.call_id)
    assert result.status == CallStatus.RUNNING
    assert result.execution_ref == harness.backend.run_id
    assert result.wait_ended_at is None
    assert harness.backend.starts == []


@pytest.mark.parametrize("workers_missed_recovery_window", [False, True])
def test_deadline_persists_stop_before_read_only_lookup_of_lost_submission(
    harness: _Harness,
    sqlite_session_factory: sessionmaker[Session],
    workers_missed_recovery_window: bool,
) -> None:
    now = naive_utc_now()
    lookup_keys: list[str] = []

    def lookup(key: str) -> str | None:
        lookup_keys.append(key)
        view = harness.calls.get_call(harness.scope, harness.call_id)
        if len(lookup_keys) == 1:
            assert view.stop_requested_at is None
            return None
        assert view.stop_requested_at is not None
        assert view.stop_requested_reason == "deadline_exceeded"
        return harness.backend.run_id if len(lookup_keys) > 2 else None

    interval = timedelta(seconds=5)
    scheduler = SqlAlchemyNativeCallScheduling(
        sqlite_session_factory, submission_lease=timedelta(seconds=30), retry_interval=interval
    )
    worker = NativeAgentCallWorker(
        calls=harness.calls,
        work=AgentCallRuntimeRegistration(sqlite_session_factory),
        runtime=harness.backend,
        events=harness.backend,
        clock=lambda: now,
        scheduling=scheduler,
        find_execution=lookup,
    )
    harness.backend.error = TimeoutError("response lost after submission")
    assert worker.start(harness.call_id) is None
    original = harness.calls.get_call(harness.scope, harness.call_id)
    assert original.status == CallStatus.OUTCOME_UNKNOWN
    assert original.wait_ended_reason == "native_submission_unknown"
    assert original.deadline_at is not None

    now = original.deadline_at
    if workers_missed_recovery_window:
        now += timedelta(minutes=6)
    assert worker.due_recovery() == (harness.call_id,)
    assert worker.start(harness.call_id) is None
    unconfirmed = harness.calls.get_call(harness.scope, harness.call_id)
    assert unconfirmed.status == CallStatus.STOP_UNCONFIRMED
    assert unconfirmed.stop_requested_reason == "deadline_exceeded"
    assert unconfirmed.wait_ended_at == original.wait_ended_at
    assert unconfirmed.wait_ended_reason == original.wait_ended_reason
    assert unconfirmed.execution_ref is None
    assert unconfirmed.stop_confirmed_at is None
    assert harness.backend.stops == []

    now += interval
    if workers_missed_recovery_window:
        assert worker.due_recovery() == ()
        assert worker.start(harness.call_id) is None
        assert len(lookup_keys) == 2
    else:
        poll = worker.start(harness.call_id)
        assert poll is not None
        worker.observe(poll)
        assert harness.backend.stops == [harness.backend.run_id]
        assert harness.calls.get_call(harness.scope, harness.call_id).stop_confirmed_at is None
        terminal = RunCancelledEvent(id="1-0", run_id=harness.backend.run_id)
        harness.backend.pages["0-0"] = RunEventsResponse(run_id=harness.backend.run_id, events=[terminal])
        now += interval
        assert worker.observe(poll) is None
        stopped = harness.calls.get_call(harness.scope, harness.call_id)
        assert stopped.status == CallStatus.STOPPED
        assert stopped.stop_confirmed_source == "native_run_event"
        assert stopped.wait_ended_reason == original.wait_ended_reason
    assert set(lookup_keys) == {f"agent-call-native:{harness.call_id}"}
    assert len(harness.backend.starts) == 1


def _recovering_worker(
    harness: _Harness,
    sessions: sessionmaker[Session],
    *,
    clock: Callable[[], datetime],
    lookup: Callable[[str], str | None] | None = None,
) -> tuple[NativeAgentCallWorker, SqlAlchemyNativeCallScheduling]:
    scheduler = SqlAlchemyNativeCallScheduling(
        sessions, submission_lease=timedelta(seconds=2), retry_interval=timedelta(seconds=5)
    )
    worker = NativeAgentCallWorker(
        calls=harness.calls,
        work=AgentCallRuntimeRegistration(sessions),
        runtime=harness.backend,
        events=harness.backend,
        clock=clock,
        scheduling=scheduler,
        find_execution=lookup,
    )
    return worker, scheduler


def test_lookup_outage_after_a_worker_crash_keeps_original_permit(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    permit = harness.calls.dispatch(harness.scope, harness.call_id)
    assert permit is not None
    deadline = naive_utc_now() + timedelta(seconds=3)
    looked_up: list[str] = []

    def unavailable(key: str) -> str:
        looked_up.append(key)
        raise NativeObservationUnavailableError()

    worker, _ = _recovering_worker(harness, sqlite_session_factory, clock=lambda: deadline, lookup=unavailable)
    assert worker.due_recovery() == (harness.call_id,)
    assert worker.start(harness.call_id) is None
    assert worker.start(harness.call_id) is None
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.OUTCOME_UNKNOWN
    assert view.terminal_reason == "native_submission_unknown"
    assert view.execution_ref is None
    assert looked_up == [f"agent-call-native:{harness.call_id}"]
    assert harness.backend.starts == []


def test_post_outage_follows_receipt_already_bound_by_other_worker(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    start = harness.backend.start

    def accepted_elsewhere(attempt: DispatchInput) -> str:
        native_id = start(attempt)
        harness.calls.record_started(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token, native_id)
        raise TimeoutError("first worker lost its response after another worker recovered it")

    def unexpected_lookup(key: str) -> None:
        pytest.fail(f"A recovered receipt must not trigger a further lookup for {key}")

    worker, _ = _recovering_worker(harness, sqlite_session_factory, clock=naive_utc_now, lookup=unexpected_lookup)
    monkeypatch.setattr(harness.backend, "start", accepted_elsewhere)

    assert worker.start(harness.call_id) == NativePoll(harness.call_id)
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.RUNNING
    assert view.execution_ref == harness.backend.run_id
    assert view.wait_ended_at is None
    assert len(harness.backend.starts) == 1


def test_observer_lease_and_lost_cancel_ack_ignore_stale_broker_state(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    now = naive_utc_now()
    worker, scheduler = _recovering_worker(harness, sqlite_session_factory, clock=lambda: now)
    assert worker.start(harness.call_id) is not None
    harness.calls.request_stop(harness.scope, harness.call_id)
    old_worker = scheduler.claim_observation(harness.call_id, now)
    assert old_worker is not None

    def cancel_with_first_receipt_missing(execution_ref: str) -> bool:
        harness.backend.stops.append(execution_ref)
        return len(harness.backend.stops) > 1

    monkeypatch.setattr(harness.backend, "request_stop", cancel_with_first_receipt_missing)
    stale_poll = NativePoll(harness.call_id, cursor="9-0", stop_sent=True)
    assert worker.observe(stale_poll) is None
    assert harness.backend.reads == []

    now += timedelta(seconds=31)
    assert worker.observe(stale_poll) == NativePoll(harness.call_id)
    rejected = harness.calls.get_call(harness.scope, harness.call_id)
    assert rejected.cancel_dispatched_at is None
    assert rejected.stop_confirmed_at is None
    now += timedelta(seconds=1)

    assert worker.observe(stale_poll) == NativePoll(harness.call_id, stop_sent=True)
    accepted = harness.calls.get_call(harness.scope, harness.call_id)
    assert accepted.cancel_dispatched_at is not None
    assert accepted.stop_confirmed_at is None
    assert accepted.status == CallStatus.RUNNING
    assert harness.backend.stops == [harness.backend.run_id, harness.backend.run_id]

    now += timedelta(seconds=1)
    assert worker.observe(NativePoll(harness.call_id)) == NativePoll(harness.call_id, stop_sent=True)
    assert harness.backend.stops == [harness.backend.run_id, harness.backend.run_id]
    assert harness.backend.reads == ["0-0", "0-0", "0-0"]


def test_expired_running_call_records_stop_intent_before_sending_cancel(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    first = harness.worker.start(harness.call_id)
    assert first is not None
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.deadline_at is not None
    assert view.stop_requested_at is None
    expired = _timed_worker(harness, sqlite_session_factory, view.deadline_at)

    assert expired.observe(first) == NativePoll(harness.call_id, stop_sent=True)
    stopped = harness.calls.get_call(harness.scope, harness.call_id)
    assert stopped.stop_requested_reason == "deadline_exceeded"
    assert stopped.wait_ended_reason == "deadline_exceeded"
    assert stopped.cancel_dispatched_at is not None
    assert stopped.stop_confirmed_at is None
    assert harness.backend.stops == [harness.backend.run_id]


def test_queued_delivery_loses_race_to_parent_close_before_dispatch(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispatch = harness.calls.dispatch

    def parent_closed(scope: ParentScope, call_id: str) -> DispatchPermit | None:
        harness.calls.close_parent(scope)
        return dispatch(scope, call_id)

    monkeypatch.setattr(harness.calls, "dispatch", parent_closed)
    assert harness.worker.start(harness.call_id) is None
    view = harness.calls.get_call(harness.scope, harness.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.execution_ref is None
    assert harness.backend.starts == []


def test_observer_does_not_read_backend_after_its_scoped_attempt_disappears(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    poll = harness.worker.start(harness.call_id)
    assert poll is not None

    def missing(scope: ParentScope, call_id: str, dispatch_token: str) -> DispatchInput:
        assert scope == harness.scope
        assert call_id == harness.call_id
        assert dispatch_token
        raise CallNotFoundError("retention removed the owning attempt")

    monkeypatch.setattr(harness.calls, "get_dispatch", missing)
    assert harness.worker.observe(poll) is None
    assert harness.backend.reads == []
    assert harness.backend.stops == []
