"""Actual PydanticAI 2.78 hooks/tools and HTTP wire over a deterministic API fixture.

These checks prove the native boundary and mailbox reducer, not a production
database, worker assignment or remote child execution.
"""

import asyncio
from dataclasses import dataclass, field
from hashlib import sha256
import json
from uuid import uuid4

from fastapi import FastAPI, Request
import httpx
from pydantic import JsonValue, ValidationError
from pydantic_ai import Agent, RunContext, Tool
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset
import pytest

from dify_agent.agent_stub.protocol import file_reference
from dify_agent.layers import agent_call_child
from dify_agent.layers.agent_call.layer import Capability as ParentCapability
from dify_agent.layers.agent_call_child import Capability, ChildMailboxError, Config, State
from dify_agent.protocol.schemas import (
    RUN_EVENT_ADAPTER,
    CreateRunRequest,
    PydanticAIStreamRunEvent,
    RunComposition,
    RunLayerSpec,
    RunSucceededEvent,
)
from dify_agent.runtime.agent_factory import create_agent
from dify_agent.runtime.cancellation import RunScopeClosed
from dify_agent.runtime.context import Deps, Services
from dify_agent.runtime.modules import create_modules, load_modules, snapshot_modules
from tests.local.dify_agent.layers.agent_call import test_layer as parent
from tests.local.dify_agent.runtime.test_runner import request, run_runner
from tests.local.dify_agent.shell_support import FakeCommands, completed_shell_command, stub_enabled_shell

_CALL = str(uuid4())
_TOKEN = str(uuid4())
_RUN = uuid4().hex
_SECRET = "private-inner-key"
_ARTIFACTS: list[JsonValue] = ["partial.txt", {"uri": "dify-file://partial", "metadata": {"keep": [1, False]}}]


@dataclass
class Gateway:
    call_id: str = _CALL
    token: str = _TOKEN
    run_id: str = _RUN
    pending: int = 0
    closed: bool = False
    close_on_question_read: bool = False
    answer: bool = True
    old_mail: bool = True
    malformed: str | None = None
    question_error: bool = False
    expiry_answer: bool = False
    lose_expiry_receipt: bool = False
    lose_seal_receipt: bool = False
    unsolicited: bool = False
    unavailable: bool = False
    output_format: str | None = None
    messages: list[dict[str, JsonValue]] = field(default_factory=list)
    requests: list[dict] = field(default_factory=list)
    question: dict | None = None
    reads_after_question: int = 0
    published_file: dict[str, JsonValue] | None = None
    publication_error: dict[str, JsonValue] | None = None

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.post("/inner/api/agent-call/child-runtime")
        async def child_runtime(request: Request):
            body = await request.json()
            assert request.headers["X-Inner-Api-Key"] == _SECRET
            assert body["call_id"] == self.call_id and body["dispatch_token"] == self.token
            assert body["run_id"] == self.run_id
            self.requests.append(body)
            if self.pending:
                self.pending -= 1
                return {"kind": "pending"}
            if self.closed or (self.question is not None and self.close_on_question_read):
                return {"kind": "closed"}
            if body["action"] == "request_input":
                if self.question_error:
                    raise httpx.ReadTimeout("peer echoed " + _TOKEN)
                self.question = body
                if self.old_mail:
                    self.messages.append({"sequence": 3, "payload": {"old": "preserve before question"}})
                if self.unsolicited:
                    self.messages.extend(
                        [
                            {"sequence": 5, "payload": {"unavailable": True, "question_sequence": 4}},
                            {"sequence": 6, "question_sequence": 2, "payload": "Answer for another question"},
                        ]
                    )
                return {"kind": "accepted", "sequence": 4, "output_format": self.output_format}
            if body["action"] == "publish_artifact":
                if self.publication_error is not None:
                    return self.publication_error
                assert self.published_file is not None
                assert body["reference"] == self.published_file["reference"]
                return {"kind": "published", "file": self.published_file}
            if body["action"] == "try_finalize":
                if self.lose_seal_receipt:
                    self.lose_seal_receipt = False
                    raise httpx.ReadTimeout("lost receipt")
                unread = any(message["sequence"] > body["after_sequence"] for message in self.messages)
                return {"kind": "review" if unread else "sealed"}
            assert body["action"] in {"read", "expire_input"}
            if body["action"] == "expire_input":
                assert self.question is not None
                assert body["question_sequence"] == 4
                if self.lose_expiry_receipt:
                    self.lose_expiry_receipt = False
                    raise httpx.ReadTimeout("lost receipt")
                if not self.expiry_answer:
                    return {"kind": "expired"}
                self.messages.extend(
                    [
                        {"sequence": 5, "payload": "Batch A", "question_sequence": 4},
                        {"sequence": 6, "payload": "Priority shipping"},
                    ]
                )
            if self.question is not None:
                self.reads_after_question += 1
                if self.unavailable and self.reads_after_question == 1:
                    self.messages.append({"sequence": 5, "payload": None, "unavailable": True, "question_sequence": 4})
                elif self.answer and self.reads_after_question == 2:
                    self.messages.append(
                        {
                            "sequence": 5,
                            "question_sequence": 4,
                            "payload": {"answer": ["SKU-4"], "dispatch_token": "business field"},
                        }
                    )
            cursor = body["after_sequence"]
            unread = [message for message in self.messages if message["sequence"] > cursor]
            first = unread[:1]
            next_sequence = first[-1]["sequence"] if first else cursor
            reply = {"kind": "ready", "messages": first, "next_sequence": next_sequence, "has_more": len(unread) > 1}
            if self.malformed == "stagnant":
                reply.update(messages=[], has_more=True)
            elif self.malformed == "cursor_jump":
                reply["next_sequence"] = next_sequence + 1
            elif self.malformed == "out_of_order":
                reply.update(messages=[{"sequence": 2, "payload": "two"}, {"sequence": 1, "payload": "one"}])
            return reply

        return app


