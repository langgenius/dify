"""Unit tests for production App and native Roster Agent run recency collection entry points."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

import services.app_generate_service as ags_module
import tasks.async_workflow_tasks as async_workflow_tasks_module
from core.app.apps.agent_app.app_generator import AgentAppGenerator
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.workflow.nodes.agent_v2.agent_node import DifyAgentNode
from core.workflow.nodes.agent_v2.entities import DifyAgentNodeData
from core.workflow.workflow_tool_container_handler import WorkflowToolContainerHandler
from core.workflow.workflow_tool_container_types import WorkflowToolContainerPayload
from graphon.engine.frame import FrameRegistry
from graphon.runtime import InitParams
from graphon.runtime.container_state import CustomContainerRunState
from models.account import Account
from models.agent import (
    Agent,
    AgentConfigVersionKind,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
)
from models.enums import WorkflowTriggerStatus
from models.model import App, AppMode
from services.app_generate_service import AppGenerateService
from services.entities.message_entities import MessageAccount
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.message_more_like_this_generator import MessageMoreLikeThisGenerator
from services.message_more_like_this_service import MoreLikeThisSource
from services.plugin.app_invocation import PluginAppInvocationService
from services.trigger.execution_gateway import WorkflowTriggerExecutionGateway
from services.trigger.execution_store import TriggerExecution
from services.workflow.entities import WorkflowTaskData


class _SpyRecorder:
    def __init__(self) -> None:
        self.app_runs: list[tuple[str, str]] = []
        self.agent_runs: list[tuple[str, str]] = []

    def record_app(self, tenant_id: str, app_id: str) -> None:
        self.app_runs.append((tenant_id, app_id))

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None:
        self.agent_runs.append((tenant_id, agent_id))


def _app(
    *,
    mode: AppMode = AppMode.CHAT,
    is_universal: bool = False,
) -> App:
    app = App(
        tenant_id=str(uuid4()),
        name="Test App",
        mode=mode,
        enable_site=True,
        enable_api=True,
        is_universal=is_universal,
    )
    app.id = str(uuid4())
    return app


def _account() -> Account:
    account = Account(name="Alice", email="alice@example.com")
    account.id = str(uuid4())
    return account


@pytest.mark.parametrize(
    "invoke_from",
    [
        InvokeFrom.SERVICE_API,
        InvokeFrom.OPENAPI,
        InvokeFrom.WEB_APP,
        InvokeFrom.EXPLORE,
        InvokeFrom.TRIGGER,
    ],
)
def test_app_generate_service_records_production_ordinary_apps(
    monkeypatch: pytest.MonkeyPatch,
    invoke_from: InvokeFrom,
) -> None:
    recorder = _SpyRecorder()
    service = AppGenerateService(
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    app = _app(mode=AppMode.CHAT)
    monkeypatch.setattr(service, "_run_with_guardrails", lambda **_kwargs: {"ok": True})

    result = service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=invoke_from,
        session=MagicMock(spec=Session),
        streaming=False,
    )

    assert result == {"ok": True}
    assert recorder.app_runs == [(app.tenant_id, app.id)]
    assert recorder.agent_runs == []


@pytest.mark.parametrize(
    ("invoke_from", "record_run_start", "is_universal", "mode"),
    [
        (InvokeFrom.DEBUGGER, True, False, AppMode.CHAT),
        (InvokeFrom.VALIDATION, True, False, AppMode.WORKFLOW),
        (InvokeFrom.PUBLISHED_PIPELINE, True, False, AppMode.WORKFLOW),
        (InvokeFrom.EXPLORE, False, False, AppMode.CHAT),  # Trial opt-out
        (InvokeFrom.SERVICE_API, True, True, AppMode.CHAT),  # Universal App
        (InvokeFrom.SERVICE_API, True, False, AppMode.AGENT),  # Runtime App row for Agent
    ],
)
def test_app_generate_service_excludes_non_production_universal_and_agent_runtime_apps(
    monkeypatch: pytest.MonkeyPatch,
    invoke_from: InvokeFrom,
    record_run_start: bool,
    is_universal: bool,
    mode: AppMode,
) -> None:
    recorder = _SpyRecorder()
    service = AppGenerateService(
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    app = _app(mode=mode, is_universal=is_universal)
    monkeypatch.setattr(service, "_run_with_guardrails", lambda **_kwargs: {"ok": True})

    service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=invoke_from,
        record_run_start=record_run_start,
        session=MagicMock(spec=Session),
        streaming=False,
    )

    assert recorder.app_runs == []
    assert recorder.agent_runs == []


def test_app_generate_service_does_not_record_when_guardrails_reject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _SpyRecorder()
    service = AppGenerateService(
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    app = _app(mode=AppMode.CHAT)

    def _reject(**_kwargs: object) -> object:
        raise RuntimeError("rate limited")

    monkeypatch.setattr(service, "_run_with_guardrails", _reject)

    with pytest.raises(RuntimeError, match="rate limited"):
        service.generate(
            app_model=app,
            user=_account(),
            args={"inputs": {}, "query": "hi"},
            invoke_from=InvokeFrom.SERVICE_API,
            session=MagicMock(spec=Session),
            streaming=False,
        )

    assert recorder.app_runs == []


def test_app_generate_service_passes_roster_callback_for_agent_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _SpyRecorder()
    service = AppGenerateService(
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    app = _app(mode=AppMode.AGENT)
    captured_callbacks: list[object] = []

    class _FakeRateLimit:
        def generate(self, data: object, _request_id: str) -> object:
            return data

    class _FakeAgentGen:
        @staticmethod
        def convert_to_event_stream(data: object) -> object:
            return data

        def generate(self, **kwargs: object) -> object:
            captured_callbacks.append(kwargs.get("on_roster_agent_run"))
            return {"ok": True}

    monkeypatch.setattr(ags_module, "AgentAppGenerator", _FakeAgentGen)
    monkeypatch.setattr(
        service,
        "_run_with_guardrails",
        lambda *, action, **_kwargs: action(_FakeRateLimit(), "req-1"),
    )

    service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=InvokeFrom.SERVICE_API,
        session=MagicMock(spec=Session),
        streaming=True,
    )
    service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=InvokeFrom.EXPLORE,
        record_run_start=False,
        session=MagicMock(spec=Session),
        streaming=True,
    )
    service.generate(
        app_model=app,
        user=_account(),
        args={"inputs": {}, "query": "hi"},
        invoke_from=InvokeFrom.DEBUGGER,
        session=MagicMock(spec=Session),
        streaming=True,
    )

    assert captured_callbacks[0] == recorder.record_roster_agent
    assert captured_callbacks[1] is None
    assert captured_callbacks[2] is None
    assert recorder.app_runs == []


@pytest.mark.parametrize(
    ("agent_kind", "scope", "status", "version_kind", "expected"),
    [
        (AgentKind.DIFY_AGENT, AgentScope.ROSTER, AgentStatus.ACTIVE, AgentConfigVersionKind.SNAPSHOT, True),
        (AgentKind.DIFY_AGENT, AgentScope.ROSTER, AgentStatus.ACTIVE, AgentConfigVersionKind.DRAFT, False),
        (AgentKind.EXTERNAL_A2A, AgentScope.ROSTER, AgentStatus.ACTIVE, AgentConfigVersionKind.SNAPSHOT, False),
        (AgentKind.DIFY_AGENT, AgentScope.WORKFLOW_ONLY, AgentStatus.ACTIVE, AgentConfigVersionKind.SNAPSHOT, False),
        (AgentKind.DIFY_AGENT, AgentScope.ROSTER, AgentStatus.ARCHIVED, AgentConfigVersionKind.SNAPSHOT, False),
    ],
)
def test_agent_app_generator_invokes_callback_only_for_eligible_published_roster_agent(
    monkeypatch: pytest.MonkeyPatch,
    agent_kind: AgentKind,
    scope: AgentScope,
    status: AgentStatus,
    version_kind: AgentConfigVersionKind,
    expected: bool,
) -> None:
    app = _app(mode=AppMode.AGENT)
    agent = Agent(
        tenant_id=app.tenant_id,
        name="Roster Agent",
        source=AgentSource.AGENT_APP,
        agent_kind=agent_kind,
        scope=scope,
        status=status,
    )
    agent.id = str(uuid4())
    recorded: list[tuple[str, str]] = []

    gen = AgentAppGenerator()
    monkeypatch.setattr(gen, "_resolve_agent", lambda *_a, **_kw: (agent, "snap-1", version_kind, MagicMock()))
    monkeypatch.setattr(
        "core.app.apps.agent_app.app_generator.AgentAppConfigManager.get_app_config",
        lambda **_kw: SimpleNamespace(variables=[], app_model_config_dict={}),
    )
    monkeypatch.setattr(
        "core.app.apps.agent_app.app_generator.ModelConfigConverter.convert",
        lambda _cfg: MagicMock(),
    )
    monkeypatch.setattr(
        "core.app.apps.agent_app.app_generator.create_trace_scope",
        lambda **_kw: MagicMock(),
    )
    monkeypatch.setattr(
        "core.app.apps.agent_app.app_generator.AgentAppGenerateEntity",
        lambda **kw: SimpleNamespace(**kw),
    )
    monkeypatch.setattr(gen, "_prepare_user_inputs", lambda **_kw: {})
    monkeypatch.setattr(
        gen,
        "_init_generate_records",
        lambda *_args, **_kwargs: (
            SimpleNamespace(id="conv-1", mode=AppMode.AGENT),
            SimpleNamespace(id="msg-1"),
        ),
    )

    class _FakeThread:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def start(self) -> None:
            pass

    monkeypatch.setattr("core.app.apps.agent_app.app_generator.threading.Thread", _FakeThread)
    monkeypatch.setattr(gen, "_handle_response", lambda **_kw: iter([]))
    monkeypatch.setattr(
        "core.app.apps.agent_app.app_generator.AgentAppGenerateResponseConverter.convert",
        lambda **_kw: {"ok": True},
    )

    flask_app = Flask("test-agent-app-gen")
    with flask_app.app_context():
        gen.generate(
            app_model=app,
            user=_account(),
            args={"inputs": {}, "query": "hello"},
            invoke_from=InvokeFrom.SERVICE_API,
            session=MagicMock(spec=Session),
            streaming=True,
            on_roster_agent_run=lambda t, a: recorded.append((t, a)),
        )

    assert recorded == ([(app.tenant_id, agent.id)] if expected else [])


def test_trigger_execution_gateway_records_app_run(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _SpyRecorder()
    app = _app(mode=AppMode.WORKFLOW)
    workflow = SimpleNamespace(created_by="user-1")
    actor = _account()

    class _FakeModels:
        def get_execution_models(self, _execution: TriggerExecution) -> tuple[App, SimpleNamespace, Account]:
            return app, workflow, actor

    class _FakeGenerator:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def generate(self, **_kwargs: object) -> dict[str, object]:
            return {"ok": True}

    monkeypatch.setattr("services.trigger.execution_gateway.WorkflowAppGenerator", _FakeGenerator)
    gateway = WorkflowTriggerExecutionGateway(
        models=_FakeModels(),  # type: ignore[arg-type]
        logs=MagicMock(),
        session_factory=MagicMock(spec=sessionmaker),
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    execution = SimpleNamespace(
        data=SimpleNamespace(inputs={}, files=[], trigger_from="webhook", root_node_id=None),
        log=SimpleNamespace(id="log-1"),
    )

    gateway.run(execution, datetime(2026, 12, 1, 12, 0, 0))  # type: ignore[arg-type]
    assert recorder.app_runs == [(app.tenant_id, app.id)]


def test_async_workflow_task_records_app_run(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _SpyRecorder()
    app = _app(mode=AppMode.WORKFLOW)
    workflow = SimpleNamespace(created_by="user-1")
    actor = _account()
    trigger_log = SimpleNamespace(
        id="log-1",
        status=WorkflowTriggerStatus.QUEUED,
        workflow_run_id=None,
    )
    session = MagicMock()

    @contextmanager
    def _create_session() -> Generator[MagicMock]:
        yield session

    @contextmanager
    def _hold_lease(_log_id: str) -> Generator[SimpleNamespace]:
        yield SimpleNamespace(renew=lambda: True)

    class _FakeLogRepo:
        def __init__(self, _session: object) -> None:
            pass

        def get_by_id(self, _log_id: str) -> object:
            return trigger_log

        def claim_for_execution(self, **_kwargs: object) -> object:
            return trigger_log

        def lock_for_execution_update(self, **_kwargs: object) -> object:
            return SimpleNamespace(status=WorkflowTriggerStatus.SUCCEEDED)

        def update(self, _log: object) -> None:
            pass

    class _FakeExecRepo:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def execution_from_log(self, _log: object) -> object:
            return SimpleNamespace(
                data=SimpleNamespace(
                    app_id=app.id,
                    tenant_id=app.tenant_id,
                    workflow_id=str(uuid4()),
                    root_node_id="start",
                    inputs={},
                    files=[],
                    trigger_from="schedule",
                )
            )

        def get_execution_models(self, _execution: object) -> tuple[App, SimpleNamespace, Account]:
            return app, workflow, actor

    class _FakeGenerator:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def generate(self, **_kwargs: object) -> None:
            pass

    class _FakePostLayer:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def publish_pending_terminal(self) -> None:
            pass

    monkeypatch.setattr(async_workflow_tasks_module.session_factory, "create_session", _create_session)
    monkeypatch.setattr(async_workflow_tasks_module.session_factory, "get_session_maker", lambda: MagicMock())
    monkeypatch.setattr(async_workflow_tasks_module, "_hold_workflow_execution", _hold_lease)
    monkeypatch.setattr(async_workflow_tasks_module, "SQLAlchemyWorkflowTriggerLogRepository", _FakeLogRepo)
    monkeypatch.setattr(async_workflow_tasks_module, "SQLAlchemyWorkflowTriggerExecutionRepository", _FakeExecRepo)
    monkeypatch.setattr(async_workflow_tasks_module, "WorkflowAppGenerator", _FakeGenerator)
    monkeypatch.setattr(async_workflow_tasks_module, "TriggerPostLayer", _FakePostLayer)

    async_workflow_tasks_module._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id="log-1"),
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )

    assert recorder.app_runs == [(app.tenant_id, app.id)]


def test_plugin_app_invocation_records_app_run(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _SpyRecorder()
    app = _app(mode=AppMode.COMPLETION)
    end_user = SimpleNamespace(id="eu-1")

    service = PluginAppInvocationService(
        session_factory=MagicMock(spec=sessionmaker),
        execution_driver=MagicMock(),
        end_users=SimpleNamespace(get_or_create_end_user=lambda *_a: end_user),  # type: ignore[arg-type]
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    monkeypatch.setattr(service, "_get_app", lambda _app_id, _tenant_id: app)
    monkeypatch.setattr(service, "invoke_completion_app", lambda *_a: {"answer": "ok"})

    result = service.invoke_app(
        app_id=app.id,
        user_id="",
        tenant_id=app.tenant_id,
        conversation_id=None,
        query=None,
        stream=False,
        inputs={},
        files=[],
        session=MagicMock(spec=Session),
    )

    assert result == {"answer": "ok"}
    assert recorder.app_runs == [(app.tenant_id, app.id)]


def test_message_more_like_this_generator_records_app_run(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _SpyRecorder()
    tenant_id = str(uuid4())
    app_id = str(uuid4())

    class _FakeCompletionGen:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def generate_from_entity(self, _entity: object, **_kwargs: object) -> dict[str, object]:
            return {"answer": "more"}

    monkeypatch.setattr(
        "services.message_more_like_this_generator.CompletionAppConfigManager.get_app_config_from_dict",
        lambda **_kw: MagicMock(),
    )
    monkeypatch.setattr(
        "services.message_more_like_this_generator.ModelConfigConverter.convert",
        lambda _cfg: MagicMock(),
    )
    monkeypatch.setattr(
        "services.message_more_like_this_generator.CompletionAppGenerateEntity",
        lambda **kw: SimpleNamespace(**kw),
    )
    monkeypatch.setattr(
        "services.message_more_like_this_generator.CompletionAppGenerator",
        _FakeCompletionGen,
    )
    monkeypatch.setattr("services.message_more_like_this_generator.db.session.remove", lambda: None)

    generator = MessageMoreLikeThisGenerator(
        session_factory=MagicMock(spec=sessionmaker),
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        run_recency=recorder,
    )
    source = MoreLikeThisSource(
        app_id=app_id,
        tenant_id=tenant_id,
        query="hello",
        inputs={},
        files=(),
        current_feature_config='{"enabled": true}',
        historical_model_config_id="cfg-1",
    )

    flask_app = Flask("test-more-like-this")
    with flask_app.app_context():
        result = generator.generate(
            source=source,
            actor=MessageAccount(account_id="acc-1"),
            model_config={},
            streaming=False,
        )

    assert result == {"answer": "more"}
    assert recorder.app_runs == [(tenant_id, app_id)]


@pytest.mark.parametrize(
    ("invoke_from", "capture_eval", "binding_type", "agent_kind", "scope", "status", "expected"),
    [
        (
            InvokeFrom.SERVICE_API,
            False,
            WorkflowAgentBindingType.ROSTER_AGENT,
            AgentKind.DIFY_AGENT,
            AgentScope.ROSTER,
            AgentStatus.ACTIVE,
            True,
        ),
        (
            InvokeFrom.DEBUGGER,
            False,
            WorkflowAgentBindingType.ROSTER_AGENT,
            AgentKind.DIFY_AGENT,
            AgentScope.ROSTER,
            AgentStatus.ACTIVE,
            False,
        ),
        (
            InvokeFrom.SERVICE_API,
            True,  # Evaluation
            WorkflowAgentBindingType.ROSTER_AGENT,
            AgentKind.DIFY_AGENT,
            AgentScope.ROSTER,
            AgentStatus.ACTIVE,
            False,
        ),
        (
            InvokeFrom.SERVICE_API,
            False,
            WorkflowAgentBindingType.INLINE_AGENT,
            AgentKind.DIFY_AGENT,
            AgentScope.WORKFLOW_ONLY,
            AgentStatus.ACTIVE,
            False,
        ),
        (
            InvokeFrom.SERVICE_API,
            False,
            WorkflowAgentBindingType.ROSTER_AGENT,
            AgentKind.EXTERNAL_A2A,
            AgentScope.ROSTER,
            AgentStatus.ACTIVE,
            False,
        ),
        (
            InvokeFrom.SERVICE_API,
            False,
            WorkflowAgentBindingType.ROSTER_AGENT,
            AgentKind.DIFY_AGENT,
            AgentScope.ROSTER,
            AgentStatus.ARCHIVED,
            False,
        ),
    ],
)
def test_dify_agent_node_records_production_roster_agent_after_create_run(
    invoke_from: InvokeFrom,
    capture_eval: bool,
    binding_type: WorkflowAgentBindingType,
    agent_kind: AgentKind,
    scope: AgentScope,
    status: AgentStatus,
    expected: bool,
) -> None:
    tenant_id = str(uuid4())
    agent_id = str(uuid4())
    recorded: list[tuple[str, str]] = []

    dify_ctx = DifyRunContext(
        tenant_id=tenant_id,
        app_id=str(uuid4()),
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=invoke_from,
        capture_agent_evaluation_trace=capture_eval,
    )
    bundle = SimpleNamespace(
        binding=SimpleNamespace(id="bind-1", binding_type=binding_type, node_job_config_dict={}),
        agent=SimpleNamespace(
            id=agent_id,
            agent_kind=agent_kind,
            scope=scope,
            status=status,
            backing_app_id=None,  # Unbacked native Roster Agent
        ),
        snapshot=SimpleNamespace(id="snap-1", home_snapshot_id=None),
    )

    node = DifyAgentNode(
        node_id="agent-node-1",
        data=DifyAgentNodeData(title="Agent", version="2", agent_node_kind="dify_agent"),
        init_params=InitParams(
            workflow_id="wf-1",
            graph_config={"nodes": [], "edges": []},
            run_context={DIFY_RUN_CONTEXT_KEY: dify_ctx.model_dump(mode="json")},
            call_depth=0,
        ),
        runtime_state=SimpleNamespace(variable_pool=MagicMock()),  # type: ignore[arg-type]
        binding_resolver=SimpleNamespace(resolve=lambda **_kw: bundle),  # type: ignore[arg-type]
        runtime_request_builder=SimpleNamespace(  # type: ignore[arg-type]
            build=lambda _ctx: SimpleNamespace(
                request=MagicMock(),
                redacted_request={},
                metadata={},
                available_tools=[],
                tool_labels={},
            )
        ),
        agent_backend_client=SimpleNamespace(  # type: ignore[arg-type]
            create_run=lambda _req: SimpleNamespace(run_id="run-1", status="running")
        ),
        event_adapter=MagicMock(),
        output_adapter=MagicMock(),
        type_checker=MagicMock(),
        failure_orchestrator=MagicMock(),
        session_store=SimpleNamespace(  # type: ignore[arg-type]
            load_existing_node_execution_scope=lambda **_kw: None,
            load_or_create_node_execution_session=lambda _scope, **_kw: SimpleNamespace(
                binding_id="wb-1",
                backend_binding_ref="ref-1",
                session_snapshot=None,
            ),
        ),
        record_roster_agent_run=lambda t, a: recorded.append((t, a)),
    )
    node.bind_execution_id("exec-1")
    node.runtime_state.variable_pool.get.return_value = None  # type: ignore[attr-defined]
    node._build_evaluation_trace_collector = lambda **_kw: None  # type: ignore[method-assign]

    def _stop_stream(*_args: object, **_kwargs: object) -> Generator[object]:
        raise RuntimeError("stop-after-create-run")
        yield  # pragma: no cover

    node._consume_event_stream = _stop_stream  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="stop-after-create-run"):
        list(node._run_inner(inputs={}, process_data={}, metadata={}))

    assert recorded == ([(tenant_id, agent_id)] if expected else [])


@pytest.mark.parametrize(
    ("invoke_from", "capture_eval", "is_resume", "expected"),
    [
        (InvokeFrom.SERVICE_API, False, False, True),
        (InvokeFrom.SERVICE_API, False, True, False),
        (InvokeFrom.DEBUGGER, False, False, False),
        (InvokeFrom.SERVICE_API, True, False, False),
    ],
)
def test_workflow_tool_container_handler_records_initial_production_child_app(
    monkeypatch: pytest.MonkeyPatch,
    invoke_from: InvokeFrom,
    capture_eval: bool,
    is_resume: bool,
    expected: bool,
) -> None:
    tenant_id = str(uuid4())
    child_app_id = str(uuid4())
    child_wf_id = str(uuid4())
    recorded: list[tuple[str, str]] = []

    run_context = DifyRunContext(
        tenant_id=tenant_id,
        app_id=str(uuid4()),
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=invoke_from,
        capture_agent_evaluation_trace=capture_eval,
    )
    parent_node = SimpleNamespace(
        workflow_id=str(uuid4()),
        run_context={DIFY_RUN_CONTEXT_KEY: run_context},
    )
    parent_factory = SimpleNamespace(knowledge_retrieval=MagicMock())
    parent_frame = SimpleNamespace(
        graph=SimpleNamespace(nodes={"tool-1": parent_node}, node_factory=parent_factory),
        state=SimpleNamespace(
            start_at=0.0,
            graph_execution=SimpleNamespace(
                get_or_create_node_execution=lambda **_kw: SimpleNamespace(execution_id="e1")
            ),
        ),
    )

    frame_registry = MagicMock(spec=FrameRegistry)
    frame_registry.__getitem__.return_value = parent_frame
    frame_registry.create.return_value = SimpleNamespace(frame_id="child-frame")

    source = SimpleNamespace(app_id=child_app_id, workflow_id=child_wf_id, graph_config={"nodes": []})
    handler = WorkflowToolContainerHandler(
        frame_registry,
        sources={child_wf_id: source},  # type: ignore[dict-item]
        record_app_run=lambda t, a: recorded.append((t, a)),
    )

    class _DummyFactory:
        def __init__(self, **_kw: object) -> None:
            pass

        @classmethod
        def from_graph_init_context(cls, **_kw: object) -> _DummyFactory:
            return cls()

    monkeypatch.setattr("core.workflow.workflow_tool_container_handler.get_default_root_node_id", lambda _cfg: "start")
    monkeypatch.setattr(handler, "_build_variable_pool", lambda **_kw: MagicMock())
    monkeypatch.setattr(handler, "_build_runtime_state", lambda **_kw: MagicMock())
    monkeypatch.setattr("core.workflow.workflow_tool_container_handler.DifyNodeFactory", _DummyFactory)
    monkeypatch.setattr("core.workflow.workflow_tool_container_handler.Graph.init", lambda **_kw: MagicMock())

    run_state = CustomContainerRunState(
        invocation_id="inv-1",
        frame_id="root",
        node_id="tool-1",
        payload="{}",
        started_at=0.0,
    )
    payload = WorkflowToolContainerPayload(
        source_app_id=child_app_id,
        source_workflow_id=child_wf_id,
        source_workflow_version="1",
        call_depth=1,
        inputs_for_log={},
        inputs={},
    )

    handler._create_frame(
        run_state=run_state,
        payload=payload,
        frame_id="child-frame",
        runtime_data=MagicMock() if is_resume else None,
    )

    assert recorded == ([(tenant_id, child_app_id)] if expected else [])
