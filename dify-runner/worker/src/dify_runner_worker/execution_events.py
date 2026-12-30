"""Consume Graphon events, preserving checkpoint and terminal ordering."""

import json

from dify_app_proto.application.v1.application_pb2 import (
    InvokeRequest,
)
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.approval_frames import deferred_executions
from dify_runner_core.constants import (
    SINGLE_CONTAINER_EXECUTION_MODES,
    RuntimeExecutionMode,
)
from dify_runner_core.graphon_events import graphon_event_to_application_event
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.filter.chain import filter_engine_events
from graphon.engine.filter.protocol import EngineEventFilterContext
from graphon.engine_events import (
    GraphRunFailedEvent,
    GraphRunPartialSucceededEvent,
    GraphRunPausedEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
    NodeRunRetrieverResourceEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
    NodeRunVariableUpdatedEvent,
)
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import BuiltinNodeTypes
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

from .chat_stream import ChatStream
from .engine_plan import EnginePlan


def _paused_nodes(plan: EnginePlan) -> list[str]:
    """Only reenter deferred human inputs belonging to the current root or tool frame."""
    sources = {
        src.workflow_id: src.graph_config for src in plan.caps.workflow_tools.values()
    }
    nodes = []
    for frame in deferred_executions(plan.engine.runtime_state):
        graph = plan.graph
        if frame.callers:
            graph = sources[frame.callers[-1][1].source_workflow_id]
        if any(
            n["id"] == frame.node_id
            and n["data"]["type"] == BuiltinNodeTypes.HUMAN_INPUT
            for n in graph["nodes"]
        ):
            nodes.append(frame.node_id)
    if len(set(nodes)) != len(nodes):
        raise ValueError("Ambiguous parallel approval nodes")
    return nodes