def _deps(http: httpx.AsyncClient, *, run_id: str = _RUN, state: dict | None = None) -> Deps:
    return Deps(
        layers={"agent_call_child": {"config": {"call_id": _CALL, "dispatch_token": _TOKEN}, "state": state or {}}},
        services=Services(http, http, inner_api_url="http://trusted-api/", inner_api_key=_SECRET),
        run_id=run_id,
    )


def _user_mail(messages) -> list:
    return [
        json.loads(part.content.split("\n", 1)[1])
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
        and isinstance(part.content, str)
        and part.content.startswith("Parent Agent supplement:\n")
    ]


def _tool_results(messages) -> list:
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]


def test_natural_requests_drain_ordered_pages_once_without_spontaneous_model_turns():
    async def exercise():
        gateway = Gateway(messages=[{"sequence": 1, "payload": "one"}, {"sequence": 2, "payload": {"two": [2]}}])
        turns = 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps, capability = _deps(http), Capability("agent_call_child")

            async def ordinary_work():
                gateway.messages.append({"sequence": 3, "payload": "three"})
                return "work done"

            async def model(messages, info):
                nonlocal turns
                turns += 1
                assert _TOKEN not in repr(messages) and _TOKEN not in repr(info.function_tools)
                assert _SECRET not in repr(messages)
                received = [item for page in _user_mail(messages) for item in page]
                assert [item["sequence"] for item in received] == ([1, 2] if turns == 1 else [1, 2, 3])
                if turns == 1:
                    return ModelResponse(parts=[ToolCallPart("ordinary_work", {}, tool_call_id="work-1")])
                return ModelResponse(parts=[TextPart("done")])

            agent = Agent(FunctionModel(model), deps_type=Deps, capabilities=[capability], tools=[Tool(ordinary_work)])
            result = await agent.run("work", deps=deps)
            assert result.output == "done" and turns == 2
            assert State.model_validate(deps.layers["agent_call_child"]["state"]).after_sequence == 3
            count = len(gateway.requests)
            await asyncio.sleep(0.02)
            assert len(gateway.requests) == count

    asyncio.run(exercise())


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("artifact_source", "slot"),
    [
        ("workspace", {}),
        ("tool_file", {}),
        ("workspace", {"variable_name": "report", "variable_type": "file"}),
        ("tool_file", {"variable_name": "附件", "variable_type": "array[file]", "variable_index": 2}),
        ("bare_uuid", {}),
        ("ambiguous", {}),
    ],
)
async def test_child_publishes_verified_files_and_receives_explicit_supplement_material(artifact_source, slot):
    reference = file_reference(str(uuid4()))
    material_id = str(uuid4())
    file = {"reference": reference, "name": "delivery.txt", "mime_type": "text/plain", "size": 12}
    tool_input = {
        "workspace": {"path": "delivery.txt"},
        "tool_file": {"reference": reference},
        "bare_uuid": {"reference": str(uuid4())},
        "ambiguous": {"path": "delivery.txt", "reference": reference},
    }[artifact_source]
    if slot:
        tool_input.update({**slot, "variable_name": f"  {slot['variable_name']}  "})
    valid = artifact_source in ("workspace", "tool_file")
    messages_to_deliver = [
        {
            "sequence": 1,
            "payload": "Use this file",
            "material_ids": [material_id],
            "materials": [{"transfer_method": "local_file", "reference": file_reference(material_id)}],
        },
        {"sequence": 2, "payload": "Still use this text", "material_status": "material_unavailable"},
    ]
    gateway = Gateway(published_file=file, messages=messages_to_deliver)

    async def model(messages, info):
        assert _TOKEN not in repr(messages) + repr(info.function_tools)
        receipts = _tool_results(messages)
        if not receipts:
            properties = next(
                tool for tool in info.function_tools if tool.name == "deliver_agent_call_file"
            ).parameters_json_schema["properties"]
            assert set(properties) == {"path", "reference", "variable_name", "variable_type", "variable_index"}
            assert _user_mail(messages) == [messages_to_deliver]
            assert "dify-agent file download TRANSFER_METHOD REFERENCE" in repr(messages)
            return ModelResponse(parts=[ToolCallPart("deliver_agent_call_file", tool_input, tool_call_id="deliver-1")])
        if valid:
            assert receipts == [{"kind": "published", "file": file}]
        else:
            assert receipts == [{"kind": "unavailable", "reason": "agent_call_artifact_selection_invalid"}]
        return ModelResponse(parts=[TextPart("Delivered")])

    def run(script, cwd, env, timeout):
        return completed_shell_command(json.dumps({"transfer_method": "tool_file", "reference": reference}))

    commands = FakeCommands(run_handler=run)
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http,
        stub_enabled_shell(commands) as shell,
    ):
        deps = _deps(http)
        deps.resources.shells["shell"] = shell
        agent = Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")])
        result = await agent.run("Produce a file", deps=deps)
    assert result.output == "Delivered"
    assert len(commands.run_calls) == (1 if artifact_source == "workspace" else 0)
    published = [request for request in gateway.requests if request["action"] == "publish_artifact"]
    if valid:
        assert published == [
            {
                "call_id": _CALL,
                "dispatch_token": _TOKEN,
                "run_id": _RUN,
                "action": "publish_artifact",
                "reference": reference,
                **slot,
            }
        ]
    else:
        assert published == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "slot",
    [
        {"variable_name": "report"},
        {"variable_type": "file"},
        {"variable_index": 0},
        {"variable_name": "  ", "variable_type": "file"},
        {"variable_name": "a" * 129, "variable_type": "file"},
        {"variable_name": "a\x00b", "variable_type": "file"},
        {"variable_name": "a\nb", "variable_type": "file"},
        {"variable_name": "a\x7fb", "variable_type": "file"},
        {"variable_name": "report", "variable_type": "string"},
        {"variable_name": "report", "variable_type": "file", "variable_index": 1},
        {"variable_name": "reports", "variable_type": "array[file]"},
        {"variable_name": "reports", "variable_type": "array[file]", "variable_index": -1},
        {"variable_name": "reports", "variable_type": "array[file]", "variable_index": 10000},
        {"variable_name": "reports", "variable_type": "array[file]", "variable_index": True},
        {"variable_name": "reports", "variable_type": "array[file]", "variable_index": "0"},
    ],
)
async def test_invalid_file_variable_is_rejected_before_upload_or_publication(slot):
    gateway = Gateway()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("unused")]))
        ctx = RunContext(deps=_deps(http), model=model, usage=None, prompt="work")
        result = await Capability("agent_call_child").deliver_file(ctx, path="delivery.txt", **slot)
        assert result == {"kind": "unavailable", "reason": "agent_call_artifact_selection_invalid"}
        assert gateway.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("kind", "reason", "expected"),
    [
        ("error", "file_position_conflict", "file_position_conflict"),
        ("error", "file_variable_type_conflict", "file_variable_type_conflict"),
        ("error", "file_position_conflict: " + _TOKEN, "agent_call_artifact_receipt_unavailable"),
        ("error", {"private": _TOKEN}, "agent_call_artifact_receipt_unavailable"),
        ("unexpected", "file_position_conflict", "agent_call_artifact_receipt_unavailable"),
    ],
)
async def test_file_publication_exposes_only_known_conflict_codes(kind, reason, expected):
    gateway = Gateway(publication_error={"kind": kind, "reason": reason, "detail": _SECRET})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("unused")]))
        ctx = RunContext(deps=_deps(http), model=model, usage=None, prompt="work")
        result = await Capability("agent_call_child").deliver_file(
            ctx, reference=file_reference(str(uuid4())), variable_name="report", variable_type="file"
        )
        assert result == {"kind": "unavailable", "reason": expected}
        assert len(gateway.requests) == 1


