"""Translate visibility-filtered application responses to the shared event contract."""

import json
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

from dify_app_proto.application.v1.application_pb2 import ApplicationEvent, WorkflowFinished, WorkflowStarted
from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.message import Message

from core.app.entities.task_entities import (
    AppStreamResponse,
    ChatbotAppStreamResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    PingStreamResponse,
    StreamEvent,
    WorkflowAppStreamResponse,
)
from graphon.enums import WorkflowExecutionStatus

_FLAT = frozenset(
    {
        StreamEvent.MESSAGE,
        StreamEvent.MESSAGE_END,
        StreamEvent.MESSAGE_REPLACE,
        StreamEvent.MESSAGE_FILE,
        StreamEvent.AGENT_MESSAGE,
        StreamEvent.AGENT_THOUGHT,
        StreamEvent.TTS_MESSAGE,
        StreamEvent.TTS_MESSAGE_END,
        StreamEvent.ERROR,
    }
)


def _populate(event: ApplicationEvent, kind: str, values: Mapping[str, Any]) -> None:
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
        elif not field.has_presence:  # Non-bytes scalars in event bodies are optional.
            if value:
                getattr(body, name).extend(value)
            else:
                event.empty_lists.append(name)
        else:
            setattr(body, name, value)


def application_events(
    stream: Iterable[AppStreamResponse],
    *,
    detail: bool,
    format_error: Callable[[Exception], Mapping[str, object]],
    filter_metadata: Callable[[dict[str, Any]], dict[str, Any]],
) -> Iterator[ApplicationEvent]:
    """Translate one local stream in order. Filter private data before constructing any protobuf field."""
    for seq, chunk in enumerate(stream, 1):
        response = chunk.stream_response
        kind = response.event.value
        event = ApplicationEvent(
            seq=seq, event_type=kind, timestamp_ms=time.time_ns() // 1_000_000, task_id=response.task_id
        )
        if isinstance(chunk, WorkflowAppStreamResponse):
            event.run_id = chunk.workflow_run_id or ""
        elif isinstance(chunk, ChatbotAppStreamResponse | CompletionAppStreamResponse):
            if isinstance(chunk, ChatbotAppStreamResponse):
                event.conversation_id = chunk.conversation_id
            event.message_id = chunk.message_id
            event.created_at = chunk.created_at
        if isinstance(response, PingStreamResponse):
            event.ping.SetInParent()
        elif isinstance(response, ErrorStreamResponse):
            _populate(event, kind, format_error(response.err))
        else:
            data = response.model_dump(mode="json") if detail else response.to_ignore_detail_dict()
            data.pop("event", None)
            data.pop("task_id", None)
            if run_id := data.pop("workflow_run_id", None):
                event.run_id = run_id
            if not detail and isinstance(response, MessageEndStreamResponse):
                data["metadata"] = filter_metadata(data.get("metadata", {}))
            _populate(event, kind, data if kind in _FLAT else data["data"])
        yield event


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
            event_type=StreamEvent.WORKFLOW_STARTED,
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
        event_type=StreamEvent.WORKFLOW_FINISHED,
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


def stream_response(event: ApplicationEvent, *, chat: bool) -> dict[str, Any] | str:
    """Render a visibility-filtered typed event. Never merge untrusted compatibility JSON into SSE."""
    kind = event.WhichOneof("event")
    if kind is None:
        raise ValueError("Missing typed application event")
    if kind == StreamEvent.PING:
        return StreamEvent.PING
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
    if kind != StreamEvent.ERROR:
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
    if kind in _FLAT:
        result.update(data)
    else:
        result["data"] = data
    return result
