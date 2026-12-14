"""Runtime adaptation releases read transactions before external execution preparation."""

import json
from collections.abc import Generator, Iterable
from typing import override
from unittest.mock import create_autospec

import pytest
from flask import Flask
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from extensions.application_services.workflow import (
    build_workflow_execution_dependencies,
)
from extensions.ext_redis import RedisClientWrapper
from fields.workflow_run_fields import WorkflowRunNodeExecutionResponse
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.enums import CreatorUserRole
from models.model import AppMode
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionStatus,
)
from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
from repositories.workflow.definition_repository import WorkflowDefinitionRepository
from repositories.workflow.node_execution_repository import WorkflowNodeExecutionRepository
from services.app_generate_service import AppGenerateService
from services.app_task_service import AppTaskControlService
from services.tools.provider_queries import ToolProviderIcons
from services.trigger.debug_service import TriggerDebugEvent, TriggerDebugService
from services.workflow.runtime_gateway import WorkflowRuntimeGateway
from services.workflow.variable_contracts import WorkflowExecutionVariables
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant, make_workflow
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.unit_tests.workflow_execution import debug_lease, set_debug_deadline

CONTEXT = RequestContext("request", None, "account-1", "tenant-1")


class RecordingSession(Session):
    closed = False

    @override
    def close(self) -> None:
        self.closed = True
        super().close()


@pytest.fixture(name="runtime")
def runtime_gateway(
    sqlite_session_factory: sessionmaker[Session], *, workflow_variables: WorkflowExecutionVariables
) -> tuple[WorkflowRuntimeGateway, list[RecordingSession]]:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(mode=AppMode.WORKFLOW),
                make_account(),
                make_tenant(),
                make_workflow(),
                TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.OWNER),
            ]
        )
    sessions: list[RecordingSession] = []
    factory: sessionmaker[Session] = sessionmaker(  # type: ignore[assignment]
        bind=sqlite_session_factory.kw["bind"], class_=RecordingSession, expire_on_commit=False
    )

    def opened(session: Session, _transaction: object, _connection: object) -> None:
        assert isinstance(session, RecordingSession)
        sessions.append(session)

    event.listen(factory, "after_begin", opened)
    workflows = WorkflowService(session_maker=factory)

    def generate(**_kwargs: object) -> Generator[str]:
        assert sessions
        assert all(session.closed for session in sessions)

        def events() -> Generator[str]:
            assert all(session.closed for session in sessions)
            yield "data: ready\n\n"

        return events()

    generator = create_autospec(AppGenerateService, spec_set=True)
    generator.generate_workflow_stream.side_effect = generate
    debug = create_autospec(TriggerDebugService, instance=True, spec_set=True)
    gateway = WorkflowRuntimeGateway(
        trigger_debug=lambda: debug,
        runtime=build_workflow_execution_dependencies(factory, retrieval=make_knowledge_retriever()),
        session_factory=factory,
        workflows=workflows,
        definitions=WorkflowDefinitionRepository(session_factory=factory),
        reservations=WorkflowDebugReservationRepository(factory),
        executions=WorkflowNodeExecutionRepository(factory),
        generator=generator,
        tasks=AppTaskControlService(
            redis_client=create_autospec(RedisClientWrapper, instance=True, spec_set=True),
        ),
        file_access=DatabaseFileAccessController(),
        variables=workflow_variables,
    )
    return gateway, sessions


def test_generate_closes_session_before_stream_is_consumed(
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
) -> None:
    gateway, sessions = runtime
    stream = gateway.generate(CONTEXT, "app-1", {}, root_node_id=None, workflow=None)
    assert all(session.closed for session in sessions)
    assert list(stream) == ["data: ready\n\n"]


