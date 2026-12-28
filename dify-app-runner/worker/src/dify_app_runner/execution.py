from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from contextlib import closing
from typing import TYPE_CHECKING, Any

from dify_app_proto.application.v1 import application_pb2 as app
from graphon import dsl
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine.filter import EngineEventFilterContext, ResponseStreamFilter, filter_engine_events
from graphon.engine_events import (
    GraphRunFailedEvent,
    GraphRunPausedEvent,
    GraphRunStartedEvent,
    NodeRunVariableUpdatedEvent,
)
from graphon.entities.pause_reason import SchedulingPause
from graphon.graph.graph import Graph
from graphon.nodes.start import StartNode
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.init_params import InitParams
from graphon.runtime.ready_queue import StartTask
from pydantic import BaseModel, Field, TypeAdapter

from .events import EventProjector
from .graph import PublishedWorkflow, graph_nodes
from .nodes import NodeFactory
from .nodes.trigger import TRIGGERS

if TYPE_CHECKING:
    from .nodes.host import Host


VARIABLES = TypeAdapter(dict[str, Any])
ENTRY_TYPES = {StartNode.node_type, *(cls.node_type for cls in TRIGGERS)}
MAX_CHECKPOINT_BYTES = 1 << 20
PROGRESS_SELECTOR = ("sys", "__runner_progress")


class CheckpointProgress(BaseModel):
    """Runner state outside Graphon's own node and queue snapshot."""

    response_stream: str
    previous_steps: int = Field(ge=0, lt=2**31)
    call_depth: int = Field(ge=0, lt=2**31)


def build_engine(
    graph: Mapping[str, Any],
    root: str,
    pool: VariablePool,
    system: dict[str, str],
    depth: int,
    host: Host | None,
    commands: InMemoryChannel,
    state: RuntimeState | None = None,
) -> Engine:
    workflow_id = system["workflow_id"]
    if state is None:
        for name, value in system.items():
            pool.add(("sys", name), value)
        state = RuntimeState(variable_pool=pool, start_at=time.time(), workflow_id=workflow_id)
    params = InitParams(workflow_id=workflow_id, graph_config=graph, run_context=system, call_depth=depth)
    factory = NodeFactory(params, state, host, build_engine)
    compiled = Graph.init(graph_config=graph, node_factory=factory, root_node_id=root)
    engine = Engine(graph=compiled, runtime_state=state, command_channel=commands)
    if host and (host.start.persist_node_executions or host.templates or host.allow_pause):
        from .nodes.host import ExecutionRecorder

        engine.add_layer(ExecutionRecorder(host))
    return engine


def _load_engine(
    request: app.InvokeRequest,
    commands: InMemoryChannel,
    published_dsl: bytes,
    host: Host | None,
    restored: RuntimeState | None,
) -> Engine:
    if request.pause_before_start and (not host or not request.allow_pause):
        raise ValueError("Scheduling pause requires a published workflow")
    inputs = VARIABLES.validate_json(request.inputs_json or b"{}")
    pool = VariablePool()
    if host is None:
        document = dsl.inspect(request.inline_dsl.decode()).document
        graph = document.graph_config
        if not graph or request.files:
            raise ValueError("Invalid inline workflow")
        for variable in document.runtime_variables.environment_variables:
            pool.add(("env", variable.name), variable.value)
        for variable in document.runtime_variables.conversation_variables:
            pool.add(("conversation", variable.name), variable.value)
    else:
        # The DSL importer strips provider prefixes, invalidating the host's pinned model reference.
        graph = PublishedWorkflow.model_validate_json(published_dsl).graph
        if restored is not None:
            pool = restored.variable_pool
            system = {key: value for key, value in pool.get_by_prefix("sys").items() if isinstance(value, str)}
            return build_engine(graph, request.root_node_id, pool, system, request.call_depth, host, commands, restored)
        for namespace, raw in (
            ("env", host.start.environment_variables_json),
            ("conversation", host.start.conversation_variables_json),
        ):
            for name, value in VARIABLES.validate_json(raw or b"{}").items():
                pool.add((namespace, name), value)

    entries = {node["id"]: node["data"] for node in graph_nodes(graph) if node["data"].type in ENTRY_TYPES}
    root = request.root_node_id or next(iter(entries), "")
    if root not in entries or request.call_depth < 0:
        raise ValueError("Invalid workflow entry")
    workflow_id = request.revision_id or request.app_id
    system = {
        "workflow_run_id": request.run_id,
        "workflow_id": workflow_id,
        "app_id": request.app_id,
        "user_id": request.actor.user_id,
        "query": request.query,
        "conversation_id": host.start.conversation_id if host else request.conversation_id,
    }
    if host is not None:
        from .nodes.files import resolve_files

        entry = entries[root]
        start = StartNode.validate_node_data(entry) if entry.type == StartNode.node_type else None
        files = resolve_files(host, request, start, inputs)
        pool.add(("sys", "files"), files)
    for name, value in inputs.items():
        pool.add((root, name), value)
    return build_engine(graph, root, pool, system, request.call_depth, host, commands)


