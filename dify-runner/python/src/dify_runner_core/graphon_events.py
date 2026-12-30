"""Translate Graphon engine events into typed ApplicationEvent protobufs. No API imports."""

from __future__ import annotations

import json

from dify_app_proto.application.v1 import application_pb2 as app_pb
from graphon.engine_events import (
    NodeRunExceptionEvent,
    NodeRunFailedEvent,
    NodeRunIterationFailedEvent,
    NodeRunIterationNextEvent,
    NodeRunIterationStartedEvent,
    NodeRunIterationSucceededEvent,
    NodeRunLoopFailedEvent,
    NodeRunLoopNextEvent,
    NodeRunLoopStartedEvent,
    NodeRunLoopSucceededEvent,
    NodeRunReasoningChunkEvent,
    NodeRunRetryEvent,
    NodeRunStartedEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.file import File
from graphon.file.runtime import peek_workflow_file_runtime
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

from .constants import WorkflowEventName
from .nodes.host_agent_v2 import HostAgentLogEngineEvent

_CONVERTER = WorkflowRuntimeTypeConverter()


def _safe_json_value(value: object) -> object:
    if isinstance(value, File):
        url = value.generate_url() if peek_workflow_file_runtime() is not None else value.remote_url
        return {
            "dify_model_identity": "__dify__file__",
            "type": value.type.value
            if hasattr(value.type, "value")
            else str(value.type),
            "transfer_method": value.transfer_method.value
            if hasattr(value.transfer_method, "value")
            else str(value.transfer_method),
            "related_id": value.related_id,
            "remote_url": value.remote_url,
            "url": url,
            "filename": value.filename,
            "extension": value.extension,
            "mime_type": value.mime_type,
            "size": value.size,
        }
    if isinstance(value, dict):
        return {str(k): _safe_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json_value(item) for item in value]
    return value


def _encode_mapping(raw: object, *, limit: int = 262144) -> bytes:
    if not raw:
        return b""
    try:
        encoded = json.dumps(
            _CONVERTER.to_json_encodable(_safe_json_value(raw)),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
        return encoded if len(encoded) <= limit else b""
    except Exception:  # noqa: BLE001 - never fail node execution on optional trace encoding
        return b""


def _elapsed_seconds(event: object) -> float | None:
    start_at = getattr(event, "start_at", None)
    finished_at = getattr(event, "finished_at", None)
    if start_at is not None and finished_at is not None:
        return max(0.0, (finished_at - start_at).total_seconds())
    return None


def graphon_event_to_application_event(
    event: object,
    *,
    stream_text: bool = True,
    root_frame_id: str = ROOT_FRAME_ID,
) -> app_pb.ApplicationEvent | None:
    """Map one Graphon execution event to a typed ApplicationEvent for pass-through streaming.

    Returns None for lifecycle/control events owned by the runner session (start, pause,
    terminal completion) or filtered stream chunks. Adding a new Graphon event here
    automatically passes through the Go runner without Go frame/switch edits.
    """
    # NodeRunRetryEvent subclasses NodeRunStartedEvent; check it first!
    if isinstance(event, NodeRunRetryEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.NODE_RETRY,
            node_retry=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                retry_index=event.retry_index,
                status=WorkflowNodeExecutionStatus.RETRY,
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunStartedEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.NODE_STARTED,
            node_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunSucceededEvent):
        res = event.node_run_result
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.NODE_FINISHED,
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                inputs_json=_encode_mapping(res.inputs),
                outputs_json=_encode_mapping(res.outputs),
                process_data_json=_encode_mapping(res.process_data),
                execution_metadata_json=_encode_mapping(res.metadata),
                elapsed_time=_elapsed_seconds(event),
            ),
        )
    if isinstance(event, NodeRunExceptionEvent):
        res = event.node_run_result
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.NODE_FINISHED,
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status=WorkflowNodeExecutionStatus.EXCEPTION,
                inputs_json=_encode_mapping(res.inputs),
                outputs_json=_encode_mapping(res.outputs),
                process_data_json=_encode_mapping(res.process_data),
                execution_metadata_json=_encode_mapping(res.metadata),
                elapsed_time=_elapsed_seconds(event),
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunFailedEvent):
        res = event.node_run_result
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.NODE_FAILED,
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs_json=_encode_mapping(res.inputs),
                outputs_json=_encode_mapping(res.outputs),
                process_data_json=_encode_mapping(res.process_data),
                execution_metadata_json=_encode_mapping(res.metadata),
                elapsed_time=_elapsed_seconds(event),
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunIterationStartedEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.ITERATION_STARTED,
            iteration_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunIterationNextEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.ITERATION_NEXT,
            iteration_next=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                index=event.index,
            ),
        )
    if isinstance(event, NodeRunIterationSucceededEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.ITERATION_COMPLETED,
            iteration_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunIterationFailedEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.ITERATION_COMPLETED,
            iteration_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status=WorkflowNodeExecutionStatus.FAILED,
                error=event.error or "",
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunLoopStartedEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.LOOP_STARTED,
            loop_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunLoopNextEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.LOOP_NEXT,
            loop_next=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                index=event.index,
            ),
        )
    if isinstance(event, NodeRunLoopSucceededEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.LOOP_COMPLETED,
            loop_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunLoopFailedEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.LOOP_COMPLETED,
            loop_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status=WorkflowNodeExecutionStatus.FAILED,
                error=event.error or "",
                steps=event.steps,
            ),
        )
    if (
        isinstance(event, NodeRunReasoningChunkEvent)
        and stream_text
        and event.frame_id == root_frame_id
    ):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.REASONING_CHUNK,
            reasoning_chunk=app_pb.ReasoningChunk(
                node_id=event.node_id,
                reasoning=event.chunk,
                is_final=event.is_final,
            ),
        )
    if isinstance(event, HostAgentLogEngineEvent):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.AGENT_LOG,
            agent_log=app_pb.AgentEvent(
                id=event.message_id,
                node_id=event.node_id,
                node_execution_id=event.node_execution_id,
                parent_id=event.parent_id or "",
                label=event.label,
                status=event.status,
                error=event.error or "",
                data_json=_encode_mapping(event.data),
                metadata_json=_encode_mapping(event.metadata),
            ),
        )
    if (
        isinstance(event, NodeRunStreamChunkEvent)
        and stream_text
        and event.node_type in {BuiltinNodeTypes.LLM, BuiltinNodeTypes.AGENT}
        and event.frame_id == root_frame_id
    ):
        return app_pb.ApplicationEvent(
            event_type=WorkflowEventName.TEXT_CHUNK,
            text_chunk=app_pb.TextEvent(
                node_id=event.node_id,
                text=event.chunk,
                from_variable_selector=list(event.selector),
            ),
        )
    return None
