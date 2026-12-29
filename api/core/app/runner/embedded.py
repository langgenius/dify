"""Bind one authorized Service API workflow to the in-process Application interface."""

import hashlib
import json
from collections import deque
from collections.abc import Callable, Generator, Mapping
from threading import Condition, Lock
from typing import Any

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RuntimeExecutionMode
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.app.runner.application import run_state
from enums.creator import CreatorUserRole
from models.account import Account
from models.enums import EndUserType, WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import Workflow
from repositories.entities.workflow_execution import WorkflowExecutionIdentity
from repositories.workflow.factory import WorkflowRepositoryFactory


def _validate_published_actor(*, app: App, user: Account | EndUser, invoke_from: InvokeFrom) -> None:
    if invoke_from == InvokeFrom.SERVICE_API:
        if (
            not isinstance(user, EndUser)
            or user.tenant_id != app.tenant_id
            or user.app_id != app.id
            or user.type != EndUserType.SERVICE_API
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
) -> pb.InvokeRequest:
    """Snapshot an authorized published invocation before dispatch. Reject mismatched actor or revision."""
    _validate_published_actor(app=app, user=user, invoke_from=invoke_from)
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or args.get("files")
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
        detail_view=True,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=user_from,
            invoke_from=invoke_from,
        ),
        inputs_json=json.dumps(args["inputs"], ensure_ascii=False, allow_nan=False).encode(),
    )


def chatflow_request(
    *,
    app: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    run_id: str,
    invoke_from: InvokeFrom = InvokeFrom.SERVICE_API,
) -> pb.InvokeRequest:
    """Snapshot an authorized published chatflow invocation before dispatch."""
    _validate_published_actor(app=app, user=user, invoke_from=invoke_from)
    query = args.get("query")
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or not isinstance(query, str)
        or not query
        or args.get("files")
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid published chatflow scope")
    user_from = UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        run_id=run_id,
        execution_mode=RuntimeExecutionMode.NORMAL,
        conversation_id=str(args.get("conversation_id") or ""),
        parent_message_id=str(args.get("parent_message_id") or ""),
        query=query.replace("\x00", ""),
        allow_pause=True,
        detail_view=True,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=user_from,
            invoke_from=invoke_from,
        ),
        inputs_json=json.dumps(args["inputs"], ensure_ascii=False, allow_nan=False).encode(),
    )


def draft_workflow_request(
    *,
    app: App,
    workflow: Workflow,
    account: Account,
    args: Mapping[str, Any],
    run_id: str,
    root_node_id: str | None = None,
) -> pb.InvokeRequest:
    """Snapshot an authorized Studio draft debugging invocation (workflow or chatflow, full or single-node)."""
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version != Workflow.VERSION_DRAFT
        or not run_id
        or not isinstance(args.get("inputs"), Mapping)
    ):
        raise ValueError("Invalid Studio draft scope")
    # Derive generation from graph content so Studio edits automatically bypass Go's revision cache.
    generation = max(1, int(hashlib.sha256(workflow.graph.encode()).hexdigest()[:12], 16))
    query = args.get("query")
    return pb.InvokeRequest(
        app_id=app.id,
        revision_id=workflow.id,
        generation=generation,
        run_id=run_id,
        execution_mode=RuntimeExecutionMode.DRAFT,
        root_node_id=root_node_id or "",
        conversation_id=str(args.get("conversation_id") or ""),
        parent_message_id=str(args.get("parent_message_id") or ""),
        query=query.replace("\x00", "") if isinstance(query, str) else "",
        allow_pause=True,
        detail_view=True,
        actor=pb.ActorContext(
            tenant_id=app.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=account.id,
            user_from=UserFrom.ACCOUNT,
            invoke_from=InvokeFrom.DEBUGGER,
        ),
        inputs_json=json.dumps(args["inputs"], ensure_ascii=False, allow_nan=False).encode(),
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
) -> pb.InvokeRequest:
    """Snapshot an authorized async trigger workflow invocation before dispatch."""
    if (
        workflow.tenant_id != app.tenant_id
        or workflow.app_id != app.id
        or workflow.version == Workflow.VERSION_DRAFT
        or not run_id
        or not root_node_id
        or not trigger_delivery_id
        or args.get("files")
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
        inputs_json=json.dumps(args["inputs"], ensure_ascii=False, allow_nan=False).encode(),
    )


