"""Real Temporary Call ownership/workspace persistence with an SDK transport fixture."""

import json
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import timedelta
from typing import override
from uuid import UUID, uuid4

import httpx
import pytest
from dify_agent.client import Client
from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.layers.history import State as HistoryState
from dify_agent.protocol import (
    AgentRunUsage,
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    CreateRunRequest,
    DestroyExecutionBindingRequest,
    RunComposition,
    RunFailedEvent,
    RunFailedEventData,
    RunLayerSpec,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from adapters.agent_call_temporary import TemporaryAgentCallAdapter, TemporaryRunPreparer
from clients.agent_backend.client import DifyAgentBackendRunClient
from core.workflow.file_reference import resolve_file_record_id
from graphon.enums import WorkflowExecutionStatus
from graphon.file import File
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_call import AgentCallContext, AgentCallParentRun
from models.enums import ConversationFromSource, CreatorUserRole
from models.model import App, AppMode, Conversation, Message
from models.workflow import WorkflowRun, WorkflowRunTriggeredFrom, WorkflowType
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.conversation.lifecycle import retire_conversation
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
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
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.native_execution import NativeChildUnavailableError, NativeObservationUnavailableError
from services.agent_calls.ports import AgentCallPolicy
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.model_factories import make_upload_file


def _id() -> str:
    return str(uuid4())


def _history(marker: str) -> SessionSnapshot:
    return SessionSnapshot(
        layers={
            "history": HistoryState(messages=[ModelRequest(parts=[UserPromptPart(content=marker)])]).model_dump(
                mode="json"
            )
        }
    )


@dataclass
class _Policy(AgentCallPolicy):
    configuration_id: str
    denied: str | None = None

    @override
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        return PolicyDecision(self.denied is None, self.configuration_id, self.denied)

    @override
    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        return PolicyDecision(self.denied is None, self.configuration_id, self.denied)


@dataclass
class _Prepared:
    attempt: DispatchInput
    binding_id: str
    backend_binding_ref: str
    session_snapshot: SessionSnapshot | None
    output_directory: str
    files: tuple[File, ...]
    tracing: ApplicationTracingContext | None


class _Prepare(TemporaryRunPreparer):
    """Capture the trusted adapter boundary; provider/config mapping has its own tests."""

    def __init__(self) -> None:
        self.inputs: list[_Prepared] = []
        self.before_return: Callable[[], None] | None = None
        self.forbidden_delegation = False

    @override
    def __call__(
        self,
        attempt: DispatchInput,
        *,
        binding_id: str,
        backend_binding_ref: str,
        session_snapshot: SessionSnapshot | None,
        output_directory: str,
        files: tuple[File, ...],
        tracing: ApplicationTracingContext | None = None,
    ) -> CreateRunRequest:
        self.inputs.append(
            _Prepared(attempt, binding_id, backend_binding_ref, session_snapshot, output_directory, files, tracing)
        )
        if self.before_return is not None:
            self.before_return()
        layers = [
            RunLayerSpec(name="history"),
            RunLayerSpec(name="llm", config={"plugin_id": "test", "model_provider": "test", "model": "test"}),
            RunLayerSpec(
                name="agent_call_child",
                config={"call_id": attempt.permit.call_id, "dispatch_token": attempt.permit.dispatch_token},
            ),
        ]
        if self.forbidden_delegation:
            layers.append(RunLayerSpec(name="agent_call", config={"capability": "must-not-execute"}))
        return CreateRunRequest(composition=RunComposition(layers=layers), session_snapshot=session_snapshot)


@dataclass
class _Temporary:
    sessions: sessionmaker[Session]
    calls: AgentCallService
    adapter: TemporaryAgentCallAdapter
    prepare: _Prepare
    scope: ParentScope
    target: Target
    configuration_id: str
    allocations: list[CreateExecutionBindingRequest]
    discarded: list[DestroyExecutionBindingRequest]
    requests: list[CreateRunRequest]
    during_allocation: list[Callable[[], None]]

    def attempt(self, *, previous: str | None = None, materials: tuple[str, ...] = ()) -> DispatchInput:
        accepted = self.calls.admit(
            self.scope, AdmissionRequest(_id(), self.target, {"prompt": "Explicit child task"}, materials, previous)
        )
        permit = self.calls.dispatch(self.scope, accepted.call_id)
        assert permit is not None
        return self.calls.get_dispatch(self.scope, accepted.call_id, permit.dispatch_token)

    def start(self, attempt: DispatchInput) -> tuple[str, DispatchInput]:
        run = self.adapter.start(attempt)
        self.calls.record_started(self.scope, attempt.permit.call_id, attempt.permit.dispatch_token, run)
        return run, self.calls.get_dispatch(self.scope, attempt.permit.call_id, attempt.permit.dispatch_token)


@pytest.fixture(params=list(ParentSurface))
def temporary(sqlite_session_factory: sessionmaker[Session], request: pytest.FixtureRequest) -> Generator[_Temporary]:
    surface: ParentSurface = request.param
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=_id(),
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.END_USER if surface == ParentSurface.AGENT_APP else PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=_id() if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )
    with sqlite_session_factory.begin() as session:
        session.add(
            App(
                id=scope.app_id,
                tenant_id=scope.tenant_id,
                name="Source Parent",
                mode=AppMode.AGENT if surface == ParentSurface.AGENT_APP else AppMode.WORKFLOW,
                enable_api=True,
                enable_site=True,
            )
        )
        if surface == ParentSurface.AGENT_APP:
            assert scope.conversation_id is not None
            session.add(
                Conversation(
                    id=scope.conversation_id,
                    app_id=scope.app_id,
                    mode=AppMode.AGENT,
                    name="Source conversation",
                    from_source=ConversationFromSource.API,
                    from_end_user_id=scope.principal_id,
                )
            )
        else:
            assert scope.workflow_run_id is not None
            session.add(
                WorkflowRun(
                    id=scope.workflow_run_id,
                    tenant_id=scope.tenant_id,
                    app_id=scope.app_id,
                    workflow_id=_id(),
                    type=WorkflowType.WORKFLOW,
                    triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                    version="draft",
                    status=WorkflowExecutionStatus.RUNNING,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=scope.principal_id,
                )
            )
    configuration_id = _id()
    capture = TemporaryCallConfiguration(configuration_id, "snapshot", {"fixture": "trusted-reference-only"})
    calls = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), _Policy(scope.parent_run_id))
    calls.register_parent(
        ParentRegistration(
            scope,
            naive_utc_now() + timedelta(minutes=5),
            ParentCallConfig(configuration_id, frozenset(), True, temporary_configuration=capture),
        )
    )
    allocations: list[CreateExecutionBindingRequest] = []
    discarded: list[DestroyExecutionBindingRequest] = []
    requests: list[CreateRunRequest] = []
    during_allocation: list[Callable[[], None]] = []

    def respond(incoming: httpx.Request) -> httpx.Response:
        if incoming.url.path == "/execution-bindings":
            allocation = CreateExecutionBindingRequest.model_validate_json(incoming.content)
            allocations.append(allocation)
            for callback in during_allocation:
                callback()
            return httpx.Response(
                201,
                json=CreateExecutionBindingResponse(
                    binding_ref="binding-" + allocation.binding_id,
                    workspace_ref=allocation.existing_workspace_ref or "workspace-" + allocation.workspace_id,
                ).model_dump(mode="json"),
            )
        if incoming.url.path == "/execution-bindings/destroy":
            discarded.append(DestroyExecutionBindingRequest.model_validate_json(incoming.content))
            return httpx.Response(204)
        assert incoming.url.path == "/runs"
        requests.append(CreateRunRequest.model_validate_json(incoming.content))
        return httpx.Response(201, json={"run_id": uuid4().hex, "status": "running"})

    prepare = _Prepare()
    with httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as http:
        sdk = Client(base_url="http://temporary-backend.test", sync_http_client=http)
        adapter = TemporaryAgentCallAdapter(
            session_factory=sqlite_session_factory,
            client=DifyAgentBackendRunClient(sdk),
            allocate=sdk.create_execution_binding_sync,
            destroy=sdk.destroy_execution_binding_sync,
            prepare=prepare,
            policy=_Policy(scope.parent_run_id),
            calls=calls,
        )
        yield _Temporary(
            sqlite_session_factory,
            calls,
            adapter,
            prepare,
            scope,
            Target(TargetKind.TEMPORARY, _id()),
            configuration_id,
            allocations,
            discarded,
            requests,
            during_allocation,
        )


