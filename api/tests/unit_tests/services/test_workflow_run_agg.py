import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from typing import override
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from dify_agent.protocol import DestroyExecutionBindingRequest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from clients.agent_backend import FakeAgentBackendRunClient, FakeAgentBackendScenario
from core.app.apps.pipeline.pipeline_runner import PipelineRunner
from core.app.apps.workflow.app_config_manager import WorkflowAppConfig
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.apps.workflow.app_runner import WorkflowAppRunner
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueHumanInputFormFilledEvent,
    QueueHumanInputFormTimeoutEvent,
    QueueNodeStartedEvent,
    QueueWorkflowFailedEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowSucceededEvent,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig, WorkflowResumptionContext
from core.app.layers.trigger_post_layer import TriggerPostLayer
from core.app.llm.model_access import ModelRuntimeProfile
from core.helper import encrypter
from core.human_input_v2.shared.values import AccountId
from core.repositories.human_input_repository import HumanInputFormSubmissionRepository
from core.repositories.sqlalchemy_workflow_execution_repository import SQLAlchemyWorkflowExecutionRepository
from core.repositories.sqlalchemy_workflow_node_execution_repository import SQLAlchemyWorkflowNodeExecutionRepository
from core.workflow.nodes.human_input.entities import HumanInputNodeData, ParagraphInputConfig, UserActionConfig
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.engine.layer import Layer
from graphon.engine_events import (
    GraphRunAbortedEvent,
    GraphRunFailedEvent,
    GraphRunPartialSucceededEvent,
    GraphRunPausedEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
)
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
from graphon.enums import WorkflowExecutionStatus
from graphon.nodes.base.node import Node
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.tool.entities import ToolNodeData
from graphon.runtime import RuntimeState
from graphon.variable_loader import DUMMY_VARIABLE_LOADER
from models import Account
from models.account import AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import AgentWorkspace, AgentWorkspaceBinding, WorkflowAgentBindingType
from models.dataset import Document
from models.enums import AppTriggerType, CreatorUserRole, WorkflowRunTriggeredFrom, WorkflowTriggerStatus
from models.human_input import HumanInputForm
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from models.human_input_v2 import HumanInputForm as V2HumanInputForm
from models.model import App, AppMode
from models.tools import WorkflowToolProvider
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowRun,
)
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.human_input_v2.form_repository import Form
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.file_adapters import build_file_service
from services.human_input_v2.submission_service import HumanInputSubmissionService
from services.workflow_pause_service import load_workflow_pause_snapshot
from services.workflow_run_agg import WorkflowRunAgg
from tasks.app_generate.workflow_execute_task import resume_app_execution
from tasks.human_input_im_card_tasks import update_human_input_im_card_task
from tests.helpers.unit.config_override import apply_config_overrides
from tests.unit_tests.core.app.apps.pipeline.test_pipeline_runner import (
    _build_app_generate_entity,
    _build_runner,
    _document,
    _persist_scope,
    _workflow,
)
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.unit_tests.core.workflow.nodes.agent_v2.test_binding_resolver import _agent, _binding, _snapshot
from tests.unit_tests.core.workflow.nodes.agent_v2.test_session_store import _install_backend_client
from tests.unit_tests.core.workflow.nodes.human_input_v2.test_node import form as _v2_form_fixture
from tests.unit_tests.services.agent.test_resource_collection_service import _serve_collection_backend

"""Pipeline tool lifecycle through the real Engine and SQLAlchemy repositories."""


def _pipeline_tool_runner(
    sqlite_engine: Engine, invoke_from: InvokeFrom, source_node_data: dict[str, object]
) -> tuple[PipelineRunner, SQLAlchemyWorkflowExecutionRepository, SQLAlchemyWorkflowNodeExecutionRepository]:
    source_graph = {
        "nodes": [
            {"id": "source-start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
            {"id": "source-node", "data": source_node_data},
            {"id": "source-end", "data": {"type": "end", "title": "End", "outputs": list[object]()}},
        ],
        "edges": [
            {"source": "source-start", "target": "source-node"},
            {"source": "source-node", "target": "source-end", "sourceHandle": "source"},
        ],
    }
    with Session(sqlite_engine, expire_on_commit=False) as session:
        session.add(
            App(
                id="source-app",
                tenant_id="tenant",
                name="Source",
                mode=AppMode.WORKFLOW,
                enable_site=False,
                enable_api=False,
            )
        )
        session.add(
            Workflow(
                id="source-workflow",
                tenant_id="tenant",
                app_id="source-app",
                type=ModelWorkflowType.WORKFLOW,
                version="v1",
                graph=json.dumps(source_graph),
                _features="{}",
                created_by="user",
            )
        )
        provider = WorkflowToolProvider(
            tenant_id="tenant",
            app_id="source-app",
            user_id="user",
            version="v1",
            name="source",
            label="Source",
            description="Source",
            icon="{}",
        )
        session.add(provider)
        session.flush()
        graph = {
            "nodes": [
                {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
                {
                    "id": "tool",
                    "data": {
                        "type": "tool",
                        "title": "Tool",
                        "provider_id": provider.id,
                        "provider_type": "workflow",
                        "provider_name": "source",
                        "tool_name": "source",
                        "tool_label": "Source",
                        "tool_configurations": dict[str, object](),
                        "tool_parameters": dict[str, object](),
                    },
                },
            ],
            "edges": [{"source": "start", "target": "tool"}],
        }
        _, _, workflow = _persist_scope(session, workflow=_workflow(graph=graph), documents=(_document(),))
    entity = _build_app_generate_entity().model_copy(
        update={"invoke_from": invoke_from, "document_id": None if invoke_from == InvokeFrom.DEBUGGER else "doc"}
    )
    runner = _build_runner(entity, sqlite_engine, workflow)
    user = Account(name="User", email="pipeline@example.com")
    user.id = entity.user_id
    runs = SQLAlchemyWorkflowExecutionRepository(
        sqlite_engine,
        "tenant",
        user,
        "pipe",
        WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING
        if invoke_from == InvokeFrom.DEBUGGER
        else WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
    )
    nodes = SQLAlchemyWorkflowNodeExecutionRepository(
        sqlite_engine,
        "tenant",
        user,
        "pipe",
        WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN,
        files=build_file_service(session_factory=sessionmaker(bind=sqlite_engine, expire_on_commit=False)),
    )
    return runner, runs, nodes


class TestPipelineWorkflowToolsCases:
    @staticmethod
    @pytest.mark.parametrize("invoke_from", [InvokeFrom.DEBUGGER, InvokeFrom.PUBLISHED_PIPELINE])
    def test_pipeline_rejects_human_input_tool_before_creating_run_or_form(
        sqlite_engine: Engine, invoke_from: InvokeFrom
    ) -> None:
        human_input = HumanInputNodeData(
            title="Approval", user_actions=[UserActionConfig(id="approve", title="Approve")]
        )
        runner, runs, nodes = _pipeline_tool_runner(sqlite_engine, invoke_from, human_input.model_dump(mode="json"))

        with pytest.raises(ValueError, match="Human Input nodes are not supported"):
            WorkflowRunAgg.run(runner, None, runs, nodes)

        with Session(sqlite_engine) as session:
            assert session.scalar(select(WorkflowRun)) is None
            assert session.scalar(select(WorkflowNodeExecutionModel)) is None
            assert session.scalar(select(HumanInputForm)) is None
            document = session.get(Document, "doc")
            assert document is not None
            if invoke_from == InvokeFrom.PUBLISHED_PIPELINE:
                assert document.indexing_status == "error"
                assert document.error == "Human Input nodes are not supported in this execution context."
            else:
                assert document.indexing_status == "waiting"
                assert document.error is None

    @staticmethod
    @pytest.mark.parametrize(
        ("invoke_from", "scenario", "status"),
        [
            (InvokeFrom.DEBUGGER, FakeAgentBackendScenario.SUCCESS, "succeeded"),
            (InvokeFrom.PUBLISHED_PIPELINE, FakeAgentBackendScenario.FAILED, "failed"),
        ],
    )
    def test_pipeline_retires_nested_agent_workspace_when_run_ends(
        sqlite_engine: Engine,
        monkeypatch: pytest.MonkeyPatch,
        invoke_from: InvokeFrom,
        scenario: FakeAgentBackendScenario,
        status: str,
    ) -> None:
        runner, runs, nodes = _pipeline_tool_runner(
            sqlite_engine,
            invoke_from,
            {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Agent"},
        )
        with Session(sqlite_engine) as session:
            agent = _agent(tenant_id="tenant")
            session.add(agent)
            session.flush()
            snapshot = _snapshot(tenant_id="tenant", agent_id=agent.id)
            session.add(snapshot)
            session.flush()
            session.add(
                _binding(
                    ids={
                        "tenant_id": "tenant",
                        "app_id": "source-app",
                        "workflow_id": "source-workflow",
                        "node_id": "source-node",
                    },
                    agent_id=agent.id,
                    snapshot_id=snapshot.id,
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                )
            )
            session.commit()
        _install_backend_client(monkeypatch)
        monkeypatch.setattr(
            "clients.agent_backend.factory.create_agent_backend_run_client",
            lambda **_kwargs: FakeAgentBackendRunClient(scenario=scenario),
        )
        monkeypatch.setattr(
            "core.app.llm.model_access.resolve_model_runtime_profile", lambda **_kwargs: ModelRuntimeProfile(None, [])
        )
        collections: list[dict[str, object]] = []

        def collect_task(**kwargs: object) -> None:
            collections.append(kwargs)

        monkeypatch.setattr("tasks.collect_agent_resources_task.collect_agent_resources.delay", collect_task)

        WorkflowRunAgg.run(runner, None, runs, nodes)
        list(runner._queue_manager.listen())

        with Session(sqlite_engine) as session:
            run = session.get(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
            assert run is not None
            assert run.status == status
            agent_execution = session.scalars(
                select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.node_id == "source-node")
            ).one()
            assert agent_execution.status == status
            workspace = session.scalars(select(AgentWorkspace)).one()
            binding = session.scalars(select(AgentWorkspaceBinding)).one()
            assert (workspace.app_id, workspace.owner_id, workspace.status) == ("source-app", run.id, "retired")
            assert binding.status == "retired"
            workspace_id, binding_id = workspace.id, binding.id
        assert collections == [
            {
                "tenant_id": "tenant",
                "workspace_ids": [workspace_id],
                "binding_ids": [],
                "home_snapshot_ids": [],
                "purge_agent_ids": [],
            }
        ]
        with _serve_collection_backend(sessionmaker(bind=sqlite_engine)) as (collector, backend):
            collector.collect_retired_workspace(tenant_id="tenant", workspace_id=workspace_id)
        assert backend.bindings == [
            DestroyExecutionBindingRequest(
                binding_ref="backend-binding-1", workspace_ref="workspace-1-ref", destroy_workspace=True
            )
        ]
        with Session(sqlite_engine) as session:
            assert session.get(AgentWorkspace, workspace_id) is None
            assert session.get(AgentWorkspaceBinding, binding_id) is None


"""Workflow orchestration against real Engine, SQLAlchemy, and filesystem storage."""


def make_workflow_runner(
    sqlite_engine: Engine, *, human_input: bool = False
) -> tuple[WorkflowAppRunner, SQLAlchemyWorkflowExecutionRepository, SQLAlchemyWorkflowNodeExecutionRepository]:
    """Build the same runner/repositories/queue used by a workflow worker."""
    tenant_id, app_id, workflow_id, user_id, run_id = (str(uuid4()) for _ in range(5))
    graph: dict[str, list[dict[str, object]]] = {
        "nodes": [{"id": "start", "data": {"type": "start", **StartNodeData(title="Start").model_dump(mode="json")}}],
        "edges": [],
    }
    if human_input:
        data = HumanInputNodeData(
            title="Approval",
            form_content="Decision: {{#$output.answer#}}",
            inputs=[ParagraphInputConfig(output_variable_name="answer")],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        )
        graph["nodes"].append({"id": "approval", "data": {"type": "human-input", **data.model_dump(mode="json")}})
        graph["edges"].append({"id": "start-approval", "source": "start", "target": "approval"})
        graph["nodes"].append(
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "answer", "value_selector": ["approval", "answer"]},
                    ],
                },
            }
        )
        graph["edges"].append({"id": "approval-end", "source": "approval", "target": "end", "sourceHandle": "approve"})
    workflow = Workflow(
        id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        type=ModelWorkflowType.WORKFLOW,
        version="draft",
        graph=json.dumps(graph),
        _features="{}",
        created_by=user_id,
    )
    entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        task_id=str(uuid4()),
        app_config=WorkflowAppConfig(
            tenant_id=tenant_id, app_id=app_id, workflow_id=workflow_id, app_mode=AppMode.WORKFLOW
        ),
        inputs={},
        files=[],
        user_id=user_id,
        stream=True,
        invoke_from=InvokeFrom.DEBUGGER,
        workflow_execution_id=run_id,
    )
    user = Account(name="Workflow Tester", email=f"{user_id}@example.com")
    user.id = user_id
    queue = WorkflowAppQueueManager(entity.task_id, user_id, entity.invoke_from, AppMode.WORKFLOW)
    workflow_repository = SQLAlchemyWorkflowExecutionRepository(
        sqlite_engine,
        tenant_id=tenant_id,
        user=user,
        app_id=app_id,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
    )
    node_repository = SQLAlchemyWorkflowNodeExecutionRepository(
        sqlite_engine,
        tenant_id=tenant_id,
        user=user,
        app_id=app_id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        files=build_file_service(session_factory=sessionmaker(bind=sqlite_engine, expire_on_commit=False)),
    )
    runner = WorkflowAppRunner(
        application_generate_entity=entity,
        queue_manager=queue,
        knowledge_retrieval=make_knowledge_retriever(),
        variable_loader=DUMMY_VARIABLE_LOADER,
        workflow=workflow,
        system_user_id=user_id,
        execution_driver=WorkflowRunAgg.run,
    )
    return runner, workflow_repository, node_repository


