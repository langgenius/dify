"""Verify the canonical External batch against normalized, reported provider facts."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_trace_sdk.ids import span_id_for

from adapters.agent_call_tracing import AgentCallTracing
from services.agent_calls.contracts import (
    DispatchInput,
    DispatchPermit,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
)
from services.agent_calls.external_contracts import ExternalCallSnapshot, ExternalCallState
from services.external_agents.agent_call_trace import ExternalCallExecutionFacts
from services.external_agents.traceability import TraceabilityNormalizer, TraceLimits


@pytest.mark.parametrize("reported_total", [None, 0])
def test_external_batch_keeps_verified_parent_steps_once_and_preserves_total_provenance(
    reported_total: int | None,
) -> None:
    started = datetime(2026, 12, 6, 15, 5, tzinfo=UTC)
    ended = started + timedelta(seconds=1)
    call_id = str(uuid4())
    scope_id = str(uuid4())
    scope = ParentScope(
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        root_run_id=scope_id,
        parent_run_id=scope_id,
        parent_agent_id=str(uuid4()),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=str(uuid4()),
        surface=ParentSurface.AGENT_APP,
        conversation_id=str(uuid4()),
    )
    permit = DispatchPermit(
        call_id=call_id,
        dispatch_token=str(uuid4()),
        target=Target(TargetKind.EXTERNAL, str(uuid4())),
        snapshot_id=str(uuid4()),
        context_id=str(uuid4()),
    )
    attempt = DispatchInput(
        scope=scope,
        permit=permit,
        input_data="admitted",
        material_ids=(),
        output_format=None,
        previous_call_id=None,
        context_generation=None,
        deadline_at=ended + timedelta(seconds=30),
        execution_ref=call_id,
        stop_requested_at=None,
        parent_closed_at=None,
    )
    context = ApplicationTracingContext(
        run_id=uuid4(),
        invocation_id=uuid4(),
        trace_id=uuid4().hex,
        parent_span_id=span_id_for(scope_id),
        session_id=scope_id,
        capture_content=False,
    )
    times = {"start_time": started.isoformat(), "end_time": ended.isoformat(), "status": "succeeded"}
    normalized = TraceabilityNormalizer(TraceLimits()).normalize(
        {
            "trace_id": "peer-reported",
            "steps": [
                {
                    "step_id": "tool-step",
                    "parent_step_id": "agent-step",
                    "name": "Reported tool",
                    "call_type": "TOOL",
                    "total_tokens": 29,
                    **times,
                },
                {
                    "step_id": "agent-step",
                    "name": "Reported agent",
                    "call_type": "AGENT",
                    "total_tokens": 40,
                    "parameters": {"Authorization": "Bearer private-token"},
                    "step_action": {
                        "agent_invocation": {
                            "agent_name": "Reported agent",
                            "response_trace": {
                                "trace_id": "nested-peer",
                                "steps": [
                                    {
                                        "step_id": "unlinked-nested-root",
                                        "name": "Unlinked nested root",
                                        "call_type": "AGENT",
                                        **times,
                                    }
                                ],
                            },
                        }
                    },
                    **times,
                },
                {
                    "step_id": "orphan",
                    "parent_step_id": "missing-parent",
                    "name": "Unresolved step",
                    "call_type": "TOOL",
                    **times,
                },
                {
                    "step_id": "unknown-outcome",
                    "name": "Unreported outcome",
                    "call_type": "TOOL",
                    "start_time": started.isoformat(),
                    "end_time": ended.isoformat(),
                },
                {
                    "step_id": "incomplete",
                    "name": "Untimed step",
                    "call_type": "TOOL",
                    "status": "succeeded",
                },
            ],
        },
        source_id="authorized utterance",
        secrets=("private-token",),
    )
    by_id = {step.step_id: step for step in normalized.steps}
    tool, agent = by_id["tool-step"], by_id["agent-step"]
    assert tool.resolved_parent_key == agent.key
    assert by_id["orphan"].resolved_parent_key is None
    assert by_id["unlinked-nested-root"].trace_path == ("agent-step",)
    assert by_id["unknown-outcome"].status is None
    facts = ExternalCallExecutionFacts(
        execution_id=call_id,
        reported_total_tokens=reported_total,
        steps=(*normalized.steps, tool),
        capture_enabled=True,
        capture_content=False,
        ended_at=ended,
    )
    result = ExternalCallSnapshot(call_id, ExternalCallState.SUCCEEDED, execution_state="completed")

    batch = AgentCallTracing._external_batch(context, attempt, result, facts, started_at=started)

    assert batch.final
    assert batch.run_id == context.run_id
    assert batch.invocation_id == context.invocation_id
    assert (
        batch.batch_id == AgentCallTracing._external_batch(context, attempt, result, facts, started_at=started).batch_id
    )
    root, agent_span, tool_span = batch.spans
    assert root.parent_span_id == context.parent_span_id
    assert agent_span.parent_span_id == root.span_id
    assert tool_span.parent_span_id == agent_span.span_id
    assert [span.name for span in batch.spans] == ["External Agent execution", "Reported agent", "Reported tool"]
    assert root.attributes.get("dify.external.reported_total_tokens") == reported_total
    assert ("dify.external.reported_total_tokens" in root.attributes) is (reported_total is not None)
    assert all("dify.external.step.raw" not in span.attributes for span in batch.spans)
    assert "private-token" not in batch.model_dump_json()
