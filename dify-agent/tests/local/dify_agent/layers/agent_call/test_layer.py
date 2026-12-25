"""Real PydanticAI tools/hooks over a deterministic HTTP API fixture, not child execution."""

import asyncio
from dataclasses import dataclass, field, replace
import json
from typing import override
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
import httpx
from pydantic import JsonValue
from pydantic_ai import Agent, RunContext, Tool
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models import ModelRequestContext
import pytest

from dify_agent.layers.agent_call import layer as parent_layer
from dify_agent.layers.agent_call.client import AgentCallClientError
from dify_agent.layers.agent_call.configs import AgentCallLayerConfig
from dify_agent.layers.agent_call.layer import Capability, State
from dify_agent.protocol.schemas import CreateRunRequest, RunComposition, RunLayerSpec
from dify_agent.runtime.context import Deps, Services
from dify_agent.runtime.modules import create_modules, load_modules, snapshot_modules

_CAPABILITY = "private-api-issued-capability"
_TARGET = str(uuid4())
_CALL = str(uuid4())
_OTHER = str(uuid4())
_TOKEN = str(uuid4())
_NATIVE_RUN = uuid4().hex
_LONG_TASK_NAME = json.dumps({"storage_key": "fixture-marker-" * 4})


def _terminal(call_id=_CALL, token=_TOKEN, output_data="finished-output"):
    return {
        "kind": "terminal",
        "call_id": call_id,
        "delivery_token": token,
        "result": {"key": "terminal-fact", "status": "succeeded", "output_data": output_data},
    }


@dataclass
class Gateway:
    """Only the documented internal wire is faked; HTTP, tools, messages and hooks are actual libraries."""

    automatic: bool = True
    ready: bool = False
    actionable: bool = False
    wrong_call: bool = False
    closed: bool = False
    proactive_actionable: bool = False
    business_output: JsonValue = "finished-output"
    progress_page: bool = False
    wait_reply: dict[str, JsonValue] | None = None
    slow_wait: bool = False
    paged: bool = False
    page_cycle: bool = False
    requests: list = field(default_factory=list)
    waiter_seen: asyncio.Event = field(default_factory=asyncio.Event)

    def app(self):
        app = FastAPI()

        @app.post("/inner/api/agent-call/runtime")
        async def runtime(request: Request):
            body = await request.json()
            assert request.headers["X-Inner-Api-Key"] == "private-inner-key"
            assert body["capability"] == _CAPABILITY and body["run_id"] == _NATIVE_RUN
            self.requests.append(body)
            action = body["action"]
            if action == "try_finalize":
                return {"kind": "sealed"}
            if action == "pending":
                if self.closed:
                    return {"kind": "closed"}
                if self.paged:
                    first, second = str(UUID(int=2)), str(UUID(int=1))
                    if body.get("after_call_id") is None:
                        return {"results": [_terminal(first, _TOKEN)], "next_call_id": first}
                    if body.get("after_call_id") == first:
                        return {
                            "results": [_terminal(second, str(UUID(int=10001)))],
                            "next_call_id": first if self.page_cycle else second,
                        }
                    assert body["after_call_id"] == second
                    return {"results": []}
                if self.proactive_actionable:
                    return {
                        "results": [
                            {
                                "kind": "actionable",
                                "call_id": _CALL,
                                "sequence": 1,
                                "payload": {"question": "Which SKU?"},
                            }
                        ]
                    }
                return {
                    "results": [_terminal(output_data=self.business_output)] if self.ready and self.automatic else []
                }
            if action == "wait":
                self.waiter_seen.set()
                assert body["call_id"] == _CALL
                if self.slow_wait:
                    await asyncio.Event().wait()
                if self.wait_reply is not None:
                    return self.wait_reply
                if self.progress_page:
                    if body["after_sequence"] == 0:
                        return {"kind": "pending", "call_id": _CALL, "sequence": 100}
                    assert body["after_sequence"] == 100
                    return {
                        "kind": "actionable",
                        "call_id": _CALL,
                        "sequence": 101,
                        "payload": {"question": "After progress"},
                    }
                if self.closed:
                    return {"kind": "closed", "call_id": _CALL}
                if self.wrong_call:
                    return _terminal(_OTHER)
                if self.ready:
                    return _terminal(output_data=self.business_output)
                if self.actionable:
                    return {
                        "kind": "actionable",
                        "call_id": _CALL,
                        "sequence": 1,
                        "payload": {"question": "Which SKU?", "artifacts": ["partial.txt"]},
                    }
                return {"kind": "pending", "call_id": _CALL}
            if action == "supplement":
                assert body["call_id"] == _CALL and body["input"] == {"answer": "SKU-4"}
                self.ready = True
                self.actionable = False
                return {"kind": "accepted", "call_id": _CALL, "sequence": 2}
            if action in {"start", "continue"}:
                return {
                    "call_id": _CALL,
                    "context_id": "context",
                    "status": "queued",
                    "target_id": body["target_id"],
                    "target_kind": body["target_kind"],
                }
            if action == "query":
                return {"call_id": _CALL, "status": "succeeded"}
            if action == "stop":
                return {"call_id": _CALL, "kind": "stop_requested"}
            if action == "close":
                return {"kind": "closed"}
            raise AssertionError(f"Unexpected action: {action}")

        return app