def test_temporary_start_owns_empty_isolated_workspace_without_any_asset_or_logs(temporary: _Temporary) -> None:
    if temporary.scope.surface == ParentSurface.WORKFLOW:
        with temporary.sessions.begin() as session:
            session.get_one(WorkflowRun, temporary.scope.workflow_run_id).status = WorkflowExecutionStatus.PAUSED
    first = temporary.attempt()
    second = temporary.attempt()
    temporary.start(first)
    temporary.start(second)
    assert len(temporary.requests) == len(temporary.allocations) == 2
    initial, independent = temporary.prepare.inputs
    assert initial.session_snapshot is None
    assert independent.session_snapshot is None
    assert initial.binding_id != independent.binding_id
    assert initial.output_directory == f"outputs/{first.permit.context_id}"
    assert independent.output_directory == f"outputs/{second.permit.context_id}"
    for allocation in temporary.allocations:
        assert allocation.agent_id == temporary.scope.parent_agent_id
        assert allocation.home_snapshot_ref is None
        assert allocation.existing_workspace_ref is None
    for prepared in temporary.prepare.inputs:
        assert prepared.attempt.scope == temporary.scope
        assert prepared.attempt.input_data == {"prompt": "Explicit child task"}
        assert prepared.attempt.temporary_configuration is not None
        assert prepared.attempt.temporary_configuration.configuration_id == temporary.configuration_id
    with temporary.sessions() as session:
        owners = list(session.scalars(select(AgentWorkspace)))
        assert {owner.owner_type for owner in owners} == {AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT}
        assert {owner.owner_id for owner in owners} == {first.permit.context_id, second.permit.context_id}
        assert {owner.app_id for owner in owners} == {temporary.scope.app_id}
        for model in (Agent, Message):
            assert session.scalar(select(func.count()).select_from(model)) == 0
        assert session.scalar(select(func.count()).select_from(App)) == 1
        assert session.scalar(select(func.count()).select_from(Conversation)) == (
            1 if temporary.scope.conversation_id else 0
        )


