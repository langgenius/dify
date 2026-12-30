"""In-process Application adapter, Celery starter, and visibility-aware InvokeRequest builders."""

from __future__ import annotations

import hashlib
import json
import time
from collections import deque
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from threading import Condition, Lock
from typing import TYPE_CHECKING, Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RuntimeExecutionMode
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.entities.task_entities import (
    AppStreamResponse,
    ChatbotAppStreamResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    PingStreamResponse,
    WorkflowAppBlockingResponse,
    WorkflowAppPausedBlockingResponse,
    WorkflowAppStreamResponse,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from enums.creator import CreatorUserRole
from graphon.file import File
from models.account import Account
from models.enums import EndUserType, WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import Workflow
from repositories.entities.workflow_execution import WorkflowExecutionIdentity
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app_runtime.events import (
    FLAT_EVENT_KINDS,
    populate_application_event,
    run_state,
)

if TYPE_CHECKING:
    from core.app.apps.workflow.app_generator import WorkflowAppGenerator

_DETAIL_INVOKE_SOURCES = frozenset(
    {
        InvokeFrom.DEBUGGER,
        InvokeFrom.SERVICE_API,
    }
)


def _detail_view_for_surface(invoke_from: InvokeFrom) -> bool:
    """Only debugger and Service API callers receive internal node details and token usage."""
    return invoke_from in _DETAIL_INVOKE_SOURCES


def _serialize_input_value(value: Any) -> Any:
    """Convert prepared Graphon File inputs back to canonical wire dicts without leaking paths."""
    if isinstance(value, File):
        file_type = value.type.value if hasattr(value.type, "value") else str(value.type)
        transfer = (
            value.transfer_method.value if hasattr(value.transfer_method, "value") else str(value.transfer_method)
        )
        encoded: dict[str, Any] = {
            "type": file_type,
            "transfer_method": transfer,
        }
        if value.related_id:
            if transfer == "tool_file":
                encoded["tool_file_id"] = value.related_id
            else:
                encoded["upload_file_id"] = value.related_id
        if value.remote_url and transfer == "remote_url":
            encoded["url"] = value.remote_url
        if value.filename:
            encoded["filename"] = value.filename
        if value.extension:
            encoded["extension"] = value.extension
        if value.mime_type:
            encoded["mime_type"] = value.mime_type
        if isinstance(value.size, int) and value.size >= 0:
            encoded["size"] = value.size
        return encoded
    if isinstance(value, Mapping):
        return {str(k): _serialize_input_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_input_value(item) for item in value]
    return value


def _encode_inputs_json(inputs: Mapping[str, Any]) -> bytes:
    return json.dumps(_serialize_input_value(inputs), ensure_ascii=False, allow_nan=False).encode()


def _encode_files_json(files: Sequence[Any] | None) -> bytes:
    if not files:
        return b""
    return json.dumps(_serialize_input_value(list(files)), ensure_ascii=False, allow_nan=False).encode()


def application_events(
    stream: Iterable[AppStreamResponse],
    *,
    detail: bool,
    format_error: Callable[[Exception], Mapping[str, object]],
    filter_metadata: Callable[[dict[str, Any]], dict[str, Any]],
) -> Iterator_ApplicationEvent:
    """Translate one local AppStreamResponse stream to typed ApplicationEvents."""
    for seq, chunk in enumerate(stream, 1):
        response = chunk.stream_response
        kind = response.event.value
        event = pb.ApplicationEvent(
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
            populate_application_event(event, kind, format_error(response.err))
        else:
            data = response.model_dump(mode="json") if detail else response.to_ignore_detail_dict()
            data.pop("event", None)
            data.pop("task_id", None)
            if run_id := data.pop("workflow_run_id", None):
                event.run_id = run_id
            if not detail and isinstance(response, MessageEndStreamResponse):
                data["metadata"] = filter_metadata(data.get("metadata", {}))
            populate_application_event(event, kind, data if kind in FLAT_EVENT_KINDS else data["data"])
        yield event


type Iterator_ApplicationEvent = Generator[pb.ApplicationEvent]


def invoke_response(response: WorkflowAppBlockingResponse | WorkflowAppPausedBlockingResponse) -> pb.InvokeResponse:
    """Preserve task identity, timing, explicit empty outputs and the complete pause payload."""
    data = response.data
    result = pb.InvokeResponse(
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


def _validate_published_actor(*, app: App, user: Account | EndUser, invoke_from: InvokeFrom) -> None:
    if invoke_from == InvokeFrom.SERVICE_API:
        if (
            not isinstance(user, EndUser)
            or user.tenant_id != app.tenant_id
            or user.app_id != app.id
            or user.type not in (EndUserType.SERVICE_API, EndUserType.MCP)
        ):
            raise ValueError("Invalid Service API actor scope")
        return
    if invoke_from == InvokeFrom.WEB_APP:
        if (
            not isinstance(user, EndUser)
            or user.tenant_id != app.tenant_id
            or user.app_id != app.id
            or user.type != EndUserType.BROWSER
        ):
            raise ValueError("Invalid WebApp actor scope")
        return
    if invoke_from == InvokeFrom.EXPLORE:
        if not isinstance(user, Account):
            raise ValueError("Invalid Explore actor scope")
        return
    if invoke_from == InvokeFrom.OPENAPI:
        if isinstance(user, Account):
            return
        if (
            isinstance(user, EndUser)
            and user.tenant_id == app.tenant_id
            and user.app_id == app.id
            and user.type in (EndUserType.OPENAPI, EndUserType.SERVICE_API, EndUserType.BROWSER)
        ):
            return
        raise ValueError("Invalid OpenAPI actor scope")
    raise ValueError("Unsupported published invoke_from")


def workflow_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str | None,
    call_depth: int,
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
    files_json: bytes = b"",
    connection_context_json: bytes = b"",
    extras_json: bytes = b"",
) -> pb.InvokeRequest:
    """Snapshot an authorized published invocation before dispatch. Reject mismatched actor or revision."""
    _validate_published_actor(app=app, user=user, invoke_from=invoke_from)
    raw_files = args.get("files")
    if not files_json and raw_files:
        if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
            raise ValueError("Invalid workflow files")
        files_json = _encode_files_json(raw_files)
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid published workflow scope")
    user_from = UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        run_id=run_id,
        execution_mode=RuntimeExecutionMode.NORMAL,
        root_node_id=root_node_id or "",
        call_depth=call_depth,
        allow_pause=True,
        detail_view=_detail_view_for_surface(invoke_from),
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=user_from,
            invoke_from=invoke_from,
        ),
        inputs_json=_encode_inputs_json(args["inputs"]),
        files_json=files_json,
        connection_context_json=connection_context_json,
        extras_json=extras_json,
    )


