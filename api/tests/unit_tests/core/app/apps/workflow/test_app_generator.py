from __future__ import annotations

import contextlib
import contextvars
import json
from collections.abc import Callable, Generator, Mapping, Sequence
from datetime import timedelta
from functools import partial
from types import SimpleNamespace
from typing import override
from unittest.mock import MagicMock, Mock

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent, WorkflowRunCompleted
from flask import Flask
from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import InstanceState, Session, sessionmaker

import core.app.apps.workflow.app_generator as _workflow_app_generator
import core.app.apps.workflow.app_generator as app_generator_module
from controllers.console.app.workflow import LoopNodeRunPayload
from controllers.inner_api.plugin.wraps import get_user
from core.app.app_config.entities import AppAdditionalFeatures, WorkflowUIBasedAppConfig
from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory, NoopDraftVariableSaver
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.workflow import app_generator as _app_generator_extra_app_generator_module
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner, WorkflowRunDriver
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity
from core.app.entities.queue_entities import QueueErrorEvent, QueueWorkflowSucceededEvent
from core.app.entities.task_entities import WorkflowAppBlockingResponse
from core.app.file_access import (
    DatabaseFileAccessController,
    FileAccessScope,
    bind_file_access_scope,
    get_current_file_access_scope,
)
from core.app.file_access.scope import publish_workflow_tool_file_access, workflow_tool_file_owner
from core.app.layers.pause_state_persist_layer import (
    PauseStateLayerConfig,
    WorkflowResumptionContext,
    _WorkflowGenerateEntityWrapper,
)
from core.app.workflow.file_runtime import DifyWorkflowFileRuntime
from core.human_input_v2.resolved_form import ResolvedForm
from core.human_input_v2.shared.values import RecipientId, TenantId
from core.repositories import SQLAlchemyWorkflowExecutionRepository, SQLAlchemyWorkflowNodeExecutionRepository
from core.tools.tool_file_manager import ToolFileManager
from core.workflow.file_reference import build_file_reference
from core.workflow.node_runtime import resolve_dify_run_context
from core.workflow.system_variables import SystemVariableKey, get_system_text
from enums.creator import CreatorUserRole
from extensions.tracing import ExecutionTraceScopes, bind_tracing, create_trace_scope
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
from graphon.engine_events import GraphRunSucceededEvent
from graphon.enums import NodeType, WorkflowExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from graphon.runtime import RuntimeState, VariablePool
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from graphon.variables.input_entities import VariableEntity
from graphon.variables.segments import ArrayFileSegment, FileSegment
from libs.datetime_utils import naive_utc_now
from models.account import Account
from models.enums import EndUserType, WorkflowRunTriggeredFrom
from models.model import App, AppMode, EndUser
from models.snippet import CustomizedSnippet
from models.workflow import Workflow, WorkflowKind, WorkflowNodeExecutionTriggeredFrom, WorkflowRun, WorkflowType
from repositories.entities.workflow_execution import WorkflowExecutionIdentity
from repositories.human_input_v2.form_repository import Form, FormCreateParams
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind
from services.agent_calls.files import RunFileOwner
from services.file_adapters import build_file_service
from services.file_request_service import FileRequestService
from services.human_input_v2.submission_service import HumanInputSubmissionService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.model_factories import make_account, make_upload_file, make_workflow
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

"""SQLite-backed tests for workflow app generation and worker reload behavior."""


type WorkflowGeneratorWorker = Callable[
    [
        Flask,
        WorkflowAppGenerateEntity,
        AppQueueManager,
        contextvars.Context,
        VariableLoader,
        WorkflowExecutionRepository,
        WorkflowNodeExecutionRepository,
        str | None,
        Sequence[Layer],
        RuntimeState | None,
        ResponseStreamFilter | None,
        PauseStateLayerConfig | None,
    ],
    None,
]


class _TraceRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


class _RecordingTraceScopes(ExecutionTraceScopes):
    """Record the metadata passed through the real tracing extension boundary."""

    def __init__(self, scope: TraceScope) -> None:
        self.scope = scope
        self.calls: list[tuple[str, str | None, str | None, str | None, TraceCorrelation]] = []

    @override
    def for_execution(
        self,
        *,
        tenant_id: str,
        app_id: str | None,
        app_tracing: str | None,
        user_id: str | None,
        correlation: TraceCorrelation,
    ) -> TraceScope:
        self.calls.append((tenant_id, app_id, app_tracing, user_id, correlation))
        return self.scope

    @override
    def for_app(
        self,
        *,
        tenant_id: str,
        app_id: str | None,
        user_id: str | None,
        correlation: TraceCorrelation,
    ) -> None:
        return None


