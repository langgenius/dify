"""Project Graphon's response-filtered engine stream onto the application wire contract."""

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime

from dify_app_proto.application.v1 import application_pb2 as app
from graphon import engine_events as ge
from graphon.engine_events import EngineEvent
from graphon.enums import WorkflowNodeExecutionMetadataKey as Key
from graphon.file.constants import maybe_file_object
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter


def _json(value: object) -> bytes:
    encoded = WorkflowRuntimeTypeConverter().value_to_json_encodable_recursive(value)
    return json.dumps(encoded, ensure_ascii=False, allow_nan=False).encode()


def _files(outputs: bytes) -> bytes:
    values = json.loads(outputs or b"{}").values()
    return _json(
        [
            item
            for value in values
            for item in (value if isinstance(value, list) else [value])
            if maybe_file_object(item)
        ]
    )


def _seconds(value: datetime) -> float:
    # Graphon uses naive UTC, independent of the worker's local time zone.
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).timestamp()


NodeLifecycle = ge.NodeRunStartedEvent | ge.NodeRunSucceededEvent | ge.NodeRunFailedEvent | ge.NodeRunExceptionEvent
ContainerStart = ge.NodeRunIterationStartedEvent | ge.NodeRunLoopStartedEvent
ContainerNext = ge.NodeRunIterationNextEvent | ge.NodeRunLoopNextEvent
ContainerEnd = (
    ge.NodeRunIterationSucceededEvent
    | ge.NodeRunIterationFailedEvent
    | ge.NodeRunLoopSucceededEvent
    | ge.NodeRunLoopFailedEvent
)


