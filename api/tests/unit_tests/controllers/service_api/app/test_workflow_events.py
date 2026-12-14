from __future__ import annotations

import json
import sys
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import unwrap
from types import ModuleType, SimpleNamespace
from typing import override
from unittest.mock import ANY, MagicMock, Mock

import pytest
from flask import Flask
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import services.app_generate_service as ags_module
from controllers.common.errors import NotFoundError
from controllers.service_api.app.error import NotWorkflowAppError
from controllers.service_api.app.workflow_events import WorkflowEventsApi
from core.app.app_config.entities import AppAdditionalFeatures, WorkflowUIBasedAppConfig
from core.app.apps.draft_variable_saver import DraftVariableSaver, NoopDraftVariableSaver
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.entities.queue_entities import QueueWorkflowPausedEvent
from core.app.entities.task_entities import (
    AdvancedChatPausedBlockingResponse,
    HumanInputRequiredResponse,
    StreamEvent,
    WorkflowAppPausedBlockingResponse,
    WorkflowFinishStreamResponse,
    WorkflowPauseStreamResponse,
)
from core.app.layers.pause_state_persist_layer import WorkflowResumptionContext, _WorkflowGenerateEntityWrapper
from core.workflow.human_input_policy import FormDisposition, HumanInputSurface
from core.workflow.nodes.human_input.pause_reason import DifyHITLEventType, HumanInputRequired
from core.workflow.system_variables import build_system_variables
from enums import DeploymentEdition
from enums.human_input import FormInputType, HumanInputFormKind, HumanInputFormStatus, RecipientType
from extensions.application_services.workflow import WorkflowExecutionDependencies
from graphon.entities import WorkflowStartReason
from graphon.enums import NodeType, WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from libs.datetime_utils import to_utc_timestamp
from models.account import Account
from models.enums import CreatorUserRole, EndUserType, MessageStatus, WorkflowRunTriggeredFrom
from models.human_input import HumanInputForm, HumanInputFormRecipient
from models.human_input_entities import FormDefinition, ParagraphInputConfig, UserActionConfig
from models.model import App, AppMode, EndUser
from models.workflow import Workflow, WorkflowRun, WorkflowType
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.api_workflow_node_execution_repository import WorkflowNodeExecutionSnapshot
from repositories.app.generation_repository import AppGenerationRepository
from repositories.entities.workflow_pause import WorkflowPauseEntity
from repositories.tools.provider_repository import ToolProviderRepository
from repositories.workflow.definition_repository import workflow_snapshot
from repositories.workflow.runtime_context_repository import WorkflowRuntimeContextRepository
from services.app.generation.ports import ConversationSnapshot, MessageSnapshot, WorkflowSnapshot
from services.app_generate_service import AppGenerateService
from services.workflow.execution.adapters.response_converter import WorkflowResponseConverter
from services.workflow_event_snapshot_service import _build_paused_snapshot_events
from tests.helpers.unit.config_override import apply_config_overrides
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

"""Dedicated tests for HITL behavior exposed through the Service API."""


class _DummyRateLimit:
    @staticmethod
    def gen_request_key() -> str:
        return "dummy-request-id"

    def __init__(self, client_id: str, max_active_requests: int) -> None:
        self.client_id = client_id
        self.max_active_requests = max_active_requests

    def enter(self, request_id: str | None = None) -> str:
        return request_id or "dummy-request-id"

    def exit(self, request_id: str) -> None:
        return None

    def generate(self, generator: object, request_id: str) -> object:
        return generator


def _hitl_service_api_mock_repo_for_run(
    monkeypatch: pytest.MonkeyPatch, workflow_run: WorkflowRun | None
) -> ModuleType:
    workflow_events_module = sys.modules["controllers.service_api.app.workflow_events"]
    repo = SimpleNamespace(get_workflow_run_by_id_and_tenant_id=lambda **_kwargs: workflow_run)
    monkeypatch.setattr(
        workflow_events_module.WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: repo,
    )
    return workflow_events_module


def _hitl_service_api_app(
    *, app_id: str = "app-1", tenant_id: str = "tenant-1", mode: AppMode = AppMode.WORKFLOW
) -> App:
    return App(
        id=app_id,
        tenant_id=tenant_id,
        name="Service API app",
        description="",
        mode=mode,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


def _hitl_service_api_end_user(
    *, user_id: str = "end-user-1", app_id: str = "app-1", tenant_id: str = "tenant-1"
) -> EndUser:
    return EndUser(
        id=user_id,
        tenant_id=tenant_id,
        app_id=app_id,
        type=EndUserType.SERVICE_API,
        external_user_id="external-user-1",
        name="Service API user",
        session_id="session-1",
    )


def _workflow(*, workflow_id: str = "workflow-id", app_id: str = "app-id", tenant_id: str = "tenant-id") -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        type=WorkflowType.WORKFLOW,
        version="1",
        graph=json.dumps({"nodes": [], "edges": []}),
        _features="{}",
        created_by="owner-id",
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=[],
    )


