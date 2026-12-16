"""Own External branches and durable remote facts using the actual Call and BYOA tables."""

from dataclasses import dataclass, replace
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.agent_call import AgentCall, AgentCallContext
from models.external_agent import ExternalAgentInvocation
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    ContextBusyError,
    DeliveryKind,
    DispatchPermit,
    InvalidCallStateError,
    MessageKind,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.service import AgentCallService


def _id() -> str:
    return str(uuid4())


@dataclass
class _CurrentConnection:
    revision: str

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        del scope, request
        if pinned_snapshot_id is None:
            return PolicyDecision(True)
        if pinned_snapshot_id != self.revision:
            return PolicyDecision(False, reason="version_unavailable")
        return PolicyDecision(True, snapshot_id=self.revision)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        del scope, queued
        return PolicyDecision(True, snapshot_id=self.revision)


@dataclass(frozen=True)
class _ExternalFixture:
    sessions: sessionmaker[Session]
    calls: AgentCallService
    policy: _CurrentConnection
    scope: ParentScope
    target: Target

    def registration(self, scope: ParentScope) -> None:
        self.calls.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=5)))

    def request(self, *, previous: str | None = None) -> AdmissionRequest:
        return AdmissionRequest(_id(), self.target, {"task": "an owned business task"}, previous_call_id=previous)

    def dispatch(self, *, scope: ParentScope | None = None, previous: str | None = None) -> DispatchPermit:
        scope = scope or self.scope
        receipt = self.calls.admit(scope, self.request(previous=previous))
        permit = self.calls.dispatch(scope, receipt.call_id)
        assert permit is not None
        assert permit.context_id == receipt.context_id
        return permit

    def create_invocation(
        self,
        permit: DispatchPermit,
        *,
        scope: ParentScope | None = None,
        task_id: str | None = "remote-task",
        context_id: str | None = "remote-context",
        state: str = "working",
        submission_state: str = "accepted",
    ) -> None:
        scope = scope or self.scope
        with self.sessions.begin() as session:
            session.add(
                ExternalAgentInvocation(
                    id=permit.call_id,
                    agent_id=permit.target.id,
                    tenant_id=scope.tenant_id,
                    app_id=scope.app_id,
                    initiator_id=scope.principal_id,
                    request_key=permit.call_id,
                    execution_key=permit.call_id,
                    origin="agent_call",
                    binding_epoch=permit.context_id,
                    connection_revision_id=permit.snapshot_id,
                    runtime_snapshot={"scope": {"actor_role": scope.principal_kind.value}},
                    submission_state=submission_state,
                    remote_state=state,
                    remote_task_id=task_id,
                    remote_context_id=context_id,
                    response_payload={
                        "state": state,
                        "task_id": task_id,
                        "context_id": context_id,
                        "can_supplement": state == "input-required",
                    },
                )
            )

    def bind(self, permit: DispatchPermit, *, scope: ParentScope | None = None) -> None:
        self.calls.record_external_started(scope or self.scope, permit.call_id, permit.dispatch_token, permit.call_id)

    def actual_state(self, permit: DispatchPermit, remote_state: str) -> None:
        with self.sessions.begin() as session:
            row = session.get_one(ExternalAgentInvocation, permit.call_id)
            row.remote_state = remote_state
            row.response_payload = {**(row.response_payload or {}), "state": remote_state}

    def finish(
        self, permit: DispatchPermit, *, status: CallStatus = CallStatus.SUCCEEDED, scope: ParentScope | None = None
    ) -> None:
        self.calls.finish_call(
            scope or self.scope,
            permit.call_id,
            permit.dispatch_token,
            TerminalResult("final", status, {"owned": "result"}, execution_state="fake_local_projection"),
        )