def chatflow_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
    files_json: bytes = b"",
    connection_context_json: bytes = b"",
    extras_json: bytes = b"",
) -> pb.InvokeRequest:
    """Snapshot an authorized published chatflow invocation before dispatch."""
    _validate_published_actor(app=app, user=user, invoke_from=invoke_from)
    query = args.get("query")
    raw_files = args.get("files")
    if not files_json and raw_files:
        if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
            raise ValueError("Invalid chatflow files")
        files_json = _encode_files_json(raw_files)
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or not isinstance(query, str)
        or not query
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid published chatflow scope")
    user_from = UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER
    parent_msg_id = (
        ""
        if invoke_from in {InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI}
        else str(args.get("parent_message_id") or "")
    )
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        run_id=run_id,
        execution_mode=RuntimeExecutionMode.NORMAL,
        conversation_id=str(args.get("conversation_id") or ""),
        parent_message_id=parent_msg_id,
        query=query.replace("\x00", ""),
        allow_pause=True,
        detail_view=_detail_view_for_surface(invoke_from),
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=user_from,
            invoke_from=invoke_from,
        ),
        inputs_json=_encode_inputs_json(args["inputs"]),
        files_json=files_json,
        connection_context_json=connection_context_json,
        extras_json=extras_json,
    )


def draft_workflow_request(
    *,
    app: App,
    workflow: Workflow,
    account: Account,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str | None = None,
    execution_mode: str = RuntimeExecutionMode.DRAFT,
    allow_pause: bool = True,
    files_json: bytes = b"",
    connection_context_json: bytes = b"",
    extras_json: bytes = b"",
) -> pb.InvokeRequest:
    """Snapshot an authorized Studio draft debugging invocation (workflow or chatflow, full or single-node)."""
    raw_files = args.get("files")
    if not files_json and raw_files:
        if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
            raise ValueError("Invalid draft files")
        files_json = _encode_files_json(raw_files)
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version != Workflow.VERSION_DRAFT
        or not run_id
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid Studio draft scope")
    generation = max(1, int(hashlib.sha256(workflow.graph.encode()).hexdigest()[:12], 16))
    query = args.get("query")
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        generation=generation,
        run_id=run_id,
        execution_mode=execution_mode,
        root_node_id=root_node_id or "",
        conversation_id=str(args.get("conversation_id") or ""),
        parent_message_id=str(args.get("parent_message_id") or ""),
        query=query.replace("\x00", "") if isinstance(query, str) else "",
        allow_pause=allow_pause,
        detail_view=True,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=account.id,
            user_from=UserFrom.ACCOUNT,
            invoke_from=InvokeFrom.DEBUGGER,
        ),
        inputs_json=_encode_inputs_json(args["inputs"]),
        files_json=files_json,
        connection_context_json=connection_context_json,
        extras_json=extras_json,
    )