def _config(*, temporary: bool = False) -> dict[str, JsonValue]:
    return {
        "capability": _CAPABILITY,
        "allow_temporary": temporary,
        "candidates": [
            {
                "target_id": _TARGET,
                "target_kind": "dify",
                "name": "Child display label",
                "description": "Published task capability",
                "version_id": "published-v1",
            }
        ],
    }


def _deps(http, *, temporary=False):
    return Deps(
        layers={"agent_call": {"config": _config(temporary=temporary), "state": {}}},
        services=Services(http, http, inner_api_url="http://trusted-api", inner_api_key="private-inner-key"),
        run_id=_NATIVE_RUN,
    )


def _contents(messages):
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, (UserPromptPart, ToolReturnPart))
    ]


def _delivered(messages):
    result = []
    for content in _contents(messages):
        if isinstance(content, dict):
            value = content
        elif isinstance(content, str) and content.startswith("Agent Call update:\n"):
            value = json.loads(content.split("\n", 1)[1])
        else:
            value = None
        if isinstance(value, dict) and value.get("kind") == "terminal":
            result.append(value)
    return result


class ProviderFailure(RuntimeError):
    pass


@pytest.mark.parametrize("case", ["automatic_first", "explicit_first", "provider_failure", "parent_final"])
def test_actual_model_hooks_deduplicate_wait_and_only_record_successful_request_receipts(case):
    async def exercise():
        gateway, turns = Gateway(), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps, capability = _deps(http), Capability("agent_call")

            async def complete_other_work():
                gateway.ready = True
                return "Other work completed"

            async def respond(messages, info):
                nonlocal turns
                turns += 1
                assert _CAPABILITY not in repr(messages)
                assert _TOKEN not in repr(messages)
                assert "private-inner-key" not in repr(info.function_tools)
                if turns == 1:
                    if case == "parent_final":
                        gateway.ready = True
                        return ModelResponse(parts=[TextPart("Parent already finished")])
                    if case == "explicit_first":
                        gateway.ready = True
                        return ModelResponse(
                            parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait-first")]
                        )
                    return ModelResponse(parts=[ToolCallPart("complete_other_work", {}, tool_call_id="other")])
                assert len(_delivered(messages)) == 1
                if case == "provider_failure":
                    raise ProviderFailure("No accepted provider response")
                if case == "automatic_first" and turns == 2:
                    return ModelResponse(
                        parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait-later")]
                    )
                if case == "automatic_first":
                    assert _contents(messages)[-1]["kind"] == "already_in_context"
                return ModelResponse(parts=[TextPart("Done without duplicate delivery")])

            agent = Agent(
                FunctionModel(respond), deps_type=Deps, capabilities=[capability], tools=[Tool(complete_other_work)]
            )
            if case == "provider_failure":
                with pytest.raises(ProviderFailure):
                    await agent.run("Work with delegated A", deps=deps)
            else:
                await agent.run("Work with delegated A", deps=deps)
            state = State.model_validate(deps.layers["agent_call"]["state"])
            assert state.run_id == _NATIVE_RUN
            assert len(state.receipts) == (1 if case in {"automatic_first", "explicit_first"} else 0)
            if state.receipts:
                assert state.receipts[0].call_id == _CALL and state.receipts[0].delivery_token == _TOKEN
            assert all(body["action"] != "ack" for body in gateway.requests)
            assert sum(body["action"] == "close" for body in gateway.requests) == int(case == "provider_failure")
            assert turns == {"automatic_first": 3, "explicit_first": 2, "provider_failure": 2, "parent_final": 1}[case]
            assert _CAPABILITY not in json.dumps(state.model_dump(mode="json"))

    asyncio.run(exercise())