def test_failed_temporary_history_continues_same_binding_and_late_old_terminal_cannot_overwrite(
    temporary: _Temporary,
) -> None:
    first = temporary.attempt()
    run, running = temporary.start(first)
    partial = _history("only this child partial history")
    failed = RunFailedEvent(id="1-0", run_id=run, data=RunFailedEventData(error="failed", session_snapshot=partial))
    temporary.adapter.record_terminal(running, failed)
    temporary.adapter.record_terminal(running, failed)
    changed = RunSucceededEvent(
        id="2-0", run_id=run, data=RunSucceededEventData(output="conflict", session_snapshot=_history("conflict"))
    )
    with pytest.raises(NativeObservationUnavailableError):
        temporary.adapter.record_terminal(running, changed)
    temporary.calls.finish_call(
        temporary.scope,
        first.permit.call_id,
        first.permit.dispatch_token,
        TerminalResult("native:1-0", CallStatus.FAILED),
    )
    successor = temporary.attempt(previous=first.permit.call_id)
    next_run, next_running = temporary.start(successor)
    assert successor.permit.call_id != first.permit.call_id
    assert successor.permit.context_id == first.permit.context_id
    assert len(temporary.allocations) == 1
    assert temporary.prepare.inputs[1].binding_id == temporary.prepare.inputs[0].binding_id
    assert temporary.prepare.inputs[1].session_snapshot == partial
    final = _history("successor child history")
    temporary.adapter.record_terminal(
        next_running,
        RunSucceededEvent(id="1-0", run_id=next_run, data=RunSucceededEventData(output="done", session_snapshot=final)),
    )
    temporary.adapter.record_terminal(running, failed)
    with temporary.sessions() as session:
        binding = session.get_one(AgentWorkspaceBinding, temporary.prepare.inputs[0].binding_id)
        assert SessionSnapshot.model_validate_json(binding.session_snapshot or "{}") == final
        context = session.get_one(AgentCallContext, successor.permit.context_id)
        assert context.last_checkpoint_call_id == successor.permit.call_id
        assert context.native_checkpoint_fingerprint is not None
        assert session.scalar(select(func.count()).select_from(Message)) == 0


