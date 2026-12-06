"""Try native next-request delivery without forcing a new model turn.

The model and delivery bookkeeping are deterministic fixtures. The native
request hooks, message history and explicit tools are the real PydanticAI
interfaces used by the Agent runtime. No durable acknowledgement is implied.
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import override

from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.models.function import FunctionModel

from dify_agent.runtime.call_delivery import CallDeliveryChannel, CallTerminalEvent


_TERMINAL = "A-terminal"
_PAYLOAD = "BE00 result for A: synthetic output"


@dataclass
class ProbeState:
    channel: CallDeliveryChannel = field(default_factory=CallDeliveryChannel)
    offered: set[str] = field(default_factory=set)
    acknowledged: set[str] = field(default_factory=set)
    automatic_offers: int = 0
    model_requests: int = 0


class NextRequestDelivery(AbstractCapability[ProbeState]):
    """Offer results in the next natural request, sharing a ledger with explicit wait."""

    @override
    async def before_model_request(
        self, ctx: RunContext[ProbeState], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        state = ctx.deps
        for event in await state.channel.history("A"):
            if isinstance(event, CallTerminalEvent) and event.event_id not in state.offered:
                state.offered.add(event.event_id)
                state.automatic_offers += 1
                request_context.messages.append(ModelRequest(parts=[UserPromptPart(content=_PAYLOAD)]))
        return request_context

    @override
    async def after_model_request(
        self, ctx: RunContext[ProbeState], *, request_context: ModelRequestContext, response: ModelResponse
    ) -> ModelResponse:
        ctx.deps.acknowledged.update(ctx.deps.offered)
        return response


class FixtureProviderFailure(RuntimeError):
    """An attempted model request did not yield any accepted parent progress."""


def _payload_count(messages: list) -> int:
    return sum(
        part.content == _PAYLOAD
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, (UserPromptPart, ToolReturnPart))
    )


def _result_of_last_tool(messages: list) -> object:
    request = messages[-1]
    if not isinstance(request, ModelRequest):
        return None
    return next((part.content for part in request.parts if isinstance(part, ToolReturnPart)), None)


async def _exercise(case: str) -> dict[str, object]:
    state = ProbeState()
    await state.channel.register_call("A")

    async def complete_call() -> None:
        await state.channel.finish_call("A", event_id=_TERMINAL, status="succeeded", output=_PAYLOAD)

    async def respond(messages, _info):
        state.model_requests += 1
        turn = state.model_requests
        if case == "parent_finishes_in_current_request":
            assert turn == 1 and _payload_count(messages) == 0
            await complete_call()
            return ModelResponse(parts=[TextPart("Parent is done")])
        if turn == 1:
            assert _payload_count(messages) == 0
            tool = "explicit_wait" if case == "explicit_first" else "do_other_work"
            return ModelResponse(parts=[ToolCallPart(tool, {}, tool_call_id=tool)])
        if case == "explicit_first":
            assert turn == 2 and _payload_count(messages) == 1 and _result_of_last_tool(messages) == _PAYLOAD
            return ModelResponse(parts=[TextPart("Explicit result received")])
        if case == "provider_fails_after_offer":
            assert turn == 2 and _payload_count(messages) == 1
            raise FixtureProviderFailure("fixture model never returned a result")
        if turn == 2:
            assert _payload_count(messages) == 1
            return ModelResponse(parts=[ToolCallPart("explicit_wait", {}, tool_call_id="later-wait")])
        assert case == "automatic_first" and turn == 3
        assert _payload_count(messages) == 1 and _result_of_last_tool(messages) == "already_in_context"
        return ModelResponse(parts=[TextPart("Automatic result was not repeated")])

    agent = Agent(FunctionModel(respond), deps_type=ProbeState, capabilities=[NextRequestDelivery()])

    @agent.tool_plain
    async def do_other_work() -> str:
        """Let A complete while the parent is running another tool."""
        await complete_call()
        return "work completed"

    @agent.tool_plain
    async def explicit_wait() -> str:
        """Return the result through wait only when it was not already offered."""
        if case == "explicit_first":
            await complete_call()
        result = await state.channel.wait("A")
        assert result.kind == "terminal"
        if result.event.event_id in state.offered:
            return "already_in_context"
        state.offered.add(result.event.event_id)
        assert result.event.output == _PAYLOAD
        return _PAYLOAD

    try:
        await agent.run("Handle call A", deps=state)
    except FixtureProviderFailure:
        assert case == "provider_fails_after_offer"
    else:
        assert case != "provider_fails_after_offer"
    assert any(isinstance(event, CallTerminalEvent) for event in await state.channel.history("A"))
    assert (
        state.model_requests
        == {
            "automatic_first": 3,
            "explicit_first": 2,
            "parent_finishes_in_current_request": 1,
            "provider_fails_after_offer": 2,
        }[case]
    )
    assert state.automatic_offers == int(case in {"automatic_first", "provider_fails_after_offer"})
    assert state.acknowledged == ({_TERMINAL} if case in {"automatic_first", "explicit_first"} else set())
    return {
        "case": case,
        "native_model_requests": state.model_requests,
        "automatic_offers": state.automatic_offers,
        "response_acknowledged": bool(state.acknowledged),
        "terminal_retained": True,
    }


def test_automatic_delivery_and_explicit_wait_share_one_offer() -> None:
    asyncio.run(_exercise("automatic_first"))


def test_explicit_wait_prevents_duplicate_automatic_delivery() -> None:
    asyncio.run(_exercise("explicit_first"))


def test_result_does_not_force_a_model_request_after_parent_finishes() -> None:
    asyncio.run(_exercise("parent_finishes_in_current_request"))


def test_model_failure_does_not_acknowledge_retained_result() -> None:
    asyncio.run(_exercise("provider_fails_after_offer"))


if __name__ == "__main__":
    for case_name in (
        "automatic_first",
        "explicit_first",
        "parent_finishes_in_current_request",
        "provider_fails_after_offer",
    ):
        print(json.dumps(asyncio.run(_exercise(case_name))))