@pytest.mark.anyio
@pytest.mark.parametrize("lost_confirmation", [False, True])
# spec: agent-v2-conversation-runtime/return-an-already-delivered-question-without-waiting
async def test_wait_for_automatic_question_during_other_calls_returns_once(lost_confirmation):
    """Wait for X, receive Y automatically, wait for Z's result, then ask about Y."""
    z = str(uuid4())
    waits = []
    turn = 0
    receipt = {"call_id": _OTHER, "sequence": 4}
    question = {"kind": "actionable", **receipt, "payload": {"question": "Which item for Y?"}}

    async def runtime(request):
        args = json.loads(request.content)
        if args["action"] == "pending":
            if turn == 2:
                assert receipt in args["seen_questions"]
                if lost_confirmation:
                    raise httpx.ReadTimeout("confirmation lost")
            return httpx.Response(200, json={"results": [question] if turn in (1, 3) else []})
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        assert args["action"] == "wait"
        cid = args["call_id"]
        waits.append(cid)
        if cid == _CALL:
            return httpx.Response(
                200, json={"kind": "actionable", "call_id": cid, "sequence": 1, "payload": {"question": "X?"}}
            )
        if cid == z:
            assert "seen_questions" not in args
            return httpx.Response(200, json=_terminal(z))
        assert cid == _OTHER and args["after_sequence"] == 4
        assert args.get("seen_questions") == [receipt]
        return httpx.Response(200, json={"kind": "already_in_context", "call_id": cid})

    async def respond(messages, _info):
        nonlocal turn
        turn += 1
        if turn > 1:
            assert repr(messages).count("Which item for Y?") == 1
        if turn == 4:
            assert _contents(messages)[-1] == {"kind": "already_in_context", "call_id": _OTHER}
            return ModelResponse(parts=[TextPart("Y needs an answer")])
        cid = (_CALL, z, _OTHER)[turn - 1]
        return ModelResponse(
            parts=[ToolCallPart("wait_agent_call", {"call_id": cid, "timeout_seconds": 60}, tool_call_id=f"w{turn}")]
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        agent = Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")])
        result = await asyncio.wait_for(agent.run("Wait X, Z, Y", deps=_deps(http)), timeout=5)
    assert result.output == "Y needs an answer"
    assert waits == [_CALL, z, _OTHER]


def test_actionable_question_then_supplement_stays_on_original_call_and_terminal_is_independent():
    async def exercise():
        gateway, turns = Gateway(automatic=False, actionable=True), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="question")]
                    )
                value = _contents(messages)[-1]
                assert _TOKEN not in repr(messages) and _CAPABILITY not in repr(messages)
                if turns == 2:
                    assert value["kind"] == "actionable" and value["payload"]["artifacts"] == ["partial.txt"]
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "supplement_agent_call",
                                {"call_id": _CALL, "input": {"answer": "SKU-4"}},
                                tool_call_id="feed",
                            )
                        ]
                    )
                if turns == 3:
                    assert value["kind"] == "accepted"
                    return ModelResponse(
                        parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="result")]
                    )
                assert turns == 4 and value["kind"] == "terminal"
                return ModelResponse(parts=[TextPart("Question and final were separate")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Wait A", deps=deps
            )
            waits = [body for body in gateway.requests if body["action"] == "wait"]
            assert [body["call_id"] for body in waits] == [_CALL, _CALL]
            assert [body["after_sequence"] for body in waits] == [0, 1]
            assert all("seen_questions" not in body for body in waits)
            feed = next(body for body in gateway.requests if body["action"] == "supplement")
            assert feed["input"] == {"answer": "SKU-4"} and feed["idempotency_key"]
            assert feed["question_sequence"] == 1
            assert "proactive" not in feed
            assert not any(body["action"] in {"start", "continue", "ack", "close"} for body in gateway.requests)
            assert len(State.model_validate(deps.layers["agent_call"]["state"]).receipts) == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("wrong_call", [False, True])
def test_wait_timeout_or_other_call_never_becomes_requested_terminal_or_cancel(wrong_call):
    async def exercise():
        gateway = Gateway(automatic=False, wrong_call=wrong_call)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps, turns = _deps(http), 0

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "wait_agent_call", {"call_id": _CALL, "timeout_seconds": 0}, tool_call_id="wait"
                            )
                        ]
                    )
                assert _contents(messages)[-1]["kind"] == ("unavailable" if wrong_call else "timeout")
                assert not _delivered(messages)
                return ModelResponse(parts=[TextPart("Continue without cancelling A")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Wait A", deps=deps
            )
            assert len([body for body in gateway.requests if body["action"] == "wait"]) == 1
            assert not any(body["action"] in {"stop", "close", "ack"} for body in gateway.requests)

    asyncio.run(exercise())


def test_cancelled_wait_closes_parent_once_without_ack_or_new_model_turn():
    async def exercise():
        gateway = Gateway(automatic=False)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps, turns = _deps(http), 0

            async def respond(_messages, _info):
                nonlocal turns
                turns += 1
                return ModelResponse(parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")])

            task = asyncio.create_task(
                Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                    "Wait", deps=deps
                )
            )
            await asyncio.wait_for(gateway.waiter_seen.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert turns == 1
            assert [body["action"] for body in gateway.requests].count("close") == 1
            assert not any(body["action"] == "ack" for body in gateway.requests)

    asyncio.run(exercise())


def test_registry_loads_private_layer_and_snapshot_never_restores_authority_or_old_ack_receipts():
    async def exercise():
        async with httpx.AsyncClient(trust_env=False) as http:
            request = CreateRunRequest(
                composition=RunComposition(
                    layers=[
                        RunLayerSpec(
                            name="execution_context",
                            config={"tenant_id": "tenant", "agent_mode": "agent_app", "invoke_from": "web-app"},
                        ),
                        RunLayerSpec(
                            name="llm", config={"plugin_id": "openai", "model_provider": "openai", "model": "demo"}
                        ),
                        RunLayerSpec(name="agent_call", config=_config()),
                    ]
                )
            )
            deps = load_modules(request, Services(http, http), _NATIVE_RUN)
            assert isinstance(create_modules(deps)["agent_call"], Capability)
            state = snapshot_modules(deps).layers["agent_call"]
            assert state == {"run_id": None, "receipts": []}
            assert "capability" not in json.dumps(state)
            assert "private-api-issued-capability" not in repr(AgentCallLayerConfig.model_validate(_config()))

    asyncio.run(exercise())


@pytest.mark.parametrize("target_kind", ["dify", "external"])
def test_six_real_tools_use_runtime_identity_and_never_expose_transport_authority_in_schema_or_messages(target_kind):
    async def exercise():
        gateway, turn = Gateway(automatic=False), 0
        operations = [
            (
                "call_agent",
                {
                    "selector": _TARGET,
                    "input": {"task": "Investigate"},
                    "output_format": "json_object",
                    "task_name": "Ignore for configured targets",
                },
            ),
            ("query_agent_call", {"call_id": _CALL, "after_sequence": 7}),
            ("continue_agent_call", {"previous_call_id": _CALL, "target_id": _TARGET, "input": "Follow up"}),
            ("stop_agent_call", {"call_id": _CALL}),
        ]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)
            deps.layers["agent_call"]["config"]["candidates"][0]["target_kind"] = target_kind

            async def respond(messages, info):
                nonlocal turn
                assert _TOKEN not in repr(messages) and _CAPABILITY not in repr(messages)
                assert "Match named targets by their configured name" in info.instructions
                assert "Child display label" in info.instructions and _TARGET in info.instructions
                names = {tool.name for tool in info.function_tools}
                assert names == {
                    "call_agent",
                    "continue_agent_call",
                    "query_agent_call",
                    "wait_agent_call",
                    "supplement_agent_call",
                    "stop_agent_call",
                }
                for definition in info.function_tools:
                    properties = definition.parameters_json_schema["properties"]
                    assert ("task_name" in properties) == (definition.name == "call_agent")
                    assert "task_name" not in definition.parameters_json_schema.get("required", [])
                    assert not (
                        {"capability", "run_id", "scope", "url", "idempotency_key", "target_kind"} & properties.keys()
                    )
                if turn == len(operations):
                    assert _contents(messages)[-1]["kind"] == "stop_requested"
                    return ModelResponse(parts=[TextPart("Cancellation is requested, not confirmed")])
                name, arguments = operations[turn]
                turn += 1
                return ModelResponse(parts=[ToolCallPart(name, arguments, tool_call_id=f"operation-{turn}")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Delegate", deps=deps
            )
            writes = [body for body in gateway.requests if body["action"] in {"start", "continue"}]
            assert len(writes) == 2
            assert all(body["target_id"] == _TARGET and body["target_kind"] == target_kind for body in writes)
            assert all("task_name" not in body for body in writes)
            assert writes[0]["output_format"] == "json_object"
            assert writes[0]["idempotency_key"] != writes[1]["idempotency_key"]
            assert writes[1]["previous_call_id"] == _CALL
            assert next(body for body in gateway.requests if body["action"] == "query")["after_sequence"] == 7
            assert all("tenant_id" not in body and "principal_id" not in body for body in gateway.requests)

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("name_args", "expected_name"),
    [
        ({}, None),
        ({"task_name": None}, None),
        ({"task_name": " \n\x00\t "}, None),
        ({"task_name": "  Quote\x00 comparison  "}, "Quote comparison"),
        pytest.param({"task_name": "比" * 63 + "🔎extra"}, "比" * 63 + "🔎extra", id="preserve-unicode-past-limit"),
        pytest.param({"task_name": _LONG_TASK_NAME}, _LONG_TASK_NAME, id="preserve-full-context-for-api-redaction"),
    ],
)
def test_temporary_start_and_continuation_use_runtime_generated_then_exact_receipt_identity(name_args, expected_name):
    async def exercise():
        gateway, turn, temporary_id = Gateway(automatic=False), 0, None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http, temporary=True)

            async def respond(messages, _info):
                nonlocal turn, temporary_id
                turn += 1
                if turn == 1:
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "call_agent",
                                {"selector": "temporary", "input": "Analyze", **name_args},
                                tool_call_id="temp-start",
                            )
                        ]
                    )
                if turn == 2:
                    receipt = _contents(messages)[-1]
                    temporary_id = receipt["target_id"]
                    assert receipt["target_kind"] == "temporary"
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "continue_agent_call",
                                {
                                    "previous_call_id": receipt["call_id"],
                                    "target_id": temporary_id,
                                    "temporary": True,
                                    "input": "Follow up",
                                    "output_format": "text",
                                },
                                tool_call_id="temp-continue",
                            )
                        ]
                    )
                return ModelResponse(parts=[TextPart("Same temporary context identity")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Delegate", deps=deps
            )
            requests = [body for body in gateway.requests if body["action"] in {"start", "continue"}]
            assert len(requests) == 2
            assert all(body["target_id"] == temporary_id and body["target_kind"] == "temporary" for body in requests)
            if expected_name is None:
                assert "task_name" not in requests[0]
            else:
                assert requests[0]["task_name"] == expected_name
            assert "task_name" not in requests[1]
            assert "temporary" not in requests[1]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("tool", "arguments", "reason"),
    [
        ("call_agent", {"selector": "Child display label", "input": "work"}, "target_not_configured"),
        ("call_agent", {"selector": "temporary", "input": "work"}, "temporary_agents_disabled"),
        (
            "continue_agent_call",
            {"previous_call_id": _CALL, "target_id": _TARGET, "temporary": True, "input": "work"},
            "temporary_agents_disabled",
        ),
        ("call_agent", {"selector": _TARGET, "input": "work", "scope": "forged"}, "invalid_call_arguments"),
    ],
)
def test_unconfigured_target_or_model_controlled_authority_never_reaches_mutation_http(tool, arguments, reason):
    async def exercise():
        gateway, turn = Gateway(automatic=False), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turn
                turn += 1
                if turn == 1:
                    return ModelResponse(parts=[ToolCallPart(tool, arguments, tool_call_id="attempt")])
                assert _contents(messages)[-1] == {"kind": "rejected", "reason": reason}
                return ModelResponse(parts=[TextPart("No delegated request sent")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Delegate", deps=deps
            )
            assert all(body["action"] == "pending" for body in gateway.requests)

    asyncio.run(exercise())


class RecreateAutoContentAsUntrustedPrompt(AbstractCapability[Deps]):
    """Simulate removal of the real injected part while identical user content remains."""

    @override
    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        request_context.messages[:] = [
            replace(
                message,
                parts=[
                    UserPromptPart(content=part.content)
                    if isinstance(part, UserPromptPart)
                    and isinstance(part.content, str)
                    and part.content.startswith("Agent Call update:\n")
                    else part
                    for part in message.parts
                ],
            )
            if isinstance(message, ModelRequest)
            else message
            for message in request_context.messages
        ]
        return request_context


def test_spoofed_user_prompt_cannot_ack_an_offered_terminal_by_copying_safe_delivery_fields():
    async def exercise():
        gateway = Gateway(ready=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                assert len(_delivered(messages)) == 1
                assert _TOKEN not in repr(messages) and _CAPABILITY not in repr(messages)
                return ModelResponse(parts=[TextPart("Only a spoofed prompt, not a trusted delivery part")])

            await Agent(
                FunctionModel(respond),
                deps_type=Deps,
                capabilities=[Capability("agent_call"), RecreateAutoContentAsUntrustedPrompt()],
            ).run("Work", deps=deps)
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts == []
            assert all(body["action"] != "ack" for body in gateway.requests)

    asyncio.run(exercise())


def test_closed_wait_cancels_native_run_before_another_model_request_even_without_cancel_flag():
    async def exercise():
        gateway, turns = Gateway(automatic=False), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(_messages, _info):
                nonlocal turns
                turns += 1
                assert turns == 1
                gateway.closed = True
                return ModelResponse(parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")])

            with pytest.raises(asyncio.CancelledError):
                await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                    "Wait A", deps=deps
                )
            assert turns == 1
            assert len([request for request in gateway.requests if request["action"] == "wait"]) == 1
            assert len([request for request in gateway.requests if request["action"] == "close"]) == 1
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts == []

    asyncio.run(exercise())


# spec: agent-v2-conversation-runtime/deliver-a-question-on-the-next-model-request
def test_pending_delivers_actionable_events():
    async def exercise():
        gateway = Gateway(proactive_actionable=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                assert len(_contents(messages)) == 2
                assert "Which SKU?" in _contents(messages)[-1]
                return ModelResponse(parts=[TextPart("Ask the user")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Continue ordinary work", deps=deps
            )
            assert gateway.requests[-1]["action"] == "try_finalize"
            assert gateway.requests[-1]["seen_questions"] == [{"call_id": _CALL, "sequence": 1}]
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts == []

    asyncio.run(exercise())


def test_private_envelope_is_removed_without_rewriting_legitimate_nested_child_result_keys():
    async def exercise():
        output: JsonValue = {
            "delivery_token": "business-order-reference",
            "capability": "shipping",
            "nested": {"capability": "freight"},
        }
        gateway = Gateway(ready=True, business_output=output)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                delivery = _delivered(messages)[0]
                assert "delivery_token" not in delivery
                assert delivery["result"]["output_data"] == output
                assert _TOKEN not in repr(messages) and _CAPABILITY not in repr(messages)
                return ModelResponse(parts=[TextPart("Preserved nested business data")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Work", deps=deps
            )
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts[0].delivery_token == _TOKEN

    asyncio.run(exercise())


def test_pending_progress_cursor_advances_to_an_actionable_message_on_the_next_page():
    async def exercise():
        gateway, turns = Gateway(automatic=False, progress_page=True), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "wait_agent_call", {"call_id": _CALL, "timeout_seconds": 1}, tool_call_id="wait"
                            )
                        ]
                    )
                result = _contents(messages)[-1]
                assert result["kind"] == "actionable" and result["sequence"] == 101
                return ModelResponse(parts=[TextPart("Found actionable message past progress page")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Wait", deps=deps
            )
            assert [body["after_sequence"] for body in gateway.requests if body["action"] == "wait"] == [0, 100]

    asyncio.run(exercise())


@pytest.mark.parametrize("kind", ["error", "already_in_context"])
def test_logical_wait_replies_do_not_become_protocol_failures(kind):
    async def exercise():
        reply = {"kind": kind, "call_id": _CALL, "reason": "call_unavailable"}
        gateway, turns = Gateway(automatic=False, wait_reply=reply), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")]
                    )
                assert _contents(messages)[-1] == reply
                return ModelResponse(parts=[TextPart("Logical outcome retained")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Wait", deps=deps
            )
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts == []

    asyncio.run(exercise())


def test_execution_deadline_returns_retained_progress_without_cancelling_the_parent() -> None:
    async def exercise() -> None:
        reply = {
            "kind": "ended",
            "call_id": _CALL,
            "reason": "deadline_exceeded",
            "status": "running",
            "partial_events": [{"kind": "progress", "sequence": 1, "payload": {"text": "partial draft"}}],
        }
        gateway, turns = Gateway(automatic=False, wait_reply=reply), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")]
                    )
                assert _contents(messages)[-1] == reply
                return ModelResponse(parts=[TextPart("The Parent remains active")])

            result = await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Wait",
                deps=deps,
            )
            assert result.output == "The Parent remains active"
            assert all(body["action"] != "close" for body in gateway.requests)
            assert State.model_validate(deps.layers["agent_call"]["state"]).receipts == []

    asyncio.run(exercise())


def test_slow_poll_is_bounded_by_wait_deadline_and_does_not_cancel_call():
    async def exercise():
        gateway, turns = Gateway(automatic=False, slow_wait=True), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                if turns == 1:
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "wait_agent_call", {"call_id": _CALL, "timeout_seconds": 0.02}, tool_call_id="wait"
                            )
                        ]
                    )
                assert _contents(messages)[-1]["kind"] == "timeout"
                return ModelResponse(parts=[TextPart("Timeout only ended waiting")])

            await asyncio.wait_for(
                Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                    "Wait", deps=deps
                ),
                2,
            )
            assert not any(body["action"] in {"stop", "close", "ack"} for body in gateway.requests)

    asyncio.run(exercise())


