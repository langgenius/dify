import json
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import gevent
import pytest

from core.helper.marketplace import MarketplaceSearchItem, MarketplaceSearchPage
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    ToolPromptMessage,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ParameterRule, ParameterType
from services.entities.model_provider_entities import ProviderWithModelsResponse
from services.workflow_generation import fragment
from tests.helpers.unit.core.model_fixtures import make_model_config


@dataclass
class ScriptedModel:
    invoke: Callable[..., Iterator[LLMResultChunk]]
    model_name: str = "demo"
    provider: str = "plugin"

    def get_model_schema(self) -> AIModelEntity:
        """Advertise the supported effort levels for the scripted provider."""
        schema = make_model_config(provider=self.provider, model=self.model_name, mode="chat").model_schema
        schema.parameter_rules = [
            ParameterRule(
                name="reasoning_effort",
                type=ParameterType.STRING,
                label=I18nObject(en_US="Effort"),
                options=["low", "high"],
                default="high",
            )
        ]
        return schema

    def invoke_llm(self, *args: object, **kwargs: object) -> Generator[LLMResultChunk]:
        yield from self.invoke(*args, **kwargs)


def tool_chunk(*calls: tuple[str, str], finish: bool = True) -> LLMResultChunk:
    tools = [
        AssistantPromptMessage.ToolCall(
            id=f"call-{index}",
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=args),
        )
        for index, (name, args) in enumerate(calls)
    ]
    return LLMResultChunk(
        model="demo",
        delta=LLMResultChunkDelta(
            index=0,
            message=AssistantPromptMessage(content="", tool_calls=tools),
            finish_reason="tool_calls" if finish else None,
        ),
    )


def plans(
    instance: ScriptedModel, instruction: str, canvas: str = "{}"
) -> Generator[tuple[fragment.ResolvedFragmentPlan, bool]]:
    """Consume only graph frames while forwarding cancellation to the underlying stream."""
    with closing(fragment.generate_fragment(instance, "tenant", instruction, canvas)) as stream:
        for frame in stream:
            if isinstance(frame, tuple):
                yield frame


def generate(instance: ScriptedModel, instruction: str, canvas: str) -> fragment.ResolvedFragmentPlan:
    events = list(plans(instance, instruction, canvas))
    assert [done for _, done in events] == [False] * (len(events) - 1) + [True]
    return events[-1][0]


# spec: workflow-point-and-talk/complete-a-simple-chain-in-one-response
# spec: workflow-point-and-talk/inspect-generation-activity
@pytest.mark.parametrize(("effort", "expected"), [("low", "low"), ("high", "high"), ("unsupported", "low")])
def test_stream_native_edits_before_turn_completion(effort: str, expected: str) -> None:
    """A split response yields only a public outline and validated operations, without another invocation."""
    invocations = 0
    resumed = False

    def invoke(
        messages: list[PromptMessage], params: object, tools: list[PromptMessageTool], *_args: object, **_kwargs: object
    ) -> Iterator[LLMResultChunk]:
        nonlocal invocations, resumed
        invocations += 1
        assert params == {"reasoning_effort": expected}
        assert isinstance(messages[0].content, str)
        assert "emit_operation" not in messages[0].content
        tool = next(t for t in tools if t.name == "emit_operation")
        assert tool.parameters["properties"]["parent"]["description"]
        yield tool_chunk(("emit_operation", '{"kind":"llm","id":"'), finish=False)
        yield tool_chunk(("", 'a"}'), finish=False)
        resumed = True
        yield tool_chunk(
            ("", " "),
            ("emit_operation", '{"kind":"end","id":"b"}'),
            ("emit_operation", '{"kind":"link","id":"a","target":"b"}'),
            ("final_result", "{}"),
        )

    frames = (
        item
        for item in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "edit", "{}", reasoning_effort=effort)
        if not isinstance(item, fragment.FragmentProgress)
    )
    assert next(frames) == fragment.FragmentOutline(steps=["llm"])
    first = next(frames)
    assert isinstance(first, tuple)
    assert not first[1]
    assert not resumed
    assert [op.id for op in first[0].operations] == ["a"]
    assert next(frames) == fragment.FragmentOutline(steps=["llm", "end"])
    remaining = [frame for frame in frames if isinstance(frame, tuple)]
    assert [(len(plan.operations), done) for plan, done in remaining] == [(2, False), (3, False), (3, True)]
    assert invocations == 1


# spec: workflow-point-and-talk/complete-a-simple-chain-in-one-response
def test_text_cannot_issue_an_edit_or_outline() -> None:
    """Even a complete legacy text response is inert."""

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        text = 'PLAN llm\nEDIT {"kind":"delete","id":"a"}\nDONE'
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=text), finish_reason="stop"),
        )

    stream = fragment.generate_fragment(ScriptedModel(invoke), "tenant", "move", "{}")
    with pytest.raises(fragment.FragmentError, match="did not call"):
        next(frame for frame in stream if not isinstance(frame, fragment.FragmentProgress))


# spec: workflow-point-and-talk/inspect-generation-activity
def test_stream_reports_only_measured_activity(monkeypatch: pytest.MonkeyPatch) -> None:
    """A provider with intermittent usage reveals only counts and approved tool metadata."""

    class ActivityClock:
        def __init__(self) -> None:
            self.samples = iter([0, 0.5, 1, 1.125, 2, 3])

        def monotonic(self) -> float:
            """Return the next provider or lookup timestamp; fail on unexpected samples."""
            return next(self.samples)

    monkeypatch.setattr(fragment, "time", ActivityClock())
    first = tool_chunk(("read_file", '{"path":"/private"}'))
    first.delta.message.content = "private text"
    last = tool_chunk(("final_result", '{"clarification":"Where?"}'))
    last.delta.usage = LLMUsage.empty_usage().model_copy(update={"completion_tokens": 24})
    turns = iter([first, last])

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield next(turns)

    stream = fragment.generate_fragment(ScriptedModel(invoke), "tenant", "edit", "{}")
    assert [frame.model_dump() for frame in stream if not isinstance(frame, tuple)] == [
        {"event": "generation_progress", "updates": 1, "tokens_per_second": None},
        {"event": "tool_started", "tool": "read_file", "sequence": 1},
        {"event": "tool_finished", "sequence": 1, "elapsed_ms": 125, "success": False},
        {"event": "generation_progress", "updates": 1, "tokens_per_second": 24},
    ]


# spec: workflow-point-and-talk/choose-a-workspace-model
def test_model_selection_uses_only_discovered_workspace_chat_models(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = "vendor/chat/chat"
    selection = {"provider": provider, "name": "workspace-pro", "mode": "chat"}

    def catalogue(*, tenant_id: str, model_type: str) -> list[ProviderWithModelsResponse]:
        assert tenant_id == "tenant"
        assert model_type == "llm"
        return [
            ProviderWithModelsResponse.model_validate(
                {
                    "tenant_id": tenant_id,
                    "provider": provider,
                    "label": {"en_US": "Chat"},
                    "status": "active",
                    "models": [
                        {
                            "model": name,
                            "model_type": model_type,
                            "label": {"en_US": name},
                            "features": ["vision"],
                            "fetch_from": "predefined-model",
                            "status": status,
                            "model_properties": {"mode": mode},
                            "deprecated": deprecated,
                        }
                        for name, status, mode, deprecated in [
                            ("workspace-pro", "active", "chat", False),
                            ("old", "active", "chat", True),
                            ("disabled", "disabled", "chat", False),
                            ("legacy", "active", "completion", False),
                        ]
                    ],
                }
            )
        ]

    monkeypatch.setattr(fragment.ModelProviderService, "get_models_by_model_type", staticmethod(catalogue))
    calls = iter(
        [
            ("list_models", {"query": ""}),
            ("emit_operation", {"kind": "llm", "id": "a", "config": {"model": selection}}),
            ("final_result", {"clarification": ""}),
        ]
    )

    def invoke(
        messages: list[PromptMessage], _parameters: object, tools: list[PromptMessageTool], _stop: object, stream: bool
    ) -> Iterator[LLMResultChunk]:
        assert stream
        name, args = next(calls)
        assert name in {tool.name for tool in tools}
        content = messages[-1].content
        assert isinstance(content, str)
        if name == "list_models":
            assert json.loads(content)["default_model"] == {"provider": "plugin", "name": "demo"}
        elif name == "emit_operation":
            assert json.loads(content)["models"] == [{**selection, "features": ["vision"]}]
        else:
            assert json.loads(content) == {"accepted": 1}
        call = AssistantPromptMessage.ToolCall(
            id=name,
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=json.dumps(args)),
        )
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="", tool_calls=[call]), finish_reason="tool_calls"
            ),
        )

    plan = generate(ScriptedModel(invoke), "use the workspace pro model", "{}")
    assert plan.operations[0].config["model"] == selection
    with pytest.raises(fragment.FragmentError, match="list_models"):
        fragment._resolve_plan(plan, {}, {("other-provider", "workspace-pro")})


@pytest.mark.parametrize("node_type", ["llm", "question-classifier", "parameter-extractor"])
# spec: workflow-point-and-talk/choose-a-workspace-model
def test_reject_unavailable_model_on_native_edits(node_type: str) -> None:
    plan = fragment.FragmentPlan.model_validate(
        {
            "operations": [
                {
                    "kind": "update",
                    "node_type": node_type,
                    "id": "a",
                    "config": {"model": {"provider": "vendor", "name": "retired"}},
                }
            ]
        }
    )
    with pytest.raises(fragment.FragmentError, match="list_models"):
        fragment._resolve_plan(plan, {}, {("vendor", "current")})


