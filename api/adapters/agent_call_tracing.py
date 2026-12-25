"""Attach admitted calls to a frozen application trace and report observed usage."""

import logging
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol.schemas import AgentRunUsage
from dify_agent.protocol.tracing import AgentTraceBatch, AgentTraceSpan
from dify_trace_sdk.ids import span_id_for
from pydantic import JsonValue

from repositories.agent_calls.tracing import AgentCallTraceRepository
from services.agent_calls.contracts import DispatchInput, ParentScope
from services.agent_calls.external_contracts import ExternalCallSnapshot, ExternalCallState
from services.external_agents.agent_call_trace import ExternalCallExecutionFacts
from services.external_agents.traceability import ExternalTraceStep
from services.tracing.service import ApplicationTracingService

logger = logging.getLogger(__name__)
_EXTERNAL_STEP_STATUSES = frozenset({"ok", "success", "succeeded", "completed", "error", "failed"})


def _nanoseconds(value: datetime) -> int:
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return int(aware.timestamp() * 1_000_000_000)


def _ordered_steps(steps: tuple[ExternalTraceStep, ...]) -> tuple[ExternalTraceStep, ...]:
    """Keep parseable steps whose reported ancestry can reach the original Invocation."""
    selected: dict[str, ExternalTraceStep] = {}
    previous_count = -1
    while previous_count != len(selected):
        previous_count = len(selected)
        selected.update(
            (step.key, step)
            for step in steps
            if step.key not in selected
            and step.duration_seconds is not None
            and (step.status in _EXTERNAL_STEP_STATUSES or bool(step.error))
            and (
                step.resolved_parent_key in selected
                or (step.parent_step_id is None and step.resolved_parent_key is None and not step.trace_path)
            )
        )
    return tuple(selected.values())


class AgentCallTracing:
    """Orchestrate optional instrumentation without owning business execution or billing."""

    def __init__(self, *, repository: AgentCallTraceRepository, traces: ApplicationTracingService) -> None:
        self._repository = repository
        self._traces = traces

    def bind_parent(self, scope: ParentScope, context: ApplicationTracingContext | None) -> None:
        """Freeze policy before execution; instrumentation failure stays outside the Call."""
        try:
            self._repository.bind_parent(scope, context)
        except Exception:
            logger.warning("Could not freeze Agent Call tracing for Parent %s", scope.parent_run_id)

    def prepare_native(self, attempt: DispatchInput) -> ApplicationTracingContext | None:
        """Use the existing root envelope and exact Parent span, including for Temporary calls."""
        try:
            bound = self._repository.bound(attempt)
            if bound is None:
                return None
            return self._traces.prepare_delegated_invocation(
                tenant_id=attempt.scope.tenant_id,
                run_id=bound.run_id,
                parent_invocation_id=bound.parent_invocation_id,
                agent_id=attempt.permit.target.id,
                call_id=attempt.permit.call_id,
            )
        except Exception:
            logger.warning("Could not attach Agent Call tracing for Call %s", attempt.permit.call_id)
            return None

    def record_native_usage(self, attempt: DispatchInput, native_run_id: str, usage: AgentRunUsage | None) -> None:
        """Store an actual Native report in the read model; this path does not meter model usage."""
        try:
            self._repository.record_native_usage(attempt, native_run_id, usage)
        except Exception:
            logger.warning("Could not retain Agent Call usage for Call %s", attempt.permit.call_id)

    def finish_external(
        self, attempt: DispatchInput, snapshot: ExternalCallSnapshot, facts: ExternalCallExecutionFacts
    ) -> None:
        """Finalize the exact External receipt on the shared root exporter."""
        if (
            not facts.capture_enabled
            or facts.execution_id != snapshot.invocation_id
            or facts.execution_id != attempt.permit.call_id
        ):
            return
        try:
            bound = self._repository.bound(attempt)
            context = self.prepare_native(attempt) if bound is not None else None
            if bound is not None and context is not None:
                self._traces.ingest(
                    self._external_batch(context, attempt, snapshot, facts, started_at=bound.started_at)
                )
        except Exception:
            logger.warning("Could not retain External tracing for Call %s", attempt.permit.call_id)

    @staticmethod
    def _external_batch(
        context: ApplicationTracingContext,
        attempt: DispatchInput,
        snapshot: ExternalCallSnapshot,
        facts: ExternalCallExecutionFacts,
        *,
        started_at: datetime,
    ) -> AgentTraceBatch:
        """Use Call-owned wrapper identity and normalized provider ancestry, with no derived totals."""
        call_id = attempt.permit.call_id
        invocation = facts.execution_id
        wrapper_id = span_id_for(f"external-call:{invocation}")
        steps = _ordered_steps(facts.steps)
        ids = {step.key: span_id_for(f"external-step:{invocation}:{step.key}") for step in steps}
        attributes: dict[str, JsonValue] = {
            "dify.external.invocation_id": invocation,
            "dify.agent.execution_state": snapshot.state.value,
        }
        if facts.reported_total_tokens is not None:
            attributes["dify.external.reported_total_tokens"] = facts.reported_total_tokens
        started = _nanoseconds(started_at)
        wrapper = AgentTraceSpan(
            trace_id=context.trace_id,
            span_id=wrapper_id,
            parent_span_id=context.parent_span_id,
            name="External Agent execution",
            start_time_ns=started,
            end_time_ns=max(started, _nanoseconds(facts.ended_at or started_at)),
            status="ok" if snapshot.state == ExternalCallState.SUCCEEDED else "error",
            status_message=snapshot.reason,
            attributes=attributes,
        )
        spans = [
            AgentTraceSpan(
                trace_id=context.trace_id,
                span_id=ids[step.key],
                parent_span_id=ids.get(step.resolved_parent_key or "", wrapper_id),
                name=step.name or "External Agent step",
                start_time_ns=_nanoseconds(step.started_at),
                end_time_ns=_nanoseconds(step.ended_at),
                status="error" if step.error is not None or step.status in {"error", "failed"} else "ok",
                status_message=step.error,
                attributes={
                    "dify.external.step_key": step.key,
                    "dify.external.parent_resolved": True,
                    **({"dify.external.step.raw": dict(step.raw_data)} if context.capture_content else {}),
                },
            )
            for step in steps
            if step.started_at is not None and step.ended_at is not None
        ]
        return AgentTraceBatch(
            run_id=context.run_id,
            invocation_id=context.invocation_id,
            batch_id=uuid5(NAMESPACE_URL, f"dify:external-call-trace:{call_id}"),
            spans=[wrapper, *spans],
            final=True,
        )
