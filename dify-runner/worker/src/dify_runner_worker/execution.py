"""Graphon execution without any host transport or credential dependency."""

import json
import time
from collections.abc import Callable

from dify_app_proto.application.v1.application_pb2 import (
    ApplicationEvent,
    InvokeRequest,
    MessageEvent,
)
from dify_app_proto.runtime.v1.runtime_pb2 import StartRunContext
from dify_runner_core.capabilities import HostCapabilities
from dify_runner_core.constants import (
    RuntimeExecutionMode,
    WorkflowEventName,
)
from dify_runner_core.file_runtime import (
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
    hydrate_runtime_value,
)
from graphon.file.runtime import use_workflow_file_runtime
from graphon.runtime.execution import ROOT_FRAME_ID

from .chat_stream import ChatStream
from .engine_plan import build_plan
from .execution_events import ExecutionEvents


def execute(
    request: InvokeRequest,
    context: StartRunContext,
    emit: Callable[..., None],
    capabilities: HostCapabilities | None = None,
    bundle=None,
    checkpoint: bytes = b"",
    previous_answer: str = "",
    response_stream_filter_state: str = "",
) -> None:
    from dataclasses import replace as dc_replace

    base_caps = capabilities if capabilities is not None else HostCapabilities()
    host_file_runtime = HostWorkflowFileRuntime.from_capabilities(base_caps)
    caps = dc_replace(base_caps, file_runtime=host_file_runtime)
    with use_workflow_file_runtime(host_file_runtime):
        _execute_with_file_runtime(
            request=request,
            context=context,
            emit=emit,
            caps=caps,
            host_file_runtime=host_file_runtime,
            bundle=bundle,
            checkpoint=checkpoint,
            previous_answer=previous_answer,
            response_stream_filter_state=response_stream_filter_state,
        )


def _validate(request, context, checkpoint, bundle):
    single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
    if single_step and (
        not request.target_node_id
        or request.root_node_id
        or checkpoint
        or request.trigger_delivery_id
        or request.pause_before_start
        or context.short_circuit_response_json
    ):
        raise ValueError("Invalid single_step request")
    if request.pause_before_start and (
        not request.allow_pause or not bundle or bundle.workflow_tools or checkpoint
    ):
        raise ValueError("Unsupported scheduling handoff")


def _annotation_reply(context, emit) -> bool:
    if context.short_circuit_response_json:
        short = json.loads(context.short_circuit_response_json)
        if isinstance(short, dict) and short.get("kind") == "annotation_reply":
            ans = str(short.get("answer") or "")
            emit("workflow_started", previous_steps=0)
            emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(id=context.message_id, answer=ans),
                ),
            )
            chat_meta = (
                short.get("chat_metadata")
                if isinstance(short.get("chat_metadata"), dict)
                else {}
            )
            finish_kw: dict[str, object] = {
                "outputs": {"answer": ans},
                "total_steps": 0,
            }
            if chat_meta:
                finish_kw["chat_metadata"] = chat_meta
            emit("workflow_finished", **finish_kw)
            return True

    return False


def _bind_variables(pool, request, context, host_file_runtime):
    from graphon.variables import SecretVariable

    for namespace, raw in (
        ("env", context.environment_variables_json),
        ("conversation", context.conversation_variables_json),
    ):
        values = json.loads(raw or b"{}")
        if not isinstance(values, dict):
            raise TypeError("expected variable object")
        for name, value in values.items():
            if (
                namespace == "env"
                and isinstance(value, str)
                and value.startswith("__DIFY_SECRET_HANDLE__:")
            ):
                pool.add(
                    (namespace, name),
                    SecretVariable(id=name, name=name, value=value),
                )
            else:
                pool.add((namespace, name), value)
    pool.add(("sys", "workflow_run_id"), request.run_id)
    if request.app_id:
        pool.add(("sys", "app_id"), request.app_id)
    pool.add(("sys", "workflow_id"), request.revision_id or request.app_id)
    if request.actor.user_id:
        pool.add(("sys", "user_id"), request.actor.user_id)
    if pool.get(("sys", "timestamp")) is None:
        pool.add(("sys", "timestamp"), int(time.time()))
    file_ref_factory = HostFileReferenceFactory(host_file_runtime)
    if request.files_json:
        raw_req_files = json.loads(request.files_json)
        if isinstance(raw_req_files, list) and raw_req_files:
            pool.add(
                ("sys", "files"), hydrate_runtime_value(raw_req_files, file_ref_factory)
            )
    if pool.get(("sys", "files")) is None:
        pool.add(("sys", "files"), [])
    if context.conversation_id:
        pool.add(("sys", "conversation_id"), context.conversation_id)
    sys_overrides = json.loads(context.system_variables_json or b"{}")
    if not isinstance(sys_overrides, dict):
        raise TypeError("expected system variable object")
    for name, value in sys_overrides.items():
        pool.add(
            ("sys", name),
            hydrate_runtime_value(value, file_ref_factory)
            if name == "files"
            else value,
        )


def _handoff(engine, graph, emit):
    from graphon.entities.pause_reason import SchedulingPause
    from graphon.runtime.ready_queue import StartTask

    (root,) = [node["id"] for node in graph["nodes"] if node["data"]["type"] == "start"]
    state = engine.runtime_state
    state.graph_execution.start()
    state.graph_execution.pause(SchedulingPause(message="Scheduling handoff"))
    state.enqueue_ready_task(StartTask(frame_id=ROOT_FRAME_ID, node_id=root))
    emit("workflow_started")
    emit("workflow_paused", checkpoint=state.dumps().encode())


def _previous_steps(engine, checkpoint, caps):
    previous_steps = engine.runtime_state.node_run_steps if checkpoint else 0
    if caps.approvals:
        # Reentry completes the same node execution(s) already counted before the wait.
        previous_steps = max(0, previous_steps - len(caps.approvals))
    elif caps.approval is not None:
        previous_steps = max(0, previous_steps - 1)

    return previous_steps


def _execute_with_file_runtime(
    request: InvokeRequest,
    context: StartRunContext,
    emit: Callable[..., None],
    caps: HostCapabilities,
    host_file_runtime: HostWorkflowFileRuntime,
    bundle=None,
    checkpoint: bytes = b"",
    previous_answer: str = "",
    response_stream_filter_state: str = "",
) -> None:
    """Run a validated request under the caller's file runtime; emit exactly one terminal outcome."""
    _validate(request, context, checkpoint, bundle)
    if _annotation_reply(context, emit):
        return
    inputs = json.loads(request.inputs_json or b"{}")
    if not isinstance(inputs, dict):
        raise TypeError("expected input object")

    plan = build_plan(request, context, caps, inputs, bundle, checkpoint, emit)
    if plan is None:
        return
    pool = plan.engine.runtime_state.variable_pool
    _bind_variables(pool, request, context, host_file_runtime)
    if request.pause_before_start:
        _handoff(plan.engine, plan.graph, emit)
        return
    steps = _previous_steps(plan.engine, checkpoint, plan.caps)
    chat = ChatStream(plan, context, emit, previous_answer, request.query)
    if chat.allow_input(inputs, plan.graph, checkpoint, steps):
        events = ExecutionEvents(
            plan, request, chat, emit, checkpoint, response_stream_filter_state
        )
        events.run(steps)
