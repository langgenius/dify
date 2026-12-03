"""Execution-boundary, provenance, and schedule-lock tests for run recency collection."""

from __future__ import annotations

import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from dify_agent.protocol.schemas import RunStartedEvent, RunSucceededEvent, RunSucceededEventData
from dify_agent.protocol.snapshot import SessionSnapshot
from flask import Flask
from redis.exceptions import LockError

from clients.agent_backend import (
    AgentBackendRunEventAdapter,
    AgentBackendRunSucceededInternalEvent,
)
from context.app_run_start import app_run_started, app_start_observer, bind_run_start_recorder, collecting_run_starts
from core.app.apps.agent_app.app_runner import AgentAppRunner
from core.app.entities.app_invoke_entities import InvokeFrom
from core.workflow.nodes.agent_v2.agent_node import DifyAgentNode
from core.workflow.workflow_tool_container_handler import WorkflowToolContainerHandler
from domain.app.run_recency import ResourceKey, ResourceKind, RunStart
from extensions.app_run_start import RUN_START_RECORDER, observe_production_starts
from graphon.engine.frame import FrameRegistry
from graphon.engine_events import GraphRunStartedEvent, NodeRunRetryEvent, NodeRunStartedEvent
from graphon.entities import WorkflowStartReason
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.node_events import NodeRunResult
from models.enums import EndUserType
from models.model import App, AppMode, EndUser
from schedule.flush_app_run_recency_task import FLUSH_LOCK_NAME, flush_app_run_recency
from services.app_generate_service import AppGenerateService
from services.workflow_run_agg import WorkflowRunAgg
from tasks.app_generate.workflow_execute_task import AppExecutionParams

T0 = datetime(2026, 12, 1, 9, 0, 0)


@pytest.mark.parametrize(
    ("invoke_from", "record_run_start", "expected"),
    [
        (InvokeFrom.WEB_APP, True, True),
        (InvokeFrom.SERVICE_API, True, True),
        (InvokeFrom.OPENAPI, True, True),
        (InvokeFrom.EXPLORE, True, True),
        (InvokeFrom.TRIGGER, True, True),
        (InvokeFrom.EXPLORE, False, False),  # Trial opt-out
        (InvokeFrom.DEBUGGER, True, False),
        (InvokeFrom.VALIDATION, True, False),
        (InvokeFrom.PUBLISHED_PIPELINE, True, False),
    ],
)
def test_app_generate_service_binds_observer_only_for_production_provenance(
    monkeypatch: pytest.MonkeyPatch,
    invoke_from: InvokeFrom,
    record_run_start: bool,
    expected: bool,
) -> None:
    app = Flask("test-recency-provenance")
    recorded: list[RunStart] = []
    app.extensions[RUN_START_RECORDER] = recorded.append

    observed: list[bool] = []
    service = AppGenerateService(knowledge_retrieval=MagicMock())
    monkeypatch.setattr(
        service,
        "_run_with_guardrails",
        lambda **_kwargs: observed.append(collecting_run_starts()) or {"ok": True},
    )

    with app.app_context():
        # Even if an outer production observer were bound, a debug/trial call must clear it.
        with bind_run_start_recorder(recorded.append):
            service.generate(
                app_model=MagicMock(spec=App),
                user=MagicMock(),
                args={},
                invoke_from=invoke_from,
                session=MagicMock(),
                streaming=False,
                record_run_start=record_run_start,
            )

    assert observed == [expected]


def test_observe_production_starts_is_inert_when_extension_unregistered() -> None:
    app = Flask("test-unwired-recency")
    with app.app_context(), observe_production_starts(True):
        assert collecting_run_starts() is False
        app_run_started("tenant-1", "app-1", T0)  # Must be a safe no-op


def test_app_execution_params_captures_provenance_bit_at_creation_time() -> None:
    app_model = SimpleNamespace(id="app-1", tenant_id="tenant-1", mode=AppMode.WORKFLOW)
    workflow = SimpleNamespace(id="wf-1")
    end_user = EndUser(tenant_id="tenant-1", app_id="app-1", type=EndUserType.BROWSER, session_id="s-1")
    end_user.id = "eu-1"

    with bind_run_start_recorder(lambda _: None):
        prod_params = AppExecutionParams.new(
            app_model=app_model,  # type: ignore[arg-type]
            workflow=workflow,  # type: ignore[arg-type]
            user=end_user,  # type: ignore[arg-type]
            args={},
            invoke_from=InvokeFrom.WEB_APP,
            streaming=True,
            call_depth=0,
            workflow_run_id="run-1",
        )
    assert prod_params.record_run_start is True

    with bind_run_start_recorder(None):
        debug_params = AppExecutionParams.new(
            app_model=app_model,  # type: ignore[arg-type]
            workflow=workflow,  # type: ignore[arg-type]
            user=end_user,  # type: ignore[arg-type]
            args={},
            invoke_from=InvokeFrom.DEBUGGER,
            streaming=True,
            call_depth=0,
            workflow_run_id="run-2",
        )
    assert debug_params.record_run_start is False