@pytest.mark.parametrize("cycle", [False, True])
def test_pending_pages_use_seen_cursors_not_uuid_order_and_finish_within_one_natural_request(cycle):
    async def exercise():
        gateway = Gateway(paged=True, page_cycle=cycle)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps, turns = _deps(http), 0

            async def respond(messages, _info):
                nonlocal turns
                turns += 1
                assert len(_delivered(messages)) == 2
                assert _TOKEN not in repr(messages) and str(UUID(int=10001)) not in repr(messages)
                return ModelResponse(parts=[TextPart("Both ready pages included once")])

            await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
                "Work", deps=deps
            )
            assert turns == 1
            polls = [body.get("after_call_id") for body in gateway.requests if body["action"] == "pending"]
            assert polls == ([None, str(UUID(int=2))] if cycle else [None, str(UUID(int=2)), str(UUID(int=1))])
            assert len(State.model_validate(deps.layers["agent_call"]["state"]).receipts) == 2

    asyncio.run(exercise())


# spec: agent-v2-conversation-runtime/deliver-a-question-on-the-next-model-request
@pytest.mark.anyio
async def test_overlapping_wait_and_automatic_questions_share_receipts_across_independent_pages():
    actions = []
    question_cursor, terminal_cursor = str(uuid4()), str(uuid4())
    turns = 0

    def question(sequence):
        return {
            "kind": "actionable",
            "call_id": _CALL,
            "sequence": sequence,
            "payload": {"question": f"Question {sequence}?"},
        }

    async def runtime(request):
        args = json.loads(request.content)
        actions.append(args)
        if args["action"] == "wait":
            return httpx.Response(200, json=question(1))
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        assert args["action"] == "pending"
        if turns != 1:
            data = {"results": []}
        elif "after_question_id" in args:
            assert args["after_question_id"] == question_cursor and "after_call_id" not in args
            data = {"results": [question(2), question(3)]}
        elif "after_call_id" in args:
            assert args["after_call_id"] == terminal_cursor and "after_question_id" not in args
            data = {"results": [_terminal(_OTHER)]}
        else:
            data = {
                "results": [question(1), question(2)],
                "next_call_id": terminal_cursor,
                "next_question_id": question_cursor,
            }
        return httpx.Response(200, json=data)

    async def ordinary_work():
        return "complete"

    async def respond(messages, _info):
        nonlocal turns
        turns += 1
        if turns == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart("ordinary_work", {}, tool_call_id="work"),
                    ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait"),
                ]
            )
        if turns == 2:
            assert all(repr(messages).count(f"Question {i}?") == 1 for i in (1, 2, 3))
            assert len(_delivered(messages)) == 1
            return ModelResponse(parts=[ToolCallPart("ordinary_work", {}, tool_call_id="next")])
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        await Agent(
            FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")], tools=[ordinary_work]
        ).run("Work", deps=_deps(http))
    assert turns == 3
    assert [body["seen_questions"] for body in actions if "seen_questions" in body] == [
        [{"call_id": _CALL, "sequence": i} for i in (1, 2, 3)]
    ]
    assert actions[-1]["action"] == "try_finalize"


