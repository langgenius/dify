"""Verify the durable Agent Call tracing and native usage scope in SQL."""

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

import pytest
from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol import AgentRunUsage
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_tracing import AgentCallTracing
from extensions.application_services import workflow_storage
from libs.datetime_utils import naive_utc_now
from models.agent_call import AgentCallExecutionUsage, AgentCallParentRun
from models.application_trace import ApplicationTraceBatch, ApplicationTraceInvocation, ApplicationTraceRun
from models.enums import ConversationFromSource
from models.external_agent import ExternalAgentInvocation
from models.model import App, AppMode
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from repositories.agent_calls.tracing import AgentCallTraceRepository, usage_id
from repositories.application_trace_repository import ApplicationTraceRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    DispatchInput,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
)
from services.agent_calls.external_contracts import ExternalCallSnapshot, ExternalCallState
from services.agent_calls.service import AgentCallService
from services.external_agents.agent_call_trace import ExternalCallExecutionFacts
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message
from tests.unit_tests.repositories.test_application_trace_repository import collector, trace_records


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True, slots=True)
class _AllowCallTargets:
    snapshot_id: str

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.tenant_id
        assert request.target.kind in (TargetKind.DIFY, TargetKind.EXTERNAL)
        return PolicyDecision(True, pinned_snapshot_id or self.snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.tenant_id
        assert queued.target.kind in (TargetKind.DIFY, TargetKind.EXTERNAL)
        return PolicyDecision(True, queued.pinned_snapshot_id or self.snapshot_id)


@dataclass(frozen=True, slots=True)
class _Harness:
    sessions: sessionmaker[Session]
    calls: AgentCallService
    repository: AgentCallTraceRepository
    scope: ParentScope
    message_id: str
    deadline: datetime

    def attempt(self, scope: ParentScope | None = None, *, target_kind: TargetKind = TargetKind.DIFY) -> DispatchInput:
        owner = scope or self.scope
        result = self.calls.admit(owner, AdmissionRequest(_id(), Target(target_kind, _id()), "Run a task"))
        permit = self.calls.dispatch(owner, result.call_id)
        assert permit is not None
        return self.calls.get_dispatch(owner, permit.call_id, permit.dispatch_token)

    def nested(self, attempt: DispatchInput) -> ParentScope:
        permit = attempt.permit
        child_app = make_app(
            app_id=_id(),
            tenant_id=self.scope.tenant_id,
            mode=AppMode.AGENT,
            tracing=json.dumps({"enabled": True, "capture_content": True}),
        )
        with self.sessions.begin() as session:
            session.add(child_app)
        scope = replace(
            self.scope,
            app_id=child_app.id,
            parent_run_id=permit.call_id,
            parent_call_id=permit.call_id,
            parent_agent_id=permit.target.id,
            conversation_id=permit.context_id,
        )
        self.calls.register_parent(
            ParentRegistration(
                scope,
                self.deadline,
                ParentCallConfig(permit.snapshot_id, frozenset(), allow_temporary=False),
                dispatch_token=permit.dispatch_token,
            )
        )
        return scope

    def root_trace(self) -> tuple[ApplicationTraceRun, ApplicationTraceInvocation]:
        run = ApplicationTraceRun(
            id=_id(),
            tenant_id=self.scope.tenant_id,
            app_id=self.scope.app_id,
            source_kind="message",
            source_id=self.message_id,
            provider="langfuse",
            config_revision=_id(),
            provider_config={},
            trace_id=uuid4().hex,
            root_span_id="1" * 16,
            session_id=self.message_id,
            capture_content=True,
            call_capture_enabled=True,
            call_capture_content=False,
        )
        invocation = ApplicationTraceInvocation(
            id=_id(),
            run_id=run.id,
            agent_id=self.scope.parent_agent_id,
            parent_span_id=run.root_span_id,
            span_id="2" * 16,
            node_execution_id=None,
            attempt=0,
        )
        with self.sessions.begin() as session:
            session.add_all([run, invocation])
        return run, invocation


@pytest.fixture
def tracing(sqlite_session_factory: sessionmaker[Session]) -> _Harness:
    sessions = sqlite_session_factory
    app = make_app(app_id=_id(), tenant_id=_id(), mode=AppMode.AGENT, tracing=json.dumps({"enabled": False}))
    message_id, actor_id, conversation_id = _id(), _id(), _id()
    with sessions.begin() as session:
        session.add(app)
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app.id,
                mode=AppMode.AGENT,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=actor_id,
            )
        )
        session.add(
            make_message(
                message_id=message_id,
                app_id=app.id,
                conversation_id=conversation_id,
                query="Run a task",
                message={},
                answer="",
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=actor_id,
            )
        )
    root_id = agent_app_call_root_id(app.id, message_id)
    scope = ParentScope(
        tenant_id=app.tenant_id,
        app_id=app.id,
        root_run_id=root_id,
        parent_run_id=root_id,
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=actor_id,
        surface=ParentSurface.AGENT_APP,
        conversation_id=conversation_id,
    )
    deadline = naive_utc_now() + timedelta(minutes=3)
    calls = AgentCallService(SqlAlchemyAgentCallRepository(sessions), _AllowCallTargets(_id()))
    calls.register_parent(ParentRegistration(scope, deadline, source_message_id=message_id))
    return _Harness(sessions, calls, AgentCallTraceRepository(sessions), scope, message_id, deadline)


