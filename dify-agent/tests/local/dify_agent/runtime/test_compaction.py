import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import (
    CompactionPart,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai_harness.compaction import (
    ClearToolResults,
    CompactionReceiptPart,
    ContextUsageMeasuredEvent,
    LimitWarningPart,
    ReportContextUsage,
    SlidingWindowCompaction,
    SummarizingCompaction,
    TieredCompaction,
    WarnNearLimits,
)

from dify_agent.runtime.compaction import (
    build_compaction_capability,
    build_compaction_fallback,
    build_context_usage_capability,
)


def test_build_compaction_capability_uses_effective_input_budget_and_standard_tiers() -> None:
    capability = build_compaction_capability(
        context_window_tokens=10_000,
        model_settings={"max_tokens": 3_000},
    )

    assert isinstance(capability, TieredCompaction)
    assert capability.target_tokens == 7_000
    assert len(capability.tiers) == 2
    assert isinstance(capability.tiers[0], ClearToolResults)
    assert capability.tiers[0].keep_pairs == 3
    assert capability.tiers[0].clear_tool_inputs is False
    assert isinstance(capability.tiers[1], SummarizingCompaction)
    assert capability.tiers[1].model is None
    assert capability.tiers[1].keep_messages == 20
    assert capability.tiers[1].preserve_first_user_message is True
    assert capability.tiers[1].incremental is True


def test_build_compaction_capability_uses_default_budget_and_handles_unknown_window() -> None:
    capability = build_compaction_capability(context_window_tokens=10_001, model_settings=None)

    assert isinstance(capability, TieredCompaction)
    assert capability.target_tokens == 8_000
    assert build_compaction_capability(context_window_tokens=None, model_settings=None) is None


@pytest.mark.parametrize(
    "max_tokens",
    [
        pytest.param(1_000, id="default-budget-wins"),
        pytest.param(0, id="zero-is-ignored"),
        pytest.param(-1, id="negative-is-ignored"),
    ],
)
def test_build_compaction_capability_uses_default_budget_when_output_reservation_is_smaller(
    max_tokens: int,
) -> None:
    capability = build_compaction_capability(
        context_window_tokens=10_000,
        model_settings={"max_tokens": max_tokens},
    )

    assert isinstance(capability, TieredCompaction)
    assert capability.target_tokens == 8_000


def test_build_compaction_capability_rejects_output_budget_that_consumes_window() -> None:
    with pytest.raises(ValueError, match="Model max_tokens must leave a positive input context budget"):
        _ = build_compaction_capability(
            context_window_tokens=1_000,
            model_settings={"max_tokens": 1_000},
        )


def test_compaction_clears_only_tool_results_older_than_the_last_three_pairs() -> None:
    history: list[ModelRequest | ModelResponse] = []
    for index in range(4):
        tool_call_id = f"call-{index}"
        history.extend(
            [
                ModelResponse(parts=[ToolCallPart("lookup", {"query": index}, tool_call_id)]),
                ModelRequest(parts=[ToolReturnPart("lookup", "x" * 4_000, tool_call_id)]),
            ]
        )

    capability = build_compaction_capability(context_window_tokens=4_100, model_settings=None)
    assert capability is not None
    agent = Agent[None, str](TestModel(call_tools=[]), deps_type=type(None))
    result = agent.run_sync("next", message_history=history, capabilities=[capability])

    tool_returns = [
        part
        for message in result.all_messages()
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    assert [part.content for part in tool_returns] == ["[tool result cleared]", *("x" * 4_000 for _ in range(3))]


def test_compaction_summary_is_present_in_full_run_history() -> None:
    history: list[ModelRequest | ModelResponse] = []
    for index in range(30):
        history.extend(
            [
                ModelRequest(parts=[UserPromptPart(f"user-{index}-" + "u" * 120)]),
                ModelResponse(parts=[TextPart(f"assistant-{index}-" + "a" * 120)], model_name="test"),
            ]
        )

    capability = build_compaction_capability(context_window_tokens=1_000, model_settings=None)
    assert capability is not None
    agent = Agent[None, str](
        TestModel(call_tools=[], custom_output_text="summary body"),
        deps_type=type(None),
    )
    result = agent.run_sync(
        "next",
        message_history=history,
        capabilities=[capability],
    )

    messages = result.all_messages()
    assert len(messages) < len(history)
    summaries = [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, CompactionPart)
    ]
    assert summaries == ["summary body"]
    assert any(
        isinstance(part, UserPromptPart) and str(part.content).startswith("user-0-")
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
    )


def test_build_compaction_fallback_warns_and_hard_truncates_without_summarizing() -> None:
    capabilities = build_compaction_fallback(context_window_tokens=10_000)

    assert len(capabilities) == 2
    warn, truncate = capabilities
    assert isinstance(warn, WarnNearLimits)
    assert warn.max_context_tokens == 10_000
    assert warn.warning_threshold == 0.9
    assert isinstance(truncate, SlidingWindowCompaction)
    assert truncate.max_tokens == 10_000
    assert truncate.keep_messages == 20
    assert truncate.receipts is True
    assert truncate.preserve_first_user_message is True


def test_build_compaction_fallback_returns_no_capabilities_for_unknown_window() -> None:
    assert build_compaction_fallback(context_window_tokens=None) == []


def test_compaction_fallback_overflow_drops_oldest_with_observable_warning_and_receipt() -> None:
    history: list[ModelRequest | ModelResponse] = []
    for index in range(30):
        history.extend(
            [
                ModelRequest(parts=[UserPromptPart(f"user-{index}-" + "u" * 200)]),
                ModelResponse(parts=[TextPart(f"assistant-{index}-" + "a" * 200)], model_name="test"),
            ]
        )

    def respond(_messages, _info):
        return ModelResponse(parts=[TextPart("done")], model_name="test")

    capabilities = build_compaction_fallback(context_window_tokens=500)
    agent = Agent[None, str](FunctionModel(respond), deps_type=type(None))
    result = agent.run_sync("next", message_history=history, capabilities=capabilities)

    messages = result.all_messages()
    parts = [part for message in messages if isinstance(message, ModelRequest) for part in message.parts]

    # The near-limit warning is observable (never silent): the model is told it is approaching the limit.
    assert any(isinstance(part, LimitWarningPart) for part in parts)
    # Hard truncation is never silent: it produced an observable receipt proving the drop happened.
    assert any(isinstance(part, CompactionReceiptPart) for part in parts)
    assert len(messages) < len(history)

    def _has_prompt(prefix: str) -> bool:
        return any(
            isinstance(part, UserPromptPart) and str(part.content).startswith(prefix)
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
        )

    # The newest message is retained; the oldest dropped ones are gone.
    assert _has_prompt("user-29-")
    assert not _has_prompt("user-1-")


def test_build_context_usage_capability_uses_configured_window() -> None:
    capability = build_context_usage_capability(context_window_tokens=4096)

    assert isinstance(capability, ReportContextUsage)
    assert capability.context_window == 4096
    assert build_context_usage_capability(context_window_tokens=None).context_window is None


def test_context_usage_capability_emits_measured_event_for_configured_window() -> None:
    measured: list[ContextUsageMeasuredEvent] = []
    agent = Agent[None, str](TestModel(call_tools=[]), deps_type=type(None))

    @agent.on_event(ContextUsageMeasuredEvent)
    def _collect(_ctx, event: ContextUsageMeasuredEvent) -> None:
        measured.append(event)

    history = [ModelRequest(parts=[UserPromptPart("hello " + "world " * 50)])]
    capability = build_context_usage_capability(context_window_tokens=4096)
    agent.run_sync("next", message_history=history, capabilities=[capability])

    assert len(measured) == 1
    event = measured[0]
    assert event.window_tokens == 4096
    assert event.used_tokens > 0
    assert event.resolved is True
    assert event.fraction == event.used_tokens / event.window_tokens


def test_context_usage_capability_marks_window_unresolved_when_unknown() -> None:
    measured: list[ContextUsageMeasuredEvent] = []
    agent = Agent[None, str](TestModel(call_tools=[]), deps_type=type(None))

    @agent.on_event(ContextUsageMeasuredEvent)
    def _collect(_ctx, event: ContextUsageMeasuredEvent) -> None:
        measured.append(event)

    capability = build_context_usage_capability(context_window_tokens=None)
    agent.run_sync("next", capabilities=[capability])

    assert len(measured) == 1
    event = measured[0]
    assert event.resolved is False
    assert event.window_tokens > 0
