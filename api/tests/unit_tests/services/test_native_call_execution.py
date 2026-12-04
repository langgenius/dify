"""Exercise Native worker handoff with the durable Call repository."""

from dataclasses import dataclass, field
from datetime import timedelta
from uuid import uuid4

import pytest
from dify_agent.protocol import RunEventsResponse
from dify_agent.protocol.schemas import (
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic_ai.messages import PartStartEvent, TextPart
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchInput,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
)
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
    error: Exception | None = None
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