def _run(engine: Engine, request: app.InvokeRequest, host: Host | None, projector: EventProjector) -> bytes:
    state = engine.runtime_state
    if host and not host.start.message_id:
        system = state.variable_pool.get_by_prefix("sys")
        projector.system_inputs = {
            f"sys.{name}": system[name]
            for name in ("app_id", "workflow_id", "workflow_run_id", "files")
            if name in system
        }
    responses = ResponseStreamFilter()
    context = EngineEventFilterContext.from_engine(engine)
    if request.pause_before_start:
        # Queue the entry while paused, before Graphon starts any worker threads.
        state.graph_execution.start()
        state.graph_execution.pause(SchedulingPause(message="Scheduling handoff"))
        state.enqueue_ready_task(StartTask(frame_id=ROOT_FRAME_ID, node_id=engine.graph.root_node.id))
        for event in filter_engine_events([GraphRunStartedEvent()], context=context, filters=[responses]):
            projector.project(event)
    else:
        if state.graph_execution.started:
            progress = state.variable_pool.get(PROGRESS_SELECTOR)
            if progress is None:
                responses = ResponseStreamFilter.for_legacy_resume()
            else:
                state.variable_pool.remove(PROGRESS_SELECTOR)
                responses.loads(CheckpointProgress.model_validate(progress.value).response_stream)
        with closing(engine.run()) as stream:
            for event in filter_engine_events(stream, context=context, filters=[responses]):
                if host and isinstance(event, NodeRunVariableUpdatedEvent):
                    host.update_conversation(event)
                if isinstance(event, GraphRunPausedEvent):
                    if not host or not request.allow_pause or len(event.reasons) != 1:
                        raise ValueError("Unsupported pause")
                    reason = event.reasons[0]
                    if not isinstance(reason, SchedulingPause) or not reason.message:
                        raise ValueError("Invalid human input pause")
                    projector.result.paused_nodes.append(reason.message)
                    continue
                projector.project(event)
                # Graphon re-raises the original exception after this terminal event.
                if isinstance(event, GraphRunFailedEvent):
                    return b""
        if not projector.result.paused_nodes:
            return b""

    # Graphon releases its snapshot lock only after the iterator drains.
    if not host or state.container_frames() or state.container_runs():
        raise ValueError("Cannot pause a nested execution")
    # The host reads and reserializes a native RuntimeState. Strip this field before reentry.
    progress = CheckpointProgress(
        response_stream=responses.dumps(),
        previous_steps=host.previous_steps + len(host.executions) - len(projector.result.paused_nodes),
        call_depth=request.call_depth,
    )
    state.variable_pool.add(PROGRESS_SELECTOR, progress.model_dump())
    checkpoint = state.dumps().encode()
    if len(checkpoint) > MAX_CHECKPOINT_BYTES:
        raise ValueError("Checkpoint exceeds host limit")
    return checkpoint


def execute(
    request: app.InvokeRequest,
    emit: Callable[[app.ApplicationEvent], None],
    commands: InMemoryChannel,
    *,
    published_dsl: bytes = b"",
    host: Host | None = None,
    settle: Callable[[app.InvokeResponse, bytes], None] | None = None,
    restored: RuntimeState | None = None,
    last_seq: int = 0,
) -> app.InvokeResponse:
    projector = EventProjector(
        request,
        emit,
        message_id=host.start.message_id if host else "",
        last_seq=last_seq,
        form_id=host.form_id if host else "",
        previous_steps=host.previous_steps if host else 0,
    )
    checkpoint = b""
    result = projector.result
    result.total_steps = result.total_tokens = 0
    if host:
        result.task_id = host.start.task_id
    try:
        engine = _load_engine(request, commands, published_dsl, host, restored)
    except (ValueError, TypeError, KeyError, dsl.DslError):
        result.error = "Invalid or unsupported workflow or inputs"
    else:
        try:
            checkpoint = _run(engine, request, host, projector)
        except (ValueError, TypeError, KeyError, RuntimeError):
            result.state, result.status = app.RUN_STATE_FAILED, "FAILED"
            result.error = "Graph execution failed"
            result.ClearField("outputs_json")
            result.ClearField("paused_nodes")
        if host and (host.templates or host.allow_pause):
            result.total_steps = host.previous_steps + len(host.executions) - len(result.paused_nodes)
        else:
            result.total_steps = engine.runtime_state.node_run_steps
        result.total_tokens = engine.runtime_state.total_tokens
    if settle is not None:
        settle(result, checkpoint)
    projector.finish()
    return result