def _successor_runner(
    original: WorkflowAppRunner,
    entity: WorkflowAppGenerateEntity,
    checkpoint: WorkflowResumptionContext | None = None,
) -> WorkflowAppRunner:
    """Run ``entity`` on the original workflow with a new queue, from ``checkpoint`` when there is one."""
    return WorkflowAppRunner(
        application_generate_entity=entity,
        queue_manager=WorkflowAppQueueManager(entity.task_id, entity.user_id, entity.invoke_from, AppMode.WORKFLOW),
        knowledge_retrieval=make_knowledge_retriever(),
        variable_loader=DUMMY_VARIABLE_LOADER,
        workflow=original._workflow,
        system_user_id=entity.user_id,
        graph_runtime_state=RuntimeState.from_snapshot(checkpoint.serialized_graph_runtime_state)
        if checkpoint
        else None,
        response_stream_filter=checkpoint.get_response_stream_filter() if checkpoint else None,
        execution_driver=WorkflowRunAgg.run,
    )


def _entity_for_new_task(checkpoint: WorkflowResumptionContext) -> WorkflowAppGenerateEntity:
    entity = checkpoint.get_generate_entity().model_copy(update={"task_id": str(uuid4())})
    assert isinstance(entity, WorkflowAppGenerateEntity)
    return entity


def _load_checkpoint(session: Session, entity: WorkflowAppGenerateEntity) -> WorkflowResumptionContext:
    pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == entity.workflow_execution_id))
    assert pause is not None
    return WorkflowResumptionContext.loads(storage.load(pause.state_object_key).decode())


def _submit_legacy_form(form_id: str, answer: str) -> None:
    HumanInputFormSubmissionRepository().mark_submitted(
        form_id=form_id,
        recipient_id=None,
        selected_action_id="approve",
        form_data={"answer": answer},
        submission_user_id=None,
        submission_end_user_id=None,
    )


