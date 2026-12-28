import json
import time
from collections.abc import Callable

from dify_app_proto.application.v1 import application_pb2 as app
from graphon import dsl
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine_events import (
    GraphRunAbortedEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
    NodeRunFailedEvent,
    NodeRunStartedEvent,
    NodeRunSucceededEvent,
)


def _load_engine(request: app.InvokeRequest, commands: InMemoryChannel, source: str) -> Engine:
    inputs = json.loads(request.inputs_json or b"{}")
    plan = dsl.inspect(source)
    graph = plan.document.graph_config
    if not isinstance(inputs, dict) or not plan.loadable or not graph:
        raise ValueError("invalid workflow or inputs")
    # Graphon's default factory includes direct infrastructure adapters.
    if any(node["data"]["type"] not in {"start", "end"} for node in graph["nodes"]):
        raise ValueError("unsupported node")
    return dsl.loads(
        source,
        workflow_id=request.revision_id or request.app_id,
        root_node_id=request.root_node_id or None,
        start_inputs=inputs,
        command_channel=commands,
    )


def execute(
    request: app.InvokeRequest,
    emit: Callable[[app.ApplicationEvent], None],
    commands: InMemoryChannel,
    *,
    published_dsl: bytes = b"",
    settle: Callable[[app.InvokeResponse], None] | None = None,
) -> app.InvokeResponse:
    def publish(event: app.ApplicationEvent) -> None:
        event.run_id = request.run_id
        event.timestamp_ms = time.time_ns() // 1_000_000
        event.event_type = event.WhichOneof("event") or ""
        emit(event)

    result = app.InvokeResponse(
        run_id=request.run_id,
        workflow_id=request.revision_id or request.app_id,
        state=app.RUN_STATE_FAILED,
        status="FAILED",
    )

    def finish() -> app.InvokeResponse:
        if settle is not None:
            settle(result)
        finished = app.WorkflowFinished(
            id=result.run_id,
            workflow_id=result.workflow_id,
            status=result.status.lower(),
            outputs_json=result.outputs_json,
            total_steps=result.total_steps,
        )
        if result.error:
            finished.error = result.error
        publish(app.ApplicationEvent(workflow_finished=finished))
        return result

    try:
        engine = _load_engine(request, commands, (published_dsl or request.inline_dsl).decode())
    except (ValueError, TypeError, KeyError, dsl.DslError):
        result.error = "Invalid or unsupported workflow or inputs"
        return finish()

    result.error = "Graph execution failed"
    for event in engine.run():
        if isinstance(event, GraphRunStartedEvent):
            started = app.WorkflowStarted(
                id=request.run_id, workflow_id=result.workflow_id, inputs_json=request.inputs_json
            )
            publish(app.ApplicationEvent(workflow_started=started))
        elif isinstance(event, (NodeRunStartedEvent, NodeRunSucceededEvent, NodeRunFailedEvent)):
            node = app.NodeEvent(id=event.id, node_id=event.node_id, node_type=event.node_type)
            if isinstance(event, NodeRunStartedEvent):
                publish(app.ApplicationEvent(node_started=node))
            else:
                node.status = "succeeded" if isinstance(event, NodeRunSucceededEvent) else "failed"
                publish(app.ApplicationEvent(node_finished=node))
        elif isinstance(event, GraphRunAbortedEvent):
            result.state = app.RUN_STATE_STOPPED
            result.status = "STOPPED"
            result.error = event.reason or "Stopped"
        elif isinstance(event, GraphRunSucceededEvent):
            result.outputs_json = json.dumps(event.outputs, ensure_ascii=False).encode()
            result.state = app.RUN_STATE_SUCCEEDED
            result.status = "SUCCEEDED"
            result.ClearField("error")
    result.total_steps = engine.runtime_state.node_run_steps
    return finish()
