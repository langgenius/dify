"""Pre-migration execution oracle for differential tests only."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Generator, Mapping
from threading import Condition, Lock
from typing import TYPE_CHECKING, Any

from dify_app_proto.application.v1 import application_pb2 as pb
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from enums.creator import CreatorUserRole
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import Workflow
from repositories.entities.workflow_execution import WorkflowExecutionIdentity
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app_runtime.events import (
    run_state,
)
from tests.helpers.pause_context import PauseStateLayerConfig

if TYPE_CHECKING:
    from tests.helpers.workflow_generator import WorkflowAppGenerator

from adapters.app_runner.requests import workflow_request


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