@pytest.mark.parametrize("answer", [True, False])
def test_question_uses_actual_tool_digest_preserves_artifacts_and_only_new_mail_wakes(answer):
    async def exercise():
        gateway, turns = Gateway(answer=answer), 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)

            async def model(messages, info):
                nonlocal turns
                turns += 1
                assert _TOKEN not in repr(messages)
                if turns == 1:
                    tool = next(tool for tool in info.function_tools if tool.name == "request_parent_input")
                    assert "dispatch_token" not in repr(tool.parameters_json_schema)
                    assert "run_id" not in repr(tool.parameters_json_schema)
                    properties = tool.parameters_json_schema["properties"]
                    assert properties["question"]["maxLength"] == 2048
                    assert properties["artifacts"]["maxItems"] == 100
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                "request_parent_input",
                                {
                                    "question": "  Which SKU?  ",
                                    "artifacts": _ARTIFACTS,
                                    "timeout_seconds": 0.3 if answer else 0,
                                },
                                tool_call_id="question-turn-1",
                            )
                        ]
                    )
                result = _tool_results(messages)[0]
                assert answer and result["kind"] == "ready"
                assert result["messages"][0] == {"sequence": 3, "payload": {"old": "preserve before question"}}
                assert result["messages"][1]["payload"] == {"answer": ["SKU-4"], "dispatch_token": "business field"}
                assert _user_mail(messages) == []
                return ModelResponse(parts=[TextPart("answer interpreted")])

            result = await Agent(
                FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]
            ).run("work", deps=deps)
            if answer:
                assert result.output == "answer interpreted"
                assert turns == 2
            else:
                assert turns == 1
                assert "Which SKU?" in result.output and "partial.txt" in result.output
                assert "preserve before question" not in result.output
            assert gateway.question["question"] == "  Which SKU?  "
            assert gateway.question["artifacts"] == _ARTIFACTS
            assert (
                gateway.question["message_key"]
                == sha256(f"{_RUN}:question-turn-1:request_parent_input".encode()).hexdigest()
            )
            if answer:
                # The next natural model request performs one final empty read.
                assert gateway.reads_after_question == 3

    asyncio.run(exercise())