def test_stop_during_allocation_reclaims_temporary_binding_without_staging(
    temporary: _Temporary, sqlite_engine: Engine
) -> None:
    attempt = temporary.attempt()

    def stop() -> None:
        pool = sqlite_engine.pool
        assert isinstance(pool, QueuePool)
        assert pool.checkedout() == 0
        temporary.calls.request_stop(temporary.scope, attempt.permit.call_id)

    temporary.during_allocation.append(stop)
    with pytest.raises(NativeChildUnavailableError, match="dispatch_not_active"):
        temporary.adapter.start(attempt)
    assert temporary.requests == []
    (allocation,) = temporary.allocations
    (discarded,) = temporary.discarded
    assert discarded.binding_ref == f"binding-{allocation.binding_id}"
    assert discarded.destroy_workspace
    assert discarded.workspace_ref == f"workspace-{allocation.workspace_id}"
    with temporary.sessions() as session:
        assert session.get(AgentWorkspaceBinding, allocation.binding_id) is None
        assert session.get(AgentWorkspace, allocation.workspace_id) is None


def test_parent_stop_during_preparation_blocks_create_and_temporary_cannot_delegate(temporary: _Temporary) -> None:
    first = temporary.attempt()

    def stop() -> None:
        temporary.calls.request_stop(temporary.scope, first.permit.call_id)

    temporary.prepare.before_return = stop
    with pytest.raises(NativeChildUnavailableError):
        temporary.adapter.start(first)
    assert temporary.requests == []
    temporary.prepare.before_return = None
    temporary.prepare.forbidden_delegation = True
    independent = temporary.attempt()
    with pytest.raises(NativeChildUnavailableError, match="temporary_delegation_forbidden"):
        temporary.adapter.start(independent)
    assert temporary.requests == []


def test_mismatched_terminal_cannot_write_temporary_checkpoint(temporary: _Temporary) -> None:
    run, attempt = temporary.start(temporary.attempt())
    assert run
    with pytest.raises(NativeObservationUnavailableError):
        temporary.adapter.record_terminal(
            attempt,
            RunSucceededEvent(
                id="1-0",
                run_id=uuid4().hex,
                data=RunSucceededEventData(output="wrong", session_snapshot=_history("wrong")),
            ),
        )
    with temporary.sessions() as session:
        context = session.get_one(AgentCallContext, attempt.permit.context_id)
        assert context.last_checkpoint_call_id is None
        assert context.native_checkpoint_fingerprint is None
        assert session.get_one(AgentWorkspaceBinding, temporary.prepare.inputs[0].binding_id).session_snapshot is None
    assert "wrong" not in json.dumps(temporary.requests[0].model_dump(mode="json"))