@pytest.mark.parametrize(
    ("first_binding", "reason", "collecting", "expected_count"),
    [
        (True, WorkflowStartReason.INITIAL, True, 1),
        (False, WorkflowStartReason.INITIAL, True, 0),  # Redelivery
        (True, WorkflowStartReason.RESUMPTION, True, 0),  # Resume
        (True, WorkflowStartReason.INITIAL, False, 0),  # Debug/non-production
    ],
)
def test_workflow_run_agg_records_only_first_initial_production_start(
    first_binding: bool,
    reason: WorkflowStartReason,
    collecting: bool,
    expected_count: int,
) -> None:
    started_at = T0 + timedelta(seconds=33, microseconds=444444)
    recorded: list[RunStart] = []

    agg = object.__new__(WorkflowRunAgg)
    agg._run_id = "run-1"
    agg._run_context = SimpleNamespace(tenant_id="tenant-1")  # type: ignore[assignment]
    agg._prepared = SimpleNamespace(  # type: ignore[assignment]
        generate_entity=SimpleNamespace(
            app_config=SimpleNamespace(app_id="app-wf-1"),
            task_id="task-1",
        )
    )
    agg._persistence_layer = SimpleNamespace(  # type: ignore[assignment]
        workflow_execution=SimpleNamespace(started_at=started_at)
    )
    agg._human_input_v2_forms = {}
    agg._published_form_ids = set()
    agg._application_layers = ()
    agg._refresh_form_completions = lambda: None  # type: ignore[method-assign]
    agg._api_run_repository = lambda: SimpleNamespace(  # type: ignore[method-assign,return-value]
        bind_workflow_task=lambda **_: first_binding
    )

    def _events() -> Generator[GraphRunStartedEvent]:
        yield GraphRunStartedEvent(reason=reason)

    agg._entry = SimpleNamespace(run=_events)  # type: ignore[assignment]

    recorder = recorded.append if collecting else None
    with bind_run_start_recorder(recorder):
        emitted = list(agg.iter_events())

    assert len(emitted) == 1
    assert len(recorded) == expected_count
    if expected_count:
        assert recorded[0] == RunStart("tenant-1", ResourceKey(ResourceKind.APP, "app-wf-1"), started_at)


def test_app_start_observer_survives_cross_thread_delivery() -> None:
    """Capturing app_start_observer inside an active context delivers starts from a fresh dispatcher thread."""
    recorded: list[RunStart] = []
    with bind_run_start_recorder(recorded.append):
        observer = app_start_observer("tenant-1", "tool-app-1")
    assert observer is not None

    # Deliver on a brand-new thread with no ContextVar bound (like Graphon's EngineDispatcher).
    started_at = datetime(2026, 12, 1, 10, 5, 0, tzinfo=UTC)
    thread = threading.Thread(target=lambda: observer(started_at))
    thread.start()
    thread.join()

    assert recorded == [RunStart("tenant-1", ResourceKey(ResourceKind.APP, "tool-app-1"), datetime(2026, 12, 1, 10, 5))]