class TestWorkflowRunAggCases:
    @staticmethod
    def test_driver_publishes_persisted_start_index_and_success(sqlite_engine: Engine) -> None:
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine)
        WorkflowRunAgg.run(runner, None, workflow_repository, node_repository)
        events = [message.event for message in runner._queue_manager.listen()]
        starts = [event for event in events if isinstance(event, QueueNodeStartedEvent)]
        assert len(starts) == 1
        assert isinstance(events[-1], QueueWorkflowSucceededEvent)
        with Session(sqlite_engine) as session:
            execution = session.scalar(select(WorkflowNodeExecutionModel))
            assert execution is not None
            assert execution.index == starts[0].node_run_index == 1
            run = session.get(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
            assert run is not None
            assert run.status == "succeeded"

    @staticmethod
    def test_invalid_saved_tool_snapshot_is_rejected(sqlite_engine: Engine) -> None:
        from pydantic import ValidationError

        snapshots: tuple[dict[str, object] | None, ...] = (None, {}, {"tools": []})
        for snapshot in snapshots:
            runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine)
            runner.application_generate_entity.extras["workflow_tool_snapshot"] = snapshot
            with pytest.raises(ValidationError):
                WorkflowRunAgg.run(runner, None, workflow_repository, node_repository)
        with Session(sqlite_engine) as session:
            assert session.scalar(select(WorkflowRun)) is None

    @staticmethod
    @pytest.fixture
    def _local_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
        from core.app.apps import workflow_app_runner

        monkeypatch.setattr(
            workflow_app_runner.dispatch_human_input_form_delivery_task, "apply_async", lambda **_kwargs: None
        )

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_pause_publication_persists_summary_and_optional_snapshot(
        sqlite_engine: Engine, caplog: pytest.LogCaptureFixture
    ) -> None:
        for persist_snapshot in (False, True):
            caplog.clear()
            runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
            config = (
                PauseStateLayerConfig(sqlite_engine, runner.application_generate_entity.user_id)
                if persist_snapshot
                else None
            )
            WorkflowRunAgg.run(runner, config, workflow_repository, node_repository)
            assert "Failed to enqueue human input email task" not in caplog.text
            events = [message.event for message in runner._queue_manager.listen()]
            assert isinstance(events[-1], QueueWorkflowPausedEvent), events
            with Session(sqlite_engine) as session:
                run = session.get(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
                assert run is not None
                pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run.id))
                assert run.status == "paused"
                assert run.finished_at is None
                assert run.total_steps == 2
                if not persist_snapshot:
                    assert pause is None
                    continue
                assert pause is not None
                snapshot = WorkflowResumptionContext.loads(storage.load(pause.state_object_key).decode())
                restored = RuntimeState.from_snapshot(snapshot.serialized_graph_runtime_state)
                assert restored.graph_execution.paused
                assert snapshot.get_response_stream_filter().dumps() == snapshot.serialized_response_stream_filter_state
                assert snapshot.get_generate_entity().model_dump(
                    mode="json"
                ) == runner.application_generate_entity.model_dump(mode="json")

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_trigger_projection_failure_preserves_committed_pause(
        sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        layer = TriggerPostLayer(datetime.now(UTC), "trigger")

        def fail_publication(*, require_ownership: bool = True) -> None:
            del require_ownership
            raise RuntimeError("trigger store unavailable")

        monkeypatch.setattr(layer, "publish_pending_terminal", fail_publication)
        monkeypatch.setattr(runner, "_graph_engine_layers", (layer,))
        config = PauseStateLayerConfig(sqlite_engine, runner.application_generate_entity.user_id)

        WorkflowRunAgg.run(runner, config, workflow_repository, node_repository)

        events = [message.event for message in runner._queue_manager.listen()]
        assert isinstance(events[-1], QueueWorkflowPausedEvent)
        with Session(sqlite_engine) as session:
            run = session.get_one(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
            assert run.status == WorkflowExecutionStatus.PAUSED
            pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run.id))
            assert pause is not None
            assert storage.load(pause.state_object_key)

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_pause_database_failure_publishes_failure_instead_of_resume_ready(
        sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_pause(*_args: object, **_kwargs: object) -> None:
            raise RuntimeError("pause-write-failed")

        monkeypatch.setattr(
            "repositories.sqlalchemy_api_workflow_run_repository.DifyAPISQLAlchemyWorkflowRunRepository.create_workflow_pause",
            fail_pause,
        )
        retirements: list[dict[str, object]] = []
        collections: list[dict[str, object]] = []

        def retire(_store: object, **kwargs: object) -> list[str]:
            retirements.append(kwargs)
            return ["workspace-1"]

        monkeypatch.setattr(
            "core.workflow.nodes.agent_v2.workspace_retirement_layer.WorkflowAgentWorkspaceStore.retire_workflow_run",
            retire,
        )
        monkeypatch.setattr(
            "core.workflow.nodes.agent_v2.workspace_retirement_layer.enqueue_agent_resource_collection",
            lambda **kwargs: collections.append(kwargs),
        )
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        trigger_log = WorkflowTriggerLog(
            tenant_id=runner.application_generate_entity.app_config.tenant_id,
            app_id=runner.application_generate_entity.app_config.app_id,
            workflow_id=runner._workflow.id,
            workflow_run_id=None,
            root_node_id=None,
            trigger_metadata="{}",
            trigger_type=AppTriggerType.TRIGGER_SCHEDULE,
            trigger_data="{}",
            inputs="{}",
            outputs=None,
            status=WorkflowTriggerStatus.RUNNING,
            error=None,
            queue_name="workflow",
            celery_task_id=None,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=runner.application_generate_entity.user_id,
            elapsed_time=5.0,
        )
        with Session(sqlite_engine, expire_on_commit=False) as session:
            session.add(trigger_log)
            session.commit()
        start_time = datetime.now(UTC) - timedelta(seconds=10)
        runner._graph_engine_layers = (TriggerPostLayer(start_time, trigger_log.id),)
        WorkflowRunAgg.run(
            runner,
            PauseStateLayerConfig(sqlite_engine, runner.application_generate_entity.user_id),
            workflow_repository,
            node_repository,
        )
        events = [message.event for message in runner._queue_manager.listen()]
        assert isinstance(events[-1], QueueWorkflowFailedEvent), events
        assert "pause-write-failed" in events[-1].error
        assert not any(isinstance(event, QueueWorkflowPausedEvent) for event in events)
        assert retirements == [
            {
                "tenant_id": runner.application_generate_entity.app_config.tenant_id,
                "app_id": runner.application_generate_entity.app_config.app_id,
                "workflow_run_id": runner.application_generate_entity.workflow_execution_id,
            }
        ]
        assert collections == [
            {
                "tenant_id": runner.application_generate_entity.app_config.tenant_id,
                "workspace_ids": ["workspace-1"],
            }
        ]
        with Session(sqlite_engine) as session:
            persisted_trigger = session.get(WorkflowTriggerLog, trigger_log.id)
            assert persisted_trigger is not None
            assert persisted_trigger.status == WorkflowTriggerStatus.FAILED
            assert persisted_trigger.finished_at is not None
            assert persisted_trigger.elapsed_time == pytest.approx(
                5.0 + (persisted_trigger.finished_at.replace(tzinfo=UTC) - start_time).total_seconds()
            )
            run = session.get(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
            assert run is not None
            assert run.status == "failed"
            assert session.scalar(select(WorkflowPause)) is None

    @staticmethod
    def test_late_form_submission_is_refreshed_before_the_real_queue_closes(sqlite_session: Session) -> None:
        from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
        from core.workflow.nodes.human_input.enums import HumanInputFormStatus
        from graphon.engine_events import NodeRunStartedEvent
        from tests.unit_tests.core.app.apps.test_workflow_app_runner import (
            _make_paused_workflow,
            _resume_events,
            _save_form,
        )

        first = _save_form(sqlite_session, status=HumanInputFormStatus.SUBMITTED)
        late = _save_form(sqlite_session, status=HumanInputFormStatus.WAITING)
        queue = WorkflowAppQueueManager("form-refresh-task", "user", InvokeFrom.DEBUGGER, AppMode.WORKFLOW)
        runner = WorkflowBasedAppRunner(
            queue_manager=queue,
            knowledge_retrieval=make_knowledge_retriever(),
            app_id="app",
        )
        entry = _make_paused_workflow(runner, [first, late])
        late_submitted = False
        for event in _resume_events(runner, entry):
            runner.handle_event(entry, event)
            if not late_submitted and isinstance(event, NodeRunStartedEvent):
                late_submitted = True
                _submit_legacy_form(late.id, "late answer")
        events = [message.event for message in queue.listen()]
        completions = [event for event in events if isinstance(event, QueueHumanInputFormFilledEvent)]
        assert [event.form_id for event in completions] == [first.id, late.id]
        assert completions[-1].rendered_content == "Decision: late answer"
        assert isinstance(events[-1], QueueWorkflowSucceededEvent)

    @staticmethod
    @pytest.mark.parametrize("fault_phase", ["before_completion", "after_completion", "none"])
    def test_form_refresh_does_not_replace_committed_workflow_result(sqlite_session: Session, fault_phase: str) -> None:
        from sqlalchemy import event
        from sqlalchemy.exc import OperationalError

        from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
        from core.workflow.nodes.human_input.enums import HumanInputFormStatus
        from tests.unit_tests.core.app.apps.test_workflow_app_runner import (
            _make_paused_workflow,
            _resume_events,
            _save_form,
        )

        # A resumed workflow can recheck a still-pending form after the engine
        # has committed the terminal result. Fail that query, not the engine.
        waiting = _save_form(sqlite_session, status=HumanInputFormStatus.WAITING)
        queue = WorkflowAppQueueManager("task", "user", InvokeFrom.DEBUGGER, AppMode.WORKFLOW)
        runner = WorkflowBasedAppRunner(
            queue_manager=queue, knowledge_retrieval=make_knowledge_retriever(), app_id="app"
        )
        entry = _make_paused_workflow(runner, [waiting])
        bind = sqlite_session.get_bind()
        assert isinstance(bind, Engine)
        failed_reads: list[str] = []

        def fail_completion_read(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            if "human_input_forms.id IN (" not in statement or failed_reads:
                return
            with Session(bind) as reader:
                stored = reader.get(WorkflowRun, "run-1")
                assert stored is not None
                phase = (
                    "after_completion" if stored.status == WorkflowExecutionStatus.SUCCEEDED else "before_completion"
                )
                if fault_phase == phase:
                    failed_reads.append(str(stored.status))
                    raise OperationalError(statement, None, OSError("form read temporarily unavailable"))

        event.listen(bind, "before_cursor_execute", fail_completion_read)
        try:
            for engine_event in _resume_events(runner, entry):
                runner.handle_event(entry, engine_event)
        finally:
            event.remove(bind, "before_cursor_execute", fail_completion_read)

        events = [message.event for message in queue.listen()]
        terminals = [
            type(item).__name__
            for item in events
            if isinstance(item, QueueWorkflowSucceededEvent | QueueWorkflowFailedEvent)
        ]
        with Session(bind) as reader:
            stored = reader.get(WorkflowRun, "run-1")
            assert stored is not None
            assert stored.finished_at is not None
            trace = (failed_reads, terminals, str(stored.status))
        if fault_phase == "before_completion":
            assert trace == (["running"], ["QueueWorkflowFailedEvent"], "failed")
        elif fault_phase == "after_completion":
            assert trace == (["succeeded"], ["QueueWorkflowSucceededEvent"], "succeeded"), trace
        else:
            assert trace == ([], ["QueueWorkflowSucceededEvent"], "succeeded")

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_form_refresh_read_failure_preserves_abort_after_durable_resume(
        sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from sqlalchemy import event
        from sqlalchemy.exc import OperationalError

        from core.app.entities.queue_entities import QueueStopEvent

        original, runs, nodes = make_workflow_runner(sqlite_engine, human_input=True)
        entity = original.application_generate_entity
        config = PauseStateLayerConfig(sqlite_engine, entity.user_id)
        WorkflowRunAgg.run(original, config, runs, nodes)
        assert isinstance(list(original._queue_manager.listen())[-1].event, QueueWorkflowPausedEvent)
        with Session(sqlite_engine) as reader:
            pause = reader.scalar(
                select(WorkflowPause).where(WorkflowPause.workflow_run_id == entity.workflow_execution_id)
            )
            assert pause is not None
            snapshot = WorkflowResumptionContext.loads(storage.load(pause.state_object_key).decode())

        entity = entity.model_copy(update={"task_id": str(uuid4())})
        queue = WorkflowAppQueueManager(entity.task_id, entity.user_id, entity.invoke_from, AppMode.WORKFLOW)
        resumed = WorkflowAppRunner(
            application_generate_entity=entity,
            queue_manager=queue,
            knowledge_retrieval=make_knowledge_retriever(),
            variable_loader=DUMMY_VARIABLE_LOADER,
            workflow=original._workflow,
            system_user_id=entity.user_id,
            graph_runtime_state=RuntimeState.from_snapshot(snapshot.serialized_graph_runtime_state),
            response_stream_filter=snapshot.get_response_stream_filter(),
            execution_driver=WorkflowRunAgg.run,
        )
        # Use Dify's real warm-shutdown command channel to abort the restored engine.
        monkeypatch.setattr("core.app.apps.workflow.app_runner.celery_warm_shutdown_started", lambda: True)
        aborted_snapshots: list[tuple[datetime, str | None]] = []

        def fail_after_abort(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            if "human_input_forms.id IN (" not in statement or aborted_snapshots:
                return
            with Session(sqlite_engine) as reader:
                stored = reader.get(WorkflowRun, entity.workflow_execution_id)
                if stored is not None and stored.status == WorkflowExecutionStatus.STOPPED:
                    assert stored.finished_at is not None
                    aborted_snapshots.append((stored.finished_at, stored.error))
                    raise OperationalError(statement, None, OSError("form read temporarily unavailable"))

        event.listen(sqlite_engine, "before_cursor_execute", fail_after_abort)
        try:
            WorkflowRunAgg.run(resumed, config, runs, nodes)
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", fail_after_abort)

        terminals = [
            message.event
            for message in queue.listen()
            if isinstance(message.event, QueueStopEvent | QueueWorkflowFailedEvent | QueueWorkflowPausedEvent)
        ]
        assert len(aborted_snapshots) == 1
        assert len(terminals) == 1, terminals
        assert isinstance(terminals[0], QueueStopEvent), terminals
        finished_at, error = aborted_snapshots[0]
        assert terminals[0].reason == error
        with Session(sqlite_engine) as reader:
            stored = reader.get(WorkflowRun, entity.workflow_execution_id)
            assert stored is not None
            assert (stored.status, stored.finished_at, stored.error) == (
                WorkflowExecutionStatus.STOPPED,
                finished_at,
                error,
            )

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_durable_pause_resumes_with_one_form_completion_and_continuing_indexes(sqlite_engine: Engine) -> None:
        """Submitting the saved form finishes the original run from its selected entry."""
        from core.app.entities.queue_entities import QueueWorkflowStartedEvent

        for entry_node_id, legacy_pause in (("start", False), ("schedule", False), ("schedule", True)):
            original, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
            run_id = original.application_generate_entity.workflow_execution_id
            if entry_node_id == "schedule":
                graph = original._workflow.graph_dict
                graph["nodes"][:1] = [
                    {"id": "webhook", "data": {"type": "trigger-webhook", "title": "Webhook"}},
                    {"id": "schedule", "data": {"type": "trigger-schedule", "title": "Schedule"}},
                ]
                graph["edges"][:1] = [
                    {"source": "webhook", "target": "approval"},
                    {"source": "schedule", "target": "approval"},
                ]
                original._workflow.graph = json.dumps(graph)
                original._root_node_id = entry_node_id
            config = PauseStateLayerConfig(sqlite_engine, original.application_generate_entity.user_id)
            WorkflowRunAgg.run(original, config, workflow_repository, node_repository)
            before = [message.event for message in original._queue_manager.listen()]
            assert isinstance(before[-1], QueueWorkflowPausedEvent)
            with Session(sqlite_engine) as session:
                pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run_id))
                form = session.scalar(select(HumanInputForm).where(HumanInputForm.workflow_run_id == run_id))
                assert pause is not None
                assert form is not None
                form_id = form.id
                saved = json.loads(storage.load(pause.state_object_key))
            assert saved["generate_entity"]["entity"]["root_node_id"] == entry_node_id
            if legacy_pause:
                del saved["generate_entity"]["entity"]["root_node_id"]
            snapshot = WorkflowResumptionContext.loads(json.dumps(saved))
            _submit_legacy_form(form_id, "approved result")
            entity = snapshot.get_generate_entity()
            assert isinstance(entity, WorkflowAppGenerateEntity)
            if legacy_pause:
                entity.root_node_id = snapshot.legacy_workflow_root_node_id(original._workflow.graph_dict)
            resumed = _successor_runner(original, entity, snapshot)
            WorkflowRunAgg.run(resumed, config, workflow_repository, node_repository)
            after = [message.event for message in resumed._queue_manager.listen()]
            assert isinstance(after[0], QueueWorkflowStartedEvent)
            assert len(after[0].node_execution_snapshots) == 2
            completions = [event for event in after if isinstance(event, QueueHumanInputFormFilledEvent)]
            assert [event.form_id for event in completions] == [form_id]
            starts = [event for event in after if isinstance(event, QueueNodeStartedEvent)]
            assert [(event.node_id, event.node_run_index) for event in starts] == [("approval", 2), ("end", 3)]
            assert isinstance(after[-1], QueueWorkflowSucceededEvent)
            assert after[-1].outputs == {"answer": "approved result"}
            with Session(sqlite_engine) as session:
                run = session.get(WorkflowRun, run_id)
                assert run is not None
                assert run.status == "succeeded"
                assert run.outputs_dict == after[-1].outputs
                executions = session.scalars(
                    select(WorkflowNodeExecutionModel)
                    .where(WorkflowNodeExecutionModel.workflow_run_id == run_id)
                    .order_by(WorkflowNodeExecutionModel.index)
                ).all()
                assert [(row.node_id, row.index) for row in executions] == [
                    (entry_node_id, 1),
                    ("approval", 2),
                    ("end", 3),
                ]

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_pause_before_first_tool_call_preserves_its_published_definition(sqlite_engine: Engine) -> None:

        original, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        original_entity = original.application_generate_entity
        tenant_id = original_entity.app_config.tenant_id
        source_app_id = str(uuid4())
        source_workflow_ids = [str(uuid4()), str(uuid4())]
        with Session(sqlite_engine) as session, session.begin():
            session.add(
                App(
                    id=source_app_id,
                    tenant_id=tenant_id,
                    name="Source",
                    mode=AppMode.WORKFLOW,
                    enable_site=False,
                    enable_api=False,
                )
            )
            for workflow_id, version, marker in zip(
                source_workflow_ids, ("old", "new"), ("original", "republished"), strict=True
            ):
                session.add(
                    Workflow(
                        id=workflow_id,
                        app_id=source_app_id,
                        tenant_id=tenant_id,
                        created_by=original_entity.user_id,
                        type=ModelWorkflowType.WORKFLOW,
                        version=version,
                        _features="{}",
                        graph=json.dumps(
                            {
                                "nodes": [
                                    {
                                        "id": "source-start",
                                        "data": {
                                            "type": "start",
                                            "title": "Start",
                                            "variables": [
                                                {
                                                    "variable": "marker",
                                                    "type": "text-input",
                                                    "label": "Marker",
                                                    "default": marker,
                                                    "required": False,
                                                }
                                            ],
                                        },
                                    },
                                    {
                                        "id": "source-end",
                                        "data": {
                                            "type": "end",
                                            "title": "End",
                                            "outputs": [
                                                {"variable": "marker", "value_selector": ["source-start", "marker"]}
                                            ],
                                        },
                                    },
                                ],
                                "edges": [{"source": "source-start", "target": "source-end"}],
                            }
                        ),
                    )
                )
            provider = WorkflowToolProvider(
                tenant_id=tenant_id,
                app_id=source_app_id,
                version="old",
                name="source",
                label="Original source",
                icon="{}",
                user_id=original_entity.user_id,
                description="Source",
                parameter_configuration='[{"name":"marker","description":"Marker","form":"llm"}]',
            )
            session.add(provider)
            session.flush()
            provider_id = provider.id
        graph = dict(original._workflow.graph_dict)
        graph["nodes"].append(
            {
                "id": "tool",
                "data": {
                    "type": "tool",
                    **ToolNodeData(
                        title="Tool",
                        provider_id=provider_id,
                        provider_type="workflow",
                        provider_name="source",
                        tool_name="source",
                        tool_label="Source",
                        tool_configurations={},
                        tool_parameters={},
                    ).model_dump(mode="json"),
                },
            }
        )
        graph["nodes"][2]["data"]["outputs"] = [{"variable": "result", "value_selector": ["tool", "json"]}]
        graph["edges"][1]["target"] = "tool"
        graph["edges"].append({"source": "tool", "target": "end"})
        original._workflow.graph = json.dumps(graph)
        config = PauseStateLayerConfig(sqlite_engine, original_entity.user_id)
        WorkflowRunAgg.run(original, config, workflow_repository, node_repository)
        before = [message.event for message in original._queue_manager.listen()]
        assert isinstance(before[-1], QueueWorkflowPausedEvent)
        assert not any(isinstance(event, QueueNodeStartedEvent) and event.node_id == "tool" for event in before)
        with Session(sqlite_engine) as session, session.begin():
            pause = session.scalar(select(WorkflowPause))
            form = session.scalar(select(HumanInputForm))
            provider = session.get(WorkflowToolProvider, provider_id)
            assert pause is not None
            assert form is not None
            assert provider is not None
            form_id = form.id
            snapshot = WorkflowResumptionContext.loads(storage.load(pause.state_object_key).decode())
            provider.version = "new"
            provider.label = "Republished source"
        _submit_legacy_form(form_id, "approved")
        entity = _entity_for_new_task(snapshot)
        resumed = _successor_runner(original, entity, snapshot)
        WorkflowRunAgg.run(resumed, config, workflow_repository, node_repository)
        after = [message.event for message in resumed._queue_manager.listen()]
        assert [event.form_id for event in after if isinstance(event, QueueHumanInputFormFilledEvent)] == [form_id]
        assert isinstance(after[-1], QueueWorkflowSucceededEvent), after
        assert after[-1].outputs == {"result": [{"marker": "original"}]}
        assert entity.extras == original_entity.extras
        with Session(sqlite_engine) as session:
            child_workflows = session.scalars(
                select(WorkflowNodeExecutionModel.workflow_id).where(WorkflowNodeExecutionModel.app_id == source_app_id)
            ).all()
        assert child_workflows
        assert set(child_workflows) == {source_workflow_ids[0]}

        # A new execution resolves the newly published graph and parameter defaults.
        graph["nodes"] = [node for node in graph["nodes"] if node["id"] != "approval"]
        graph["edges"] = [{"source": "start", "target": "tool"}, {"source": "tool", "target": "end"}]
        original._workflow.graph = json.dumps(graph)
        fresh_entity = original_entity.model_copy(
            update={"task_id": str(uuid4()), "workflow_execution_id": str(uuid4()), "extras": {}}
        )
        fresh = _successor_runner(original, fresh_entity)
        WorkflowRunAgg.run(fresh, None, workflow_repository, node_repository)
        fresh_events = [message.event for message in fresh._queue_manager.listen()]
        assert isinstance(fresh_events[-1], QueueWorkflowSucceededEvent), fresh_events
        assert fresh_events[-1].outputs == {"result": [{"marker": "republished"}]}

    @staticmethod
    def test_active_execution_snapshot_failure_is_not_published_as_a_pause(sqlite_engine: Engine) -> None:
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        prepared = runner.prepare()
        assert prepared is not None
        aggregate = WorkflowRunAgg(
            prepared,
            runner,
            PauseStateLayerConfig(sqlite_engine, runner.application_generate_entity.user_id),
            workflow_execution_repository=workflow_repository,
            workflow_node_execution_repository=node_repository,
        )
        # A participant that has not shut down must prevent a resume-ready snapshot.
        with prepared.entry.graph_engine.runtime_state.graph_execution.track_execution():
            events = list(aggregate.iter_events())
        assert isinstance(events[-1], GraphRunFailedEvent)
        assert "during active execution" in events[-1].error
        assert not any(isinstance(event, GraphRunPausedEvent) for event in events)
        with Session(sqlite_engine) as session:
            run = session.get(WorkflowRun, runner.application_generate_entity.workflow_execution_id)
            assert run is not None
            assert run.status == "failed"
            assert session.scalar(select(WorkflowPause)) is None

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    def test_elapsed_time_accumulates_across_pauses_and_matches_delayed_stream_responses(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ) -> None:
        from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
        from core.app.entities.task_entities import WorkflowPauseStreamResponse
        from core.workflow.nodes.human_input.enums import HumanInputFormStatus
        from core.workflow.system_variables import build_system_variables
        from graphon.entities import WorkflowStartReason

        clock = [100.0]
        monkeypatch.setattr("repositories.entities.workflow_execution.perf_counter", lambda: clock[0])
        original, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        graph = original._workflow.graph_dict
        graph["nodes"].append({"id": "second-approval", "data": graph["nodes"][1]["data"]})
        graph["edges"][1]["target"] = "second-approval"
        graph["edges"].append(
            {"id": "second-end", "source": "second-approval", "target": "end", "sourceHandle": "approve"}
        )
        original._workflow.graph = json.dumps(graph)
        runner = original
        run_id = runner.application_generate_entity.workflow_execution_id
        config = PauseStateLayerConfig(sqlite_engine, runner.application_generate_entity.user_id)
        account = Account(name="Test", email="test@example.com")
        account.id = runner.application_generate_entity.user_id
        total = 0.0
        final_snapshot_raw: str | None = None

        for index, duration in enumerate([2.0, 3.0]):
            prepared = runner.prepare()
            assert prepared is not None
            aggregate = WorkflowRunAgg(
                prepared,
                runner,
                config,
                workflow_execution_repository=workflow_repository,
                workflow_node_execution_repository=node_repository,
            )
            events = []
            for event in aggregate.iter_events():
                if isinstance(event, GraphRunStartedEvent):
                    with Session(sqlite_engine) as session:
                        started = session.get(WorkflowRun, run_id)
                        assert started is not None
                        assert started.elapsed_time == total
                    clock[0] += duration
                events.append(event)
            assert isinstance(events[-1], GraphRunPausedEvent), events
            total += duration
            with Session(sqlite_engine) as session:
                execution = session.get(WorkflowRun, run_id)
                assert execution is not None
                assert execution.elapsed_time == total
                assert execution.status == WorkflowExecutionStatus.PAUSED
                assert execution.finished_at is None

            # Queue processing and pause waits must not extend a settled segment.
            clock[0] += 1000
            entity = runner.application_generate_entity
            runtime = prepared.entry.graph_engine.runtime_state
            converter = WorkflowResponseConverter(
                application_generate_entity=entity,
                user=account,
                system_variables=build_system_variables(workflow_execution_id=run_id),
            )
            converter.workflow_start_to_stream_response(
                task_id=entity.task_id,
                workflow_run_id=run_id,
                workflow_id=original._workflow.id,
                reason=WorkflowStartReason.INITIAL if index == 0 else WorkflowStartReason.RESUMPTION,
            )
            responses = converter.workflow_pause_to_stream_response(
                event=QueueWorkflowPausedEvent(), task_id=entity.task_id, graph_runtime_state=runtime
            )
            pause_response = responses[-1]
            assert isinstance(pause_response, WorkflowPauseStreamResponse)
            assert pause_response.data.elapsed_time == total
            with Session(sqlite_engine) as session:
                pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run_id))
                form = session.scalar(
                    select(HumanInputForm).where(
                        HumanInputForm.workflow_run_id == run_id,
                        HumanInputForm.status == HumanInputFormStatus.WAITING,
                    )
                )
                assert pause is not None
                assert form is not None
                form_id = form.id
                raw_snapshot = storage.load(pause.state_object_key).decode()
                snapshot = WorkflowResumptionContext.loads(raw_snapshot)
            entity = snapshot.get_generate_entity()
            assert isinstance(entity, WorkflowAppGenerateEntity)
            assert entity.workflow_execution_timing.elapsed_time == snapshot.elapsed_time == total
            _submit_legacy_form(form_id, "approved result")
            entity.task_id = str(uuid4())
            runner = _successor_runner(original, entity, snapshot)
            final_snapshot_raw = raw_snapshot

        assert final_snapshot_raw is not None
        terminal_cases: tuple[
            tuple[
                GraphRunSucceededEvent | GraphRunPartialSucceededEvent | GraphRunFailedEvent | GraphRunAbortedEvent,
                WorkflowExecutionStatus,
            ],
            ...,
        ] = (
            (GraphRunSucceededEvent(), WorkflowExecutionStatus.SUCCEEDED),
            (GraphRunPartialSucceededEvent(exceptions_count=1), WorkflowExecutionStatus.PARTIAL_SUCCEEDED),
            (GraphRunFailedEvent(error="failed"), WorkflowExecutionStatus.FAILED),
            (GraphRunAbortedEvent(reason="stopped"), WorkflowExecutionStatus.STOPPED),
        )
        for terminal_event, status in terminal_cases:
            with Session(sqlite_engine) as session:
                execution = session.get_one(WorkflowRun, run_id)
                execution.elapsed_time = total
                execution.status = WorkflowExecutionStatus.PAUSED
                execution.finished_at = None
                session.commit()
            case_snapshot = WorkflowResumptionContext.loads(final_snapshot_raw)
            entity = case_snapshot.get_generate_entity()
            assert isinstance(entity, WorkflowAppGenerateEntity)
            assert entity.workflow_execution_timing.elapsed_time == total
            entity.task_id = str(uuid4())
            resumed = _successor_runner(original, entity, case_snapshot)
            prepared = resumed.prepare()
            assert prepared is not None
            aggregate = WorkflowRunAgg(
                prepared,
                resumed,
                config,
                workflow_execution_repository=workflow_repository,
                workflow_node_execution_repository=node_repository,
            )
            aggregate._persistence_layer.on_event(GraphRunStartedEvent())
            clock[0] += 4.0
            aggregate._persistence_layer.on_event(terminal_event)
            with Session(sqlite_engine) as session:
                execution = session.get(WorkflowRun, run_id)
                assert execution is not None
                assert execution.elapsed_time == 9.0
                assert execution.status == status
                assert execution.finished_at is not None

            clock[0] += 1000
            runtime = prepared.entry.graph_engine.runtime_state
            converter = WorkflowResponseConverter(
                application_generate_entity=entity,
                user=account,
                system_variables=build_system_variables(workflow_execution_id=run_id),
            )
            converter.workflow_start_to_stream_response(
                task_id=entity.task_id,
                workflow_run_id=run_id,
                workflow_id=original._workflow.id,
                reason=WorkflowStartReason.RESUMPTION,
            )
            response = converter.workflow_finish_to_stream_response(
                task_id=entity.task_id,
                workflow_id=original._workflow.id,
                status=status,
                graph_runtime_state=runtime,
            )
            assert response.data.elapsed_time == 9.0
            assert entity.workflow_execution_timing.finish() == 9.0

    @staticmethod
    @pytest.mark.usefixtures("_local_storage")
    @pytest.mark.parametrize("stop_timing", ["before_summary", "during_upload"])
    def test_stop_wins_while_engine_is_persisting_a_pause(
        sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, stop_timing: str
    ) -> None:
        from core.app.entities.queue_entities import QueueStopEvent
        from core.workflow.nodes.human_input.enums import HumanInputFormStatus
        from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository

        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        entity = runner.application_generate_entity
        repository = DifyAPISQLAlchemyWorkflowRunRepository(sessionmaker(sqlite_engine))
        stop_calls = []

        def request_stop() -> None:
            admitted = repository.stop_paused_workflow_task(
                tenant_id=entity.app_config.tenant_id,
                app_id=entity.app_config.app_id,
                task_id=entity.task_id,
                owner=None,
            )
            assert admitted is not None
            stop_calls.append(admitted.status)

        if stop_timing == "during_upload":
            original_save = storage.save

            def save(key: str, data: bytes) -> None:
                if key.startswith("workflow-state-"):
                    request_stop()
                return original_save(key, data)

            monkeypatch.setattr(storage, "save", save)
        else:
            original_persist = WorkflowRunAgg._persist_pause

            def persist(aggregate: WorkflowRunAgg, event: GraphRunPausedEvent) -> None:
                request_stop()
                return original_persist(aggregate, event)

            monkeypatch.setattr(WorkflowRunAgg, "_persist_pause", persist)

        WorkflowRunAgg.run(
            runner, PauseStateLayerConfig(sqlite_engine, entity.user_id), workflow_repository, node_repository
        )
        events = [message.event for message in runner._queue_manager.listen()]
        assert stop_calls
        assert isinstance(events[-1], QueueStopEvent), events
        assert not any(isinstance(event, QueueWorkflowPausedEvent) for event in events)
        with Session(sqlite_engine) as session:
            run = session.get(WorkflowRun, entity.workflow_execution_id)
            assert run is not None
            assert run.status == WorkflowExecutionStatus.STOPPED
            assert run.stop_requested_at is not None
            assert run.task_id == entity.task_id
            assert session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run.id)) is None
            forms = session.scalars(select(HumanInputForm).where(HumanInputForm.workflow_run_id == run.id)).all()
            assert forms
            assert all(form.status == HumanInputFormStatus.EXPIRED for form in forms)

    @staticmethod
    def test_legacy_caller_rejects_human_input_before_creating_run_or_form(sqlite_engine: Engine) -> None:

        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        runner.application_generate_entity.allow_human_input = False
        with pytest.raises(ValueError, match="Human Input nodes are not supported"):
            WorkflowRunAgg.run(runner, None, workflow_repository, node_repository)
        with Session(sqlite_engine) as session:
            assert session.scalar(select(WorkflowRun)) is None
            assert session.scalar(select(HumanInputForm)) is None


