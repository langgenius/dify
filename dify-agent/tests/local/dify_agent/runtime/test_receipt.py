import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal

import httpx
from pydantic_ai import Agent
from pydantic_ai.messages import (
    InstructionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from pydantic_ai_harness.compaction import ContextUsageMeasuredEvent

from dify_agent.adapters.llm import DifyApiLLMProvider, DifyLLMAdapterModel
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.runtime.receipt import (
    ReceiptCapability,
    build_receipt_capability,
    render_receipt,
)

from tests.local.dify_agent.adapters.llm._test_support import build_stream_response, make_usage


def daemon_adapter(capacity: list[list[dict]]) -> DifyLLMAdapterModel:
    """Build the real daemon adapter over a fake gateway that records its prompt messages."""

    def handler(request: httpx.Request) -> httpx.Response:
        capacity.append(json.loads(request.content)["target"]["prompt_messages"])
        if len(capacity) == 1:
            return build_stream_response(
                {
                    "model": "demo-model",
                    "delta": {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {"id": "call-1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}
                            ],
                        },
                        "usage": make_usage(
                            prompt_tokens=100,
                            completion_tokens=20,
                            prompt_price=Decimal("0.0100"),
                            completion_price=Decimal("0.0050"),
                            total_price=Decimal("0.0150"),
                        ).model_dump(mode="json"),
                    },
                }
            )
        return build_stream_response(
            {
                "model": "demo-model",
                "delta": {
                    "index": 0,
                    "message": {"role": "assistant", "content": "done", "tool_calls": []},
                    "usage": make_usage(
                        prompt_tokens=200,
                        completion_tokens=30,
                        prompt_price=Decimal("0.0200"),
                        completion_price=Decimal("0.0060"),
                        total_price=Decimal("0.0260"),
                    ).model_dump(mode="json"),
                },
            }
        )

    provider = DifyApiLLMProvider(
        plugin_id="openai",
        inner_api_url="http://dify-api",
        inner_api_key="inner-key",
        execution_context=DifyExecutionContextLayerConfig(
            tenant_id="tenant",
            user_id="user",
            user_from="account",
            app_id="app",
            agent_mode="agent_app",
            invoke_from="debugger",
        ),
        agent_run_id="run",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return DifyLLMAdapterModel("demo-model", provider, model_provider="openai")


def test_render_receipt_reports_status_only() -> None:
    line = render_receipt(
        turn=3,
        used_tokens=1_500,
        window_tokens=10_000,
        prompt_tokens=1_500,
        completion_tokens=300,
        elapsed_seconds=12.34,
    )

    assert line == "[receipt] turn=3; context=1500/10000 tokens (15%); tokens_in=1500; tokens_out=300; elapsed=12.3s"
    # Status only: no advice, warning, or imperative anywhere in the line.
    for word in ("should", "must", "consider", "recommend", "warning", "caution", "try to"):
        assert word not in line.lower()


def test_render_receipt_omits_percentage_for_unknown_window() -> None:
    line = render_receipt(
        turn=1,
        used_tokens=250,
        window_tokens=None,
        prompt_tokens=250,
        completion_tokens=40,
        elapsed_seconds=None,
    )

    assert line == "[receipt] turn=1; context=250 tokens; tokens_in=250; tokens_out=40"


def test_build_receipt_capability_uses_configured_window() -> None:
    capability = build_receipt_capability(context_window_tokens=4096)

    assert isinstance(capability, ReceiptCapability)
    assert capability.context_window_tokens == 4096
    assert build_receipt_capability(context_window_tokens=None).context_window_tokens is None


def test_receipt_reaches_every_models_input_including_tool_return_turns() -> None:
    """The receipt is present in every turn's model input, including the tool-return turn."""
    capacity: list[list[dict]] = []
    model = daemon_adapter(capacity)
    agent = Agent[None, str](model, instructions="Be careful.", deps_type=type(None))
    agent.tool(lambda ctx: "tool-result", name="lookup")

    agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=10_000)])

    # A tool round trip produced a second request, so there are two turns to check.
    assert len(capacity) == 2
    assert [message["role"] for message in capacity[1]] == ["system", "user", "assistant", "tool"]

    receipts = [[m for m in messages if "[receipt]" in str(m.get("content"))] for messages in capacity]
    assert len(receipts[0]) == 1, "the first turn carries exactly one receipt"
    assert len(receipts[1]) == 1, "the tool-return turn carries exactly one receipt"

    first = str(receipts[0][0]["content"])
    second = str(receipts[1][0]["content"])
    assert "turn=1" in first
    assert "turn=2" in second, "the tool-return turn reports the next turn number"
    assert "context=" in first and "elapsed=" in first


def test_receipt_does_not_break_the_first_system_message_constraint() -> None:
    """Exactly one system message, first: the vLLM/Qwen chat-template constraint."""
    capacity: list[list[dict]] = []
    model = daemon_adapter(capacity)
    agent = Agent[None, str](model, instructions="Be careful.", deps_type=type(None))
    agent.tool(lambda ctx: "tool-result", name="lookup")

    agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=10_000)])

    for messages in capacity:
        assert messages[0]["role"] == "system"
        assert sum(1 for message in messages if message["role"] == "system") == 1
        # The receipt is front-merged into the leading system prompt, not appended elsewhere.
        assert "[receipt]" in str(messages[0]["content"])