def trigger_workflow_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str,
    trigger_delivery_id: str,
    files_json: bytes = b"",
) -> pb.InvokeRequest:
    """Snapshot an authorized async trigger workflow invocation before dispatch."""
    raw_files = args.get("files")
    if not files_json and raw_files:
        if not isinstance(raw_files, Sequence) or isinstance(raw_files, (str, bytes)):
            raise ValueError("Invalid trigger files")
        files_json = _encode_files_json(raw_files)
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or not root_node_id
        or not trigger_delivery_id
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid trigger workflow scope")
    if isinstance(user, EndUser) and (user.tenant_id != app.tenant_id or user.app_id != app.id):
        raise ValueError("Invalid trigger EndUser scope")
    user_from = UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        run_id=run_id,
        execution_mode=RuntimeExecutionMode.NORMAL,
        root_node_id=root_node_id,
        trigger_delivery_id=trigger_delivery_id,
        call_depth=0,
        allow_pause=True,
        detail_view=True,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=user_from,
            invoke_from=InvokeFrom.TRIGGER,
        ),
        inputs_json=_encode_inputs_json(args["inputs"]),
        files_json=files_json,
    )


class CeleryStarter:
    """Bind one authorized request to the existing serialized task, without retaining ORM objects."""

    def __init__(self, request: pb.InvokeRequest, enqueue: Callable[[], None]) -> None:
        self._expected = pb.InvokeRequest()
        self._expected.CopyFrom(request)
        self._enqueue = enqueue
        self._lock = Lock()
        self._accepted = False

    def start(self, request: pb.InvokeRequest) -> pb.StartResponse:
        if request != self._expected:
            raise ValueError("Invocation differs from authorized request")
        with self._lock:
            if not self._accepted:
                self._enqueue()
                self._accepted = True
        return pb.StartResponse(run_id=self._expected.run_id, accepted=True)


class ClaimedWorkflow:
    """A single pause already claimed by Celery with its saved graph, actor, grants and stream filter."""

    def __init__(self, *, app_id: str, run_id: str, restore: Callable[[], Generator[pb.ApplicationEvent]]) -> None:
        self._expected = pb.ResumeRunRequest(app_id=app_id, run_id=run_id)
        self._restore = restore
        self._claimed = Lock()

    def resume_run(self, request: pb.ResumeRunRequest) -> Generator[pb.ApplicationEvent]:
        if request != self._expected:
            raise ValueError("Resume differs from claimed workflow")
        if not self._claimed.acquire(blocking=False):
            raise ValueError("Already resumed")
        return self._restore()