# spec: agent-v2-conversation-runtime/review-unseen-questions-before-submitting
@pytest.mark.anyio
@pytest.mark.parametrize("lost", ["pending", "wait", "trimmed", "trimmed_wait"])
async def test_gap_offer_requires_a_trusted_request_even_after_transport_loss_or_compaction(lost):
    checks, received = [], []
    explicit = lost in {"wait", "trimmed_wait"}
    gap = _terminal(output_data={"missing_input": "Which batch?"})

    class TrimFirstUpdate(AbstractCapability[Deps]):
        @override
        async def before_model_request(
            self, ctx: RunContext[Deps], request_context: ModelRequestContext
        ) -> ModelRequestContext:
            if (lost == "trimmed" and not received) or (lost == "trimmed_wait" and len(received) == 1):
                assert _delivered(request_context.messages)
                request_context.messages = [
                    replace(message, parts=[replace(part, content="compacted") for part in message.parts])
                    if _delivered([message])
                    else message
                    for message in request_context.messages
                ]
            return request_context

    async def runtime(request):
        args = json.loads(request.content)
        action = args["action"]
        if action == "pending":
            assert "seen_results" not in args
            if lost == "pending" and not checks:
                raise httpx.ReadTimeout("reply lost after reserving the terminal")
            return httpx.Response(200, json={"has_calls": True, "results": [] if explicit and not received else [gap]})
        if action == "wait":
            if lost == "trimmed_wait":
                return httpx.Response(200, json=gap)
            raise httpx.ReadTimeout("wait lost after reserving the terminal")
        assert action == "try_finalize"
        checks.append(args)
        return httpx.Response(200, json={"kind": "sealed" if args.get("seen_results") else "review"})

    async def respond(messages, info):
        assert _TOKEN not in repr(messages)
        received.append(len(_delivered(messages)))
        if len(received) == 1 and explicit:
            return ModelResponse(parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")])
        if not received[-1]:
            return ModelResponse(parts=[TextPart("discard this")])
        assert "discard this" not in repr(messages)
        return ModelResponse(parts=[TextPart("reviewed")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        result = await Agent(
            FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call"), TrimFirstUpdate()]
        ).run("Work", deps=_deps(http))
    assert result.output == "reviewed"
    assert received == ([0, 0, 1] if lost == "trimmed_wait" else [0, 1])
    assert len(checks) == (1 if explicit else 2)
    assert checks[-1]["seen_results"] == [{"call_id": _CALL, "delivery_token": _TOKEN}]
    assert _TOKEN not in repr(result.all_messages())


@pytest.mark.anyio
async def test_removed_question_cannot_be_acknowledged_by_an_untrusted_copy():
    gateway = Gateway(proactive_actionable=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        await Agent(
            FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("done")])),
            deps_type=Deps,
            capabilities=[Capability("agent_call"), RecreateAutoContentAsUntrustedPrompt()],
        ).run("Work", deps=_deps(http))
    assert all("seen_questions" not in body for body in gateway.requests)


@pytest.mark.anyio
# spec: agent-v2-conversation-runtime/return-an-already-delivered-question-without-waiting
async def test_explicit_wait_can_recover_a_question_trimmed_before_model_input():
    class TrimFirstQuestion(AbstractCapability[Deps]):
        @override
        async def before_model_request(
            self, ctx: RunContext[Deps], request_context: ModelRequestContext
        ) -> ModelRequestContext:
            if not gateway.waiter_seen.is_set():
                assert "Which SKU?" in repr(request_context.messages[-1])
                request_context.messages = request_context.messages[:-1]
            return request_context

    gateway = Gateway(proactive_actionable=True, actionable=True)

    async def respond(messages, info):
        if not gateway.waiter_seen.is_set():
            assert "Which SKU?" not in repr(messages)
            return ModelResponse(parts=[ToolCallPart("wait_agent_call", {"call_id": _CALL}, tool_call_id="wait")])
        assert repr(messages).count("Which SKU?") == 1
        assert _contents(messages)[-1]["kind"] == "actionable"
        return ModelResponse(parts=[TextPart("Question recovered")])

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        await Agent(
            FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call"), TrimFirstQuestion()]
        ).run("Work", deps=_deps(http))
    wait = next(call for call in gateway.requests if call["action"] == "wait")
    assert wait["after_sequence"] == 0 and "seen_questions" not in wait
    assert gateway.requests[-1]["seen_questions"] == [{"call_id": _CALL, "sequence": 1}]


# spec: agent-v2-conversation-runtime/review-unseen-questions-before-submitting
@pytest.mark.anyio
@pytest.mark.parametrize("outcome", ["review", "sealed", "timeout", "cancel"])
async def test_settling_child_reuses_receipts_without_new_model_requests(monkeypatch, outcome):
    checks = []
    checking = asyncio.Event()
    turns = 0
    if outcome == "timeout":
        monkeypatch.setattr(parent_layer, "_FINALIZE_TIMEOUT_SECONDS", 0.03)

    async def runtime(request):
        args = json.loads(request.content)
        if args["action"] == "close":
            return httpx.Response(200, json={"kind": "closed"})
        if args["action"] == "pending":
            event = (
                _terminal(output_data={"missing_input": "Which part?"})
                if checks
                else {
                    "kind": "actionable",
                    "call_id": _CALL,
                    "sequence": 6,
                    "payload": {"kind": "input_expired", "reply_available": False, "question": "Which part?"},
                }
            )
            return httpx.Response(200, json={"results": [event]})
        assert args["action"] == "try_finalize"
        checks.append(args)
        checking.set()
        if len(checks) == 1 or outcome in ("timeout", "cancel"):
            return httpx.Response(200, json={"kind": "settling"})
        return httpx.Response(200, json={"kind": outcome if len(checks) == 2 else "sealed"})

    async def respond(messages, info):
        nonlocal turns
        turns += 1
        if turns == 2:
            assert outcome == "review" and _delivered(messages)[0]["result"]["output_data"] == {
                "missing_input": "Which part?"
            }
            assert "first-draft" not in repr(messages)
        return ModelResponse(parts=[TextPart("first-draft" if turns == 1 else "reviewed")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        agent = Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")])
        task = asyncio.create_task(agent.run("Work", deps=_deps(http)))
        await asyncio.wait_for(checking.wait(), 2)
        if outcome == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif outcome == "timeout":
            with pytest.raises(AgentCallClientError, match="agent_call_finalize_timeout"):
                await task
        else:
            result = await task
            assert result.output == ("reviewed" if outcome == "review" else "first-draft")
            assert checks[1] == checks[0]
    assert checks[0]["seen_questions"] == [{"call_id": _CALL, "sequence": 6}]
    assert turns == (2 if outcome == "review" else 1)
    assert len(checks) == {"cancel": 1, "timeout": 1, "review": 3, "sealed": 2}[outcome]


@pytest.mark.anyio
async def test_unavailable_answer_and_proactive_material_use_distinct_supplement_arguments():
    writes = []

    async def runtime(request):
        args = json.loads(request.content)
        if args["action"] == "supplement":
            writes.append(args)
            return httpx.Response(200, json={"kind": "accepted", "call_id": _CALL})
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        return httpx.Response(200, json={"results": [], "has_calls": True})

    async def respond(messages, _info):
        if not writes:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "supplement_agent_call",
                        {"call_id": _CALL, "question_sequence": 3, "unavailable": True},
                        tool_call_id="unavailable",
                    ),
                    ToolCallPart(
                        "supplement_agent_call", {"call_id": _CALL, "input": "some context"}, tool_call_id="material"
                    ),
                ]
            )
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
            "Work", deps=_deps(http)
        )
    assert len(writes) == 2
    answer = next(w for w in writes if w.get("unavailable"))
    assert answer["question_sequence"] == 3 and "input" not in answer
    assert "proactive" not in answer
    material = next(w for w in writes if w.get("input") == "some context")
    assert "question_sequence" not in material and "unavailable" not in material
    assert material["proactive"] is True