@pytest.mark.anyio
@pytest.mark.parametrize("unavailable", [False, True])
@pytest.mark.parametrize("output_format", [None, "json_array"])
# spec: agent-v2-conversation-runtime/finish-with-missing-information
async def test_unanswered_question_finishes_stream_and_prevents_remaining_tool_effects(unavailable, output_format):
    gateway = Gateway(answer=False, unavailable=unavailable, output_format=output_format)
    work = "Confirmed PO-2048 has two batches"
    args = {"question": "Which batch?", "completed_work": work, "artifacts": _ARTIFACTS, "timeout_seconds": 0}

    async def ship():
        pytest.fail("An unanswered question must stop later tool execution")

    async def model(messages, info):
        assert gateway.question is None
        yield {
            0: DeltaToolCall(name="request_parent_input", json_args=json.dumps(args), tool_call_id="question-1"),
            1: DeltaToolCall(name="ship", json_args="{}", tool_call_id="ship-1"),
        }

    events = []

    async def handle_events(ctx, stream):
        async for event in stream:
            events.append(event)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        agent = create_agent(
            FunctionModel(stream_function=model),
            toolsets=[FunctionToolset([ship])],
            capabilities=[Capability("agent_call_child")],
        )
        result = await agent.run("work", deps=_deps(http), event_stream_handler=handle_events)
    assert events and result.usage.requests == 1
    assert gateway.question["completed_work"] == work
    assert [item["action"] for item in gateway.requests].count("expire_input") == (0 if unavailable else 1)
    summary = {
        "completed_work": work,
        "missing_input": "Which batch?",
        "artifacts": _ARTIFACTS,
        "reason": "parent_input_unavailable" if unavailable else "parent_input_timeout",
    }
    assert json.loads(result.output) == ([summary] if output_format == "json_array" else summary)
    question, skipped = _tool_results(result.all_messages())
    assert question["output"] == summary and skipped == {"kind": "closed"}
    assert _TOKEN not in result.output and _SECRET not in result.output