class ExecutionEvents:
    def __init__(
        self,
        plan: EnginePlan,
        request: InvokeRequest,
        chat: ChatStream,
        emit,
        checkpoint,
        filter_state,
    ):
        self.plan = plan
        self.request = request
        self.chat = chat
        self.emit = emit
        self.engine = plan.engine
        self.caps = plan.caps
        self.single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
        self.can_pause = (
            request.allow_pause
            or bool(checkpoint)
            or request.actor.invoke_from == "preview"
        )
        self.converter = WorkflowRuntimeTypeConverter()
        self.draft_outputs_by_node = {}
        self.is_draft_run = (
            self.single_step
            or request.execution_mode == RuntimeExecutionMode.DRAFT
            or request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES
        )
        self.paused = False
        self.response_filter = ResponseStreamFilter()
        if filter_state:
            self.response_filter.loads(filter_state)
        elif checkpoint and plan.is_chatflow:
            self.response_filter = ResponseStreamFilter.for_legacy_resume()

    def _save_draft_outputs(self) -> None:
        if (
            self.is_draft_run
            and self.caps.save_draft_vars is not None
            and self.draft_outputs_by_node
        ):
            self.caps.save_draft_vars(
                rt.SaveDraftVarsRequest(
                    variables=rt.DraftVariables(
                        variables_json_by_node={
                            nid: json.dumps(
                                vals, ensure_ascii=False, allow_nan=False
                            ).encode()
                            for nid, vals in self.draft_outputs_by_node.items()
                        }
                    )
                )
            )

    def run(self, previous_steps):
        """Close both streams before serializing a paused engine: Graphon holds a snapshot lock."""
        self.previous_steps = previous_steps
        engine = self.engine
        response_filter = self.response_filter
        is_chatflow = self.plan.is_chatflow
        raw_stream = engine.run()
        event_stream = (
            filter_engine_events(
                raw_stream,
                context=EngineEventFilterContext.from_engine(engine),
                filters=[response_filter],
            )
            if is_chatflow
            else raw_stream
        )

        try:
            for event in event_stream:
                if self._dispatch(event):
                    return
        finally:
            if event_stream is not raw_stream and hasattr(event_stream, "close"):
                event_stream.close()
            raw_stream.close()
        if self.paused:
            self._pause()
        else:
            self.emit("workflow_failed", error="graph execution failed")

    def _dispatch(self, event) -> bool:
        if isinstance(event, GraphRunStartedEvent):
            self.emit("workflow_started", previous_steps=self.previous_steps)
        elif isinstance(event, NodeRunRetrieverResourceEvent):
            self.chat.resources(event)
        elif isinstance(event, GraphRunPausedEvent) and self.can_pause:
            self.paused = True
        elif (
            isinstance(event, NodeRunVariableUpdatedEvent)
            and self.chat.is_chatflow
            and len(event.variable.selector) >= 2
            and event.variable.selector[0] == "conversation"
            and self.caps.update_conv_var is not None
            and self.chat.context.conversation_id
        ):
            self.chat.variable(event)
        elif isinstance(event, NodeRunStreamChunkEvent) and self.chat.is_chatflow:
            self.chat.chunk(event)
        elif isinstance(
            event,
            (
                GraphRunSucceededEvent,
                GraphRunPartialSucceededEvent,
                GraphRunFailedEvent,
            ),
        ):
            self._finish(event)
            return True
        else:
            self._node_event(event)
        return False

    def _node_event(self, event):
        app_event = graphon_event_to_application_event(
            event, stream_text=self.plan.stream_text, root_frame_id=ROOT_FRAME_ID
        )
        if app_event is None:
            return
        if isinstance(event, NodeRunSucceededEvent) and event.node_run_result.outputs:
            self.chat.node_outputs(event)
            if self.is_draft_run:
                outputs = self.converter.to_json_encodable(
                    event.node_run_result.outputs
                )
                if isinstance(outputs, dict):
                    self.draft_outputs_by_node[event.node_id] = outputs
        self.emit("app_event", event_pb=app_event)

    def _finish(self, event):
        self._save_draft_outputs()
        steps = self.engine.runtime_state.node_run_steps
        if isinstance(event, GraphRunFailedEvent):
            self.emit(
                "workflow_failed",
                error=event.error or "graph execution failed",
                exceptions_count=event.exceptions_count,
                total_steps=steps,
            )
            return
        self.chat.finish()
        outputs = self.converter.to_json_encodable(event.outputs or {})
        details = {}
        if isinstance(event, GraphRunPartialSucceededEvent):
            details.update(
                status="PARTIAL_SUCCEEDED", exceptions_count=event.exceptions_count
            )
        elif self.single_step:
            outputs = self.draft_outputs_by_node.get(self.request.target_node_id, {})
        if usage := self.chat.usage_payload():
            details["usage"] = usage
        if meta := self.chat.chat_metadata():
            details["chat_metadata"] = meta
        self.emit("workflow_finished", outputs=outputs, total_steps=steps, **details)

    def _pause(self):
        state = self.engine.runtime_state
        reasons = state.graph_execution.pause_reasons
        external = any(isinstance(r, ExternalWait) for r in reasons)
        nodes = _paused_nodes(self.plan)
        if external and not nodes and self.request.actor.invoke_from == "preview":
            self.emit(
                "workflow_finished",
                outputs={
                    "external_wait": True,
                    "invocation_id": reasons[0].wait_id,
                    "frame_id": reasons[0].frame_id,
                },
                total_steps=state.node_run_steps,
            )
            return
        if not nodes and not external:
            self.emit("workflow_failed", error="Unresolved approval pause")
            return
        if self.chat.is_chatflow and self.chat.mod_buffer_enabled:
            self.chat.flush_pending_mod_chunks(force=True)
        self.emit(
            "workflow_paused",
            node_id=nodes[0] if nodes else "",
            paused_node_ids=nodes,
            checkpoint=state.dumps().encode(),
            response_stream_filter_state=self.response_filter.dumps()
            if self.chat.is_chatflow
            else "",
        )
