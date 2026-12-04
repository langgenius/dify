"""Collected lifecycle/error checks with real, per-test SQLite transactions.

Only the policy and clocks are fixtures. These tests verify persisted effects
and rollback, not database lock arbitration; the CI PostgreSQL suite owns the
multi-connection concurrency evidence.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import override
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCall, AgentCallContext, AgentCallMessage, AgentCallParentRun
from models.base import TypeBase
from repositories.agent_calls import SqlAlchemyAgentCallRepository
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionReceipt,
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    DispatchPermit,
    IdempotencyConflictError,
    InvalidAgentCallError,
    InvalidCallStateError,
    ParentNotActiveError,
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

_NOW = datetime(2026, 12, 3, 12)
_TABLES = (AgentCallParentRun, AgentCallContext, AgentCall, AgentCallMessage)


def _uid() -> str:
    return str(uuid4())


@dataclass
class _Clock:
    value: datetime = _NOW

    def __call__(self) -> datetime:
        return self.value


@dataclass
class _Policy:
    admission_hook: Callable[[], None] | None = None
    dispatch_hook: Callable[[], None] | None = None
    dispatch_error: bool = False
    admission_checks: int = 0
    dispatch_checks: int = 0

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        del scope, request
        self.admission_checks += 1
        if self.admission_hook is not None:
            self.admission_hook()
        return PolicyDecision(True, pinned_snapshot_id or "published-v1")

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        del scope
        self.dispatch_checks += 1
        if self.dispatch_error:
            raise RuntimeError("policy source unavailable")
        if self.dispatch_hook is not None:
            self.dispatch_hook()
        return PolicyDecision(True, queued.pinned_snapshot_id or "published-v1")


@dataclass(frozen=True)
class _Running:
    request: AdmissionRequest
    receipt: AdmissionReceipt
    permit: DispatchPermit
    execution_ref: str


@dataclass
class _Lifecycle:
    sessions: sessionmaker[Session]
    repository: SqlAlchemyAgentCallRepository
    service: AgentCallService
    policy: _Policy
    service_clock: _Clock
    repository_clock: _Clock
    scope: ParentScope
    deadline: datetime

    @staticmethod
    def request() -> AdmissionRequest:
        return AdmissionRequest(_uid(), Target(TargetKind.DIFY, _uid()), {"initial": ["keep"]})

    def running(self) -> _Running:
        request = self.request()
        receipt = self.service.admit(self.scope, request)
        permit = self.service.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        execution_ref = _uid()
        self.service.record_started(self.scope, receipt.call_id, permit.dispatch_token, execution_ref)
        return _Running(request, receipt, permit, execution_ref)

    def counts(self) -> tuple[int, ...]:
        with self.sessions() as session:
            return tuple(session.scalar(select(func.count()).select_from(model)) or 0 for model in _TABLES)

    def context_owner(self, receipt: AdmissionReceipt) -> str | None:
        assert receipt.context_id is not None
        with self.sessions() as session:
            return session.get_one(AgentCallContext, receipt.context_id).active_call_id


@pytest.fixture
def lifecycle() -> Iterator[_Lifecycle]:
    engine = create_engine("sqlite://")
    TypeBase.metadata.create_all(engine, tables=[TypeBase.metadata.tables[model.__tablename__] for model in _TABLES])
    sessions = sessionmaker(engine, expire_on_commit=False)
    service_clock, repository_clock, policy = _Clock(), _Clock(), _Policy()
    repository = SqlAlchemyAgentCallRepository(sessions, clock=repository_clock)
    service = AgentCallService(repository, policy, clock=service_clock)
    scope = ParentScope(
        tenant_id=_uid(),
        app_id=_uid(),
        root_run_id=_uid(),
        parent_run_id=_uid(),
        parent_agent_id=_uid(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_uid(),
        surface=ParentSurface.AGENT_APP,
        conversation_id=_uid(),
    )
    deadline = _NOW + timedelta(minutes=5)
    service.register_parent(ParentRegistration(scope, deadline))
    try:
        yield _Lifecycle(sessions, repository, service, policy, service_clock, repository_clock, scope, deadline)
    finally:
        engine.dispose()


def test_expired_queued_call_settles_before_an_unavailable_policy_is_read(lifecycle: _Lifecycle) -> None:
    receipt = lifecycle.service.admit(lifecycle.scope, lifecycle.request())
    lifecycle.repository_clock.value = lifecycle.deadline
    lifecycle.policy.dispatch_error = True

    assert lifecycle.service.dispatch(lifecycle.scope, receipt.call_id) is None
    assert lifecycle.policy.dispatch_checks == 0
    view = lifecycle.service.get_call(lifecycle.scope, receipt.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.execution_ref is None
    assert view.terminal_reason == "parent_not_active"
    assert view.terminal_at == lifecycle.deadline
    assert lifecycle.context_owner(receipt) is None


@pytest.mark.parametrize("phase", ["admission", "dispatch"])
def test_deadline_crossed_during_policy_read_is_rechecked_before_commit(lifecycle: _Lifecycle, phase: str) -> None:
    def elapse_deadline() -> None:
        lifecycle.repository_clock.value = lifecycle.deadline

    if phase == "admission":
        lifecycle.policy.admission_hook = elapse_deadline
        with pytest.raises(ParentNotActiveError):
            lifecycle.service.admit(lifecycle.scope, lifecycle.request())
        assert lifecycle.counts() == (1, 0, 0, 0)
    else:
        receipt = lifecycle.service.admit(lifecycle.scope, lifecycle.request())
        lifecycle.policy.dispatch_hook = elapse_deadline
        assert lifecycle.service.dispatch(lifecycle.scope, receipt.call_id) is None
        assert lifecycle.policy.dispatch_checks == 1
        assert lifecycle.service.get_call(lifecycle.scope, receipt.call_id).status == CallStatus.NOT_EXECUTED
        assert lifecycle.context_owner(receipt) is None
    assert lifecycle.service_clock.value == _NOW


@pytest.mark.parametrize("mismatch", ["execution", "principal", "root"])
def test_invalid_child_execution_link_cannot_register_a_new_parent(lifecycle: _Lifecycle, mismatch: str) -> None:
    running = lifecycle.running()
    child = replace(
        lifecycle.scope,
        app_id=_uid(),
        parent_run_id=running.execution_ref,
        parent_agent_id=running.request.target.id,
        conversation_id=_uid(),
        parent_call_id=running.receipt.call_id,
    )
    if mismatch == "execution":
        child = replace(child, parent_run_id=_uid())
    elif mismatch == "principal":
        child = replace(child, principal_id=_uid())
    else:
        child = replace(child, root_run_id=_uid())
    before = lifecycle.counts()
    with pytest.raises(CallNotFoundError):
        lifecycle.service.register_parent(ParentRegistration(child, lifecycle.deadline))
    assert lifecycle.counts() == before
    assert lifecycle.service.get_call(lifecycle.scope, running.receipt.call_id).status == CallStatus.RUNNING


@pytest.mark.parametrize("phase", ["admission", "supplement", "terminal"])
def test_non_json_payload_rolls_back_without_partial_call_or_history(lifecycle: _Lifecycle, phase: str) -> None:
    if phase == "admission":
        with pytest.raises(InvalidAgentCallError, match="invalid_json_payload"):
            lifecycle.service.admit(lifecycle.scope, replace(lifecycle.request(), input_data=float("nan")))
        assert lifecycle.counts() == (1, 0, 0, 0)
    else:
        running = lifecycle.running()
        before = lifecycle.counts()
        if phase == "supplement":
            with pytest.raises(InvalidAgentCallError, match="invalid_json_payload"):
                lifecycle.service.append_supplement(lifecycle.scope, running.receipt.call_id, "invalid", float("nan"))
        else:
            with pytest.raises(InvalidAgentCallError, match="invalid_json_payload"):
                lifecycle.service.finish_call(
                    lifecycle.scope,
                    running.receipt.call_id,
                    running.permit.dispatch_token,
                    TerminalResult("invalid", CallStatus.SUCCEEDED, float("nan")),
                )
        assert lifecycle.counts() == before
        view = lifecycle.service.get_call(lifecycle.scope, running.receipt.call_id)
        assert view.status == CallStatus.RUNNING
        assert view.input_data == running.request.input_data
        assert view.terminal_at is None
        assert view.output_data is None
        assert lifecycle.context_owner(running.receipt) == running.receipt.call_id


def test_terminal_preceding_start_is_not_reopened_and_old_callbacks_cannot_release_continuation(
    lifecycle: _Lifecycle,
) -> None:
    request = lifecycle.request()
    receipt = lifecycle.service.admit(lifecycle.scope, request)
    permit = lifecycle.service.dispatch(lifecycle.scope, receipt.call_id)
    assert permit is not None
    terminal = TerminalResult("failed-before-start-callback", CallStatus.FAILED, None, "execution_failed")
    lifecycle.service.finish_call(lifecycle.scope, receipt.call_id, permit.dispatch_token, terminal)
    continuation = replace(request, idempotency_key=_uid(), previous_call_id=receipt.call_id)
    with pytest.raises(AdmissionDeniedError, match="snapshot_unavailable"):
        lifecycle.service.admit(lifecycle.scope, continuation)
    assert lifecycle.counts() == (1, 1, 1, 0)

    execution_ref = _uid()
    lifecycle.service.record_started(lifecycle.scope, receipt.call_id, permit.dispatch_token, execution_ref)
    assert lifecycle.service.get_call(lifecycle.scope, receipt.call_id).status == CallStatus.FAILED
    next_call = lifecycle.service.admit(lifecycle.scope, continuation)
    lifecycle.service.record_started(lifecycle.scope, receipt.call_id, permit.dispatch_token, execution_ref)
    lifecycle.service.finish_call(lifecycle.scope, receipt.call_id, permit.dispatch_token, terminal)
    with pytest.raises(IdempotencyConflictError, match="execution_changed"):
        lifecycle.service.record_started(lifecycle.scope, receipt.call_id, permit.dispatch_token, _uid())
    with pytest.raises(IdempotencyConflictError, match="terminal_changed"):
        lifecycle.service.finish_call(
            lifecycle.scope, receipt.call_id, permit.dispatch_token, replace(terminal, key="another-terminal")
        )
    assert lifecycle.context_owner(next_call) == next_call.call_id
    assert lifecycle.service.get_call(lifecycle.scope, receipt.call_id).execution_ref == execution_ref
    assert lifecycle.service.get_call(lifecycle.scope, next_call.call_id).status == CallStatus.QUEUED


@pytest.mark.parametrize("end_parent", ["close", "deadline"])
def test_unacknowledged_offer_is_retained_but_cannot_be_acknowledged_after_parent_ends(
    lifecycle: _Lifecycle, end_parent: str
) -> None:
    running = lifecycle.running()
    lifecycle.service.finish_call(
        lifecycle.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED),
    )
    with pytest.raises(InvalidCallStateError, match="delivery_claim_lost"):
        lifecycle.service.ack_result(lifecycle.scope, running.receipt.call_id, _uid(), "premature-checkpoint")
    offer = lifecycle.service.offer_result(lifecycle.scope, running.receipt.call_id)
    assert offer is not None
    with pytest.raises(InvalidCallStateError, match="delivery_claim_lost"):
        lifecycle.service.ack_result(lifecycle.scope, running.receipt.call_id, _uid(), "wrong-token")
    if end_parent == "close":
        lifecycle.service.close_parent(lifecycle.scope)
    else:
        lifecycle.repository_clock.value = lifecycle.deadline
    with pytest.raises(ParentNotActiveError):
        lifecycle.service.ack_result(lifecycle.scope, running.receipt.call_id, offer.delivery_token, "not-committed")
    view = lifecycle.service.get_call(lifecycle.scope, running.receipt.call_id)
    assert view.delivery_offered_at == _NOW
    assert view.delivery_consumed_at is None
    assert view.status == CallStatus.SUCCEEDED
    assert view.output_data is None
    assert lifecycle.service.offer_result(lifecycle.scope, running.receipt.call_id) is None


@pytest.mark.parametrize("mismatch", ["target", "conversation", "missing_previous"])
def test_invalid_continuation_handle_cannot_create_a_call(lifecycle: _Lifecycle, mismatch: str) -> None:
    running = lifecycle.running()
    lifecycle.service.finish_call(
        lifecycle.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED, "retained"),
    )
    scope = lifecycle.scope
    request = replace(running.request, idempotency_key=_uid(), previous_call_id=running.receipt.call_id)
    if mismatch == "target":
        request = replace(request, target=Target(TargetKind.DIFY, _uid()))
    elif mismatch == "missing_previous":
        request = replace(request, previous_call_id=_uid())
    else:
        scope = replace(scope, parent_run_id=_uid(), root_run_id=_uid(), conversation_id=_uid())
        lifecycle.service.register_parent(ParentRegistration(scope, lifecycle.deadline))
    before = lifecycle.counts()
    with pytest.raises(CallNotFoundError, match="previous_call_unavailable"):
        lifecycle.service.admit(scope, request)
    assert lifecycle.counts() == before
    assert lifecycle.service.get_call(lifecycle.scope, running.receipt.call_id).output_data == "retained"


@pytest.mark.parametrize("admission_pin", [None, "preexisting-connection"])
def test_external_dispatch_pins_the_first_live_connection_without_replacing_a_legacy_pin(
    lifecycle: _Lifecycle, admission_pin: str | None
) -> None:
    class ExternalPolicy(_Policy):
        @override
        def check_admission(
            self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
        ) -> PolicyDecision:
            assert scope == lifecycle.scope
            assert request.target.kind == TargetKind.EXTERNAL
            assert pinned_snapshot_id is None
            return PolicyDecision(True, admission_pin)

        @override
        def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
            assert scope == lifecycle.scope
            assert queued.pinned_snapshot_id == admission_pin
            return PolicyDecision(True, "current-connection")

    service = AgentCallService(lifecycle.repository, ExternalPolicy(), clock=lifecycle.service_clock)
    request = replace(lifecycle.request(), target=Target(TargetKind.EXTERNAL, _uid()))
    receipt = service.admit(lifecycle.scope, request)
    assert receipt.context_id is None
    assert service.get_call(lifecycle.scope, receipt.call_id).snapshot_id == admission_pin

    grant = service.dispatch(lifecycle.scope, receipt.call_id)
    view = service.get_call(lifecycle.scope, receipt.call_id)

    if admission_pin is None:
        assert grant is not None
        assert grant.snapshot_id == view.snapshot_id == "current-connection"
        assert view.status == CallStatus.DISPATCHING
    else:
        assert grant is None
        assert view.snapshot_id == admission_pin
        assert view.status == CallStatus.NOT_EXECUTED
        assert view.terminal_reason == "snapshot_unavailable"
    assert service.dispatch(lifecycle.scope, receipt.call_id) is None


@dataclass
class _NativeVersionPolicy:
    published: str = "published-v1"
    denied: bool = False

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        _ = scope, request
        return PolicyDecision(True, pinned_snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        _ = scope
        return (
            PolicyDecision(False, reason="target_access_denied")
            if self.denied
            else PolicyDecision(True, queued.pinned_snapshot_id or self.published)
        )


def _surface_scope(lifecycle: _Lifecycle, surface: ParentSurface) -> ParentScope:
    scope = lifecycle.scope
    if surface == ParentSurface.WORKFLOW:
        scope = replace(
            scope,
            surface=surface,
            parent_run_id=_uid(),
            conversation_id=None,
            workflow_run_id=_uid(),
            parent_node_execution_id=_uid(),
        )
        lifecycle.service.register_parent(ParentRegistration(scope, lifecycle.deadline))
    return scope


@pytest.mark.parametrize("surface", list(ParentSurface))
@pytest.mark.parametrize("legacy_preflight_pin", [False, True])
def test_native_first_dispatch_pins_current_release_and_continuation_keeps_it(
    lifecycle: _Lifecycle, surface: ParentSurface, legacy_preflight_pin: bool
) -> None:
    scope = _surface_scope(lifecycle, surface)
    policy = _NativeVersionPolicy()
    service = AgentCallService(lifecycle.repository, policy, clock=lifecycle.service_clock)
    request = lifecycle.request()
    receipt = service.admit(scope, request)
    assert service.get_call(scope, receipt.call_id).snapshot_id is None
    with lifecycle.sessions.begin() as session:
        context = session.get_one(AgentCallContext, receipt.context_id)
        assert context.snapshot_id is None
        if legacy_preflight_pin:
            context.snapshot_id = policy.published
            session.get_one(AgentCall, receipt.call_id).snapshot_id = policy.published
    policy.published = "published-v2"

    permit = service.dispatch(scope, receipt.call_id)

    assert permit is not None
    assert permit.snapshot_id == "published-v2"
    assert service.dispatch(scope, receipt.call_id) is None
    with lifecycle.sessions() as session:
        assert session.get_one(AgentCall, receipt.call_id).snapshot_id == "published-v2"
        assert session.get_one(AgentCallContext, receipt.context_id).snapshot_id == "published-v2"
    service.record_started(scope, receipt.call_id, permit.dispatch_token, _uid())
    service.finish_call(scope, receipt.call_id, permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED))
    policy.published = "published-v3"
    continuation = service.admit(scope, replace(request, idempotency_key=_uid(), previous_call_id=receipt.call_id))
    next_permit = service.dispatch(scope, continuation.call_id)
    assert next_permit is not None
    assert next_permit.snapshot_id == "published-v2"
    assert next_permit.context_id == permit.context_id
    attempt = service.get_dispatch(scope, continuation.call_id, next_permit.dispatch_token)
    assert attempt.previous_call_id == receipt.call_id
    assert attempt.context_generation == 2
    assert service.get_dispatch(scope, receipt.call_id, permit.dispatch_token).permit == permit


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_native_dispatch_denial_leaves_no_pinned_execution_and_releases_context(
    lifecycle: _Lifecycle, surface: ParentSurface
) -> None:
    scope = _surface_scope(lifecycle, surface)
    policy = _NativeVersionPolicy()
    service = AgentCallService(lifecycle.repository, policy, clock=lifecycle.service_clock)
    receipt = service.admit(scope, lifecycle.request())
    policy.denied = True

    assert service.dispatch(scope, receipt.call_id) is None

    view = service.get_call(scope, receipt.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.snapshot_id is None
    assert view.execution_ref is None
    assert view.terminal_reason == "target_access_denied"
    assert lifecycle.context_owner(receipt) is None


def test_dispatch_retrieval_is_fenced_detached_and_observes_late_execution(lifecycle: _Lifecycle) -> None:
    running = lifecycle.running()
    scope, call_id, token = lifecycle.scope, running.receipt.call_id, running.permit.dispatch_token
    attempt = lifecycle.service.get_dispatch(scope, call_id, token)
    assert attempt.scope == scope
    assert attempt.permit == running.permit
    assert attempt.deadline_at == lifecycle.deadline
    assert attempt.execution_ref == running.execution_ref
    assert isinstance(attempt.input_data, dict)
    attempt.input_data["initial"] = "changed detached value"
    assert lifecycle.service.get_call(scope, call_id).input_data == running.request.input_data
    with pytest.raises(InvalidCallStateError, match="dispatch_claim_lost"):
        lifecycle.service.get_dispatch(scope, call_id, _uid())
    with pytest.raises(CallNotFoundError):
        lifecycle.service.get_dispatch(replace(scope, principal_id=_uid()), call_id, token)

    lifecycle.service.close_parent(scope)
    lifecycle.repository_clock.value = lifecycle.deadline
    observed = lifecycle.service.get_dispatch(scope, call_id, token)
    assert observed.parent_closed_at is not None
    assert observed.stop_requested_at is not None
    lifecycle.service.finish_call(scope, call_id, token, TerminalResult("late", CallStatus.SUCCEEDED, "kept"))
    assert lifecycle.service.get_dispatch(scope, call_id, token).execution_ref == running.execution_ref
    assert lifecycle.service.offer_result(scope, call_id) is None


def test_dispatch_rejection_requires_unsubmitted_exact_attempt_and_replays(lifecycle: _Lifecycle) -> None:
    request = lifecycle.request()
    receipt = lifecycle.service.admit(lifecycle.scope, request)
    permit = lifecycle.service.dispatch(lifecycle.scope, receipt.call_id)
    assert permit is not None
    attempt = lifecycle.service.get_dispatch(lifecycle.scope, receipt.call_id, permit.dispatch_token)
    assert attempt.execution_ref is None
    with pytest.raises(InvalidCallStateError, match="dispatch_claim_lost"):
        lifecycle.service.reject_dispatch(lifecycle.scope, receipt.call_id, _uid(), "target_unavailable")
    for _ in range(2):
        lifecycle.service.reject_dispatch(lifecycle.scope, receipt.call_id, permit.dispatch_token, "target_unavailable")
    view = lifecycle.service.get_call(lifecycle.scope, receipt.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.terminal_reason == "target_unavailable"
    assert lifecycle.context_owner(receipt) is None
    with pytest.raises(InvalidCallStateError, match="dispatch_not_active"):
        lifecycle.service.get_dispatch(lifecycle.scope, receipt.call_id, permit.dispatch_token)

    running = lifecycle.running()
    with pytest.raises(InvalidCallStateError, match="dispatch_already_started"):
        lifecycle.service.reject_dispatch(
            lifecycle.scope, running.receipt.call_id, running.permit.dispatch_token, "cannot_fake_not_executed"
        )
    assert lifecycle.service.get_call(lifecycle.scope, running.receipt.call_id).status == CallStatus.RUNNING


def test_unsubmitted_attempt_cannot_be_launched_after_parent_closes(lifecycle: _Lifecycle) -> None:
    receipt = lifecycle.service.admit(lifecycle.scope, lifecycle.request())
    permit = lifecycle.service.dispatch(lifecycle.scope, receipt.call_id)
    assert permit is not None
    lifecycle.service.close_parent(lifecycle.scope)

    with pytest.raises(ParentNotActiveError):
        lifecycle.service.get_dispatch(lifecycle.scope, receipt.call_id, permit.dispatch_token)

    lifecycle.service.reject_dispatch(lifecycle.scope, receipt.call_id, permit.dispatch_token, "parent_not_active")
    view = lifecycle.service.get_call(lifecycle.scope, receipt.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.execution_ref is None