@pytest.mark.anyio
# spec: agent-v2-conversation-runtime/finish-with-missing-information
async def test_answer_committed_during_expiration_wins_and_drains_following_pages():
    gateway = Gateway(answer=False, expiry_answer=True, lose_expiry_receipt=True)

    async def model(messages, info):
        if gateway.question is None:
            return ModelResponse(
                parts=[
                    ToolCallPart("request_parent_input", {"question": "Batch?", "timeout_seconds": 0}, tool_call_id="q")
                ]
            )
        [result] = _tool_results(messages)
        assert result["kind"] == "ready"
        assert [m["sequence"] for m in result["messages"]] == [3, 5, 6]
        assert result["messages"][1]["payload"] == "Batch A"
        assert _user_mail(messages) == []
        return ModelResponse(parts=[TextPart("Using A")])

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        agent = Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")])
        result = await agent.run("work", deps=_deps(http))
    assert result.output == "Using A" and result.usage.requests == 2
    assert [request["action"] for request in gateway.requests].count("request_input") == 1
    first, retry = [request for request in gateway.requests if request["action"] == "expire_input"]
    assert first == retry


@pytest.mark.anyio
# spec: agent-v2-conversation-runtime/finish-with-missing-information
async def test_nested_child_gap_ends_without_reopening_its_own_parent_review():
    child = Gateway(run_id=parent._NATIVE_RUN, answer=False, unsolicited=True)
    outer = parent.Gateway(proactive_actionable=True)
    app = outer.app()
    app.include_router(child.app().router)

    async def model(messages, info):
        assert child.question is None
        return ModelResponse(
            parts=[
                ToolCallPart("request_parent_input", {"question": "Batch?", "timeout_seconds": 0}, tool_call_id="q"),
            ]
        )

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
        deps = parent._deps(http)
        deps.layers.update(_deps(http).layers)
        agent = create_agent(
            FunctionModel(model),
            toolsets=[],
            capabilities=[ParentCapability("agent_call"), Capability("agent_call_child")],
        )
        result = await agent.run("work", deps=deps)
    assert json.loads(result.output)["reason"] == "parent_input_timeout"
    assert json.loads(result.output)["completed_work"] == "No completed work was reported."
    assert [item["action"] for item in outer.requests] == ["pending"]
    assert child.requests[-1]["action"] == "expire_input" and child.requests[-1]["after_sequence"] == 6


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("reason", "as_array"),
    [
        ("parent_input_timeout", False),
        ("parent_input_unavailable", True),
        ("parent_input_unconfirmed", False),
        (None, False),
    ],
)
# spec: agent-v2-conversation-runtime/recognize-an-incomplete-answer-without-interpreting-business-output
async def test_runner_marks_only_unanswered_child_tool_output(monkeypatch, reason, as_array):
    gateway = Gateway(
        answer=False,
        expiry_answer=reason is None,
        unavailable=reason == "parent_input_unavailable",
        question_error=reason == "parent_input_unconfirmed",
        output_format="json_array" if as_array else None,
    )
    summary = {
        "completed_work": "Checked inventory",
        "missing_input": "Which batch?",
        "artifacts": _ARTIFACTS,
        "reason": reason or "parent_input_timeout",
    }

    async def stream(messages, info):
        if gateway.question is None:
            args = {
                "question": summary["missing_input"],
                "completed_work": summary["completed_work"],
                "artifacts": _ARTIFACTS,
                "timeout_seconds": 0,
            }
            yield {0: DeltaToolCall(name="request_parent_input", tool_call_id="batch", json_args=json.dumps(args))}
        else:
            # The Parent answered in time. Identically shaped business JSON is still ordinary output.
            assert reason is None
            assert _tool_results(messages)[-1]["kind"] == "ready"
            yield json.dumps(summary)

    layer = RunLayerSpec(name="agent_call_child", config={"call_id": gateway.call_id, "dispatch_token": gateway.token})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        services = Services(http, http, inner_api_url="http://trusted-api/", inner_api_key=_SECRET)
        runner, sink = run_runner(request(layer), services, monkeypatch, stream, run_id=gateway.run_id)
        await runner.run()
    wire = RUN_EVENT_ADAPTER.dump_json(sink.events[gateway.run_id][-1])
    event = RUN_EVENT_ADAPTER.validate_json(wire)
    assert isinstance(event, RunSucceededEvent)
    assert json.loads(event.data.output) == ([summary] if as_array else summary)
    assert event.data.agent_call_input_gap_reason == reason
    assert ("agent_call_input_gap_reason" in json.loads(wire)["data"]) == (reason is not None)
    assert "agent_call_input_gap_reason" not in event.data.session_snapshot.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize("stopped", [False, True])
