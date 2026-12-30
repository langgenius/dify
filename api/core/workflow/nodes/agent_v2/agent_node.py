from __future__ import annotations

import json
import logging
from collections.abc import Generator, Mapping, Sequence
from functools import singledispatchmethod
from hashlib import sha256
from typing import TYPE_CHECKING, Any, override

from dify_agent.protocol import CancelRunRequest, RunCancelledEvent, RunFailedEvent, RunSucceededEvent
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot

from clients.agent_backend import (
    AgentBackendAgentMessageDeltaInternalEvent,
    AgentBackendError,
    AgentBackendHTTPError,
    AgentBackendInternalEventType,
    AgentBackendRunCancelledInternalEvent,
    AgentBackendRunClient,
    AgentBackendRunEventAdapter,
    AgentBackendRunFailedInternalEvent,
    AgentBackendRunSucceededInternalEvent,
    AgentBackendStreamError,
    AgentBackendStreamInternalEvent,
    AgentBackendTransportError,
    AgentBackendValidationError,
)
from constants.workflow_agent import WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY
from core.agent.workspace import AgentWorkspaceNotFoundError
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import bind_file_access_scope
from core.tools.entities.common_entities import I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict
from core.workflow.agent_log_events import (
    AgentLogEvent,
    NodeRunAgentLogEvent,
    node_run_agent_log_event,
)
from core.workflow.node_execution_process_data import (
    AGENT_INPUT_TEXT_TRUNCATIONS_ON_FAILURE_KEY,
    AGENT_SESSION_BRANCH_KEY,
    AGENT_SESSION_GENERATION_KEY,
    CONTINUE_AGENT_SESSION_KEY,
    WORKFLOW_TOOL_INVOCATION_ID_KEY,
)
from core.workflow.system_variables import SystemVariableKey, get_system_text
from graphon.engine_events import NodeEvent, NodeRunPauseRequestedEvent
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
    NodeExecutionType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.node_events import (
    NodeEventPayload,
    NodeRunResult,
    RunRetrieverResourceEvent,
    StreamChunkEvent,
    StreamCompletedEvent,
)
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from graphon.runtime.container_state import IterationFrameState, IterationRunState
from graphon.runtime.execution import ROOT_FRAME_ID, GraphExecution
from models.agent_config_entities import WorkflowNodeJobConfig, WorkflowOutputRoutes
from services.agent.knowledge_citations import knowledge_sources_from_stream_event
from services.agent.prompt_mentions import extract_workflow_node_output_selectors
from services.agent_calls.logs import AgentCallThinking

from .binding_resolver import WorkflowAgentBindingError, WorkflowAgentBindingResolver
from .entities import DifyAgentNodeData
from .output_adapter import STREAM_EXHAUSTED_ERROR, WorkflowAgentOutputAdapter
from .output_failure_orchestrator import (
    FailedOutput,
    OutputFailureDecision,
    OutputFailureKind,
    OutputFailureOrchestrator,
)
from .output_file_access import (
    LegacyOutputGrants,
    WorkflowOutputFileAuthority,
    grant_published_tool_files,
    workflow_output_file_scope,
)
from .output_type_checker import OutputTypeCheckOutcome, PerOutputTypeChecker
from .runtime_request_builder import (
    WorkflowAgentRuntimeBuildContext,
    WorkflowAgentRuntimeRequestBuilder,
    WorkflowAgentRuntimeRequestBuildError,
    WorkflowAgentTextTruncation,
)
from .session_store import WorkflowAgentSessionScope, WorkflowAgentWorkspaceStore
from .tool_activity import (
    FinishStatus,
    WorkflowAgentToolActivity,
    WorkflowAgentToolActivityProjector,
)

if TYPE_CHECKING:
    from core.evaluation.agent.agent_v2_trace_collector import AgentV2TraceCollector
    from graphon.runtime import InitParams, RuntimeState

    from .tool_snapshot import AgentRuntimeToolDefinition

logger = logging.getLogger(__name__)


# Stage 4 §5+§7: the terminal events that `_consume_event_stream` may return.
# Stream + started events are filtered out (plain-run text deltas are yielded
# as stream chunks instead); transport errors
# are surfaced as a separate StreamCompletedEvent in the second tuple slot.
type _TerminalAgentBackendEvent = (
    AgentBackendRunSucceededInternalEvent | AgentBackendRunFailedInternalEvent | AgentBackendRunCancelledInternalEvent
)