v2_form = _v2_form_fixture


def test_v2_pause_persists_only_checkpoint_references_and_publishes_frozen_form(
    sqlite_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, v2_form: Form
) -> None:
    from dataclasses import replace

    from pydantic import SecretStr

    from core.human_input_v2.shared.values import TenantId
    from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData as V2NodeData
    from core.workflow.nodes.human_input_v2.runtime import PreparedForm
    from models.workflow import WorkflowPauseReason

    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)

    def reject_legacy_lookup(*_args: object, **_kwargs: object) -> None:
        pytest.fail("V2 forms must not be loaded from the legacy repository")

    monkeypatch.setattr(
        "core.repositories.human_input_repository.HumanInputFormSubmissionRepository.get_by_form_ids",
        reject_legacy_lookup,
    )
    source_form = v2_form

    for token in ("initiator-token", None):
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        entity = runner.application_generate_entity
        graph = runner._workflow.graph_dict
        graph["nodes"][1]["data"] = V2NodeData.model_validate(
            {
                "type": "human-input",
                "version": "2",
                "title": "Approval",
                "form_content": "Changed content",
                "recipients_spec": [],
                "user_actions": [],
                "message_template": {"subject": "Notice", "body": "[Request URL]"},
                "debug_mode": {"enabled": False, "channels": []},
            }
        ).model_dump(mode="json")
        runner._workflow.graph = json.dumps(graph)
        prepared_forms: list[PreparedForm] = []

        def prepare(
            _runtime: object,
            *,
            node_execution_id: str,
            _entity: WorkflowAppGenerateEntity = entity,
            _token: str | None = token,
            _prepared_forms: list[PreparedForm] = prepared_forms,
            **_kwargs: object,
        ) -> PreparedForm:
            prepared = PreparedForm(
                replace(
                    source_form,
                    id=node_execution_id,
                    node_execution_id=node_execution_id,
                    tenant_id=TenantId(_entity.app_config.tenant_id),
                    app_id=_entity.app_config.app_id,
                    workflow_run_id=_entity.workflow_execution_id,
                ),
                SecretStr(_token) if _token is not None else None,
            )
            _prepared_forms.append(prepared)
            return prepared

        monkeypatch.setattr("services.human_input_v2.composition.WorkflowHumanInputRuntime.prepare_form", prepare)
        WorkflowRunAgg.run(
            runner, PauseStateLayerConfig(sqlite_engine, entity.user_id), workflow_repository, node_repository
        )
        events = [message.event for message in runner._queue_manager.listen()]
        paused = events[-1]
        assert isinstance(paused, QueueWorkflowPausedEvent), events
        assert isinstance(paused.reasons[0], HumanInputRequired)
        assert paused.reasons[0].form_version == "2"
        assert paused.reasons[0].form_content == source_form.resolved_form.legacy_form_content
        assert paused.human_input_v2_forms[prepared_forms[0].form.id] == prepared_forms[0]
        with Session(sqlite_engine) as session:
            pause = session.scalar(
                select(WorkflowPause).where(WorkflowPause.workflow_run_id == entity.workflow_execution_id)
            )
            assert pause is not None
            assert (
                list(session.scalars(select(WorkflowPauseReason).where(WorkflowPauseReason.pause_id == pause.id))) == []
            )
            saved_state = storage.load(pause.state_object_key).decode()
        context = WorkflowResumptionContext.loads(saved_state)
        restored = RuntimeState.from_snapshot(context.serialized_graph_runtime_state)
        # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
        assert isinstance(restored.graph_execution.pause_reasons[0], HitlRequired)
        assert restored.graph_execution.pause_reasons[0].session_id == f"hitlv2:{prepared_forms[0].form.id}"
        if token is not None:
            assert token not in saved_state