# spec: workflow-point-and-talk/repair-a-branch-inside-a-loop
def test_branch_repair_only_accepts_explicit_collection() -> None:
    link = fragment.FragmentOperation(
        kind="link", id="branch", handle="true", parent="loop", target="tool", config={"collect_via": "append"}
    )
    assert fragment._resolve_plan(fragment.FragmentPlan(operations=[link]), {}).operations == [link]
    for change in ({"parent": ""}, {"config": {"collect_via": False}}, {"config": {"collect_via": "a", "x": 1}}):
        with pytest.raises(fragment.FragmentError):
            fragment._resolve_plan(fragment.FragmentPlan(operations=[link.model_copy(update=change)]), {})


# spec: workflow-point-and-talk/ask-the-agent-to-repair-a-failed-edit
# spec: workflow-point-and-talk/append-a-clarification-without-rewriting-the-prefix
def test_clarification_is_scoped_to_the_follow_up_request() -> None:
    prompts: list[list[PromptMessage]] = []
    declarations: list[list[PromptMessageTool]] = []

    def invoke(
        messages: list[PromptMessage],
        _params: object,
        tools: list[PromptMessageTool],
        *_args: object,
        **_kwargs: object,
    ) -> Iterator[LLMResultChunk]:
        prompts.append(messages)
        declarations.append(tools)
        raise RuntimeError("stop after prompt")

    turns = [
        {"instruction": "Move it", "clarification": "Which node?"},
        {"instruction": "Search", "clarification": "Where?"},
    ]
    for index, reply in enumerate(("Move it", "Search", "Here", "Another task")):
        with pytest.raises(RuntimeError, match="stop after prompt"):
            next(
                fragment.generate_fragment(
                    ScriptedModel(invoke), "tenant", reply, "{}", previous_turns=turns[:index] if index < 3 else None
                )
            )
    assert declarations[0] == declarations[1] == declarations[2]
    assert prompts[0] == prompts[1][:-2]
    assert prompts[1] == prompts[2][:-2]
    assert isinstance(prompts[2][-2], AssistantPromptMessage)
    assert prompts[2][-2].content == '{"clarification": "Where?"}'
    assert prompts[2][-1].content == '{"instruction": "Here"}'
    assert len(prompts[3]) == 2
    assert "Search" not in str(prompts[3][1])
    with pytest.raises(RuntimeError, match="stop after prompt"):
        next(
            fragment.generate_fragment(
                ScriptedModel(invoke), "tenant", "Here", "{}", previous_turns=turns, apply_error="Unknown move target"
            )
        )
    assert prompts[4][:-1] == prompts[2]
    assert prompts[4][-1].content == '{"apply_error": "Unknown move target"}'


# spec: workflow-point-and-talk/resolve-nearby-references
@pytest.mark.parametrize("focus", [None, "6"])
def test_large_canvas_keeps_nearest_candidates_in_first_model_turn(focus: str | None) -> None:
    nodes = [{"id": str(i), "distance": i, "outputs": ["long" * 200]} for i in range(7)]
    captured: list[PromptMessage] = []

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        captured.extend(messages)
        raise RuntimeError("stop after prompt")

    with pytest.raises(RuntimeError, match="stop after prompt"):
        generate(ScriptedModel(invoke), "edit nearby", json.dumps({"nodes": nodes, "focused_id": focus}))
    assert isinstance(captured[1].content, str)
    prompt = json.loads(captured[1].content)
    assert prompt.get("focused_id") == focus
    assert prompt["nearby"] == [{"id": str(i), "distance": i} for i in range(5)]


@pytest.mark.parametrize(
    ("operation", "reason"),
    [
        ({"kind": "node", "node_type": "iteration-start"}, "available editor"),
        ({"kind": "node", "node_type": "tool"}, "kind=tool"),
        ({"kind": "llm", "config": {"model": "unknown"}}, "model must be an object"),
        ({"kind": "update", "node_type": "code", "config": {"code": "x" * 24001}}, "too large"),
        ({"kind": "move", "config": {"x": 10}}, "native configuration"),
        ({"kind": "input"}, "start variables"),
        ({"kind": "code", "code": "def main("}, "invalid Python"),
        ({"kind": "code", "code": "pass"}, "requires def main"),
    ],
)
# spec: workflow-point-and-talk/reject-invalid-edits
def test_reject_invalid_edits_before_commit(operation: dict[str, object], reason: str) -> None:
    plan = fragment.FragmentPlan.model_validate({"operations": [{"id": "a", **operation}]})
    with pytest.raises(fragment.FragmentError, match=reason):
        fragment._resolve_plan(plan, {})


# spec: workflow-point-and-talk/reject-invalid-edits
@pytest.mark.parametrize(("finish", "turns"), [(None, 1), ("length", 1), ("stop", 3)])
def test_incomplete_or_text_only_responses_never_commit(finish: str | None, turns: int) -> None:
    count = 0

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal count
        count += 1
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="unfinished"), finish_reason=finish
            ),
        )

    with pytest.raises(fragment.FragmentError, match="stream ended|did not call"):
        next(plans(ScriptedModel(invoke), "edit"))
    assert count == turns


@pytest.mark.parametrize(
    ("names", "reason"),
    [
        (["read_file"], "discovery paused"),
        (["unknown", "list_files"], "discovery paused"),
        (["final_result", "list_files"], "alone"),
    ],
)
# spec: workflow-point-and-talk/reject-invalid-edits
def test_tool_rounds_are_bounded_and_mixed_results_do_not_commit(names: list[str], reason: str) -> None:
    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        calls = [
            AssistantPromptMessage.ToolCall(
                id=name,
                type="function",
                function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments="{}"),
            )
            for name in names
        ]
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="", tool_calls=calls), finish_reason="tool_calls"
            ),
        )

    with pytest.raises(fragment.FragmentError, match=reason):
        next(plans(ScriptedModel(invoke), "edit"))


# spec: workflow-point-and-talk/finish-after-discovery-is-exhausted
@pytest.mark.parametrize("batch_size", [1, 4])
def test_discovery_leaves_room_for_edits_and_final_repair(batch_size: int) -> None:
    """Serial or parallel lookups may run past twelve calls without losing the draft or repair turns."""
    calls = 0
    finishing = 0

    def invoke(
        messages: list[PromptMessage],
        _params: object,
        tools: list[PromptMessageTool],
        *_args: object,
        **_kwargs: object,
    ) -> Iterator[LLMResultChunk]:
        nonlocal calls, finishing
        names = {tool.name for tool in tools}
        if "inspect_node" in names:
            batch = [("inspect_node", json.dumps({"node_id": str(calls + i)})) for i in range(batch_size)]
            calls += batch_size
            yield tool_chunk(*batch)
        elif not finishing:
            assert calls > 12
            assert names == fragment._EDIT_TOOLS | {"final_result"}
            assert "Discovery paused" in str(messages[-1].content)
            finishing += 1
            yield tool_chunk(
                ("emit_operation", '{"kind":"link","id":"missing","target":"reply"}'), ("final_result", "{}")
            )
        else:
            assert "Unknown node or alias" in str(messages[-1].content)
            yield tool_chunk(
                ("emit_operation", '{"kind":"bind_alias","id":"missing","target":"s"}'), ("final_result", "{}")
            )

    result = generate(ScriptedModel(invoke), "connect", '{"nodes":[{"id":"s"},{"id":"reply"}]}')
    assert [op.kind for op in result.operations] == ["link", "bind_alias"]
    assert calls <= fragment._MAX_LOOKUPS


# spec: workflow-point-and-talk/stream-edits-before-completion
def test_stream_batches_before_model_finishes() -> None:
    operations = [{"kind": "llm", "id": "a"}, {"kind": "llm", "id": "b"}, {"kind": "link", "id": "a", "target": "b"}]
    resumed = False

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal resumed
        yield tool_chunk(("emit_operation", json.dumps(operations[0])), finish=False)
        resumed = True
        yield tool_chunk(
            ("", " "),
            ("emit_operation", json.dumps(operations[1])),
            ("emit_operation", json.dumps(operations[2])),
            ("final_result", "{}"),
        )

    instance = ScriptedModel(invoke)
    stream = plans(instance, "connect two LLMs")
    batch, done = next(stream)
    assert not done
    assert not resumed
    assert [op.id for op in batch.operations] == ["a"]
    batch, done = next(stream)
    assert not done
    assert [op.id for op in batch.operations] == ["a", "b"]
    final, done = list(stream)[-1]
    assert done
    assert [op.kind for op in final.operations] == ["llm", "llm", "link"]


# spec: workflow-point-and-talk/stream-edits-before-completion
def test_stream_split_operation_and_discard_on_clarification() -> None:
    turns = iter([True, False])

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        if next(turns):
            yield tool_chunk(("emit_operation", '{"kind":"llm","id":"a","title":"First","prompt":"summ'), finish=False)
            yield tool_chunk(("", 'arize"}'))
        else:
            yield tool_chunk(("final_result", '{"clarification":"Which node?"}'))

    stream = plans(ScriptedModel(invoke), "connect")
    first, done = next(stream)
    assert not done
    assert [(op.id, op.title, op.prompt) for op in first.operations] == [("a", "First", "summarize")]
    final, done = next(stream)
    assert done
    assert final.operations == []
    assert final.clarification == "Which node?"