class DifyAgentNode(Node[DifyAgentNodeData]):
    """Execute a frozen node job and select one workflow exit on success.

    Enabled routing selects a stable route ID through the required ``switch``
    output. Disabled routing remains executable so
    graph-owned default values can continue without a selected route; Graphon
    still promotes nodes that opt into its failure branch.
    """

    node_type = BuiltinNodeTypes.AGENT

    def __init__(
        self,
        node_id: str,
        data: DifyAgentNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        binding_resolver: WorkflowAgentBindingResolver,
        runtime_request_builder: WorkflowAgentRuntimeRequestBuilder,
        agent_backend_client: AgentBackendRunClient,
        event_adapter: AgentBackendRunEventAdapter,
        output_adapter: WorkflowAgentOutputAdapter,
        type_checker: PerOutputTypeChecker,
        failure_orchestrator: OutputFailureOrchestrator,
        session_store: WorkflowAgentWorkspaceStore,
        legacy_output_grants: LegacyOutputGrants,
        root_runtime_state: RuntimeState | None = None,
        root_graph_config: Mapping[str, Any] | None = None,
        output_file_authority: WorkflowOutputFileAuthority | None = None,
    ) -> None:
        super().__init__(
            node_id=node_id,
            data=data,
            init_params=init_params,
            runtime_state=runtime_state,
        )
        if self.node_data.agent_output_routes.enabled and self.error_strategy == ErrorStrategy.DEFAULT_VALUE:
            raise ValueError("Output routes do not support the node-level default-value error strategy.")
        if self.node_data.agent_output_routes.enabled:
            self.execution_type = NodeExecutionType.BRANCH
        self._binding_resolver = binding_resolver
        self._runtime_request_builder = runtime_request_builder
        self._agent_backend_client = agent_backend_client
        self._event_adapter = event_adapter
        self._output_adapter = output_adapter
        self._type_checker = type_checker
        self._output_file_authority = output_file_authority
        self._legacy_output_grants = legacy_output_grants
        self._failure_orchestrator = failure_orchestrator
        self._session_store = session_store
        self._root_runtime_state = root_runtime_state if root_runtime_state is not None else runtime_state
        self._root_graph_config = root_graph_config if root_graph_config is not None else init_params.graph_config

    def _session_branch_id(self, *, include_serial_iterations: bool = False) -> str:
        """Identify the session's Iteration path from the engine's container ledger.

        Pre: the engine bound this execution ID and the factory retained the
        run's root runtime state. Post: Workflow uses every Iteration item,
        Chatflow only parallel items. Loop steps never split a session. Missing
        or inconsistent child lineage fails closed. Root executions use no path.
        """
        execution = self.runtime_state.graph_execution
        if not isinstance(execution, GraphExecution):
            return ""
        frame_id = next(
            (
                frame
                for (frame, node_id), state in execution.node_executions.copy().items()
                if node_id == self._node_id and state.execution_id == self.execution_id
            ),
            ROOT_FRAME_ID,
        )
        if frame_id == ROOT_FRAME_ID:
            return ""
        frames = {frame.frame_id: frame for frame in self._root_runtime_state.container_frames()}
        runs = {run.invocation_id: run for run in self._root_runtime_state.container_runs()}
        parallel_ids: set[str] = set()
        if not include_serial_iterations:
            parallel_ids = {
                node["id"]
                for node in self._root_graph_config.get("nodes", [])
                if isinstance(node, Mapping)
                and "id" in node
                and isinstance(node.get("data"), Mapping)
                and node["data"].get("is_parallel")
            }
        branches: list[tuple[str, int]] = []
        visited: set[str] = set()
        while frame_id != ROOT_FRAME_ID:
            if frame_id in visited or frame_id not in frames:
                raise ValueError("Workflow Agent container lineage is unavailable")
            visited.add(frame_id)
            frame = frames[frame_id]
            run = runs.get(frame.parent_invocation_id)
            if run is None:
                raise ValueError("Workflow Agent container invocation is unavailable")
            if isinstance(run, IterationRunState) and (include_serial_iterations or run.node_id in parallel_ids):
                if not isinstance(frame, IterationFrameState):
                    raise ValueError("Workflow Agent iteration lineage does not match")
                branches.append((run.node_id, frame.index))
            frame_id = run.frame_id
        if not branches:
            return ""
        branch_path = json.dumps(list(reversed(branches)), separators=(",", ":"))
        return sha256(branch_path.encode()).hexdigest()

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @override
    def populate_start_event(self, event) -> None:
        event.extras["agent_node"] = {"version": "2", "agent_node_kind": self.node_data.agent_node_kind}

    @override
    @singledispatchmethod
    def _dispatch(  # pyrefly: ignore[missing-override-decorator]
        self, event: NodeEventPayload
    ) -> NodeEvent:
        return super()._dispatch(event)

    @_dispatch.register
    def _dispatch_agent_log(self, event: AgentLogEvent) -> NodeRunAgentLogEvent:
        return node_run_agent_log_event(
            event,
            execution_id=self.execution_id,
            node_id=self._node_id,
            node_type=self.node_type,
        )

    @override
    def _run(self) -> Generator[NodeEventPayload | NodeRunPauseRequestedEvent]:
        inputs: dict[str, Any] = {}
        process_data: dict[str, Any] = {}
        metadata: dict[str, Any] = {
            "agent_backend": {
                "status": "not_started",
            }
        }
        try:
            for event in self._run_inner(inputs=inputs, process_data=process_data, metadata=metadata):
                yield self._carry_input_diagnostics_through_failure_strategy(event)
        except Exception as error:
            if not process_data:
                raise
            yield self._carry_input_diagnostics_through_failure_strategy(
                self._failure_event(
                    inputs=inputs,
                    process_data=process_data,
                    metadata=metadata,
                    error=str(error),
                    error_type="agent_workflow_node_runtime_error",
                )
            )

    def _carry_input_diagnostics_through_failure_strategy(
        self, event: NodeEventPayload | NodeRunPauseRequestedEvent
    ) -> NodeEventPayload | NodeRunPauseRequestedEvent:
        """Carry accepted-request diagnostics across Graphon's metadata replacement on failure.

        Only a failed terminal result with an error strategy uses this internal
        Process Data entry. Other events keep their original payloads.
        """
        if (
            self.error_strategy is not None
            and isinstance(event, StreamCompletedEvent)
            and event.node_run_result.status == WorkflowNodeExecutionStatus.FAILED
        ):
            result = event.node_run_result
            agent_log = result.metadata.get(WorkflowNodeExecutionMetadataKey.AGENT_LOG)
            truncations = (
                agent_log.get(WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY) if isinstance(agent_log, Mapping) else None
            )
            if truncations:
                return event.model_copy(
                    update={
                        "node_run_result": result.model_copy(
                            update={
                                "process_data": {
                                    **result.process_data,
                                    AGENT_INPUT_TEXT_TRUNCATIONS_ON_FAILURE_KEY: truncations,
                                }
                            }
                        )
                    }
                )
        return event

    def _run_inner(
        self,
        *,
        inputs: dict[str, Any],
        process_data: dict[str, Any],
        metadata: dict[str, Any],
    ) -> Generator[NodeEventPayload | NodeRunPauseRequestedEvent]:
        """Execute using run-frozen settings or an already-pinned participant.

        Pre: the graph was captured for this run and its caller row is persisted.
        Post: policy, history, and working resources share the same scope; a
        resumed execution retains its persisted settings despite draft edits.
        Output-validation retries retain the latest session state and cumulative
        tool allowance only within this node execution.
        Runtime failures follow the existing node failure path.
        """
        dify_ctx = DifyRunContext.model_validate(self.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
        workflow_id = self.init_params.workflow_id
        workflow_run_id = get_system_text(
            self.runtime_state.variable_pool,
            SystemVariableKey.WORKFLOW_EXECUTION_ID,
        )
        # Chatflow sessions also carry their owning conversation.
        conversation_id = get_system_text(
            self.runtime_state.variable_pool,
            SystemVariableKey.CONVERSATION_ID,
        )

        # ──── Setup: resolve binding once + extract declared outputs for stage 4 checks ────
        try:
            existing_scope = self._session_store.load_existing_node_execution_scope(
                tenant_id=dify_ctx.tenant_id,
                app_id=dify_ctx.app_id,
                workflow_id=workflow_id,
                workflow_run_id=workflow_run_id,
                node_id=self._node_id,
                node_execution_id=self.execution_id,
                conversation_id=conversation_id,
                workflow_tool_invocation_id=dify_ctx.workflow_tool_invocation_id,
            )
            # Freeze one path for both config selection and allocation. Resumed
            # callers may predate Iteration isolation and own the unbranched key.
            session_branch = ""
            if existing_scope is not None:
                session_branch = existing_scope.session_branch
            elif dify_ctx.workflow_tool_invocation_id is None and (conversation_id or workflow_run_id):
                session_branch = self._session_branch_id(include_serial_iterations=not conversation_id)
            bundle = self._binding_resolver.resolve(
                tenant_id=dify_ctx.tenant_id,
                app_id=dify_ctx.app_id,
                workflow_id=workflow_id,
                node_id=self._node_id,
                binding_id=existing_scope.workflow_agent_binding_id if existing_scope is not None else None,
                snapshot_id=existing_scope.agent_config_snapshot_id if existing_scope is not None else None,
                conversation_id=conversation_id,
                workflow_tool_invocation_id=dify_ctx.workflow_tool_invocation_id,
                workflow_run_id=workflow_run_id,
                node_execution_id=self.execution_id,
                continue_agent_session=(
                    existing_scope.continue_agent_session
                    if existing_scope is not None
                    else self.node_data.continue_agent_session
                ),
                session_generation=(
                    existing_scope.session_generation
                    if existing_scope is not None
                    else self.node_data.agent_session_generation
                ),
                session_branch=session_branch,
            )
        except WorkflowAgentBindingError as error:
            yield self._failure_event(
                inputs=inputs,
                process_data=process_data,
                metadata=metadata,
                error=str(error),
                error_type=error.error_code,
            )
            return
        except AgentWorkspaceNotFoundError as error:
            yield self._failure_event(
                inputs=inputs,
                process_data=process_data,
                metadata=metadata,
                error=str(error),
                error_type="agent_workflow_node_runtime_error",
            )
            return

        process_data.update(
            {
                "agent_id": bundle.agent.id,
                "agent_config_snapshot_id": bundle.snapshot.id,
                "workflow_agent_binding_id": bundle.binding.id,
            }
        )
        if dify_ctx.workflow_tool_invocation_id is not None:
            process_data[WORKFLOW_TOOL_INVOCATION_ID_KEY] = dify_ctx.workflow_tool_invocation_id
        session_scope = existing_scope or WorkflowAgentSessionScope(
            tenant_id=dify_ctx.tenant_id,
            app_id=dify_ctx.app_id,
            workflow_id=workflow_id,
            workflow_run_id=workflow_run_id,
            node_id=self._node_id,
            node_execution_id=self.execution_id,
            workflow_agent_binding_id=bundle.binding.id,
            agent_id=bundle.agent.id,
            agent_config_snapshot_id=bundle.snapshot.id,
            conversation_id=conversation_id,
            workflow_tool_invocation_id=dify_ctx.workflow_tool_invocation_id,
            continue_agent_session=self.node_data.continue_agent_session,
            session_generation=self.node_data.agent_session_generation,
            session_branch=session_branch,
        )
        process_data[CONTINUE_AGENT_SESSION_KEY] = session_scope.continue_agent_session
        process_data[AGENT_SESSION_GENERATION_KEY] = session_scope.session_generation
        process_data[AGENT_SESSION_BRANCH_KEY] = session_scope.session_branch

        node_job = WorkflowNodeJobConfig.model_validate(bundle.binding.node_job_config_dict)
        node_job.output_routes.validate_for_execution()
        custom_outputs = list(node_job.declared_outputs)
        outputs_by_name = {output.name: output for output in custom_outputs}

        stored_session = self._session_store.load_or_create_node_execution_session(
            session_scope,
            home_snapshot_id=bundle.snapshot.home_snapshot_id,
        )
        # ──── Retry loop (Stage 4 §7) ────
        attempt = 0
        first_input_text_truncations: tuple[WorkflowAgentTextTruncation, ...] = ()
        current_session_snapshot = stored_session.session_snapshot
        accumulated_tool_call_limits: dict[str, ToolCallLimitSnapshot] = {}
        retry_failures: tuple[FailedOutput, ...] = ()
        while True:
            try:
                runtime_request = self._runtime_request_builder.build(
                    WorkflowAgentRuntimeBuildContext(
                        dify_context=dify_ctx,
                        workflow_id=workflow_id,
                        workflow_run_id=workflow_run_id,
                        node_id=self._node_id,
                        node_execution_id=self.execution_id,
                        variable_pool=self.runtime_state.variable_pool,
                        binding=bundle.binding,
                        agent=bundle.agent,
                        snapshot=bundle.snapshot,
                        binding_id=stored_session.binding_id,
                        backend_binding_ref=stored_session.backend_binding_ref,
                        attempt=attempt,
                        session_snapshot=current_session_snapshot,
                        initial_tool_call_limits=accumulated_tool_call_limits.copy(),
                        retry_failures=retry_failures,
                    )
                )
            except WorkflowAgentRuntimeRequestBuildError as error:
                yield self._failure_event(
                    inputs=inputs,
                    process_data=process_data,
                    metadata=metadata,
                    error=str(error),
                    error_type=error.error_code,
                )
                return
            except Exception as error:
                yield self._failure_event(
                    inputs=inputs,
                    process_data=process_data,
                    metadata=metadata,
                    error=str(error),
                    error_type="agent_workflow_node_runtime_error",
                )
                return

            # Capture inputs only from the first attempt so retry doesn't churn the
            # node's "inputs" payload that ends up in the workflow detail view.
            if attempt == 0:
                inputs["agent_backend_request"] = runtime_request.redacted_request
            # Action history spans attempts, while usage describes the current run.
            history = {key: metadata[key] for key in ("action_logs", "action_logs_truncated") if key in metadata}
            metadata.clear()
            metadata.update(history)
            metadata.update(runtime_request.metadata)
            metadata["attempt"] = attempt
            if first_input_text_truncations:
                metadata[WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY] = first_input_text_truncations
            self._record_tool_call_limits(metadata, accumulated_tool_call_limits)
            evaluation_trace_collector = self._build_evaluation_trace_collector(
                enabled=dify_ctx.capture_agent_evaluation_trace,
                available_tools=runtime_request.available_tools,
            )

            try:
                try:
                    create_response = self._agent_backend_client.create_run(runtime_request.request)
                except AgentBackendError as error:
                    if runtime_request.delegation is not None:
                        runtime_request.delegation.close()
                    yield self._failure_event(
                        inputs=inputs,
                        process_data=process_data,
                        metadata=metadata,
                        error=str(error),
                        error_type=self._agent_backend_error_type(error),
                    )
                    return

                # Builder diagnostics describe the same first request shown in Input.
                if attempt == 0 and dify_ctx.invoke_from == InvokeFrom.DEBUGGER:
                    first_input_text_truncations = runtime_request.input_text_truncations
                    if first_input_text_truncations:
                        metadata[WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY] = first_input_text_truncations

                metadata["agent_backend"] = {
                    **dict(metadata.get("agent_backend") or {}),
                    "run_id": create_response.run_id,
                    "status": create_response.status,
                }

                terminal_event, exhausted = yield from self._consume_event_stream(
                    create_response.run_id,
                    inputs=inputs,
                    process_data=process_data,
                    metadata=metadata,
                    stream_text=not custom_outputs
                    and not node_job.output_routes.enabled
                    and self.error_strategy != ErrorStrategy.DEFAULT_VALUE,
                    evaluation_trace_collector=evaluation_trace_collector,
                    tool_labels=runtime_request.tool_labels,
                    tool_icons=runtime_request.tool_icons,
                    use_call_ledger=runtime_request.delegation is not None
                    and runtime_request.delegation.logs is not None,
                    thinking=(
                        runtime_request.delegation.thinking()
                        if runtime_request.delegation is not None
                        and dify_ctx.invoke_from == InvokeFrom.DEBUGGER
                        and dify_ctx.user_from == UserFrom.ACCOUNT
                        else None
                    ),
                )
                if metadata.get("knowledge_fs_sources"):
                    yield RunRetrieverResourceEvent(retriever_resources=metadata["knowledge_fs_sources"], context="")
                persisted = False
                if terminal_event is not None:
                    # Terminal summaries include inherited reservations. An absent
                    # summary cannot erase reservations from earlier attempts.
                    accumulated_tool_call_limits.update(terminal_event.tool_call_limits)
                    self._record_tool_call_limits(metadata, accumulated_tool_call_limits)
                    # A missing snapshot leaves the last available state untouched.
                    if terminal_event.session_snapshot is not None:
                        current_session_snapshot = terminal_event.session_snapshot
                        persisted = self._save_session_snapshot(
                            session_scope=session_scope,
                            binding_id=stored_session.binding_id,
                            snapshot=current_session_snapshot,
                            metadata=metadata,
                        )
                if runtime_request.delegation is not None and not isinstance(
                    terminal_event, AgentBackendRunSucceededInternalEvent
                ):
                    runtime_request.delegation.close()
                if exhausted is not None:
                    # Streaming error / unexpected end — surface immediately without
                    # retrying because the failure is transport-level.
                    yield exhausted
                    return
                if terminal_event is None:
                    yield StreamCompletedEvent(
                        node_run_result=self._output_adapter.build_stream_exhausted_result(
                            inputs=inputs,
                            process_data=process_data,
                            metadata=metadata,
                        )
                    )
                    return

                # A failed attempt does not retire the product-owned Binding. The
                # Workflow Run terminal lifecycle event owns that transition.
                if not isinstance(terminal_event, AgentBackendRunSucceededInternalEvent):
                    yield StreamCompletedEvent(
                        node_run_result=self._output_adapter.build_failure_result(
                            event=terminal_event,
                            inputs=inputs,
                            process_data=process_data,
                            metadata=metadata,
                        )
                    )
                    return

                if persisted and runtime_request.delegation is not None:
                    runtime_request.delegation.acknowledge(create_response.run_id, terminal_event.session_snapshot)
            finally:
                if runtime_request.delegation is not None:
                    runtime_request.delegation.close()

            success_event = terminal_event
            parent_scope = runtime_request.delegation.scope if runtime_request.delegation is not None else None
            file_scope, authorized_files = workflow_output_file_scope(
                dify_ctx,
                terminal_event.output,
                parent_scope,
                create_response.run_id,
                self._output_file_authority,
                self._legacy_output_grants,
            )
            if custom_outputs:
                # ──── Stage 4: per-output type check ────
                with bind_file_access_scope(file_scope):
                    type_check = self._type_checker.check(
                        declared_outputs=custom_outputs,
                        raw_output=terminal_event.output,
                        tenant_id=dify_ctx.tenant_id,
                    )
                self._record_type_check_metadata(metadata, type_check)

                if type_check.has_failures:
                    # ──── Stage 4: orchestrate retry / default / fail ────
                    failures = [
                        FailedOutput(
                            declared=outputs_by_name[result.name],
                            failure_kind=OutputFailureKind.TYPE_CHECK,
                            reason=result.reason,
                        )
                        for result in type_check.failures
                        if result.name in outputs_by_name
                    ]
                    outcome = self._failure_orchestrator.decide(failures=failures, current_attempt=attempt)
                    metadata["output_failure_decision"] = outcome.decision.value
                    metadata["output_failure_reason"] = outcome.primary_reason

                    if outcome.decision == OutputFailureDecision.RETRY:
                        attempt = outcome.next_attempt
                        retry_failures = tuple(failures)
                        continue

                    if outcome.decision == OutputFailureDecision.USE_DEFAULT:
                        success_event = self._patch_event_with_defaults(terminal_event, outcome.per_output_actions)
                    else:
                        error_type = (
                            "output_type_check_failed_fail_branch"
                            if outcome.decision == OutputFailureDecision.TAKE_FAIL_BRANCH
                            else "output_type_check_failed"
                        )
                        yield self._failure_event(
                            inputs=inputs,
                            process_data=process_data,
                            metadata=metadata,
                            error=outcome.primary_reason,
                            error_type=error_type,
                        )
                        return

            # Select only after this attempt's custom outputs have passed. Failed
            # route output uses the node's normal retry / failure-branch handling.
            routes = node_job.output_routes
            edge_source_handle = "source"
            if routes.enabled:
                selected = success_event.output.get("switch") if isinstance(success_event.output, dict) else None
                if not isinstance(selected, str) or selected not in {route.id for route in routes.routes}:
                    yield self._failure_event(
                        inputs=inputs,
                        process_data=process_data,
                        metadata=metadata,
                        error="Agent output switch must select one configured output route ID.",
                        error_type="output_route_selection_failed",
                    )
                    return
                edge_source_handle = selected

            if evaluation_trace_collector is not None:
                metadata["evaluation_trace"] = evaluation_trace_collector.build_trace_snapshot(
                    output=success_event.output
                ).model_dump(mode="json")

            with bind_file_access_scope(file_scope):
                node_result = self._output_adapter.build_success_result(
                    event=success_event,
                    edge_source_handle=edge_source_handle,
                    inputs=inputs,
                    process_data=process_data,
                    metadata=metadata,
                    declared_outputs=custom_outputs,
                )
            grant_published_tool_files(node_result.outputs, authorized_files, parent_scope, create_response.run_id)
            yield StreamCompletedEvent(node_run_result=node_result)
            return

    def _consume_event_stream(
        self,
        run_id: str,
        *,
        inputs: dict[str, Any],
        process_data: dict[str, Any],
        metadata: dict[str, Any],
        stream_text: bool,
        evaluation_trace_collector: AgentV2TraceCollector | None = None,
        tool_labels: Mapping[str, I18nObjectDict] | None = None,
        tool_icons: Mapping[str, str | EmojiIconDict] | None = None,
        thinking: AgentCallThinking | None = None,
        use_call_ledger: bool = False,
    ) -> Generator[
        StreamChunkEvent | AgentLogEvent,
        None,
        tuple[_TerminalAgentBackendEvent | None, StreamCompletedEvent | None],
    ]:
        """Consume the SSE stream for one Agent backend run.

        When ``stream_text`` is set (plain runs whose final string becomes the
        ``text`` output), agent-message deltas are yielded as ``text`` stream
        chunks so Answer nodes can stream them. The stream is closed only after
        at least one chunk was sent; otherwise the response coordinator falls
        back to the final ``text`` variable. Structured runs keep deltas as
        metadata because their ``text`` comes from the structured output.
        Plain runs with the default-value error strategy stay buffered too:
        once a selector has stream chunks, the response filter no longer reads
        the variable pool, so a configured fallback ``text`` would be dropped
        after a partial stream.

        Every attempt records final tool calls in start order. Only plain
        streaming runs yield live activity. Prepared labels and icons affect
        display only. Native identifiers and terminal reservations remain intact.

        Returns a 2-tuple ``(terminal_event, transport_failure)``:
        - ``terminal_event``: the first non-stream/non-started internal event,
          or ``None`` if the stream ended without one.
        - ``transport_failure``: a populated ``StreamCompletedEvent`` when the
          stream itself errored (backend/HTTP/protocol fault). A cancellation
          terminal may accompany it so the caller can persist the final session
          snapshot while preserving the original transport failure.
        """
        projector = WorkflowAgentToolActivityProjector(
            node_id=self._node_id,
            node_execution_id=self.execution_id,
            node_title=self.title,
            tool_labels=tool_labels,
            tool_icons=tool_icons,
            use_call_ledger=use_call_ledger,
        )
        terminal_event, transport_failure = yield from self._read_event_stream(
            run_id,
            inputs=inputs,
            process_data=process_data,
            metadata=metadata,
            stream_text=stream_text,
            evaluation_trace_collector=evaluation_trace_collector,
            projector=projector,
            thinking=thinking,
        )
        finish_status, finish_error = self._tool_activity_finish(
            terminal_event=terminal_event,
            transport_failure=transport_failure,
        )
        closed = projector.finish(
            finish_status,
            error=finish_error,
            call_limits=terminal_event.tool_call_limits if terminal_event is not None else None,
        )
        projector.append_action_logs(metadata)
        if transport_failure is not None:
            # The transport failure was built before unfinished calls were closed.
            result = transport_failure.node_run_result
            result.metadata = {**result.metadata, WorkflowNodeExecutionMetadataKey.AGENT_LOG: metadata}
        if stream_text:
            for activity in closed:
                yield self._agent_log_event(activity)
        if terminal_event is not None:
            self._record_tool_call_limits(metadata, terminal_event.tool_call_limits)
        if stream_text and (metadata.get("agent_backend") or {}).get("agent_message_delta_count"):
            yield StreamChunkEvent(selector=[self._node_id, "text"], chunk="", is_final=True)
        return terminal_event, transport_failure  # noqa: B901  # StopIteration.value is the generator completion result.

    def _read_event_stream(
        self,
        run_id: str,
        *,
        inputs: dict[str, Any],
        process_data: dict[str, Any],
        metadata: dict[str, Any],
        stream_text: bool,
        projector: WorkflowAgentToolActivityProjector,
        evaluation_trace_collector: AgentV2TraceCollector | None = None,
        thinking: AgentCallThinking | None = None,
    ) -> Generator[
        StreamChunkEvent | AgentLogEvent,
        None,
        tuple[_TerminalAgentBackendEvent | None, StreamCompletedEvent | None],
    ]:
        """Read one Agent backend SSE stream into workflow events.

        Collect tool activity in all modes, emitting live snapshots only
        when text streaming is enabled. The caller finalizes open calls.
        An evaluation trace collector observes every adapted internal event.
        """
        stream_event_count = 0
        last_event_id: str | None = None
        public_events = None
        public_event = None
        try:
            public_events = self._agent_backend_client.stream_events(run_id, should_stop=self._is_graph_aborted)
            for public_event in public_events:
                stream_event_count += 1
                if public_event.id is not None:
                    last_event_id = public_event.id
                adapted = self._event_adapter.adapt(public_event)
                if thinking is not None and not self._is_graph_aborted():
                    force = any(
                        item.type
                        not in (
                            AgentBackendInternalEventType.RUN_STARTED,
                            AgentBackendInternalEventType.AGENT_MESSAGE_DELTA,
                            AgentBackendInternalEventType.STREAM_EVENT,
                        )
                        or (
                            isinstance(item, AgentBackendStreamInternalEvent)
                            and item.event_kind in {"function_tool_call", "function_tool_result"}
                        )
                        for item in adapted
                    )
                    for change in thinking.changes(force=force):
                        yield AgentLogEvent(
                            message_id=change.call_id,
                            label="Agent Call",
                            node_execution_id=self.execution_id,
                            parent_id=None,
                            error=None,
                            status=change.status.value,
                            data=change.model_dump(mode="json"),
                            metadata={"type": "agent_call"},
                            node_id=self._node_id,
                        )
                for internal_event in adapted:
                    if evaluation_trace_collector is not None:
                        evaluation_trace_collector.consume(internal_event)
                    if internal_event.type == AgentBackendInternalEventType.RUN_STARTED:
                        continue
                    if internal_event.type == AgentBackendInternalEventType.STREAM_EVENT:
                        if isinstance(internal_event, AgentBackendStreamInternalEvent):
                            self._record_stream_metadata(metadata, internal_event)
                            activities = projector.handle(internal_event)
                            if stream_text:
                                for activity in activities:
                                    yield self._agent_log_event(activity)
                        continue
                    if internal_event.type == AgentBackendInternalEventType.AGENT_MESSAGE_DELTA:
                        if isinstance(internal_event, AgentBackendAgentMessageDeltaInternalEvent):
                            self._record_agent_message_delta_metadata(metadata, internal_event)
                            if stream_text:
                                yield StreamChunkEvent(
                                    selector=[self._node_id, "text"],
                                    chunk=internal_event.delta,
                                    is_final=False,
                                )
                        continue
                    metadata["agent_backend"] = {
                        **dict(metadata.get("agent_backend") or {}),
                        "stream_event_count": stream_event_count,
                    }
                    # Narrow to known terminal event types before returning to the caller.
                    if isinstance(
                        internal_event,
                        AgentBackendRunSucceededInternalEvent
                        | AgentBackendRunFailedInternalEvent
                        | AgentBackendRunCancelledInternalEvent,
                    ):
                        return internal_event, None
                    cancellation = self._cancel_backend_run(
                        run_id,
                        reason="unexpected_event",
                        after=last_event_id,
                    )
                    return cancellation, self._failure_event(
                        inputs=inputs,
                        process_data=process_data,
                        metadata=metadata,
                        error=f"Unexpected internal event type {internal_event.type!r}",
                        error_type="agent_backend_stream_error",
                    )
        except GeneratorExit:
            # The node owns this run. An early close must release the event
            # connection and request cancellation, but cannot yield or wait
            # for another stream event from the closed consumer.
            if isinstance(public_events, Generator):
                try:
                    public_events.close()
                except Exception:
                    logger.warning("Failed to close Workflow Agent event stream: run_id=%s", run_id, exc_info=True)
            # A final thinking update may yield after the backend has already terminated.
            if isinstance(public_event, RunSucceededEvent | RunFailedEvent | RunCancelledEvent):
                raise
            try:
                self._agent_backend_client.cancel_run(
                    run_id,
                    CancelRunRequest(reason="event_stream_closed", message="Workflow Agent event consumption stopped"),
                )
            except Exception:
                logger.warning("Failed to cancel closed Workflow Agent run: run_id=%s", run_id, exc_info=True)
            raise
        except AgentBackendError as error:
            cancellation = self._cancel_backend_run(
                run_id,
                reason=self._stream_stop_reason(),
                after=last_event_id,
            )
            return cancellation, self._failure_event(
                inputs=inputs,
                process_data=process_data,
                metadata=metadata,
                error=str(error),
                error_type=self._agent_backend_error_type(error),
            )
        except Exception as error:
            cancellation = self._cancel_backend_run(
                run_id,
                reason=self._stream_stop_reason(),
                after=last_event_id,
            )
            return cancellation, self._failure_event(
                inputs=inputs,
                process_data=process_data,
                metadata=metadata,
                error=str(error),
                error_type="agent_backend_stream_error",
            )

        cancellation = self._cancel_backend_run(
            run_id,
            reason=self._stream_stop_reason() if self._is_graph_aborted() else "stream_ended_without_terminal_event",
            after=last_event_id,
        )
        return cancellation, None  # noqa: B901  # StopIteration.value is the generator completion result.

    @staticmethod
    def _build_evaluation_trace_collector(
        *, enabled: bool, available_tools: Sequence[AgentRuntimeToolDefinition]
    ) -> AgentV2TraceCollector | None:
        if not enabled:
            return None

        from core.evaluation.agent.agent_v2_trace_collector import AgentV2TraceCollector
        from core.evaluation.entities.evaluation_entity import AgentToolDefinition

        return AgentV2TraceCollector(
            [
                AgentToolDefinition(
                    tool_ref=tool.tool_ref,
                    name=tool.name,
                    display_name=tool.display_name,
                    description=tool.description,
                    input_schema=tool.input_schema,
                    schema_available=tool.schema_available,
                )
                for tool in available_tools
            ]
        )

    def _is_graph_aborted(self) -> bool:
        """Let Agent SSE consumption observe Engine's cooperative abort state."""
        return self.runtime_state.graph_execution.aborted

    def _stream_stop_reason(self) -> str:
        return "workflow_graph_aborted" if self._is_graph_aborted() else "event_stream_failed"

    def _cancel_backend_run(
        self,
        run_id: str,
        *,
        reason: str,
        after: str | None,
    ) -> AgentBackendRunCancelledInternalEvent | None:
        try:
            public_event = self._agent_backend_client.cancel_run_and_wait(
                run_id,
                CancelRunRequest(reason=reason, message="Workflow Agent event consumption stopped"),
                after=after,
            )
            for internal_event in self._event_adapter.adapt(public_event):
                if isinstance(internal_event, AgentBackendRunCancelledInternalEvent):
                    return internal_event
        except Exception:
            logger.warning("Failed to finish cancelling Workflow Agent backend run: run_id=%s", run_id, exc_info=True)
        return None

    @staticmethod
    def _record_tool_call_limits(metadata: dict[str, Any], limits: Mapping[str, ToolCallLimitSnapshot]) -> None:
        """Expose cumulative node-execution reservations without replacing other metadata."""
        if limits:
            metadata["agent_backend"] = {
                **dict(metadata.get("agent_backend") or {}),
                "tool_call_limits": {identity: summary.model_dump(mode="json") for identity, summary in limits.items()},
            }

    @staticmethod
    def _record_type_check_metadata(metadata: dict[str, Any], outcome: OutputTypeCheckOutcome) -> None:
        # Surface enough detail in metadata for Inspector / debug logs without
        # leaking the raw failing values (which may be sensitive).
        metadata["output_type_check"] = {
            "passed": not outcome.has_failures,
            "results": [
                {
                    "name": r.name,
                    "type": r.declared_type.value,
                    "status": r.status.value,
                    "reason": r.reason,
                }
                for r in outcome.results
            ],
        }

    def _save_session_snapshot(
        self,
        *,
        session_scope: WorkflowAgentSessionScope,
        binding_id: str,
        snapshot: SessionSnapshot | None,
        metadata: dict[str, Any],
    ) -> bool:
        try:
            self._session_store.save_active_snapshot(
                scope=session_scope,
                binding_id=binding_id,
                snapshot=snapshot,
            )
            agent_backend = dict(metadata.get("agent_backend") or {})
            agent_backend["session_snapshot_persisted"] = snapshot is not None
            metadata["agent_backend"] = agent_backend
            return snapshot is not None
        except Exception:
            logger.warning(
                "Failed to persist workflow Agent Binding session snapshot: "
                "tenant_id=%s workflow_run_id=%s node_id=%s binding_id=%s agent_id=%s",
                session_scope.tenant_id,
                session_scope.workflow_run_id,
                session_scope.node_id,
                session_scope.workflow_agent_binding_id,
                session_scope.agent_id,
                exc_info=True,
            )
            agent_backend = dict(metadata.get("agent_backend") or {})
            agent_backend["session_snapshot_persisted"] = False
            agent_backend["session_snapshot_persist_error"] = "workflow_agent_workspace_store_error"
            metadata["agent_backend"] = agent_backend
            return False

    @staticmethod
    def _patch_event_with_defaults(
        event: AgentBackendRunSucceededInternalEvent,
        per_output_actions: Mapping[str, Any],
    ) -> AgentBackendRunSucceededInternalEvent:
        """Merge USE_DEFAULT replacements into the success event's output dict.

        The event is a frozen dataclass / Pydantic model; we copy with the
        replacements applied so downstream code (output_adapter normalize) sees
        the patched payload.
        """
        if not per_output_actions:
            return event
        original = event.output if isinstance(event.output, Mapping) else {}
        patched_output: dict[str, Any] = dict(original)
        patched_output.update(per_output_actions)
        return event.model_copy(update={"output": patched_output})

    @staticmethod
    def _failure_event(
        *,
        inputs: dict[str, Any],
        process_data: dict[str, Any],
        metadata: dict[str, Any],
        error: str,
        error_type: str,
    ) -> StreamCompletedEvent:
        return StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs=inputs,
                process_data=process_data,
                metadata={WorkflowNodeExecutionMetadataKey.AGENT_LOG: metadata},
                outputs={},
                error=error,
                error_type=error_type,
            )
        )

    @staticmethod
    def _agent_backend_error_type(error: AgentBackendError) -> str:
        if isinstance(error, AgentBackendValidationError):
            return "agent_backend_validation_error"
        if isinstance(error, AgentBackendHTTPError):
            return "agent_backend_http_error"
        if isinstance(error, AgentBackendStreamError):
            return "agent_backend_stream_error"
        if isinstance(error, AgentBackendTransportError):
            return "agent_backend_transport_error"
        return "agent_backend_error"

    @staticmethod
    def _tool_activity_finish(
        *,
        terminal_event: _TerminalAgentBackendEvent | None,
        transport_failure: StreamCompletedEvent | None,
    ) -> tuple[FinishStatus, str | None]:
        """Map the stream outcome to the projector's terminal status and error.

        A transport failure wins over any accompanying cancellation terminal
        because it carries the real stream error; a cancellation terminal
        closes activity as ``cancelled``. A ``None`` terminal with no
        transport failure mirrors the ``_run_inner`` stream-exhausted path,
        which fails the node, so unfinished calls close as ``failed``.
        """
        if transport_failure is not None:
            return "failed", transport_failure.node_run_result.error
        if isinstance(terminal_event, AgentBackendRunSucceededInternalEvent):
            return "succeeded", None
        if isinstance(terminal_event, AgentBackendRunFailedInternalEvent):
            return "failed", terminal_event.error
        if isinstance(terminal_event, AgentBackendRunCancelledInternalEvent):
            return "cancelled", terminal_event.message or terminal_event.reason
        return "failed", STREAM_EXHAUSTED_ERROR

    @staticmethod
    def _agent_log_event(activity: WorkflowAgentToolActivity) -> AgentLogEvent:
        return AgentLogEvent(
            message_id=activity.id,
            label=activity.label,
            node_execution_id=activity.node_execution_id,
            parent_id=None,
            error=activity.error,
            status=activity.status,
            data=activity.data.model_dump(mode="json"),
            metadata=activity.metadata.model_dump(mode="json"),
            node_id=activity.node_id,
        )

    @staticmethod
    def _record_stream_metadata(metadata: dict[str, Any], event: AgentBackendStreamInternalEvent) -> None:
        agent_backend = dict(metadata.get("agent_backend") or {})
        agent_backend["last_stream_event_id"] = event.source_event_id
        if event.event_kind:
            agent_backend["last_stream_event_kind"] = event.event_kind
        if isinstance(event.data, Mapping):
            sources = knowledge_sources_from_stream_event(event.data)
            if sources:
                current = metadata.setdefault("knowledge_fs_sources", [])
                seen = {source["knowledge_fs_citation"]["id"] for source in current}
                for source in sources:
                    if (
                        source.knowledge_fs_citation
                        and source.knowledge_fs_citation.id not in seen
                        and len(current) < 200
                    ):
                        current.append(source.model_dump(mode="json"))
                        seen.add(source.knowledge_fs_citation.id)
            usage = event.data.get("usage") or event.data.get("model_usage")
            if isinstance(usage, Mapping):
                agent_backend["usage"] = dict(usage)
        metadata["agent_backend"] = agent_backend

    @staticmethod
    def _record_agent_message_delta_metadata(
        metadata: dict[str, Any], event: AgentBackendAgentMessageDeltaInternalEvent
    ) -> None:
        agent_backend = dict(metadata.get("agent_backend") or {})
        agent_backend["agent_message_delta_count"] = int(agent_backend.get("agent_message_delta_count") or 0) + 1
        agent_backend["agent_message_delta_length"] = int(agent_backend.get("agent_message_delta_length") or 0) + len(
            event.delta
        )
        metadata["agent_backend"] = agent_backend

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: DifyAgentNodeData,
    ) -> Mapping[str, Sequence[str]]:
        """Map each task or enabled route dependency to one debug input key.

        Task mentions use the publish parser. Enabled route conditions use
        Graphon template selectors, including environment and system variables;
        disabled jobs do not load their saved conditions. Both parsers produce
        selectors without loading or modifying the referenced values.
        """
        del graph_config

        if isinstance(node_data, Mapping):
            task = node_data.get("agent_task", "")
            routes = WorkflowOutputRoutes.model_validate(node_data.get("agent_output_routes", {}))
        else:
            task = node_data.agent_task
            routes = node_data.agent_output_routes
        selectors = list(extract_workflow_node_output_selectors(task))
        if routes.enabled:
            for route in routes.routes:
                selectors.extend(
                    tuple(selector.value_selector)
                    for selector in VariableTemplateParser(template=route.name).extract_variable_selectors()
                )
        return {f"{node_id}.#{'.'.join(selector)}#": list(selector) for selector in dict.fromkeys(selectors)}