@pytest.fixture(params=list(ParentSurface))
def external(sqlite_session_factory: sessionmaker[Session], request: pytest.FixtureRequest) -> _ExternalFixture:
    surface = ParentSurface(request.param)
    run, root = _id(), _id()
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=run if surface == ParentSurface.AGENT_APP else root,
        parent_run_id=run,
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.END_USER if surface == ParentSurface.AGENT_APP else PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=root if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )
    policy = _CurrentConnection(_id())
    calls = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), policy)
    fixture = _ExternalFixture(sqlite_session_factory, calls, policy, scope, Target(TargetKind.EXTERNAL, _id()))
    fixture.registration(scope)
    return fixture


def test_explicit_external_continuation_can_only_reuse_the_latest_owned_terminal_task(
    external: _ExternalFixture,
) -> None:
    first = external.dispatch()
    external.create_invocation(first, state="completed")
    external.bind(first)
    external.finish(first)
    assert external.calls.get_call(external.scope, first.call_id).last_execution_state == "completed"
    independent = external.dispatch()
    assert independent.context_id != first.context_id

    foreign = replace(external.scope, parent_run_id=_id(), principal_id=_id())
    external.registration(foreign)
    with pytest.raises(CallNotFoundError, match="previous_call_unavailable"):
        external.calls.admit(foreign, external.request(previous=first.call_id))
    if external.scope.surface == ParentSurface.AGENT_APP:
        different_place = replace(external.scope, parent_run_id=_id(), root_run_id=_id(), conversation_id=_id())
    else:
        different_place = replace(external.scope, parent_run_id=_id(), parent_node_execution_id=_id())
    external.registration(different_place)
    with pytest.raises(CallNotFoundError, match="previous_call_unavailable"):
        external.calls.admit(different_place, external.request(previous=first.call_id))

    scope = external.scope
    if scope.surface == ParentSurface.AGENT_APP:
        run = _id()
        scope = replace(scope, parent_run_id=run, root_run_id=run)
        external.registration(scope)
    continuation = external.dispatch(scope=scope, previous=first.call_id)
    assert continuation.context_id == first.context_id
    assert continuation.call_id != first.call_id
    assert continuation.snapshot_id == first.snapshot_id
    with pytest.raises(ContextBusyError, match="context_busy"):
        external.calls.admit(scope, external.request(previous=first.call_id))
    external.create_invocation(continuation, scope=scope, task_id="second-task", state="canceled")
    external.bind(continuation, scope=scope)
    external.finish(continuation, scope=scope, status=CallStatus.STOPPED)
    with pytest.raises(AdmissionDeniedError, match="external_context_stale"):
        external.calls.admit(scope, external.request(previous=first.call_id))

    external.policy.revision = _id()
    with pytest.raises(AdmissionDeniedError, match="version_unavailable"):
        external.calls.admit(scope, external.request(previous=continuation.call_id))
    assert external.dispatch(scope=scope).snapshot_id == external.policy.revision


@pytest.mark.parametrize(
    ("state", "submission", "task_id", "context_id", "finish", "expected"),
    [
        ("unknown", "submission_unknown", None, None, False, "previous_call_not_finished"),
        ("working", "accepted", "task", "context", True, "external_context_unavailable"),
        ("completed", "accepted", None, "context", True, "external_context_unavailable"),
        ("completed", "accepted", "task", None, True, "external_context_unavailable"),
    ],
)
def test_external_local_end_is_not_terminal_task_proof(
    external: _ExternalFixture,
    state: str,
    submission: str,
    task_id: str | None,
    context_id: str | None,
    finish: bool,
    expected: str,
) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state=state, submission_state=submission, task_id=task_id, context_id=context_id)
    external.bind(permit)
    if finish:
        external.finish(permit, status=CallStatus.FAILED)
    else:
        external.calls.record_uncertain(external.scope, permit.call_id, permit.dispatch_token, "unknown")
    expected_error = AdmissionDeniedError if finish else InvalidCallStateError
    with pytest.raises(expected_error, match=expected):
        external.calls.admit(external.scope, external.request(previous=permit.call_id))