class CeleryStarter:
    """Bind one authorized request to the existing serialized task, without retaining ORM objects."""

    def __init__(self, request: pb.InvokeRequest, enqueue: Callable[[], None]) -> None:
        """Freeze the request before the subscription callback can run on another thread."""
        self._expected = pb.InvokeRequest()
        self._expected.CopyFrom(request)
        self._enqueue = enqueue
        self._lock = Lock()
        self._accepted = False

    def start(self, request: pb.InvokeRequest) -> pb.StartResponse:
        """Enqueue matching requests once per subscription. Broker exceptions propagate to the subscription owner."""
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
        """Bind restoration to trusted state only. No request-supplied graph or form values are accepted."""
        self._expected = pb.ResumeRunRequest(app_id=app_id, run_id=run_id)
        self._restore = restore
        self._claimed = Lock()

    def resume_run(self, request: pb.ResumeRunRequest) -> Generator[pb.ApplicationEvent]:
        """Resume the claimed segment at most once, including when restoration fails."""
        if request != self._expected:
            raise ValueError("Resume differs from claimed workflow")
        if not self._claimed.acquire(blocking=False):
            raise ValueError("Already resumed")
        return self._restore()


class EmbeddedApplication:
    """Execute one published Service API workflow inside the API or Celery process.

    Only caller-resolved ORM objects grant access. Protobuf selectors must agree with that scope.
    """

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
        """Bind one published invocation after service policy checks. Keep trace context off the wire."""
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
        """Return a copy; mutation by a caller cannot change the admitted scope."""
        request = pb.InvokeRequest()
        request.CopyFrom(self._request)
        return request

    def _execute(
        self, request: pb.InvokeRequest, *, streaming: bool
    ) -> pb.InvokeResponse | Generator[pb.ApplicationEvent]:
        """Reject changes before starting the existing generator; it owns file checks, persistence and cleanup."""
        if request != self._request:
            raise ValueError("Invocation differs from authorized request")
        if not self._admitted.acquire(blocking=False):
            raise ValueError("Run already admitted")
        return self._generator.generate(
            typed=True,
            app_model=self._app,
            workflow=self._workflow,
            user=self._user,
            execution_identity=WorkflowExecutionIdentity(user_id=self._user.id, user_from=UserFrom.END_USER),
            args={**self._args, "inputs": json.loads(request.inputs_json)},
            invoke_from=InvokeFrom.SERVICE_API,
            streaming=streaming,
            call_depth=request.call_depth,
            workflow_run_id=request.run_id,
            root_node_id=request.root_node_id or None,
            pause_state_config=self._pause,
            allow_human_input=request.allow_pause,
        )

    def invoke(self, request: pb.InvokeRequest) -> pb.InvokeResponse:
        """Run synchronously and check the response is bound to the requested workflow."""
        result = self._execute(request, streaming=False)
        if (
            not isinstance(result, pb.InvokeResponse)
            or result.run_id != request.run_id
            or result.workflow_id != request.revision_id
        ):
            raise ValueError("Invalid workflow response")
        return result

    def invoke_stream(self, request: pb.InvokeRequest) -> Generator[pb.ApplicationEvent]:
        """Start immediately; the returned stream retains the worker join and file-access scopes."""
        events = self._execute(request, streaming=True)
        if not isinstance(events, Generator):
            raise ValueError("Expected workflow stream")
        return self._record(events)

    def _record(self, events: Generator[pb.ApplicationEvent]) -> Generator[pb.ApplicationEvent]:
        """The Celery publisher drives the stream. Retain immutable copies until eviction or object disposal."""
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
        """Follow this instance's publisher only. Reject foreign runs, cursor gaps and unsupported modes."""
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
        """Read only this actor's persisted run. Celery has no durable stream cursor."""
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
