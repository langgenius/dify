"""Exercise worker orchestration against the real Call and Invocation ledgers."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import JsonValue, TypeAdapter
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.account import Tenant
from models.external_agent import ExternalAgentInvocation
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from repositories.agent_calls.scheduling import SqlAlchemyNativeCallScheduling
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DeliveryKind,
    DispatchInput,
    MessageKind,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
)
from services.agent_calls.external_contracts import (
    ExternalCallSnapshot,
    ExternalCallState,
    ExternalCallUnavailableError,
    ExternalCancelReceipt,
)
from services.agent_calls.external_execution import ExternalAgentCallWorker
from services.agent_calls.scheduling import TERMINAL_GRACE, DispatchLimits
from services.agent_calls.service import AgentCallService


def _id() -> str:
    return str(uuid4())


@dataclass
class Clock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now


@dataclass(frozen=True)
class ConnectedRevision:
    revision: str

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.tenant_id
        assert request.target.id
        assert pinned_snapshot_id in (None, self.revision)
        return PolicyDecision(True)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.tenant_id
        assert queued.target.kind in (TargetKind.EXTERNAL, TargetKind.DIFY)
        return PolicyDecision(True, self.revision)


@dataclass
class ProviderScript:
    """Supply scripted provider responses while retaining the actual SQL association."""

    sessions: sessionmaker[Session]
    initial: list[ExternalCallState] = field(default_factory=list)
    next_state: ExternalCallState = ExternalCallState.INPUT_REQUIRED
    lost_reply: bool = False
    pre_send_failure: bool = False
    unusable_receipt: bool = False
    cancel_result: ExternalCallState | None = None
    input_progress: JsonValue = None
    submitted: list[str] = field(default_factory=list)
    supplements: list[tuple[str, str | None, int, JsonValue]] = field(default_factory=list)
    cancels: list[tuple[str, str | None]] = field(default_factory=list)
    snapshots: dict[str, ExternalCallSnapshot] = field(default_factory=dict)

    def _save(
        self, attempt: DispatchInput, state: ExternalCallState, *, submitted: bool = False
    ) -> ExternalCallSnapshot:
        scope, permit = attempt.scope, attempt.permit
        previous = self.snapshots.get(permit.call_id)
        direct_message = submitted and state == ExternalCallState.SUCCEEDED
        task_id = None if direct_message else previous.task_id if previous else f"task:{permit.call_id}"
        context_id = f"context:{permit.call_id}" if task_id is not None else None
        question = {ExternalCallState.INPUT_REQUIRED: "Which warehouse?", ExternalCallState.AUTH_REQUIRED: "Authorize"}
        version = previous.version if previous else 0
        if previous is None or previous.state != state:
            version += 1
        snapshot = ExternalCallSnapshot(
            invocation_id=permit.call_id,
            task_id=task_id,
            context_id=context_id,
            state=state,
            action={"question": question[state]} if state in question else None,
            output=(
                "finished"
                if state == ExternalCallState.SUCCEEDED
                else self.input_progress
                if state == ExternalCallState.INPUT_REQUIRED
                else None
            ),
            can_supplement=state == ExternalCallState.INPUT_REQUIRED,
            version=version,
            execution_state=state.value if state != ExternalCallState.UNKNOWN else None,
        )
        with self.sessions.begin() as session:
            row = session.get(ExternalAgentInvocation, permit.call_id)
            if row is None:
                row = ExternalAgentInvocation(
                    id=permit.call_id,
                    tenant_id=scope.tenant_id,
                    app_id=scope.app_id,
                    initiator_id=scope.principal_id,
                    agent_id=permit.target.id,
                    binding_epoch=permit.context_id,
                    connection_revision_id=permit.snapshot_id,
                    origin="agent_call",
                    request_key=permit.call_id,
                    execution_key=permit.call_id,
                    runtime_snapshot={"scope": {"actor_role": scope.principal_kind.value}},
                    submission_state="accepted",
                )
                session.add(row)
            row.remote_task_id, row.remote_context_id = task_id, context_id
            if snapshot.execution_state is not None:
                row.remote_state = snapshot.execution_state
            row.response_payload = TypeAdapter(ExternalCallSnapshot).dump_python(snapshot, mode="json")
        self.snapshots[permit.call_id] = snapshot
        return snapshot

    def submit(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        if self.pre_send_failure:
            raise ExternalCallUnavailableError("external_revision_changed")
        self.submitted.append(attempt.permit.call_id)
        if self.unusable_receipt:
            raise OSError("fixture never received a task identifier")
        persisted = self._save(attempt, self.initial.pop(0), submitted=True)
        if self.lost_reply:
            raise OSError("fixture lost the returned receipt")
        return persisted

    def recover(self, scope: ParentScope, call_id: str) -> ExternalCallSnapshot | None:
        assert scope.tenant_id
        return self.snapshots.get(call_id)

    def query(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        return self._save(attempt, self.next_state)

    def supplement(self, attempt: DispatchInput, sequence: int, payload: JsonValue) -> ExternalCallSnapshot:
        current = self.snapshots[attempt.permit.call_id]
        self.supplements.append((attempt.permit.call_id, current.task_id, sequence, payload))
        # An accepted supplement can leave the actual provider Task waiting.
        return current

    def cancel(self, attempt: DispatchInput) -> ExternalCancelReceipt:
        current = self.snapshots[attempt.permit.call_id]
        self.cancels.append((attempt.permit.call_id, current.task_id))
        observation = self._save(attempt, self.cancel_result) if self.cancel_result is not None else None
        return ExternalCancelReceipt(accepted=True, observation=observation)


@dataclass(frozen=True)
class Execution:
    worker: ExternalAgentCallWorker
    calls: AgentCallService
    clock: Clock
    provider: ProviderScript
    scope: ParentScope
    target: Target

    def tick(self, call_id: str) -> bool:
        self.clock.now += timedelta(seconds=6)
        return self.worker.run_once(call_id)


@pytest.fixture
def execution(sqlite_session_factory: sessionmaker[Session]) -> Execution:
    repository = SqlAlchemyAgentCallRepository(
        sqlite_session_factory,
        dispatch_limits=lambda _: DispatchLimits(8, frozenset(TargetKind)),
        call_timeout=timedelta(seconds=30),
    )
    clock = Clock(naive_utc_now())
    calls = AgentCallService(repository, ConnectedRevision(_id()), clock=clock)
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="External Call workspace")
        session.add(tenant)
        session.flush()
        tenant_id = tenant.id
    scope = ParentScope(
        tenant_id,
        _id(),
        _id(),
        _id(),
        _id(),
        PrincipalKind.ACCOUNT,
        _id(),
        ParentSurface.AGENT_APP,
        conversation_id=_id(),
    )
    calls.register_parent(ParentRegistration(scope, clock.now + timedelta(minutes=5)))
    provider = ProviderScript(sqlite_session_factory)
    worker = ExternalAgentCallWorker(
        calls=calls,
        work=AgentCallRuntimeRegistration(sqlite_session_factory),
        transport=provider,
        scheduling=SqlAlchemyNativeCallScheduling(
            sqlite_session_factory,
            submission_lease=timedelta(seconds=12),
            retry_interval=timedelta(seconds=5),
            target_kinds=frozenset({TargetKind.EXTERNAL}),
        ),
        clock=clock,
    )
    return Execution(worker, calls, clock, provider, scope, Target(TargetKind.EXTERNAL, _id()))


def test_matching_wait_delivers_input_before_terminal_and_answers_original_task(execution: Execution) -> None:
    execution.provider.initial.extend([ExternalCallState.INPUT_REQUIRED, ExternalCallState.SUCCEEDED])
    execution.provider.input_progress = {"text": "Scoped partial inventory"}
    calls, scope = execution.calls, execution.scope
    first = calls.admit(scope, AdmissionRequest("first", execution.target, "request")).call_id
    second = calls.admit(scope, AdmissionRequest("second", execution.target, "independent")).call_id
    assert set(execution.worker.due_recovery()) == {first, second}
    assert execution.tick(first)
    assert not execution.tick(second)
    action = calls.peek_delivery(scope, first)
    assert action.kind == DeliveryKind.ACTIONABLE
    assert action.message is not None
    assert action.message.payload == {
        "question": "Which warehouse?",
        "kind": "input_required",
        "partial_output": {"text": "Scoped partial inventory"},
    }
    assert calls.peek_delivery(scope, second).kind == DeliveryKind.TERMINAL
    task = execution.provider.snapshots[first].task_id

    assert calls.parent_delivery(scope).questions == (action,)

    reply = calls.append_supplement(scope, first, "answer", "Shanghai")
    assert execution.tick(first)
    assert execution.provider.supplements == [(first, task, reply.sequence, "Shanghai")]
    assert calls.get_call(scope, first).last_execution_state == "input-required"
    execution.provider.input_progress = {"text": "Later progress"}
    assert execution.tick(first)
    assert len(execution.provider.supplements) == 1
    assert calls.peek_delivery(scope, first).kind == DeliveryKind.PENDING
    assert not calls.parent_delivery(scope).questions
    assert any(event.kind == MessageKind.NEEDS_INPUT for event in calls.read_events(scope, first).items)
    assert [event.payload for event in calls.read_events(scope, first).items][-1] == {"text": "Later progress"}

    execution.provider.next_state = ExternalCallState.SUCCEEDED
    assert not execution.tick(first)
    result = calls.peek_delivery(scope, first, after_sequence=action.sequence)
    assert result.offer is not None
    assert result.offer.result.output_data == "finished"
    assert calls.get_call(scope, first).execution_ref == first


def test_auth_block_survives_cancel_acceptance_and_authoritative_terminal(execution: Execution) -> None:
    execution.provider.initial.append(ExternalCallState.AUTH_REQUIRED)
    execution.provider.next_state = ExternalCallState.AUTH_REQUIRED
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("auth", execution.target, "request")).call_id
    assert execution.tick(call_id)
    action = calls.peek_delivery(scope, call_id)
    assert action.kind == DeliveryKind.ACTIONABLE
    assert action.message is not None
    assert action.message.payload == {"question": "Authorize", "kind": "authorization_required"}
    ended = calls.peek_delivery(scope, call_id, after_sequence=action.sequence)
    assert ended.kind == DeliveryKind.ENDED
    assert ended.reason == "external_auth_required"
    assert execution.tick(call_id)
    accepted = calls.get_call(scope, call_id)
    assert accepted.cancel_dispatched_at is not None
    assert accepted.stop_confirmed_at is None
    assert accepted.last_execution_state == "auth-required"

    execution.provider.next_state = ExternalCallState.CANCELLED
    assert not execution.tick(call_id)
    settled = calls.get_call(scope, call_id)
    assert settled.status == CallStatus.STOPPED
    assert settled.stop_confirmed_source == "a2a_task_state"
    assert calls.peek_delivery(scope, call_id).kind == DeliveryKind.ACTIONABLE
    assert calls.peek_delivery(scope, call_id, after_sequence=action.sequence).kind == DeliveryKind.TERMINAL


@pytest.mark.parametrize("parent_closed", [False, True])
@pytest.mark.parametrize("winner", [ExternalCallState.SUCCEEDED, ExternalCallState.CANCELLED])
def test_cancel_observes_authoritative_terminal_without_replaying_committed_question(
    execution: Execution, parent_closed: bool, winner: ExternalCallState
) -> None:
    """The first Task terminal governs output; a previously closed Parent only retains history."""
    execution.provider.initial.append(ExternalCallState.INPUT_REQUIRED)
    execution.provider.input_progress = {"text": "retained partial"}
    execution.provider.cancel_result = winner
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("race", execution.target, "original request")).call_id
    assert execution.tick(call_id)
    recorded_question = calls.list_messages(scope, call_id)[-1]
    assert recorded_question.payload == {"question": "Which warehouse?", "kind": "input_required"}
    first_task = execution.provider.snapshots[call_id].task_id

    if parent_closed:
        calls.close_parent(scope)
    else:
        assert calls.request_stop(scope, call_id) == (call_id,)
    assert not execution.tick(call_id)

    latest = calls.get_call(scope, call_id)
    assert latest.execution_ref == call_id
    assert latest.cancel_dispatched_at is not None
    assert latest.last_execution_state == winner.value
    if winner == ExternalCallState.SUCCEEDED:
        assert latest.status == CallStatus.SUCCEEDED
        assert latest.output_data == "finished"
        assert latest.stop_confirmed_at is None
    else:
        assert latest.status == CallStatus.STOPPED
        assert latest.stop_confirmed_source == "a2a_task_state"
        assert latest.stop_confirmed_at is not None
    assert calls.list_messages(scope, call_id)[-1] == recorded_question
    delivery = calls.peek_delivery(scope, call_id)
    assert delivery.message is None
    if parent_closed:
        assert delivery.kind == DeliveryKind.CLOSED
        assert delivery.offer is None
        assert calls.pending_result_offers(scope) == ()
    else:
        assert delivery.kind == DeliveryKind.TERMINAL
        assert delivery.offer is not None
        assert delivery.offer.result.output_data == latest.output_data
    assert not execution.tick(call_id)
    assert execution.provider.submitted == [call_id]
    assert execution.provider.cancels == [(call_id, first_task)]
    assert execution.provider.supplements == []


# spec: agent-v2-conversation-runtime/release-capacity-on-uncertain-outcomes
def test_unconfirmed_remote_tasks_release_shared_workspace_slots_before_reconciliation(execution: Execution) -> None:
    calls, scope, worker = execution.calls, execution.scope, execution.worker
    execution.provider.initial.extend([ExternalCallState.WORKING] * 8)
    tasks = [calls.admit(scope, AdmissionRequest(_id(), execution.target, "task")).call_id for _ in range(8)]
    for call_id in tasks:
        assert worker.run_once(call_id)
    for call_id in tasks[4:]:
        calls.request_stop(scope, call_id)

    run = _id()
    other = replace(
        scope, root_run_id=run, parent_run_id=run, app_id=_id(), parent_agent_id=_id(), conversation_id=_id()
    )
    calls.register_parent(ParentRegistration(other, execution.clock.now + timedelta(minutes=5)))
    queued = calls.admit(other, AdmissionRequest(_id(), Target(TargetKind.DIFY, _id()), "native"))
    # A stop request alone leaves the running Task in the shared budget.
    assert calls.dispatch(other, queued.call_id) is None

    execution.provider.next_state = ExternalCallState.UNKNOWN
    for call_id in tasks:
        assert worker.run_once(call_id)
    assert [calls.get_call(scope, call_id).status for call_id in tasks] == (
        [CallStatus.OUTCOME_UNKNOWN] * 4 + [CallStatus.STOP_UNCONFIRMED] * 4
    )
    # No clock advance. All eight permits can now go to independent work.
    assert calls.dispatch(other, queued.call_id) is not None
    for _ in range(7):
        receipt = calls.admit(other, AdmissionRequest(_id(), Target(TargetKind.DIFY, _id()), "native"))
        assert calls.dispatch(other, receipt.call_id) is not None
    blocked = calls.admit(other, AdmissionRequest(_id(), Target(TargetKind.DIFY, _id()), "blocked"))
    assert calls.dispatch(other, blocked.call_id) is None

    execution.provider.next_state = ExternalCallState.CANCELLED
    execution.clock.now += timedelta(seconds=6)
    for call_id in tasks:
        assert not worker.run_once(call_id)
        assert calls.get_call(scope, call_id).status == CallStatus.STOPPED
    assert execution.provider.submitted == tasks
    assert [call_id for call_id, _ in execution.provider.cancels] == tasks[4:]
    assert calls.dispatch(other, blocked.call_id) is None


def test_lost_receipt_uses_original_invocation_and_never_submits_again(execution: Execution) -> None:
    execution.provider.initial.append(ExternalCallState.WORKING)
    execution.provider.lost_reply = True
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("uncertain", execution.target, "request")).call_id
    assert not execution.tick(call_id)
    assert calls.get_call(scope, call_id).status == CallStatus.OUTCOME_UNKNOWN
    assert execution.tick(call_id)
    assert calls.get_call(scope, call_id).execution_ref == call_id
    assert execution.provider.submitted == [call_id]


def test_deadline_ends_local_wait_without_claiming_remote_cancellation(execution: Execution) -> None:
    execution.provider.initial.append(ExternalCallState.WORKING)
    execution.provider.next_state = ExternalCallState.WORKING
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("expiring", execution.target, "request")).call_id
    assert execution.tick(call_id)
    task = execution.provider.snapshots[call_id].task_id

    execution.clock.now += timedelta(seconds=30)
    assert execution.tick(call_id)
    assert execution.provider.cancels == [(call_id, task)]
    expired = calls.get_call(scope, call_id)
    assert expired.cancel_dispatched_at is not None
    assert expired.stop_requested_reason == "deadline_exceeded"
    assert expired.stop_confirmed_at is None
    assert expired.last_execution_state == "working"
    assert calls.peek_delivery(scope, call_id).kind == DeliveryKind.ENDED

    execution.clock.now += TERMINAL_GRACE
    assert not execution.tick(call_id)
    assert calls.get_call(scope, call_id).status == CallStatus.STOP_UNCONFIRMED
    assert execution.provider.cancels == [(call_id, task)]
    execution.provider.next_state = ExternalCallState.CANCELLED
    assert not execution.tick(call_id)
    confirmed = calls.get_call(scope, call_id)
    assert confirmed.status == CallStatus.STOPPED
    assert confirmed.stop_confirmed_source == "a2a_task_state"
    assert confirmed.last_execution_state == "canceled"
    assert execution.provider.cancels == [(call_id, task)]


def test_known_pre_send_rejection_has_no_execution_ref_or_remote_stop(execution: Execution) -> None:
    execution.provider.pre_send_failure = True
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("old-revision", execution.target, "request")).call_id
    assert not execution.tick(call_id)

    rejected = calls.get_call(scope, call_id)
    assert rejected.status == CallStatus.NOT_EXECUTED
    assert rejected.terminal_reason == "external_revision_changed"
    assert rejected.execution_ref is None
    assert execution.provider.submitted == []
    assert execution.provider.cancels == []
    assert call_id not in execution.worker.due_recovery()


def test_unknown_submission_with_no_task_cannot_be_replayed_or_canceled(execution: Execution) -> None:
    execution.provider.unusable_receipt = True
    calls, scope = execution.calls, execution.scope
    call_id = calls.admit(scope, AdmissionRequest("unknown-original", execution.target, "request")).call_id
    assert not execution.tick(call_id)
    assert calls.get_call(scope, call_id).status == CallStatus.OUTCOME_UNKNOWN
    assert not execution.tick(call_id)

    execution.clock.now += timedelta(seconds=30)
    assert not execution.tick(call_id)
    assert execution.provider.submitted == [call_id]
    assert execution.provider.cancels == []
    unresolved = calls.get_call(scope, call_id)
    assert unresolved.status == CallStatus.STOP_UNCONFIRMED
    assert unresolved.stop_requested_reason == "deadline_exceeded"
    assert unresolved.execution_ref is None
    assert unresolved.cancel_dispatched_at is None