# spec: agent-v2-conversation-runtime/recognize-an-incomplete-answer-without-interpreting-business-output
async def test_continuation_keeps_the_original_question_with_a_fresh_mailbox(monkeypatch, stopped):
    async def ask(messages, info):
        yield {
            0: DeltaToolCall(
                name="request_parent_input",
                tool_call_id="batch",
                json_args=json.dumps(
                    {"question": "Which batch?", "completed_work": "Two batches", "timeout_seconds": 0}
                ),
            )
        }

    async def resume(messages, info):
        assert messages[0].parts[0].content == "Find PO-2048"
        [question] = messages[1].tool_calls
        assert question.args_as_dict()["question"] == "Which batch?"
        assert question.args_as_dict()["completed_work"] == "Two batches"
        response = messages[-1].parts[0]
        assert isinstance(response, ToolReturnPart) and response.tool_call_id == question.tool_call_id
        if not stopped:
            assert response.content["output"]["reason"] == "parent_input_timeout"
        assert messages[-1].parts[-1].content == "Use batch A"
        assert _TOKEN not in repr(messages)
        yield "PO-2048, batch A"

    async def run(gateway, stream, prompt, snapshot=None):
        layer = RunLayerSpec(
            name="agent_call_child", config={"call_id": gateway.call_id, "dispatch_token": gateway.token}
        )
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            services = Services(http, http, inner_api_url="http://trusted-api/", inner_api_key=_SECRET)
            runner, sink = run_runner(
                request(layer, snapshot=snapshot, user=prompt), services, monkeypatch, stream, run_id=gateway.run_id
            )
            if gateway.close_on_question_read:
                with pytest.raises(RunScopeClosed):
                    await runner.run()
            else:
                await runner.run()
            return runner.terminal_session_snapshot, sink.events[gateway.run_id][-1]

    first = Gateway(answer=False, close_on_question_read=stopped)
    snapshot, original = await run(first, ask, "Find PO-2048")
    if not stopped:
        assert original.data.agent_call_input_gap_reason == "parent_input_timeout"
    assert snapshot is not None and _TOKEN not in snapshot.model_dump_json()
    second = Gateway(call_id=str(uuid4()), token=str(uuid4()), run_id=uuid4().hex)
    _, terminal = await run(second, resume, "Use batch A", snapshot)
    assert terminal.data.output == "PO-2048, batch A"
    assert "agent_call_input_gap_reason" not in terminal.data.model_dump()
    assert second.requests[0]["after_sequence"] == 0


@pytest.mark.parametrize("when", ["before_request", "while_waiting"])
def test_closed_call_cancels_without_another_model_request(when):
    async def exercise():
        gateway = Gateway(closed=when == "before_request", close_on_question_read=when == "while_waiting")
        turns = 0

        async def model(messages, info):
            nonlocal turns
            turns += 1
            return ModelResponse(
                parts=[ToolCallPart("request_parent_input", {"question": "Continue?"}, tool_call_id="q")]
            )

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            with pytest.raises(asyncio.CancelledError, match="child is closed"):
                await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]).run(
                    "work", deps=_deps(http)
                )
        assert turns == (0 if when == "before_request" else 1)

    asyncio.run(exercise())


@pytest.mark.parametrize("eventually_assigned", [True, False])
def test_startup_pending_waits_briefly_and_fails_closed_when_assignment_is_unconfirmed(
    monkeypatch, eventually_assigned
):
    monkeypatch.setattr(agent_call_child, "_BINDING_SECONDS", 0.03)
    monkeypatch.setattr(agent_call_child, "_POLL_SECONDS", 0.001)

    async def exercise():
        gateway, turns = Gateway(pending=2 if eventually_assigned else 1000), 0

        async def model(messages, info):
            nonlocal turns
            turns += 1
            return ModelResponse(parts=[TextPart("assigned")])

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            run = Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]).run(
                "work", deps=_deps(http)
            )
            if eventually_assigned:
                assert (await run).output == "assigned"
            else:
                with pytest.raises(ChildMailboxError, match="run_unconfirmed"):
                    await run
        assert turns == (1 if eventually_assigned else 0)
        actions = [request["action"] for request in gateway.requests]
        if eventually_assigned:
            assert actions == ["read", "read", "read", "try_finalize"]
        else:
            assert set(actions) == {"read"}
        assert len(gateway.requests) < 100

    asyncio.run(exercise())


