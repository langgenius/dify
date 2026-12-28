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
from graphon.engine_events import GraphRunFailedEvent, NodeRunVariableUpdatedEvent
from graphon.graph.graph import Graph
from graphon.nodes.start import StartNode
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.init_params import InitParams
from pydantic import TypeAdapter

from .events import EventProjector
from .graph import PublishedWorkflow, graph_nodes
from .nodes import NodeFactory
from .nodes.trigger import TRIGGERS

if TYPE_CHECKING:
    from .nodes.host import Host


VARIABLES = TypeAdapter(dict[str, Any])
ENTRY_TYPES = {StartNode.node_type, *(cls.node_type for cls in TRIGGERS)}


def build_engine(
    graph: Mapping[str, Any],
    root: str,
    pool: VariablePool,
    system: dict[str, str],
    depth: int,
    host: Host | None,
    commands: InMemoryChannel,
) -> Engine:
    for name, value in system.items():
        pool.add(("sys", name), value)
    workflow_id = system["workflow_id"]
    params = InitParams(workflow_id=workflow_id, graph_config=graph, run_context=system, call_depth=depth)
    state = RuntimeState(variable_pool=pool, start_at=time.time(), workflow_id=workflow_id)
    factory = NodeFactory(params, state, host, build_engine)
    compiled = Graph.init(graph_config=graph, node_factory=factory, root_node_id=root)
    engine = Engine(graph=compiled, runtime_state=state, command_channel=commands)
    if host and (host.start.persist_node_executions or host.templates):
        from .nodes.host import ExecutionRecorder

        engine.add_layer(ExecutionRecorder(host))
    return engine


def _load_engine(
    request: app.InvokeRequest, commands: InMemoryChannel, published_dsl: bytes, host: Host | None
) -> Engine:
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


def execute(
    request: app.InvokeRequest,
    emit: Callable[[app.ApplicationEvent], None],
    commands: InMemoryChannel,
    *,
    published_dsl: bytes = b"",
    host: Host | None = None,
    settle: Callable[[app.InvokeResponse], None] | None = None,
) -> app.InvokeResponse:
    projector = EventProjector(request, emit, message_id=host.start.message_id if host else "")
    result = projector.result
    result.total_steps = result.total_tokens = 0
    if host:
        result.task_id = host.start.task_id
    try:
        engine = _load_engine(request, commands, published_dsl, host)
    except (ValueError, TypeError, KeyError, dsl.DslError):
        result.error = "Invalid or unsupported workflow or inputs"
    else:
        try:
            with closing(engine.run()) as stream:
                for event in filter_engine_events(
                    stream, context=EngineEventFilterContext.from_engine(engine), filters=[ResponseStreamFilter()]
                ):
                    if host and isinstance(event, NodeRunVariableUpdatedEvent):
                        host.update_conversation(event)
                    projector.project(event)
                    # Graphon re-raises the original exception after this terminal event.
                    if isinstance(event, GraphRunFailedEvent):
                        break
        except (ValueError, TypeError, KeyError):
            result.state, result.status = app.RUN_STATE_FAILED, "FAILED"
            result.error = "Graph execution failed"
            result.ClearField("outputs_json")
        result.total_steps = len(host.executions) if host and host.templates else engine.runtime_state.node_run_steps
        result.total_tokens = engine.runtime_state.total_tokens
    if settle is not None:
        settle(result)
    projector.finish()
    return result
