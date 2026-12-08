"""Enterprise trace handler — duck-typed, NOT a BaseTraceInstance subclass.

Invoked directly in the Celery task, not through OpsTraceManager dispatch.
Only requires a matching ``trace(trace_info)`` method signature.

Signal strategy:
- **Traces (spans)**: workflow run, node execution, draft node execution only.
- **Metrics + structured logs**: all other event types.

Token metric labels (unified structure):
All token metrics (dify.tokens.input, dify.tokens.output, dify.tokens.total) use the
same label set for consistent filtering and aggregation:
- tenant_id: Tenant identifier
- app_id: Application identifier
- operation_type: Source of token usage (workflow | node_execution | message | rule_generate | etc.)
- model_provider: LLM provider name (empty string if not applicable)
- model_name: LLM model name (empty string if not applicable)
- node_type: Workflow node type (empty string if not node_execution)

This unified structure allows filtering by operation_type to separate:
- Workflow-level aggregates (operation_type=workflow)
- Individual node executions (operation_type=node_execution)
- Direct message calls (operation_type=message)
- Prompt generation operations (operation_type=rule_generate, code_generate, etc.)

Without this, tokens are double-counted when querying totals (workflow totals include
node totals, since workflow.total_tokens is the sum of all node tokens).
"""

from __future__ import annotations

import json
import logging
from typing import Any, cast

from opentelemetry.util.types import AttributeValue

from core.ops.entities.trace_entity import (
    BaseTraceInfo,
    DatasetRetrievalTraceInfo,
    DraftNodeExecutionTrace,
    GenerateNameTraceInfo,
    MessageTraceInfo,
    ModerationTraceInfo,
    OperationType,
    PromptGenerationTraceInfo,
    SuggestedQuestionTraceInfo,
    ToolTraceInfo,
    WorkflowNodeTraceInfo,
    WorkflowTraceInfo,
)
from enterprise.telemetry.entities import (
    EnterpriseTelemetryCounter,
    EnterpriseTelemetryEvent,
    EnterpriseTelemetryHistogram,
    EnterpriseTelemetrySpan,
    TokenMetricLabels,
)
from enterprise.telemetry.telemetry_log import emit_metric_only_event, emit_telemetry_log

logger = logging.getLogger(__name__)


