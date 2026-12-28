from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import Any

from graphon.engine.container_handler.protocol import ContainerHandler
from graphon.engine.frame import ExecutionFrame, FrameRegistry
from graphon.engine.ready_queue import ResumeTask
from graphon.engine_events.base import NodeEvent
from graphon.engine_events.node import NodeRunFailedEvent, NodeRunPauseRequestedEvent
from graphon.enums import (
    BuiltinNodeTypes,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.file import File
from graphon.graph import Graph
from graphon.graph.graph import NodeFactory
from graphon.nodes.container_effects import (
    ContainerAwaitRequest,
    ContainerExecutionResult,
    ContainerNodeRunResult,
    ContainerValue,
    CustomContainerRequest,
    build_container_value,
)
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.container_state import (
    ContainerFrameState,
    CustomContainerFrameState,
    CustomContainerRunState,
    FrameRuntimeData,
)
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.variables.segments import ArrayFileSegment
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

from .node_factory import get_default_root_node_id
from .workflow_tool_container_types import (
    WORKFLOW_TOOL_INVOCATION_ID_KEY,
    WorkflowToolContainerPayload,
)
from .workflow_tool_sources import WorkflowToolSource

logger = logging.getLogger(__name__)

_RESERVED_TOOL_OUTPUTS = frozenset(("text", "json", "files"))
_FAILURE_SELECTOR_PREFIX = "__workflow_tool_container__"
_HIDDEN_CHILD_EVENT_KEY = "__dify_workflow_tool_child__"
_CONTAINER_METADATA_KEYS = frozenset(
    (
        WorkflowNodeExecutionMetadataKey.LOOP_ID,
        WorkflowNodeExecutionMetadataKey.LOOP_INDEX,
        WorkflowNodeExecutionMetadataKey.ITERATION_ID,
        WorkflowNodeExecutionMetadataKey.ITERATION_INDEX,
    )
)


type WorkflowToolEventListenerFactory[S] = Callable[
    [S, str, str], Callable[[NodeEvent], None]
]


def _save_workflow_tool_event(
    event: NodeEvent, listeners: Mapping[str, Callable[[NodeEvent], None]]
) -> None:
    child_event_data = event.node_run_result.process_data.get(_HIDDEN_CHILD_EVENT_KEY)
    child_frame_id = (
        child_event_data.get("frame_id")
        if isinstance(child_event_data, Mapping)
        else None
    )
    if (
        isinstance(child_frame_id, str)
        and (listener := listeners.get(child_frame_id)) is not None
    ):
        try:
            listener(event)
        except Exception:
            logger.exception(
                "Failed to persist Workflow Tool event: frame_id=%s, node_id=%s",
                child_frame_id,
                event.node_id,
            )


class WorkflowToolNestedContainerHandler:
    """Hide source node events while forwarding caller-owned form presentation."""

    presentation_events: tuple[type[NodeEvent], ...] = ()

    def __init__(
        self,
        frame_registry: FrameRegistry,
        *,
        handler_factory: Callable[[FrameRegistry], ContainerHandler],
        hidden_event_listener: Callable[[NodeEvent], None] | None = None,
        event_listeners: Mapping[str, Callable[[NodeEvent], None]] | None = None,
    ) -> None:
        self._handler = handler_factory(frame_registry)
        self._hidden_event_listener = hidden_event_listener
        self._event_listeners = event_listeners if event_listeners is not None else {}
        self.node_type = self._handler.node_type

    def restore_frame(self, frame_state: ContainerFrameState) -> None:
        self._handler.restore_frame(frame_state)

    def handle_request(
        self, *, invocation_id: str, request: ContainerAwaitRequest
    ) -> None:
        self._handler.handle_request(invocation_id=invocation_id, request=request)

    def prepare_frame_event(self, *, frame: ExecutionFrame, event: NodeEvent) -> None:
        # Source control flow belongs to the Workflow Tool, even when node IDs overlap.
        if _HIDDEN_CHILD_EVENT_KEY not in event.node_run_result.process_data:
            self._handler.prepare_frame_event(frame=frame, event=event)

    def should_emit(self, *, event: NodeEvent) -> bool:
        """Forward form presentation from source frames while hiding source lifecycle events."""
        should_emit = self._handler.should_emit(event=event)
        if (
            should_emit
            and _HIDDEN_CHILD_EVENT_KEY in event.node_run_result.process_data
        ):
            if isinstance(event, self.presentation_events):
                return True
            _save_workflow_tool_event(event, self._event_listeners)
            if self._hidden_event_listener is not None:
                self._hidden_event_listener(event)
            return False
        return should_emit

    def record_frame_failure(
        self, *, frame: ExecutionFrame, event: NodeRunFailedEvent
    ) -> None:
        self._handler.record_frame_failure(frame=frame, event=event)

    def complete_frame_if_ready(self, frame: ExecutionFrame) -> None:
        self._handler.complete_frame_if_ready(frame)


class WorkflowToolContainerHandler[S: WorkflowToolSource](ABC):
    """Schedule children on the parent's queues, with host-specific input and factory bindings."""

    presentation_events: tuple[type[NodeEvent], ...] = ()

    @property
    @abstractmethod
    def max_depth(self) -> int:
        """Return the admitted depth limit for this execution."""

    @abstractmethod
    def _build_variable_pool(
        self,
        *,
        parent_frame: ExecutionFrame,
        source: S,
        root_node_id: str,
        payload: WorkflowToolContainerPayload,
        run_state: CustomContainerRunState,
    ) -> VariablePool:
        """Validate fresh inputs and return an isolated pool; restored frames skip this step."""

    @abstractmethod
    def _build_factory(
        self,
        *,
        parent_frame: ExecutionFrame,
        source: S,
        state: RuntimeState,
        payload: WorkflowToolContainerPayload,
        run_state: CustomContainerRunState,
    ) -> NodeFactory:
        """Bind child dependencies before the frame becomes visible to Graphon."""

    def _bind_pause(
        self, frame: ExecutionFrame, event: NodeRunPauseRequestedEvent
    ) -> None:
        """Hosts with form support can record pause ownership before event filtering."""

    node_type = BuiltinNodeTypes.TOOL

    def __init__(
        self,
        frame_registry: FrameRegistry,
        *,
        sources: Mapping[str, S],
        hidden_event_listener: Callable[[NodeEvent], None] | None = None,
        event_listener_factory: WorkflowToolEventListenerFactory[S] | None = None,
        event_listeners: dict[str, Callable[[NodeEvent], None]] | None = None,
        execution_context_factory: Callable[
            [], AbstractContextManager[object]
        ] = nullcontext,
    ) -> None:
        self._frame_registry = frame_registry
        self._sources = sources
        self._hidden_event_listener = hidden_event_listener
        self._event_listener_factory = event_listener_factory
        self._event_listeners = event_listeners if event_listeners is not None else {}
        self._execution_context_factory = execution_context_factory

    def restore_frame(self, frame_state: ContainerFrameState) -> None:
        if not isinstance(frame_state, CustomContainerFrameState):
            raise TypeError(
                f"Workflow Tool handler cannot restore {frame_state.kind} frame"
            )
        variable_pool = frame_state.runtime_data.variable_pool
        if isinstance(variable_pool, str):
            raise TypeError(
                f"Workflow Tool frame {frame_state.frame_id} requires a local variable pool"
            )

        run_state = self._get_tool_run_state(frame_state.parent_invocation_id)
        payload = WorkflowToolContainerPayload.model_validate_json(run_state.payload)
        with self._execution_context_factory():
            self._create_frame(
                run_state=run_state,
                payload=payload,
                frame_id=frame_state.frame_id,
                runtime_data=frame_state.runtime_data,
                variable_pool=variable_pool.model_copy(deep=True),
            )

    def handle_request(
        self,
        *,
        invocation_id: str,
        request: ContainerAwaitRequest,
    ) -> None:
        if not isinstance(request, CustomContainerRequest):
            raise TypeError(
                f"Workflow Tool handler cannot handle {type(request).__name__}"
            )

        run_state = self._get_tool_run_state(invocation_id)
        payload = WorkflowToolContainerPayload.model_validate_json(request.payload)
        frame_id = f"{invocation_id}:workflow-tool"
        try:
            with self._execution_context_factory():
                child_frame = self._create_frame(
                    run_state=run_state,
                    payload=payload,
                    frame_id=frame_id,
                )
        except Exception as error:  # noqa: BLE001 - resume the caller with the child setup failure
            self._root_runtime_state().enqueue_ready_task(
                ResumeTask(
                    invocation_id=invocation_id,
                    result=ContainerExecutionResult(
                        metadata={},
                        steps=0,
                        node_run_result=ContainerNodeRunResult(
                            status=WorkflowNodeExecutionStatus.FAILED,
                            inputs={
                                key: build_container_value(value)
                                for key, value in payload.inputs_for_log.items()
                            },
                            error=str(error),
                            error_type=type(error).__name__,
                        ),
                    ),
                )
            )
            return
        self._root_runtime_state().put_container_frame(
            CustomContainerFrameState(
                frame_id=frame_id,
                parent_invocation_id=invocation_id,
                runtime_data=child_frame.state.snapshot_frame(copy_variable_pool=False),
            )
        )
        child_frame.scheduler.enqueue_node(child_frame.graph.root_node.id)

    def prepare_frame_event(self, *, frame: ExecutionFrame, event: NodeEvent) -> None:
        child_event_data = event.node_run_result.process_data.get(
            _HIDDEN_CHILD_EVENT_KEY
        )
        is_direct_workflow_tool_child = child_event_data is None
        if is_direct_workflow_tool_child and isinstance(event, NodeRunFailedEvent):
            # Graphon increments immediately after container preparation; only the outer Tool failure belongs here.
            frame.state.graph_execution.exceptions_count -= 1

        if isinstance(event, NodeRunPauseRequestedEvent):
            self._bind_pause(frame, event)
        # Preserve source ownership before outer containers add their own metadata.
        event.node_run_result.process_data = {
            **event.node_run_result.process_data,
            _HIDDEN_CHILD_EVENT_KEY: child_event_data
            or {
                "frame_id": frame.frame_id,
                "container_metadata": {
                    key: value
                    for key, value in event.node_run_result.metadata.items()
                    if key in _CONTAINER_METADATA_KEYS
                },
            },
        }

    def should_emit(self, *, event: NodeEvent) -> bool:
        """Persist hidden source events; forward form snapshots and outcomes to the caller.

        The caller needs the required snapshot before persisting a durable pause,
        and needs completion events to update the same form after resumption.
        Ordinary source node lifecycle events remain hidden.
        """
        if isinstance(event, self.presentation_events):
            return True
        _save_workflow_tool_event(event, self._event_listeners)
        if self._hidden_event_listener is not None:
            self._hidden_event_listener(event)
        return False

    def record_frame_failure(
        self, *, frame: ExecutionFrame, event: NodeRunFailedEvent
    ) -> None:
        # ponytail: Graphon custom frames have no metadata slot; scope the pool key to this invocation.
        frame.state.variable_pool.add(
            self._failure_selector(frame.frame_id),
            [event.error, event.node_run_result.error_type],
        )

    def complete_frame_if_ready(self, frame: ExecutionFrame) -> None:
        if not frame.scheduler.is_execution_complete():
            return

        frame_state = self._get_tool_frame_state(frame.frame_id)
        run_state = self._get_tool_run_state(frame_state.parent_invocation_id)
        payload = WorkflowToolContainerPayload.model_validate_json(run_state.payload)
        parent_frame = self._frame_registry[run_state.frame_id]
        failure_variable = frame.state.variable_pool.get(
            self._failure_selector(frame.frame_id)
        )
        error = error_type = ""
        if failure_variable is not None:
            failure = failure_variable.to_object()
            if (
                not isinstance(failure, list)
                or len(failure) != 2
                or not isinstance(failure[0], str)
                or not isinstance(failure[1], str | None)
            ):
                raise ValueError("Invalid Workflow Tool failure state")
            error, error_type = failure

        result = ContainerExecutionResult(
            metadata={},
            steps=frame.state.node_run_steps,
            node_run_result=ContainerNodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED
                if failure_variable is None
                else WorkflowNodeExecutionStatus.FAILED,
                inputs={
                    key: build_container_value(value)
                    for key, value in payload.inputs_for_log.items()
                },
                outputs=self._build_tool_outputs(frame.state.outputs)
                if failure_variable is None
                else {},
                error=error,
                error_type=error_type,
                llm_usage=frame.state.llm_usage,
            ),
        )

        parent_frame.state.enqueue_ready_task(
            ResumeTask(invocation_id=run_state.invocation_id, result=result)
        )
        self._root_runtime_state().pop_container_frame(frame.frame_id)
        self._frame_registry.remove(frame.frame_id)
        self._event_listeners.pop(frame.frame_id, None)

    def _create_frame(
        self,
        *,
        run_state: CustomContainerRunState,
        payload: WorkflowToolContainerPayload,
        frame_id: str,
        runtime_data: FrameRuntimeData | None = None,
        variable_pool: VariablePool | None = None,
    ) -> ExecutionFrame:
        """Reject unknown sources and excessive depth before publishing a child frame."""
        if payload.call_depth > self.max_depth:
            raise ValueError(f"Max workflow call depth {self.max_depth} reached.")

        parent_frame = self._frame_registry[run_state.frame_id]
        parent_node = parent_frame.graph.nodes[run_state.node_id]
        source = self._sources.get(payload.source_workflow_id)
        if source is None or source.app_id != payload.source_app_id:
            raise ValueError("Workflow Tool source was not found")
        graph_config = source.graph_config
        root_node_id = get_default_root_node_id(graph_config)

        if variable_pool is None:
            variable_pool = self._build_variable_pool(
                parent_frame=parent_frame,
                source=source,
                root_node_id=root_node_id,
                payload=payload,
                run_state=run_state,
            )
        state = self._build_runtime_state(
            parent_frame=parent_frame,
            variable_pool=variable_pool,
            runtime_data=runtime_data,
        )

        node_factory = self._build_factory(
            parent_frame=parent_frame,
            source=source,
            state=state,
            payload=payload,
            run_state=run_state,
        )
        graph = Graph.init(
            graph_config=graph_config,
            node_factory=node_factory,
            root_node_id=root_node_id,
        )
        if self._event_listener_factory is not None:
            parent_execution_id = (
                parent_frame.state.graph_execution.get_or_create_node_execution(
                    frame_id=run_state.frame_id,
                    node_id=run_state.node_id,
                ).execution_id
            )
            listener = self._event_listener_factory(
                source, parent_node.workflow_id, parent_execution_id
            )

            def save_child_event(event: NodeEvent) -> None:
                # Delivery runs after Graphon normalizes results and suppresses retry starts.
                event_to_save = event.model_copy(deep=True)
                child_event_data = event_to_save.node_run_result.process_data[
                    _HIDDEN_CHILD_EVENT_KEY
                ]
                event_to_save.node_run_result.metadata = {
                    key: value
                    for key, value in event_to_save.node_run_result.metadata.items()
                    if key not in _CONTAINER_METADATA_KEYS
                } | child_event_data["container_metadata"]
                event_to_save.node_run_result.process_data = {
                    key: value
                    for key, value in event_to_save.node_run_result.process_data.items()
                    if key != _HIDDEN_CHILD_EVENT_KEY
                } | {
                    WORKFLOW_TOOL_INVOCATION_ID_KEY: run_state.invocation_id,
                }
                if event_to_save.container_id == run_state.node_id:
                    event_to_save.container_id = ""
                listener(event_to_save)

            self._event_listeners[frame_id] = save_child_event
        return self._frame_registry.create(
            frame_id=frame_id,
            container_id=run_state.node_id,
            graph=graph,
            state=state,
        )

    @staticmethod
    def _build_runtime_state(
        *,
        parent_frame: ExecutionFrame,
        variable_pool: VariablePool,
        runtime_data: FrameRuntimeData | None,
    ) -> RuntimeState:
        state = RuntimeState(
            variable_pool=variable_pool,
            start_at=parent_frame.state.start_at,
            llm_usage=None if runtime_data is None else runtime_data.llm_usage,
            outputs=None if runtime_data is None else dict(runtime_data.outputs),
            node_run_steps=0 if runtime_data is None else runtime_data.node_run_steps,
            ready_queue=parent_frame.state.ready_queue,
            deferred_ready_queue=parent_frame.state.deferred_ready_queue,
            graph_execution=parent_frame.state.graph_execution,
        )
        if runtime_data is not None:
            state.restore_graph_state(
                node_states=runtime_data.graph_node_states,
                edge_states=runtime_data.graph_edge_states,
            )
        return state

    @staticmethod
    def _build_tool_outputs(
        workflow_outputs: Mapping[str, object],
    ) -> dict[str, ContainerValue]:
        json_outputs = (
            WorkflowRuntimeTypeConverter().to_json_encodable(workflow_outputs) or {}
        )
        tool_outputs: dict[str, Any] = {
            **{
                key: value
                for key, value in workflow_outputs.items()
                if key not in _RESERVED_TOOL_OUTPUTS
            },
            "text": json.dumps(json_outputs, ensure_ascii=False),
            "files": ArrayFileSegment(
                value=WorkflowToolContainerHandler._collect_files(workflow_outputs)
            ),
            "json": [json_outputs],
        }
        return {
            key: build_container_value(value) for key, value in tool_outputs.items()
        }

    @staticmethod
    def _collect_files(values: Mapping[str, object]) -> list[File]:
        files: list[File] = []

        def collect_files(value: object) -> None:
            if isinstance(value, File):
                files.append(value)
            elif isinstance(value, Mapping):
                for item in value.values():
                    collect_files(item)
            elif isinstance(value, Sequence) and not isinstance(
                value, str | bytes | bytearray
            ):
                for item in value:
                    collect_files(item)

        collect_files(values)
        return files

    def _root_runtime_state(self) -> RuntimeState:
        return self._frame_registry[ROOT_FRAME_ID].state

    @staticmethod
    def _failure_selector(frame_id: str) -> tuple[str, str]:
        return (f"{_FAILURE_SELECTOR_PREFIX}:{frame_id}", "failure")

    def _get_tool_run_state(self, invocation_id: str) -> CustomContainerRunState:
        run_state = self._root_runtime_state().get_container_run(invocation_id)
        if not isinstance(run_state, CustomContainerRunState):
            raise TypeError(f"Workflow Tool handler cannot use {run_state.kind} run")
        return run_state

    def _get_tool_frame_state(self, frame_id: str) -> CustomContainerFrameState:
        frame_state = self._root_runtime_state().get_container_frame(frame_id)
        if not isinstance(frame_state, CustomContainerFrameState):
            raise TypeError(
                f"Workflow Tool handler cannot use {frame_state.kind} frame"
            )
        return frame_state