@pytest.mark.parametrize("malformed", ["stagnant", "cursor_jump", "out_of_order"])
def test_invalid_page_cannot_advance_cursor_or_reach_model(malformed):
    async def exercise():
        gateway = Gateway(malformed=malformed)

        async def model(messages, info):
            raise AssertionError("An unverified mailbox must not reach the model")

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)
            with pytest.raises(ChildMailboxError, match="protocol_error"):
                await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]).run(
                    "work", deps=deps
                )
            assert State.model_validate(deps.layers["agent_call_child"]["state"]).after_sequence == 0

    asyncio.run(exercise())


def test_uncertain_question_post_is_not_retried_or_exposed_to_model():
    async def exercise():
        gateway, turns = Gateway(question_error=True), 0

        async def model(messages, info):
            nonlocal turns
            turns += 1
            assert turns == 1
            return ModelResponse(parts=[ToolCallPart("request_parent_input", {"question": "SKU?"}, tool_call_id="q")])

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            result = await Agent(
                FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]
            ).run("work", deps=_deps(http))
        assert json.loads(result.output)["reason"] == "parent_input_unconfirmed"
        assert _TOKEN not in repr(result.all_messages()) and _TOKEN not in result.output
        assert sum(request["action"] == "request_input" for request in gateway.requests) == 1

    asyncio.run(exercise())


def test_config_registry_and_snapshot_keep_attempt_secrets_out_of_saved_state_and_errors():
    config = Config(call_id=_CALL, dispatch_token=_TOKEN)
    assert _CALL not in repr(config) and _TOKEN not in repr(config)
    with pytest.raises(ValidationError) as error:
        Config.model_validate({"call_id": _CALL, "dispatch_token": _TOKEN, "url": "https://model.invalid"})
    assert _TOKEN not in str(error.value) and _CALL not in str(error.value)

    async def exercise():
        async with httpx.AsyncClient() as http:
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
                        RunLayerSpec(name="agent_call_child", config=config.model_dump(mode="json")),
                    ]
                ),
            )
            deps = load_modules(request, Services(http, http), _RUN)
            assert isinstance(create_modules(deps)["agent_call_child"], Capability)
            saved = snapshot_modules(deps).model_dump_json()
            assert _TOKEN not in saved and _CALL not in saved

    asyncio.run(exercise())


@pytest.mark.parametrize("response", [httpx.Response(403, json={"code": _TOKEN}), httpx.Response(200, text=_TOKEN)])
def test_peer_error_bodies_are_not_part_of_exposed_errors(response):
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response)) as http:
            capability = Capability("agent_call_child")
            with pytest.raises(ChildMailboxError) as error:
                await capability._post(_deps(http), "read", {"after_sequence": 0}, timeout=1)
            assert _TOKEN not in str(error.value)
            assert _SECRET not in str(error.value)
            assert str(error.value) in {"agent_call_child_denied", "agent_call_child_protocol_error"}

    asyncio.run(exercise())