def _context(run: ApplicationTraceRun, invocation: ApplicationTraceInvocation) -> ApplicationTracingContext:
    return ApplicationTracingContext(
        run_id=UUID(run.id),
        invocation_id=UUID(invocation.id),
        trace_id=run.trace_id,
        parent_span_id=invocation.span_id,
        session_id=run.session_id,
        capture_content=False,
    )


def test_nested_call_uses_exact_persisted_root_invocation_after_config_changes(tracing: _Harness) -> None:
    run, parent = tracing.root_trace()
    root_context = _context(run, parent)
    tracing.repository.bind_parent(tracing.scope, root_context)
    attempt = tracing.attempt()
    root_bound = tracing.repository.bound(attempt)
    assert root_bound is not None
    assert (root_bound.run_id, root_bound.parent_invocation_id) == (run.id, parent.id)
    wrong_permit = replace(attempt, permit=replace(attempt.permit, dispatch_token=_id()))
    assert tracing.repository.bound(wrong_permit) is None

    nested = tracing.nested(attempt)
    child_invocation = ApplicationTraceInvocation(
        id=str(uuid5(UUID(run.id), f"agent-call:{attempt.permit.call_id}")),
        run_id=run.id,
        agent_id=attempt.permit.target.id,
        parent_span_id=parent.span_id,
        span_id="3" * 16,
        node_execution_id=None,
        attempt=0,
        agent_call_id=attempt.permit.call_id,
    )
    with tracing.sessions.begin() as session:
        session.add(child_invocation)
        session.get_one(App, tracing.scope.app_id).tracing = json.dumps({"enabled": False, "capture_agent": False})
    tracing.repository.bind_parent(tracing.scope, None)
    tracing.repository.bind_parent(nested, _context(run, child_invocation))
    child_attempt = tracing.attempt(nested)
    child_bound = tracing.repository.bound(child_attempt)
    assert child_bound is not None
    assert (child_bound.run_id, child_bound.parent_invocation_id) == (run.id, child_invocation.id)
    with tracing.sessions() as session:
        for scope in (tracing.scope, nested):
            row = session.get_one(AgentCallParentRun, scope.parent_run_id)
            assert row.trace_capture_agent is True
            assert row.trace_capture_content is False


def test_explicit_off_cannot_be_reenabled_by_app_or_child_policy(tracing: _Harness) -> None:
    tracing.repository.bind_parent(tracing.scope, None)
    with tracing.sessions.begin() as session:
        session.get_one(App, tracing.scope.app_id).tracing = json.dumps({"enabled": True, "capture_content": True})
    run, parent = tracing.root_trace()
    tracing.repository.bind_parent(tracing.scope, _context(run, parent))
    attempt = tracing.attempt()
    nested = tracing.nested(attempt)
    tracing.repository.bind_parent(nested, None)
    assert tracing.repository.bound(attempt) is None
    assert tracing.repository.bound(tracing.attempt(nested)) is None
    with tracing.sessions() as session:
        for scope in (tracing.scope, nested):
            row = session.get_one(AgentCallParentRun, scope.parent_run_id)
            assert row.trace_capture_agent is False
            assert row.trace_capture_content is False


def test_root_binding_rejects_an_unrelated_span_even_on_the_same_trace(tracing: _Harness) -> None:
    run, parent = tracing.root_trace()
    forged = _context(run, parent).model_copy(update={"parent_span_id": "9" * 16})
    tracing.repository.bind_parent(tracing.scope, forged)
    assert tracing.repository.bound(tracing.attempt()) is None