def _persist_human_input_form(
    sqlite_session: Session,
    *,
    expiration_time: datetime,
) -> HumanInputForm:
    form = HumanInputForm(
        id="form-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        conversation_id=None,
        form_kind=HumanInputFormKind.RUNTIME,
        node_id="node-1",
        form_definition=FormDefinition(
            form_content="content", rendered_content="Rendered", expiration_time=expiration_time, display_in_ui=True
        ).model_dump_json(),
        rendered_content="Rendered",
        status=HumanInputFormStatus.WAITING,
        expiration_time=expiration_time,
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    return form


def _noop_draft_variable_saver_factory(
    app_id: str,
    node_id: str,
    node_type: NodeType,
    node_execution_id: str,
    enclosing_node_id: str | None = None,
) -> DraftVariableSaver:
    """Build a saver that drops draft variables, matching `DraftVariableSaverFactory`.

    The pause-payload tests never persist draft variables, so every call resolves to
    the no-op saver instead of persisting node outputs.
    """
    _ = app_id, node_id, node_type, node_execution_id, enclosing_node_id
    return NoopDraftVariableSaver()


def _advanced_chat_queue_manager() -> MessageBasedAppQueueManager:
    """Return a real queue manager for the advanced chat pause-payload tests."""
    return MessageBasedAppQueueManager(
        task_id="task",
        user_id="user",
        invoke_from=InvokeFrom.WEB_APP,
        conversation_id="conv-id",
        app_mode=AppMode.ADVANCED_CHAT,
        message_id="message-id",
    )


def _workflow_queue_manager() -> WorkflowAppQueueManager:
    """Return a real queue manager for the workflow pause-payload tests."""
    return WorkflowAppQueueManager(
        task_id="task",
        user_id="user",
        invoke_from=InvokeFrom.WEB_APP,
        app_mode=AppMode.WORKFLOW,
    )


def _build_service_api_pause_converter(
    *, workflow_contexts: WorkflowRuntimeContextRepository, tool_providers: ToolProviderRepository
) -> WorkflowResponseConverter:
    application_generate_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.END_USER,
        task_id="task",
        workflow_execution_id="run-id",
        user_id="user",
        stream=True,
        inputs={},
        files=[],
        invoke_from=InvokeFrom.SERVICE_API,
        app_config=WorkflowUIBasedAppConfig(
            app_id="app-id", tenant_id="tenant-id", workflow_id="workflow-id", app_mode=AppMode.WORKFLOW
        ),
    )
    system_variables = build_system_variables(
        user_id="user",
        app_id="app-id",
        workflow_id="workflow-id",
        workflow_execution_id="run-id",
    )
    user = Account(name="Tester", email="tester@example.com")
    user.id = "account-id"
    return WorkflowResponseConverter(
        contexts=workflow_contexts,
        application_generate_entity=application_generate_entity,
        user=user,
        system_variables=system_variables,
        tool_providers=tool_providers,
    )


def _build_advanced_chat_paused_blocking_response() -> AdvancedChatPausedBlockingResponse:
    data = AdvancedChatPausedBlockingResponse.Data(
        id="msg-1",
        mode="chat",
        conversation_id="c1",
        message_id="m1",
        workflow_run_id="run-1",
        answer="partial",
        metadata={"usage": {"total_tokens": 1}},
        created_at=1,
        paused_nodes=["node-1"],
        reasons=[
            {
                "TYPE": DifyHITLEventType.HUMAN_INPUT_REQUIRED.value,
                "form_id": "form-1",
                "expiration_time": 100,
            }
        ],
        status=WorkflowExecutionStatus.PAUSED,
        elapsed_time=0.1,
        total_tokens=0,
        total_steps=0,
    )
    return AdvancedChatPausedBlockingResponse(task_id="t1", data=data)


def _build_workflow_paused_blocking_response() -> WorkflowAppPausedBlockingResponse:
    return WorkflowAppPausedBlockingResponse(
        task_id="t1",
        workflow_run_id="r1",
        data=WorkflowAppPausedBlockingResponse.Data(
            id="r1",
            workflow_id="wf-1",
            status=WorkflowExecutionStatus.PAUSED,
            outputs={},
            error=None,
            elapsed_time=0.5,
            total_tokens=0,
            total_steps=2,
            created_at=1,
            finished_at=None,
            paused_nodes=["node-1"],
            reasons=[{"TYPE": "human_input_required", "form_id": "form-1", "expiration_time": 100}],
        ),
    )


@dataclass
class _ToolProvidersStub:
    def icon(self, *args: object, **kwargs: object) -> str | None:
        return None