def test_workflow_tool_container_handler_records_root_start_on_dispatcher_thread_and_skips_retries_and_resumes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WorkflowTool child app start records once from dispatcher thread even without an event_listener_factory."""
    recorded: list[RunStart] = []
    source_app_id = str(uuid4())
    source_wf_id = str(uuid4())
    root_node_id = "start-node"

    # Patch DifyNodeFactory / Graph.init so _create_frame only tests observer binding and event dispatch.
    monkeypatch.setattr(
        "core.workflow.workflow_tool_container_handler.DifyNodeFactory.from_graph_init_context",
        lambda **_: MagicMock(),
    )
    monkeypatch.setattr(
        "core.workflow.workflow_tool_container_handler.Graph.init",
        lambda **_: SimpleNamespace(root_node=SimpleNamespace(id=root_node_id)),
    )
    monkeypatch.setattr(
        "core.workflow.workflow_tool_container_handler.get_default_root_node_id",
        lambda _: root_node_id,
    )
    monkeypatch.setattr(
        "core.workflow.workflow_tool_container_handler.resolve_dify_run_context",
        lambda _: SimpleNamespace(
            tenant_id="tenant-1",
            model_copy=lambda update: SimpleNamespace(tenant_id="tenant-1", **update),
        ),
    )

    frame_registry = FrameRegistry()
    parent_frame = SimpleNamespace(
        graph=SimpleNamespace(
            nodes={"tool-node": SimpleNamespace(run_context={}, workflow_id="parent-wf")},
            node_factory=SimpleNamespace(knowledge_retrieval=MagicMock()),
        ),
        state=SimpleNamespace(
            start_at=T0,
            ready_queue=MagicMock(),
            deferred_ready_queue=MagicMock(),
            graph_execution=MagicMock(),
        ),
    )
    frame_registry._frames["root"] = parent_frame  # type: ignore[assignment]
    monkeypatch.setattr(
        frame_registry,
        "create",
        lambda **kwargs: SimpleNamespace(frame_id=kwargs["frame_id"]),
    )

    @contextmanager
    def _exec_ctx() -> Generator[None]:
        with bind_run_start_recorder(recorded.append):
            yield

    source = SimpleNamespace(app_id=source_app_id, workflow_id=source_wf_id, graph_config={"nodes": []})
    handler = WorkflowToolContainerHandler(
        frame_registry,
        sources={source_wf_id: source},  # type: ignore[dict-item]
        event_listener_factory=None,  # Recording must still attach when persistence listener is absent.
        execution_context_factory=_exec_ctx,
    )
    monkeypatch.setattr(handler, "_build_variable_pool", lambda **_: MagicMock())
    monkeypatch.setattr(handler, "_build_runtime_state", lambda **_: MagicMock())

    run_state = SimpleNamespace(frame_id="root", node_id="tool-node", invocation_id="inv-1")
    payload = SimpleNamespace(source_workflow_id=source_wf_id, source_app_id=source_app_id, call_depth=1)

    with _exec_ctx():
        handler._create_frame(
            run_state=run_state,  # type: ignore[arg-type]
            payload=payload,  # type: ignore[arg-type]
            frame_id="child-initial",
            runtime_data=None,
        )
        # Resumed frame (runtime_data is not None) must NOT record a new start.
        handler._create_frame(
            run_state=run_state,  # type: ignore[arg-type]
            payload=payload,  # type: ignore[arg-type]
            frame_id="child-resumed",
            runtime_data=MagicMock(),
        )

    assert "child-initial" in handler._event_listeners
    assert "child-resumed" not in handler._event_listeners

    t_retry = T0 + timedelta(seconds=1)
    t_start = T0 + timedelta(seconds=2)
    t_second = T0 + timedelta(seconds=3)

    retry_event = NodeRunRetryEvent(
        id="exec-1",
        node_id=root_node_id,
        node_type="start",  # type: ignore[arg-type]
        node_title="Start",
        start_at=t_retry,
        error="transient",
        retry_index=1,
        node_run_result=NodeRunResult(
            status=WorkflowNodeExecutionStatus.RETRY,
            process_data={"__dify_workflow_tool_child__": {"frame_id": "child-initial", "container_metadata": {}}},
        ),
    )
    start_event = NodeRunStartedEvent(
        id="exec-1",
        node_id=root_node_id,
        node_type="start",  # type: ignore[arg-type]
        node_title="Start",
        start_at=t_start,
        node_run_result=NodeRunResult(
            status=WorkflowNodeExecutionStatus.RUNNING,
            process_data={"__dify_workflow_tool_child__": {"frame_id": "child-initial", "container_metadata": {}}},
        ),
    )
    second_start_event = NodeRunStartedEvent(
        id="exec-2",
        node_id=root_node_id,
        node_type="start",  # type: ignore[arg-type]
        node_title="Start",
        start_at=t_second,
        node_run_result=NodeRunResult(
            status=WorkflowNodeExecutionStatus.RUNNING,
            process_data={"__dify_workflow_tool_child__": {"frame_id": "child-initial", "container_metadata": {}}},
        ),
    )

    # Deliver events on a fresh dispatcher thread with NO ContextVar set.
    def _dispatch() -> None:
        assert collecting_run_starts() is False
        handler.should_emit(event=retry_event)
        handler.should_emit(event=start_event)
        handler.should_emit(event=second_start_event)

    thread = threading.Thread(target=_dispatch)
    thread.start()
    thread.join()

    assert recorded == [RunStart("tenant-1", ResourceKey(ResourceKind.APP, source_app_id), t_start)]


def test_agent_node_consumes_original_run_started_timestamp_once() -> None:
    """AgentNode stream consumer invokes on_run_started with original event created_at once, even on replay."""
    t_orig = datetime(2026, 12, 1, 11, 0, 0, 123456, tzinfo=UTC)
    t_replay = datetime(2026, 12, 1, 11, 5, 0, tzinfo=UTC)

    events = [
        RunStartedEvent(id="e1", run_id="r1", created_at=t_orig),
        RunStartedEvent(id="e2", run_id="r1", created_at=t_replay),
        RunSucceededEvent(
            id="e3",
            run_id="r1",
            created_at=t_replay,
            data=RunSucceededEventData(output="ok", session_snapshot=SessionSnapshot()),
        ),
    ]

    node = object.__new__(DifyAgentNode)
    node._node_id = "agent-node-1"
    node._is_graph_aborted = lambda: False  # type: ignore[method-assign]
    node._event_adapter = AgentBackendRunEventAdapter()
    node._agent_backend_client = SimpleNamespace(stream_events=lambda *_args, **_kwargs: iter(events))  # type: ignore[assignment]

    seen: list[datetime] = []
    gen = node._read_event_stream(
        "r1",
        inputs={},
        process_data={},
        metadata={},
        stream_text=False,
        projector=None,
        on_run_started=seen.append,
    )
    with pytest.raises(StopIteration) as stop:
        next(gen)
    terminal, exhausted = stop.value.value
    assert isinstance(terminal, AgentBackendRunSucceededInternalEvent)
    assert exhausted is None
    assert seen == [t_orig]


def test_agent_app_runner_run_started_callback_is_one_shot(monkeypatch: pytest.MonkeyPatch) -> None:
    """AgentAppRunner invokes on_run_started once with the original backend event timestamp."""
    t_orig = datetime(2026, 12, 1, 11, 10, 0, 654321, tzinfo=UTC)
    t_dup = datetime(2026, 12, 1, 11, 11, 0, tzinfo=UTC)

    events = [
        RunStartedEvent(id="e1", run_id="r1", created_at=t_orig),
        RunStartedEvent(id="e2", run_id="r1", created_at=t_dup),
        RunSucceededEvent(
            id="e3",
            run_id="r1",
            created_at=t_dup,
            data=RunSucceededEventData(output="done", session_snapshot=SessionSnapshot()),
        ),
    ]

    monkeypatch.setattr("core.app.apps.agent_app.app_runner._AgentProcessRecorder", MagicMock())
    runner = object.__new__(AgentAppRunner)
    runner._agent_backend_client = SimpleNamespace(stream_events=lambda *_args, **_kwargs: iter(events))  # type: ignore[assignment]
    runner._event_adapter = AgentBackendRunEventAdapter()
    runner._text_delta_debounce_seconds = 0.0

    seen: list[datetime] = []
    queue_manager = SimpleNamespace(is_stopped=lambda: False)
    terminal, _ = runner._consume_stream(
        "r1",
        dify_context=MagicMock(),
        message_id="m1",
        queue_manager=queue_manager,  # type: ignore[arg-type]
        query="hi",
        model_name="gpt-4",
        session_scope=MagicMock(),
        binding_id="b1",
        on_run_started=seen.append,
    )
    assert isinstance(terminal, AgentBackendRunSucceededInternalEvent)
    assert seen == [t_orig]


def test_flush_task_respects_nonblocking_lock_and_suppresses_lock_release_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """flush_app_run_recency skips when locked, flushes when acquired, and suppresses LockError on release."""
    flushed_calls: list[int] = []
    fake_services = SimpleNamespace(
        apps=SimpleNamespace(run_recency=SimpleNamespace(flush=lambda: flushed_calls.append(1) or 3))
    )
    monkeypatch.setattr("extensions.ext_application_services.application_services", lambda: fake_services)

    # Case 1: Lock already held -> skip without calling flush.
    held_lock = MagicMock()
    held_lock.acquire.return_value = False
    lock_calls: list[tuple[str, bool]] = []

    def _fake_lock_held(name: str, *, timeout: float, blocking: bool) -> MagicMock:
        del timeout
        lock_calls.append((name, blocking))
        return held_lock

    monkeypatch.setattr("schedule.flush_app_run_recency_task.redis_client.lock", _fake_lock_held)
    flush_app_run_recency()
    assert lock_calls == [(FLUSH_LOCK_NAME, False)]
    assert flushed_calls == []
    held_lock.release.assert_not_called()

    # Case 2: Lock acquired, release raises LockError (e.g. expired) -> flush still completes cleanly.
    acquired_lock = MagicMock()
    acquired_lock.acquire.return_value = True
    acquired_lock.release.side_effect = LockError("lock expired")
    monkeypatch.setattr(
        "schedule.flush_app_run_recency_task.redis_client.lock",
        lambda *_args, **_kwargs: acquired_lock,
    )
    flush_app_run_recency()
    assert flushed_calls == [1]
    acquired_lock.release.assert_called_once()