@pytest.mark.parametrize(
    "field", ["origin", "binding_epoch", "agent_id", "connection_revision_id", "initiator_id", "app_id", "tenant_id"]
)
def test_invocation_bridge_does_not_resolve_unrelated_ownership(external: _ExternalFixture, field: str) -> None:
    permit = external.dispatch()
    external.create_invocation(permit)
    with external.sessions.begin() as session:
        row = session.get_one(ExternalAgentInvocation, permit.call_id)
        setattr(row, field, _id())
    with pytest.raises(CallNotFoundError, match="external_invocation_unavailable"):
        external.bind(permit)
    assert external.calls.get_call(external.scope, permit.call_id).execution_ref is None
    with pytest.raises(InvalidCallStateError, match="external_invocation_binding_required"):
        external.calls.record_started(external.scope, permit.call_id, permit.dispatch_token, permit.call_id)


def test_external_supplement_claim_fences_latest_question_and_requires_actual_task(external: _ExternalFixture) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state="input-required")
    external.bind(permit)
    calls, scope, token, call_id = external.calls, external.scope, permit.dispatch_token, permit.call_id
    calls.append_supplement(scope, call_id, "before-question", "do not silently reuse this")
    calls.append_child_message(
        scope,
        call_id,
        token,
        "question-1",
        MessageKind.NEEDS_INPUT,
        {"kind": "input_required", "question": "Which city?"},
    )
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-1") is None
    first = calls.append_supplement(scope, call_id, "answer-1", "Shanghai")
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="wrong-turn") is None
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-1") == first
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-1") is None
    assert calls.get_call(scope, call_id).last_execution_state == "input-required"

    calls.append_supplement(scope, call_id, "earlier-turn-correction", "different city")
    calls.append_child_message(
        scope,
        call_id,
        token,
        "question-2",
        MessageKind.NEEDS_INPUT,
        {"kind": "input_required", "question": "Which days?"},
    )
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-2") is None
    second = calls.append_supplement(scope, call_id, "answer-2", "Tuesday")
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-1") is None
    assert calls.claim_external_supplement(scope, call_id, token, call_id, action_key="question-2") == second


def test_external_answer_cannot_move_to_another_question_on_the_same_task(external: _ExternalFixture) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state="input-required")
    external.bind(permit)
    calls, scope, token, cid = external.calls, external.scope, permit.dispatch_token, permit.call_id
    for key in ("first", "latest"):
        calls.append_child_message(
            scope, cid, token, key, MessageKind.NEEDS_INPUT, {"kind": "input_required", "question": key}
        )
    calls.append_supplement(scope, cid, "old", "A", question_sequence=1)
    assert calls.claim_external_supplement(scope, cid, token, cid, action_key="latest") is None
    reply = calls.append_supplement(scope, cid, "current", "B", question_sequence=2)
    assert calls.claim_external_supplement(scope, cid, token, cid, action_key="latest") == reply


@pytest.mark.parametrize("reason", ["authorization_required", "input_unavailable"])
def test_blocking_external_action_survives_wait_end_and_fast_confirmed_cancellation(
    external: _ExternalFixture, reason: str
) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state="input-required")
    external.bind(permit)
    calls, scope, token, call_id = external.calls, external.scope, permit.dispatch_token, permit.call_id
    calls.append_child_message(
        scope, call_id, token, "ordinary", MessageKind.NEEDS_INPUT, {"kind": "input_required", "question": "first"}
    )
    blocker = calls.append_child_message(
        scope,
        call_id,
        token,
        "blocker",
        MessageKind.NEEDS_INPUT,
        {"kind": reason, "question": "A trusted summary", "details": {"reason": "safe only"}},
    )
    end_reason = "external_auth_required" if reason == "authorization_required" else "external_input_unsupported"
    calls.end_external_wait(scope, call_id, token, end_reason)
    calls.request_stop(scope, call_id, reason=end_reason)
    calls.record_cancel_dispatched(scope, call_id, token)
    external.actual_state(permit, "canceled")
    calls.record_external_state(scope, call_id, token, call_id)
    external.finish(permit, status=CallStatus.STOPPED)

    actionable = calls.peek_delivery(scope, call_id)
    assert actionable.kind == DeliveryKind.ACTIONABLE
    assert actionable.message == blocker
    terminal = calls.peek_delivery(scope, call_id, after_sequence=blocker.sequence)
    assert terminal.kind == DeliveryKind.TERMINAL
    assert terminal.offer is not None
    assert terminal.offer.result.status == CallStatus.STOPPED
    view = calls.get_call(scope, call_id)
    assert view.wait_ended_reason == end_reason
    assert view.last_execution_state == "canceled"
    assert view.cancel_dispatched_at is not None
    assert view.stop_confirmed_at is not None

    calls.close_parent(scope)
    assert calls.peek_delivery(scope, call_id).kind == DeliveryKind.CLOSED
    assert blocker in calls.list_messages(scope, call_id)