# spec: workflow-point-and-talk/reject-invalid-edits
def test_rejected_operation_blocks_partial_commit() -> None:
    calls = iter(
        [
            tool_chunk(("emit_operation", '{"kind":"move","id":"a"}'), ("emit_operation", '{"kind":"link"}')),
            tool_chunk(("final_result", "{}")),
            tool_chunk(("final_result", "{}")),
        ]
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield next(calls)

    stream = plans(ScriptedModel(invoke), "move and link")
    preview, done = next(stream)
    assert not done
    assert len(preview.operations) == 1
    with pytest.raises(fragment.FragmentError, match="rejected operation"):
        next(stream)


# spec: workflow-point-and-talk/stream-edits-before-completion
@pytest.mark.parametrize("size", [64, 65])
def test_operation_limit_across_serial_turns(size: int) -> None:
    """Accept 64 serial edits and reject the next one before publishing it."""
    ids = iter(range(size))

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        index = next(ids, None)
        if index is None:
            yield tool_chunk(("final_result", "{}"))
        else:
            yield tool_chunk(("emit_operation", json.dumps({"kind": "move", "id": str(index)})))

    if size == 64:
        assert len(generate(ScriptedModel(invoke), "move", "{}").operations) == 64
    else:
        with pytest.raises(fragment.FragmentError, match="64 operation limit"):
            generate(ScriptedModel(invoke), "move", "{}")


# spec: workflow-point-and-talk/stream-edits-before-completion
def test_full_batch_uses_the_entire_operation_budget() -> None:
    """A full batch fits in one frame and leaves no capacity for an additional edit."""
    batch = {"operations": [{"kind": "move", "id": str(index)} for index in range(64)]}

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(("apply_edits", json.dumps(batch)), ("emit_operation", '{"kind":"move","id":"extra"}'))

    stream = plans(ScriptedModel(invoke), "move")
    assert len(next(stream)[0].operations) == 64
    with pytest.raises(fragment.FragmentError, match="64 operation limit"):
        next(stream)


# spec: workflow-point-and-talk/repeat-dictation-on-a-changed-canvas
def test_interleaved_greenlets_keep_independent_model_streams() -> None:
    started: list[str] = []

    def run(node_id: str) -> str:

        def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
            started.append(node_id)
            gevent.sleep(0)
            yield tool_chunk(("emit_operation", json.dumps({"kind": "move", "id": node_id})), ("final_result", "{}"))

        instance = ScriptedModel(invoke)
        result = generate(instance, "move here", "{}")
        assert len(started) == 2
        return result.operations[0].id

    jobs = [gevent.spawn(run, name) for name in ("one", "two")]
    assert [job.get(timeout=5) for job in jobs] == ["one", "two"]


# spec: workflow-point-and-talk/install-a-missing-integration
def test_install_binds_marketplace_result_from_this_request_only(monkeypatch: pytest.MonkeyPatch) -> None:
    package = "vendor/tavily:1.0.0@digest"
    monkeypatch.setattr(fragment.dify_config, "MARKETPLACE_ENABLED", True)
    searches: list[dict[str, object]] = []

    def search(**kwargs: object) -> MarketplaceSearchPage:
        searches.append(kwargs)
        return MarketplaceSearchPage(
            total=1,
            plugins=[
                MarketplaceSearchItem(
                    latest_version="1.0.0",
                    brief={},
                    category="tool",
                    plugin_id="vendor/tavily",
                    latest_package_identifier=package,
                    label={},
                    install_count=5,
                )
            ],
        )

    monkeypatch.setattr(fragment, "search_plugins", search)
    monkeypatch.setattr(
        fragment,
        "batch_fetch_plugin_by_ids",
        lambda _ids: [
            {
                "plugin_id": "vendor/tavily",
                "latest_package_identifier": package,
                "tool": {
                    "identity": {"name": "tavily"},
                    "tools": [
                        {
                            "identity": {"name": "search"},
                            "parameters": [{"name": "query", "type": "string", "form": "llm"}],
                        }
                    ],
                },
            }
        ],
    )
    monkeypatch.setattr(fragment.PluginService, "list", lambda _tenant: [])
    install = {"kind": "install", "id": "vendor/tavily", "provider": "untrusted"}
    tool = {"kind": "tool", "id": "s", "provider": "vendor/tavily/tavily", "tool": "search"}
    calls = iter(
        [
            ("search_marketplace", {"query": "tavily"}),
            ("emit_operation", tool),
            ("emit_operation", install),
            ("final_result", {"clarification": ""}),
            ("emit_operation", install),
            ("emit_operation", install),
            ("emit_operation", install),
        ]
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        name, args = next(calls)
        call = AssistantPromptMessage.ToolCall(
            id=name,
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=json.dumps(args)),
        )
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="", tool_calls=[call]), finish_reason="tool_calls"
            ),
        )

    instance = ScriptedModel(invoke)
    result = generate(instance, "install tavily and continue", "{}")
    assert searches == [{"query": "tavily", "category": "tool", "page": 1, "page_size": 5}]
    assert [op.kind for op in result.operations] == ["tool"]
    assert result.dependencies[0].identifier == package
    assert result.dependencies[0].tools[0].parameters[0].name == "query"
    invalid = fragment.FragmentPlan.model_validate({"operations": [{**tool, "tool": "unlisted"}]})
    with pytest.raises(fragment.FragmentError, match="marketplace declaration"):
        fragment._resolve_plan(invalid, {"vendor/tavily": result.dependencies[0]})
    with pytest.raises(ValueError, match="unknown installation"):
        generate(instance, "different request", "{}")


# spec: workflow-point-and-talk/edit-the-full-node-catalog
@pytest.mark.parametrize("name", [*fragment.get_node_type_classes_mapping(), "agent-v2", "human-input-v2"])
def test_editor_node_schema_is_discoverable(name: str) -> None:
    result = fragment.describe_node_type(name)
    assert result["schema"]
    assert isinstance(result["defaults"], dict)


# spec: workflow-point-and-talk/ask-the-agent-to-repair-a-failed-edit
def test_config_repair_reports_the_actual_operation_and_only_editable_fields() -> None:
    schema = fragment.describe_node_type("llm")["schema"]
    assert isinstance(schema, dict)
    assert "title" not in schema["properties"]
    assert "type" not in schema["properties"]
    assert "model" in schema["properties"]
    op = fragment.FragmentOperation(kind="update", node_type="llm", id="a", config={"title": "Rename"})
    plan = fragment.FragmentPlan(operations=[op])
    renamed = fragment._resolve_plan(plan, {}).operations[0]
    assert renamed.title == "Rename"
    assert not renamed.config
    op.config = {"wrong_field": "secret value"}
    with pytest.raises(
        fragment.FragmentError, match=r"Operation 3 \(update llm\): unsupported config fields: wrong_field"
    ) as exc:
        fragment._resolve_plan(plan, {}, offset=2)
    assert "secret value" not in str(exc.value)


# spec: workflow-point-and-talk/edit-a-targeted-node-in-place
def test_update_accepts_partial_nested_model_settings() -> None:
    operation = fragment.FragmentOperation(
        kind="update",
        id="target",
        node_type="llm",
        config={"model": {"completion_params": {"temperature": 0.2}}},
    )
    plan = fragment.FragmentPlan(operations=[operation])
    assert fragment._resolve_plan(plan, {}).operations == [operation]


# spec: workflow-point-and-talk/insert-a-guard-on-an-existing-path
def test_validate_native_decision_settings() -> None:
    guard = fragment.FragmentOperation(
        kind="node",
        node_type="question-classifier",
        id="q",
        config={
            "query_variable_selector": ["123", "query"],
            "classes": [{"id": "blocked", "name": "malicious"}, {"id": "allowed", "name": "safe"}],
        },
    )
    plan = fragment.FragmentPlan(operations=[guard])
    assert fragment._resolve_plan(plan, {}).operations == [guard]
    invalid_settings: list[dict[str, object]] = [
        {"classes": "wrong"},
        {"_targetBranches": list[str]()},
        {"type": "code"},
    ]
    for invalid in invalid_settings:
        guard.config = invalid
        with pytest.raises(fragment.FragmentError, match="Operation 1"):
            fragment._resolve_plan(plan, {})


# spec: workflow-point-and-talk/configure-an-explicit-processing-chain
def test_repair_invalid_streamed_call_and_normalize_start_variables() -> None:
    calls = iter(
        [
            {"kind": "input", "id": "123", "fields": [{"name": "query", "type": "paragraph"}]},
            {"kind": "input", "id": "123", "inputs": [{"name": "query", "value": ""}]},
        ]
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        operation = next(calls, None)
        yield tool_chunk(("emit_operation", json.dumps(operation)) if operation else ("final_result", "{}"))

    instance = ScriptedModel(invoke)
    result = generate(instance, "add query", "{}")
    assert result.operations[0].fields == [fragment.FragmentField(name="query", type="string")]
    assert result.operations[0].inputs == []


# spec: workflow-point-and-talk/configure-an-explicit-processing-chain
def test_code_uses_runtime_schema_and_checks_bindings_without_execution() -> None:
    schema = fragment.describe_node_type("code")["schema"]
    assert isinstance(schema, dict)
    assert "outputs" in schema["properties"]
    op = fragment.FragmentOperation(
        kind="code",
        id="rank",
        code="def main(rows):\n    return {'top': rows[:3]}",
        inputs=[fragment.FragmentInput(name="rows", source="search", output="json")],
        fields=[fragment.FragmentField(name="top", type="array[object]")],
    )
    plan = fragment.FragmentPlan(operations=[op])
    assert fragment._resolve_plan(plan, {}).operations == plan.operations
    op.code = "def main(wrong):\n    return {}"
    with pytest.raises(ValueError, match="inputs"):
        fragment._resolve_plan(plan, {})


# spec: workflow-point-and-talk/add-a-fragment
def test_plugin_agent_searches_installed_tools_before_returning_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[tuple[str, bool]] = []

    def catalog(tenant: str, *, complete_plugins: bool) -> list[dict[str, object]]:
        requests.append((tenant, complete_plugins))
        return [
            {
                "provider_name": "vendor/tavily/tavily",
                "provider_type": "builtin",
                "tool_name": "search",
                "tool_label": "Search",
                "description": "Web search",
                "plugin_id": "vendor/tavily",
                "needs_credentials": True,
            }
        ]

    monkeypatch.setattr(fragment, "build_tool_catalogue", catalog)
    operations = [{"kind": "tool", "id": "s", "provider": "vendor/tavily/tavily", "tool": "search"}]

    def invoke(
        messages: list[PromptMessage], _parameters: object, tools: list[PromptMessageTool], _stop: object, stream: bool
    ) -> Iterator[LLMResultChunk]:
        assert stream
        if not requests:
            name, args = "search_tools", {"query": "tavily"}
        else:
            assert "vendor/tavily/tavily" in str(messages)
            yield tool_chunk(("emit_operation", json.dumps(operations[0])), ("final_result", "{}"))
            return
        assert name in {tool.name for tool in tools}
        call = AssistantPromptMessage.ToolCall(
            id=name,
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=json.dumps(args)),
        )
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(content="", tool_calls=[call]),
                finish_reason="tool_calls",
            ),
        )

    instance = ScriptedModel(invoke)
    result = generate(instance, "add Tavily search", "{}")
    assert requests == [("tenant", True)]
    assert result.operations[0].tool == "search"