class EnterpriseOtelTrace:
    """Duck-typed enterprise trace handler.

    ``*_trace`` methods emit spans (workflow/node only) or structured logs
    (all other events), plus metrics at 100 % accuracy.
    """

    def __init__(self) -> None:
        from extensions.ext_enterprise_telemetry import get_enterprise_exporter

        exporter = get_enterprise_exporter()
        if exporter is None:
            raise RuntimeError("EnterpriseOtelTrace instantiated but exporter is not initialized")
        self._exporter = exporter

    def trace(self, trace_info: BaseTraceInfo) -> None:
        match trace_info:
            case WorkflowTraceInfo():
                self._workflow_trace(trace_info)
            case MessageTraceInfo():
                self._message_trace(trace_info)
            case ToolTraceInfo():
                self._tool_trace(trace_info)
            case DraftNodeExecutionTrace():
                self._draft_node_execution_trace(trace_info)
            case WorkflowNodeTraceInfo():
                self._node_execution_trace(trace_info)
            case ModerationTraceInfo():
                self._moderation_trace(trace_info)
            case SuggestedQuestionTraceInfo():
                self._suggested_question_trace(trace_info)
            case DatasetRetrievalTraceInfo():
                self._dataset_retrieval_trace(trace_info)
            case GenerateNameTraceInfo():
                self._generate_name_trace(trace_info)
            case PromptGenerationTraceInfo():
                self._prompt_generation_trace(trace_info)
            case _:
                raise AssertionError("this statment should be unreachable")

    def _common_attrs(self, trace_info: BaseTraceInfo) -> dict[str, Any]:
        metadata = self._metadata(trace_info)
        tenant_id, app_id, user_id = self._context_ids(trace_info, metadata)
        return {
            "dify.trace_id": trace_info.resolved_trace_id,
            "dify.tenant_id": tenant_id,
            "dify.app_id": app_id,
            "dify.app.name": metadata.get("app_name"),
            "dify.workspace.name": metadata.get("workspace_name"),
            "gen_ai.user.id": user_id,
            "dify.message.id": trace_info.message_id,
        }

    def _metadata(self, trace_info: BaseTraceInfo) -> dict[str, Any]:
        return trace_info.metadata

    def _context_ids(
        self,
        trace_info: BaseTraceInfo,
        metadata: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None]:
        tenant_id = getattr(trace_info, "tenant_id", None) or metadata.get("tenant_id")
        app_id = getattr(trace_info, "app_id", None) or metadata.get("app_id")
        user_id = getattr(trace_info, "user_id", None) or metadata.get("user_id")
        return tenant_id, app_id, user_id

    def _labels(self, **values: AttributeValue) -> dict[str, AttributeValue]:
        return dict(values)

    def _safe_payload_value(self, value: Any) -> str | dict[str, Any] | list[object] | None:
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return cast(dict[str, Any], value)
        if isinstance(value, list):
            items: list[object] = []
            for item in cast(list[object], value):
                items.append(item)
            return items
        return None

    def _content_or_ref(self, value: Any, ref: str) -> Any:
        if self._exporter.include_content:
            return self._maybe_json(value)
        return ref

    def _error_or_ref(self, error: str | None, ref: str) -> str | None:
        if not error:
            return error
        return self._content_or_ref(error, ref)

    def _maybe_json(self, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        try:
            return json.dumps(value, default=str)
        except (TypeError, ValueError):
            return str(value)

    # ------------------------------------------------------------------
    # SPAN-emitting handlers (workflow, node execution, draft node)
    # ------------------------------------------------------------------

    def _workflow_trace(self, info: WorkflowTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:workflow_run_id={info.workflow_run_id}"
        # -- Span attrs: identity + structure + status + timing + gen_ai scalars --
        span_attrs: dict[str, Any] = {
            "dify.trace_id": info.resolved_trace_id,
            "dify.tenant_id": tenant_id,
            "dify.app_id": app_id,
            "dify.workflow.id": info.workflow_id,
            "dify.workflow.run_id": info.workflow_run_id,
            "dify.workflow.status": info.workflow_run_status,
            "dify.workflow.error": self._error_or_ref(info.error, ref),
            "dify.workflow.elapsed_time": info.workflow_run_elapsed_time,
            "dify.invoke_from": metadata.get("triggered_from"),
            "dify.conversation.id": info.conversation_id,
            "dify.message.id": info.message_id,
            "dify.invoked_by": info.invoked_by,
            "gen_ai.usage.total_tokens": info.total_tokens,
            "gen_ai.user.id": user_id,
        }

        trace_correlation_override, parent_span_id_source = info.resolved_parent_context

        parent_ctx = metadata.get("parent_trace_context")
        if isinstance(parent_ctx, dict):
            parent_ctx_dict = cast(dict[str, Any], parent_ctx)
            span_attrs["dify.parent.trace_id"] = parent_ctx_dict.get("trace_id")
            span_attrs["dify.parent.node.execution_id"] = parent_ctx_dict.get("parent_node_execution_id")
            span_attrs["dify.parent.workflow.run_id"] = parent_ctx_dict.get("parent_workflow_run_id")
            span_attrs["dify.parent.app.id"] = parent_ctx_dict.get("parent_app_id")

        self._exporter.export_span(
            EnterpriseTelemetrySpan.WORKFLOW_RUN,
            span_attrs,
            correlation_id=info.workflow_run_id,
            span_id_source=info.workflow_run_id,
            start_time=info.start_time,
            end_time=info.end_time,
            trace_correlation_override=trace_correlation_override,
            parent_span_id_source=parent_span_id_source,
        )

        # -- Companion log: ALL attrs (span + detail) for full picture --
        log_attrs: dict[str, Any] = {**span_attrs}
        log_attrs.update(
            {
                "dify.app.name": metadata.get("app_name"),
                "dify.workspace.name": metadata.get("workspace_name"),
                "gen_ai.user.id": user_id,
                "gen_ai.usage.total_tokens": info.total_tokens,
                "dify.workflow.version": info.workflow_run_version,
            }
        )

        log_attrs["dify.workflow.inputs"] = self._content_or_ref(info.workflow_run_inputs, ref)
        log_attrs["dify.workflow.outputs"] = self._content_or_ref(info.workflow_run_outputs, ref)
        log_attrs["dify.workflow.query"] = self._content_or_ref(info.query, ref)

        emit_telemetry_log(
            event_name=EnterpriseTelemetryEvent.WORKFLOW_RUN,
            attributes=log_attrs,
            signal="span_detail",
            trace_id_source=info.workflow_run_id,
            span_id_source=info.workflow_run_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        # -- Metrics --
        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
        )
        token_labels = TokenMetricLabels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            operation_type=OperationType.WORKFLOW,
            model_provider="",
            model_name="",
            node_type="",
        ).to_dict()
        self._exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, info.total_tokens, token_labels)
        if info.prompt_tokens is not None and info.prompt_tokens > 0:
            self._exporter.increment_counter(EnterpriseTelemetryCounter.INPUT_TOKENS, info.prompt_tokens, token_labels)
        if info.completion_tokens is not None and info.completion_tokens > 0:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.OUTPUT_TOKENS, info.completion_tokens, token_labels
            )
        invoke_from = metadata.get("triggered_from", "")
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="workflow",
                status=info.workflow_run_status,
                invoke_from=invoke_from,
            ),
        )
        # Prefer wall-clock timestamps over the elapsed_time field: elapsed_time defaults
        # to 0 in the DB and can be stale if the Celery write races with the trace task.
        # start_time = workflow_run.created_at, end_time = workflow_run.finished_at.
        if info.start_time and info.end_time:
            workflow_duration = (info.end_time - info.start_time).total_seconds()
        elif info.workflow_run_elapsed_time:
            workflow_duration = float(info.workflow_run_elapsed_time)
        else:
            workflow_duration = 0.0
        self._exporter.record_histogram(
            EnterpriseTelemetryHistogram.WORKFLOW_DURATION,
            workflow_duration,
            self._labels(
                **labels,
                status=info.workflow_run_status,
            ),
        )

        if info.error:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.ERRORS,
                1,
                self._labels(
                    **labels,
                    type="workflow",
                ),
            )

        # -- Emit child node execution spans from DB records --
        self._emit_node_executions_for_workflow(info, trace_correlation_override=trace_correlation_override)

    def _emit_node_executions_for_workflow(
        self,
        workflow_info: WorkflowTraceInfo,
        *,
        trace_correlation_override: str | None = None,
    ) -> None:
        """Query node executions from the DB and emit child spans under the workflow run."""
        from collections.abc import Mapping as MappingABC

        from sqlalchemy.orm import sessionmaker

        from extensions.ext_database import db
        from graphon.enums import WorkflowNodeExecutionMetadataKey
        from repositories.factory import DifyAPIRepositoryFactory

        metadata = self._metadata(workflow_info)
        tenant_id, app_id, user_id = self._context_ids(workflow_info, metadata)

        try:
            repository = DifyAPIRepositoryFactory.create_api_workflow_node_execution_repository(
                sessionmaker(bind=db.engine, expire_on_commit=False)
            )
            rows = repository.get_executions_by_workflow_run(
                tenant_id=tenant_id or "",
                app_id=app_id or "",
                workflow_run_id=workflow_info.workflow_run_id,
            )
        except Exception:
            logger.exception("Failed to query node executions for workflow_run_id=%s", workflow_info.workflow_run_id)
            return

        for row in rows:
            exec_metadata = row.execution_metadata_dict
            process_data = row.process_data_dict or {}

            # Extract token breakdown from outputs.usage (set by LLM node)
            usage: MappingABC[str, Any] = {}
            outputs = row.outputs_dict
            if isinstance(outputs, MappingABC):
                raw_usage = outputs.get("usage")
                if isinstance(raw_usage, MappingABC):
                    usage = raw_usage

            tool_info = exec_metadata.get(WorkflowNodeExecutionMetadataKey.TOOL_INFO)
            tool_name = tool_info.get("tool_name") if isinstance(tool_info, dict) else None

            node_trace_metadata: dict[str, Any] = {
                "tenant_id": tenant_id,
                "app_id": app_id,
                "app_name": metadata.get("app_name"),
                "workspace_name": metadata.get("workspace_name"),
                "user_id": user_id,
                "invoke_from": metadata.get("triggered_from"),
                "conversation_id": metadata.get("conversation_id"),
            }
            # NOTE: Do NOT propagate parent_trace_context to node infos.
            # Cross-trace linking is handled at the workflow-run span level only;
            # node spans are children of their own workflow run span.

            node_info = WorkflowNodeTraceInfo(
                trace_id=workflow_info.trace_id,
                message_id=workflow_info.message_id,
                start_time=row.created_at,
                end_time=row.finished_at,
                metadata=node_trace_metadata,
                workflow_id=workflow_info.workflow_id,
                workflow_run_id=workflow_info.workflow_run_id,
                tenant_id=tenant_id or "",
                node_execution_id=row.node_execution_id or row.id,
                node_id=row.node_id,
                node_type=row.node_type,
                title=row.title,
                status=row.status,
                error=row.error,
                elapsed_time=row.elapsed_time,
                index=row.index,
                predecessor_node_id=row.predecessor_node_id,
                total_tokens=int(exec_metadata.get(WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS, 0)),
                total_price=float(exec_metadata.get(WorkflowNodeExecutionMetadataKey.TOTAL_PRICE, 0.0)),
                currency=exec_metadata.get(WorkflowNodeExecutionMetadataKey.CURRENCY),
                model_provider=process_data.get("model_provider"),
                model_name=process_data.get("model_name"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                tool_name=tool_name,
                iteration_id=exec_metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_ID),
                iteration_index=exec_metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_INDEX),
                loop_id=exec_metadata.get(WorkflowNodeExecutionMetadataKey.LOOP_ID),
                loop_index=exec_metadata.get(WorkflowNodeExecutionMetadataKey.LOOP_INDEX),
                parallel_id=exec_metadata.get(WorkflowNodeExecutionMetadataKey.PARALLEL_ID),
                node_inputs=row.inputs_dict,
                node_outputs=outputs,
                process_data=process_data,
                invoked_by=workflow_info.invoked_by,
            )
            try:
                self._emit_node_execution_trace(
                    node_info,
                    EnterpriseTelemetrySpan.NODE_EXECUTION,
                    "node",
                    trace_correlation_override_param=trace_correlation_override,
                )
            except Exception:
                logger.exception(
                    "Failed to emit node execution trace: node_execution_id=%s",
                    node_info.node_execution_id,
                )

    def _node_execution_trace(self, info: WorkflowNodeTraceInfo) -> None:
        self._emit_node_execution_trace(info, EnterpriseTelemetrySpan.NODE_EXECUTION, "node")

    def _draft_node_execution_trace(self, info: DraftNodeExecutionTrace) -> None:
        self._emit_node_execution_trace(
            info,
            EnterpriseTelemetrySpan.DRAFT_NODE_EXECUTION,
            "draft_node",
            correlation_id_override=info.node_execution_id,
            trace_correlation_override_param=info.workflow_run_id,
        )

    def _emit_node_execution_trace(
        self,
        info: WorkflowNodeTraceInfo,
        span_name: EnterpriseTelemetrySpan,
        request_type: str,
        correlation_id_override: str | None = None,
        trace_correlation_override_param: str | None = None,
    ) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:node_execution_id={info.node_execution_id}"
        # -- Span attrs: identity + structure + status + timing + gen_ai scalars --
        span_attrs: dict[str, Any] = {
            "dify.trace_id": info.resolved_trace_id,
            "dify.tenant_id": tenant_id,
            "dify.app_id": app_id,
            "dify.workflow.id": info.workflow_id,
            "dify.workflow.run_id": info.workflow_run_id,
            "dify.message.id": info.message_id,
            "dify.conversation.id": metadata.get("conversation_id"),
            "dify.node.execution_id": info.node_execution_id,
            "dify.node.id": info.node_id,
            "dify.node.type": info.node_type,
            "dify.node.title": info.title,
            "dify.node.status": info.status,
            "dify.node.error": self._error_or_ref(info.error, ref),
            "dify.node.elapsed_time": info.elapsed_time,
            "dify.node.index": info.index,
            "dify.node.predecessor_node_id": info.predecessor_node_id,
            "dify.node.iteration_id": info.iteration_id,
            "dify.node.loop_id": info.loop_id,
            "dify.node.parallel_id": info.parallel_id,
            "dify.node.invoked_by": info.invoked_by,
            "gen_ai.usage.input_tokens": info.prompt_tokens,
            "gen_ai.usage.output_tokens": info.completion_tokens,
            "gen_ai.usage.total_tokens": info.total_tokens,
            "gen_ai.request.model": info.model_name,
            "gen_ai.provider.name": info.model_provider,
            "gen_ai.user.id": user_id,
        }

        resolved_override, _ = info.resolved_parent_context
        trace_correlation_override = trace_correlation_override_param or resolved_override

        effective_correlation_id = correlation_id_override or info.workflow_run_id
        # Explicitly set parent to the workflow run span so node executions
        # are always children of their workflow run in the trace tree.
        parent_span_id_source = info.workflow_run_id if not correlation_id_override else None
        self._exporter.export_span(
            span_name,
            span_attrs,
            correlation_id=effective_correlation_id,
            span_id_source=info.node_execution_id,
            start_time=info.start_time,
            end_time=info.end_time,
            trace_correlation_override=trace_correlation_override,
            parent_span_id_source=parent_span_id_source,
        )

        # -- Companion log: ALL attrs (span + detail) --
        log_attrs: dict[str, Any] = {**span_attrs}
        log_attrs.update(
            {
                "dify.app.name": metadata.get("app_name"),
                "dify.workspace.name": metadata.get("workspace_name"),
                "dify.invoke_from": metadata.get("invoke_from"),
                "gen_ai.user.id": user_id,
                "gen_ai.usage.total_tokens": info.total_tokens,
                "dify.node.total_price": info.total_price,
                "dify.node.currency": info.currency,
                "gen_ai.provider.name": info.model_provider,
                "gen_ai.request.model": info.model_name,
                "gen_ai.tool.name": info.tool_name,
                "dify.node.iteration_index": info.iteration_index,
                "dify.node.loop_index": info.loop_index,
                "dify.plugin.name": metadata.get("plugin_name"),
                "dify.credential.name": metadata.get("credential_name"),
                "dify.credential.id": metadata.get("credential_id"),
                "dify.dataset.ids": self._maybe_json(metadata.get("dataset_ids")),
                "dify.dataset.names": self._maybe_json(metadata.get("dataset_names")),
            }
        )

        log_attrs["dify.node.inputs"] = self._content_or_ref(info.node_inputs, ref)
        log_attrs["dify.node.outputs"] = self._content_or_ref(info.node_outputs, ref)
        log_attrs["dify.node.process_data"] = self._content_or_ref(info.process_data, ref)

        emit_telemetry_log(
            event_name=span_name.value,
            attributes=log_attrs,
            signal="span_detail",
            trace_id_source=info.workflow_run_id,
            span_id_source=info.node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        # -- Metrics --
        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            node_type=info.node_type,
            model_provider=info.model_provider or "",
        )
        if info.total_tokens:
            token_labels = TokenMetricLabels(
                tenant_id=tenant_id or "",
                app_id=app_id or "",
                operation_type=OperationType.NODE_EXECUTION,
                model_provider=info.model_provider or "",
                model_name=info.model_name or "",
                node_type=info.node_type,
            ).to_dict()
            self._exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, info.total_tokens, token_labels)
            if info.prompt_tokens is not None and info.prompt_tokens > 0:
                self._exporter.increment_counter(
                    EnterpriseTelemetryCounter.INPUT_TOKENS, info.prompt_tokens, token_labels
                )
            if info.completion_tokens is not None and info.completion_tokens > 0:
                self._exporter.increment_counter(
                    EnterpriseTelemetryCounter.OUTPUT_TOKENS, info.completion_tokens, token_labels
                )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type=request_type,
                status=info.status,
                model_name=info.model_name or "",
            ),
        )
        duration_labels = dict(labels)
        duration_labels["model_name"] = info.model_name or ""
        plugin_name = metadata.get("plugin_name")
        if plugin_name and info.node_type in {"tool", "knowledge-retrieval"}:
            duration_labels["plugin_name"] = plugin_name
        self._exporter.record_histogram(EnterpriseTelemetryHistogram.NODE_DURATION, info.elapsed_time, duration_labels)

        if info.error:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.ERRORS,
                1,
                self._labels(
                    **labels,
                    type=request_type,
                    model_name=info.model_name or "",
                ),
            )

    # ------------------------------------------------------------------
    # METRIC-ONLY handlers (structured log + counters/histograms)
    # ------------------------------------------------------------------

    def _message_trace(self, info: MessageTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:message_id={info.message_id}"
        attrs = self._common_attrs(info)
        attrs.update(
            {
                "dify.invoke_from": metadata.get("from_source"),
                "dify.conversation.id": metadata.get("conversation_id"),
                "dify.conversation.mode": info.conversation_mode,
                "gen_ai.provider.name": metadata.get("ls_provider"),
                "gen_ai.request.model": metadata.get("ls_model_name"),
                "gen_ai.usage.input_tokens": info.message_tokens,
                "gen_ai.usage.output_tokens": info.answer_tokens,
                "gen_ai.usage.total_tokens": info.total_tokens,
                "dify.message.status": metadata.get("status"),
                "dify.message.error": self._error_or_ref(info.error, ref),
                "dify.message.from_source": metadata.get("from_source"),
                "dify.message.from_end_user_id": metadata.get("from_end_user_id"),
                "dify.message.from_account_id": metadata.get("from_account_id"),
                "dify.streaming": info.is_streaming_request,
                "dify.message.time_to_first_token": info.gen_ai_server_time_to_first_token,
                "dify.message.streaming_duration": info.llm_streaming_time_to_generate,
                "dify.workflow.run_id": metadata.get("workflow_run_id"),
            }
        )

        if info.start_time and info.end_time:
            attrs["dify.message.duration"] = (info.end_time - info.start_time).total_seconds()

        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        inputs = self._safe_payload_value(info.inputs)
        outputs = self._safe_payload_value(info.outputs)
        attrs["dify.message.inputs"] = self._content_or_ref(inputs, ref)
        attrs["dify.message.outputs"] = self._content_or_ref(outputs, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.MESSAGE_RUN,
            attributes=attrs,
            trace_id_source=metadata.get("workflow_run_id") or (str(info.message_id) if info.message_id else None),
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            model_provider=metadata.get("ls_provider") or "",
            model_name=metadata.get("ls_model_name") or "",
        )
        token_labels = TokenMetricLabels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            operation_type=OperationType.MESSAGE,
            model_provider=metadata.get("ls_provider") or "",
            model_name=metadata.get("ls_model_name") or "",
            node_type="",
        ).to_dict()
        self._exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, info.total_tokens, token_labels)
        if info.message_tokens > 0:
            self._exporter.increment_counter(EnterpriseTelemetryCounter.INPUT_TOKENS, info.message_tokens, token_labels)
        if info.answer_tokens > 0:
            self._exporter.increment_counter(EnterpriseTelemetryCounter.OUTPUT_TOKENS, info.answer_tokens, token_labels)
        invoke_from = metadata.get("from_source", "")
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="message",
                status=metadata.get("status", ""),
                invoke_from=invoke_from,
            ),
        )

        if info.start_time and info.end_time:
            duration = (info.end_time - info.start_time).total_seconds()
            self._exporter.record_histogram(EnterpriseTelemetryHistogram.MESSAGE_DURATION, duration, labels)

        if info.gen_ai_server_time_to_first_token is not None:
            self._exporter.record_histogram(
                EnterpriseTelemetryHistogram.MESSAGE_TTFT, info.gen_ai_server_time_to_first_token, labels
            )

        if info.error:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.ERRORS,
                1,
                self._labels(
                    **labels,
                    type="message",
                ),
            )

    def _tool_trace(self, info: ToolTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:message_id={info.message_id}"
        attrs = self._common_attrs(info)
        attrs.update(
            {
                "dify.tool.name": info.tool_name,
                "dify.tool.duration": float(info.time_cost),
                "dify.tool.status": "failed" if info.error else "succeeded",
                "dify.tool.error": self._error_or_ref(info.error, ref),
                "dify.workflow.run_id": metadata.get("workflow_run_id"),
            }
        )
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        attrs["dify.tool.inputs"] = self._content_or_ref(info.tool_inputs, ref)
        attrs["dify.tool.outputs"] = self._content_or_ref(info.tool_outputs, ref)
        attrs["dify.tool.parameters"] = self._content_or_ref(info.tool_parameters, ref)
        attrs["dify.tool.config"] = self._content_or_ref(info.tool_config, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.TOOL_EXECUTION,
            attributes=attrs,
            trace_id_source=info.resolved_trace_id,
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            tool_name=info.tool_name,
        )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="tool",
            ),
        )
        self._exporter.record_histogram(EnterpriseTelemetryHistogram.TOOL_DURATION, float(info.time_cost), labels)

        if info.error:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.ERRORS,
                1,
                self._labels(
                    **labels,
                    type="tool",
                ),
            )

    def _moderation_trace(self, info: ModerationTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        attrs = self._common_attrs(info)
        attrs.update(
            {
                "dify.moderation.flagged": info.flagged,
                "dify.moderation.action": info.action,
                "dify.moderation.preset_response": info.preset_response,
                "dify.moderation.type": metadata.get("moderation_type", "input"),
                "dify.moderation.categories": self._maybe_json(metadata.get("moderation_categories", [])),
                "dify.workflow.run_id": metadata.get("workflow_run_id"),
            }
        )
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        attrs["dify.moderation.query"] = self._content_or_ref(
            info.query,
            f"ref:message_id={info.message_id}",
        )

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.MODERATION_CHECK,
            attributes=attrs,
            trace_id_source=info.resolved_trace_id,
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
        )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="moderation",
            ),
        )

    def _suggested_question_trace(self, info: SuggestedQuestionTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:message_id={info.message_id}"
        attrs = self._common_attrs(info)
        duration: float | None = None
        if info.start_time is not None and info.end_time is not None:
            duration = (info.end_time - info.start_time).total_seconds()
        error = info.error or (info.metadata.get("error") if info.metadata else None)
        status = "failed" if error else (info.status or "succeeded")
        attrs.update(
            {
                "gen_ai.usage.total_tokens": info.total_tokens,
                "dify.suggested_question.status": status,
                "dify.suggested_question.error": self._error_or_ref(error, ref),
                "dify.suggested_question.duration": duration,
                "gen_ai.provider.name": info.model_provider,
                "gen_ai.request.model": info.model_id,
                "dify.suggested_question.count": len(info.suggested_question),
                "dify.workflow.run_id": metadata.get("workflow_run_id"),
            }
        )
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        attrs["dify.suggested_question.questions"] = self._content_or_ref(info.suggested_question, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.SUGGESTED_QUESTION_GENERATION,
            attributes=attrs,
            trace_id_source=info.resolved_trace_id,
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
        )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="suggested_question",
                model_provider=info.model_provider or "",
                model_name=info.model_id or "",
            ),
        )

    def _dataset_retrieval_trace(self, info: DatasetRetrievalTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:message_id={info.message_id}"
        attrs = self._common_attrs(info)
        attrs["dify.retrieval.error"] = self._error_or_ref(info.error, ref)
        attrs["dify.retrieval.status"] = "failed" if info.error else "succeeded"
        if info.start_time and info.end_time:
            attrs["dify.retrieval.duration"] = (info.end_time - info.start_time).total_seconds()
        attrs["dify.workflow.run_id"] = metadata.get("workflow_run_id")
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        docs: list[dict[str, Any]] = []
        documents_any: Any = info.documents
        documents_list: list[Any] = documents_any if isinstance(documents_any, list) else []
        for entry in documents_list:
            if isinstance(entry, dict):
                entry_dict: dict[str, Any] = cast(dict[str, Any], entry)
                docs.append(entry_dict)
        dataset_ids: list[str] = []
        dataset_names: list[str] = []
        structured_docs: list[dict[str, Any]] = []
        for doc in docs:
            meta_raw = doc.get("metadata")
            meta: dict[str, Any] = cast(dict[str, Any], meta_raw) if isinstance(meta_raw, dict) else {}
            did = meta.get("dataset_id")
            dname = meta.get("dataset_name")
            if did and did not in dataset_ids:
                dataset_ids.append(did)
            if dname and dname not in dataset_names:
                dataset_names.append(dname)
            structured_docs.append(
                {
                    "dataset_id": did,
                    "document_id": meta.get("document_id"),
                    "segment_id": meta.get("segment_id"),
                    "score": meta.get("score"),
                }
            )

        attrs["dify.dataset.id"] = self._maybe_json(dataset_ids)
        attrs["dify.dataset.name"] = self._maybe_json(dataset_names)
        attrs["dify.retrieval.document_count"] = len(docs)

        embedding_models_raw: Any = metadata.get("embedding_models")
        embedding_models: dict[str, Any] = (
            cast(dict[str, Any], embedding_models_raw) if isinstance(embedding_models_raw, dict) else {}
        )
        if embedding_models:
            providers: list[str] = []
            models: list[str] = []
            for ds_info in embedding_models.values():
                if isinstance(ds_info, dict):
                    ds_info_dict: dict[str, Any] = cast(dict[str, Any], ds_info)
                    p = ds_info_dict.get("embedding_model_provider", "")
                    m = ds_info_dict.get("embedding_model", "")
                    if p and p not in providers:
                        providers.append(p)
                    if m and m not in models:
                        models.append(m)
            attrs["dify.dataset.embedding_providers"] = self._maybe_json(providers)
            attrs["dify.dataset.embedding_models"] = self._maybe_json(models)

        # Add rerank model to logs
        rerank_provider = metadata.get("rerank_model_provider", "")
        rerank_model = metadata.get("rerank_model_name", "")
        if rerank_provider or rerank_model:
            attrs["dify.retrieval.rerank_provider"] = rerank_provider
            attrs["dify.retrieval.rerank_model"] = rerank_model

        retrieval_inputs = self._safe_payload_value(info.inputs)
        attrs["dify.retrieval.query"] = self._content_or_ref(retrieval_inputs, ref)
        attrs["dify.dataset.documents"] = self._content_or_ref(structured_docs, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.DATASET_RETRIEVAL,
            attributes=attrs,
            trace_id_source=metadata.get("workflow_run_id") or (str(info.message_id) if info.message_id else None),
            span_id_source=node_execution_id or (str(info.message_id) if info.message_id else None),
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
        )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="dataset_retrieval",
            ),
        )

        for did in dataset_ids:
            # Get embedding model for this specific dataset
            ds_embedding_info = embedding_models.get(did, {})
            embedding_provider = ds_embedding_info.get("embedding_model_provider", "")
            embedding_model = ds_embedding_info.get("embedding_model", "")

            # Get rerank model (same for all datasets in this retrieval)
            rerank_provider = metadata.get("rerank_model_provider", "")
            rerank_model = metadata.get("rerank_model_name", "")

            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.DATASET_RETRIEVALS,
                1,
                self._labels(
                    **labels,
                    dataset_id=did,
                    embedding_model_provider=embedding_provider,
                    embedding_model=embedding_model,
                    rerank_model_provider=rerank_provider,
                    rerank_model=rerank_model,
                ),
            )

    def _generate_name_trace(self, info: GenerateNameTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:conversation_id={info.conversation_id}"
        attrs = self._common_attrs(info)
        attrs["dify.conversation.id"] = info.conversation_id
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        duration: float | None = None
        if info.start_time is not None and info.end_time is not None:
            duration = (info.end_time - info.start_time).total_seconds()
        error: str | None = metadata.get("error") if metadata else None
        status = "failed" if error else "succeeded"
        attrs["dify.generate_name.duration"] = duration
        attrs["dify.generate_name.status"] = status
        attrs["dify.generate_name.error"] = self._error_or_ref(error, ref)

        inputs = self._safe_payload_value(info.inputs)
        outputs = self._safe_payload_value(info.outputs)
        attrs["dify.generate_name.inputs"] = self._content_or_ref(inputs, ref)
        attrs["dify.generate_name.outputs"] = self._content_or_ref(outputs, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.GENERATE_NAME_EXECUTION,
            attributes=attrs,
            trace_id_source=info.resolved_trace_id,
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
        )
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="generate_name",
            ),
        )

    def _prompt_generation_trace(self, info: PromptGenerationTraceInfo) -> None:
        metadata = self._metadata(info)
        tenant_id, app_id, user_id = self._context_ids(info, metadata)
        ref = f"ref:trace_id={info.trace_id}"
        attrs = {
            "dify.trace_id": info.resolved_trace_id,
            "dify.tenant_id": tenant_id,
            "gen_ai.user.id": user_id,
            "dify.app_id": app_id or "",
            "dify.app.name": metadata.get("app_name"),
            "dify.workspace.name": metadata.get("workspace_name"),
            "dify.prompt_generation.operation_type": info.operation_type,
            "gen_ai.provider.name": info.model_provider,
            "gen_ai.request.model": info.model_name,
            "gen_ai.usage.input_tokens": info.prompt_tokens,
            "gen_ai.usage.output_tokens": info.completion_tokens,
            "gen_ai.usage.total_tokens": info.total_tokens,
            "dify.prompt_generation.duration": info.latency,
            "dify.prompt_generation.status": "failed" if info.error else "succeeded",
            "dify.prompt_generation.error": self._error_or_ref(info.error, ref),
        }
        node_execution_id = metadata.get("node_execution_id")
        if node_execution_id:
            attrs["dify.node.execution_id"] = node_execution_id

        if info.total_price is not None:
            attrs["dify.prompt_generation.total_price"] = info.total_price
            attrs["dify.prompt_generation.currency"] = info.currency

        outputs = self._safe_payload_value(info.outputs)
        attrs["dify.prompt_generation.instruction"] = self._content_or_ref(info.instruction, ref)
        attrs["dify.prompt_generation.output"] = self._content_or_ref(outputs, ref)

        emit_metric_only_event(
            event_name=EnterpriseTelemetryEvent.PROMPT_GENERATION_EXECUTION,
            attributes=attrs,
            trace_id_source=info.resolved_trace_id,
            span_id_source=node_execution_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

        token_labels = TokenMetricLabels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            operation_type=info.operation_type,
            model_provider=info.model_provider,
            model_name=info.model_name,
            node_type="",
        ).to_dict()

        labels = self._labels(
            tenant_id=tenant_id or "",
            app_id=app_id or "",
            operation_type=info.operation_type,
            model_provider=info.model_provider,
            model_name=info.model_name,
        )

        self._exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, info.total_tokens, token_labels)
        if info.prompt_tokens > 0:
            self._exporter.increment_counter(EnterpriseTelemetryCounter.INPUT_TOKENS, info.prompt_tokens, token_labels)
        if info.completion_tokens > 0:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.OUTPUT_TOKENS, info.completion_tokens, token_labels
            )

        prompt_status = "failed" if info.error else "succeeded"
        self._exporter.increment_counter(
            EnterpriseTelemetryCounter.REQUESTS,
            1,
            self._labels(
                **labels,
                type="prompt_generation",
                status=prompt_status,
            ),
        )

        self._exporter.record_histogram(
            EnterpriseTelemetryHistogram.PROMPT_GENERATION_DURATION,
            info.latency,
            self._labels(**labels, status=prompt_status),
        )

        if info.error:
            self._exporter.increment_counter(
                EnterpriseTelemetryCounter.ERRORS,
                1,
                self._labels(
                    **labels,
                    type="prompt_generation",
                ),
            )