class EventProjector:
    def __init__(
        self,
        request: app.InvokeRequest,
        emit: Callable[[app.ApplicationEvent], None],
        *,
        message_id: str = "",
        last_seq: int = 0,
        form_id: str = "",
        previous_steps: int = 0,
    ) -> None:
        self._request = request
        self.system_inputs: dict[str, object] = {}
        self._emit = emit
        self._message_id = message_id
        self._form_id = form_id
        self._started = time.monotonic()
        self._seq = last_seq
        self._index = previous_steps
        self._exceptions = 0
        self._nodes: dict[str, app.NodeEvent] = {}
        self._containers: dict[str, str] = {}
        self.result = app.InvokeResponse(
            run_id=request.run_id,
            workflow_id=request.revision_id or request.app_id,
            state=app.RUN_STATE_FAILED,
            status="FAILED",
            error="Graph execution failed",
            created_at=int(time.time()),
        )

    def _publish(self, event: app.ApplicationEvent, *nullable: str) -> None:
        self._seq += 1
        event.seq = self._seq
        event.timestamp_ms = time.time_ns() // 1_000_000
        event.task_id = self.result.task_id
        event.event_type = event.WhichOneof("event") or ""
        # Chat message models have no workflow_run_id. The API renders any nonempty run_id.
        if not self._message_id or event.event_type not in {"reasoning_chunk", "message", "message_end", "error"}:
            event.run_id = self.result.run_id
        if self._message_id:
            event.message_id = self._message_id
            event.conversation_id = self._request.conversation_id
            event.created_at = self.result.created_at
        if nullable:
            body = getattr(event, event.event_type)
            present = {field.name.removesuffix("_json") for field, _ in body.ListFields()}
            event.null_fields.extend(name for name in nullable if name not in present)
        self._emit(event)

    def _record_time(self) -> None:
        self.result.finished_at = int(time.time())
        self.result.elapsed_time = time.monotonic() - self._started

    def project(self, event: EngineEvent) -> None:
        result = self.result
        match event:
            case ge.GraphRunStartedEvent():
                started = app.WorkflowStarted(
                    id=result.run_id,
                    workflow_id=result.workflow_id,
                    inputs_json=_json(json.loads(self._request.inputs_json or b"{}") | self.system_inputs),
                    created_at=result.created_at,
                    reason=event.reason,
                )
                self._publish(app.ApplicationEvent(workflow_started=started))
            case ge.GraphRunSucceededEvent() | ge.GraphRunPartialSucceededEvent():
                self._record_time()
                result.outputs_json = _json(event.outputs)
                result.ClearField("error")
                if isinstance(event, ge.GraphRunPartialSucceededEvent):
                    result.state, result.status = app.RUN_STATE_PARTIAL_SUCCEEDED, "PARTIAL_SUCCEEDED"
                    self._exceptions = event.exceptions_count
                else:
                    result.state, result.status = app.RUN_STATE_SUCCEEDED, "SUCCEEDED"
                if self._message_id:
                    end = app.MessageEvent(
                        id=self._message_id, metadata_json=b"{}", files_json=_files(result.outputs_json)
                    )
                    self._publish(app.ApplicationEvent(message_end=end))
            case ge.GraphRunFailedEvent():
                self._record_time()
                result.state, result.status = app.RUN_STATE_FAILED, "FAILED"
                result.error = event.error if self._request.detail_view else "Graph execution failed"
                self._exceptions = event.exceptions_count
                if self._message_id:
                    error = app.StreamError(code="invalid_param", status=400, message=f"Run failed: {result.error}")
                else:
                    error = app.StreamError(code="workflow_failed", status=500, message=result.error)
                self._publish(app.ApplicationEvent(error=error))
            case ge.GraphRunAbortedEvent():
                self._record_time()
                result.state, result.status = app.RUN_STATE_STOPPED, "STOPPED"
                result.error = event.reason or "Stopped"
                result.ClearField("outputs_json")
            case ge.NodeRunHumanInputFormFilledEvent():
                filled = app.HumanInputEvent(
                    form_id=self._form_id or event.id,
                    node_id=event.node_id,
                    node_title=event.node_title,
                    rendered_content=event.rendered_content,
                    action_id=event.action_id,
                    action_text=event.action_text,
                    submitted_data_json=_json(event.submitted_data)
                    if self._request.detail_view or not event.submitted_data
                    else b"",
                )
                self._publish(app.ApplicationEvent(human_input_form_filled=filled), "submitted_data")
            case ge.NodeRunHumanInputFormTimeoutEvent():
                timeout = app.HumanInputEvent(
                    form_id=self._form_id or event.id,
                    node_id=event.node_id,
                    node_title=event.node_title,
                    expiration_time=int(_seconds(event.expiration_time)),
                )
                self._publish(app.ApplicationEvent(human_input_form_timeout=timeout))
            case _ if isinstance(event, NodeLifecycle):
                self._node(event)
            case _ if isinstance(event, ContainerStart | ContainerNext | ContainerEnd):
                self._container(event)
            case ge.NodeRunStreamChunkEvent():
                if self._message_id:
                    message = app.MessageEvent(
                        id=self._message_id, answer=event.chunk, from_variable_selector=event.selector
                    )
                    chunk = app.ApplicationEvent(message=message)
                else:
                    text = app.TextEvent(text=event.chunk, from_variable_selector=event.selector)
                    chunk = app.ApplicationEvent(text_chunk=text)
                if not event.selector:
                    chunk.empty_lists.append("from_variable_selector")
                self._publish(chunk)
            case ge.NodeRunReasoningChunkEvent() if event.chunk or event.is_final:
                reasoning = app.ReasoningChunk(
                    reasoning=event.chunk,
                    node_id=event.node_id,
                    is_final=event.is_final,
                    message_id=self._message_id or None,
                )
                self._publish(app.ApplicationEvent(reasoning_chunk=reasoning), "message_id")

    def _node(self, event: NodeLifecycle) -> None:
        # Retry is a subclass of Started, but belongs to the original execution.
        retry = isinstance(event, ge.NodeRunRetryEvent)
        starting = isinstance(event, ge.NodeRunStartedEvent) and not retry
        if starting:
            self._index += 1
        if event.node_type in ("iteration", "loop"):
            return  # Container events have their own lifecycle.
        detail = self._request.detail_view
        run = event.node_run_result
        parent = self._containers.get(event.container_id)
        node = app.NodeEvent(
            id=event.id,
            node_id=event.node_id,
            node_type=event.node_type,
            title=event.node_title if isinstance(event, ge.NodeRunStartedEvent) else "",
            index=self._index if starting else 0,
            created_at=int(_seconds(event.start_at)),
            predecessor_node_id=event.predecessor_node_id if isinstance(event, ge.NodeRunStartedEvent) else None,
            iteration_id=run.metadata.get(Key.ITERATION_ID) or (event.container_id if parent == "iteration" else None),
            loop_id=run.metadata.get(Key.LOOP_ID) or (event.container_id if parent == "loop" else None),
        )
        nullable = ("predecessor_node_id", "iteration_id", "loop_id", "inputs")
        if isinstance(event, ge.NodeRunStartedEvent) and not retry:
            self._nodes[event.id] = node
            start = app.ApplicationEvent(node_started=node)
            start.node_started.extras_json = _json(event.extras) if detail else b"{}"
            if detail:
                start.node_started.inputs_json = _json(run.inputs) if run.inputs else b""
                start.node_started.inputs_truncated = False
                nullable += ("agent_strategy",)
            self._publish(start, *nullable)
            return

        snapshot = self._nodes.get(event.id) if retry else self._nodes.pop(event.id, None)
        if snapshot is not None:
            node.MergeFrom(snapshot)
        finished = time.time()
        if isinstance(event, ge.NodeRunRetryEvent):
            node.status = "retry"
            node.retry_index = event.retry_index
        elif isinstance(event, (ge.NodeRunSucceededEvent, ge.NodeRunFailedEvent, ge.NodeRunExceptionEvent)):
            if event.finished_at:
                finished = _seconds(event.finished_at)
            if isinstance(event, ge.NodeRunSucceededEvent):
                node.status = "succeeded"
            else:
                node.status = "failed" if isinstance(event, ge.NodeRunFailedEvent) else "exception"
        node.finished_at = int(finished)
        node.elapsed_time = max(0, finished - _seconds(event.start_at))
        node.files_json = b"[]"
        if detail:
            node.inputs_json = _json(run.inputs)
            node.process_data_json = _json(run.process_data)
            # Graphon's Start outputs flatten the entire variable pool, including host-only variables.
            node.outputs_json = node.inputs_json if event.node_type == "start" else _json(run.outputs)
            node.inputs_truncated = node.process_data_truncated = node.outputs_truncated = False
            metadata = dict(run.metadata)
            if node.iteration_id:
                metadata[Key.ITERATION_ID] = node.iteration_id
            if node.loop_id:
                metadata[Key.LOOP_ID] = node.loop_id
            if metadata:
                node.execution_metadata_json = _json(metadata)
            node.files_json = _files(node.outputs_json)
            if isinstance(event, (ge.NodeRunFailedEvent, ge.NodeRunExceptionEvent, ge.NodeRunRetryEvent)):
                node.error = event.error
            elif run.error:
                node.error = run.error
        projected = app.ApplicationEvent(node_retry=node) if retry else app.ApplicationEvent(node_finished=node)
        self._publish(projected, *nullable, "process_data", "outputs", "error", "execution_metadata")

    def _container(self, event: ContainerStart | ContainerNext | ContainerEnd) -> None:
        detail = self._request.detail_view
        node = app.NodeEvent(
            id=event.node_id,
            node_id=event.node_id,
            node_type=event.node_type,
            title=event.node_title,
            extras_json=b"{}",
            created_at=int(time.time()),
        )
        if isinstance(event, ContainerNext):
            node.index = event.index
            if isinstance(event, ge.NodeRunLoopNextEvent):
                # WorkflowResponseConverter uses an empty placeholder, never the previous output.
                if detail:
                    node.pre_loop_output_json = b"{}"
                self._publish(app.ApplicationEvent(loop_next=node))
            else:
                self._publish(app.ApplicationEvent(iteration_next=node))
            return
        node.inputs_truncated = False
        if detail:
            node.inputs_json = _json(event.inputs)
        if isinstance(event, ContainerStart):
            self._containers[event.node_id] = event.node_type
            node.metadata_json = _json(event.metadata)
            if isinstance(event, ge.NodeRunLoopStartedEvent):
                self._publish(app.ApplicationEvent(loop_started=node))
            else:
                self._publish(app.ApplicationEvent(iteration_started=node))
            return
        finished = time.time()
        node.finished_at = int(finished)
        node.elapsed_time = max(0, finished - _seconds(event.start_at))
        node.steps = event.steps
        node.outputs_truncated = False
        if isinstance(event, (ge.NodeRunIterationFailedEvent, ge.NodeRunLoopFailedEvent)):
            node.status = "failed"
        else:
            node.status = "succeeded"
        if detail:
            node.outputs_json = _json(event.outputs)
            node.execution_metadata_json = _json(event.metadata)
            tokens = event.metadata.get("total_tokens")
            node.total_tokens = tokens if isinstance(tokens, int) else 0
        if isinstance(event, (ge.NodeRunLoopSucceededEvent, ge.NodeRunLoopFailedEvent)):
            self._publish(app.ApplicationEvent(loop_completed=node), "error")
        else:
            self._publish(app.ApplicationEvent(iteration_completed=node), "error")

    def finish(self) -> None:
        """Publish the settled outcome, including failures before the engine started."""
        result = self.result
        if result.state == app.RUN_STATE_PAUSED:
            result.ClearField("error")
            if not result.HasField("elapsed_time"):
                result.elapsed_time = time.monotonic() - self._started
            reasons = [json.loads(reason.payload_json) for reason in result.pause_reasons]
            reason = reasons[0] if len(reasons) == 1 else {}
            paused = app.WorkflowPaused(
                workflow_run_id=result.run_id,
                paused_nodes=result.paused_nodes,
                outputs_json=result.outputs_json or b"{}",
                reasons_json=_json(reasons),
                status="paused",
                created_at=result.created_at,
                elapsed_time=result.elapsed_time,
                total_tokens=result.total_tokens if self._request.detail_view else None,
                total_steps=result.total_steps,
                pause_id=reason.get("pause_id"),
                form_id=reason.get("form_id"),
            )
            event = app.ApplicationEvent(workflow_paused=paused)
            if not result.paused_nodes:
                event.empty_lists.append("paused_nodes")
            self._publish(event)
            return
        if not result.HasField("finished_at"):
            self._record_time()
        actor = self._request.actor
        # The host supplies EndUser.id, not the session_id used for created_by.user.
        creator = {"id": actor.user_id} if actor.user_from == "end-user" and actor.user_id else {}
        finished = app.WorkflowFinished(
            id=result.run_id,
            workflow_id=result.workflow_id,
            status=result.status.lower().replace("_", "-"),
            outputs_json=result.outputs_json,
            error=result.error or None,
            elapsed_time=result.elapsed_time,
            total_steps=result.total_steps,
            total_tokens=result.total_tokens if self._request.detail_view else None,
            exceptions_count=self._exceptions,
            created_at=result.created_at,
            finished_at=result.finished_at,
            created_by_json=_json(creator),
            files_json=_files(result.outputs_json),
        )
        self._publish(app.ApplicationEvent(workflow_finished=finished), "outputs", "error")