# spec: workflow-point-and-talk/reject-invalid-edits
def test_empty_tool_search_replays_as_json_text_in_plugin_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fragment, "build_tool_catalogue", lambda *_args, **_kwargs: [])
    calls = iter(
        [
            ("read_file", {"path": "/canvas.json"}),
            ("read_file", {"path": "/dsl.md"}),
            ("search_tools", {"query": "missing"}),
            ("final_result", {"clarification": "Tool not installed"}),
        ]
    )

    def invoke(
        messages: list[PromptMessage], _parameters: object, _tools: object, _stop: object, stream: bool
    ) -> Iterator[LLMResultChunk]:
        assert stream
        name, args = next(calls)
        if name == "final_result":
            assert len(messages) == 8
            assert all(message.content is not None for message in messages)
            reply = messages[7]
            assert isinstance(reply, ToolPromptMessage)
            assert reply.tool_call_id == "call-6"
            assert isinstance(reply.content, str)
            assert json.loads(reply.content) == {"matches": []}
        call = AssistantPromptMessage.ToolCall(
            id=f"call-{len(messages)}",
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=json.dumps(args)),
        )
        yield LLMResultChunk(
            model=instance.model_name,
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="", tool_calls=[call]), finish_reason="tool_calls"
            ),
        )

    instance = ScriptedModel(invoke, model_name="deepseek-v4-flash", provider="langgenius/deepseek/deepseek")
    result = generate(instance, "add missing tool", "{}")
    assert result.operations == []
    assert result.clarification == "Tool not installed"


# spec: workflow-point-and-talk/repeat-dictation-on-a-changed-canvas
def test_task_files_are_bounded_and_isolated() -> None:
    first = fragment.TaskFiles('{"nodes":["first"]}')
    second = fragment.TaskFiles('{"nodes":["second"]}')
    assert first.write_file("/scratch/plan", "private") == "Saved"
    assert first.read_file("/scratch/plan") == "private"
    guides = [path for path in second.list_files() if path.startswith("/workflow/")]
    assert len(guides) == 7
    for guide in guides:
        assert guide in second.read_file("/dsl.md")
        assert second.read_file(guide).startswith("# ")
        assert second.write_file(guide, "overwrite") != "Saved"
    shared_dsl = (
        Path(fragment.__file__).resolve().parents[3] / "skills" / "difyctl" / "references" / "build-workflow" / "dsl.md"
    ).read_text(encoding="utf-8")
    assert second.read_file("/workflow/dsl.md") == shared_dsl
    assert second.read_file("/workflow/../fragment.py") == "File or offset unavailable"
    assert second.read_file("/scratch/plan") == "File or offset unavailable"
    assert second.read_file("/canvas.json") == '{"nodes":["second"]}'
    for path in ("/canvas.json", "/dsl.md", "/scratch/../canvas.json", "/etc/passwd"):
        assert first.write_file(path, "overwrite") != "Saved"
    assert first.write_file("/scratch/plan", "字" * 6000) == "Scratch limit reached"
    first.clear()
    assert first.list_files() == []
    assert first.read_file("/workflow/loop.md") == "File or offset unavailable"


# spec: workflow-point-and-talk/consult-workflow-guides-and-inspect-the-snapshot
def test_canvas_tools_report_only_the_original_snapshot() -> None:
    """Independent lookups may share a turn. Only the selected guide body enters model history."""
    canvas = {
        "nodes": [{"id": "a", "parent": "loop"}, {"id": "b", "references": [["a", "text"]]}],
        "links": [{"source": "a", "target": "b", "handle": "source"}],
        "focused_id": "a",
        "focused_settings": {"desc": "focus only"},
    }

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        if len(messages) == 2:
            history = str(messages)
            assert "prefer an installed tool, then an official or partner marketplace plugin" in history
            assert "Never silently substitute http-request, code or prompt text" in history
            assert "# Loops and collected results" not in history
            assert "# App DSL" not in history
            yield tool_chunk(
                ("inspect_node", '{"node_id":"b"}'),
                ("find_references", '{"node_id":"a","output":"text"}'),
                ("validate_workflow", "{}"),
                ("read_file", '{"path":"/workflow/loop.md"}'),
                ("read_file", '{"path":"/workflow/dsl.md"}'),
            )
        else:
            replies = [
                json.loads(m.content)
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ]
            assert replies[0] == {"node": canvas["nodes"][1], "links": canvas["links"], "more": False}
            assert replies[1]["matches"] == [{"consumer": "b", "selector": ["a", "text"]}]
            assert len(replies[2]["snapshot_issues"]) == 2
            assert "collect_via" in replies[3]
            assert "# App DSL" in replies[4]
            assert "structured_output_enabled" in replies[4]
            assert "# Iteration over an array" not in str(messages)
            yield tool_chunk(("final_result", '{"clarification":"Which output?"}'))

    assert generate(ScriptedModel(invoke), "inspect", json.dumps(canvas)).clarification == "Which output?"


# spec: workflow-point-and-talk/apply-dependent-edits-together
def test_edit_group_streams_once_and_preserves_call_order() -> None:
    """Only complete groups and validated standalone edit calls advance the accepted count."""
    group = {"operations": [{"kind": "unlink", "id": "a", "target": "b"}, {"kind": "link", "id": "a", "target": "c"}]}

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        if len(messages) == 2:
            yield tool_chunk(("apply_edits", json.dumps(group)[:-2]), finish=False)
            yield tool_chunk(
                ("", "]}"),
                ("move_to_container", '{"id":"b","parent":"loop"}'),
                ("replace_variable_reference", '{"id":"c","old":["b","text"],"new":["a","text"]}'),
            )
        else:
            assert [
                json.loads(m.content)["accepted"]
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ] == [2, 3, 4]
            yield tool_chunk(("final_result", "{}"))

    frames = list(plans(ScriptedModel(invoke), "change path"))
    assert [(len(plan.operations), done) for plan, done in frames] == [(2, False), (3, False), (4, False), (4, True)]
    assert frames[-1][0].operations[-1].config == {"old": ["b", "text"], "new": ["a", "text"]}


@pytest.mark.parametrize("large", [False, True], ids=["inline", "task-file"])
# spec: workflow-point-and-talk/keep-platform-managed-secrets-outside-model-context
def test_private_secrets_stay_out_of_every_model_turn(large: bool) -> None:
    """Exercise real lookups and repair with secret values present only in the private draft."""
    trigger_secret = "CANARY_TRIGGER_SECRET"
    http_secret = "CANARY_HTTP_AUTH"
    tool_secret = "CANARY_TOOL_SECRET"
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {
                    "id": "trigger",
                    "data": {
                        "type": "trigger-plugin",
                        "parameters_schema": [{"name": "token", "type": "secret-input"}],
                        "event_configurations": {"token": trigger_secret},
                    },
                },
                {
                    "id": "http",
                    "data": {
                        "type": "http-request",
                        "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": http_secret}},
                        "headers": "X-Key: {{#env.SERVICE_KEY#}}",
                    },
                    "outputs": ["body"],
                },
                {
                    "id": "search",
                    "data": {
                        "type": "tool",
                        "paramSchemas": [{"name": "key", "type": "secret-input"}],
                        "tool_configurations": {"key": {"type": "constant", "value": tool_secret}},
                        "tool_parameters": {"query": {"type": "mixed", "value": "{{#http.body#}}"}},
                    },
                },
                {"id": "end", "data": {"type": "end", "outputs": [{"value_selector": ["search", "text"]}]}},
            ],
            "links": [
                {"source": "trigger", "target": "http"},
                {"source": "http", "target": "search"},
                {"source": "search", "target": "end"},
            ],
        }
    )
    canvas = json.dumps(
        {
            "focused_id": "http",
            "focused_settings": {"method": "get", "desc": "Public description" * (240 if large else 1)},
            "nodes": [{"id": "http", "type": "http-request", "title": "Fetch", "distance": 0}],
        }
    )
    turns = 0

    def invoke(
        messages: list[PromptMessage],
        _params: object,
        tools: list[PromptMessageTool],
        *_args: object,
        **_kwargs: object,
    ) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        # History is mutable. Check the exact request before yielding each response.
        request = "\n".join(item.model_dump_json() for item in [*messages, *tools])
        for secret in (trigger_secret, http_secret, tool_secret):
            assert secret not in request, f"Private value reached model turn {turns}: {secret}"
        feedback = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            assert "Fetch" in request
            assert "Which step?" in request
            assert "Missing connection" in request
            assert ("Public description" in request) == (not large)
            yield tool_chunk(
                ("read_file", '{"path":"/canvas.json"}'),
                ("inspect_node", '{"node_id":"trigger","include_config":true}'),
                ("inspect_node", '{"node_id":"http","include_config":true}'),
                ("inspect_node", '{"node_id":"search","include_config":true}'),
                ("find_references", '{"node_id":"http"}'),
                ("validate_workflow", "{}"),
            )
        elif turns == 2:
            assert feedback[0] == canvas
            assert [result["node"]["id"] for result in feedback[1:4]] == ["trigger", "http", "search"]
            assert ["env", "SERVICE_KEY"] in feedback[2]["node"]["references"]
            assert feedback[4]["matches"][0]["consumer"] == "search"
            assert feedback[5]["issues"] == []
            # Break a binding so the next turn receives a real private-draft diagnostic.
            yield tool_chunk(
                ("emit_operation", '{"kind":"unlink","id":"http","target":"search"}'), ("final_result", "{}")
            )
        else:
            assert "cannot read http.body" in feedback[-1]["error"]
            yield tool_chunk(
                ("emit_operation", '{"kind":"link","id":"http","target":"search"}'),
                ("emit_operation", '{"kind":"move","id":"http"}'),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke),
            "tenant",
            "Fetch",
            canvas,
            draft=draft,
            previous_turns=[{"instruction": "Move it", "clarification": "Which step?"}],
            apply_error="Missing connection",
        )
        if isinstance(event, tuple)
    ]
    assert turns == 3
    assert frames[-1][1]
    changes = [plan.changes for plan, _ in frames if plan.changes]
    assert [placement.id for delta in changes for placement in delta.placements] == ["http"]
    assert all(not delta.nodes and not delta.removed for delta in changes)


# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_private_draft_repair_and_live_inspection() -> None:
    """Inspect applied changes, reject an incomplete finish, and publish only the missing link on repair."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": []}},
                {"id": "answer", "data": {"type": "answer", "answer": "private-literal"}},
            ],
            "links": [],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        assert "private-literal" not in str(messages)
        feedback = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            yield tool_chunk(
                (
                    "apply_edits",
                    json.dumps(
                        {
                            "operations": [
                                {"kind": "llm", "id": "translate", "prompt": "Translate {{#sys.query#}}"},
                                {"kind": "link", "id": "s", "target": "translate"},
                                {
                                    "kind": "update",
                                    "node_type": "answer",
                                    "id": "answer",
                                    "config": {"answer": "{{#translate.text#}}"},
                                },
                            ]
                        }
                    ),
                )
            )
        elif turns == 2:
            assert feedback[-1] == {"accepted": 3}
            yield tool_chunk(
                ("inspect_node", '{"node_id":"translate"}'),
                ("find_references", '{"node_id":"translate"}'),
                ("validate_workflow", "{}"),
            )
        elif turns == 3:
            assert feedback[-3]["node"]["type"] == "llm"
            assert feedback[-3]["links"][0]["source"] == "s"
            assert feedback[-2]["matches"][0]["consumer"] == "answer"
            assert "cannot read" in str(feedback[-1]["issues"])
            yield tool_chunk(("final_result", "{}"))
        else:
            assert "cannot read" in feedback[-1]["error"]
            yield tool_chunk(
                ("emit_operation", '{"kind":"link","id":"translate","target":"answer"}'), ("final_result", "{}")
            )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke), "tenant", "translate", "{}", draft=draft, is_chatflow=True
        )
        if isinstance(event, tuple)
    ]
    assert turns == 4
    assert [done for _, done in frames] == [False, False, True]
    first, repair, final = [frame.changes for frame, _ in frames]
    assert first
    assert repair
    assert final
    assert first.links[0].target == repair.links[0].source
    assert not repair.nodes
    assert not final.links
    assert not final.nodes
    assert draft.nodes[1].data["answer"] == "private-literal"


# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_draft_atomicity_and_structural_checks() -> None:
    """Failed groups leave no aliases; temporary cycles and missing selectors can be fixed in place."""
    draft = fragment.DraftGraph.model_validate(
        {"nodes": [{"id": "s", "data": {"type": "start", "variables": []}}], "links": []}
    )
    editor = fragment.DraftEditor(
        draft,
        model={"name": "demo", "provider": "plugin", "mode": "chat", "completion_params": {}},
        chat=True,
        available=[],
        defaults=lambda _: {},
        tool=lambda _: {},
        schema=lambda kind: fragment._authoring_model(kind)[1],
    )
    op = fragment.FragmentOperation
    with pytest.raises(fragment.EditError, match="protected"):
        editor.apply([op(kind="llm", id="a"), op(kind="delete", id="s")])
    assert "error" in editor.inspect("a")
    editor.apply(
        [
            op(kind="llm", id="a", prompt="Plan"),
            op(kind="link", id="s", target="a"),
            op(kind="answer", id="b", inputs=[fragment.FragmentInput(name="reply", source="a")]),
            op(kind="link", id="a", target="b"),
            op(kind="link", id="b", target="a"),
        ]
    )
    assert "Cycle" in str(editor.issues())
    editor.apply([op(kind="unlink", id="b", target="a")])
    assert not editor.issues()
    editor.changes(final=False)
    editor.apply([op(kind="delete", id="a")])
    assert "reads missing" in str(editor.issues())
    assert not editor.changes(final=False).removed
    editor.apply(
        [
            op(kind="link", id="s", target="b"),
            op(kind="update", node_type="answer", id="b", config={"answer": "{{#sys.query#}}"}),
        ]
    )
    assert not editor.issues()
    assert editor.changes(final=True).removed == [editor.resolve("a")]


# spec: workflow-point-and-talk/update-loop-state-and-evaluate-exit-conditions
def test_loop_assignments_and_exit_conditions_use_distinct_scopes() -> None:
    """Allow local writes and exit reads while rejecting premature reads and invalid destinations."""
    draft = fragment.DraftGraph.model_validate(
        {"nodes": [{"id": "s", "data": {"type": "start", "variables": []}}], "links": []}
    )
    editor = fragment.DraftEditor(
        draft,
        model={"name": "demo", "provider": "plugin", "mode": "chat", "completion_params": {}},
        chat=True,
        available=[],
        defaults=lambda _: {},
        tool=lambda _: {},
        schema=lambda kind: fragment._authoring_model(kind)[1],
    )
    op = fragment.FragmentOperation
    count = {"label": "count", "var_type": "number", "value_type": "constant", "value": 0}
    copy_count = {"label": "initial", "var_type": "number", "value_type": "variable", "value": ["loop", "count"]}
    answer = {"label": "answer", "var_type": "string", "value_type": "constant", "value": ""}
    condition = {
        "id": "stop",
        "variable_selector": ["loop", "count"],
        "varType": "number",
        "comparison_operator": "≥",
        "value": "3",
    }
    increment = {"variable_selector": ["loop", "count"], "input_type": "constant", "operation": "+=", "value": 1}
    write = {
        "variable_selector": ["loop", "answer"],
        "input_type": "variable",
        "operation": "overwrite",
        "value": ["plan", "text"],
    }
    operations = [
        op(
            kind="node",
            node_type="loop",
            id="loop",
            config={
                "loop_variables": [count, copy_count, answer],
                "break_conditions": [
                    condition,
                    {
                        "id": "ready",
                        "variable_selector": ["plan", "text"],
                        "varType": "string",
                        "comparison_operator": "is",
                        "value": "done",
                    },
                ],
            },
        ),
        op(kind="llm", id="plan", parent="loop", prompt="Plan"),
        op(kind="node", node_type="assigner", id="assign", parent="loop", config={"items": [increment, write]}),
        op(kind="link", id="s", target="loop"),
        op(kind="link", id="loop.start", target="plan"),
        op(kind="link", id="plan", target="assign"),
    ]
    resolved = fragment._resolve_plan(fragment.FragmentPlan(operations=operations), {})
    editor.apply(resolved.operations)
    assert not editor.issues()
    assert editor.nodes[editor.resolve("assign")].data["items"][1]["operation"] == "over-write"
    assert editor.find("loop", "count")["matches"]
    editor.apply(
        [op(kind="update", node_type="loop", id="loop", config={"loop_variables": [copy_count, count, answer]})]
    )
    assert "cannot read" in str(editor.issues())
    editor.apply(
        [
            op(
                kind="update",
                node_type="loop",
                id="loop",
                config={
                    "loop_variables": [count, copy_count, answer],
                    "break_conditions": [{**condition, "variable_selector": ["loop", "unknown"]}],
                },
            )
        ]
    )
    assert "unknown output" in str(editor.issues())
    editor.apply(
        [
            op(
                kind="update",
                node_type="assigner",
                id="assign",
                config={
                    "items": [
                        {**increment, "variable_selector": ["plan", "text"]},
                        {**write, "operation": "over-write", "value": ["missing", "text"]},
                    ]
                },
            )
        ]
    )
    assert "assignment target" in str(editor.issues())
    assert "reads missing" in str(editor.issues())


# spec: workflow-point-and-talk/search-with-a-structured-planning-result
def test_draft_loop_search_uses_declared_field(monkeypatch: pytest.MonkeyPatch) -> None:
    """A discovered search tool reads the planner field through a real loop entry, without executing it."""
    monkeypatch.setattr(
        fragment,
        "build_tool_catalogue",
        lambda *_args, **_kwargs: [
            {
                "provider_name": "vendor/search",
                "provider_type": "builtin",
                "plugin_id": "vendor/search",
                "tool_name": "search",
                "tool_label": "Search",
                "parameters": [
                    {"name": "query", "type": "string", "form": "llm", "required": True},
                ],
            }
        ],
    )
    draft = fragment.DraftGraph.model_validate(
        {"nodes": [{"id": "s", "data": {"type": "start", "variables": []}}], "links": []}
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            (
                "apply_edits",
                json.dumps(
                    {
                        "operations": [
                            {"kind": "node", "node_type": "loop", "id": "research_loop", "config": {"loop_count": 3}},
                            {
                                "kind": "llm",
                                "id": "plan",
                                "parent": "research_loop",
                                "prompt": "Plan {{#sys.query#}}",
                                "fields": [{"name": "query", "type": "string"}],
                            },
                            {
                                "kind": "tool",
                                "id": "search",
                                "parent": "research_loop",
                                "provider": "vendor/search",
                                "tool": "search",
                                "inputs": [{"name": "query", "source": "plan", "output": "structured_output.query"}],
                            },
                            {"kind": "link", "id": "s", "target": "research_loop"},
                            {"kind": "link", "id": "research_loop", "handle": "start", "target": "plan"},
                            {"kind": "link", "id": "plan", "target": "search"},
                        ]
                    }
                ),
            ),
            ("final_result", "{}"),
        )

    stream = fragment.generate_fragment(
        ScriptedModel(invoke), "tenant", "plan and search", "{}", draft=draft, is_chatflow=True
    )
    frames = [event for event in stream if isinstance(event, tuple)]
    assert frames[-1][1]
    changes = frames[0][0].changes
    assert changes
    nodes = {node.kind: node for node in changes.nodes}
    assert changes.links[1].source == nodes["loop-start"].id
    assert nodes["tool"].parent == nodes["loop"].id
    assert (
        nodes["tool"].data["tool_parameters"]["query"]["value"]
        == "{{#" + nodes["llm"].id + ".structured_output.query#}}"
    )


# spec: workflow-point-and-talk/resolve-a-missing-link-alias-at-completion
def test_link_can_be_completed_by_late_binding() -> None:
    """Only completion reports a missing alias. Binding it later never duplicates the link."""
    canvas = json.dumps({"nodes": [{"id": "existing"}, {"id": "1797676429369"}]})

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        if len(messages) == 2:
            yield tool_chunk(
                ("emit_operation", '{"kind":"link","id":"l1","target":"1797676429369"}'), ("final_result", "{}")
            )
        else:
            assert "Unknown node or alias: l1" in str(messages[-1].content)
            yield tool_chunk(
                ("emit_operation", '{"kind":"bind_alias","id":"l1","target":"existing"}'), ("final_result", "{}")
            )

    result = generate(ScriptedModel(invoke), "Connect existing to answer", canvas)
    assert [op.kind for op in result.operations] == ["link", "bind_alias"]


# spec: workflow-point-and-talk/remove-a-branch-and-reconnect-its-surviving-path
def test_entry_deletion_requires_container() -> None:
    """A standalone entry deletion cannot finish, while explicit container removal subsumes it."""
    nodes: dict[str, fragment._SnapshotNode] = {"it": {"type": "loop"}, "entry": {"type": "loop-start", "parent": "it"}}
    deletion = fragment.FragmentOperation(kind="delete", id="entry")
    assert "cannot be deleted alone" in fragment._completion_issue(nodes, [], [deletion])
    assert not fragment._completion_issue(nodes, [], [deletion, fragment.FragmentOperation(kind="delete", id="it")])


# spec: workflow-point-and-talk/check-references-at-completion
@pytest.mark.parametrize("finish_early", [True, False])
def test_deletion_streams_across_turns_and_only_completion_reports_missing_bindings(finish_early: bool) -> None:
    """A later turn can complete the path normally or after explicit completion feedback."""
    summary = "9dbff5a1-25bb-4aab-8d49-87fbaf9df402"
    answer = "1797676429369"
    canvas = json.dumps(
        {
            "nodes": [
                {"id": "loop", "outputs": ["reports"]},
                {"id": summary, "outputs": ["text"]},
                {"id": answer, "type": "answer", "references": [[summary, "text"]]},
            ],
            "links": [{"source": "loop", "target": summary}, {"source": summary, "target": answer}],
        }
    )
    deletion = {"kind": "delete", "id": summary}
    link = {"kind": "link", "id": "loop", "target": answer}
    replacement = {
        "kind": "replace_variable_reference",
        "id": answer,
        "config": {"old": [summary, "text"], "new": ["loop", "reports"]},
    }
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        if turns == 1:
            calls = [("emit_operation", '{"kind":"move","id":"loop"}'), ("emit_operation", json.dumps(deletion))]
            if finish_early:
                calls.append(("final_result", "{}"))
            yield tool_chunk(*calls)
        else:
            feedback = [
                json.loads(m.content)
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ]
            assert feedback[:2] == [{"accepted": 1}, {"accepted": 2}]
            if finish_early:
                assert answer in feedback[2]["error"]
                assert summary in feedback[2]["error"]
                assert "reports" in feedback[2]["error"]
            else:
                assert len(feedback) == 2
            yield tool_chunk(("apply_edits", json.dumps({"operations": [link, replacement]})), ("final_result", "{}"))

    frames = list(plans(ScriptedModel(invoke), "Remove summary and reply with the collected reports", canvas))
    assert [(len(plan.operations), done) for plan, done in frames] == [(1, False), (2, False), (4, False), (4, True)]
    assert [op.kind for op in frames[-1][0].operations] == ["move", "delete", "link", "replace_variable_reference"]
    assert turns == 2


# spec: workflow-point-and-talk/check-references-at-completion
@pytest.mark.parametrize("clarify", [True, False])
def test_unresolved_deletion_cannot_finish(clarify: bool) -> None:
    """A streamed deletion can be clarified but cannot finish while a deleted child is still referenced."""
    canvas = json.dumps(
        {"nodes": [{"id": "it"}, {"id": "child", "parent": "it"}, {"id": "answer", "references": [["child", "text"]]}]}
    )
    turns = 0

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        if turns == 1:
            yield tool_chunk(("emit_operation", '{"kind":"delete","id":"it"}'), ("final_result", "{}"))
        elif clarify:
            yield tool_chunk(("final_result", '{"clarification":"Which output should replace the summary?"}'))
        else:
            yield tool_chunk(("final_result", "{}"))

    stream = plans(ScriptedModel(invoke), "delete it", canvas)
    partial, finished = next(stream)
    assert not finished
    assert partial.operations[0].kind == "delete"
    if clarify:
        plan, done = next(stream)
        assert done
        assert plan.clarification
        assert not plan.operations
    else:
        with pytest.raises(fragment.RejectedOperationError, match="Unresolved reference"):
            next(stream)
        assert turns == 3


# spec: workflow-point-and-talk/apply-dependent-edits-together
def test_invalid_group_never_streams_a_prefix() -> None:
    """Reject all members when a later operation fails server validation."""

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            ("apply_edits", '{"operations":[{"kind":"move","id":"a"},{"kind":"move_to_container","id":"b"}]}')
        )

    with pytest.raises(fragment.FragmentError, match="destination parent"):
        next(plans(ScriptedModel(invoke), "group"))


# spec: workflow-point-and-talk/repeat-dictation-on-a-changed-canvas
def test_agent_rounds_share_notes_only_within_one_request() -> None:
    calls = iter(
        [
            ("write_file", {"path": "/scratch/plan", "content": "previous-task-only"}),
            ("read_file", {"path": "/scratch/plan"}),
            ("final_result", {"clarification": "Which node?"}),
            ("read_file", {"path": "/scratch/plan"}),
            ("read_file", {"path": "/canvas.json"}),
            ("final_result", {"clarification": "Which node?"}),
        ]
    )
    history: list[str] = []

    def invoke(
        messages: list[PromptMessage], _parameters: object, tools: list[PromptMessageTool], _stop: object, stream: bool
    ) -> Iterator[LLMResultChunk]:
        name, args = next(calls)
        history.append(str(messages))
        assert stream
        assert name in {tool.name for tool in tools}
        call = AssistantPromptMessage.ToolCall(
            id=str(len(history)),
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=json.dumps(args)),
        )
        yield LLMResultChunk(
            model="demo",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content="", tool_calls=[call]), finish_reason="tool_calls"
            ),
        )

    instance = ScriptedModel(invoke)
    generate(instance, "first-instruction", "{}")
    generate(instance, "second-instruction", '{"nodes":["new-node"]}')
    assert "previous-task-only" in history[2]
    assert "first-instruction" not in history[-1]
    assert "previous-task-only" not in history[-1]
    assert "File or offset unavailable" in history[-1]
    assert "new-node" in history[-1]


# spec: workflow-point-and-talk/repeat-dictation-on-a-changed-canvas
def test_cancelled_run_releases_its_canvas_and_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    files = fragment.TaskFiles('{"nodes":["private"]}')
    files.write_file("/scratch/note", "discard me")
    monkeypatch.setattr(fragment, "TaskFiles", lambda _canvas: files)
    closed = False

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        try:
            call = AssistantPromptMessage.ToolCall(
                id="call",
                type="function",
                function=AssistantPromptMessage.ToolCall.ToolCallFunction(
                    name="emit_operation", arguments='{"kind":"move","id":"a"}'
                ),
            )
            yield LLMResultChunk(
                model="demo",
                delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="", tool_calls=[call])),
            )
        finally:
            nonlocal closed
            closed = True

    instance = ScriptedModel(invoke)
    stream = plans(instance, "move Search here")
    assert not next(stream)[1]
    stream.close()
    assert closed
    assert files.list_files() == []


# spec: workflow-point-and-talk/add-loop-conversation-and-environment-variables
def test_add_variable_tool_streams_variables_and_rejects_secrets() -> None:
    """The add_variable tool adds non-secret env, conversation and loop variables and rejects secret types."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": []}},
                {"id": "ans", "data": {"type": "answer", "answer": "{{#sys.query#}}"}},
            ],
            "links": [{"source": "s", "target": "ans"}],
            "environment_variables": [{"id": "e0", "name": "EXISTING_SECRET", "value_type": "secret"}],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        assert "add_variable" in str(_args[1]) if len(_args) > 1 else True
        feedback = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            yield tool_chunk(
                (
                    "add_variable",
                    json.dumps({"scope": "environment", "name": "BAD_SECRET", "value_type": "secret", "value": "x"}),
                )
            )
        elif turns == 2:
            assert "error" in feedback[-1]
            yield tool_chunk(
                (
                    "add_variable",
                    json.dumps(
                        {"scope": "environment", "name": "BASE_URL", "value_type": "string", "value": "https://a"}
                    ),
                ),
                (
                    "add_variable",
                    json.dumps({"scope": "conversation", "name": "locale", "value_type": "string", "value": "zh"}),
                ),
                (
                    "emit_operation",
                    json.dumps(
                        {
                            "kind": "update",
                            "node_type": "answer",
                            "id": "ans",
                            "config": {"answer": "{{#env.BASE_URL#}} {{#conversation.locale#}}"},
                        }
                    ),
                ),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke),
            "tenant",
            "Add BASE_URL env var and locale conversation var",
            json.dumps({"environment_variables": [{"name": "EXISTING_SECRET", "value_type": "secret"}]}),
            draft=draft,
            is_chatflow=True,
        )
        if isinstance(event, tuple)
    ]
    assert turns == 2
    assert frames[-1][1]
    added_envs = [v for plan, _ in frames if plan.changes for v in plan.changes.environment_variables]
    added_convs = [v for plan, _ in frames if plan.changes for v in plan.changes.conversation_variables]
    assert [(v.name, v.value_type, v.value) for v in added_envs] == [("BASE_URL", "string", "https://a")]
    assert [(v.name, v.value_type, v.value) for v in added_convs] == [("locale", "string", "zh")]