def test_receipt_does_not_accumulate_in_persisted_history() -> None:
    """The receipt is request-scoped: it never enters the history that gets saved."""
    capacity: list[list[dict]] = []
    model = daemon_adapter(capacity)
    agent = Agent[None, str](model, instructions="Be careful.", deps_type=type(None))
    agent.tool(lambda ctx: "tool-result", name="lookup")

    result = agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=10_000)])
    persisted = json.dumps([str(getattr(message, "instructions", "")) for message in result.all_messages()])

    assert "[receipt]" not in persisted
    # Every turn still saw it on the wire.
    assert all("[receipt]" in str(messages[0]["content"]) for messages in capacity)


def test_receipt_token_counts_reconcile_with_terminal_accumulated_usage() -> None:
    """The receipt's cumulative tokens are a prefix of the run's terminal total."""
    capacity: list[list[dict]] = []
    model = daemon_adapter(capacity)
    agent = Agent[None, str](model, instructions="Be careful.", deps_type=type(None))
    agent.tool(lambda ctx: "tool-result", name="lookup")

    result = agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=10_000)])

    assert model.accumulated_usage is not None
    assert result.usage.requests == 2

    # Turn 1 is sent before any usage exists, so its receipt reports no tokens.
    first = str(next(m for m in capacity[0] if "[receipt]" in str(m.get("content")))["content"])
    assert "tokens_in=0" in first
    assert "tokens_out=0" in first
    assert "cost=" not in first

    # Turn 2 is sent after the first response (prompt 100, completion 20).
    second = str(next(m for m in capacity[1] if "[receipt]" in str(m.get("content")))["content"])
    assert "tokens_in=100" in second
    assert "tokens_out=20" in second

    # The terminal total is that prefix plus the second response (prompt 200, completion 30).
    assert model.accumulated_usage.prompt_tokens == 300
    assert model.accumulated_usage.completion_tokens == 50


def test_receipt_reports_context_occupancy_against_the_configured_window() -> None:
    seen: list[str] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(info.instructions))
        return ModelResponse(parts=[TextPart("done")], model_name="test")

    history = [ModelRequest(parts=[UserPromptPart("hello " + "world " * 50)])]
    agent = Agent[None, str](FunctionModel(respond), deps_type=type(None))
    agent.run_sync("next", message_history=history, capabilities=[build_receipt_capability(context_window_tokens=4096)])

    assert len(seen) == 1
    assert "[receipt] turn=1" in seen[0]
    assert "/4096 tokens" in seen[0]


def test_receipt_capability_emits_context_usage_event_once_per_request() -> None:
    """The receipt's single estimate also emits the per-turn context-usage event."""
    measured: list[ContextUsageMeasuredEvent] = []

    agent = Agent[None, str](TestModel(call_tools=[]), deps_type=type(None))

    @agent.on_event(ContextUsageMeasuredEvent)
    def _collect(_ctx: object, event: ContextUsageMeasuredEvent) -> None:
        measured.append(event)

    agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=4096)])

    assert len(measured) == 1
    assert measured[0].window_tokens == 4096
    assert measured[0].used_tokens > 0
    assert measured[0].resolved is True
    assert measured[0].fraction == measured[0].used_tokens / 4096


def test_receipt_turn_number_advances_across_turns() -> None:
    seen: list[str] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(info.instructions))
        if len(seen) == 1:
            return ModelResponse(parts=[ToolCallPart("lookup", {"q": 1}, tool_call_id="c1")], model_name="test")
        return ModelResponse(parts=[TextPart("done")], model_name="test")

    agent = Agent[None, str](FunctionModel(respond), deps_type=type(None))
    agent.tool(lambda ctx: "tool-result", name="lookup")
    agent.run_sync("hello", capabilities=[build_receipt_capability(context_window_tokens=10_000)])

    assert len(seen) == 2
    assert "turn=1" in seen[0]
    assert "turn=2" in seen[1]


@dataclass
class _RetryRequestContext:
    """Minimal stand-in for ``ModelRequestContext`` for the retry unit test."""

    model: object
    messages: list[object]
    model_request_parameters: ModelRequestParameters


class _RetryRunContext:
    """Minimal run context recording emitted capability events."""

    def __init__(self) -> None:
        self.usage = RunUsage()
        self.events: list[ContextUsageMeasuredEvent] = []

    async def emit(self, event: ContextUsageMeasuredEvent) -> None:
        self.events.append(event)


def test_repreparing_a_retried_request_keeps_one_receipt_and_one_event() -> None:
    """An overflow retry re-runs prepare_model_request from the prepared request."""
    capability = build_receipt_capability(context_window_tokens=4096)
    ctx = _RetryRunContext()
    request = _RetryRequestContext(
        model=TestModel(),
        messages=[],
        model_request_parameters=ModelRequestParameters(
            instruction_parts=[InstructionPart(content="Keep this instruction.", dynamic=True, on_change="rewrite")]
        ),
    )

    prepared = asyncio.run(capability.prepare_model_request(ctx, request))
    retried = asyncio.run(capability.prepare_model_request(ctx, prepared))

    assert prepared.model_request_parameters.instruction_parts is not None
    retried_contents = [part.content for part in (retried.model_request_parameters.instruction_parts or [])]
    receipts = [content for content in retried_contents if content.startswith("[receipt]")]
    assert len(receipts) == 1
    assert retried_contents.count("Keep this instruction.") == 1
    assert len(ctx.events) == 1
