"""Exercise the durable dispatch lanes and timing against real repository state."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.account import Tenant
from models.agent_call import AgentCall, AgentCallContext
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.scheduling import SqlAlchemyNativeCallScheduling
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionReceipt,
    AdmissionRequest,
    CallStatus,
    DispatchPermit,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.scheduling import ROOT_CALL_LIMIT, TERMINAL_GRACE, DispatchLimits
from services.agent_calls.service import AgentCallService
from tests.e2e_tests.agent_calls.durable_postgres_probe import Policy

_RETRY = timedelta(seconds=5)
_SUBMIT = timedelta(seconds=15)
_CALL = timedelta(minutes=2)


def _id() -> str:
    return str(uuid4())


@dataclass
class _Clock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now


@dataclass
class _Scheduling:
    clock: _Clock
    tenant_id: str
    api: AgentCallService
    scheduler: SqlAlchemyNativeCallScheduling
    sessions: sessionmaker[Session]

    def parent(self, *, sponsor: tuple[ParentScope, DispatchPermit] | None = None) -> ParentScope:
        run = _id()
        if sponsor is None:
            scope = ParentScope(
                self.tenant_id,
                _id(),
                run,
                run,
                _id(),
                PrincipalKind.ACCOUNT,
                _id(),
                ParentSurface.AGENT_APP,
                conversation_id=_id(),
            )
            deadline = self.clock.now + timedelta(minutes=10)
        else:
            owner, permit = sponsor
            self.api.record_started(owner, permit.call_id, permit.dispatch_token, run)
            scope = ParentScope(
                owner.tenant_id,
                _id(),
                owner.root_run_id,
                run,
                permit.target.id,
                owner.principal_kind,
                owner.principal_id,
                ParentSurface.AGENT_APP,
                conversation_id=permit.context_id,
                parent_call_id=permit.call_id,
            )
            with self.sessions() as session:
                from models.agent_call import AgentCallParentRun

                deadline = session.get_one(AgentCallParentRun, owner.parent_run_id).deadline_at
        self.api.register_parent(ParentRegistration(scope, deadline))
        return scope

    def admit(self, scope: ParentScope, name: str) -> AdmissionReceipt:
        return self.api.admit(scope, AdmissionRequest(name, Target(TargetKind.DIFY, _id()), name))

    def finish(self, owner: ParentScope, permit: DispatchPermit) -> None:
        self.api.finish_call(
            owner, permit.call_id, permit.dispatch_token, TerminalResult("success", CallStatus.SUCCEEDED, "saved")
        )


@pytest.fixture
def scheduling(sqlite_session_factory: sessionmaker[Session]) -> _Scheduling:
    clock = _Clock(naive_utc_now())
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Scheduling workspace")
        session.add(tenant)
        session.flush()
        tenant_id = tenant.id
    repository = SqlAlchemyAgentCallRepository(
        sqlite_session_factory,
        clock=clock,
        dispatch_limits=lambda _: DispatchLimits(1, frozenset(TargetKind)),
        call_timeout=_CALL,
        submission_lease=_SUBMIT,
        retry_interval=_RETRY,
    )
    return _Scheduling(
        clock,
        tenant_id,
        AgentCallService(repository, Policy(), clock=clock),
        SqlAlchemyNativeCallScheduling(sqlite_session_factory, submission_lease=_SUBMIT, retry_interval=_RETRY),
        sqlite_session_factory,
    )


def test_older_eligible_call_claims_capacity_before_a_newer_worker(scheduling: _Scheduling) -> None:
    first, second = scheduling.parent(), scheduling.parent()
    a, b = scheduling.admit(first, "a"), scheduling.admit(second, "b")
    assert scheduling.api.dispatch(second, b.call_id) is None
    assert scheduling.api.get_call(second, b.call_id).status == CallStatus.QUEUED
    assert scheduling.scheduler.due(scheduling.clock.now) == (a.call_id,)
    permit = scheduling.api.dispatch(first, a.call_id)
    assert permit is not None
    assert scheduling.api.dispatch(second, b.call_id) is None
    scheduling.finish(first, permit)
    scheduling.clock.now += _RETRY
    assert scheduling.scheduler.due(scheduling.clock.now) == (b.call_id,)
    assert scheduling.api.dispatch(second, b.call_id) is not None
    assert scheduling.api.get_call(first, a.call_id).output_data == "saved"


@pytest.mark.parametrize("outcome", [CallStatus.SUCCEEDED, CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED])
# spec: agent-v2-conversation-runtime/release-capacity-on-uncertain-outcomes
def test_full_workspace_has_one_sponsored_slot_per_owning_call(scheduling: _Scheduling, outcome: CallStatus) -> None:
    root, other = scheduling.parent(), scheduling.parent()
    a = scheduling.admit(root, "a")
    primary = scheduling.api.dispatch(root, a.call_id)
    assert primary is not None
    nested = scheduling.parent(sponsor=(root, primary))
    independent = scheduling.admit(other, "independent")
    first, second = scheduling.admit(nested, "nested-first"), scheduling.admit(nested, "nested-second")

    assert scheduling.api.dispatch(other, independent.call_id) is None
    assert scheduling.api.dispatch(nested, second.call_id) is None
    borrowed = scheduling.api.dispatch(nested, first.call_id)
    assert borrowed is not None
    assert scheduling.api.dispatch(nested, second.call_id) is None
    with scheduling.sessions() as session:
        assert session.get_one(AgentCall, first.call_id).capacity_parent_call_id == a.call_id
    if outcome == CallStatus.SUCCEEDED:
        scheduling.finish(nested, borrowed)
    else:
        if outcome == CallStatus.STOP_UNCONFIRMED:
            scheduling.api.request_stop(nested, first.call_id)
        scheduling.api.record_uncertain(nested, first.call_id, borrowed.dispatch_token, "receipt_lost")
        assert scheduling.api.get_call(nested, first.call_id).status == outcome
    assert scheduling.api.dispatch(nested, second.call_id) is not None
    assert scheduling.api.dispatch(other, independent.call_id) is None
    scheduling.finish(root, primary)
    assert scheduling.api.dispatch(other, independent.call_id) is not None


def test_root_attempt_ceiling_keeps_original_replay_and_results(scheduling: _Scheduling) -> None:
    root = scheduling.parent()
    original = AdmissionRequest("original", Target(TargetKind.DIFY, _id()), None)
    receipt = scheduling.api.admit(root, original)
    permit = scheduling.api.dispatch(root, receipt.call_id)
    assert permit is not None
    scheduling.finish(root, permit)
    for index in range(ROOT_CALL_LIMIT - 1):
        scheduling.admit(root, f"queued-{index}")

    with pytest.raises(AdmissionDeniedError, match="root_call_limit_reached"):
        scheduling.admit(root, "rejected")
    assert scheduling.api.admit(root, original) == receipt
    assert scheduling.api.get_call(root, receipt.call_id).output_data == "saved"


def test_expired_submission_is_read_only_and_observer_worker_loss_keeps_cursor(scheduling: _Scheduling) -> None:
    root = scheduling.parent()
    receipt = scheduling.admit(root, "call")
    permit = scheduling.api.dispatch(root, receipt.call_id)
    assert permit is not None
    assert not scheduling.scheduler.reserve_submission_lookup(receipt.call_id, scheduling.clock.now)
    assert scheduling.scheduler.due(scheduling.clock.now) == ()
    scheduling.clock.now += _SUBMIT
    assert scheduling.scheduler.due(scheduling.clock.now) == (receipt.call_id,)
    assert scheduling.scheduler.reserve_submission_lookup(receipt.call_id, scheduling.clock.now)
    assert not scheduling.scheduler.reserve_submission_lookup(receipt.call_id, scheduling.clock.now)
    assert scheduling.api.dispatch(root, receipt.call_id) is None

    scheduling.api.record_started(root, receipt.call_id, permit.dispatch_token, _id())
    first = scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now)
    assert first is not None
    assert first.cursor == "0-0"
    assert scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now) is None
    scheduling.scheduler.finish_observation(first, scheduling.clock.now, cursor="4-0", retry_immediately=True)
    scheduling.clock.now += timedelta(seconds=1)
    lost = scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now)
    assert lost is not None
    assert lost.cursor == "4-0"
    scheduling.clock.now += timedelta(seconds=31)
    assert scheduling.scheduler.due(scheduling.clock.now) == (receipt.call_id,)
    recovered = scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now)
    assert recovered is not None
    assert recovered.cursor == "4-0"
    assert recovered.token != lost.token
    scheduling.scheduler.finish_observation(lost, scheduling.clock.now, cursor="2-0", retry_immediately=True)
    scheduling.scheduler.finish_observation(recovered, scheduling.clock.now, cursor="8-0", retry_immediately=False)
    scheduling.clock.now += _RETRY
    next_observer = scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now)
    assert next_observer is not None
    assert next_observer.cursor == "8-0"


@pytest.mark.parametrize("status", [CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED])
# spec: agent-v2-conversation-runtime/release-capacity-on-uncertain-outcomes
def test_uncertain_external_call_immediately_frees_capacity_but_keeps_its_claim(
    scheduling: _Scheduling, status: CallStatus
) -> None:
    first, second = scheduling.parent(), scheduling.parent()
    request = AdmissionRequest("external", Target(TargetKind.EXTERNAL, _id()), "task")
    a = scheduling.api.admit(first, request)
    permit = scheduling.api.dispatch(first, a.call_id)
    assert permit is not None
    if status == CallStatus.STOP_UNCONFIRMED:
        scheduling.api.request_stop(first, a.call_id)
    scheduling.api.record_uncertain(first, a.call_id, permit.dispatch_token, "external_submission_unknown")

    b = scheduling.admit(second, "new-native-call")
    assert scheduling.api.dispatch(second, b.call_id) is not None
    assert scheduling.api.admit(first, request) == a
    assert scheduling.api.dispatch(first, a.call_id) is None
    with scheduling.sessions() as session:
        assert session.get_one(AgentCallContext, a.context_id).active_call_id == a.call_id
        assert session.get_one(AgentCall, a.call_id).dispatch_token == permit.dispatch_token

    logs = SQLAlchemyAgentCallLogs(scheduling.sessions)
    (original,) = logs.list_direct((first,), limit=1, after_call_id=None, historical=True).items
    assert original.status.value == status.value
    assert original.status_details.lifecycle_status == status
    assert original.status_details.reason == original.status_details.wait_ended_reason == "external_submission_unknown"
    assert original.status_details.stop_requested_reason == (
        "stop_requested" if status == CallStatus.STOP_UNCONFIRMED else None
    )
    assert original.status_details.stop_confirmed_at is original.status_details.terminal_at is None


# spec: agent-v2-conversation-runtime/release-capacity-on-uncertain-outcomes
def test_queued_work_retries_normally_and_late_recovery_never_reissues_a_permit(scheduling: _Scheduling) -> None:
    first, second = scheduling.parent(), scheduling.parent()
    a = scheduling.admit(first, "unconfirmed")
    permit = scheduling.api.dispatch(first, a.call_id)
    assert permit is not None
    b = scheduling.admit(second, "queued")
    assert scheduling.api.dispatch(second, b.call_id) is None
    scheduling.api.record_uncertain(first, a.call_id, permit.dispatch_token, "submit_lost")
    scheduling.clock.now += _RETRY
    assert b.call_id in scheduling.scheduler.due(scheduling.clock.now)
    replacement = scheduling.api.dispatch(second, b.call_id)
    assert replacement is not None

    scheduling.api.record_started(first, a.call_id, permit.dispatch_token, _id())
    assert scheduling.api.get_call(first, a.call_id).status == CallStatus.RUNNING
    assert scheduling.api.dispatch(first, a.call_id) is None
    scheduling.finish(second, replacement)
    c = scheduling.admit(second, "still-waiting")
    assert scheduling.api.dispatch(second, c.call_id) is None
    scheduling.finish(first, permit)
    assert scheduling.api.dispatch(second, c.call_id) is not None


def test_active_call_keeps_capacity_during_stop_grace(scheduling: _Scheduling) -> None:
    first, second = scheduling.parent(), scheduling.parent()
    a = scheduling.admit(first, "running")
    permit = scheduling.api.dispatch(first, a.call_id)
    assert permit is not None
    scheduling.api.record_started(first, a.call_id, permit.dispatch_token, _id())
    scheduling.api.request_stop(first, a.call_id)
    scheduling.clock.now += _CALL + TERMINAL_GRACE - timedelta(seconds=1)
    b = scheduling.admit(second, "wait-for-grace")
    assert scheduling.api.dispatch(second, b.call_id) is None
    scheduling.clock.now += timedelta(seconds=1)
    assert scheduling.api.dispatch(second, b.call_id) is not None


def test_finished_sponsor_cannot_extend_a_full_workspace(scheduling: _Scheduling) -> None:
    root, independent = scheduling.parent(), scheduling.parent()
    ancestor = scheduling.admit(root, "ancestor")
    ancestor_permit = scheduling.api.dispatch(root, ancestor.call_id)
    assert ancestor_permit is not None
    waiting_older = scheduling.admit(independent, "already waiting")
    child_parent = scheduling.parent(sponsor=(root, ancestor_permit))
    waiting_child = scheduling.admit(child_parent, "child")
    scheduling.finish(root, ancestor_permit)
    assert scheduling.api.dispatch(independent, waiting_older.call_id) is not None

    assert scheduling.api.dispatch(child_parent, waiting_child.call_id) is None
    call = scheduling.api.get_call(child_parent, waiting_child.call_id)
    assert call.status == CallStatus.QUEUED
    assert call.execution_ref is None
    assert scheduling.api.get_call(root, ancestor.call_id).output_data == "saved"


def test_old_uncertain_execution_rejects_stale_observation_wakeups(scheduling: _Scheduling) -> None:
    root = scheduling.parent()
    receipt = scheduling.admit(root, "call")
    permit = scheduling.api.dispatch(root, receipt.call_id)
    assert permit is not None
    execution_ref = _id()
    scheduling.api.record_started(root, receipt.call_id, permit.dispatch_token, execution_ref)
    scheduling.api.record_uncertain(root, receipt.call_id, permit.dispatch_token, "native_outcome_unavailable")
    assert scheduling.scheduler.due(scheduling.clock.now) == (receipt.call_id,)

    scheduling.clock.now += _CALL + timedelta(minutes=6)
    assert scheduling.scheduler.due(scheduling.clock.now) == ()
    assert scheduling.scheduler.claim_observation(receipt.call_id, scheduling.clock.now) is None
    call = scheduling.api.get_call(root, receipt.call_id)
    assert call.status == CallStatus.OUTCOME_UNKNOWN
    assert call.execution_ref == execution_ref
    assert call.terminal_at is None