def test_chatflow_resumes_an_external_wait_after_streaming_a_child_answer(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    application_service_graph: ApplicationServices,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resume the saved Reply and Engine checkpoints with one External Agent Send.

    Start an owned Chatflow with a child Answer before a BYOA node. Once
    that node pauses, load the committed checkpoint as a different runner
    would after the remote task completes. The reply and invocation identities
    must survive the boundary, with each answer shown once and in order.
    """
    from dataclasses import replace

    from flask import Flask

    from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfig
    from core.app.apps.advanced_chat.app_runner import AdvancedChatAppRunner
    from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
    from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity
    from core.app.entities.queue_entities import QueueTextChunkEvent
    from extensions.application_services.external_agents import ExternalAgentServices
    from graphon.entities.pause_reason import ExternalWait
    from models.agent import Agent, AgentKind, AgentScope, AgentSource, WorkflowAgentNodeBinding
    from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead, ExternalAgentInvocation
    from models.model import ConversationFromSource
    from services.external_agents.contracts import ExternalOrigin
    from services.external_agents.runtime_contracts import LocalState, RuntimeScope
    from services.external_agents.workflow_runtime import ExternalNodeJob
    from tests.helpers.unit.model_factories import make_app, make_conversation, make_message
    from tests.unit_tests.repositories.external_agents.test_runtime_repository import NOW, RemoteAgent, command, service

    # Commands are already durable; drive dispatch below rather than notifying a live broker.
    monkeypatch.setattr(ExternalAgentServices, "enqueue", lambda _service: None)
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    application = Flask(__name__)
    dependencies = application_service_graph.external_agents

    for container_type in ("loop", "iteration"):
        tenant_id, user_id, app_id, workflow_id, run_id = (str(uuid4()) for _ in range(5))
        agent_id, revision_id = str(uuid4()), str(uuid4())
        job = ExternalNodeJob(agent_task="Return the result")
        container_settings = (
            {"loop_count": 1, "break_conditions": [], "logical_operator": "and"}
            if container_type == "loop"
            else {"iterator_selector": ["start", "items"], "output_selector": ["external", "text"]}
        )
        graph = {
            "nodes": [
                {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
                {
                    "id": "container",
                    "data": {
                        "type": container_type,
                        "title": "Container",
                        "start_node_id": "container-start",
                        **container_settings,
                    },
                },
                {
                    "id": "container-start",
                    "data": {
                        "type": f"{container_type}-start",
                        "title": "Container start",
                        "container_id": "container",
                    },
                },
                {
                    "id": "before",
                    "data": {
                        "type": "answer",
                        "title": "First reply",
                        "answer": "inside|",
                        "container_id": "container",
                    },
                },
                {
                    "id": "external",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "title": "External",
                        "agent_node_kind": "external_a2a",
                        "container_id": "container",
                        **job.model_dump(mode="json", exclude_unset=True),
                    },
                },
                {
                    "id": "result",
                    "data": {
                        "type": "answer",
                        "title": "Remote reply",
                        "answer": "{{#external.text#}}|",
                        "container_id": "container",
                    },
                },
                {"id": "after", "data": {"type": "answer", "title": "Last reply", "answer": "after"}},
            ],
            "edges": [
                {"source": "start", "target": "container"},
                {"source": "container-start", "target": "before"},
                {"source": "before", "target": "external"},
                {"source": "external", "target": "result"},
                {"source": "container", "target": "after"},
            ],
        }
        app = make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.ADVANCED_CHAT, workflow_id=workflow_id)
        workflow = Workflow(
            id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            type=ModelWorkflowType.CHAT,
            version="draft",
            graph=json.dumps(graph),
            _features="{}",
            created_by=user_id,
        )
        account = Account(name="Owner", email=f"external-wait-{container_type}@example.test")
        account.id = user_id
        conversation = make_conversation(
            conversation_id=str(uuid4()),
            app_id=app_id,
            mode=AppMode.ADVANCED_CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        message = make_message(
            message_id=str(uuid4()),
            app_id=app_id,
            conversation_id=conversation.id,
            query="Start",
            message=[],
            answer="",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        tenant = Tenant(name="BYOA workspace")
        tenant.id = tenant_id
        with sqlite_session_factory.begin() as session:
            session.add_all((app, workflow, account, conversation, message, tenant))
            session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=user_id, role=TenantAccountRole.OWNER))
            session.add(
                Agent(
                    id=agent_id,
                    tenant_id=tenant_id,
                    name="External",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    agent_kind=AgentKind.EXTERNAL_A2A,
                )
            )
            session.add(
                ExternalAgentConnectionRevision(
                    id=revision_id,
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    endpoint="https://example.test/a2a",
                    interface_url="https://example.test/a2a",
                    auth_type="none",
                    credential_ciphertext=None,
                    agent_card={"defaultInputModes": ["text/plain"]},
                    capabilities={},
                    fingerprint="a" * 64,
                    auth_check="not_exercised",
                    created_by=user_id,
                    verified_at=NOW.replace(tzinfo=None),
                )
            )
            session.add(
                ExternalAgentHead(agent_id=agent_id, tenant_id=tenant_id, active_connection_revision_id=revision_id)
            )
            session.add(
                WorkflowAgentNodeBinding(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id=workflow_id,
                    workflow_version=workflow.version,
                    node_id="external",
                    binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                    agent_id=agent_id,
                    node_job_config={},
                    binding_epoch="epoch",
                    external_job_config=job.model_dump(mode="json"),
                )
            )
        domain = (
            dependencies.repository,
            sqlite_session_factory,
            RuntimeScope(
                tenant_id=tenant_id, initiator_id=user_id, app_id=app_id, origin=ExternalOrigin.WORKFLOW_DEBUG
            ),
            agent_id,
            revision_id,
        )
        remote = RemoteAgent(direct=True)
        runtime, clock, _, _ = service(domain, remote)
        application.extensions["application_services"] = replace(
            application_service_graph,
            external_agents=replace(dependencies, enabled=True, runtime=runtime, clock=clock),
        )
        config = PauseStateLayerConfig(sqlite_engine, user_id)
        workflow_repository = SQLAlchemyWorkflowExecutionRepository(
            sqlite_engine,
            tenant_id=tenant_id,
            user=account,
            app_id=app_id,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )
        node_repository = SQLAlchemyWorkflowNodeExecutionRepository(
            sqlite_engine,
            tenant_id=tenant_id,
            user=account,
            app_id=app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            files=application_service_graph.files,
        )

        def run(
            entity: AdvancedChatAppGenerateEntity,
            *,
            checkpoint: WorkflowResumptionContext | None = None,
            _user_id: str = user_id,
            _conversation=conversation,
            _message=message,
            _workflow=workflow,
            _app=app,
            _config=config,
            _workflow_repository=workflow_repository,
            _node_repository=node_repository,
        ) -> list[AppQueueEvent]:
            """Run and drain the real Chatflow queue, optionally loading a committed checkpoint."""
            queue = MessageBasedAppQueueManager(
                entity.task_id, _user_id, entity.invoke_from, _conversation.id, AppMode.ADVANCED_CHAT, _message.id
            )
            runner = AdvancedChatAppRunner(
                application_generate_entity=entity,
                queue_manager=queue,
                knowledge_retrieval=make_knowledge_retriever(),
                conversation=_conversation,
                message=_message,
                dialogue_count=1,
                variable_loader=DUMMY_VARIABLE_LOADER,
                workflow=_workflow,
                system_user_id=_user_id,
                app=_app,
                execution_driver=WorkflowRunAgg.run,
                graph_runtime_state=RuntimeState.from_snapshot(checkpoint.serialized_graph_runtime_state)
                if checkpoint
                else None,
                response_stream_filter=checkpoint.get_response_stream_filter() if checkpoint else None,
            )
            with application.app_context():
                WorkflowRunAgg.run(runner, _config, _workflow_repository, _node_repository)
            return [item.event for item in queue.listen()]

        first = run(
            AdvancedChatAppGenerateEntity(
                task_id=str(uuid4()),
                user_id=user_id,
                workflow_run_id=run_id,
                conversation_id=conversation.id,
                app_config=AdvancedChatAppConfig(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id=workflow_id,
                    app_mode=AppMode.ADVANCED_CHAT,
                ),
                inputs={"items": ["one"]},
                files=[],
                stream=True,
                invoke_from=InvokeFrom.DEBUGGER,
                query="Start",
            )
        )
        first_text = "".join(event.text for event in first if isinstance(event, QueueTextChunkEvent))
        assert first_text == "inside|", first
        assert not remote.sent
        with sqlite_session_factory() as session:
            invocation = session.scalars(
                select(ExternalAgentInvocation).where(ExternalAgentInvocation.workflow_run_id == run_id)
            ).one()
            invocation_id = invocation.id
            assert invocation.local_state == LocalState.WAITING
            pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run_id))
            terminal = first[-1]
            assert isinstance(terminal, QueueWorkflowPausedEvent), first
            assert len(terminal.reasons) == 1
            reason = terminal.reasons[0]
            assert isinstance(reason, ExternalWait)
            assert reason.wait_id == invocation_id
            assert reason.frame_id == invocation.frame_id != "root"
            assert pause is not None
            snapshot = WorkflowResumptionContext.loads(storage.load(pause.state_object_key).decode())
            assert snapshot.serialized_response_stream_filter_state is not None

        command(domain, runtime, clock, "dispatch")
        entity = snapshot.get_generate_entity()
        assert isinstance(entity, AdvancedChatAppGenerateEntity)
        entity.task_id = str(uuid4())
        resumed = run(entity, checkpoint=snapshot)
        assert isinstance(resumed[-1], QueueWorkflowSucceededEvent), resumed
        assert first_text + "".join(event.text for event in resumed if isinstance(event, QueueTextChunkEvent)) == (
            "inside|result|after"
        )
        assert len(remote.sent) == 1
        with sqlite_session_factory() as session:
            invocation = session.scalars(
                select(ExternalAgentInvocation).where(ExternalAgentInvocation.workflow_run_id == run_id)
            ).one()
            assert invocation.id == invocation_id
            assert invocation.local_state == LocalState.SUCCEEDED


def _workflow_tool_v2_loop_graph(
    node_data: dict[str, object],
    *,
    node_id: str,
    source_handle: str,
    loop_count: int = 1,
) -> dict[str, object]:
    """Build a loop that returns the child's answer through a loop variable."""
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
            {
                "id": "loop",
                "data": {
                    "type": "loop",
                    "title": "Review",
                    "start_node_id": "loop-start",
                    "loop_count": loop_count,
                    "break_conditions": list[object](),
                    "logical_operator": "and",
                    "loop_variables": [
                        {"label": "answer", "var_type": "string", "value_type": "constant", "value": ""}
                    ],
                },
            },
            {"id": "loop-start", "parentId": "loop", "data": {"type": "loop-start", "title": "Loop start"}},
            {"id": node_id, "parentId": "loop", "data": node_data},
            {
                "id": "save-answer",
                "parentId": "loop",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "Save answer",
                    "items": [
                        {
                            "variable_selector": ["loop", "answer"],
                            "input_type": "variable",
                            "operation": "over-write",
                            "value": [node_id, "answer"],
                        }
                    ],
                },
            },
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["loop", "answer"]}],
                },
            },
        ],
        "edges": [
            {"source": "start", "target": "loop"},
            {"source": "loop", "target": "end"},
            {"source": "loop-start", "target": node_id},
            {"source": node_id, "target": "save-answer", "sourceHandle": source_handle},
        ],
    }