def test_temporary_materials_are_explicit_original_owned_references_only(temporary: _Temporary) -> None:
    with temporary.sessions.begin() as session:
        role = (
            CreatorUserRole.ACCOUNT
            if temporary.scope.principal_kind == PrincipalKind.ACCOUNT
            else CreatorUserRole.END_USER
        )
        selected = make_upload_file(
            tenant_id=temporary.scope.tenant_id, created_by=temporary.scope.principal_id, created_by_role=role
        )
        unselected = make_upload_file(
            tenant_id=temporary.scope.tenant_id, created_by=temporary.scope.principal_id, created_by_role=role
        )
        other_owner = make_upload_file(tenant_id=temporary.scope.tenant_id, created_by=_id(), created_by_role=role)
        session.add_all([selected, unselected, other_owner])
        session.flush()
        selected_id, unselected_id, other_id = selected.id, unselected.id, other_owner.id
        parent = session.get_one(AgentCallParentRun, temporary.scope.parent_run_id)
        assert isinstance(parent.config, dict)
        parent.config = {**parent.config, "granted_upload_ids": [selected_id]}
    temporary.start(temporary.attempt(materials=(selected_id,)))
    assert len(temporary.prepare.inputs[0].files) == 1
    reference = temporary.prepare.inputs[0].files[0].reference
    assert reference is not None
    assert resolve_file_record_id(reference) == selected_id != unselected_id
    for identifier in (other_id, "not-an-upload-id"):
        rejected = temporary.attempt(materials=(identifier,))
        with pytest.raises(NativeChildUnavailableError, match="material_handoff_unavailable"):
            temporary.adapter.start(rejected)
    assert len(temporary.requests) == 1


def test_parent_closed_still_retains_fenced_late_failure_history_without_delivery(temporary: _Temporary) -> None:
    run, attempt = temporary.start(temporary.attempt())
    temporary.calls.close_parent(temporary.scope)
    partial = _history("late partial child output")
    temporary.adapter.record_terminal(
        attempt, RunFailedEvent(id="1-0", run_id=run, data=RunFailedEventData(error="failed", session_snapshot=partial))
    )
    temporary.calls.finish_call(
        temporary.scope,
        attempt.permit.call_id,
        attempt.permit.dispatch_token,
        TerminalResult("native:1-0", CallStatus.FAILED, reason="native_run_failed"),
    )
    assert temporary.calls.offer_result(temporary.scope, attempt.permit.call_id) is None
    with temporary.sessions() as session:
        binding = session.get_one(AgentWorkspaceBinding, temporary.prepare.inputs[0].binding_id)
        assert SessionSnapshot.model_validate_json(binding.session_snapshot or "{}") == partial
        assert session.scalar(select(func.count()).select_from(Message)) == 0


def _retire_source(temporary: _Temporary) -> None:
    """Commit the real product cleanup path while the worker is delayed."""
    with temporary.sessions.begin() as session:
        if temporary.scope.surface == ParentSurface.AGENT_APP:
            app = session.get_one(App, temporary.scope.app_id)
            conversation = session.get_one(Conversation, temporary.scope.conversation_id)
            retire_conversation(app_model=app, conversation=conversation, session=session)
        else:
            assert temporary.scope.workflow_run_id is not None
            AgentWorkspaceRepository(session=session).retire_workflow_run(
                tenant_id=temporary.scope.tenant_id,
                app_id=temporary.scope.app_id,
                workflow_run_id=temporary.scope.workflow_run_id,
            )
            session.get_one(WorkflowRun, temporary.scope.workflow_run_id).status = WorkflowExecutionStatus.SUCCEEDED


@pytest.mark.parametrize("when", ["before_allocation", "during_allocation", "before_submit"])
def test_source_cleanup_wins_against_delayed_temporary_dispatch(temporary: _Temporary, when: str) -> None:
    attempt = temporary.attempt()
    if when == "before_allocation":
        _retire_source(temporary)
    elif when == "during_allocation":
        temporary.during_allocation.append(lambda: _retire_source(temporary))
    else:
        temporary.prepare.before_return = lambda: _retire_source(temporary)
    # The ordinary Workflow stop marker also blocks before a workspace-phase
    # read when the worker observes it outside the network allocation window.
    reason = (
        "parent_not_active"
        if temporary.scope.surface == ParentSurface.WORKFLOW and when != "during_allocation"
        else "temporary_source_unavailable"
    )
    with pytest.raises(NativeChildUnavailableError, match=reason):
        temporary.adapter.start(attempt)
    assert temporary.requests == []
    assert len(temporary.allocations) == (0 if when == "before_allocation" else 1)
    assert len(temporary.discarded) == (1 if when == "during_allocation" else 0)
    with temporary.sessions() as session:
        rows = list(session.scalars(select(AgentWorkspace)))
        if when == "before_submit":
            assert len(rows) == 1
            assert rows[0].status == AgentWorkingResourceStatus.RETIRED
        else:
            assert rows == []