# spec: workflow-point-and-talk/discover-workspace-knowledge-bases-for-retrieval
def test_search_knowledge_bases_and_require_dataset_ids() -> None:
    """Knowledge-base discovery exposes non-sensitive metadata and completion requires dataset_ids."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}},
                {"id": "e", "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["s", "q"]}]}},
            ],
            "links": [{"source": "s", "target": "e"}],
        }
    )

    def kb_search(query: str, page: int) -> dict[str, object]:
        assert query == "policy"
        assert page == 1
        return {
            "knowledge_bases": [{"id": "kb-1", "name": "Policy KB", "document_count": 12, "usable": True}],
            "total": 1,
            "next_page": None,
        }

    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        replies = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            yield tool_chunk(("search_knowledge_bases", '{"query":"policy"}'))
        elif turns == 2:
            assert replies[-1]["knowledge_bases"][0]["id"] == "kb-1"
            yield tool_chunk(
                (
                    "apply_edits",
                    json.dumps(
                        {
                            "operations": [
                                {"kind": "unlink", "id": "s", "target": "e"},
                                {
                                    "kind": "node",
                                    "id": "kb",
                                    "node_type": "knowledge-retrieval",
                                    "config": {
                                        "query_variable_selector": ["s", "q"],
                                        "retrieval_mode": "multiple",
                                        "dataset_ids": [],
                                    },
                                },
                                {"kind": "link", "id": "s", "target": "kb"},
                                {"kind": "link", "id": "kb", "target": "e"},
                            ]
                        }
                    ),
                ),
                ("final_result", "{}"),
            )
        else:
            assert "dataset_ids" in replies[-1]["error"]
            yield tool_chunk(
                (
                    "emit_operation",
                    json.dumps(
                        {
                            "kind": "update",
                            "id": "kb",
                            "node_type": "knowledge-retrieval",
                            "config": {"dataset_ids": ["kb-1"]},
                        }
                    ),
                ),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke),
            "tenant",
            "Add Policy KB retrieval",
            "{}",
            draft=draft,
            knowledge_base_search=kb_search,
        )
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    kb_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.kind == "knowledge-retrieval"]
    assert kb_nodes[-1].data["dataset_ids"] == ["kb-1"]


# spec: workflow-point-and-talk/inspect-redacted-node-configuration-before-editing
def test_inspect_node_include_config_redacts_secrets_and_preserves_editable_fields() -> None:
    """Redacted config inspection returns editable cases while stripping authorization, headers and secret inputs."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "x", "type": "string"}]}},
                {
                    "id": "gate",
                    "data": {
                        "type": "if-else",
                        "title": "Gate",
                        "cases": [{"case_id": "yes", "logical_operator": "and", "conditions": []}],
                    },
                },
                {
                    "id": "http",
                    "data": {
                        "type": "http-request",
                        "title": "ERP",
                        "authorization": {"type": "api-key", "config": {"api_key": "CANARY_SECRET"}},
                        "headers": "Authorization: Bearer CANARY_HEADER",
                        "method": "post",
                    },
                },
                {"id": "e", "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["s", "x"]}]}},
            ],
            "links": [
                {"source": "s", "target": "gate"},
                {"source": "gate", "target": "http", "handle": "yes"},
                {"source": "gate", "target": "e", "handle": "false"},
                {"source": "http", "target": "e"},
            ],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        blob = "\n".join(m.model_dump_json() for m in messages)
        assert "CANARY_SECRET" not in blob
        assert "CANARY_HEADER" not in blob
        if turns == 1:
            yield tool_chunk(
                ("inspect_node", '{"node_id":"gate","include_config":true}'),
                ("inspect_node", '{"node_id":"http","include_config":true}'),
            )
        else:
            replies = [
                json.loads(m.content)
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ]
            assert replies[0]["config"]["cases"][0]["case_id"] == "yes"
            assert replies[1]["config"]["method"] == "post"
            assert "authorization" not in replies[1]["config"]
            assert "headers" not in replies[1]["config"]
            yield tool_chunk(("final_result", '{"clarification":"Config inspected."}'))

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Inspect gate", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]