def _workflow_tool_v2_iteration_graph(
    node_data: dict[str, object],
    *,
    node_id: str,
    iterator_selector: list[str],
    is_parallel: bool = False,
) -> dict[str, object]:
    """Build an iteration container that collects child answers."""
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
            {
                "id": "iteration",
                "data": {
                    "type": "iteration",
                    "title": "Review batch",
                    "start_node_id": "iteration-start",
                    "iterator_selector": iterator_selector,
                    "output_selector": [node_id, "answer"],
                    "is_parallel": is_parallel,
                    "parallel_nums": 2 if is_parallel else 1,
                },
            },
            {
                "id": "iteration-start",
                "parentId": "iteration",
                "data": {"type": "iteration-start", "title": "Iteration start"},
            },
            {"id": node_id, "parentId": "iteration", "data": node_data},
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answers", "value_selector": ["iteration", "output"]}],
                },
            },
        ],
        "edges": [
            {"source": "start", "target": "iteration"},
            {"source": "iteration", "target": "end"},
            {"source": "iteration-start", "target": node_id},
        ],
    }


def _workflow_tool_v2_linear_graph(
    node_data: dict[str, object],
    *,
    node_id: str,
    source_handle: str,
    output_variable: str = "answer",
    output_selector: list[str] | None = None,
) -> dict[str, object]:
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
            {"id": node_id, "data": node_data},
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": output_variable, "value_selector": output_selector or [node_id, output_variable]}
                    ],
                },
            },
        ],
        "edges": [
            {"id": f"start-{node_id}", "source": "start", "target": node_id},
            {"id": f"{node_id}-end", "source": node_id, "target": "end", "sourceHandle": source_handle},
        ],
    }