@pytest.mark.parametrize("invalid", ["missing", "other_app", "other_tenant"])
def test_temporary_owner_must_exist_in_the_exact_source_scope(temporary: _Temporary, invalid: str) -> None:
    attempt = temporary.attempt()
    with temporary.sessions.begin() as session:
        if temporary.scope.surface == ParentSurface.AGENT_APP:
            conversation = session.get_one(Conversation, temporary.scope.conversation_id)
            if invalid == "missing":
                session.delete(conversation)
            elif invalid == "other_app":
                conversation.app_id = _id()
            else:
                session.get_one(App, temporary.scope.app_id).tenant_id = _id()
        else:
            workflow = session.get_one(WorkflowRun, temporary.scope.workflow_run_id)
            if invalid == "missing":
                session.delete(workflow)
            elif invalid == "other_app":
                workflow.app_id = _id()
            else:
                workflow.tenant_id = _id()
    with pytest.raises(NativeChildUnavailableError, match="temporary_source_unavailable"):
        temporary.adapter.start(attempt)
    assert temporary.allocations == []
    assert temporary.requests == []


def test_closed_owner_retirement_does_not_discard_actual_late_terminal(
    temporary: _Temporary, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    frozen = ApplicationTracingContext(
        run_id=uuid4(),
        invocation_id=uuid4(),
        trace_id=uuid4().hex,
        parent_span_id=uuid4().hex[:16],
        session_id="frozen parent session",
        capture_content=False,
    )
    facts: list[tuple[str, AgentRunUsage | None]] = []

    def record(attempt: DispatchInput, native_run_id: str, usage: AgentRunUsage | None) -> None:
        assert attempt.permit.context_id is not None
        with temporary.sessions() as session:
            context = session.get_one(AgentCallContext, attempt.permit.context_id)
            assert context.last_checkpoint_call_id == attempt.permit.call_id
        facts.append((native_run_id, usage))
        raise RuntimeError("private usage persistence failure")

    monkeypatch.setattr(temporary.adapter, "_prepare_native_trace", lambda _: frozen)
    monkeypatch.setattr(temporary.adapter, "_record_native_usage", record)
    native_id, attempt = temporary.start(temporary.attempt())
    assert temporary.prepare.inputs[0].tracing == frozen
    temporary.calls.close_parent(temporary.scope)
    _retire_source(temporary)
    usage = AgentRunUsage()
    archive = RunFailedEvent(
        id="2-0",
        run_id=native_id,
        data=RunFailedEventData(
            error="failed", session_snapshot=_history("the closed workspace has retired"), usage=usage
        ),
    )
    temporary.adapter.record_terminal(attempt, archive)
    temporary.adapter.record_terminal(attempt, archive)
    assert facts == [(str(UUID(native_id)), usage)] * 2
    assert "Could not retain native child usage" in caplog.text
    assert "private usage persistence failure" not in caplog.text
    temporary.calls.finish_call(
        temporary.scope,
        attempt.permit.call_id,
        attempt.permit.dispatch_token,
        TerminalResult("native:2-0", CallStatus.FAILED, "partial remains in the Call", "native_run_failed"),
    )
    with temporary.sessions() as session:
        binding = session.get_one(AgentWorkspaceBinding, temporary.prepare.inputs[0].binding_id)
        assert binding.status == AgentWorkingResourceStatus.RETIRED
        context = session.get_one(AgentCallContext, attempt.permit.context_id)
        assert context.native_checkpoint_fingerprint is not None
        assert context.last_checkpoint_call_id == attempt.permit.call_id
    assert (
        temporary.calls.get_call(temporary.scope, attempt.permit.call_id).output_data == "partial remains in the Call"
    )
    assert temporary.calls.offer_result(temporary.scope, attempt.permit.call_id) is None