# spec: workflow-point-and-talk/validate-unconnected-branches-and-duplicate-end-outputs
def test_completion_validates_unconnected_branches_and_duplicate_end_outputs() -> None:
    """Completion catches missing classifier/human-input branch links and duplicate End output names."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}},
                {
                    "id": "e1",
                    "data": {"type": "end", "outputs": [{"variable": "result", "value_selector": ["s", "q"]}]},
                },
            ],
            "links": [{"source": "s", "target": "e1"}],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        replies = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            yield tool_chunk(
                (
                    "apply_edits",
                    json.dumps(
                        {
                            "operations": [
                                {"kind": "unlink", "id": "s", "target": "e1"},
                                {
                                    "kind": "node",
                                    "id": "clf",
                                    "node_type": "question-classifier",
                                    "config": {
                                        "query_variable_selector": ["s", "q"],
                                        "classes": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
                                    },
                                },
                                {
                                    "kind": "node",
                                    "id": "hi",
                                    "node_type": "human-input",
                                    "config": {"user_actions": [{"id": "ok", "title": "OK"}]},
                                },
                                {
                                    "kind": "end",
                                    "id": "e2",
                                    "inputs": [{"name": "result", "source": "s", "output": "q"}],
                                },
                                {"kind": "link", "id": "s", "target": "clf"},
                                {"kind": "link", "id": "clf", "target": "hi", "handle": "a"},
                                {"kind": "link", "id": "hi", "target": "e2", "handle": "ok"},
                            ]
                        }
                    ),
                ),
                ("final_result", "{}"),
            )
        else:
            err = replies[-1]["error"]
            assert "branch 'b' has no outgoing connection" in err
            assert "branch '__timeout' has no outgoing connection" in err
            assert "duplicate End output variable 'result'" in err
            yield tool_chunk(
                ("emit_operation", '{"kind":"link","id":"clf","target":"e1","handle":"b"}'),
                ("emit_operation", '{"kind":"link","id":"hi","target":"e1","handle":"__timeout"}'),
                (
                    "emit_operation",
                    json.dumps(
                        {
                            "kind": "update",
                            "id": "e2",
                            "node_type": "end",
                            "config": {"outputs": [{"variable": "other_result", "value_selector": ["s", "q"]}]},
                        }
                    ),
                ),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Route", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert turns == 2
    assert frames[-1][1]


# spec: workflow-point-and-talk/inspect-available-variables-and-search-distant-nodes
def test_search_nodes_and_list_available_variables_across_scopes() -> None:
    """search_nodes locates distant nodes and list_available_variables reports scoped selectors with types."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}},
                {
                    "id": "audit",
                    "data": {"type": "code", "title": "Audit Logger", "outputs": {"id": {"type": "string"}}},
                },
                {
                    "id": "it",
                    "data": {
                        "type": "iteration",
                        "title": "Map Items",
                        "start_node_id": "it_start",
                        "iterator_selector": ["s", "q"],
                        "output_selector": ["s", "q"],
                    },
                },
                {"id": "it_start", "parent": "it", "data": {"type": "iteration-start", "title": ""}},
                {
                    "id": "e",
                    "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["audit", "id"]}]},
                },
            ],
            "links": [
                {"source": "s", "target": "audit"},
                {"source": "audit", "target": "e"},
                {"source": "s", "target": "it"},
            ],
            "environment_variables": [{"id": "e1", "name": "ENV_TAG", "value_type": "string", "value": "prod"}],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        if turns == 1:
            yield tool_chunk(
                ("search_nodes", '{"query":"Audit","node_type":"code"}'),
                ("list_available_variables", '{"node_id":"e"}'),
                ("list_available_variables", '{"parent":"it"}'),
            )
        else:
            replies = [
                json.loads(m.content)
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ]
            assert [n["id"] for n in replies[0]["nodes"]] == ["audit"]
            e_vars = {(tuple(v["selector"]), v["type"]) for v in replies[1]["variables"]}
            assert (("audit", "id"), "string") in e_vars
            assert (("env", "ENV_TAG"), "string") in e_vars
            it_vars = {(tuple(v["selector"]), v["type"]) for v in replies[2]["variables"]}
            assert (("it", "item"), "any") in it_vars
            assert (("it", "index"), "number") in it_vars
            yield tool_chunk(("final_result", '{"clarification":"Variables inspected."}'))

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Find audit", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]