class _PersistedRunRecorder:
    """Record each workflow trace with the run status persisted when it was emitted."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self.events: list[TraceEvent] = []
        self.persisted_statuses: list[str | None] = []

    def emit(self, event: TraceEvent) -> None:
        assert isinstance(event.payload, WorkflowRunCompleted)
        self.events.append(event)
        with self._session_factory() as session:
            run = session.get(WorkflowRun, event.payload.workflow_run_id)
            self.persisted_statuses.append(run.status if run is not None else None)


def _trace_scope(recorder: _TraceRecorder | _PersistedRunRecorder, *, app: App, end_user: EndUser) -> TraceScope:
    return TraceScope(
        emitter=recorder,
        tenant_id=app.tenant_id,
        app_id=app.id,
        user_id=end_user.session_id,
        correlation=TraceCorrelation(
            external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


def _workflow_app_generator_workflow(
    *,
    workflow_id: str = "workflow",
    app_id: str = "app",
    tenant_id: str = "tenant",
    kind: WorkflowKind = WorkflowKind.STANDARD,
) -> Workflow:
    return make_workflow(
        workflow_id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=kind,
        version="1",
        created_by="creator",
        graph={"nodes": [{"id": "start", "data": {"type": "start", "title": "Start", "variables": []}}], "edges": []},
    )


def _persist_generator_rows(sqlite_session: Session) -> tuple[App, Workflow, EndUser]:
    workflow = _workflow_app_generator_workflow()
    app = App(
        id="app",
        tenant_id="tenant",
        name="Workflow app",
        description="",
        mode=AppMode.WORKFLOW,
        workflow_id=workflow.id,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )
    end_user = EndUser(
        id="user",
        tenant_id="tenant",
        app_id=app.id,
        type=EndUserType.SERVICE_API,
        name="End user",
        session_id="end-user-session",
    )
    sqlite_session.add_all([workflow, app, end_user])
    sqlite_session.commit()
    return app, workflow, end_user


def _app_config(app: App, workflow: Workflow) -> WorkflowUIBasedAppConfig:
    return WorkflowUIBasedAppConfig(
        tenant_id=app.tenant_id,
        app_id=app.id,
        app_mode=app.mode,
        workflow_id=workflow.id,
    )


def _generate_entity(
    app: App,
    workflow: Workflow,
    end_user: EndUser,
    *,
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
    stream: bool = True,
) -> WorkflowAppGenerateEntity:
    return WorkflowAppGenerateEntity(
        user_from=UserFrom.END_USER,
        task_id="task",
        app_config=_app_config(app, workflow),
        inputs={},
        files=[],
        user_id=end_user.id,
        stream=stream,
        invoke_from=invoke_from,
        trace_scope=_trace_scope(_TraceRecorder(), app=app, end_user=end_user),
        workflow_execution_id="run",
    )


def _runtime_state() -> RuntimeState:
    return RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)


def _generator() -> WorkflowAppGenerator:
    return WorkflowAppGenerator(
        execution_driver=WorkflowRunAgg.run,
        knowledge_retrieval=make_knowledge_retriever(),
    )


def _repositories(
    sqlite_session_factory: sessionmaker[Session], app: App, end_user: EndUser
) -> tuple[SQLAlchemyWorkflowExecutionRepository, SQLAlchemyWorkflowNodeExecutionRepository]:
    return (
        SQLAlchemyWorkflowExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=app.tenant_id,
            user=end_user,
            app_id=app.id,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        ),
        SQLAlchemyWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=app.tenant_id,
            user=end_user,
            app_id=app.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            files=build_file_service(session_factory=sqlite_session_factory),
        ),
    )


class TestWorkflowAppGeneratorCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def disable_enterprise_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    @staticmethod
    @pytest.mark.parametrize("file_list", [False, True], ids=["single-file", "file-list"])
    @pytest.mark.parametrize("invoke_from", [InvokeFrom.WEB_APP, InvokeFrom.SERVICE_API])
    def test_resumed_end_user_can_output_accepted_hitl_files(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        file_list: bool,
        invoke_from: InvokeFrom,
    ) -> None:
        app, workflow, end_user = _persist_generator_rows(sqlite_session)
        uploaded = make_upload_file(tenant_id=app.tenant_id, created_by="approver")
        unrelated = make_upload_file(tenant_id=app.tenant_id, created_by="approver")
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
                    {
                        "id": "end",
                        "data": {
                            "type": "end",
                            "title": "End",
                            "outputs": [{"variable": "result", "value_selector": ["approval", "file"]}],
                        },
                    },
                ],
                "edges": [{"source": "start", "target": "end"}],
            }
        )
        sqlite_session.add_all(
            [
                uploaded,
                unrelated,
                WorkflowRun(
                    id="run",
                    tenant_id=app.tenant_id,
                    app_id=app.id,
                    workflow_id=workflow.id,
                    type=workflow.type,
                    triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                    version=workflow.version,
                    graph=workflow.graph,
                    inputs="{}",
                    status=WorkflowExecutionStatus.PAUSED,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=end_user.id,
                ),
            ]
        )
        sqlite_session.commit()
        file = File(
            file_type=FileType.DOCUMENT,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference=build_file_reference(record_id=uploaded.id),
            filename=uploaded.name,
            extension=".txt",
            mime_type=uploaded.mime_type,
            size=uploaded.size,
        )
        submitted = ArrayFileSegment(value=[file]) if file_list else FileSegment(value=file)
        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            repository = SQLAlchemyFormRepository(session, TenantId(app.tenant_id), app.id)
            form = repository.create_form(
                FormCreateParams(
                    workflow_run_id="run",
                    node_execution_id="approval-execution",
                    resolved_form=ResolvedForm(title="Approval", parts=(), actions=(), legacy_form_content=""),
                    expiration_time=now + timedelta(hours=1),
                    global_timeout_deadline=now + timedelta(days=1),
                )
            )
            accepted = repository.submit_form(
                form.id,
                submitted_by_recipient_id=RecipientId("recipient"),
                submitted_by_delivery_id="delivery",
                selected_action_id="approve",
                raw_submission_inputs={},
                normalized_submission_data={"file": submitted},
            )
            assert isinstance(accepted, Form)
        state = RuntimeState(workflow_id=workflow.id, variable_pool=VariablePool(), start_at=0)
        state.variable_pool.add(["approval", "file"], submitted)
        state.variable_pool.add(["sys", "workflow_run_id"], "run")
        state.variable_pool.add(["sys", "app_id"], app.id)
        file_runtime = DifyWorkflowFileRuntime(file_access_controller=DatabaseFileAccessController())
        monkeypatch.setattr(file_runtime, "_secret_key", lambda: b"test-key")
        completed: list[GraphRunSucceededEvent] = []

        def execute(
            runner: WorkflowBasedAppRunner,
            _pause_config: PauseStateLayerConfig | None,
            _executions: WorkflowExecutionRepository,
            _nodes: WorkflowNodeExecutionRepository,
        ) -> None:
            prepared = runner.prepare()
            assert prepared is not None
            events = list(prepared.entry.run())
            completed.extend(event for event in events if isinstance(event, GraphRunSucceededEvent))

        def respond(**_kwargs: object) -> dict[str, object]:
            assert file_runtime.resolve_upload_file_uri(upload_file_id=uploaded.id).startswith(
                f"/files/{uploaded.id}/file-preview?"
            )
            with pytest.raises(ValueError, match="not found"):
                file_runtime.resolve_upload_file_uri(upload_file_id=unrelated.id)
            return {}

        generator = WorkflowAppGenerator(execution_driver=execute, knowledge_retrieval=make_knowledge_retriever())
        monkeypatch.setattr(generator, "_handle_response", respond)
        monkeypatch.setattr(
            _workflow_app_generator.WorkflowAppGenerateResponseConverter,
            "convert",
            lambda response, invoke_from: response,
        )
        execution_repository, node_repository = _repositories(sqlite_session_factory, app, end_user)
        generator.resume(
            app_model=app,
            workflow=workflow,
            user=end_user,
            application_generate_entity=_generate_entity(app, workflow, end_user, invoke_from=invoke_from),
            graph_runtime_state=state,
            workflow_execution_repository=execution_repository,
            workflow_node_execution_repository=node_repository,
            restore_file_access=partial(
                HumanInputSubmissionService(session_factory=sqlite_session_factory).grant_submitted_file_access,
                app_id=app.id,
                workflow_run_id="run",
            ),
        )

        assert len(completed) == 1
        assert completed[0].outputs["result"] == submitted.value

    @staticmethod
    def test_worker_executes_and_persists_a_workflow_through_the_injected_driver(
        app: Flask, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        app_model, workflow, end_user = _persist_generator_rows(sqlite_session)
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
                    {
                        "id": "end",
                        "data": {
                            "type": "end",
                            "title": "End",
                            "outputs": [{"variable": "caller", "value_selector": ["sys", "user_id"]}],
                        },
                    },
                ],
                "edges": [{"id": "start-end", "source": "start", "target": "end"}],
            }
        )
        sqlite_session.commit()
        recorder = _PersistedRunRecorder(sqlite_session_factory)
        entity = WorkflowAppGenerateEntity(
            user_from=UserFrom.END_USER,
            task_id="worker-task",
            app_config=_app_config(app_model, workflow),
            inputs={},
            files=[],
            user_id=end_user.id,
            stream=True,
            invoke_from=InvokeFrom.SERVICE_API,
            workflow_execution_id="worker-run",
            trace_scope=_trace_scope(recorder, app=app_model, end_user=end_user),
        )
        queue = WorkflowAppQueueManager(entity.task_id, end_user.id, entity.invoke_from, AppMode.WORKFLOW)
        execution_repository, node_repository = _repositories(sqlite_session_factory, app_model, end_user)

        WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
        )._generate_worker(
            flask_app=app,
            application_generate_entity=entity,
            queue_manager=queue,
            context=contextvars.copy_context(),
            variable_loader=DUMMY_VARIABLE_LOADER,
            workflow_execution_repository=execution_repository,
            workflow_node_execution_repository=node_repository,
        )

        events = [message.event for message in queue.listen()]
        assert isinstance(events[-1], QueueWorkflowSucceededEvent), events
        assert events[-1].outputs == {"caller": end_user.session_id}
        run = sqlite_session.get(WorkflowRun, entity.workflow_execution_id)
        assert run is not None
        assert run.status == "succeeded"
        assert run.outputs_dict == {"caller": end_user.session_id}
        assert [event.payload for event in recorder.events] == [
            WorkflowRunCompleted(workflow_run_id="worker-run", conversation_id=None, total_tokens=0)
        ]
        assert recorder.persisted_statuses == ["succeeded"]

    @staticmethod
    def test_worker_publishes_a_preparation_failure_to_the_waiting_caller(
        app: Flask, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """The caller blocks on the queue, so a failure before the run starts must reach it."""
        app_model, workflow, end_user = _persist_generator_rows(sqlite_session)
        recorder = _PersistedRunRecorder(sqlite_session_factory)
        entity = WorkflowAppGenerateEntity(
            user_from=UserFrom.END_USER,
            task_id="worker-task",
            app_config=_app_config(app_model, workflow),
            inputs={},
            files=[],
            user_id=end_user.id,
            stream=False,
            invoke_from=InvokeFrom.SERVICE_API,
            workflow_execution_id="worker-run",
            trace_scope=_trace_scope(recorder, app=app_model, end_user=end_user),
        )
        # The workflow disappears after admission and before the worker loads it.
        sqlite_session.delete(workflow)
        sqlite_session.commit()
        queue = WorkflowAppQueueManager(entity.task_id, end_user.id, entity.invoke_from, AppMode.WORKFLOW)
        execution_repository, node_repository = _repositories(sqlite_session_factory, app_model, end_user)

        WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
        )._generate_worker(
            flask_app=app,
            application_generate_entity=entity,
            queue_manager=queue,
            context=contextvars.copy_context(),
            variable_loader=DUMMY_VARIABLE_LOADER,
            workflow_execution_repository=execution_repository,
            workflow_node_execution_repository=node_repository,
        )

        events = [message.event for message in queue.listen()]
        assert isinstance(events[-1], QueueErrorEvent), events
        assert isinstance(events[-1].error, ValueError)
        assert str(events[-1].error) == "Workflow not found"
        assert sqlite_session.get(WorkflowRun, entity.workflow_execution_id) is None
        assert recorder.events == []

    @staticmethod
    def test_ensure_snippet_start_node_in_worker_returns_standard_workflow_without_lookup(
        sqlite_session: Session,
    ) -> None:
        workflow = _workflow_app_generator_workflow()
        sqlite_session.add(workflow)
        sqlite_session.commit()

        result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(session=sqlite_session, workflow=workflow)

        assert result is workflow

    @staticmethod
    def test_ensure_snippet_start_node_in_worker_returns_snippet_workflow_when_snippet_missing(
        sqlite_session: Session,
    ) -> None:
        workflow = _workflow_app_generator_workflow(app_id="snippet-1", tenant_id="tenant-1", kind=WorkflowKind.SNIPPET)
        other_tenant_snippet = CustomizedSnippet(
            id="snippet-1",
            tenant_id="tenant-2",
            name="Other tenant snippet",
            description="",
            type="node",
        )
        sqlite_session.add_all([workflow, other_tenant_snippet])
        sqlite_session.commit()

        result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(session=sqlite_session, workflow=workflow)

        assert result is workflow

    @staticmethod
    def test_ensure_snippet_start_node_in_worker_applies_snippet_start_injection(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        workflow = _workflow_app_generator_workflow(app_id="snippet-1", tenant_id="tenant-1", kind=WorkflowKind.SNIPPET)
        snippet = CustomizedSnippet(
            id="snippet-1",
            tenant_id="tenant-1",
            name="Matching snippet",
            description="",
            type="node",
        )
        sqlite_session.add_all([workflow, snippet])
        sqlite_session.commit()
        ensure_start_node = MagicMock(return_value=workflow)
        monkeypatch.setattr(
            "services.snippet_generate_service.SnippetGenerateService.ensure_start_node_for_worker",
            ensure_start_node,
        )

        result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(session=sqlite_session, workflow=workflow)

        assert result is workflow
        ensure_start_node.assert_called_once_with(workflow, snippet)

    @staticmethod
    def test_generate_includes_parent_trace_context_in_extras(
        monkeypatch: pytest.MonkeyPatch,
        app: Flask,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        generator = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run,
            knowledge_retrieval=make_knowledge_retriever(),
            repository_session_factory=sqlite_session_factory,
            app_config_factory=app_generator_module.WorkflowAppConfigManager.get_app_config,
            file_access_scope_factory=WorkflowAppGenerator._bind_file_access_scope,
            trace_scope_factory=create_trace_scope,
        )
        app_model, workflow, end_user = _persist_generator_rows(sqlite_session)

        trace_scope = _trace_scope(_TraceRecorder(), app=app_model, end_user=end_user)
        recording_scopes = _RecordingTraceScopes(trace_scope)
        generated_response = WorkflowAppBlockingResponse(
            task_id="task-1",
            workflow_run_id="workflow-run-1",
            data=WorkflowAppBlockingResponse.Data(
                id="workflow-run-1",
                workflow_id=workflow.id,
                status=WorkflowExecutionStatus.RUNNING,
                outputs={},
                error=None,
                elapsed_time=0.0,
                total_tokens=0,
                total_steps=0,
                created_at=1,
                finished_at=None,
            ),
        )

        captured_entity: WorkflowAppGenerateEntity | None = None
        captured_workflow_repository: WorkflowExecutionRepository | None = None
        captured_node_repository: WorkflowNodeExecutionRepository | None = None

        def fake_generate(
            *,
            app_model: App,
            workflow: Workflow,
            user: Account | EndUser,
            application_generate_entity: WorkflowAppGenerateEntity,
            invoke_from: InvokeFrom,
            workflow_execution_repository: WorkflowExecutionRepository,
            workflow_node_execution_repository: WorkflowNodeExecutionRepository,
            streaming: bool,
            root_node_id: str | None,
            graph_engine_layers: Sequence[Layer],
            pause_state_config: PauseStateLayerConfig | None,
            restore_file_access: Callable[[], None],
        ) -> WorkflowAppBlockingResponse:
            nonlocal captured_entity, captured_workflow_repository, captured_node_repository
            _ = (
                app_model,
                workflow,
                user,
                invoke_from,
                streaming,
                root_node_id,
                graph_engine_layers,
                pause_state_config,
            )
            restore_file_access()
            captured_entity = application_generate_entity
            captured_workflow_repository = workflow_execution_repository
            captured_node_repository = workflow_node_execution_repository
            return generated_response

        monkeypatch.setattr(generator, "_generate", fake_generate)

        with monkeypatch.context() as trace_bindings:
            trace_bindings.setitem(app.extensions, "trace_scopes", recording_scopes)
            trace_bindings.setitem(app.extensions, "application_tracing_hooks", None)
            bind_tracing(app, scopes=recording_scopes, hooks=None)
            result = generator.generate(
                app_model=app_model,
                workflow=workflow,
                user=end_user,
                execution_identity=WorkflowExecutionIdentity(user_id=end_user.id, user_from=UserFrom.ACCOUNT),
                args={
                    "inputs": {"query": "hello"},
                    "files": [],
                    "external_trace_id": "trace-1",
                    "parent_trace_context": {
                        "parent_workflow_run_id": "outer-workflow-run-1",
                        "parent_node_execution_id": "outer-node-execution-1",
                    },
                    "trace_session_id": "session-1",
                },
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                call_depth=0,
            )

        assert result is generated_response
        assert captured_entity is not None
        application_generate_entity = captured_entity
        extras = application_generate_entity.extras
        assert extras["external_trace_id"] == "trace-1"
        assert extras["parent_trace_context"].model_dump() == {
            "parent_workflow_run_id": "outer-workflow-run-1",
            "parent_node_execution_id": "outer-node-execution-1",
        }
        assert extras["trace_session_id"] == "session-1"
        assert application_generate_entity.trace_scope is trace_scope
        assert recording_scopes.calls == [
            (
                app_model.tenant_id,
                app_model.id,
                app_model.tracing,
                end_user.session_id,
                TraceCorrelation(
                    external_trace_id="trace-1",
                    session_id="session-1",
                    parent_workflow_run_id="outer-workflow-run-1",
                    parent_node_execution_id="outer-node-execution-1",
                ),
            )
        ]
        assert captured_workflow_repository is not None
        assert isinstance(captured_workflow_repository, SQLAlchemyWorkflowExecutionRepository)
        assert captured_workflow_repository._tenant_id == app_model.tenant_id
        assert captured_node_repository is not None
        assert isinstance(captured_node_repository, SQLAlchemyWorkflowNodeExecutionRepository)
        assert captured_node_repository._tenant_id == app_model.tenant_id

    @staticmethod
    def test_resume_delegates_to_generate(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        generator = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
        )
        app, workflow, end_user = _persist_generator_rows(sqlite_session)
        mock_generate = MagicMock(return_value="ok")
        monkeypatch.setattr(generator, "_generate", mock_generate)

        application_generate_entity = _generate_entity(
            app,
            workflow,
            end_user,
            invoke_from=InvokeFrom.DEBUGGER,
            stream=False,
        )
        runtime_state = _runtime_state()
        workflow_execution_repository, workflow_node_execution_repository = _repositories(
            sqlite_session_factory, app, end_user
        )
        pause_config = PauseStateLayerConfig(
            session_factory=sqlite_session_factory,
            state_owner_user_id="owner",
        )

        result = generator.resume(
            app_model=app,
            workflow=workflow,
            user=end_user,
            application_generate_entity=application_generate_entity,
            graph_runtime_state=runtime_state,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            pause_state_config=pause_config,
        )

        assert result == "ok"
        mock_generate.assert_called_once()
        kwargs = mock_generate.call_args.kwargs
        assert kwargs["graph_runtime_state"] is runtime_state
        assert kwargs["pause_state_config"] is pause_config
        assert kwargs["streaming"] is False
        assert kwargs["invoke_from"] == InvokeFrom.DEBUGGER

    @staticmethod
    def test_generate_forwards_pause_configuration_and_state(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        generator = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
        )
        app, workflow, end_user = _persist_generator_rows(sqlite_session)

        queue_manager = MagicMock()
        monkeypatch.setattr(
            "core.app.apps.workflow.app_generator.WorkflowAppQueueManager",
            MagicMock(return_value=queue_manager),
        )

        monkeypatch.setattr(
            "core.app.apps.workflow.app_generator.WorkflowAppGenerateResponseConverter.convert",
            MagicMock(return_value="converted"),
        )
        monkeypatch.setattr(WorkflowAppGenerator, "_handle_response", MagicMock(return_value="response"))

        draft_factory_tenant_ids: list[str] = []
        get_draft_var_saver_factory = WorkflowAppGenerator._get_draft_var_saver_factory

        def get_recording_draft_var_saver_factory(
            invoke_from: InvokeFrom, account: EndUser, *, tenant_id: str
        ) -> DraftVariableSaverFactory:
            draft_factory_tenant_ids.append(tenant_id)
            return get_draft_var_saver_factory(invoke_from, account, tenant_id=tenant_id)

        monkeypatch.setattr(
            WorkflowAppGenerator,
            "_get_draft_var_saver_factory",
            staticmethod(get_recording_draft_var_saver_factory),
        )

        db_session = sqlite_session_factory()
        monkeypatch.setattr(_workflow_app_generator.db, "session", db_session)

        worker_kwargs: dict[str, object] = {}
        layer = Layer()

        class DummyThread:
            def __init__(self, *, target: WorkflowGeneratorWorker, kwargs: dict[str, object]) -> None:
                worker_kwargs["target"] = target
                worker_kwargs["kwargs"] = kwargs

            def start(self) -> None:
                return None

            def join(self, timeout: float | None) -> None:
                worker_kwargs["joined"] = True
                worker_kwargs["join_timeout"] = timeout

            def is_alive(self) -> bool:
                return False

        monkeypatch.setattr("core.app.apps.workflow.app_generator.threading.Thread", DummyThread)

        application_generate_entity = _generate_entity(app, workflow, end_user)
        graph_runtime_state = _runtime_state()
        workflow_execution_repository, workflow_node_execution_repository = _repositories(
            sqlite_session_factory, app, end_user
        )

        flask_app = Flask(__name__)
        with flask_app.app_context():
            result = generator._generate(
                app_model=app,
                workflow=workflow,
                user=end_user,
                application_generate_entity=application_generate_entity,
                invoke_from=InvokeFrom.SERVICE_API,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                streaming=True,
                graph_engine_layers=(layer,),
                graph_runtime_state=graph_runtime_state,
                pause_state_config=PauseStateLayerConfig(
                    session_factory=sqlite_session_factory,
                    state_owner_user_id="owner",
                ),
            )

        assert result == "converted"
        worker_call_kwargs = worker_kwargs["kwargs"]
        assert isinstance(worker_call_kwargs, dict)
        graph_engine_layers = worker_call_kwargs["graph_engine_layers"]
        assert graph_engine_layers == (layer,)
        pause_state_config = worker_call_kwargs["pause_state_config"]
        assert isinstance(pause_state_config, PauseStateLayerConfig)
        assert pause_state_config.state_owner_user_id == "owner"
        assert worker_call_kwargs["graph_runtime_state"] is graph_runtime_state
        assert worker_kwargs["joined"] is True
        assert worker_kwargs["join_timeout"] == 300
        assert draft_factory_tenant_ids == [app.tenant_id]

    @staticmethod
    @pytest.mark.parametrize("resuming", [False, True])
    @pytest.mark.parametrize("invoke_from", [InvokeFrom.WEB_APP, InvokeFrom.SERVICE_API])
    def test_execution_grants_default_files_to_worker_and_response(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        resuming: bool,
        invoke_from: InvokeFrom,
    ) -> None:
        generator = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
        )
        app, workflow, end_user = _persist_generator_rows(sqlite_session)
        default_file, unrelated_file = [
            make_upload_file(
                tenant_id=app.tenant_id,
                key=name,
                name=name,
                extension="gif",
                mime_type="image/gif",
            )
            for name in ("default.gif", "unrelated.gif")
        ]
        variable = VariableEntity.model_validate(
            {
                "type": "file",
                "variable": "file",
                "label": "File",
                "required": True,
                "default": {"transferMethod": "local_file", "uploadedId": default_file.id, "supportFileType": "image"},
            }
        )
        graph = workflow.graph_dict
        graph["nodes"][0]["data"]["variables"] = [variable.model_dump(mode="json")]
        workflow.graph = json.dumps(graph)
        workflow_run = WorkflowRun(
            id="run",
            tenant_id=workflow.tenant_id,
            app_id=app.id,
            workflow_id=workflow.id,
            type=workflow.type,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version=workflow.version,
            graph=workflow.graph,
            inputs="{}",
            status=WorkflowExecutionStatus.RUNNING,
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user.id,
        )
        sqlite_session.add_all([workflow_run, default_file, unrelated_file])
        sqlite_session.commit()
        if resuming:
            graph["nodes"][0]["data"]["variables"][0]["default"]["uploadedId"] = unrelated_file.id
            workflow.graph = json.dumps(graph)
            sqlite_session.commit()
        runtime_state = _runtime_state() if resuming else None
        file_runtime = DifyWorkflowFileRuntime(file_access_controller=DatabaseFileAccessController())
        monkeypatch.setattr(file_runtime, "_secret_key", lambda: b"test-key")

        def assert_default_file_access() -> None:
            assert file_runtime.resolve_upload_file_uri(upload_file_id=default_file.id).startswith(
                f"/files/{default_file.id}/file-preview?"
            )
            with pytest.raises(ValueError, match="not found"):
                file_runtime.resolve_upload_file_uri(upload_file_id=unrelated_file.id)

        queue_manager = MagicMock()
        monkeypatch.setattr(
            "core.app.apps.workflow.app_generator.WorkflowAppQueueManager",
            MagicMock(return_value=queue_manager),
        )

        def handle_response(
            application_generate_entity: WorkflowAppGenerateEntity,
            workflow: Workflow,
            queue_manager: AppQueueManager,
            user: Account | EndUser,
            draft_var_saver_factory: DraftVariableSaverFactory,
            stream: bool = False,
        ) -> str:
            _ = (
                application_generate_entity,
                workflow,
                queue_manager,
                user,
                draft_var_saver_factory,
                stream,
            )
            assert_default_file_access()
            return "raw-response"

        monkeypatch.setattr(generator, "_handle_response", handle_response)
        monkeypatch.setattr(
            "core.app.apps.workflow.app_generator.WorkflowAppGenerateResponseConverter.convert",
            MagicMock(side_effect=lambda response, invoke_from: response),
        )

        db_session = sqlite_session_factory()
        monkeypatch.setattr(_workflow_app_generator.db, "session", db_session)

        runner_instance = MagicMock()
        runner_instance.prepare.return_value = None
        expected_queue_manager = queue_manager
        expected_workflow = workflow

        def runner_ctor(
            *,
            application_generate_entity: WorkflowAppGenerateEntity,
            queue_manager: AppQueueManager,
            knowledge_retrieval: KnowledgeRetriever,
            variable_loader: VariableLoader,
            workflow: Workflow,
            system_user_id: str,
            root_node_id: str | None,
            execution_driver: WorkflowRunDriver | None,
            graph_engine_layers: Sequence[Layer],
            graph_runtime_state: RuntimeState | None,
            response_stream_filter: ResponseStreamFilter | None,
        ) -> MagicMock:
            _ = (
                application_generate_entity,
                knowledge_retrieval,
                variable_loader,
                root_node_id,
                execution_driver,
                graph_engine_layers,
                response_stream_filter,
            )
            assert graph_runtime_state is runtime_state
            assert workflow.id == expected_workflow.id
            assert system_user_id == end_user.session_id
            assert queue_manager is expected_queue_manager
            assert_default_file_access()
            return runner_instance

        monkeypatch.setattr(
            "core.app.apps.workflow.app_generator.WorkflowAppRunner",
            MagicMock(side_effect=runner_ctor),
        )

        worker_lifecycle: dict[str, object] = {}

        class ImmediateThread:
            def __init__(self, target: Callable[..., object], kwargs: dict[str, object]) -> None:
                target(**kwargs)

            def start(self) -> None:
                return None

            def join(self, timeout: float | None) -> None:
                worker_lifecycle["joined"] = True
                worker_lifecycle["join_timeout"] = timeout

            def is_alive(self) -> bool:
                return False

        monkeypatch.setattr("core.app.apps.workflow.app_generator.threading.Thread", ImmediateThread)

        pause_config = PauseStateLayerConfig(
            session_factory=sqlite_session_factory,
            state_owner_user_id="owner",
        )

        application_generate_entity = _generate_entity(app, workflow, end_user, invoke_from=invoke_from)
        application_generate_entity.app_config.variables = [variable]
        workflow_execution_repository, workflow_node_execution_repository = _repositories(
            sqlite_session_factory, app, end_user
        )

        if resuming:
            assert runtime_state is not None
            result = generator.resume(
                app_model=app,
                workflow=workflow,
                user=end_user,
                application_generate_entity=application_generate_entity,
                graph_runtime_state=runtime_state,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                pause_state_config=pause_config,
            )
        else:
            result = generator._generate(
                app_model=app,
                workflow=workflow,
                user=end_user,
                application_generate_entity=application_generate_entity,
                invoke_from=invoke_from,
                graph_runtime_state=runtime_state,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                pause_state_config=pause_config,
            )

        assert result == "raw-response"
        assert worker_lifecycle["joined"] is True
        assert worker_lifecycle["join_timeout"] == 300
        runner_instance.prepare.assert_called_once()


TENANT_ID = "00000000-0000-0000-0000-000000000001"
OTHER_TENANT_ID = "00000000-0000-0000-0000-000000000002"
APP_ID = "00000000-0000-0000-0000-000000000003"
WORKFLOW_ID = "00000000-0000-0000-0000-000000000004"
END_USER_ID = "00000000-0000-0000-0000-000000000005"
CREATOR_ID = "00000000-0000-0000-0000-000000000006"


def _app_generator_extra_trace_scope() -> TraceScope:
    return TraceScope(
        emitter=_TraceRecorder(),
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        user_id="session-id",
        correlation=TraceCorrelation(
            external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


def _record_trace_scope_requests(
    trace_scope: TraceScope,
) -> tuple[list[dict[str, object]], _workflow_app_generator._WorkflowTraceScopeFactory]:
    """Record factory requests and return a typed factory for direct injection."""
    requests: list[dict[str, object]] = []

    def create_trace_scope(
        *,
        tenant_id: str,
        app_id: str | None,
        app_tracing: str | None,
        user_id: str | None,
        extras: Mapping[str, object],
    ) -> TraceScope:
        requests.append(
            {
                "tenant_id": tenant_id,
                "app_id": app_id,
                "app_tracing": app_tracing,
                "user_id": user_id,
                "extras": extras,
            }
        )
        return trace_scope

    return requests, create_trace_scope


def _app() -> App:
    return App(
        id=APP_ID,
        tenant_id=TENANT_ID,
        name="Workflow app",
        description="",
        mode=AppMode.WORKFLOW,
        icon_type=None,
        icon="",
        icon_background=None,
        app_model_config_id=None,
        workflow_id=WORKFLOW_ID,
        enable_site=False,
        enable_api=True,
        max_active_requests=None,
        created_by=CREATOR_ID,
    )


def _persist_app(session: Session) -> App:
    app = _app()
    session.add(app)
    session.commit()
    return app


def _app_generator_extra_workflow(
    *,
    workflow_id: str = WORKFLOW_ID,
    app_id: str = APP_ID,
    tenant_id: str = TENANT_ID,
    kind: WorkflowKind = WorkflowKind.STANDARD,
) -> Workflow:
    workflow = Workflow.new(
        tenant_id=tenant_id,
        app_id=app_id,
        type=WorkflowType.WORKFLOW.value,
        version="1",
        graph=json.dumps({"nodes": [], "edges": []}),
        features="{}",
        created_by=CREATOR_ID,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
        kind=kind.value,
    )
    workflow.id = workflow_id
    return workflow


def _persist_workflow(
    session: Session,
    *,
    workflow_id: str = WORKFLOW_ID,
    app_id: str = APP_ID,
    tenant_id: str = TENANT_ID,
    kind: WorkflowKind = WorkflowKind.STANDARD,
) -> Workflow:
    workflow = _app_generator_extra_workflow(
        workflow_id=workflow_id,
        app_id=app_id,
        tenant_id=tenant_id,
        kind=kind,
    )
    session.add(workflow)
    session.commit()
    return workflow


def _end_user() -> EndUser:
    return EndUser(
        id=END_USER_ID,
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        type=EndUserType.BROWSER,
        name="End user",
        session_id="session-id",
    )


def _persist_end_user(session: Session) -> EndUser:
    end_user = _end_user()
    session.add(end_user)
    session.commit()
    return end_user


def _persist_snippet(
    session: Session,
    *,
    snippet_id: str,
    tenant_id: str = TENANT_ID,
) -> CustomizedSnippet:
    snippet = CustomizedSnippet(
        id=snippet_id,
        tenant_id=tenant_id,
        name="Snippet",
        description=None,
        type="node",
    )
    session.add(snippet)
    session.commit()
    return snippet


class TestAppGeneratorExtraCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def disable_enterprise_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    @staticmethod
    @pytest.fixture
    def sqlite_generator_session(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
        sqlite_session: Session,
    ) -> Session:
        """Expose the shared SQLite engine and real Session through the Flask extension boundary."""
        monkeypatch.setattr(
            _app_generator_extra_app_generator_module,
            "db",
            SimpleNamespace(engine=sqlite_engine, session=sqlite_session),
        )
        return sqlite_session

    @pytest.mark.parametrize("resuming", ["fresh", "new-snapshot", "legacy-snapshot"])
    @pytest.mark.parametrize("is_account", [True, False], ids=["account", "end-user"])
    def test_service_api_preserves_caller_identity_and_file_access(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_generator_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        resuming: str,
        is_account: bool,
    ) -> None:
        app_model, workflow, end_user = _persist_generator_rows(sqlite_generator_session)
        account = make_account(account_id="scheduled-account")
        user = account if is_account else end_user
        expected_user_from = UserFrom.ACCOUNT if is_account and resuming != "legacy-snapshot" else UserFrom.END_USER
        expected_system_user_id = account.id if is_account else end_user.session_id
        entity = _generate_entity(app_model, workflow, end_user, stream=False)
        entity.user_id = user.id
        entity.user_from = expected_user_from
        runtime_state = None
        if resuming != "fresh":
            # New paused runs retain the explicit identity across serialization.
            payload = WorkflowResumptionContext(
                generate_entity=_WorkflowGenerateEntityWrapper(entity=entity),
                serialized_graph_runtime_state="",
            ).model_dump(mode="json")
            if resuming == "legacy-snapshot":
                payload["generate_entity"]["entity"].pop("user_from")
            restored = WorkflowResumptionContext.loads(json.dumps(payload)).get_generate_entity()
            assert isinstance(restored, WorkflowAppGenerateEntity)
            entity = restored
            runtime_state = _runtime_state()
            runtime_state.variable_pool.add(["sys", "user_id"], expected_system_user_id)
        execution_repository, node_repository = _repositories(sqlite_session_factory, app_model, end_user)
        observed: list[tuple[str, UserFrom, str]] = []

        def inspect_execution(
            runner: WorkflowBasedAppRunner,
            _pause_config: PauseStateLayerConfig | None,
            _executions: WorkflowExecutionRepository,
            _nodes: WorkflowNodeExecutionRepository,
        ) -> None:
            prepared = runner.prepare()
            assert prepared is not None
            context = resolve_dify_run_context(prepared.entry.graph_engine.graph.root_node.run_context)
            system_user_id = get_system_text(
                prepared.entry.graph_engine.runtime_state.variable_pool, SystemVariableKey.USER_ID
            )
            assert context.user_from == expected_user_from
            # Old scheduled snapshots retain the Agent upload's EndUser remapping,
            # including its known mismatch with download's original Account id.
            legacy_scheduled = resuming == "legacy-snapshot" and is_account
            owner_id = get_user(context.tenant_id, context.user_id).id if legacy_scheduled else context.user_id
            tool_file = ToolFileManager().create_file_by_raw(
                user_id=owner_id,
                tenant_id=context.tenant_id,
                conversation_id=None,
                file_binary=b"scheduled report",
                mimetype="text/plain",
                filename="report.txt",
            )
            mapping = {"transfer_method": "tool_file", "reference": build_file_reference(record_id=tool_file.id)}
            service = FileRequestService()
            if legacy_scheduled:
                assert owner_id != context.user_id
                with pytest.raises(ValueError, match="not found"):
                    service.request_download(
                        tenant_id=context.tenant_id,
                        user_id=context.user_id,
                        user_from=context.user_from,
                        invoke_from=context.invoke_from,
                        file_mapping=mapping,
                    )
                observed.append((context.user_id, context.user_from, system_user_id or ""))
                return
            result = service.request_download(
                tenant_id=context.tenant_id,
                user_id=context.user_id,
                user_from=context.user_from,
                invoke_from=context.invoke_from,
                file_mapping=mapping,
            )
            assert result.filename == "report.txt"
            assert result.size == len(b"scheduled report")
            assert tool_file.id in result.download_uri
            for tenant_id, user_id, user_from in [
                (context.tenant_id, "another-end-user", UserFrom.END_USER),
                ("another-tenant", context.user_id, context.user_from),
            ]:
                with pytest.raises(ValueError, match="not found"):
                    service.request_download(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        user_from=user_from,
                        invoke_from=InvokeFrom.SERVICE_API,
                        file_mapping=mapping,
                    )

            observed.append((context.user_id, context.user_from, system_user_id or ""))

        generator = WorkflowAppGenerator(
            execution_driver=inspect_execution, knowledge_retrieval=make_knowledge_retriever()
        )
        monkeypatch.setattr(generator, "_handle_response", lambda **kwargs: {})
        monkeypatch.setattr(
            _workflow_app_generator.WorkflowAppGenerateResponseConverter,
            "convert",
            lambda response, invoke_from: response,
        )
        monkeypatch.setattr(generator, "_restore_workflow_run_graph", lambda **kwargs: None)
        monkeypatch.setattr("core.tools.tool_file_manager.storage.save", lambda *args: None)
        monkeypatch.setattr("controllers.inner_api.plugin.wraps.db", _workflow_app_generator.db)
        if resuming == "fresh":
            generator.generate(
                app_model=app_model,
                workflow=workflow,
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=expected_user_from),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                call_depth=0,
            )
        else:
            assert runtime_state is not None
            generator.resume(
                app_model=app_model,
                workflow=workflow,
                user=user,
                application_generate_entity=entity,
                workflow_execution_repository=execution_repository,
                workflow_node_execution_repository=node_repository,
                graph_runtime_state=runtime_state,
            )
        assert observed == [(user.id, expected_user_from, expected_system_user_id)]

    class TestWorkflowAppGeneratorValidation:
        @pytest.mark.usefixtures("sqlite_generator_session")
        @pytest.mark.parametrize("close_early", [False, True])
        def test_generate_stream_restores_file_grants_for_iteration_and_close(
            self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, close_early: bool
        ) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )
            app = _persist_app(sqlite_session)
            workflow = _persist_workflow(sqlite_session)
            user = _persist_end_user(sqlite_session)
            app.enable_site = True
            sqlite_session.commit()
            worker_thread = Mock()
            worker_thread.is_alive.return_value = False
            app_config = WorkflowUIBasedAppConfig(
                tenant_id=app.tenant_id,
                app_id=app.id,
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id=workflow.id,
            )
            application_generate_entity = WorkflowAppGenerateEntity.model_construct(
                user_from=UserFrom.END_USER,
                task_id="task",
                app_config=app_config,
                inputs={},
                files=[],
                user_id=user.id,
                workflow_execution_id="00000000-0000-0000-0000-000000000123",
                stream=True,
                invoke_from=InvokeFrom.WEB_APP,
                extras={},
            )

            file_id = "00000000-0000-0000-0000-000000000811"
            root_run_id = application_generate_entity.workflow_execution_id
            assert root_run_id is not None
            owner = RunFileOwner(
                ParentScope(
                    tenant_id=app.tenant_id,
                    app_id=app.id,
                    root_run_id=root_run_id,
                    parent_run_id=root_run_id,
                    parent_agent_id="agent",
                    principal_kind=PrincipalKind.END_USER,
                    principal_id=user.id,
                    surface=ParentSurface.WORKFLOW,
                    workflow_run_id=root_run_id,
                ),
                "00000000-0000-0000-0000-000000000812",
            )
            closed_with: list[RunFileOwner | None] = []

            def response_stream() -> Generator[dict[str, str]]:
                try:
                    assert workflow_tool_file_owner(file_id) == owner
                    yield {"event": "workflow_finished"}
                finally:
                    closed_with.append(workflow_tool_file_owner(file_id))

            worker_contexts: list[contextvars.Context] = []

            def make_thread(*, kwargs: dict[str, object], **_kwargs: object) -> Mock:
                worker_context = kwargs["context"]
                assert isinstance(worker_context, contextvars.Context)
                worker_contexts.append(worker_context)
                return worker_thread

            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowAppQueueManager",
                lambda **kwargs: SimpleNamespace(**kwargs),
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.current_app",
                SimpleNamespace(_get_current_object=lambda: SimpleNamespace(name="flask")),
            )
            monkeypatch.setattr("core.app.apps.workflow.app_generator.threading.Thread", make_thread)
            monkeypatch.setattr(generator, "_get_draft_var_saver_factory", lambda *args, **kwargs: "draft-factory")
            monkeypatch.setattr(generator, "_handle_response", lambda **kwargs: response_stream())
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowAppGenerateResponseConverter.convert",
                lambda response, invoke_from: response,
            )

            caller_scope = FileAccessScope(OTHER_TENANT_ID, "caller", UserFrom.ACCOUNT, InvokeFrom.DEBUGGER)
            with bind_file_access_scope(caller_scope):
                managed_stream = generator._generate(
                    app_model=app,
                    workflow=workflow,
                    user=user,
                    application_generate_entity=application_generate_entity,
                    invoke_from=InvokeFrom.WEB_APP,
                    workflow_execution_repository=SimpleNamespace(),
                    workflow_node_execution_repository=SimpleNamespace(),
                    streaming=True,
                )

                assert isinstance(managed_stream, Generator)
                assert get_current_file_access_scope() is caller_scope
                worker_thread.start.assert_called_once_with()
                worker_thread.join.assert_not_called()
                worker_contexts[0].run(publish_workflow_tool_file_access, [file_id], owner)
                assert workflow_tool_file_owner(file_id) is None

                assert next(managed_stream) == {"event": "workflow_finished"}
                assert get_current_file_access_scope() is caller_scope
                assert not closed_with
                if close_early:
                    managed_stream.close()
                else:
                    assert list(managed_stream) == []
                assert get_current_file_access_scope() is caller_scope
                assert workflow_tool_file_owner(file_id) is None

            assert closed_with == [owner]
            worker_thread.join.assert_called_once_with(timeout=300)

        def test_ensure_snippet_start_node_returns_original_for_non_snippet_workflow(
            self,
            unbound_session: Session,
        ) -> None:
            workflow = _app_generator_extra_workflow()

            result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(
                session=unbound_session,
                workflow=workflow,
            )

            assert result is workflow

        def test_ensure_snippet_start_node_returns_original_when_snippet_is_from_another_tenant(
            self,
            sqlite_session: Session,
        ) -> None:
            workflow = _persist_workflow(sqlite_session, kind=WorkflowKind.SNIPPET)
            _persist_snippet(sqlite_session, snippet_id=APP_ID, tenant_id=OTHER_TENANT_ID)

            result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(
                session=sqlite_session,
                workflow=workflow,
            )

            assert result is workflow

        def test_ensure_snippet_start_node_delegates_when_snippet_exists(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session: Session,
        ) -> None:
            workflow = _persist_workflow(sqlite_session, kind=WorkflowKind.SNIPPET)
            snippet = _persist_snippet(sqlite_session, snippet_id=APP_ID)
            injected_workflow = _app_generator_extra_workflow(workflow_id="workflow-injected")
            ensure_start_node = Mock(return_value=injected_workflow)
            monkeypatch.setattr(
                "services.snippet_generate_service.SnippetGenerateService.ensure_start_node_for_worker",
                ensure_start_node,
            )

            result = WorkflowAppGenerator._ensure_snippet_start_node_in_worker(
                session=sqlite_session,
                workflow=workflow,
            )

            assert result is injected_workflow
            ensure_start_node.assert_called_once_with(workflow, snippet)

        def test_single_iteration_generate_validates_args(self, sqlite_session: Session) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )

            with pytest.raises(ValueError, match="node_id is required"):
                generator.single_iteration_generate(
                    app_model=_app(),
                    workflow=_app_generator_extra_workflow(),
                    node_id="",
                    user=_end_user(),
                    execution_identity=WorkflowExecutionIdentity(user_id=_end_user().id, user_from=UserFrom.END_USER),
                    args={"inputs": {}},
                    streaming=False,
                    session=sqlite_session,
                )

            with pytest.raises(ValueError, match="inputs is required"):
                generator.single_iteration_generate(
                    app_model=_app(),
                    workflow=_app_generator_extra_workflow(),
                    node_id="node",
                    user=_end_user(),
                    execution_identity=WorkflowExecutionIdentity(user_id=_end_user().id, user_from=UserFrom.END_USER),
                    args={},
                    streaming=False,
                    session=sqlite_session,
                )

        def test_single_loop_generate_validates_args(self, sqlite_session: Session) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )

            with pytest.raises(ValueError, match="node_id is required"):
                generator.single_loop_generate(
                    app_model=_app(),
                    workflow=_app_generator_extra_workflow(),
                    node_id="",
                    user=_end_user(),
                    execution_identity=WorkflowExecutionIdentity(user_id=_end_user().id, user_from=UserFrom.END_USER),
                    args=LoopNodeRunPayload(inputs={}),
                    streaming=False,
                    session=sqlite_session,
                )

            with pytest.raises(ValueError, match="inputs is required"):
                generator.single_loop_generate(
                    app_model=_app(),
                    workflow=_app_generator_extra_workflow(),
                    node_id="node",
                    user=_end_user(),
                    execution_identity=WorkflowExecutionIdentity(user_id=_end_user().id, user_from=UserFrom.END_USER),
                    args=LoopNodeRunPayload(inputs=None),
                    streaming=False,
                    session=sqlite_session,
                )

        @pytest.mark.usefixtures("sqlite_generator_session")
        def test_single_iteration_generate_includes_trace_session_id_in_extras(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session: Session,
        ) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )
            app = _persist_app(sqlite_session)
            workflow = _persist_workflow(sqlite_session)
            user = _persist_end_user(sqlite_session)
            app_config = WorkflowUIBasedAppConfig(
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id=WORKFLOW_ID,
            )
            captured: dict[str, object] = {}
            repository_session_makers: list[sessionmaker[Session]] = []
            draft_sessions: list[Session] = []

            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowAppConfigManager.get_app_config",
                lambda **kwargs: app_config,
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowRepositoryFactory.create_workflow_execution_repository",
                lambda **kwargs: repository_session_makers.append(kwargs["session_factory"]) or SimpleNamespace(),
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
                lambda **kwargs: repository_session_makers.append(kwargs["session_factory"]) or SimpleNamespace(),
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.DraftVarLoader", lambda **kwargs: SimpleNamespace()
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowDraftVariableService",
                lambda session: (
                    draft_sessions.append(session)
                    or SimpleNamespace(prefill_conversation_variable_default_values=lambda *args, **kwargs: None)
                ),
            )
            monkeypatch.setattr(generator, "_generate", lambda **kwargs: captured.update(kwargs) or {"ok": True})

            generator.single_iteration_generate(
                app_model=app,
                workflow=workflow,
                node_id="node-1",
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                args={"inputs": {"foo": "bar"}, "trace_session_id": "session-1"},
                streaming=False,
                session=sqlite_session,
            )

            captured_entity = captured["application_generate_entity"]
            assert isinstance(captured_entity, WorkflowAppGenerateEntity)
            assert captured_entity.extras["trace_session_id"] == "session-1"
            assert len(repository_session_makers) == 2
            assert all(factory.kw["bind"] is sqlite_session.get_bind() for factory in repository_session_makers)
            assert len(draft_sessions) == 1
            assert draft_sessions[0] is sqlite_session

        @pytest.mark.usefixtures("sqlite_generator_session")
        def test_single_loop_generate_includes_trace_session_id_in_extras(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session: Session,
        ) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )
            app = _persist_app(sqlite_session)
            workflow = _persist_workflow(sqlite_session)
            user = _persist_end_user(sqlite_session)
            app_config = WorkflowUIBasedAppConfig(
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id=WORKFLOW_ID,
            )
            captured: dict[str, object] = {}
            repository_session_makers: list[sessionmaker[Session]] = []
            draft_sessions: list[Session] = []

            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowAppConfigManager.get_app_config",
                lambda **kwargs: app_config,
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowRepositoryFactory.create_workflow_execution_repository",
                lambda **kwargs: repository_session_makers.append(kwargs["session_factory"]) or SimpleNamespace(),
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
                lambda **kwargs: repository_session_makers.append(kwargs["session_factory"]) or SimpleNamespace(),
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.DraftVarLoader", lambda **kwargs: SimpleNamespace()
            )
            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowDraftVariableService",
                lambda session: (
                    draft_sessions.append(session)
                    or SimpleNamespace(prefill_conversation_variable_default_values=lambda *args, **kwargs: None)
                ),
            )
            monkeypatch.setattr(generator, "_generate", lambda **kwargs: captured.update(kwargs) or {"ok": True})

            generator.single_loop_generate(
                app_model=app,
                workflow=workflow,
                node_id="node-2",
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                args=LoopNodeRunPayload(inputs={"foo": "bar"}),
                streaming=False,
                session=sqlite_session,
                trace_session_id="session-1",
            )

            captured_entity = captured["application_generate_entity"]
            assert isinstance(captured_entity, WorkflowAppGenerateEntity)
            assert captured_entity.extras["trace_session_id"] == "session-1"
            assert len(repository_session_makers) == 2
            assert all(factory.kw["bind"] is sqlite_session.get_bind() for factory in repository_session_makers)
            assert len(draft_sessions) == 1
            assert draft_sessions[0] is sqlite_session

            with pytest.raises(ValueError, match="inputs is required"):
                generator.single_loop_generate(
                    app_model=_app(),
                    workflow=_app_generator_extra_workflow(),
                    node_id="node",
                    user=_end_user(),
                    execution_identity=WorkflowExecutionIdentity(user_id=_end_user().id, user_from=UserFrom.END_USER),
                    args=LoopNodeRunPayload(inputs=None),
                    streaming=False,
                    session=sqlite_session,
                )

    class TestWorkflowAppGeneratorHandleResponse:
        def test_handle_response_closed_file_raises_stopped(self, monkeypatch: pytest.MonkeyPatch) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )

            app_config = WorkflowUIBasedAppConfig(
                tenant_id="tenant",
                app_id="app",
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id="workflow-id",
            )
            application_generate_entity = WorkflowAppGenerateEntity.model_construct(
                user_from=UserFrom.END_USER,
                task_id="task",
                app_config=app_config,
                inputs={},
                files=[],
                user_id="user",
                stream=False,
                invoke_from=InvokeFrom.WEB_APP,
                extras={},
                trace_scope=None,
                workflow_execution_id="run-id",
                call_depth=0,
            )

            class _Pipeline:
                def __init__(self, **kwargs: object) -> None:
                    _ = kwargs

                def process(self) -> None:
                    raise ValueError("I/O operation on closed file.")

            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.WorkflowAppGenerateTaskPipeline",
                _Pipeline,
            )

            def draft_var_saver_factory(
                app_id: str,
                node_id: str,
                node_type: NodeType,
                node_execution_id: str,
                enclosing_node_id: str | None = None,
            ) -> NoopDraftVariableSaver:
                _ = (app_id, node_id, node_type, node_execution_id, enclosing_node_id)
                return NoopDraftVariableSaver()

            queue_manager = WorkflowAppQueueManager(
                application_generate_entity.task_id,
                application_generate_entity.user_id,
                application_generate_entity.invoke_from,
                AppMode.WORKFLOW,
            )
            with pytest.raises(GenerateTaskStoppedError):
                generator._handle_response(
                    application_generate_entity=application_generate_entity,
                    workflow=_app_generator_extra_workflow(),
                    queue_manager=queue_manager,
                    user=_end_user(),
                    draft_var_saver_factory=draft_var_saver_factory,
                    stream=False,
                )

    class TestWorkflowAppGeneratorGenerate:
        @pytest.fixture
        def generation(
            self, monkeypatch: pytest.MonkeyPatch, sqlite_generator_session: Session
        ) -> tuple[WorkflowAppGenerator, App, Workflow, EndUser, Mock]:
            """Keep input preparation real and stop at the execution boundary."""
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )
            app = _persist_app(sqlite_generator_session)
            workflow = _persist_workflow(sqlite_generator_session)
            user = _persist_end_user(sqlite_generator_session)
            execute = Mock(return_value={"ok": True})
            monkeypatch.setattr(generator, "_generate", execute)
            return generator, app, workflow, user, execute

        def test_generate_marks_agent_evaluation_trace(
            self, generation: tuple[WorkflowAppGenerator, App, Workflow, EndUser, Mock]
        ) -> None:
            generator, app, workflow, user, execute = generation
            workflow.graph = json.dumps(
                {"nodes": [{"id": "start", "data": {"type": "start", "title": "Start", "variables": []}}], "edges": []}
            )

            result = generator.generate(
                app_model=app,
                workflow=workflow,
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                call_depth=0,
                capture_agent_evaluation_trace=True,
            )

            assert result == {"ok": True}
            generated = execute.call_args.kwargs["application_generate_entity"]
            assert isinstance(generated, WorkflowAppGenerateEntity)
            assert generated.extras["capture_agent_evaluation_trace"] is True

        @pytest.mark.parametrize("node_type", ["trigger-webhook", "trigger-schedule", "trigger-plugin"])
        @pytest.mark.parametrize("root_node_id", [None, "selected-trigger"])
        @pytest.mark.parametrize("invoke_from", [InvokeFrom.SERVICE_API, InvokeFrom.DEBUGGER])
        def test_generate_preserves_trigger_inputs(
            self,
            generation: tuple[WorkflowAppGenerator, App, Workflow, EndUser, Mock],
            node_type: str,
            root_node_id: str | None,
            invoke_from: InvokeFrom,
        ) -> None:
            generator, app, workflow, user, execute = generation
            workflow.graph = json.dumps(
                {
                    "nodes": [
                        {"id": "first-trigger", "data": {"type": node_type, "title": "First trigger"}},
                        {"id": "selected-trigger", "data": {"type": node_type, "title": "Selected trigger"}},
                    ],
                    "edges": [],
                }
            )
            inputs = {"event": {"message": "hello", "items": [1, 2]}, "enabled": False}

            result = generator.generate(
                app_model=app,
                workflow=workflow,
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                args={"inputs": inputs},
                invoke_from=invoke_from,
                streaming=False,
                call_depth=0,
                root_node_id=root_node_id,
            )

            assert result == {"ok": True}
            assert execute.call_args.kwargs["application_generate_entity"].inputs == inputs
            assert execute.call_args.kwargs["root_node_id"] == (root_node_id or "first-trigger")

        @pytest.mark.parametrize("root_node_id", [None, "start"])
        def test_generate_prepares_start_inputs(
            self, generation: tuple[WorkflowAppGenerator, App, Workflow, EndUser, Mock], root_node_id: str | None
        ) -> None:
            generator, app, workflow, user, execute = generation
            workflow.graph = json.dumps(
                {
                    "nodes": [
                        {
                            "id": "start",
                            "data": {
                                "type": "start",
                                "title": "Start",
                                "variables": [
                                    {
                                        "variable": "question",
                                        "label": "Question",
                                        "type": "text-input",
                                        "required": True,
                                    },
                                    {"variable": "count", "label": "Count", "type": "number", "default": "3"},
                                ],
                            },
                        }
                    ],
                    "edges": [],
                }
            )

            generator.generate(
                app_model=app,
                workflow=workflow,
                user=user,
                execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                args={"inputs": {"question": "hello", "unknown": "filtered"}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                call_depth=0,
                root_node_id=root_node_id,
            )

            assert execute.call_args.kwargs["application_generate_entity"].inputs == {"question": "hello", "count": 3}
            assert execute.call_args.kwargs["root_node_id"] == "start"

            execute.reset_mock()
            with pytest.raises(ValueError, match="question is required in input form"):
                generator.generate(
                    app_model=app,
                    workflow=workflow,
                    user=user,
                    execution_identity=WorkflowExecutionIdentity(user_id=user.id, user_from=UserFrom.END_USER),
                    args={"inputs": {}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                    call_depth=0,
                    root_node_id=root_node_id,
                )
            execute.assert_not_called()

    class TestWorkflowAppGeneratorResume:
        def test_resume_recreates_trace_scope_when_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
            trace_scope = _app_generator_extra_trace_scope()
            scope_requests, trace_scope_factory = _record_trace_scope_requests(trace_scope)
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run,
                knowledge_retrieval=make_knowledge_retriever(),
                trace_scope_factory=trace_scope_factory,
            )
            app_config = WorkflowUIBasedAppConfig(
                tenant_id="tenant",
                app_id="app",
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id="workflow-id",
            )
            application_generate_entity = WorkflowAppGenerateEntity.model_construct(
                user_from=UserFrom.END_USER,
                task_id="task",
                app_config=app_config,
                inputs={},
                files=[],
                user_id="user",
                stream=False,
                invoke_from=InvokeFrom.WEB_APP,
                extras={"external_trace_id": "trace-1"},
                trace_scope=None,
                workflow_execution_id="run-id",
                call_depth=0,
            )
            captured_entity: WorkflowAppGenerateEntity | None = None

            def _fake_generate(**kwargs: object) -> SimpleNamespace:
                nonlocal captured_entity
                generate_entity = kwargs["application_generate_entity"]
                assert isinstance(generate_entity, WorkflowAppGenerateEntity)
                captured_entity = generate_entity
                return SimpleNamespace(ok=True)

            monkeypatch.setattr(generator, "_generate", _fake_generate)

            result = generator.resume(
                app_model=_app(),
                workflow=_app_generator_extra_workflow(),
                user=_end_user(),
                application_generate_entity=application_generate_entity,
                graph_runtime_state=_runtime_state(),
                workflow_execution_repository=SimpleNamespace(),
                workflow_node_execution_repository=SimpleNamespace(),
            )

            assert isinstance(result, SimpleNamespace)
            assert result.ok is True
            assert captured_entity is not None
            assert captured_entity.trace_scope is trace_scope
            assert scope_requests == [
                {
                    "tenant_id": TENANT_ID,
                    "app_id": APP_ID,
                    "app_tracing": None,
                    "user_id": "session-id",
                    "extras": {"external_trace_id": "trace-1"},
                }
            ]

        def test_resume_preserves_existing_trace_scope(self, monkeypatch: pytest.MonkeyPatch) -> None:
            scope_requests, trace_scope_factory = _record_trace_scope_requests(_app_generator_extra_trace_scope())
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run,
                knowledge_retrieval=make_knowledge_retriever(),
                trace_scope_factory=trace_scope_factory,
            )
            app_config = WorkflowUIBasedAppConfig(
                tenant_id="tenant",
                app_id="app",
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id="workflow-id",
            )
            existing_trace_scope = _app_generator_extra_trace_scope()
            application_generate_entity = WorkflowAppGenerateEntity.model_construct(
                user_from=UserFrom.END_USER,
                task_id="task",
                app_config=app_config,
                inputs={},
                files=[],
                user_id="user",
                stream=False,
                invoke_from=InvokeFrom.WEB_APP,
                extras={},
                trace_scope=existing_trace_scope,
                workflow_execution_id="run-id",
                call_depth=0,
            )
            captured_entity: WorkflowAppGenerateEntity | None = None

            def _fake_generate(**kwargs: object) -> SimpleNamespace:
                nonlocal captured_entity
                generate_entity = kwargs["application_generate_entity"]
                assert isinstance(generate_entity, WorkflowAppGenerateEntity)
                captured_entity = generate_entity
                return SimpleNamespace(ok=True)

            monkeypatch.setattr(generator, "_generate", _fake_generate)

            result = generator.resume(
                app_model=_app(),
                workflow=_app_generator_extra_workflow(),
                user=_end_user(),
                application_generate_entity=application_generate_entity,
                graph_runtime_state=_runtime_state(),
                workflow_execution_repository=SimpleNamespace(),
                workflow_node_execution_repository=SimpleNamespace(),
            )

            assert isinstance(result, SimpleNamespace)
            assert result.ok is True
            assert captured_entity is not None
            assert captured_entity.trace_scope is existing_trace_scope
            assert scope_requests == []

    class TestWorkflowAppGeneratorWorker:
        def test_generate_worker_uses_end_user_session_for_external_invocation(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session: Session,
        ) -> None:
            generator = WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
            )
            _persist_app(sqlite_session)
            _persist_workflow(sqlite_session)
            _persist_end_user(sqlite_session)

            runner_kwargs = {}

            class _Runner:
                def __init__(self, **kwargs: object) -> None:
                    runner_kwargs.update(kwargs)

                def prepare(self) -> None:
                    return None

            monkeypatch.setattr(
                "core.app.apps.workflow.app_generator.preserve_flask_contexts",
                lambda flask_app, context_vars: contextlib.nullcontext(),
            )
            monkeypatch.setattr("core.app.apps.workflow.app_generator.WorkflowAppRunner", _Runner)
            restore_workflow_run_graph = Mock()
            monkeypatch.setattr(generator, "_restore_workflow_run_graph", restore_workflow_run_graph)

            app_config = WorkflowUIBasedAppConfig(
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                app_mode=AppMode.WORKFLOW,
                additional_features=AppAdditionalFeatures(),
                variables=[],
                workflow_id=WORKFLOW_ID,
            )
            application_generate_entity = WorkflowAppGenerateEntity.model_construct(
                user_from=UserFrom.END_USER,
                task_id="task",
                app_config=app_config,
                inputs={},
                files=[],
                user_id=END_USER_ID,
                stream=False,
                invoke_from=InvokeFrom.WEB_APP,
                extras={},
                trace_scope=None,
                workflow_execution_id="run-id",
                call_depth=0,
            )

            generator._generate_worker(
                flask_app=Flask("workflow-worker-test"),
                application_generate_entity=application_generate_entity,
                queue_manager=WorkflowAppQueueManager(
                    task_id=application_generate_entity.task_id,
                    user_id=application_generate_entity.user_id,
                    invoke_from=application_generate_entity.invoke_from,
                    app_mode=AppMode.WORKFLOW,
                ),
                context=contextvars.copy_context(),
                variable_loader=SimpleNamespace(),
                workflow_execution_repository=SimpleNamespace(),
                workflow_node_execution_repository=SimpleNamespace(),
                graph_runtime_state=_runtime_state(),
            )

            assert runner_kwargs["system_user_id"] == "session-id"
            restore_workflow_run_graph.assert_called_once()
            restore_kwargs = restore_workflow_run_graph.call_args.kwargs
            assert isinstance(restore_kwargs["session"], Session)
            assert restore_kwargs["workflow"] is runner_kwargs["workflow"]
            assert restore_kwargs["workflow_run_id"] == "run-id"
            workflow_state = inspect(runner_kwargs["workflow"])
            assert isinstance(workflow_state, InstanceState)
            assert workflow_state.detached is True


def test_resume_path_runs_worker_with_runtime_state(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    generator = _generator()
    app, workflow, end_user = _persist_generator_rows(sqlite_session)
    workflow_run = WorkflowRun(
        id="run",
        tenant_id=workflow.tenant_id,
        app_id=app.id,
        workflow_id=workflow.id,
        type=workflow.type,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version=workflow.version,
        graph=workflow.graph,
        inputs="{}",
        status=WorkflowExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.END_USER,
        created_by=end_user.id,
    )
    sqlite_session.add(workflow_run)
    sqlite_session.commit()
    runtime_state = _runtime_state()

    queue_manager = object()
    monkeypatch.setattr(
        "core.app.apps.workflow.app_generator.WorkflowAppQueueManager",
        lambda **_kwargs: queue_manager,
    )

    monkeypatch.setattr(generator, "_handle_response", lambda **_kwargs: "raw-response")
    monkeypatch.setattr(
        "core.app.apps.workflow.app_generator.WorkflowAppGenerateResponseConverter.convert",
        lambda response, invoke_from: response,
    )

    db_session = sqlite_session_factory()
    monkeypatch.setattr(app_generator_module.db, "session", db_session)

    class RecordingRunner:
        def __init__(self) -> None:
            self.prepare_calls = 0

        def prepare(self) -> None:
            self.prepare_calls += 1

    runner_instance = RecordingRunner()

    def runner_ctor(**kwargs: object) -> RecordingRunner:
        assert kwargs["graph_runtime_state"] is runtime_state
        runner_workflow = kwargs["workflow"]
        assert isinstance(runner_workflow, Workflow)
        assert runner_workflow.id == workflow.id
        assert kwargs["system_user_id"] == end_user.session_id
        assert kwargs["queue_manager"] is queue_manager
        return runner_instance

    monkeypatch.setattr(
        "core.app.apps.workflow.app_generator.WorkflowAppRunner",
        runner_ctor,
    )

    worker_lifecycle: dict[str, object] = {}

    class ImmediateThread:
        def __init__(self, target: Callable[..., object], kwargs: dict[str, object]) -> None:
            target(**kwargs)

        def start(self) -> None:
            return None

        def join(self, timeout: float | None) -> None:
            worker_lifecycle["joined"] = True
            worker_lifecycle["join_timeout"] = timeout

        def is_alive(self) -> bool:
            return False

    pause_config = PauseStateLayerConfig(
        session_factory=sqlite_session_factory,
        state_owner_user_id="owner",
    )

    application_generate_entity = _generate_entity(app, workflow, end_user)
    monkeypatch.setattr("core.app.apps.workflow.app_generator.threading.Thread", ImmediateThread)
    workflow_execution_repository, workflow_node_execution_repository = _repositories(
        sqlite_session_factory, app, end_user
    )

    result = generator.resume(
        app_model=app,
        workflow=workflow,
        user=end_user,
        application_generate_entity=application_generate_entity,
        graph_runtime_state=runtime_state,
        workflow_execution_repository=workflow_execution_repository,
        workflow_node_execution_repository=workflow_node_execution_repository,
        pause_state_config=pause_config,
    )

    assert result == "raw-response"
    assert worker_lifecycle["joined"] is True
    assert worker_lifecycle["join_timeout"] == 300
    assert runner_instance.prepare_calls == 1


def test_workflow_admitted_uploads_are_granted_in_the_fresh_execution_scope(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    app, workflow, end_user = _persist_generator_rows(sqlite_session)
    editor = make_account()
    generator = WorkflowAppGenerator(
        execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever()
    )
    system_upload, start_upload, list_upload, unadmitted = [
        make_upload_file(tenant_id=app.tenant_id, name=name, key=name)
        for name in ("system.txt", "start.txt", "list.txt", "unadmitted.txt")
    ]
    graph = workflow.graph_dict
    graph["nodes"][0]["data"]["variables"] = [
        {
            "type": kind,
            "label": key,
            "variable": key,
            "allowed_file_types": ["document"],
            "allowed_file_extensions": [".txt"],
            "allowed_file_upload_methods": ["local_file"],
        }
        for key, kind in (
            ("start_file", "file"),
            ("start_list", "file-list"),
            ("untrusted_json", "json_object"),
            ("already_wrapped", "file"),
        )
    ]
    workflow.graph = json.dumps(graph)
    sqlite_session.add_all((system_upload, start_upload, list_upload, unadmitted))
    sqlite_session.commit()

    class ExecutionDatabase:
        engine = sqlite_session.get_bind()

    monkeypatch.setattr(_workflow_app_generator, "db", ExecutionDatabase())
    monkeypatch.setattr(
        _workflow_app_generator,
        "create_trace_scope",
        lambda **_kwargs: _trace_scope(_TraceRecorder(), app=app, end_user=end_user),
    )

    expected = frozenset({system_upload.id, start_upload.id, list_upload.id})

    def enter_worker_boundary(
        *,
        application_generate_entity: WorkflowAppGenerateEntity,
        restore_file_access: Callable[[], None],
        **_kwargs: object,
    ) -> dict[str, list[str]]:
        assert isinstance(application_generate_entity.files[0], File)
        assert isinstance(application_generate_entity.inputs["start_file"], File)
        assert isinstance(application_generate_entity.inputs["start_list"][0], File)
        with generator._bind_file_access_scope(tenant_id=app.tenant_id, user=editor, invoke_from=InvokeFrom.DEBUGGER):
            fresh = get_current_file_access_scope()
            assert fresh is not None
            assert not fresh.granted_upload_file_ids
            restore_file_access()
            captured = contextvars.copy_context().run(get_current_file_access_scope)
            assert captured is not None
            assert captured.granted_upload_file_ids == expected
            return {"grants": sorted(captured.granted_upload_file_ids)}

    monkeypatch.setattr(generator, "_generate", enter_worker_boundary)

    def as_upload(file_id: str) -> dict[str, str]:
        return {"transfer_method": "local_file", "type": "document", "upload_file_id": file_id}

    result = generator.generate(
        execution_identity=WorkflowExecutionIdentity(user_id=editor.id, user_from=UserFrom.ACCOUNT),
        app_model=app,
        workflow=workflow,
        user=editor,
        args={
            "files": [as_upload(system_upload.id)],
            "inputs": {
                "start_file": as_upload(start_upload.id),
                "start_list": [as_upload(start_upload.id), as_upload(list_upload.id)],
                "untrusted_json": {"nested": as_upload(unadmitted.id)},
                "already_wrapped": File(
                    type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    reference=build_file_reference(record_id=unadmitted.id),
                ),
            },
        },
        invoke_from=InvokeFrom.DEBUGGER,
        streaming=False,
        call_depth=0,
    )
    assert result == {"grants": sorted(expected)}