def test_stop_scopes_task_to_the_requested_app(
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway, _ = runtime
    stop = create_autospec(gateway._tasks.stop_workflow_task, return_value=True)
    monkeypatch.setattr(gateway._tasks, "stop_workflow_task", stop)

    gateway.stop(CONTEXT, "app-1", "task-1")

    stop.assert_called_once_with(
        tenant_id="tenant-1",
        app_id="app-1",
        task_id="task-1",
        app_mode=AppMode.WORKFLOW,
        owner=None,
    )


def test_trigger_poll_runs_outside_database_session(
    sqlite_session_factory: sessionmaker[Session],
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, sessions = runtime
    with sqlite_session_factory.begin() as session:
        draft = session.scalar(select(Workflow).where(Workflow.version == "draft"))
        assert draft is not None
        draft.graph = json.dumps(
            {"nodes": [{"id": "node", "data": {"type": "trigger-webhook", "title": "Webhook"}}], "edges": []}
        )

    class Poller:
        def poll(self) -> TriggerDebugEvent:
            assert sessions
            assert all(session.closed for session in sessions)
            return TriggerDebugEvent(node_id="node", workflow_args={"inputs": {}})

    monkeypatch.setattr(gateway._trigger_debug(), "poll", lambda **_kwargs: Poller().poll())
    result = gateway.poll_trigger(CONTEXT, "app-1", ["node"], single_node=False, select_all=False)
    assert result is not None
    assert result.node_id == "node"


def test_schedule_single_node_does_not_poll(
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, _ = runtime
    with sqlite_session_factory.begin() as session:
        workflow = session.scalar(select(Workflow).where(Workflow.version == "draft"))
        assert workflow is not None
        workflow.graph = json.dumps({"nodes": [{"id": "timer", "data": {"type": "trigger-schedule"}}], "edges": []})

    def unexpected(**_kwargs: object) -> None:
        pytest.fail("schedule single-step must not wait for an event")

    monkeypatch.setattr(gateway._trigger_debug(), "poll", unexpected)
    result = gateway.poll_trigger(CONTEXT, "app-1", ["timer"], single_node=True, select_all=False)
    assert result is not None
    assert result.workflow_args == {}


def test_node_response_materializes_actor_extras_and_offload_flags(
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway, sessions = runtime
    execution = WorkflowNodeExecutionModel(
        id="execution",
        tenant_id="tenant-1",
        app_id="app-1",
        node_id="node",
        node_type="start",
        created_by="account-1",
        created_by_role=CreatorUserRole.ACCOUNT,
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        inputs='{"query":"value"}',
        outputs="{}",
        execution_metadata=None,
    )
    execution.offload_data = []
    monkeypatch.setattr(gateway._workflows, "run_draft_workflow_node", lambda **_kwargs: execution)

    def extras(_execution: WorkflowNodeExecutionModel, *, tool_providers: ToolProviderIcons) -> dict[str, object]:
        assert tool_providers is gateway._runtime.tool_providers
        assert all(session.closed for session in sessions)
        return {}

    monkeypatch.setattr("services.workflow.runtime_gateway.node_execution_extras", extras)
    result = gateway.run_node(CONTEXT, "app-1", "node", {"inputs": {}}, include_details=True, workflow=None)
    assert all(session.closed for session in sessions)
    response = WorkflowRunNodeExecutionResponse.model_validate(result).model_dump(mode="json")
    assert response["inputs"] == {"query": "value"}
    assert response["created_by_account"]["id"] == "account-1"
    assert response["extras"] == {}
    assert response["inputs_truncated"] is False
    raw = gateway.run_node(CONTEXT, "app-1", "node", {"inputs": {}}, include_details=False, workflow=None)
    assert raw["inputs"] == '{"query":"value"}'
    assert raw["offload_data"] == []
    assert "created_by_account" not in raw


class _Topic:
    def publish(self, payload: bytes) -> None:
        pass


@pytest.fixture
def agent_runtime(
    runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
    sqlite_session_factory: sessionmaker[Session],
) -> tuple[WorkflowRuntimeGateway, list[RecordingSession]]:
    from enums.agent import WorkflowAgentBindingType
    from models.agent import Agent, AgentConfigSnapshot, AgentScope, AgentSource, AgentStatus, WorkflowAgentNodeBinding
    from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig

    with sqlite_session_factory.begin() as session:
        draft = session.scalar(select(Workflow).where(Workflow.version == "draft"))
        assert draft is not None
        draft.graph = json.dumps(
            {
                "nodes": [
                    {"id": "trigger", "data": {"type": "trigger-plugin"}},
                    {"id": "agent-node", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}},
                ],
                "edges": [],
            }
        )
        session.add(
            Agent(
                id="agent-1",
                tenant_id="tenant-1",
                name="Inline",
                scope=AgentScope.WORKFLOW_ONLY,
                source=AgentSource.WORKFLOW,
                status=AgentStatus.ACTIVE,
            )
        )
        for number in (1, 2):
            session.add(
                AgentConfigSnapshot(
                    id=f"soul-{number}",
                    tenant_id="tenant-1",
                    agent_id="agent-1",
                    version=number,
                    config_snapshot=AgentSoulConfig(prompt={"system_prompt": f"Soul {number}"}),
                )
            )
        session.add(
            WorkflowAgentNodeBinding(
                id="binding",
                tenant_id="tenant-1",
                app_id="app-1",
                workflow_id=draft.id,
                workflow_version="draft",
                node_id="agent-node",
                agent_id="agent-1",
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                current_snapshot_id="soul-1",
                node_job_config=WorkflowNodeJobConfig(workflow_prompt="Job A"),
            )
        )

    return runtime


@pytest.mark.parametrize("rejection", ["expired", "claimed", "paused", "tenant", "app", "workflow", "mode", "actor"])
def test_rejected_debug_handoff_only_notifies_owned_expired_stream(
    agent_runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    rejection: str,
) -> None:
    from datetime import timedelta

    from core.app.entities.app_invoke_entities import InvokeFrom
    from graphon.enums import WorkflowExecutionStatus
    from libs.datetime_utils import naive_utc_now
    from models.workflow import WorkflowRun
    from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
    from tasks.app_generate import workflow_execute_task as task_module

    gateway, sessions = agent_runtime
    _, snapshot = gateway._reservations.reserve_trigger_debug(CONTEXT, "app-1")
    assert snapshot.execution_id is not None
    app, actor, workflow = gateway._definitions.debug_context(CONTEXT, "app-1", workflow_id=None, snapshot=snapshot)
    params = task_module.AppExecutionParams.new(
        app_model=app,
        workflow=workflow,
        user=actor,
        args={},
        invoke_from=InvokeFrom.DEBUGGER,
        workflow_run_id=snapshot.execution_id,
        workflow_snapshot=snapshot,
    )
    with sqlite_session_factory.begin() as session:
        run = session.get(WorkflowRun, snapshot.execution_id)
        reservation = debug_lease(session, snapshot.execution_id)
        assert run is not None
        assert reservation is not None
        if rejection in ("claimed", "paused"):
            WorkflowDebugReservationRepository.claim(session, run, naive_utc_now())
            if rejection == "paused":
                run.status = WorkflowExecutionStatus.PAUSED
        set_debug_deadline(session, snapshot.execution_id, naive_utc_now() - timedelta(seconds=30))
    if rejection in ("tenant", "app", "workflow"):
        params = params.model_copy(update={f"{rejection}_id": "wrong-owner"})
    elif rejection == "actor":
        params = params.model_copy(update={"user": task_module._Account(user_id="other")})
    elif rejection == "mode":
        params = params.model_copy(update={"invoke_from": InvokeFrom.SERVICE_API})
    topic = create_autospec(_Topic, instance=True)

    def publish(_payload: bytes) -> None:
        assert all(session.closed and not session.in_transaction() for session in sessions)

    topic.publish.side_effect = publish
    get_topic = create_autospec(task_module.MessageBasedAppGenerator.get_response_topic, return_value=topic)
    monkeypatch.setattr(task_module.MessageBasedAppGenerator, "get_response_topic", get_topic)
    finish = create_autospec(task_module.WorkflowExecutionWriteRepository.finish)
    monkeypatch.setattr(task_module.WorkflowExecutionWriteRepository, "finish", finish)
    runner = task_module._AppRunner(gateway._sessions, params, knowledge_retrieval=gateway._runtime.retrieval)
    engine = create_autospec(runner._run_app)
    monkeypatch.setattr(runner, "_run_app", engine)
    with pytest.raises(
        ValueError,
        match=(
            r"Trigger debug reservation (?:expired before worker startup|was already claimed)"
            r"|Workflow snapshot does not belong to this debugger invocation"
        ),
    ):
        runner.run()
    engine.assert_not_called()
    finish.assert_not_called()
    if rejection == "expired":
        payloads = [json.loads(call.args[0]) for call in topic.publish.call_args_list]
        assert [payload["event"] for payload in payloads] == ["workflow_started", "workflow_finished"]
        assert payloads[-1]["data"]["status"] == "failed"
        assert payloads[-1]["workflow_run_id"] == snapshot.execution_id
        assert "expired before worker startup" in payloads[-1]["data"]["error"]
    else:
        get_topic.assert_not_called()
    with sqlite_session_factory() as session:
        run = session.get(WorkflowRun, snapshot.execution_id)
        assert run is not None
        assert run.status == (
            WorkflowExecutionStatus.PAUSED if rejection == "paused" else WorkflowExecutionStatus.RUNNING
        )


@pytest.mark.parametrize("outcome", ["succeeded", "failed", "stopped", "partial-succeeded"])
@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_completed_debug_redelivery_replays_persisted_outcome_without_execution_or_cleanup(
    agent_runtime: tuple[WorkflowRuntimeGateway, list[RecordingSession]],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    cleanup_fails: bool,
) -> None:
    from core.app.entities.app_invoke_entities import InvokeFrom
    from core.app.entities.task_entities import WorkflowFinishStreamResponse
    from graphon.enums import WorkflowExecutionStatus
    from models.agent import Agent, AgentStatus, WorkflowAgentNodeBinding
    from models.workflow import WorkflowRun
    from tasks.app_generate import workflow_execute_task as task_module

    status = WorkflowExecutionStatus(outcome)
    gateway, sessions = agent_runtime
    _, snapshot = gateway._reservations.reserve_trigger_debug(CONTEXT, "app-1")
    assert snapshot.execution_id is not None
    app, actor, workflow = gateway._definitions.debug_context(CONTEXT, "app-1", workflow_id=None, snapshot=snapshot)
    params = task_module.AppExecutionParams.new(
        app_model=app,
        workflow=workflow,
        user=actor,
        args={},
        invoke_from=InvokeFrom.DEBUGGER,
        workflow_run_id=snapshot.execution_id,
        workflow_snapshot=snapshot,
    )
    with sqlite_session_factory.begin() as session:
        binding = session.get(WorkflowAgentNodeBinding, "binding")
        assert binding is not None
        session.delete(binding)

    engine_calls: list[str] = []
    cleanup_calls: list[set[str]] = []
    received: list[bytes] = []
    execution_error = None if status == WorkflowExecutionStatus.SUCCEEDED else "Actual engine outcome"

    def execute(_runner: task_module._AppRunner, **_kwargs: object) -> Generator[dict[str, object]]:
        engine_calls.append(params.workflow_run_id)
        yield {"event": "workflow_started"}
        with sqlite_session_factory.begin() as session:
            run = session.get(WorkflowRun, params.workflow_run_id)
            assert run is not None
            run.outputs = json.dumps({"answer": "stored output"})
            run.error = execution_error
            run.elapsed_time = 1.5
            run.total_tokens = 42
            run.total_steps = 3
        yield {"event": "workflow_finished", "data": {"status": status.value}}

    def collect(*, purge_agent_ids: Iterable[str], **_kwargs: object) -> None:
        cleanup_calls.append(set(purge_agent_ids))
        if cleanup_fails:
            raise RuntimeError("Cleanup broker unavailable")

    class Topic:
        def publish(self, payload: bytes) -> None:
            assert all(session.closed and not session.in_transaction() for session in sessions)
            received.append(payload)

    monkeypatch.setattr(task_module._AppRunner, "_run_app", execute)
    monkeypatch.setattr(task_module.MessageBasedAppGenerator, "get_response_topic", lambda *_args: Topic())
    monkeypatch.setattr("extensions.application_services.agent_retirement.enqueue_agent_resource_collection", collect)
    with Flask(__name__).app_context():
        assert (
            task_module._AppRunner(gateway._sessions, params, knowledge_retrieval=gateway._runtime.retrieval).run()
            is None
        )
    assert [json.loads(payload)["event"] for payload in received] == ["workflow_started", "workflow_finished"]
    assert engine_calls == [snapshot.execution_id]
    assert cleanup_calls == [{"agent-1"}]
    with sqlite_session_factory() as session:
        run = session.get(WorkflowRun, snapshot.execution_id)
        agent = session.get(Agent, "agent-1")
        assert run is not None
        assert run.status == status
        assert agent is not None
        assert agent.status == AgentStatus.ARCHIVED
        assert (debug_lease(session, snapshot.execution_id) is not None) == cleanup_fails
        persisted = run.to_dict()

    received.clear()
    # The delivery boundary deserializes a fresh copy of the original task payload.
    for _ in range(2):
        redelivery = task_module.AppExecutionParams.model_validate_json(params.model_dump_json())
        assert (
            task_module._AppRunner(gateway._sessions, redelivery, knowledge_retrieval=gateway._runtime.retrieval).run()
            is None
        )
    assert [json.loads(payload)["event"] for payload in received] == ["workflow_finished", "workflow_finished"]
    for payload in received:
        replay = WorkflowFinishStreamResponse.model_validate_json(payload)
        assert replay.workflow_run_id == snapshot.execution_id
        assert replay.data.status == status
        assert replay.data.error == execution_error
        assert replay.data.outputs == {"answer": "stored output"}
        assert replay.data.elapsed_time == 1.5
        assert replay.data.total_steps == 3
        assert replay.data.total_tokens == 42

    blocking = params.model_copy(update={"streaming": False})
    with pytest.raises(ValueError, match="does not belong"):
        task_module._AppRunner(gateway._sessions, blocking, knowledge_retrieval=gateway._runtime.retrieval).run()
    assert len(received) == 2
    assert engine_calls == [snapshot.execution_id]
    assert cleanup_calls == [{"agent-1"}]
    with sqlite_session_factory() as session:
        run = session.get(WorkflowRun, snapshot.execution_id)
        assert run is not None
        assert run.to_dict() == persisted
        assert (debug_lease(session, snapshot.execution_id) is not None) == cleanup_fails
