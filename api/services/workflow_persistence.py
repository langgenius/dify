"""Persist workflow execution events on behalf of the upper run orchestrator.

The aggregate constructs this observer and supplies its repositories, indexes,
and history before the engine starts. Engine events remain storage-agnostic.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from threading import Lock
from typing import Any, Protocol, override, runtime_checkable

from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import WorkflowRunCompleted

from configs import dify_config
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, WorkflowAppGenerateEntity
from core.logging.context import IdentityContext, get_logging_context, use_logging_context, validate_request_id
from core.tools.workflow_as_tool.repository import WorkflowToolSource
from core.workflow.node_execution import WorkflowNodeExecution as DifyWorkflowNodeExecution
from core.workflow.node_execution_process_data import (
    WORKFLOW_TOOL_ROOT_APP_ID_KEY,
    keep_agent_and_tool_ids,
    recover_agent_input_text_truncations,
)
from core.workflow.node_runtime import resolve_dify_run_context
from core.workflow.system_variables import SystemVariableKey
from core.workflow.variable_prefixes import SYSTEM_VARIABLE_NODE_ID
from core.workflow.workflow_run_outputs import project_node_outputs_for_workflow_run
from domain.workflow.retry_history import (
    RETRY_HISTORY_PROCESS_DATA_KEY,
    WorkflowNodeRetryAttempt,
    read_retry_history,
)
from extensions.tracing import application_tracing_hooks
from graphon.engine.layer import Layer
from graphon.engine_events import (
    EngineEvent,
    GraphRunAbortedEvent,
    GraphRunFailedEvent,
    GraphRunPartialSucceededEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
    NodeEvent,
    NodeRunExceptionEvent,
    NodeRunFailedEvent,
    NodeRunPauseRequestedEvent,
    NodeRunRetryEvent,
    NodeRunStartedEvent,
    NodeRunSucceededEvent,
)
from graphon.entities import WorkflowNodeExecution
from graphon.enums import (
    BuiltinNodeTypes,
    WorkflowExecutionStatus,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
    WorkflowType,
)
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from libs.datetime_utils import naive_utc_now, to_utc_timestamp
from repositories.entities.workflow_execution import WorkflowExecution
from services.workflow.inspector_events import (
    publish_node_changed as _inspector_publish_node_changed,
)
from services.workflow.inspector_events import (
    publish_workflow_completed as _inspector_publish_workflow_completed,
)
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _WorkflowToolCallerData:
    workflow_tool_root_app_id: str


@runtime_checkable
class _CallerPersistenceAwareNode(Protocol):
    """Report persistence failures that Graphon's best-effort hooks otherwise swallow."""

    def record_caller_persistence_result(self, *, error: Exception | None = None) -> None: ...


@dataclass(slots=True)
class PersistenceWorkflowInfo:
    """Static workflow metadata required for persistence."""

    workflow_id: str
    workflow_type: WorkflowType
    version: str
    graph_data: Mapping[str, Any]
    source_app_id: str | None = None