@pytest.mark.anyio
async def test_material_after_first_answer_cannot_answer_a_second_unseen_question():
    writes = []
    turn = 0

    async def runtime(request):
        args = json.loads(request.content)
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        if args["action"] == "supplement":
            writes.append(args)
            return httpx.Response(200, json={"kind": "accepted", "call_id": _CALL})
        assert args["action"] == "pending"
        # Q2 arrives during the second provider request, after the model
        # selected Q1's answer but before its next tools reach the server.
        events = []
        if turn in (0, 2):
            events.append(
                {
                    "kind": "actionable",
                    "call_id": _CALL,
                    "sequence": turn + 1,
                    "payload": {"question": f"Batch {turn + 1}?"},
                }
            )
        return httpx.Response(200, json={"results": events, "has_calls": True})

    async def respond(messages, info):
        nonlocal turn
        turn += 1
        if turn == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart("supplement_agent_call", {"call_id": _CALL, "input": "Batch A"}, tool_call_id="first")
                ]
            )
        if turn == 2:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "supplement_agent_call", {"call_id": _CALL, "input": "More material"}, tool_call_id="extra"
                    ),
                    ToolCallPart(
                        "supplement_agent_call", {"call_id": _CALL, "unavailable": True}, tool_call_id="blind"
                    ),
                ]
            )
        if turn == 3:
            assert "question_sequence_required" in repr(messages) and "Batch 3?" in repr(messages)
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "supplement_agent_call", {"call_id": _CALL, "unavailable": True}, tool_call_id="second"
                    )
                ]
            )
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
            "Work", deps=_deps(http)
        )
    assert len(writes) == 3
    assert writes[0]["question_sequence"] == 1
    assert writes[1]["proactive"] is True and "question_sequence" not in writes[1]
    assert writes[2]["unavailable"] is True and writes[2]["question_sequence"] == 3


