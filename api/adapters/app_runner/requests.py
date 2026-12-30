"""Workflow request builders and response conversion."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RuntimeExecutionMode

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.entities.task_entities import (
    AppStreamResponse,
    ChatbotAppStreamResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    PingStreamResponse,
    WorkflowAppStreamResponse,
)
from graphon.file import File
from models.account import Account
from models.enums import EndUserType
from models.model import App, EndUser
from models.workflow import Workflow
from services.app_runtime.events import (
    FLAT_EVENT_KINDS,
    populate_application_event,
)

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
        "" if invoke_from in {InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI} else str(args.get("parent_message_id") or "")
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
    target_node_id: str = "",
    allow_pause: bool = True,
    files_json: bytes = b"",
    connection_context_json: bytes = b"",
    extras_json: bytes = b"",
) -> pb.InvokeRequest:
    """Snapshot an authorized Studio draft debugging invocation (workflow or chatflow, full or single-node)."""
    if execution_mode == RuntimeExecutionMode.SINGLE_STEP:
        if not target_node_id or root_node_id:
            raise ValueError("Single step requires one target and no graph root")
    elif target_node_id:
        raise ValueError("Only single step accepts a target")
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
        target_node_id=target_node_id,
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