def test_late_remote_facts_do_not_rewrite_a_committed_external_call_result(external: _ExternalFixture) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state="input-required")
    external.bind(permit)
    calls, scope, token, call_id = external.calls, external.scope, permit.dispatch_token, permit.call_id
    calls.record_uncertain(scope, call_id, token, "query_unavailable")
    with external.sessions.begin() as session:
        row = session.get_one(ExternalAgentInvocation, permit.call_id)
        row.response_payload = {**(row.response_payload or {}), "state": "unknown"}
    calls.record_external_state(scope, call_id, token, call_id)
    unknown = calls.get_call(scope, call_id)
    assert unknown.status == CallStatus.OUTCOME_UNKNOWN
    assert unknown.last_execution_state == "input-required"

    external.actual_state(permit, "working")
    calls.record_external_state(scope, call_id, token, call_id)
    recovering = calls.get_call(scope, call_id)
    assert recovering.status == CallStatus.RUNNING
    assert recovering.wait_ended_reason == "query_unavailable"
    external.actual_state(permit, "unknown")
    calls.record_external_state(scope, call_id, token, call_id)
    assert calls.get_call(scope, call_id).last_execution_state == "working"
    external.finish(permit, status=CallStatus.FAILED)
    calls.close_parent(scope)
    external.actual_state(permit, "completed")
    calls.record_external_state(scope, call_id, token, call_id)
    view = calls.get_call(scope, call_id)
    assert view.status == CallStatus.FAILED
    assert view.output_data == {"owned": "result"}
    assert view.last_execution_state == "completed"
    assert calls.peek_delivery(scope, call_id).kind == DeliveryKind.CLOSED


def test_legacy_queued_external_call_can_only_gain_a_new_branch_when_first_admitted_to_dispatch(
    external: _ExternalFixture,
) -> None:
    calls, scope = external.calls, external.scope
    request = external.request()
    receipt = calls.admit(scope, request)
    assert receipt.context_id is not None
    with external.sessions.begin() as session:
        row = session.get_one(AgentCall, receipt.call_id)
        row.context_id = None
        row.context_generation = None
        row.snapshot_id = _id()
        session.delete(session.get_one(AgentCallContext, receipt.context_id))
    assert calls.get_call(scope, receipt.call_id).context_id is None

    permit = calls.dispatch(scope, receipt.call_id)
    assert permit is not None
    assert permit.context_id is not None
    assert permit.context_id != receipt.context_id
    assert permit.snapshot_id == external.policy.revision
    assert calls.admit(scope, request).call_id == receipt.call_id


@pytest.mark.parametrize("changed", ["task_id", "context_id", "state"])
def test_remote_terminal_continuation_requires_the_actual_normalized_observation(
    external: _ExternalFixture, changed: str
) -> None:
    permit = external.dispatch()
    external.create_invocation(permit, state="completed")
    external.bind(permit)
    with external.sessions.begin() as session:
        row = session.get_one(ExternalAgentInvocation, permit.call_id)
        row.response_payload = {**(row.response_payload or {}), changed: "unknown"}
    external.finish(permit)
    with pytest.raises(AdmissionDeniedError, match="external_context_unavailable"):
        external.calls.admit(external.scope, external.request(previous=permit.call_id))