@pytest.mark.parametrize("pricing", ["count_only", "free", "billed"])
def test_native_usage_retains_first_actual_report_and_ignores_mismatched_execution(
    tracing: _Harness, pricing: str
) -> None:
    attempt = tracing.attempt()
    call_id = attempt.permit.call_id
    native_id = uuid4()
    tracing.calls.record_started(tracing.scope, call_id, attempt.permit.dispatch_token, native_id.hex)
    tracing.repository.record_native_usage(attempt, str(native_id), None)
    forged_permit = replace(attempt, permit=replace(attempt.permit, dispatch_token=_id()))
    disputed = AgentRunUsage(total_tokens=999, total_price=Decimal(9))
    tracing.repository.record_native_usage(attempt, _id(), disputed)
    tracing.repository.record_native_usage(forged_permit, native_id.hex, disputed)
    assert tracing.repository.native_usage(tracing.scope, call_id) is None

    actual = (
        AgentRunUsage(prompt_tokens=2, completion_tokens=3, total_price=Decimal("0.125"))
        if pricing == "billed"
        else AgentRunUsage(prompt_unit_price=Decimal("0.001") if pricing == "free" else Decimal(0))
    )
    tracing.repository.record_native_usage(attempt, native_id.hex, actual)
    tracing.repository.record_native_usage(attempt, str(native_id), actual)
    tracing.repository.record_native_usage(attempt, str(native_id), disputed)
    fact = tracing.repository.native_usage(tracing.scope, call_id)
    assert fact is not None
    assert fact.total_tokens == actual.total_tokens
    assert (fact.prompt_tokens, fact.completion_tokens) == (actual.prompt_tokens, actual.completion_tokens)
    assert fact.cost == (None if pricing == "count_only" else actual.total_price)
    assert fact.currency == (None if pricing == "count_only" else "USD")
    assert fact.usage_id == tracing.repository.execution_key(tracing.scope, call_id)
    assert fact.usage_id == usage_id(tracing.scope.tenant_id, TargetKind.DIFY, str(native_id))
    assert fact.usage_id != str(native_id)
    other = tracing.attempt()
    tracing.calls.record_started(tracing.scope, other.permit.call_id, other.permit.dispatch_token, str(native_id))
    tracing.repository.record_native_usage(other, str(native_id), disputed)
    assert tracing.repository.native_usage(tracing.scope, other.permit.call_id) is None
    with tracing.sessions() as session:
        (stored,) = session.scalars(select(AgentCallExecutionUsage)).all()
        assert (stored.execution_id, stored.call_id) == (str(native_id), call_id)


def test_trace_link_requires_the_exact_finalized_span_and_accepted_root(tracing: _Harness) -> None:
    run, parent = tracing.root_trace()
    tracing.repository.bind_parent(tracing.scope, _context(run, parent))
    permit = tracing.attempt().permit
    call_id = permit.call_id
    invocation_id = str(uuid5(UUID(run.id), f"agent-call:{call_id}"))
    child_span = "3" * 16
    with tracing.sessions.begin() as session:
        session.add(
            ApplicationTraceInvocation(
                id=invocation_id,
                run_id=run.id,
                agent_id=permit.target.id,
                parent_span_id=parent.span_id,
                span_id=child_span,
                node_execution_id=None,
                attempt=0,
                agent_call_id=call_id,
            )
        )
    assert tracing.repository.link(tracing.scope, call_id) is None
    with tracing.sessions.begin() as session:
        accepted = session.get_one(ApplicationTraceRun, run.id)
        accepted.state = "accepted"
        accepted.span_urls = {child_span: "https://trace.example/execution"}
    assert tracing.repository.link(tracing.scope, call_id) is None
    with tracing.sessions.begin() as session:
        session.get_one(ApplicationTraceInvocation, invocation_id).finalized = True
    found = tracing.repository.link(tracing.scope, call_id)
    assert found is not None
    assert found.link.url == "https://trace.example/execution"
    assert found.link.span_id == child_span
    assert found.root_app_id == tracing.scope.app_id
    assert found.root_agent_id == tracing.scope.parent_agent_id
    with pytest.raises(CallNotFoundError):
        tracing.repository.link(replace(tracing.scope, parent_run_id=_id()), call_id)
    with tracing.sessions.begin() as session:
        session.get_one(ApplicationTraceRun, run.id).span_urls = {
            child_span: "https://user:secret@trace.example/execution"
        }
    assert tracing.repository.link(tracing.scope, call_id) is None


