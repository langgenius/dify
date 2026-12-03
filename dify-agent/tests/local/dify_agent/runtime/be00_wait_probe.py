"""Run an isolated native back end for the BE-00 Console probe.

The ordinary ASGI routes, run scheduler, Redis state, and native runner are
unchanged. The fixture adds test-only tools and a deterministic model to runs
whose persisted Soul opts into one of these cases. Never use this launcher for
a shared or production Agent back end.
"""

import asyncio
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import uvicorn
from dify_agent.runtime.call_delivery import CallDeliveryChannel
from pydantic import BaseModel, ConfigDict
from pydantic_ai import RunContext
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset

from dify_agent.layers.dify_plugin import llm_layer
from dify_agent.protocol.schemas import CreateRunRequest, RunLayerSpec, RunSucceededEvent
from dify_agent.runtime.context import Deps
from dify_agent.runtime.event_sink import InMemoryRunEventSink
from dify_agent.runtime.modules import REGISTRY
from dify_agent.runtime.run_scheduler import RunScheduler
from dify_agent.runtime.runner import AgentRunRunner
from dify_agent.server.app import create_app

_MODULE = "be00_probe"
_CASENAMES = ("normal", "child_wins", "parent_finish", "parent_stop")
_PATH: Path


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class Probe:
    case: str
    parent_id: str
    source: dict[str, Any]
    services: Any
    child_request: CreateRunRequest
    channel: CallDeliveryChannel = field(default_factory=CallDeliveryChannel)
    question_ready: asyncio.Event = field(default_factory=asyncio.Event)
    child_task: asyncio.Task[None] | None = None
    waiter: asyncio.Task[Any] | None = None
    parent_turns: int = 0


_parents: dict[str, Probe] = {}
_children: dict[str, Probe] = {}


def _log(probe: Probe, event: str, **details: Any) -> None:
    with _PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"case": probe.case, "parent_run_id": probe.parent_id, "event": event, **details}) + "\n")


def _call(tool: str, args: dict[str, Any] | None = None):
    return {0: DeltaToolCall(name=tool, json_args=json.dumps(args or {}), tool_call_id=tool)}


def _last_tool_return(messages):
    return next(
        (
            part.content
            for message in reversed(messages)
            if isinstance(message, ModelRequest)
            for part in reversed(message.parts)
            if isinstance(part, ToolReturnPart)
        ),
        None,
    )


async def _parent_model(probe: Probe, messages, _info):
    probe.parent_turns += 1
    answer = _last_tool_return(messages)
    if probe.case == "normal":
        if probe.parent_turns == 1:
            yield _call("probe_wait", {"stage": "material"})
        elif probe.parent_turns == 2:
            assert answer == {
                "kind": "actionable",
                "call_id": "A",
                "question": "Which SKU?",
                "artifacts": ["draft.txt"],
            }
            yield _call("probe_feed", {"value": "SKU-4"})
        elif probe.parent_turns == 3:
            assert answer == {"kind": "accepted"}
            yield _call("probe_wait", {"stage": "terminal"})
        else:
            assert probe.parent_turns == 4
            assert answer == {"kind": "terminal", "output": "processed SKU-4"}
            yield "BE00_NORMAL_PASS"
    elif probe.case == "child_wins":
        if probe.parent_turns == 1:
            yield _call("probe_wait", {"stage": "after_terminal"})
        else:
            assert probe.parent_turns == 2 and answer == {"kind": "terminal", "output": "child finalized"}
            yield "BE00_CHILD_WINS_PASS"
    elif probe.case == "parent_finish":
        if probe.parent_turns == 1:
            yield _call("probe_buffer", {"block": False})
        else:
            assert probe.parent_turns == 2 and answer == {"kind": "buffered"}
            yield "BE00_PARENT_FINISH_PASS"
    elif probe.case == "parent_stop":
        assert probe.parent_turns == 1
        yield _call("probe_buffer", {"block": True})


async def _child_model(probe: Probe, messages, _info):
    answer = _last_tool_return(messages)
    if answer is None:
        yield _call("probe_request_material")
    elif probe.case == "child_wins":
        assert answer == {"kind": "published"}
        yield "child finalized"
    elif probe.case == "normal":
        assert answer == {"kind": "supplied", "value": "SKU-4"}
        yield "processed SKU-4"
    else:
        assert answer == {"kind": "parent_closed"}
        yield "child observed parent closure"