class WorkflowPersistenceLayer(Layer):
    """Engine layer that persists workflow and node execution state."""

    def __init__(
        self,
        *,
        application_generate_entity: AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity,
        workflow_info: PersistenceWorkflowInfo,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        trace_scope: TraceScope | None,
    ) -> None:
        super().__init__()
        self._application_generate_entity = application_generate_entity
        self._workflow_info = workflow_info
        self._workflow_execution_repository = workflow_execution_repository
        self._workflow_node_execution_repository = workflow_node_execution_repository
        self._trace_scope = trace_scope

        self._workflow_execution: WorkflowExecution | None = None
        self._node_execution_cache: dict[str, WorkflowNodeExecution] = {}
        self._node_run_indices: Mapping[str, int] = {}
        self._workflow_tool_layers: dict[tuple[str, str], WorkflowPersistenceLayer] = {}
        self._persisted_caller_execution_ids: set[str] = set()
        self._node_start_lock = Lock()

    @property
    def workflow_execution(self) -> WorkflowExecution:
        return self._get_workflow_execution()

    def set_node_run_indices(self, indices: Mapping[str, int]) -> None:
        """Consume the upper layer's indices, allocated before engine event delivery."""
        self._node_run_indices = indices

    def set_node_execution_history(self, executions: Sequence[WorkflowNodeExecution]) -> None:
        """Restore materialized history before execution starts or a source frame is scheduled."""
        self._node_execution_cache = {
            execution.node_execution_id or execution.id: execution for execution in executions
        }
        self._persisted_caller_execution_ids = set(self._node_execution_cache)

    def create_workflow_tool_event_listener(
        self,
        source: WorkflowToolSource,
        caller_workflow_id: str,
        caller_node_execution_id: str,
        *,
        node_executions: Sequence[WorkflowNodeExecution] = (),
    ) -> Callable[[NodeEvent], None]:
        """Persist hidden tool nodes under their source app, without creating another run."""
        key = (source.app_id, source.workflow_id)
        tool_layer = self._workflow_tool_layers.get(key)
        if tool_layer is None:
            tool_layer = WorkflowPersistenceLayer(
                application_generate_entity=self._application_generate_entity,
                workflow_info=PersistenceWorkflowInfo(
                    workflow_id=source.workflow_id,
                    workflow_type=WorkflowType.WORKFLOW,
                    version="",
                    graph_data=source.graph_config,
                    source_app_id=source.app_id,
                ),
                workflow_execution_repository=self._workflow_execution_repository,
                workflow_node_execution_repository=self._workflow_node_execution_repository.for_workflow_tool(
                    source.app_id
                ),
                # Hidden tool nodes belong to the caller's run, whose trace already covers them.
                trace_scope=None,
            )
            tool_layer.set_node_run_indices(self._node_run_indices)
            tool_layer.set_node_execution_history(node_executions)
            self._workflow_tool_layers[key] = tool_layer

        def on_node_event(event: NodeEvent) -> None:
            tool_layer._workflow_execution = self._get_workflow_execution()
            # Lifecycle ownership must survive independently of the configured run-log store.
            event.node_run_result.process_data = {
                **event.node_run_result.process_data,
                WORKFLOW_TOOL_ROOT_APP_ID_KEY: self._application_generate_entity.app_config.app_id,
            }
            if isinstance(event, NodeRunStartedEvent) and not isinstance(event, NodeRunRetryEvent):
                tool_layer._handle_node_started(
                    event,
                    caller_workflow_id=caller_workflow_id,
                    caller_node_execution_id=caller_node_execution_id,
                )
            else:
                tool_layer.on_event(event)

        return on_node_event

    # ------------------------------------------------------------------
    # Layer lifecycle
    # ------------------------------------------------------------------
    @override
    def on_node_run_start(self, node: Node) -> None:
        """Commit the caller before Graphon's worker advances the Agent generator.

        WorkflowRunIndex runs first, so the durable row uses the same index as
        published events. Source workflow nodes must use their source repository,
        including when the source workflow is the root workflow itself.
        """
        if node.node_type != BuiltinNodeTypes.AGENT or node.version() != "2":
            return
        if not isinstance(node, _CallerPersistenceAwareNode):
            # External Agent nodes share the same type and version but own their invocation lifecycle.
            return

        try:
            context = resolve_dify_run_context(node.run_context)
            layer = self
            if context.workflow_tool_invocation_id:
                layer = self._workflow_tool_layers[(context.app_id, node.workflow_id)]
                layer._workflow_execution = self._get_workflow_execution()
            with layer._node_start_lock:
                if node.execution_id not in layer._persisted_caller_execution_ids:
                    previous = layer._node_execution_cache.get(node.execution_id)
                    execution = DifyWorkflowNodeExecution(
                        id=previous.id if previous is not None else node.execution_id,
                        node_execution_id=node.execution_id,
                        workflow_id=layer._workflow_info.workflow_id,
                        workflow_execution_id=layer._get_workflow_execution().id_,
                        index=layer._node_run_indices[node.execution_id],
                        node_id=node.id,
                        node_type=node.node_type,
                        title=node.title,
                        status=WorkflowNodeExecutionStatus.RUNNING,
                        created_at=previous.created_at if previous is not None else naive_utc_now(),
                        process_data=asdict(
                            _WorkflowToolCallerData(
                                workflow_tool_root_app_id=self._application_generate_entity.app_config.app_id
                            )
                        )
                        if context.workflow_tool_invocation_id
                        else None,
                    )
                    layer._workflow_node_execution_repository.save_synchronously(execution)
                    layer._node_execution_cache[node.execution_id] = execution
                    layer._persisted_caller_execution_ids.add(node.execution_id)
        except Exception as error:
            node.record_caller_persistence_result(error=error)
            raise
        else:
            node.record_caller_persistence_result()

    @override
    def on_event(self, event: EngineEvent) -> None:
        match event:
            case GraphRunStartedEvent():
                self._handle_graph_run_started()
            case GraphRunSucceededEvent():
                self._handle_graph_run_succeeded(event)
            case GraphRunPartialSucceededEvent():
                self._handle_graph_run_partial_succeeded(event)
            case GraphRunFailedEvent():
                self._handle_graph_run_failed(event)
            case GraphRunAbortedEvent():
                self._handle_graph_run_aborted(event)
            case NodeRunRetryEvent():
                self._handle_node_retry(event)
            case NodeRunStartedEvent():
                self._handle_node_started(event)
            case NodeRunSucceededEvent():
                self._handle_node_succeeded(event)
            case NodeRunFailedEvent():
                self._handle_node_failed(event)
            case NodeRunExceptionEvent():
                self._handle_node_exception(event)
            case NodeRunPauseRequestedEvent():
                self._handle_node_pause_requested(event)

    # ------------------------------------------------------------------
    # Graph-level handlers
    # ------------------------------------------------------------------
    def _log_transition(
        self, node: WorkflowNodeExecution | None = None, *, retry_index: int | None = None, error_class: str = ""
    ) -> None:
        """After a save, project owned identifiers and lifecycle data without reading stored content."""
        if dify_config.LOG_OUTPUT_FORMAT != "json" or not logger.isEnabledFor(logging.INFO):
            return
        run = self._get_workflow_execution()
        entity = self._application_generate_entity
        owner = entity.app_config
        current = get_logging_context().for_tenant(owner.tenant_id)
        user_type = current.identity.user_type if current.identity.user_id == entity.user_id else ""
        snapshot = replace(
            current,
            identity=IdentityContext(owner.tenant_id, entity.user_id, user_type),
            app_id=self._workflow_info.source_app_id or owner.app_id,
            workflow_id=self._workflow_info.workflow_id,
            workflow_run_id=run.id_,
            node_id=validate_request_id(node.node_id) if node else "",
            node_execution_id=(node.node_execution_id or "") if node else "",
            node_attempt_id="",
        )
        if isinstance(node, DifyWorkflowNodeExecution) and node.triggered_from_node_execution_id:
            snapshot = replace(
                snapshot,
                caller_workflow_id=node.triggered_from_workflow_id or "",
                caller_node_execution_id=node.triggered_from_node_execution_id,
            )
        status = node.status.value if node else run.status.value
        attributes: dict[str, str | int | float] = {"status": status}
        if retry_index is not None:
            attributes["retry_index"] = retry_index
        if status != "running":
            elapsed = node.elapsed_time if node else run.elapsed_time
            if node and status == "retry":
                elapsed = max((naive_utc_now() - node.created_at).total_seconds(), 0.0)
            attributes["duration_ms"] = round(elapsed * 1000, 3)
        if error_class:
            attributes["error_class"] = error_class
        with use_logging_context(snapshot):
            logger.info("workflow.node" if node else "workflow.run", extra={"attributes": attributes})

    def _handle_graph_run_started(self) -> None:
        execution_id = self._get_execution_id()
        timing = self._application_generate_entity.workflow_execution_timing
        timing.start()
        workflow_execution = WorkflowExecution(
            id_=execution_id,
            workflow_id=self._workflow_info.workflow_id,
            workflow_type=self._workflow_info.workflow_type,
            workflow_version=self._workflow_info.version,
            graph=self._workflow_info.graph_data,
            inputs=self._prepare_workflow_inputs(),
            started_at=naive_utc_now(),
            accumulated_elapsed_time=timing.elapsed_time,
            connection_context=self._application_generate_entity.connection_context,
        )

        self._workflow_execution_repository.save_synchronously(workflow_execution)
        self._workflow_execution = workflow_execution
        self._log_transition()
        tracing_hooks = application_tracing_hooks()
        if tracing_hooks is not None:
            tracing_hooks.freeze_workflow_run(
                self._application_generate_entity,
                workflow_id=self._workflow_info.workflow_id,
                workflow_run_id=execution_id,
                conversation_id=self._system_variables().get(SystemVariableKey.CONVERSATION_ID.value),
                graph_data=self._workflow_info.graph_data,
            )

    def _handle_graph_run_succeeded(self, event: GraphRunSucceededEvent) -> None:
        execution = self._get_workflow_execution()
        execution.outputs = event.outputs
        execution.status = WorkflowExecutionStatus.SUCCEEDED
        self._finish_workflow_execution(execution)

    def _handle_graph_run_partial_succeeded(self, event: GraphRunPartialSucceededEvent) -> None:
        execution = self._get_workflow_execution()
        execution.outputs = event.outputs
        execution.status = WorkflowExecutionStatus.PARTIAL_SUCCEEDED
        execution.exceptions_count = event.exceptions_count
        self._finish_workflow_execution(execution)

    def _handle_graph_run_failed(self, event: GraphRunFailedEvent) -> None:
        execution = self._get_workflow_execution()
        execution.status = WorkflowExecutionStatus.FAILED
        execution.error_message = event.error
        execution.exceptions_count = event.exceptions_count
        self._finish_workflow_execution(execution)

    def _handle_graph_run_aborted(self, event: GraphRunAbortedEvent) -> None:
        execution = self._get_workflow_execution()
        execution.status = WorkflowExecutionStatus.STOPPED
        execution.error_message = event.reason or "Workflow execution aborted"
        self._finish_workflow_execution(execution)

    def _finish_workflow_execution(self, execution: WorkflowExecution) -> None:
        """Persist the terminal outcome before reporting it, including interrupted child nodes."""
        self._populate_completion_statistics(execution)
        error_class = ""
        if execution.status in (WorkflowExecutionStatus.FAILED, WorkflowExecutionStatus.STOPPED):
            error_class = (
                "GraphRunAbortedEvent" if execution.status == WorkflowExecutionStatus.STOPPED else "GraphRunFailedEvent"
            )
            self._fail_running_node_executions(error_message=execution.error_message or "", error_class=error_class)
        self._workflow_execution_repository.save_synchronously(execution)
        self._log_transition(error_class=error_class)
        self._emit_workflow_trace(execution)
        _inspector_publish_workflow_completed(workflow_run_id=execution.id_, status=str(execution.status.value))

    # ------------------------------------------------------------------
    # Node-level handlers
    # ------------------------------------------------------------------
    def _handle_node_started(
        self,
        event: NodeRunStartedEvent,
        *,
        caller_workflow_id: str | None = None,
        caller_node_execution_id: str | None = None,
    ) -> None:
        execution = self._get_workflow_execution()
        iteration_id = event.node_run_result.metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_ID)
        loop_id = event.node_run_result.metadata.get(WorkflowNodeExecutionMetadataKey.LOOP_ID)

        metadata: dict[WorkflowNodeExecutionMetadataKey, Any] = {
            **event.node_run_result.metadata,
            WorkflowNodeExecutionMetadataKey.ITERATION_ID: iteration_id,
            WorkflowNodeExecutionMetadataKey.LOOP_ID: loop_id,
        }
        if event.node_type == BuiltinNodeTypes.TOOL and event.provider_type:
            metadata[WorkflowNodeExecutionMetadataKey.TOOL_INFO] = {
                "provider_type": event.provider_type,
                "provider_id": event.provider_id,
            }

        previous = self._node_execution_cache.get(event.id)
        domain_execution = DifyWorkflowNodeExecution(
            id=previous.id if previous is not None else event.id,
            node_execution_id=event.id,
            workflow_id=self._workflow_info.workflow_id,
            triggered_from_workflow_id=caller_workflow_id,
            triggered_from_node_execution_id=caller_node_execution_id,
            workflow_execution_id=execution.id_,
            predecessor_node_id=event.predecessor_node_id,
            index=self._node_run_indices[event.id],
            node_id=event.node_id,
            node_type=event.node_type,
            title=event.node_title,
            status=WorkflowNodeExecutionStatus.RUNNING,
            process_data=event.node_run_result.process_data or None,
            metadata=metadata,
            created_at=previous.created_at if previous is not None else event.start_at,
        )

        self._node_execution_cache[event.id] = domain_execution
        if (
            event.node_type == BuiltinNodeTypes.AGENT
            and event.node_version == "2"
            and event.id not in self._persisted_caller_execution_ids
        ):
            self._workflow_node_execution_repository.save_synchronously(domain_execution)
        else:
            self._workflow_node_execution_repository.save(domain_execution)

        self._log_transition(domain_execution, retry_index=event.retry_index)
        _inspector_publish_node_changed(workflow_run_id=execution.id_, node_id=event.node_id, status="running")

    def _handle_node_retry(self, event: NodeRunRetryEvent) -> None:
        domain_execution = self._get_node_execution(event.id)
        domain_execution.status = WorkflowNodeExecutionStatus.RETRY
        domain_execution.error = event.error
        self._append_retry_history(domain_execution, event)
        self._workflow_node_execution_repository.save_with_execution_data(domain_execution)
        self._log_transition(domain_execution, retry_index=event.retry_index, error_class=type(event).__name__)
        _inspector_publish_node_changed(
            workflow_run_id=self._get_workflow_execution().id_,
            node_id=domain_execution.node_id,
            status="retry",
        )

    def _handle_node_succeeded(self, event: NodeRunSucceededEvent) -> None:
        domain_execution = self._get_node_execution(event.id)
        self._update_node_execution(
            domain_execution,
            event.node_run_result,
            WorkflowNodeExecutionStatus.SUCCEEDED,
            finished_at=event.finished_at,
        )
        self._log_transition(domain_execution, retry_index=event.retry_index)
        _inspector_publish_node_changed(
            workflow_run_id=self._get_workflow_execution().id_,
            node_id=domain_execution.node_id,
            status="succeeded",
        )

    def _handle_node_failed(self, event: NodeRunFailedEvent) -> None:
        domain_execution = self._get_node_execution(event.id)
        self._update_node_execution(
            domain_execution,
            event.node_run_result,
            WorkflowNodeExecutionStatus.FAILED,
            error=event.error,
            finished_at=event.finished_at,
        )
        self._log_transition(domain_execution, retry_index=event.retry_index, error_class=type(event).__name__)
        _inspector_publish_node_changed(
            workflow_run_id=self._get_workflow_execution().id_,
            node_id=domain_execution.node_id,
            status="failed",
        )

    def _handle_node_exception(self, event: NodeRunExceptionEvent) -> None:
        domain_execution = self._get_node_execution(event.id)
        self._update_node_execution(
            domain_execution,
            event.node_run_result,
            WorkflowNodeExecutionStatus.EXCEPTION,
            error=event.error,
            finished_at=event.finished_at,
        )
        self._log_transition(domain_execution, retry_index=event.retry_index, error_class=type(event).__name__)
        _inspector_publish_node_changed(
            workflow_run_id=self._get_workflow_execution().id_,
            node_id=domain_execution.node_id,
            status="exception",
        )

    def _handle_node_pause_requested(self, event: NodeRunPauseRequestedEvent) -> None:
        domain_execution = self._get_node_execution(event.id)
        self._update_node_execution(
            domain_execution,
            event.node_run_result,
            WorkflowNodeExecutionStatus.PAUSED,
            error="",
            update_outputs=False,
        )
        self._log_transition(domain_execution, retry_index=event.retry_index)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_execution_id(self) -> str:
        workflow_execution_id = self._system_variables().get(SystemVariableKey.WORKFLOW_EXECUTION_ID)
        if not workflow_execution_id:
            raise ValueError("workflow_execution_id must be provided in system variables for pause/resume flows")
        return str(workflow_execution_id)

    def _prepare_workflow_inputs(self) -> Mapping[str, Any]:
        inputs = {**self._application_generate_entity.inputs}
        for field_name, value in self._system_variables().items():
            if field_name == SystemVariableKey.CONVERSATION_ID.value:
                # Conversation IDs are tied to the current session; omit them so persisted
                # workflow inputs stay reusable without binding future runs to this conversation.
                continue
            inputs[f"sys.{field_name}"] = value
        # Local import to avoid circular dependency during app bootstrapping.
        from core.workflow.workflow_entry import WorkflowEntry

        handled = WorkflowEntry.handle_special_values(inputs)
        return handled or {}

    def _get_workflow_execution(self) -> WorkflowExecution:
        if self._workflow_execution is None:
            raise ValueError("workflow execution not initialized")
        return self._workflow_execution

    def _get_node_execution(self, node_execution_id: str) -> WorkflowNodeExecution:
        if node_execution_id not in self._node_execution_cache:
            raise ValueError(f"Node execution not found for id={node_execution_id}")
        return self._node_execution_cache[node_execution_id]

    def _append_retry_history(self, execution: WorkflowNodeExecution, event: NodeRunRetryEvent) -> None:
        """Append a validated full attempt before repository truncation or offload."""
        finished_at = naive_utc_now()
        result = recover_agent_input_text_truncations(event.node_run_result)
        process_data = keep_agent_and_tool_ids(
            result.process_data,
            execution.process_data,
        )
        process_data = dict(process_data or {})
        history = read_retry_history(process_data)
        projected_outputs = project_node_outputs_for_workflow_run(
            node_type=execution.node_type,
            inputs=result.inputs,
            outputs=result.outputs,
        )
        attempt = WorkflowNodeRetryAttempt(
            retry_index=event.retry_index,
            inputs=result.inputs,
            process_data=result.process_data,
            outputs=projected_outputs,
            error=result.error or event.error,
            elapsed_time=max((finished_at - event.start_at).total_seconds(), 0.0),
            execution_metadata={key.value: value for key, value in result.metadata.items()},
            created_at=to_utc_timestamp(event.start_at),
            finished_at=to_utc_timestamp(finished_at),
        )
        history.append(attempt.to_payload())
        process_data[RETRY_HISTORY_PROCESS_DATA_KEY] = history
        execution.process_data = process_data

    @staticmethod
    def _merge_retry_history(
        existing_process_data: Mapping[str, Any] | None,
        next_process_data: Mapping[str, Any] | None,
    ) -> Mapping[str, Any] | None:
        """Keep internal retry history while replacing node-specific Process Data."""
        merged_process_data = keep_agent_and_tool_ids(existing_process_data, next_process_data)
        history = read_retry_history(existing_process_data)
        if not history:
            return merged_process_data

        merged_process_data = dict(merged_process_data or {})
        merged_process_data[RETRY_HISTORY_PROCESS_DATA_KEY] = history
        return merged_process_data

    def _populate_completion_statistics(self, execution: WorkflowExecution) -> None:
        execution.accumulated_elapsed_time = self._application_generate_entity.workflow_execution_timing.finish()
        execution.finished_at = naive_utc_now()
        runtime_state = self.runtime_state
        execution.total_tokens = runtime_state.total_tokens
        execution.total_steps = runtime_state.node_run_steps
        execution.outputs = execution.outputs or runtime_state.outputs
        execution.exceptions_count = max(execution.exceptions_count, runtime_state.exceptions_count)

    def _update_node_execution(
        self,
        domain_execution: WorkflowNodeExecution,
        node_result: NodeRunResult,
        status: WorkflowNodeExecutionStatus,
        *,
        error: str | None = None,
        update_outputs: bool = True,
        finished_at: datetime | None = None,
    ) -> None:
        node_result = recover_agent_input_text_truncations(node_result)
        actual_finished_at = finished_at or naive_utc_now()
        domain_execution.status = status
        domain_execution.finished_at = actual_finished_at
        domain_execution.elapsed_time = max((actual_finished_at - domain_execution.created_at).total_seconds(), 0.0)

        if error:
            domain_execution.error = error

        if update_outputs:
            projected_outputs = project_node_outputs_for_workflow_run(
                node_type=domain_execution.node_type,
                inputs=node_result.inputs,
                outputs=node_result.outputs,
            )
            process_data = self._merge_retry_history(domain_execution.process_data, node_result.process_data)
            domain_execution.update_from_mapping(
                inputs=node_result.inputs,
                process_data=process_data,
                outputs=projected_outputs,
                metadata={**(domain_execution.metadata or {}), **node_result.metadata},
            )
        else:
            domain_execution.process_data = keep_agent_and_tool_ids(
                node_result.process_data,
                domain_execution.process_data,
            )

        agent_log = (domain_execution.metadata or {}).get(WorkflowNodeExecutionMetadataKey.AGENT_LOG)
        if (
            status
            in {
                WorkflowNodeExecutionStatus.SUCCEEDED,
                WorkflowNodeExecutionStatus.FAILED,
                WorkflowNodeExecutionStatus.EXCEPTION,
            }
            and isinstance(agent_log, Mapping)
            and isinstance(agent_log.get("invocation_id"), str)
        ):
            # An async/LogStore append is not acknowledgement of consuming the
            # durable External result. Mirror the exact caller terminal in SQL.
            self._workflow_node_execution_repository.save_synchronously(domain_execution)
        self._workflow_node_execution_repository.save_with_execution_data(domain_execution)

    def persist_unfinished_nodes_synchronously(self) -> None:
        """Make paused participants durable before exposing a resumable pause."""
        for tool_layer in self._workflow_tool_layers.values():
            tool_layer.persist_unfinished_nodes_synchronously()
        for execution in self._node_execution_cache.values():
            if execution.status in (
                WorkflowNodeExecutionStatus.RUNNING,
                WorkflowNodeExecutionStatus.PAUSED,
                WorkflowNodeExecutionStatus.RETRY,
            ):
                self._workflow_node_execution_repository.save_synchronously(execution)

    def _fail_running_node_executions(self, *, error_message: str, error_class: str) -> None:
        """Persist unfinished nodes as failed, retaining the graph cancellation category in logs."""
        for tool_layer in self._workflow_tool_layers.values():
            tool_layer._fail_running_node_executions(error_message=error_message, error_class=error_class)
        now = naive_utc_now()
        unfinished = []
        for execution in self._node_execution_cache.values():
            if execution.status in (WorkflowNodeExecutionStatus.RUNNING, WorkflowNodeExecutionStatus.RETRY):
                execution.status = WorkflowNodeExecutionStatus.FAILED
                execution.error = error_message
                execution.finished_at = now
                execution.elapsed_time = max((now - execution.created_at).total_seconds(), 0.0)
                unfinished.append(execution)
        self._workflow_node_execution_repository.save_many(unfinished)
        for execution in unfinished:
            self._log_transition(execution, error_class=error_class)

    def _emit_workflow_trace(self, execution: WorkflowExecution) -> None:
        if self._trace_scope is None:
            return
        conversation_id = self._system_variables().get(SystemVariableKey.CONVERSATION_ID.value)
        self._trace_scope.emit(
            WorkflowRunCompleted(
                workflow_run_id=execution.id_,
                conversation_id=conversation_id if isinstance(conversation_id, str) and conversation_id else None,
                total_tokens=execution.total_tokens,
            )
        )

    def _system_variables(self) -> Mapping[str, Any]:
        runtime_state = self.runtime_state
        return runtime_state.variable_pool.get_by_prefix(SYSTEM_VARIABLE_NODE_ID)