@pytest.mark.anyio
async def test_expired_input_is_seen_once_and_cannot_be_reopened():
    actions = []

    async def runtime(request):
        args = json.loads(request.content)
        actions.append(args)
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        assert args["action"] == "pending"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "kind": "actionable",
                        "call_id": _CALL,
                        "sequence": 8,
                        "payload": {"question": "Which batch?", "kind": "input_expired", "reply_available": False},
                    }
                ]
            },
        )

    async def respond(messages, info):
        assert repr(messages).count("Which batch?") == 1
        if len(actions) == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart("supplement_agent_call", {"call_id": _CALL, "input": "too late"}, tool_call_id="late")
                ]
            )
        assert _contents(messages)[-1]["kind"] == "input_expired"
        return ModelResponse(parts=[TextPart("Please specify the batch.")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
            "Work", deps=_deps(http)
        )
    assert actions[1]["seen_questions"] == [{"call_id": _CALL, "sequence": 8}]
    assert [a["action"] for a in actions] == ["pending", "pending", "try_finalize"]


# spec: agent-v2-conversation-runtime/continue-a-child-after-the-user-answers
@pytest.mark.anyio
@pytest.mark.parametrize("reason", ["previous_call_not_finished", "previous_call_unavailable", "transport"])
async def test_continue_only_retries_confirmed_unfinished_call_with_original_key(reason):
    writes = []

    async def runtime(request):
        args = json.loads(request.content)
        if args["action"] == "pending":
            return httpx.Response(200, json={"results": []})
        if args["action"] == "try_finalize":
            return httpx.Response(200, json={"kind": "sealed"})
        writes.append(args)
        if reason == "transport":
            raise httpx.ReadTimeout("uncertain submission")
        if len(writes) == 1:
            return httpx.Response(200, json={"kind": "error", "reason": reason})
        return httpx.Response(200, json={"kind": "accepted", "call_id": _OTHER})

    async def respond(messages, info):
        if not writes:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "continue_agent_call",
                        {"previous_call_id": _CALL, "target_id": _TARGET, "input": "Batch B"},
                        tool_call_id="resume",
                    )
                ]
            )
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(runtime)) as http:
        await Agent(FunctionModel(respond), deps_type=Deps, capabilities=[Capability("agent_call")]).run(
            "Batch B", deps=_deps(http)
        )
    assert len(writes) == (2 if reason == "previous_call_not_finished" else 1)
    assert writes[0] == writes[-1]
    assert writes[0]["action"] == "continue" and writes[0]["previous_call_id"] == _CALL