def test_coordinator_routes_verified_external_report_to_one_original_root_batch(tracing: _Harness) -> None:
    run, parent = tracing.root_trace()
    scheduled: list[str] = []
    coordinator = AgentCallTracing(
        repository=tracing.repository,
        traces=collector(
            ApplicationTraceRepository(
                tracing.sessions,
                workflow_runs=workflow_storage.create_api_workflow_run_repository(tracing.sessions),
                node_executions=workflow_storage.create_api_workflow_node_execution_repository(tracing.sessions),
            ),
            trace_records(tracing.sessions),
            scheduled,
        ),
    )
    coordinator.bind_parent(tracing.scope, _context(run, parent))

    native = tracing.attempt()
    native_context = coordinator.prepare_native(native)
    assert native_context is not None
    assert native_context.run_id == UUID(run.id)
    assert coordinator.prepare_native(native) == native_context

    external = tracing.attempt(target_kind=TargetKind.EXTERNAL)
    permit = external.permit
    with tracing.sessions.begin() as session:
        session.add(
            ExternalAgentInvocation(
                id=permit.call_id,
                tenant_id=external.scope.tenant_id,
                app_id=external.scope.app_id,
                initiator_id=external.scope.principal_id,
                agent_id=permit.target.id,
                origin="agent_call",
                request_key=permit.call_id,
                execution_key=permit.call_id,
                binding_epoch=permit.context_id,
                connection_revision_id=permit.snapshot_id,
                remote_state="completed",
                runtime_snapshot={"scope": {"actor_role": external.scope.principal_kind.value}},
            )
        )
    tracing.calls.record_external_started(external.scope, permit.call_id, permit.dispatch_token, permit.call_id)
    external = tracing.calls.get_dispatch(external.scope, permit.call_id, permit.dispatch_token)
    snapshot = ExternalCallSnapshot(permit.call_id, ExternalCallState.SUCCEEDED, execution_state="completed")
    facts = ExternalCallExecutionFacts(
        execution_id=permit.call_id,
        reported_total_tokens=0,
        steps=(),
        capture_enabled=True,
        capture_content=False,
        ended_at=naive_utc_now(),
    )

    coordinator.finish_external(external, snapshot, replace(facts, capture_enabled=False))
    coordinator.finish_external(external, replace(snapshot, invocation_id=_id()), facts)
    foreign_id = _id()
    coordinator.finish_external(
        external, replace(snapshot, invocation_id=foreign_id), replace(facts, execution_id=foreign_id)
    )
    unowned = replace(external, permit=replace(permit, dispatch_token=_id()))
    assert coordinator.prepare_native(unowned) is None
    coordinator.finish_external(unowned, snapshot, facts)
    assert not scheduled
    with tracing.sessions() as session:
        assert (
            session.scalar(
                select(ApplicationTraceInvocation).where(ApplicationTraceInvocation.agent_call_id == permit.call_id)
            )
            is None
        )
        assert session.scalar(select(ApplicationTraceBatch.id).limit(1)) is None

    coordinator.finish_external(external, snapshot, facts)
    coordinator.finish_external(external, snapshot, facts)

    with tracing.sessions() as session:
        native_invocation = session.get_one(ApplicationTraceInvocation, str(native_context.invocation_id))
        assert native_invocation.parent_span_id == parent.span_id
        assert native_invocation.agent_call_id == native.permit.call_id
        (external_invocation,) = session.scalars(
            select(ApplicationTraceInvocation).where(ApplicationTraceInvocation.agent_call_id == permit.call_id)
        )
        assert external_invocation.run_id == run.id
        assert external_invocation.parent_span_id == parent.span_id
        assert external_invocation.finalized
        (batch,) = session.scalars(select(ApplicationTraceBatch))
        assert batch.run_id == run.id
        assert batch.invocation_id == external_invocation.id
        assert batch.final
        (wrapper,) = batch.spans
        assert wrapper["parent_span_id"] == external_invocation.span_id
        assert wrapper["attributes"]["dify.external.invocation_id"] == permit.call_id
        assert wrapper["attributes"]["dify.external.reported_total_tokens"] == 0
    assert scheduled == [run.id, run.id]