class EmbeddedApplication:
    """Execute one published Service API workflow inside the API or Celery process."""

    def __init__(
        self,
        *,
        generator: WorkflowAppGenerator,
        app: App,
        workflow: Workflow,
        user: EndUser,
        pause: PauseStateLayerConfig,
        args: Mapping[str, Any],
        run_id: str,
        root_node_id: str | None,
        call_depth: int,
    ) -> None:
        self._generator = generator
        self._admitted = Lock()
        self._changed = Condition()
        self._events: deque[bytes] = deque()
        self._size = self._last_seq = 0
        self._streaming = self._closed = False
        self._app = app
        self._workflow = workflow
        self._user = user
        self._pause = pause
        self._args = dict(args)
        self._request = workflow_request(
            app=app,
            workflow=workflow,
            user=user,
            args=args,
            run_id=run_id,
            root_node_id=root_node_id,
            call_depth=call_depth,
        )

    def request(self) -> pb.InvokeRequest:
        request = pb.InvokeRequest()
        request.CopyFrom(self._request)
        return request

    def _execute(
        self, request: pb.InvokeRequest, *, streaming: bool
    ) -> pb.InvokeResponse | Generator[pb.ApplicationEvent]:
        if request != self._request:
            raise ValueError("Invocation differs from authorized request")
        if not self._admitted.acquire(blocking=False):
            raise ValueError("Run already admitted")
        gen_args: dict[str, Any] = {**self._args, "inputs": json.loads(request.inputs_json)}
        if request.files_json:
            gen_args["files"] = json.loads(request.files_json)
        return self._generator.generate(
            typed=True,
            app_model=self._app,
            workflow=self._workflow,
            user=self._user,
            execution_identity=WorkflowExecutionIdentity(user_id=self._user.id, user_from=UserFrom.END_USER),
            args=gen_args,
            invoke_from=InvokeFrom.SERVICE_API,
            streaming=streaming,
            call_depth=request.call_depth,
            workflow_run_id=request.run_id,
            root_node_id=request.root_node_id or None,
            pause_state_config=self._pause,
            allow_human_input=request.allow_pause,
        )

    def invoke(self, request: pb.InvokeRequest) -> pb.InvokeResponse:
        result = self._execute(request, streaming=False)
        if (
            not isinstance(result, pb.InvokeResponse)
            or result.run_id != request.run_id
            or result.workflow_id != request.revision_id
        ):
            raise ValueError("Invalid workflow response")
        return result

    def invoke_stream(self, request: pb.InvokeRequest) -> Generator[pb.ApplicationEvent]:
        events = self._execute(request, streaming=True)
        if not isinstance(events, Generator):
            raise ValueError("Expected workflow stream")
        return self._record(events)

    def _record(self, events: Generator[pb.ApplicationEvent]) -> Generator[pb.ApplicationEvent]:
        with self._changed:
            self._streaming = True
        try:
            for event in events:
                if event.run_id and event.run_id != self._request.run_id:
                    raise ValueError("Unexpected event owner")
                event.run_id = self._request.run_id
                wire = event.SerializeToString()
                with self._changed:
                    if event.seq != self._last_seq + 1:
                        raise ValueError("Unexpected event sequence")
                    self._last_seq = event.seq
                    self._events.append(wire)
                    self._size += len(wire)
                    while len(self._events) > 512 or self._size > 4 << 20:
                        self._size -= len(self._events.popleft())
                    self._changed.notify_all()
                yield event
        finally:
            with self._changed:
                self._closed = True
                self._changed.notify_all()
            events.close()

    def attach_event_stream(self, request: pb.AttachStreamRequest) -> Generator[pb.ApplicationEvent]:
        if (
            request.app_id != self._request.app_id
            or request.run_id != self._request.run_id
            or (request.tenant_id and request.tenant_id != self._request.actor.tenant_id)
        ):
            raise LookupError("Unknown workflow run")
        if request.include_state_snapshot or request.continue_on_pause:
            raise NotImplementedError("Only cursor replay is supported")
        cursor = request.after_seq
        while True:
            with self._changed:
                if not self._streaming:
                    raise LookupError("No local stream")
                if cursor > self._last_seq:
                    raise IndexError("Cursor ahead of stream")
                while not self._closed and cursor == self._last_seq:
                    self._changed.wait()
                if cursor == self._last_seq:
                    return
                index = cursor - (self._last_seq - len(self._events))
                if index < 0:
                    raise IndexError("Cursor outside replay window")
                wire = self._events[index]
            cursor += 1
            yield pb.ApplicationEvent.FromString(wire)

    def get_run_status(self, request: pb.GetRunStatusRequest) -> pb.RunStatusResponse:
        expected = self._request
        if (
            request.app_id != expected.app_id
            or request.run_id != expected.run_id
            or (request.tenant_id and request.tenant_id != expected.actor.tenant_id)
        ):
            raise LookupError("Unknown workflow run")
        sessions = self._pause.session_factory
        repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(
            sessionmaker(sessions) if isinstance(sessions, Engine) else sessions
        )
        record = repo.get_workflow_run_by_id(
            tenant_id=expected.actor.tenant_id, app_id=request.app_id, run_id=request.run_id
        )
        if (
            not record
            or record.workflow_id != expected.revision_id
            or record.created_by != expected.actor.user_id
            or record.created_by_role != CreatorUserRole.END_USER
            or record.triggered_from != WorkflowRunTriggeredFrom.APP_RUN
        ):
            raise LookupError("Unknown workflow run")
        with self._changed:
            last_seq = self._last_seq
        return pb.RunStatusResponse(
            last_seq=last_seq,
            run_id=record.id,
            workflow_id=record.workflow_id,
            task_id=record.task_id or "",
            status=record.status.name,
            state=run_state(record.status),
            outputs_json=(record.outputs or "").encode(),
            error=record.error or "",
        )
