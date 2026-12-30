"""Visibility-aware ApplicationEvent and InvokeResponse translation (framework and ORM neutral)."""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator, Mapping
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2 import ApplicationEvent, WorkflowFinished, WorkflowStarted
from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.message import Message

from graphon.enums import WorkflowExecutionStatus

from .ports import Application

FLAT_EVENT_KINDS = frozenset(
    {
        "message",
        "message_end",
        "message_replace",
        "message_file",
        "agent_message",
        "agent_thought",
        "tts_message",
        "tts_message_end",
        "error",
    }
)

_CONTAINER_HIDDEN_FIELDS = frozenset({"inputs", "outputs", "total_tokens", "execution_metadata"})


def run_state(status: WorkflowExecutionStatus) -> app.RunState.ValueType:
    """Map persisted Graphon states to the wire enum, including partial success."""
    return app.RunState.Value("RUN_STATE_" + status.name)


def simple_chat_metadata(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Filter Chatflow metadata for non-detail surfaces (WEB_APP, EXPLORE, OPENAPI)."""
    filtered = dict(metadata)
    if "retriever_resources" in filtered and isinstance(filtered["retriever_resources"], list):
        updated_resources: list[dict[str, Any]] = []
        for resource in filtered["retriever_resources"]:
            if not isinstance(resource, Mapping):
                continue
            updated_resources.append(
                {
                    "dataset_id": resource.get("dataset_id"),
                    "knowledge_fs_citation": resource.get("knowledge_fs_citation"),
                    "dataset_name": resource.get("dataset_name"),
                    "document_id": resource.get("document_id"),
                    "document_asset_id": resource.get("document_asset_id"),
                    "segment_id": resource.get("segment_id", ""),
                    "position": resource.get("position"),
                    "data_source_type": resource.get("data_source_type"),
                    "document_name": resource.get("document_name"),
                    "document_revision": resource.get("document_revision"),
                    "document_version": resource.get("document_version"),
                    "score": resource.get("score"),
                    "hit_count": resource.get("hit_count"),
                    "word_count": resource.get("word_count"),
                    "segment_position": resource.get("segment_position"),
                    "index_node_hash": resource.get("index_node_hash"),
                    "content": resource.get("content"),
                    "page": resource.get("page"),
                    "title": resource.get("title"),
                    "files": resource.get("files"),
                    "summary": resource.get("summary"),
                }
            )
        filtered["retriever_resources"] = updated_resources
    filtered.pop("annotation_reply", None)
    filtered.pop("usage", None)
    return filtered


def _redact_public_event_data(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Project one rendered event body down to its public (detail=False) schema."""
    if kind == "node_started":
        return {
            "id": data.get("id"),
            "node_id": data.get("node_id"),
            "node_type": data.get("node_type"),
            "title": data.get("title"),
            "index": data.get("index"),
            "predecessor_node_id": data.get("predecessor_node_id"),
            "inputs": None,
            "created_at": data.get("created_at"),
            "extras": {},
            "iteration_id": data.get("iteration_id"),
            "loop_id": data.get("loop_id"),
        }
    if kind in {"node_finished", "node_retry"}:
        redacted: dict[str, Any] = {
            "id": data.get("id"),
            "node_id": data.get("node_id"),
            "node_type": data.get("node_type"),
            "title": data.get("title"),
            "index": data.get("index"),
            "predecessor_node_id": data.get("predecessor_node_id"),
            "inputs": None,
            "process_data": None,
            "outputs": None,
            "status": data.get("status"),
            "error": None,
            "elapsed_time": data.get("elapsed_time"),
            "execution_metadata": None,
            "created_at": data.get("created_at"),
            "finished_at": data.get("finished_at"),
            "files": [],
            "iteration_id": data.get("iteration_id"),
            "loop_id": data.get("loop_id"),
        }
        if kind == "node_retry":
            redacted["retry_index"] = data.get("retry_index")
        return redacted
    if kind in {"workflow_finished", "workflow_paused"}:
        return {k: v for k, v in data.items() if k != "total_tokens"}
    if kind in {"iteration_started", "loop_started"}:
        return {k: v for k, v in data.items() if k not in {"inputs", "inputs_truncated"}}
    if kind == "loop_next":
        return {k: v for k, v in data.items() if k != "pre_loop_output"}
    if kind in {"iteration_completed", "loop_completed"}:
        return {
            k: v
            for k, v in data.items()
            if k not in (_CONTAINER_HIDDEN_FIELDS | {"inputs_truncated", "outputs_truncated"})
        }
    if kind == "message_end":
        meta = data.get("metadata")
        data = dict(data)
        data["metadata"] = simple_chat_metadata(meta) if isinstance(meta, Mapping) else {}
        return data
    return data


def populate_application_event(event: ApplicationEvent, kind: str, values: Mapping[str, Any]) -> None:
    """Populate one declared variant from redacted model fields; unknown fields fail before publication."""
    body: Message = getattr(event, kind)
    body.SetInParent()
    fields = body.DESCRIPTOR.fields_by_name
    for name, value in values.items():
        field = fields.get(name) or fields.get(name + "_json")
        if field is None:
            raise ValueError(f"Unsupported {kind} field: {name}")
        if value is None:
            event.null_fields.append(name)
        elif field.type == FieldDescriptor.TYPE_BYTES:
            setattr(body, field.name, json.dumps(value, ensure_ascii=False, allow_nan=False).encode())
        elif not field.has_presence:
            if value:
                getattr(body, name).extend(value)
            else:
                event.empty_lists.append(name)
        else:
            setattr(body, name, value)


def failed_workflow_events(
    *,
    run_id: str,
    task_id: str,
    workflow_id: str,
    inputs: Mapping[str, Any],
    error: str,
    timestamp: int,
    start_reason: str | None,
) -> Iterator[ApplicationEvent]:
    """Build only missing lifecycle events after local dispatch or stream failure. Never start another execution."""
    if start_reason is not None:
        yield ApplicationEvent(
            run_id=run_id,
            task_id=task_id,
            event_type="workflow_started",
            timestamp_ms=timestamp * 1000,
            workflow_started=WorkflowStarted(
                id=run_id,
                workflow_id=workflow_id,
                reason=start_reason,
                inputs_json=json.dumps(inputs, default=str).encode(),
                created_at=timestamp,
            ),
        )
    yield ApplicationEvent(
        run_id=run_id,
        task_id=task_id,
        event_type="workflow_finished",
        timestamp_ms=timestamp * 1000,
        null_fields=["outputs"],
        workflow_finished=WorkflowFinished(
            id=run_id,
            workflow_id=workflow_id,
            status=WorkflowExecutionStatus.FAILED,
            error=error,
            elapsed_time=0,
            total_tokens=0,
            total_steps=0,
            created_by_json=b"{}",
            created_at=timestamp,
            finished_at=timestamp,
            exceptions_count=1,
            files_json=b"[]",
        ),
    )


def stream_response(event: ApplicationEvent, *, chat: bool, detail: bool = True) -> dict[str, Any] | str:
    """Render a visibility-filtered typed event. Never merge untrusted compatibility JSON into SSE."""
    kind = event.WhichOneof("event")
    if kind is None:
        raise ValueError("Missing typed application event")
    if kind == "ping":
        return "ping"
    result: dict[str, Any] = {"event": kind}
    if event.HasField("created_at"):
        result.update(message_id=event.message_id, created_at=event.created_at)
        if chat:
            result["conversation_id"] = event.conversation_id
    elif chat:
        if event.conversation_id:
            result["conversation_id"] = event.conversation_id
        if event.message_id:
            result["message_id"] = event.message_id
    if not event.HasField("created_at") or event.run_id:
        result["workflow_run_id"] = event.run_id or None
    if kind != "error":
        result["task_id"] = event.task_id
    body: Message = getattr(event, kind)
    data: dict[str, Any] = dict.fromkeys(event.null_fields)
    data.update({name: [] for name in event.empty_lists})
    for field, value in body.ListFields():
        if field.type == FieldDescriptor.TYPE_BYTES:
            data[field.name.removesuffix("_json")] = json.loads(value)
        elif not field.has_presence:
            data[field.name] = list(value)
        else:
            data[field.name] = value
    if not detail:
        data = _redact_public_event_data(kind, data)
    if kind in FLAT_EVENT_KINDS:
        result.update(data)
    else:
        result["data"] = data
    return result


def blocking_response(result: app.InvokeResponse) -> dict[str, Any]:
    """Render a typed response for the Workflow REST envelope."""
    status = WorkflowExecutionStatus[result.status]
    if result.state and result.state != run_state(status):
        raise ValueError("Conflicting workflow states")
    data: dict[str, Any] = {
        "id": result.run_id,
        "workflow_id": result.workflow_id,
        "status": status,
        "outputs": json.loads(result.outputs_json) if result.outputs_json else None,
        "error": result.error or None,
        "finished_at": result.finished_at if result.HasField("finished_at") else None,
    }
    for name in ("elapsed_time", "total_tokens", "total_steps", "created_at"):
        if result.HasField(name):
            data[name] = getattr(result, name)
    if status == WorkflowExecutionStatus.PAUSED:
        data["paused_nodes"] = list(result.paused_nodes)
        data["reasons"] = [json.loads(reason.payload_json) for reason in result.pause_reasons]
    return {"workflow_run_id": result.run_id, "task_id": result.task_id, "data": data}


def chat_blocking_response(result: app.InvokeResponse, *, detail: bool = True) -> dict[str, Any]:
    """Render a typed blocking InvokeResponse for the Chatflow (Advanced Chat) REST envelope."""
    status = WorkflowExecutionStatus[result.status]
    if result.state and result.state != run_state(status):
        raise ValueError("Conflicting workflow states")
    if status == WorkflowExecutionStatus.FAILED:
        raise ValueError(result.error or "Chatflow execution failed")
    raw_meta = json.loads(result.metadata_json) if result.metadata_json else {}
    metadata = dict(raw_meta) if detail or not isinstance(raw_meta, Mapping) else simple_chat_metadata(raw_meta)
    return {
        "event": "message",
        "task_id": result.task_id,
        "id": result.message_id,
        "message_id": result.message_id,
        "conversation_id": result.conversation_id,
        "mode": "advanced-chat",
        "answer": result.answer,
        "metadata": metadata,
        "created_at": result.created_at if result.HasField("created_at") else 0,
    }


def render_events(
    events: Generator[app.ApplicationEvent], *, chat: bool = False, detail: bool = True
) -> Generator[dict[str, Any] | str]:
    """Close the producer on early exit as well as normal stream completion."""
    try:
        for event in events:
            yield stream_response(event, chat=chat, detail=detail)
    finally:
        events.close()


def generate(
    application: Application, request: app.InvokeRequest, *, streaming: bool, chat: bool = False
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Render either implementation once for HTTP or Celery using the request's visibility policy."""
    detail = bool(request.detail_view)
    if streaming:
        return render_events(application.invoke_stream(request), chat=chat, detail=detail)
    result = application.invoke(request)
    return chat_blocking_response(result, detail=detail) if chat else blocking_response(result)
