"""Shared Workflow application boundary. Authorization belongs to the calling service."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any, Protocol

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub
from dify_runner_core.constants import EVENT_FORMAT_HEADER, EVENT_FORMAT_TYPED, INNER_API_KEY_HEADER

from core.app.entities.task_entities import WorkflowAppBlockingResponse, WorkflowAppPausedBlockingResponse
from core.app.runner.events import stream_response
from graphon.enums import WorkflowExecutionStatus


class Application(Protocol):
    """The common subset supported by local execution and the standalone endpoint."""

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse: ...
    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]: ...
    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse: ...


class Starter(Protocol):
    def start(self, request: app.InvokeRequest) -> app.StartResponse: ...


class Stopper(Protocol):
    def stop(self, request: app.StopRequest) -> app.StopResponse: ...


class Resumer(Protocol):
    def resume_run(self, request: app.ResumeRunRequest) -> Generator[app.ApplicationEvent]: ...


class Replay(Protocol):
    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]: ...


class GrpcApplication:
    def __init__(self, channel: grpc.Channel, *, key: str, timeout: float = 130) -> None:
        """Use a trusted caller-owned channel. No automatic failover or invocation retry."""
        if not key or not key.isascii() or not key.isprintable() or " " in key or timeout <= 0:
            raise ValueError("Invalid runner configuration")
        self._stub = ApplicationServiceStub(channel)
        self._metadata = ((INNER_API_KEY_HEADER, key),)
        self._typed = (*self._metadata, (EVENT_FORMAT_HEADER, EVENT_FORMAT_TYPED))
        self._timeout = timeout

    def health_check(self) -> app.HealthCheckResponse:
        """Query the configured runner once; propagate transport errors to the caller."""
        return self._stub.HealthCheck(app.HealthCheckRequest(), metadata=self._metadata, timeout=5)

    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse:
        """Pre-warm a published revision bundle on the configured runner."""
        return self._stub.Warmup(request, metadata=self._metadata, timeout=15)

    def start(self, request: app.InvokeRequest) -> app.StartResponse:
        """Admit once and return the epoch needed for Stop. A timeout leaves admission uncertain."""
        return self._stub.Start(request, metadata=self._metadata, timeout=self._timeout)

    def stop(self, request: app.StopRequest) -> app.StopResponse:
        """Submit an epoch-fenced stop. A stale epoch fails without cancelling a replacement run."""
        return self._stub.Stop(request, metadata=self._metadata, timeout=5)

    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]:
        """Observe an existing app-scoped run after the exclusive cursor. Never restart on gaps."""
        if not request.app_id or not request.run_id:
            raise ValueError("Missing replay scope")
        stream = self._stub.AttachEventStream(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def resume_run(self, request: app.ResumeRunRequest) -> Generator[app.ApplicationEvent]:
        """Resume once on iteration; propagate UNIMPLEMENTED when the worker cannot restore a pause."""
        stream = self._stub.ResumeRun(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse:
        """Submit one blocking request and propagate transport errors."""
        return self._stub.Invoke(request, metadata=self._metadata, timeout=self._timeout)

    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]:
        """Request typed events only; closing the observer leaves the admitted run executing."""
        stream = self._stub.InvokeStream(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse:
        """Read an app-scoped snapshot without submitting another invocation."""
        return self._stub.GetRunStatus(request, metadata=self._metadata, timeout=5)


def run_state(status: WorkflowExecutionStatus) -> app.RunState.ValueType:
    """Map persisted Graphon states to the wire enum, including partial success."""
    return app.RunState.Value("RUN_STATE_" + status.name)


def invoke_response(response: WorkflowAppBlockingResponse | WorkflowAppPausedBlockingResponse) -> app.InvokeResponse:
    """Preserve task identity, timing, explicit empty outputs and the complete pause payload."""
    data = response.data
    result = app.InvokeResponse(
        run_id=response.workflow_run_id,
        task_id=response.task_id,
        workflow_id=data.workflow_id,
        status=data.status.name,
        state=run_state(data.status),
        error=data.error or "",
        elapsed_time=data.elapsed_time,
        total_tokens=data.total_tokens,
        total_steps=data.total_steps,
        created_at=data.created_at,
        finished_at=data.finished_at,
    )
    if data.outputs is not None:
        result.outputs_json = json.dumps(data.outputs, ensure_ascii=False, allow_nan=False).encode()
    if isinstance(response, WorkflowAppPausedBlockingResponse):
        result.paused_nodes.extend(response.data.paused_nodes)
        for reason in response.data.reasons:
            result.pause_reasons.add(
                pause_type=reason.get("type") or reason.get("TYPE") or "",
                node_id=reason.get("node_id") or "",
                expire_at_unix=reason.get("expiration_time") or 0,
                payload_json=json.dumps(reason, ensure_ascii=False, allow_nan=False).encode(),
            )
    return result


def blocking_response(result: app.InvokeResponse) -> dict[str, Any]:
    """Render a typed response for the existing Workflow REST envelope without inventing usage."""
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


def chat_blocking_response(result: app.InvokeResponse) -> dict[str, Any]:
    """Render a typed blocking InvokeResponse for the Chatflow (Advanced Chat) REST envelope."""
    status = WorkflowExecutionStatus[result.status]
    if result.state and result.state != run_state(status):
        raise ValueError("Conflicting workflow states")
    if status == WorkflowExecutionStatus.FAILED:
        raise ValueError(result.error or "Chatflow execution failed")
    return {
        "event": "message",
        "task_id": result.task_id,
        "id": result.message_id,
        "message_id": result.message_id,
        "conversation_id": result.conversation_id,
        "mode": "advanced-chat",
        "answer": result.answer,
        "metadata": {},
        "created_at": result.created_at if result.HasField("created_at") else 0,
    }


def generate(
    application: Application, request: app.InvokeRequest, *, streaming: bool, chat: bool = False
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Render either implementation once for HTTP or Celery. Never resubmit after a dispatch failure."""
    if streaming:
        return render_events(application.invoke_stream(request), chat=chat)
    result = application.invoke(request)
    return chat_blocking_response(result) if chat else blocking_response(result)


def render_events(events: Generator[app.ApplicationEvent], *, chat: bool = False) -> Generator[dict[str, Any] | str]:
    """Close the producer on early exit as well as normal stream completion."""
    try:
        for event in events:
            yield stream_response(event, chat=chat)
    finally:
        events.close()