async def _run_child(probe: Probe) -> None:
    child_id = f"{probe.parent_id}-probe-child"
    _children[child_id] = probe
    sink = InMemoryRunEventSink()
    runner = AgentRunRunner(sink=sink, request=probe.child_request, run_id=child_id, services=probe.services)
    try:
        _log(probe, "child_run_started", child_run_id=child_id)
        await runner.run()
        terminal = sink.events[child_id][-1]
        assert isinstance(terminal, RunSucceededEvent)
        await probe.channel.finish_call("A", event_id="A-terminal", status="succeeded", output=terminal.data.output)
        _log(probe, "child_run_terminal", child_run_id=child_id, output=terminal.data.output)
    finally:
        _children.pop(child_id, None)


async def _prepare(probe: Probe) -> None:
    await probe.channel.register_call("A")
    await probe.channel.register_call("B")


async def probe_wait(ctx: RunContext[Deps], stage: str) -> dict[str, Any]:
    """Wait for one test Call and surface its actionable event or its result."""
    probe = _parents[ctx.deps.run_id]
    if stage == "material":
        await _prepare(probe)
        waiter = asyncio.create_task(probe.channel.wait("A"))
        probe.waiter = waiter
        await asyncio.sleep(0)
        await probe.channel.finish_call("B", event_id="B-terminal", status="succeeded", output="unrelated")
        await asyncio.sleep(0)
        assert not waiter.done(), "B must never satisfy wait(A)"
        _log(probe, "b_did_not_satisfy_wait_a")
        probe.child_task = asyncio.create_task(_run_child(probe))
        delivery = await waiter
    elif stage == "after_terminal":
        await _prepare(probe)
        await _run_child(probe)
        delivery = await probe.channel.wait("A")
    else:
        delivery = await probe.channel.wait("A")
    if delivery.kind == "actionable":
        _log(probe, "parent_received_action", call_id="A", event_id=delivery.event.event_id)
        return {
            "kind": "actionable",
            "call_id": "A",
            "question": delivery.event.question,
            "artifacts": list(delivery.event.artifacts),
        }
    assert delivery.kind == "terminal"
    if stage == "after_terminal":
        assert any(event.event_id == "A-request" for event in await probe.channel.history("A"))
        _log(probe, "child_terminal_preserved_undelivered_action")
    _log(probe, "parent_received_terminal", call_id="A", event_id=delivery.event.event_id)
    return {"kind": "terminal", "output": delivery.event.output}


async def probe_feed(ctx: RunContext[Deps], value: str) -> dict[str, str]:
    """Answer the existing child request through the Call delivery contract."""
    probe = _parents[ctx.deps.run_id]
    result = await probe.channel.feed("A", message_id="parent-reply", request_event_id="A-request", content=value)
    assert result.kind == "accepted"
    _log(probe, "parent_fed_original_call", call_id="A", message_id="parent-reply")
    return {"kind": "accepted"}


async def probe_buffer(ctx: RunContext[Deps], block: bool) -> dict[str, str]:
    """Stage the child's request before the parent wins the close race."""
    probe = _parents[ctx.deps.run_id]
    await _prepare(probe)
    probe.child_task = asyncio.create_task(_run_child(probe))
    await probe.question_ready.wait()
    _log(probe, "question_buffered_before_parent_close")
    if block:
        await asyncio.Event().wait()
    return {"kind": "buffered"}


async def probe_request_material(ctx: RunContext[Deps]) -> dict[str, str]:
    """Make a request mid-run and continue this same native child with the answer."""
    probe = _children[ctx.deps.run_id]
    await probe.channel.publish_action("A", event_id="A-request", question="Which SKU?", artifacts=("draft.txt",))
    _log(probe, "child_published_action", call_id="A", child_run_id=ctx.deps.run_id)
    probe.question_ready.set()
    if probe.case == "child_wins":
        return {"kind": "published"}
    feed = await probe.channel.wait_for_feed("A", request_event_id="A-request")
    if feed.kind == "accepted":
        _log(probe, "child_received_feed", child_run_id=ctx.deps.run_id, message_id=feed.message.message_id)
        return {"kind": "supplied", "value": str(feed.message.content)}
    assert probe.case in ("parent_finish", "parent_stop") and feed.kind == "no_longer_active"
    return {"kind": "parent_closed"}


