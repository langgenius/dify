"""Graphon execution without any host transport or credential dependency."""

import json
from collections.abc import Callable

from dify_app_proto.application.v1.application_pb2 import InvokeRequest
from dify_app_proto.runtime.v1.runtime_pb2 import StartRunContext
from graphon import dsl
from graphon.engine_events import (
    GraphRunPausedEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
    NodeRunFailedEvent,
    NodeRunStartedEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.runtime.execution import ROOT_FRAME_ID

# The default DSL factory also has direct infrastructure adapters. Never
# construct those nodes until the corresponding host adapters are installed.
LOCAL_NODES = {"start", "end", "if-else", "variable-aggregator", "list-operator"}
NODE_EVENTS = {
    NodeRunStartedEvent: "node_started",
    NodeRunSucceededEvent: "node_finished",
    NodeRunFailedEvent: "node_failed",
}


def execute(
    request: InvokeRequest,
    context: StartRunContext,
    emit: Callable[..., None],
    invoke=None,
    bundle=None,
    read_text=None,
    tool_stream=None,
    retrieve=None,
    checkpoint: bytes = b"",
    approval=None,
    execute_code=None,
    render_template=None,
    http_proxy=None,
) -> None:
    inputs = json.loads(request.inputs_json or b"{}")
    if not isinstance(inputs, dict):
        raise TypeError("expected input object")
    if request.pause_before_start and (
        not request.allow_pause or not bundle or bundle.workflow_tools or checkpoint
    ):
        raise ValueError("Unsupported scheduling handoff")
    if bundle and bundle.workflow_tools:
        from dify_runner_core.bundled_tools import bundle_engine
        from dify_runner_core.workflow_tool_container_types import (
            WORKFLOW_TOOL_INVOCATION_ID_KEY,
        )

        def child_listener(source, _caller_workflow_id, parent_execution_id):
            """Forward private terminal metadata without exposing child outputs or chunks."""

            def on_event(event):
                if kind := NODE_EVENTS.get(type(event)):
                    emit(
                        kind,
                        id=event.id,
                        node_id=event.node_id,
                        parent_execution_id=parent_execution_id,
                        source_workflow_id=source.workflow_id,
                        workflow_tool_invocation_id=event.node_run_result.process_data[
                            WORKFLOW_TOOL_INVOCATION_ID_KEY
                        ],
                    )

            return on_event

        stream_text = True
        engine = bundle_engine(
            bundle,
            request.app_id,
            request.run_id,
            inputs,
            context.workflow_call_max_depth,
            invoke,
            child_listener
            if context.persist_node_executions and context.persist_workflow_tool_nodes
            else None,
            {grant.file_id: grant.size_bytes for grant in context.files.grants},
            read_text,
            tool_stream,
        )
    else:
        source = request.inline_dsl.decode()
        plan = dsl.inspect(source)
        graph = plan.document.graph_config
        if not graph:
            raise ValueError("invalid workflow")
        kinds = {node["data"]["type"] for node in graph["nodes"]}
        if request.pause_before_start and kinds - LOCAL_NODES:
            raise ValueError("Scheduling requires a self-contained graph")
        # Graphon's default factory cannot load the host-only retrieval node.
        # Only the verified three-node projection uses our factory instead.
        form_graph = (
            kinds == {"start", "human-input", "end"}
            and request.revision_id
            and context.bundle_sha256
            and (approval is not None if checkpoint else request.allow_pause)
        )
        if (
            not plan.loadable
            and not form_graph
            and not (
                retrieve
                and request.revision_id
                and context.bundle_sha256
                and len(graph["nodes"]) == 3
                and kinds == {"start", "knowledge-retrieval", "end"}
            )
        ):
            raise ValueError("invalid workflow")
        hosted = {"llm"} if invoke and request.revision_id else set()
        if form_graph:
            hosted.add("human-input")
        if tool_stream and request.revision_id and context.bundle_sha256:
            hosted.add("tool")
        if retrieve and request.revision_id and context.bundle_sha256:
            hosted.add("knowledge-retrieval")
        if execute_code and request.revision_id and context.bundle_sha256:
            hosted.add("code")
        if render_template and request.revision_id and context.bundle_sha256:
            hosted.add("template-transform")
        if http_proxy and request.revision_id and context.bundle_sha256:
            hosted.add("http-request")
        if kinds - LOCAL_NODES - hosted:
            emit("workflow_failed", error="unsupported node type")
            return
        stream_text = "llm" in kinds
        if checkpoint:
            from dify_runner_core.node_factory import restore_engine

            if kinds - LOCAL_NODES and not form_graph:
                raise ValueError("Unsupported resume graph")
            engine = restore_engine(
                graph, request.revision_id, request.run_id, checkpoint, approval
            )
        elif kinds & hosted:
            from dify_runner_core.node_factory import chat_engine

            engine = chat_engine(
                graph,
                request.revision_id,
                inputs,
                invoke,
                tool_stream,
                retrieve,
                execute_code,
                render_template,
                http_proxy,
            )
        else:
            engine = dsl.loads(
                source,
                workflow_id=request.revision_id or request.app_id,
                root_node_id=request.root_node_id or None,
                start_inputs=inputs,
            )
    pool = engine.runtime_state.variable_pool
    for namespace, raw in (
        ("env", context.environment_variables_json),
        ("conversation", context.conversation_variables_json),
    ):
        values = json.loads(raw or b"{}")
        if not isinstance(values, dict):
            raise TypeError("expected variable object")
        for name, value in values.items():
            pool.add((namespace, name), value)
    pool.add(("sys", "workflow_run_id"), request.run_id)
    if pool.get(("sys", "files")) is None:
        pool.add(("sys", "files"), [])
    if context.conversation_id:
        pool.add(("sys", "conversation_id"), context.conversation_id)
    if request.pause_before_start:
        from graphon.entities.pause_reason import SchedulingPause
        from graphon.runtime.ready_queue import StartTask

        (root,) = [
            node["id"] for node in graph["nodes"] if node["data"]["type"] == "start"
        ]
        state = engine.runtime_state
        state.graph_execution.start()
        state.graph_execution.pause(SchedulingPause(message="Scheduling handoff"))
        state.enqueue_ready_task(StartTask(frame_id=ROOT_FRAME_ID, node_id=root))
        emit("workflow_started")
        emit("workflow_paused", checkpoint=state.dumps().encode())
        return
    previous_steps = engine.runtime_state.node_run_steps if checkpoint else 0
    if approval is not None:
        # Reentry completes the same node execution already counted before the wait.
        previous_steps -= 1
    paused_node = None
    for event in engine.run():
        if isinstance(event, GraphRunStartedEvent):
            emit("workflow_started", previous_steps=previous_steps)
        elif (
            isinstance(event, GraphRunPausedEvent)
            and request.allow_pause
            and not checkpoint
        ):
            (paused_node,) = [
                n["id"] for n in graph["nodes"] if n["data"]["type"] == "human-input"
            ]
        elif isinstance(
            event, (NodeRunStartedEvent, NodeRunSucceededEvent, NodeRunFailedEvent)
        ):
            emit(
                NODE_EVENTS[type(event)],
                id=event.id,
                node_id=event.node_id,
                node_type=event.node_type,
            )
        elif (
            isinstance(event, NodeRunStreamChunkEvent)
            and stream_text
            and event.node_type == "llm"
            and event.frame_id == ROOT_FRAME_ID
        ):
            emit(
                "text_chunk",
                node_id=event.node_id,
                text=event.chunk,
                from_variable_selector=list(event.selector),
            )
        elif isinstance(event, GraphRunSucceededEvent):
            emit("workflow_finished", outputs=event.outputs)
            return
    if paused_node:
        # Graphon releases its snapshot lock only after the engine iterator drains.
        emit(
            "workflow_paused",
            node_id=paused_node,
            checkpoint=engine.runtime_state.dumps().encode(),
        )
        return
    emit("workflow_failed", error="graph execution failed")