def test_tool_cannot_override_identity_and_new_run_does_not_restore_previous_call_cursor():
    async def exercise():
        gateway = Gateway()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http, state={"run_id": "previous-run", "after_sequence": 99})
            capability = Capability("agent_call_child")
            model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("done")]))
            ctx = RunContext(deps=deps, model=model, usage=None, prompt="work")
            response = await capability.request_parent_input(ctx, question="SKU?", run_id="forged")
            assert response == {"kind": "rejected", "reason": "invalid_parent_input_arguments"}
            assert gateway.requests == []
            await Agent(model, deps_type=Deps, capabilities=[capability]).run("work", deps=deps)
            assert gateway.requests[0]["after_sequence"] == 0
            assert State.model_validate(deps.layers["agent_call_child"]["state"]).run_id == _RUN

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "arguments",
    [
        {"question": "x" * 2049},
        {"question": "SKU?", "artifacts": [None] * 101},
        {"question": "SKU?", "completed_work": "x" * 4097},
    ],
)
def test_question_limits_reject_before_posting_to_inner_api(arguments):
    async def exercise():
        gateway = Gateway()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
            deps = _deps(http)
            model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("unused")]))
            ctx = RunContext(deps=deps, model=model, usage=None, prompt="work", tool_call_id="bounded-question")

            result = await Capability("agent_call_child").request_parent_input(ctx, **arguments)

            assert result == {"kind": "rejected", "reason": "invalid_parent_input_arguments"}
            assert gateway.requests == []

    asyncio.run(exercise())


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("first", "second", "draft", "expected"),
    [("add 5", "multiply by 2", "7392", "14784"), ("multiply by 2", "add 5", "13114", "13119")],
)
# spec: agent-v2-conversation-runtime/review-supplements-before-finishing-a-child
async def test_unread_input_suppresses_the_draft_and_reviews_in_order(monkeypatch, first, second, draft, expected):
    gateway = Gateway(messages=[{"sequence": 1, "payload": first}])
    turns = []

    async def stream(messages, info):
        seen = [(msg["sequence"], msg["payload"]) for page in _user_mail(messages) for msg in page]
        turns.append(seen)
        if len(turns) == 1:
            yield draft
            # The second write commits after request construction but before End.
            gateway.messages.append({"sequence": 2, "payload": second})
        else:
            assert len(turns) == 2 and draft not in repr(messages)
            yield expected

    layer = RunLayerSpec(name="agent_call_child", config={"call_id": gateway.call_id, "dispatch_token": gateway.token})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        services = Services(http, http, inner_api_url="http://trusted-api/", inner_api_key=_SECRET)
        runner, sink = run_runner(request(layer), services, monkeypatch, stream, run_id=gateway.run_id)
        await runner.run()
    assert turns == [[(1, first)], [(1, first), (2, second)]]
    events = sink.events[gateway.run_id]
    final = events[-1]
    assert isinstance(final, RunSucceededEvent)
    assert final.data.output == expected
    assert final.data.session_snapshot.layers["agent_call_child"]["after_sequence"] == 2
    assert draft not in str(final.data.session_snapshot.layers["history"])
    assert [
        e.agent_message_delta for e in events if isinstance(e, PydanticAIStreamRunEvent) and e.agent_message_delta
    ] == [expected]
    assert [r["after_sequence"] for r in gateway.requests if r["action"] == "try_finalize"] == [1, 2]


@pytest.mark.anyio
async def test_lost_seal_receipt_reuses_the_cursor_without_repeating_a_model_step():
    gateway = Gateway(lose_seal_receipt=True)

    async def model(messages, info):
        return ModelResponse(parts=[TextPart("only answer")])

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.app())) as http:
        result = await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("agent_call_child")]).run(
            "work", deps=_deps(http)
        )
    assert result.usage.requests == 1
    assert [request["action"] for request in gateway.requests] == ["read", "try_finalize", "try_finalize"]
    assert gateway.requests[-2] == gateway.requests[-1]


@pytest.mark.anyio
async def test_nested_child_checks_outgoing_questions_and_incoming_supplements_together():
    gateway = Gateway(run_id=parent._NATIVE_RUN)
    app = gateway.app()
    cursors = []

    @app.post("/inner/api/agent-call/runtime")
    async def delegation(request: Request):
        args = await request.json()
        if args["action"] == "pending":
            return {"results": []}
        assert args["action"] == "try_finalize"
        cursors.append(args["after_sequence"])
        return {"kind": "review" if args["after_sequence"] == 0 else "sealed"}

    async def model(messages, info):
        if not cursors:
            gateway.messages.append({"sequence": 1, "payload": "latest input"})
            return ModelResponse(parts=[TextPart("uncommitted draft")])
        assert "uncommitted draft" not in repr(messages)
        assert _user_mail(messages) == [gateway.messages]
        return ModelResponse(parts=[TextPart("updated")])

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
        deps = parent._deps(http)
        deps.layers.update(_deps(http).layers)
        agent = create_agent(
            FunctionModel(model),
            toolsets=[],
            capabilities=[ParentCapability("agent_call"), Capability("agent_call_child")],
        )
        result = await agent.run("work", deps=deps)
    assert result.output == "updated"
    assert cursors == [0, 1]
    assert all(request["action"] == "read" for request in gateway.requests)