@pytest.fixture
def resume_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Give V2 approvals local storage and encryption, and collect the resume tasks they send."""
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant, token: cipher.encrypt(token.encode()).decode())
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant, token: cipher.decrypt(token.encode()).decode())
    monkeypatch.setattr(update_human_input_im_card_task, "apply_async", lambda **_kwargs: None)
    requests: list[dict[str, object]] = []
    monkeypatch.setattr(resume_app_execution, "apply_async", lambda **kwargs: requests.append(kwargs))
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    return requests


def _approval_data() -> dict[str, object]:
    return {
        "type": "human-input",
        "version": "2",
        "title": "Child approval",
        "recipients_spec": [{"type": "initiator"}],
        "message_template": {"subject": "Review", "body": "Open {{#url#}}"},
        "debug_mode": {"enabled": False, "channels": list[str]()},
        "form_content": "Review: {{#$output.answer#}}",
        "inputs": [{"type": "paragraph", "output_variable_name": "answer"}],
        "user_actions": [{"id": "approve", "title": "Approve"}],
    }


def _add_approver(session: Session, entity: WorkflowAppGenerateEntity) -> None:
    """Make the run's user an active workspace member who can receive approvals."""
    tenant_id = entity.app_config.tenant_id
    tenant = Tenant(name="Workspace")
    tenant.id = tenant_id
    account = Account(name="Approver", email="approver@example.com", status=AccountStatus.ACTIVE)
    account.id = entity.user_id
    session.add_all(
        [
            tenant,
            account,
            TenantAccountJoin(tenant_id=tenant_id, account_id=entity.user_id, role=TenantAccountRole.NORMAL),
            HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=entity.user_id),
        ]
    )


def _add_workflow_tool(
    session: Session, entity: WorkflowAppGenerateEntity, graph: str, *, name: str
) -> tuple[str, dict[str, object]]:
    """Publish ``graph`` as a workflow tool; return its app and the data of a node that calls it."""
    tenant_id, source_app_id = entity.app_config.tenant_id, str(uuid4())
    provider = WorkflowToolProvider(
        tenant_id=tenant_id,
        app_id=source_app_id,
        user_id=entity.user_id,
        version="published",
        name=name,
        label="Child",
        description="Child approval",
        icon="{}",
    )
    session.add_all(
        [
            App(
                id=source_app_id,
                tenant_id=tenant_id,
                name="Child",
                mode=AppMode.WORKFLOW,
                enable_site=False,
                enable_api=False,
            ),
            Workflow(
                id=str(uuid4()),
                tenant_id=tenant_id,
                app_id=source_app_id,
                type=ModelWorkflowType.WORKFLOW,
                version="published",
                graph=graph,
                _features="{}",
                created_by=entity.user_id,
            ),
            provider,
        ]
    )
    session.flush()
    tool = ToolNodeData(
        title="Child tool",
        provider_type="workflow",
        provider_id=provider.id,
        provider_name=name,
        tool_name=name,
        tool_label="Child",
        tool_configurations={},
        tool_parameters={},
    )
    return source_app_id, {"type": "tool", **tool.model_dump(mode="json")}


def test_workflow_tool_v2_approval_pauses_submits_and_resumes(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    resume_requests: list[dict[str, object]],
) -> None:
    """A caller run owns the form; submission completes the pinned child exactly once."""
    for placement in ("direct", "loop-in-tool", "tool-in-loop", "nested-tool"):
        resume_requests.clear()
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        entity = runner.application_generate_entity
        approval = _approval_data()
        source_graph = _workflow_tool_v2_linear_graph(approval, node_id="child-approval", source_handle="approve")
        source_graph_json = json.dumps(
            _workflow_tool_v2_loop_graph(approval, node_id="child-approval", source_handle="approve")
            if placement == "loop-in-tool"
            else source_graph
        )

        visible_node_id = "outer-tool"
        source_app_ids: list[str] = []
        outer_tool_node_data: dict[str, object] = {}
        with sqlite_session_factory.begin() as session:
            _add_approver(session, entity)
            # Distinct IDs across every layer (child-approval -> inner-tool -> outer-tool) prove outer projection.
            depth = 2 if placement == "nested-tool" else 1
            for level in range(depth):
                source_app_id, outer_tool_node_data = _add_workflow_tool(
                    session, entity, source_graph_json, name=f"child_{level + 1}"
                )
                source_app_ids.append(source_app_id)
                next_node_id = "inner-tool" if level + 1 < depth else visible_node_id
                source_graph_json = json.dumps(
                    _workflow_tool_v2_linear_graph(outer_tool_node_data, node_id=next_node_id, source_handle="source")
                )
        runner._workflow.graph = (
            json.dumps(
                _workflow_tool_v2_loop_graph(outer_tool_node_data, node_id=visible_node_id, source_handle="source")
            )
            if placement == "tool-in-loop"
            else source_graph_json
        )
        config = PauseStateLayerConfig(sqlite_engine, entity.user_id)
        WorkflowRunAgg.run(runner, config, workflow_repository, node_repository)
        events = [message.event for message in runner._queue_manager.listen()]
        paused = events[-1]
        assert isinstance(paused, QueueWorkflowPausedEvent), events
        reason = paused.reasons[0]
        assert isinstance(reason, HumanInputRequired)
        assert reason.node_id == visible_node_id
        assert reason.form_version == "2"
        prepared = paused.human_input_v2_forms[reason.form_id]
        assert prepared.form.app_id == entity.app_config.app_id
        assert prepared.form.workflow_run_id == entity.workflow_execution_id
        assert prepared.form_token is not None
        with sqlite_session_factory() as session:
            checkpoint = _load_checkpoint(session, entity)
        # Engine checkpoint retains the source child node identity for resumption.
        restored_state = RuntimeState.from_snapshot(checkpoint.serialized_graph_runtime_state)
        # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
        assert isinstance(restored_state.graph_execution.pause_reasons[0], HitlRequired)
        assert restored_state.graph_execution.pause_reasons[0].node_id == "child-approval"
        pause_entity = WorkflowRepositoryFactory.create_api_workflow_run_repository(
            sqlite_session_factory
        ).get_workflow_pause(entity.workflow_execution_id)
        assert pause_entity is not None
        replay = load_workflow_pause_snapshot(pause_entity, session_factory=sqlite_session_factory)
        replay_reason = replay.reasons[0]
        assert isinstance(replay_reason, HumanInputRequired)
        assert replay_reason.node_id == visible_node_id
        HumanInputSubmissionService(session_factory=sqlite_session_factory).submit_console_form(
            account_id=AccountId(entity.user_id),
            form_token=prepared.form_token.get_secret_value(),
            action="approve",
            inputs={"answer": "approved-child"},
        )
        resumed = _successor_runner(runner, _entity_for_new_task(checkpoint), checkpoint)
        WorkflowRunAgg.run(resumed, config, workflow_repository, node_repository)
        after = [message.event for message in resumed._queue_manager.listen()]
        filled = [event for event in after if isinstance(event, QueueHumanInputFormFilledEvent)]
        assert [(event.form_id, event.node_id) for event in filled] == [(reason.form_id, visible_node_id)]
        assert isinstance(after[-1], QueueWorkflowSucceededEvent), after
        assert after[-1].outputs == {"answer": "approved-child"}
        assert len(resume_requests) == 1
        with sqlite_session_factory() as session:
            forms = list(
                session.scalars(
                    select(V2HumanInputForm).where(V2HumanInputForm.workflow_run_id == entity.workflow_execution_id)
                )
            )
            assert len(forms) == 1
            assert forms[0].status == "submitted"
            run = session.get(WorkflowRun, entity.workflow_execution_id)
            assert run is not None
            assert run.status == WorkflowExecutionStatus.SUCCEEDED
            child_executions = list(
                session.scalars(
                    select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.app_id.in_(source_app_ids))
                )
            )
            assert child_executions
            assert all(row.workflow_run_id == entity.workflow_execution_id for row in child_executions)
        assert all(event.node_id != "child-approval" for event in events if isinstance(event, QueueNodeStartedEvent))


def test_workflow_tool_v2_timeout_projects_visible_node(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    resume_requests: list[dict[str, object]],
) -> None:
    """Timed-out HITLv2 forms inside nested Workflow Tools emit timeout events on the outer visible Tool node."""
    from core.human_input_v2.shared.values import TenantId
    from services.human_input_v2.form_service import handle_form_timeouts

    runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
    entity = runner.application_generate_entity
    tenant_id = entity.app_config.tenant_id
    approval: dict[str, object] = {**_approval_data(), "form_content": "Review timeout", "inputs": list[object]()}
    leaf_graph = _workflow_tool_v2_linear_graph(
        approval,
        node_id="child-approval",
        source_handle="__timeout",
        output_variable="answer",
        output_selector=["child-approval", "__rendered_content"],
    )
    source_graph_json = json.dumps(leaf_graph)

    with sqlite_session_factory.begin() as session:
        _add_approver(session, entity)
        for level in range(2):
            _, tool_data = _add_workflow_tool(session, entity, source_graph_json, name=f"timeout_child_{level}")
            next_node_id = "inner-tool" if level == 0 else "outer-tool"
            source_graph_json = json.dumps(
                _workflow_tool_v2_linear_graph(tool_data, node_id=next_node_id, source_handle="source")
            )

    runner._workflow.graph = source_graph_json
    config = PauseStateLayerConfig(sqlite_engine, entity.user_id)
    WorkflowRunAgg.run(runner, config, workflow_repository, node_repository)
    paused = [message.event for message in runner._queue_manager.listen()][-1]
    assert isinstance(paused, QueueWorkflowPausedEvent)
    reason = paused.reasons[0]
    assert isinstance(reason, HumanInputRequired)
    assert reason.node_id == "outer-tool"

    with sqlite_session_factory.begin() as session:
        form_row = session.get(V2HumanInputForm, reason.form_id)
        assert form_row is not None
        form_row.expiration_time = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        checkpoint = _load_checkpoint(session, entity)

    handle_form_timeouts(
        session_factory=sqlite_session_factory,
        tenant_id=TenantId(tenant_id),
        app_id=entity.app_config.app_id,
        workflow_run_id=entity.workflow_execution_id,
    )
    assert len(resume_requests) == 1

    resumed = _successor_runner(runner, _entity_for_new_task(checkpoint), checkpoint)
    WorkflowRunAgg.run(resumed, config, workflow_repository, node_repository)
    after = [message.event for message in resumed._queue_manager.listen()]
    timed_out = [event for event in after if isinstance(event, QueueHumanInputFormTimeoutEvent)]
    assert [(event.form_id, event.node_id) for event in timed_out] == [(reason.form_id, "outer-tool")]
    assert isinstance(after[-1], QueueWorkflowSucceededEvent), after
    assert after[-1].outputs == {"answer": "Review timeout"}