# spec: workflow-point-and-talk/bind-typed-tool-parameters-with-credential-awareness
def test_bind_typed_tool_parameters_and_report_credential_requirement(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tool discovery reports credential requirements and binds non-secret typed params while blocking secrets."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "title", "type": "string"}]}},
                {
                    "id": "e",
                    "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["s", "title"]}]},
                },
            ],
            "links": [{"source": "s", "target": "e"}],
        }
    )
    monkeypatch.setattr(
        fragment,
        "build_tool_catalogue",
        lambda *_args, **_kwargs: [
            {
                "provider_name": "vendor/jira/jira",
                "provider_type": "builtin",
                "tool_name": "create_issue",
                "tool_label": "Create Issue",
                "description": "Create Jira issue",
                "plugin_id": "vendor/jira",
                "needs_credentials": True,
                "parameters": [
                    {"name": "summary", "type": "string", "form": "llm", "required": True},
                    {"name": "points", "type": "number", "form": "llm"},
                    {"name": "urgent", "type": "boolean", "form": "llm"},
                    {"name": "priority", "type": "select", "form": "form", "default": "Medium"},
                    {"name": "token", "type": "secret-input", "form": "form"},
                ],
            }
        ],
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        replies = [
            json.loads(m.content) for m in messages if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
        ]
        if turns == 1:
            yield tool_chunk(("search_tools", '{"query":"jira"}'))
        else:
            assert "Credentials: required" in replies[0]["matches"][0]
            yield tool_chunk(
                (
                    "apply_edits",
                    json.dumps(
                        {
                            "operations": [
                                {"kind": "unlink", "id": "s", "target": "e"},
                                {
                                    "kind": "tool",
                                    "id": "jira",
                                    "provider": "vendor/jira/jira",
                                    "tool": "create_issue",
                                    "inputs": [
                                        {"name": "summary", "source": "s", "output": "title"},
                                        {"name": "points", "value": "5"},
                                        {"name": "urgent", "value": "true"},
                                        {"name": "priority", "value": "High"},
                                    ],
                                },
                                {"kind": "link", "id": "s", "target": "jira"},
                                {"kind": "link", "id": "jira", "target": "e"},
                            ]
                        }
                    ),
                ),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Add Jira", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    tool_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.kind == "tool"]
    assert tool_nodes[-1].data["tool_parameters"]["points"] == {"type": "constant", "value": 5}
    assert tool_nodes[-1].data["tool_parameters"]["urgent"] == {"type": "constant", "value": True}
    assert tool_nodes[-1].data["tool_configurations"]["priority"] == {"type": "constant", "value": "High"}


# spec: workflow-point-and-talk/reject-invalid-edits
def test_empty_final_result_prompts_repair_instead_of_empty_plan() -> None:
    """Calling final_result({}) with zero edits triggers an in-turn repair instead of returning an empty plan."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}},
                {"id": "e", "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["s", "q"]}]}},
            ],
            "links": [{"source": "s", "target": "e"}],
        }
    )
    turns = 0

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        nonlocal turns
        turns += 1
        if turns == 1:
            yield tool_chunk(("final_result", "{}"))
        else:
            replies = [
                json.loads(m.content)
                for m in messages
                if isinstance(m, ToolPromptMessage) and isinstance(m.content, str)
            ]
            assert "No edits were emitted yet" in replies[-1]["error"]
            yield tool_chunk(
                (
                    "emit_operation",
                    json.dumps(
                        {
                            "kind": "input",
                            "id": "s",
                            "fields": [
                                {"name": "amount_usd", "type": "number"},
                                {"name": "urgent", "type": "boolean"},
                            ],
                        }
                    ),
                ),
                ("final_result", "{}"),
            )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke), "tenant", "Add amount_usd and urgent to Start", "{}", draft=draft
        )
        if isinstance(event, tuple)
    ]
    assert turns == 2
    assert frames[-1][1]
    start_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.id == "s"]
    var_types = {v["variable"]: v["type"] for v in start_nodes[-1].data["variables"]}
    assert var_types["amount_usd"] == "number"
    assert var_types["urgent"] == "checkbox"


# spec: workflow-point-and-talk/bind-variables-inside-a-prompt
def test_structured_output_selector_shorthand_and_end_token_are_normalized() -> None:
    """Short LLM structured field selectors and {{#node.field#}} End values normalize cleanly."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [{"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}}],
            "links": [],
        }
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            (
                "apply_edits",
                json.dumps(
                    {
                        "operations": [
                            {
                                "kind": "llm",
                                "id": "screen",
                                "prompt": "Check {{q}}",
                                "inputs": [{"name": "q", "source": "s", "output": "q"}],
                                "fields": [{"name": "risk_level", "type": "string"}],
                            },
                            {
                                "kind": "end",
                                "id": "done",
                                "inputs": [{"name": "risk", "value": "{{#screen.risk_level#}}"}],
                            },
                            {"kind": "link", "id": "s", "target": "screen"},
                            {"kind": "link", "id": "screen", "target": "done"},
                        ]
                    }
                ),
            ),
            ("final_result", "{}"),
        )

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Screen risk", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    end_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.kind == "end"]
    selector = end_nodes[-1].data["outputs"][0]["value_selector"]
    assert selector[1:] == ["structured_output", "risk_level"]


# spec: workflow-point-and-talk/bind-variables-inside-a-prompt
def test_builtin_node_primary_output_normalizes_text_to_output() -> None:
    """Default text output on template-transform normalizes to output instead of creating Invalid variable."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [{"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}}],
            "links": [],
        }
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            (
                "apply_edits",
                json.dumps(
                    {
                        "operations": [
                            {
                                "kind": "node",
                                "id": "tpl",
                                "node_type": "template-transform",
                                "config": {
                                    "variables": [{"variable": "q", "value_selector": ["s", "q"]}],
                                    "template": "Report: {{ q }}",
                                },
                            },
                            {
                                "kind": "end",
                                "id": "done",
                                "inputs": [{"name": "report", "source": "tpl", "output": "text"}],
                            },
                            {"kind": "link", "id": "s", "target": "tpl"},
                            {"kind": "link", "id": "tpl", "target": "done"},
                        ]
                    }
                ),
            ),
            ("final_result", "{}"),
        )

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "Format report", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    end_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.kind == "end"]
    assert end_nodes[-1].data["outputs"][0]["value_selector"][1:] == ["output"]


# spec: workflow-point-and-talk/edit-a-targeted-node-in-place
def test_update_llm_syncs_structured_output_enabled_for_console_ui() -> None:
    """Updating an LLM with structured_output_enabled or schema syncs structured_output_enabled=True for Console UI."""
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "variables": [{"variable": "q", "type": "string"}]}},
                {
                    "id": "screen",
                    "data": {
                        "type": "llm",
                        "title": "Screen",
                        "model": {"provider": "plugin", "name": "demo", "mode": "chat", "completion_params": {}},
                        "prompt_template": [{"role": "user", "text": "{{#s.q#}}"}],
                        "context": {"enabled": False, "variable_selector": []},
                    },
                },
                {
                    "id": "e",
                    "data": {"type": "end", "outputs": [{"variable": "out", "value_selector": ["screen", "text"]}]},
                },
            ],
            "links": [{"source": "s", "target": "screen"}, {"source": "screen", "target": "e"}],
        }
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            (
                "apply_edits",
                json.dumps(
                    {
                        "operations": [
                            {
                                "kind": "update",
                                "id": "screen",
                                "node_type": "llm",
                                "config": {
                                    "structured_output_enabled": True,
                                    "structured_output": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {"risk_level": {"type": "string"}},
                                            "required": ["risk_level"],
                                        }
                                    },
                                },
                            },
                            {
                                "kind": "update",
                                "id": "e",
                                "node_type": "end",
                                "config": {
                                    "outputs": [{"variable": "risk", "value_selector": ["screen", "risk_level"]}]
                                },
                            },
                        ]
                    }
                ),
            ),
            ("final_result", "{}"),
        )

    frames = [
        event
        for event in fragment.generate_fragment(
            ScriptedModel(invoke), "tenant", "Enable structured output risk_level", "{}", draft=draft
        )
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    llm_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.id == "screen"]
    end_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.id == "e"]
    assert llm_nodes[-1].data["structured_output_enabled"] is True
    assert llm_nodes[-1].data["structured_output_switch_on"] is True
    assert end_nodes[-1].data["outputs"][0]["value_selector"] == ["screen", "structured_output", "risk_level"]


def test_update_infers_missing_node_type_and_normalizes_input_alias() -> None:
    draft = fragment.DraftGraph.model_validate(
        {
            "nodes": [
                {
                    "id": "s",
                    "data": {
                        "type": "start",
                        "title": "Start",
                        "variables": [{"variable": "q", "label": "q", "type": "text-input", "required": True}],
                    },
                },
                {
                    "id": "e",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "out", "value_selector": ["s", "q"]}],
                    },
                },
            ],
            "links": [{"source": "s", "target": "e", "handle": "source"}],
        }
    )

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        yield tool_chunk(
            (
                "apply_edits",
                json.dumps(
                    {
                        "operations": [
                            {"kind": "delete", "id": "e"},
                            {"kind": "update", "id": "s", "config": {"variables": []}},
                        ]
                    }
                ),
            ),
            ("final_result", "{}"),
        )

    frames = [
        event
        for event in fragment.generate_fragment(ScriptedModel(invoke), "tenant", "清空画布", "{}", draft=draft)
        if isinstance(event, tuple)
    ]
    assert frames[-1][1]
    start_nodes = [n for plan, _ in frames if plan.changes for n in plan.changes.nodes if n.id == "s"]
    assert start_nodes[-1].data["variables"] == []

    # update with node_type="input" normalizes to "start"
    resolved = fragment._resolve_plan(
        fragment.FragmentPlan(
            operations=[
                fragment.FragmentOperation(kind="update", id="s", node_type="input", config={"variables": []}),
            ]
        ),
        {},
    )
    assert resolved.operations[0].node_type == "start"

    # invalid / missing node_type produces an actionable diagnostic
    with pytest.raises(fragment.FragmentError, match="missing node_type for node"):
        fragment._resolve_plan(
            fragment.FragmentPlan(operations=[fragment.FragmentOperation(kind="node", id="n1")]),
            {},
        )
    with pytest.raises(fragment.FragmentError, match='unsupported node_type "custom-note"'):
        fragment._resolve_plan(
            fragment.FragmentPlan(
                operations=[fragment.FragmentOperation(kind="node", id="n1", node_type="custom-note")]
            ),
            {},
        )