class Toolset(FunctionToolset[Deps]):
    """Run-scoped tools for an explicitly selected fixture case."""

    def __init__(self, name: str):
        super().__init__(id=name)
        self.add_function(probe_wait)
        self.add_function(probe_feed)
        self.add_function(probe_buffer)
        self.add_function(probe_request_material)


def _register() -> None:
    """Install fixture adapters only in the dedicated acceptance process."""
    module = ModuleType(_MODULE)
    module.Config, module.State, module.Toolset = Config, State, Toolset
    REGISTRY[_MODULE] = module
    original_model = llm_layer.Capability.build_model
    original_factory = RunScheduler._default_runner_factory
    original_run = AgentRunRunner.run

    def build_model(self, deps):
        parent = _parents.get(deps.run_id)
        child = _children.get(deps.run_id)
        if parent is not None:

            async def parent_stream(messages, info):
                async for event in _parent_model(parent, messages, info):
                    yield event

            return FunctionModel(stream_function=parent_stream)
        if child is not None:

            async def child_stream(messages, info):
                async for event in _child_model(child, messages, info):
                    yield event

            return FunctionModel(stream_function=child_stream)
        return original_model(self, deps)

    def build_runner(self, record, request, *, is_cancelled):
        layers = request.composition.layers
        soul = next((layer for layer in layers if layer.name == "agent_soul_prompt"), None)
        marker = soul.config.get("prefix") if soul else None
        case = next((name for name in _CASENAMES if marker == f"BE00_CASE {name}"), None)
        if case is not None:
            context = next(layer for layer in layers if layer.name == "execution_context")
            model = next(layer for layer in layers if layer.name == "llm")
            tool = RunLayerSpec(name=_MODULE)
            child_composition = request.composition.model_copy(
                update={
                    "layers": [
                        context,
                        model,
                        RunLayerSpec(name="prompt", config={"user": "Start the BE-00 child"}),
                        tool,
                    ]
                }
            )
            child_request = CreateRunRequest(composition=child_composition)
            probe = Probe(case, record.run_id, context.config, self.services, child_request)
            _parents[record.run_id] = probe
            _log(
                probe,
                "parent_admitted",
                source={
                    key: context.config.get(key)
                    for key in (
                        "agent_mode",
                        "tenant_id",
                        "user_id",
                        "app_id",
                        "conversation_id",
                        "agent_id",
                        "agent_config_version_id",
                        "workflow_run_id",
                        "node_execution_id",
                    )
                },
            )
            request = request.model_copy(
                update={"composition": request.composition.model_copy(update={"layers": [*layers, tool]})}
            )
        return original_factory(self, record, request, is_cancelled=is_cancelled)

    async def run(self):
        probe = _parents.get(self.run_id)
        try:
            return await original_run(self)
        finally:
            if probe is not None:
                reason = "stopped" if self.is_cancelled() else "finished"
                await probe.channel.close_parent(reason=reason)
                if probe.waiter is not None and not probe.waiter.done():
                    probe.waiter.cancel()
                    await asyncio.gather(probe.waiter, return_exceptions=True)
                if probe.child_task is not None:
                    await probe.child_task
                if probe.case in ("parent_finish", "parent_stop") and probe.question_ready.is_set():
                    delivery = await probe.channel.wait("A")
                    assert delivery.kind == "parent_closed"
                    assert any(event.event_id == "A-request" for event in await probe.channel.history("A"))
                    _log(probe, "closed_parent_preserved_undelivered_action")
                _log(probe, "parent_closed", reason=reason, model_turns=probe.parent_turns)
                _parents.pop(self.run_id, None)

    llm_layer.Capability.build_model = build_model
    RunScheduler._default_runner_factory = build_runner
    AgentRunRunner.run = run


def main() -> None:
    """Serve only after an explicit opt-in in a disposable deployment."""
    global _PATH
    if os.environ.get("BE00_ISOLATED_FIXTURE") != "1":
        raise SystemExit("BE00_ISOLATED_FIXTURE=1 is required")
    _PATH = Path(os.environ["BE00_TRACE_PATH"])
    _register()
    uvicorn.run(
        create_app(),
        host=os.environ.get("BE00_HOST", "127.0.0.1"),
        port=int(os.environ.get("BE00_BACKEND_PORT", "5000")),
    )


if __name__ == "__main__":
    main()