@pytest.mark.usefixtures("resume_requests")
def test_workflow_tool_v2_iteration_and_multi_round_loop(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Iteration containers and multi-round loops isolate form identities and project onto the outer Tool node."""
    from core.helper.code_executor.code_executor import CodeExecutor

    monkeypatch.setattr(
        CodeExecutor,
        "execute_workflow_code_template",
        staticmethod(lambda **_kwargs: {"items": ["first", "second"]}),
    )
    approvals_started = Barrier(2, timeout=30)

    class ParallelApprovalLayer(Layer):
        @override
        def on_node_run_start(self, node: Node[BaseNodeData]) -> None:
            """Let both initial approvals start before either can request a pause."""
            if node.id == "child-approval":
                approvals_started.wait()

    for scenario in ("tool-in-iteration", "iteration-in-tool", "multi-round-loop"):
        runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
        entity = runner.application_generate_entity
        approval = _approval_data()
        if scenario == "iteration-in-tool":
            child_graph = _workflow_tool_v2_iteration_graph(
                approval,
                node_id="child-approval",
                iterator_selector=["build-items", "items"],
                is_parallel=False,
            )
            child_nodes = child_graph["nodes"]
            assert isinstance(child_nodes, list)
            child_graph["nodes"] = [
                *child_nodes,
                {
                    "id": "build-items",
                    "data": {
                        "type": "code",
                        "title": "Build items",
                        "code_language": "python3",
                        "code": "def main(): return {'items': ['first', 'second']}",
                        "outputs": {"items": {"type": "array[string]"}},
                        "variables": list[object](),
                    },
                },
            ]
            child_graph["edges"] = [
                {"source": "start", "target": "build-items"},
                {"source": "build-items", "target": "iteration"},
                {"source": "iteration", "target": "end"},
                {"source": "iteration-start", "target": "child-approval"},
            ]
        else:
            child_graph = _workflow_tool_v2_linear_graph(approval, node_id="child-approval", source_handle="approve")

        with sqlite_session_factory.begin() as session:
            _add_approver(session, entity)
            _, tool_data = _add_workflow_tool(session, entity, json.dumps(child_graph), name="batch_child")

        if scenario == "tool-in-iteration":
            monkeypatch.setattr(runner, "_graph_engine_layers", (ParallelApprovalLayer(),))
            entity.inputs = {"items": ["first", "second"]}
            runner._workflow.graph = json.dumps(
                _workflow_tool_v2_iteration_graph(
                    tool_data,
                    node_id="outer-tool",
                    iterator_selector=["start", "items"],
                    is_parallel=True,
                )
            )
        elif scenario == "iteration-in-tool":
            runner._workflow.graph = json.dumps(
                _workflow_tool_v2_linear_graph(
                    tool_data,
                    node_id="outer-tool",
                    source_handle="source",
                    output_variable="answers",
                )
            )
        else:
            runner._workflow.graph = json.dumps(
                _workflow_tool_v2_loop_graph(tool_data, node_id="outer-tool", source_handle="source", loop_count=2)
            )

        config = PauseStateLayerConfig(sqlite_engine, entity.user_id)
        WorkflowRunAgg.run(runner, config, workflow_repository, node_repository)
        events = [message.event for message in runner._queue_manager.listen()]
        submitted_forms: list[str] = []
        filled_events: list[tuple[str, str]] = []

        for step in range(2):
            terminal = events[-1]
            assert isinstance(terminal, QueueWorkflowPausedEvent), events
            human_reasons = [r for r in terminal.reasons if isinstance(r, HumanInputRequired)]
            assert human_reasons
            assert all(r.node_id == "outer-tool" for r in human_reasons)
            if scenario == "tool-in-iteration" and step == 0:
                # A pause lets running nodes finish but defers queued ones, so both approvals must have started.
                assert not approvals_started.broken
                assert len(human_reasons) == 2
            target_reason = human_reasons[0]
            prepared = terminal.human_input_v2_forms[target_reason.form_id]
            assert prepared.form_token is not None
            with sqlite_session_factory() as session:
                checkpoint = _load_checkpoint(session, entity)
            HumanInputSubmissionService(session_factory=sqlite_session_factory).submit_console_form(
                account_id=AccountId(entity.user_id),
                form_token=prepared.form_token.get_secret_value(),
                action="approve",
                inputs={"answer": f"round-{step + 1}"},
            )
            submitted_forms.append(target_reason.form_id)

            resumed = _successor_runner(runner, _entity_for_new_task(checkpoint), checkpoint)
            WorkflowRunAgg.run(resumed, config, workflow_repository, node_repository)
            events = [message.event for message in resumed._queue_manager.listen()]
            step_filled = [
                (event.form_id, event.node_id) for event in events if isinstance(event, QueueHumanInputFormFilledEvent)
            ]
            assert step_filled == [(target_reason.form_id, "outer-tool")]
            filled_events.extend(step_filled)

        assert len(set(submitted_forms)) == 2
        assert filled_events == [(form_id, "outer-tool") for form_id in submitted_forms]
        assert isinstance(events[-1], QueueWorkflowSucceededEvent), events
        if scenario == "multi-round-loop":
            assert events[-1].outputs == {"answer": "round-2"}
        else:
            answers = events[-1].outputs["answers"]
            assert isinstance(answers, list)
            assert sorted(answers) == ["round-1", "round-2"]


@pytest.mark.parametrize("container_mode", ["single_loop_run", "single_iteration_run"])
def test_single_container_debug_rejects_workflow_tool_human_input_without_run_or_form(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    container_mode: str,
) -> None:
    """Single-loop/iteration debug forbids HITL in its target subtree without blocking unrelated branches."""
    from services.human_input_v2.delivery_service import HumanInputDeliveryService

    deliver_calls: list[object] = []
    monkeypatch.setattr(HumanInputDeliveryService, "deliver_many", lambda _self, **kwargs: deliver_calls.append(kwargs))

    runner, workflow_repository, node_repository = make_workflow_runner(sqlite_engine, human_input=True)
    entity = runner.application_generate_entity
    approval = _approval_data()
    child_graph = _workflow_tool_v2_linear_graph(approval, node_id="child-approval", source_handle="approve")
    with sqlite_session_factory.begin() as session:
        _, hitl_tool_data = _add_workflow_tool(session, entity, json.dumps(child_graph), name="debug_child_hitl")

    # 1. Target container reaches a Workflow Tool with HITLv2 -> rejected before creating run/form/notification.
    if container_mode == "single_loop_run":
        runner._workflow.graph = json.dumps(
            _workflow_tool_v2_loop_graph(hitl_tool_data, node_id="outer-tool", source_handle="source")
        )
        entity.single_loop_run = WorkflowAppGenerateEntity.SingleLoopRunEntity(node_id="loop", inputs={})
    else:
        runner._workflow.graph = json.dumps(
            _workflow_tool_v2_iteration_graph(
                hitl_tool_data,
                node_id="outer-tool",
                iterator_selector=["start", "items"],
            )
        )
        entity.single_iteration_run = WorkflowAppGenerateEntity.SingleIterationRunEntity(
            node_id="iteration", inputs={"iteration.input_selector": ["item-1"]}
        )

    with pytest.raises(ValueError, match="Human Input nodes are not supported in this execution context"):
        WorkflowRunAgg.run(runner, None, workflow_repository, node_repository)

    with sqlite_session_factory() as session:
        assert session.scalars(select(WorkflowRun)).all() == []
        assert session.scalars(select(V2HumanInputForm)).all() == []
    assert deliver_calls == []

    # 2. Unrelated HITLv2 node on another branch of the parent workflow must NOT block debugging a clean container.
    clean_runner, clean_wf_repo, clean_node_repo = make_workflow_runner(sqlite_engine, human_input=True)
    clean_entity = clean_runner.application_generate_entity
    clean_assigner: dict[str, object] = {
        "type": "assigner",
        "version": "2",
        "title": "Set value",
        "items": [
            {
                "variable_selector": ["loop", "answer"],
                "input_type": "constant",
                "operation": "over-write",
                "value": "ok",
            }
        ],
    }
    if container_mode == "single_loop_run":
        parent_graph: dict[str, object] = {
            "nodes": [
                {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
                {"id": "unrelated-hitl", "data": approval},
                {
                    "id": "loop",
                    "data": {
                        "type": "loop",
                        "title": "Clean loop",
                        "start_node_id": "loop-start",
                        "loop_count": 1,
                        "break_conditions": list[object](),
                        "logical_operator": "and",
                        "loop_variables": [
                            {"label": "answer", "var_type": "string", "value_type": "constant", "value": ""}
                        ],
                    },
                },
                {"id": "loop-start", "parentId": "loop", "data": {"type": "loop-start", "title": "Loop start"}},
                {"id": "step", "parentId": "loop", "data": clean_assigner},
                {
                    "id": "end",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "answer", "value_selector": ["loop", "answer"]}],
                    },
                },
            ],
            "edges": [
                {"source": "start", "target": "unrelated-hitl"},
                {"source": "unrelated-hitl", "target": "loop", "sourceHandle": "approve"},
                {"source": "loop", "target": "end"},
                {"source": "loop-start", "target": "step"},
            ],
        }
        clean_entity.single_loop_run = WorkflowAppGenerateEntity.SingleLoopRunEntity(node_id="loop", inputs={})
    else:
        parent_graph = {
            "nodes": [
                {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
                {"id": "unrelated-hitl", "data": approval},
                {
                    "id": "iteration",
                    "data": {
                        "type": "iteration",
                        "title": "Clean iteration",
                        "start_node_id": "iteration-start",
                        "iterator_selector": ["start", "items"],
                        "output_selector": ["iteration", "item"],
                    },
                },
                {
                    "id": "iteration-start",
                    "parentId": "iteration",
                    "data": {"type": "iteration-start", "title": "Iteration start"},
                },
                {
                    "id": "end",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "answers", "value_selector": ["iteration", "output"]}],
                    },
                },
            ],
            "edges": [
                {"source": "start", "target": "unrelated-hitl"},
                {"source": "unrelated-hitl", "target": "iteration", "sourceHandle": "approve"},
                {"source": "iteration", "target": "end"},
            ],
        }
        clean_entity.single_iteration_run = WorkflowAppGenerateEntity.SingleIterationRunEntity(
            node_id="iteration", inputs={"iteration.input_selector": ["item-1"]}
        )

    clean_runner._workflow.graph = json.dumps(parent_graph)
    WorkflowRunAgg.run(clean_runner, None, clean_wf_repo, clean_node_repo)
    clean_events = [message.event for message in clean_runner._queue_manager.listen()]
    assert isinstance(clean_events[-1], QueueWorkflowSucceededEvent), clean_events