@dataclass
class _ToolsServiceStub:
    tool_providers: object


@dataclass
class _AppServicesStub:
    tools: _ToolsServiceStub


@dataclass(frozen=True)
class _FakePauseEntity(WorkflowPauseEntity):
    pause_id: str
    workflow_run_id: str
    paused_at_value: datetime
    pause_reasons: Sequence[HumanInputRequired]

    @property
    @override
    def id(self) -> str:
        return self.pause_id

    @property
    @override
    def workflow_execution_id(self) -> str:
        return self.workflow_run_id

    @override
    def get_state(self) -> bytes:
        raise AssertionError("state is not required for snapshot tests")

    @property
    @override
    def resumed_at(self) -> datetime | None:
        return None

    @property
    @override
    def paused_at(self) -> datetime:
        return self.paused_at_value

    def get_pause_reasons(self) -> Sequence[HumanInputRequired]:
        return self.pause_reasons


def _build_workflow_run(status: WorkflowExecutionStatus) -> WorkflowRun:
    workflow_record = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=ModelWorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="v1",
        graph=None,
        inputs=json.dumps({"input": "value"}),
        status=status,
        outputs=json.dumps({}),
        error=None,
        elapsed_time=0.0,
        total_tokens=0,
        total_steps=0,
        created_by_role=CreatorUserRole.END_USER,
        created_by="user-1",
    )
    workflow_record.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    return workflow_record


def _build_snapshot(status: WorkflowNodeExecutionStatus) -> WorkflowNodeExecutionSnapshot:
    created_at = datetime(2024, 1, 1, tzinfo=UTC)
    finished_at = datetime(2024, 1, 1, 0, 0, 5, tzinfo=UTC)
    return WorkflowNodeExecutionSnapshot(
        execution_id="exec-1",
        node_id="node-1",
        node_type="human-input",
        title="Human Input",
        index=1,
        status=status.value,
        elapsed_time=0.5,
        created_at=created_at,
        finished_at=finished_at,
        iteration_id=None,
        loop_id=None,
    )


def _build_resumption_context(task_id: str) -> WorkflowResumptionContext:
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-1",
        app_id="app-1",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-1",
    )
    generate_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        task_id=task_id,
        app_config=app_config,
        inputs={},
        files=[],
        user_id="user-1",
        stream=True,
        invoke_from=InvokeFrom.EXPLORE,
        call_depth=0,
        workflow_execution_id="run-1",
    )
    runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
    from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.

    # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
    runtime_state.graph_execution.pause(HitlRequired(session_id="form-1", node_id="node-1", node_title="Human Input"))
    runtime_state.set_output("result", "value")
    wrapper = _WorkflowGenerateEntityWrapper(entity=generate_entity)
    return WorkflowResumptionContext(
        generate_entity=wrapper,
        serialized_graph_runtime_state=runtime_state.dumps(),
    )


class TestHitlServiceApi:
    # Service API event-stream continuation
    def test_workflow_events_continue_on_pause_keeps_stream_open(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        workflow_run = _build_workflow_run(WorkflowExecutionStatus.RUNNING)
        workflow_run.created_by = "end-user-1"
        workflow_events_module = _hitl_service_api_mock_repo_for_run(
            monkeypatch,
            workflow_run=workflow_run,
        )
        msg_generator = Mock()
        msg_generator.retrieve_events.return_value = [{"event": "streamed"}]
        monkeypatch.setattr(workflow_events_module, "WorkflowEventStream", msg_generator)

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _hitl_service_api_app()
        end_user = _hitl_service_api_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1&continue_on_pause=true", method="GET"):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"streamed"}\n\n'
        msg_generator.retrieve_events.assert_called_once_with(
            AppMode.WORKFLOW,
            "run-1",
            terminal_events=[],
        )

    def test_workflow_events_snapshot_continue_on_pause_keeps_pause_open(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ) -> None:
        workflow_run = _build_workflow_run(WorkflowExecutionStatus.RUNNING)
        workflow_run.created_by = "end-user-1"
        workflow_events_module = _hitl_service_api_mock_repo_for_run(
            monkeypatch,
            workflow_run=workflow_run,
        )
        msg_generator = Mock()
        snapshot_calls: list[dict[str, object]] = []
        tool_providers = _ToolProvidersStub()
        monkeypatch.setattr(
            workflow_events_module,
            "application_services",
            lambda: _AppServicesStub(tools=_ToolsServiceStub(tool_providers=tool_providers)),
        )

        def snapshot_builder(**kwargs: object) -> list[dict[str, str]]:
            snapshot_calls.append(kwargs)
            return [{"event": "snapshot"}]

        monkeypatch.setattr(workflow_events_module, "WorkflowEventStream", msg_generator)
        monkeypatch.setattr(workflow_events_module, "build_workflow_event_stream", snapshot_builder)

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _hitl_service_api_app()
        end_user = _hitl_service_api_end_user()

        with app.test_request_context(
            "/workflow/run-1/events?user=u1&include_state_snapshot=true&continue_on_pause=true",
            method="GET",
        ):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"snapshot"}\n\n'
        msg_generator.retrieve_events.assert_not_called()
        assert snapshot_calls == [
            {
                "app_mode": AppMode.WORKFLOW,
                "workflow_run": workflow_run,
                "tenant_id": "tenant-1",
                "app_id": "app-1",
                "session_maker": ANY,
                "tool_providers": tool_providers,
                "human_input_surface": HumanInputSurface.SERVICE_API,
                "close_on_pause": False,
            }
        ]
        snapshot_session_maker = snapshot_calls[0]["session_maker"]
        assert isinstance(snapshot_session_maker, sessionmaker)
        assert snapshot_session_maker.kw["bind"] is sqlite_engine

    def test_advanced_chat_blocking_injects_pause_state_config(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ) -> None:
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        monkeypatch.setattr(ags_module, "RateLimit", _DummyRateLimit)

        workflow = _workflow()
        monkeypatch.setattr(AppGenerateService, "_get_workflow", lambda *args, **kwargs: workflow)
        sqlite_session_maker = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        monkeypatch.setattr(ags_module.session_factory, "get_session_maker", lambda: sqlite_session_maker)

        generator_instance = MagicMock()
        generator_instance.generate.return_value = {"result": "advanced-blocking"}
        generator_instance.convert_to_event_stream.side_effect = lambda payload: payload
        generator_kwargs: list[dict[str, object]] = []

        def generator_factory(**kwargs: object) -> MagicMock:
            generator_kwargs.append(kwargs)
            return generator_instance

        monkeypatch.setattr(ags_module, "AdvancedChatAppGenerator", generator_factory)

        app_model = _hitl_service_api_app(app_id="app-id", tenant_id="tenant-id", mode=AppMode.ADVANCED_CHAT)
        user = _hitl_service_api_end_user(user_id="user-id", app_id="app-id", tenant_id="tenant-id")

        with sqlite_session_maker() as session:
            result = AppGenerateService(knowledge_retrieval=make_knowledge_retriever()).generate(
                session=session,
                app_model=app_model,
                user=user,
                args={"workflow_id": None, "query": "hi", "inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
            )

        assert result == {"result": "advanced-blocking"}
        assert len(generator_kwargs) == 1
        assert "execution_driver" in generator_kwargs[0]
        call_kwargs = generator_instance.generate.call_args.kwargs
        assert call_kwargs["streaming"] is False
        assert call_kwargs["pause_state_config"] is not None
        assert call_kwargs["pause_state_config"].session_factory is sqlite_session_maker
        assert call_kwargs["pause_state_config"].state_owner_user_id == "owner-id"

    # Blocking payload contract
    def test_advanced_chat_blocking_pause_payload_contract(self) -> None:
        from services.workflow.execution.adapters.chatflow.generate_response_converter import (
            AdvancedChatAppGenerateResponseConverter,
        )

        response = AdvancedChatAppGenerateResponseConverter.convert_blocking_full_response(
            _build_advanced_chat_paused_blocking_response()
        )

        assert response["event"] == "workflow_paused"
        assert response["workflow_run_id"] == "run-1"
        assert response["answer"] == "partial"
        assert response["data"]["reasons"][0]["TYPE"] == DifyHITLEventType.HUMAN_INPUT_REQUIRED
        assert response["data"]["reasons"][0]["expiration_time"] == 100
        assert "human_input_forms" not in response["data"]

    def test_workflow_blocking_pause_payload_contract(self) -> None:
        from services.workflow.execution.adapters.workflow.generate_response_converter import (
            WorkflowAppGenerateResponseConverter,
        )

        response = WorkflowAppGenerateResponseConverter.convert_blocking_full_response(
            _build_workflow_paused_blocking_response()
        )

        assert response["workflow_run_id"] == "r1"
        assert response["data"]["status"] == WorkflowExecutionStatus.PAUSED
        assert response["data"]["paused_nodes"] == ["node-1"]
        assert response["data"]["reasons"] == [
            {"TYPE": "human_input_required", "form_id": "form-1", "expiration_time": 100}
        ]
        assert "human_input_forms" not in response["data"]

    def test_advanced_chat_blocking_pipeline_pause_payload_contract(
        self,
        app_records: AppGenerationRepository,
        *,
        workflow_contexts: WorkflowRuntimeContextRepository,
        tool_providers: ToolProviderRepository,
    ) -> None:
        from core.app.app_config.entities import AppAdditionalFeatures
        from services.workflow.execution.adapters.chatflow.generate_task_pipeline import (
            AdvancedChatAppGenerateTaskPipeline,
        )

        app_config = WorkflowUIBasedAppConfig(
            tenant_id="tenant",
            app_id="app",
            app_mode=AppMode.ADVANCED_CHAT,
            additional_features=AppAdditionalFeatures(),
            variables=[],
            workflow_id="workflow-id",
        )
        application_generate_entity = AdvancedChatAppGenerateEntity.model_construct(
            task_id="task",
            app_config=app_config,
            inputs={},
            query="hello",
            files=[],
            user_id="user",
            stream=False,
            invoke_from=InvokeFrom.WEB_APP,
            extras={},
            trace_scope=None,
            workflow_run_id="run-id",
        )
        pipeline = AdvancedChatAppGenerateTaskPipeline(
            contexts=workflow_contexts,
            chat_records=app_records,
            application_generate_entity=application_generate_entity,
            workflow=WorkflowSnapshot(id="workflow-id", tenant_id="tenant", features_dict={}),
            queue_manager=_advanced_chat_queue_manager(),
            conversation=ConversationSnapshot(id="conv-id", mode=AppMode.ADVANCED_CHAT),
            message=MessageSnapshot(
                id="message-id",
                query="hello",
                created_at=datetime.now(UTC),
                status=MessageStatus.NORMAL,
                answer="",
            ),
            user=_hitl_service_api_end_user(user_id="user", app_id="app", tenant_id="tenant"),
            stream=False,
            dialogue_count=1,
            draft_var_saver_factory=lambda *args, **kwargs: NoopDraftVariableSaver(),
            tool_providers=tool_providers,
        )
        pipeline._task_state.answer = "partial answer"
        pipeline._workflow_run_id = "run-id"

        def _gen() -> Generator[HumanInputRequiredResponse | WorkflowPauseStreamResponse]:
            yield HumanInputRequiredResponse(
                task_id="task",
                workflow_run_id="run-id",
                data=HumanInputRequiredResponse.Data(
                    form_id="form-1",
                    node_id="node-1",
                    node_title="Approval",
                    form_content="Need approval",
                    inputs=[],
                    actions=[UserActionConfig(id="approve", title="Approve")],
                    display_in_ui=True,
                    form_token="token-1",
                    resolved_default_values={},
                    expiration_time=123,
                ),
            )
            yield WorkflowPauseStreamResponse(
                task_id="task",
                workflow_run_id="run-id",
                data=WorkflowPauseStreamResponse.Data(
                    workflow_run_id="run-id",
                    paused_nodes=["node-1"],
                    outputs={},
                    reasons=[
                        {
                            "TYPE": DifyHITLEventType.HUMAN_INPUT_REQUIRED.value,
                            "form_id": "form-1",
                            "node_id": "node-1",
                            "expiration_time": 123,
                        },
                    ],
                    status="paused",
                    created_at=1,
                    elapsed_time=0.1,
                    total_tokens=0,
                    total_steps=0,
                ),
            )

        response = pipeline._to_blocking_response(_gen())

        assert isinstance(response, AdvancedChatPausedBlockingResponse)
        assert response.data.answer == "partial answer"
        assert response.data.workflow_run_id == "run-id"
        assert response.data.reasons[0]["form_id"] == "form-1"
        assert response.data.reasons[0]["expiration_time"] == 123

    def test_workflow_blocking_pipeline_pause_payload_contract(
        self, *, workflow_runtime: WorkflowExecutionDependencies, tool_providers: ToolProviderRepository
    ) -> None:
        from services.workflow.execution.adapters.workflow.generate_task_pipeline import WorkflowAppGenerateTaskPipeline

        app_config = WorkflowUIBasedAppConfig(
            tenant_id="tenant",
            app_id="app",
            app_mode=AppMode.WORKFLOW,
            additional_features=AppAdditionalFeatures(),
            variables=[],
            workflow_id="workflow-id",
        )
        application_generate_entity = WorkflowAppGenerateEntity.model_construct(
            task_id="task",
            app_config=app_config,
            inputs={},
            files=[],
            user_id="user",
            stream=False,
            invoke_from=InvokeFrom.WEB_APP,
            trace_scope=None,
            user_from=UserFrom.END_USER,
            workflow_execution_id="run-id",
            extras={},
            call_depth=0,
        )
        pipeline = WorkflowAppGenerateTaskPipeline(
            contexts=workflow_runtime.contexts,
            logs=workflow_runtime.logs,
            application_generate_entity=application_generate_entity,
            workflow=workflow_snapshot(_workflow(workflow_id="workflow-id", app_id="app", tenant_id="tenant")),
            queue_manager=_workflow_queue_manager(),
            user=_hitl_service_api_end_user(user_id="user", app_id="app", tenant_id="tenant"),
            stream=False,
            draft_var_saver_factory=lambda *args, **kwargs: NoopDraftVariableSaver(),
            tool_providers=tool_providers,
        )

        def _gen() -> Generator[HumanInputRequiredResponse | WorkflowPauseStreamResponse]:
            yield HumanInputRequiredResponse(
                task_id="task",
                workflow_run_id="run",
                data=HumanInputRequiredResponse.Data(
                    form_id="form-1",
                    node_id="node-1",
                    node_title="Human Input",
                    form_content="content",
                    expiration_time=1,
                ),
            )
            yield WorkflowPauseStreamResponse(
                task_id="task",
                workflow_run_id="run",
                data=WorkflowPauseStreamResponse.Data(
                    workflow_run_id="run",
                    status=WorkflowExecutionStatus.PAUSED,
                    outputs={},
                    paused_nodes=["node-1"],
                    reasons=[{"TYPE": "human_input_required", "form_id": "form-1", "expiration_time": 1}],
                    created_at=1,
                    elapsed_time=0.1,
                    total_tokens=0,
                    total_steps=0,
                ),
            )

        response = pipeline._to_blocking_response(_gen())

        assert isinstance(response, WorkflowAppPausedBlockingResponse)
        assert response.data.status == WorkflowExecutionStatus.PAUSED
        assert response.data.paused_nodes == ["node-1"]
        assert response.data.reasons == [{"TYPE": "human_input_required", "form_id": "form-1", "expiration_time": 1}]

    def test_service_api_pause_event_serializes_hitl_reason(
        self,
        sqlite_session: Session,
        *,
        workflow_contexts: WorkflowRuntimeContextRepository,
        tool_providers: ToolProviderRepository,
    ) -> None:
        converter = _build_service_api_pause_converter(
            workflow_contexts=workflow_contexts,
            tool_providers=tool_providers,
        )
        converter.workflow_start_to_stream_response(
            task_id="task",
            workflow_run_id="run-id",
            workflow_id="workflow-id",
            reason=WorkflowStartReason.INITIAL,
        )

        expiration_time = datetime(2024, 1, 1, tzinfo=UTC)
        form = _persist_human_input_form(sqlite_session, expiration_time=expiration_time)
        form.tenant_id = "tenant-id"
        form.app_id = "app-id"
        form.workflow_run_id = "run-id"
        sqlite_session.add(
            HumanInputFormRecipient(
                form_id=form.id,
                delivery_id="delivery-1",
                recipient_type=RecipientType.STANDALONE_WEB_APP,
                recipient_payload="{}",
                access_token="token",
            )
        )
        sqlite_session.commit()

        reason = HumanInputRequired(
            form_id="form-1",
            form_content="Rendered",
            inputs=[
                ParagraphInputConfig(
                    type=FormInputType.PARAGRAPH,
                    output_variable_name="field",
                    default=None,
                ),
            ],
            actions=[UserActionConfig(id="approve", title="Approve")],
            display_in_ui=True,
            node_id="node-id",
            node_title="Human Step",
            form_token="token",
        )
        queue_event = QueueWorkflowPausedEvent(
            reasons=[reason],
            outputs={"answer": "value"},
            paused_nodes=["node-id"],
        )

        runtime_state = RuntimeState(
            workflow_id="workflow-id",
            variable_pool=VariablePool(),
            start_at=0.0,
            node_run_steps=0,
        )
        responses = converter.workflow_pause_to_stream_response(
            event=queue_event,
            task_id="task",
            graph_runtime_state=runtime_state,
        )

        assert isinstance(responses[-1], WorkflowPauseStreamResponse)
        pause_resp = responses[-1]
        assert pause_resp.workflow_run_id == "run-id"
        assert pause_resp.data.paused_nodes == ["node-id"]
        assert pause_resp.data.outputs == {}
        assert pause_resp.data.reasons[0]["TYPE"] == "human_input_required"
        assert pause_resp.data.reasons[0]["form_id"] == "form-1"
        assert pause_resp.data.reasons[0]["form_token"] == "token"
        assert pause_resp.data.reasons[0]["expiration_time"] == to_utc_timestamp(expiration_time)

        assert isinstance(responses[0], HumanInputRequiredResponse)
        hi_resp = responses[0]
        assert hi_resp.data.form_id == "form-1"
        assert hi_resp.data.node_id == "node-id"
        assert hi_resp.data.node_title == "Human Step"
        assert hi_resp.data.inputs[0].output_variable_name == "field"
        assert hi_resp.data.actions[0].id == "approve"
        assert hi_resp.data.display_in_ui is True
        assert hi_resp.data.form_token == "token"
        assert hi_resp.data.expiration_time == to_utc_timestamp(expiration_time)

    # Snapshot payload contract
    def test_snapshot_events_include_pause_payload_contract(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
        sqlite_session: Session,
    ) -> None:
        workflow_run = _build_workflow_run(WorkflowExecutionStatus.PAUSED)
        snapshot = _build_snapshot(WorkflowNodeExecutionStatus.PAUSED)
        resumption_context = _build_resumption_context("task-ctx")
        expiration_time = datetime(2024, 1, 1, tzinfo=UTC)
        _persist_human_input_form(sqlite_session, expiration_time=expiration_time)
        from models.workflow import WorkflowPauseReason

        sqlite_session.add(
            WorkflowPauseReason.from_entity(
                pause_id="pause-1",
                pause_reason=HumanInputRequired(
                    form_id="form-1", node_id="node-1", node_title="Human Input", form_content="content"
                ),
            )
        )
        sqlite_session.commit()
        monkeypatch.setattr(
            "services.workflow_event_snapshot_service.load_form_dispositions_by_form_id",
            lambda form_ids, session=None, surface=None: {
                "form-1": FormDisposition(form_token="wtok", approval_channels=[])
            },
        )

        sqlite_session_maker = sessionmaker(bind=sqlite_engine, expire_on_commit=False)

        pause_entity = _FakePauseEntity(
            pause_id="pause-1",
            workflow_run_id="run-1",
            paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
            pause_reasons=[
                HumanInputRequired(
                    form_id="form-1",
                    form_content="content",
                    node_id="node-1",
                    node_title="Human Input",
                    form_token="wtok",
                )
            ],
        )

        events = _build_paused_snapshot_events(
            workflow_run=workflow_run,
            node_snapshots=[snapshot],
            task_id="task-ctx",
            message_context=None,
            pause_entity=pause_entity,
            resumption_context=resumption_context,
            session_maker=sqlite_session_maker,
            human_input_surface=HumanInputSurface.SERVICE_API,
            node_executions={},
            tool_providers=_ToolProvidersStub(),
        )

        assert [event["event"] for event in events] == [
            "workflow_started",
            "node_started",
            "node_finished",
            "human_input_required",
            "workflow_paused",
        ]
        assert events[2]["data"]["status"] == WorkflowNodeExecutionStatus.PAUSED.value
        assert events[3]["data"]["form_token"] == "wtok"
        assert events[3]["data"]["expiration_time"] == to_utc_timestamp(expiration_time)
        pause_data = events[-1]["data"]
        assert pause_data["paused_nodes"] == ["node-1"]
        assert pause_data["outputs"] == {"result": "value"}
        assert pause_data["reasons"][0]["TYPE"] == "human_input_required"
        assert pause_data["reasons"][0]["form_token"] == "wtok"
        assert pause_data["reasons"][0]["expiration_time"] == to_utc_timestamp(expiration_time)
        assert pause_data["status"] == WorkflowExecutionStatus.PAUSED.value
        assert pause_data["created_at"] == int(workflow_run.created_at.timestamp())
        assert pause_data["elapsed_time"] == workflow_run.elapsed_time
        assert pause_data["total_tokens"] == workflow_run.total_tokens
        assert pause_data["total_steps"] == workflow_run.total_steps


"""Unit tests for Service API workflow event stream endpoints."""


def _workflow_events_app(*, mode: AppMode = AppMode.WORKFLOW) -> App:
    return App(
        id="app-1",
        tenant_id="tenant-1",
        name="Service API app",
        description="",
        mode=mode,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


def _workflow_events_end_user() -> EndUser:
    return EndUser(
        id="end-user-1",
        tenant_id="tenant-1",
        app_id="app-1",
        type=EndUserType.SERVICE_API,
        external_user_id="external-user-1",
        name="Service API user",
        session_id="session-1",
    )


def _workflow_run(*, created_by_role: CreatorUserRole = CreatorUserRole.END_USER) -> WorkflowRun:
    run = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph=None,
        inputs="{}",
        status=WorkflowExecutionStatus.RUNNING,
        outputs="{}",
        error=None,
        elapsed_time=0,
        total_tokens=0,
        total_steps=0,
        created_by_role=created_by_role,
        created_by="end-user-1" if created_by_role == CreatorUserRole.END_USER else "account-1",
    )
    run.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    return run


def _workflow_events_mock_repo_for_run(monkeypatch: pytest.MonkeyPatch, workflow_run: WorkflowRun | None) -> ModuleType:
    workflow_events_module = sys.modules["controllers.service_api.app.workflow_events"]
    repo = SimpleNamespace(get_workflow_run_by_id_and_tenant_id=lambda **_kwargs: workflow_run)
    monkeypatch.setattr(
        workflow_events_module.WorkflowRepositoryFactory,
        "create_api_workflow_run_repository",
        lambda *_args, **_kwargs: repo,
    )
    return workflow_events_module


class TestWorkflowEventsApi:
    def test_wrong_app_mode(self, app: Flask) -> None:
        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app(mode=AppMode.CHAT)
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            with pytest.raises(NotWorkflowAppError):
                handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

    def test_workflow_run_not_found(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        _workflow_events_mock_repo_for_run(monkeypatch, workflow_run=None)
        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            with pytest.raises(NotFoundError):
                handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

    def test_workflow_run_permission_denied(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        workflow_run = _workflow_run(created_by_role=CreatorUserRole.ACCOUNT)
        _workflow_events_mock_repo_for_run(monkeypatch, workflow_run=workflow_run)
        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            with pytest.raises(NotFoundError):
                handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

    def test_finished_run_returns_sse(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        workflow_run = _workflow_run()
        workflow_run.finished_at = datetime(2099, 1, 1, tzinfo=UTC)
        workflow_events_module = _workflow_events_mock_repo_for_run(monkeypatch, workflow_run=workflow_run)
        monkeypatch.setattr(
            workflow_events_module.WorkflowResponseConverter,
            "workflow_run_result_to_finish_response",
            lambda **_kwargs: SimpleNamespace(
                model_dump=lambda mode="json": {"task_id": "run-1", "status": "succeeded"},
                event=SimpleNamespace(value="workflow_finished"),
            ),
        )

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.mimetype == "text/event-stream"
        body = response.get_data(as_text=True).strip()
        assert body.startswith("data: ")
        payload = json.loads(body[len("data: ") :])
        assert payload["task_id"] == "run-1"
        assert payload["event"] == "workflow_finished"

    def test_running_run_streams_events(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        workflow_run = _workflow_run()
        workflow_events_module = _workflow_events_mock_repo_for_run(monkeypatch, workflow_run=workflow_run)
        msg_generator = Mock()
        msg_generator.retrieve_events.return_value = [{"event": "streamed"}]
        monkeypatch.setattr(workflow_events_module, "WorkflowEventStream", msg_generator)

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"streamed"}\n\n'
        msg_generator.retrieve_events.assert_called_once_with(
            AppMode.WORKFLOW,
            "run-1",
            terminal_events=None,
        )

    def test_running_run_with_snapshot(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        workflow_run = _workflow_run()
        workflow_events_module = _workflow_events_mock_repo_for_run(monkeypatch, workflow_run=workflow_run)
        msg_generator = Mock()
        snapshot_calls: list[dict[str, object]] = []
        tool_providers = _ToolProvidersStub()
        monkeypatch.setattr(
            workflow_events_module,
            "application_services",
            lambda: _AppServicesStub(tools=_ToolsServiceStub(tool_providers=tool_providers)),
        )

        def snapshot_builder(**kwargs: object) -> list[dict[str, str]]:
            snapshot_calls.append(kwargs)
            return [{"event": "snapshot"}]

        monkeypatch.setattr(workflow_events_module, "WorkflowEventStream", msg_generator)
        monkeypatch.setattr(workflow_events_module, "build_workflow_event_stream", snapshot_builder)

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1&include_state_snapshot=true", method="GET"):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"snapshot"}\n\n'
        msg_generator.retrieve_events.assert_not_called()
        assert len(snapshot_calls) == 1

    def test_finished_run_reads_real_record_via_session_factory(
        self, app: Flask, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        workflow_run = _workflow_run()
        workflow_run.status = WorkflowExecutionStatus.SUCCEEDED
        workflow_run.outputs = json.dumps({"answer": "done"})
        workflow_run.elapsed_time = 1.25
        workflow_run.total_tokens = 15
        workflow_run.total_steps = 2
        workflow_run.finished_at = datetime(2026, 1, 2, tzinfo=UTC)

        with sqlite_session_factory.begin() as session:
            session.add(workflow_run)

        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/run-1/events?user=u1", method="GET"):
            response = handler(api, app_model=app_model, end_user=end_user, workflow_run_id="run-1")

        assert response.mimetype == "text/event-stream"
        body = response.get_data(as_text=True).strip()
        assert body.startswith("data: ")
        parsed = WorkflowFinishStreamResponse.model_validate_json(body.removeprefix("data: "))
        assert parsed.event == StreamEvent.WORKFLOW_FINISHED
        assert parsed.workflow_run_id == "run-1"
        assert parsed.data.outputs == {"answer": "done"}

    def test_missing_run_raises_not_found_via_session_factory(self, app: Flask) -> None:
        api = WorkflowEventsApi()
        handler = unwrap(api.get)
        app_model = _workflow_events_app()
        end_user = _workflow_events_end_user()

        with app.test_request_context("/workflow/missing-run/events?user=u1", method="GET"):
            with pytest.raises(NotFoundError):
                handler(api, app_model=app_model, end_user=end_user, workflow_run_id="missing-run")
