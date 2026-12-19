import json
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass

import gevent
import pytest

from core.helper.marketplace import MarketplaceSearchItem, MarketplaceSearchPage
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    ToolPromptMessage,
)
from services.entities.model_provider_entities import ProviderWithModelsResponse
from services.workflow_generation import fragment


@dataclass
class ScriptedModel:
    invoke: Callable[..., Iterator[LLMResultChunk]]
    model_name: str = "demo"
    provider: str = "plugin"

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


def generate(instance: ScriptedModel, instruction: str, canvas: str) -> fragment.ResolvedFragmentPlan:
    events = list(fragment.generate_fragment(instance, "tenant", instruction, canvas, is_chatflow=False))
    assert [done for _, done in events] == [False] * (len(events) - 1) + [True]
    return events[-1][0]


# spec: workflow-touch-and-talk/choose-a-workspace-model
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
# spec: workflow-touch-and-talk/choose-a-workspace-model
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


# spec: workflow-touch-and-talk/ask-the-agent-to-repair-a-failed-edit
# spec: workflow-touch-and-talk/append-a-clarification-without-rewriting-the-prefix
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


# spec: workflow-touch-and-talk/resolve-nearby-references
def test_large_canvas_keeps_nearest_candidates_in_first_model_turn() -> None:
    nodes = [{"id": str(i), "distance": i, "outputs": ["long" * 200]} for i in range(7)]
    captured: list[PromptMessage] = []

    def invoke(messages: list[PromptMessage], *_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        captured.extend(messages)
        raise RuntimeError("stop after prompt")

    with pytest.raises(RuntimeError, match="stop after prompt"):
        generate(ScriptedModel(invoke), "edit nearby", json.dumps({"nodes": nodes, "focused_id": "0"}))
    assert isinstance(captured[1].content, str)
    prompt = json.loads(captured[1].content)
    assert prompt["focused_id"] == "0"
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
# spec: workflow-touch-and-talk/reject-invalid-edits
def test_reject_invalid_edits_before_commit(operation: dict[str, object], reason: str) -> None:
    plan = fragment.FragmentPlan.model_validate({"operations": [{"id": "a", **operation}]})
    with pytest.raises(fragment.FragmentError, match=reason):
        fragment._resolve_plan(plan, {})


# spec: workflow-touch-and-talk/reject-invalid-edits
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
        next(fragment.generate_fragment(ScriptedModel(invoke), "tenant", "edit", "{}"))
    assert count == turns


@pytest.mark.parametrize(
    ("names", "reason"),
    [
        (["read_file"], "request limit"),
        (["unknown", "list_files"], "tool limit"),
        (["final_result", "list_files"], "alone"),
    ],
)
# spec: workflow-touch-and-talk/reject-invalid-edits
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
        next(fragment.generate_fragment(ScriptedModel(invoke), "tenant", "edit", "{}"))


# spec: workflow-touch-and-talk/stream-edits-before-completion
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
    stream = fragment.generate_fragment(instance, "tenant", "connect two LLMs", "{}", is_chatflow=False)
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


# spec: workflow-touch-and-talk/stream-edits-before-completion
def test_stream_split_operation_and_discard_on_clarification() -> None:
    turns = iter([True, False])

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        if next(turns):
            yield tool_chunk(("emit_operation", '{"kind":"llm","id":"a","title":"First","prompt":"summ'), finish=False)
            yield tool_chunk(("", 'arize"}'))
        else:
            yield tool_chunk(("final_result", '{"clarification":"Which node?"}'))

    stream = fragment.generate_fragment(ScriptedModel(invoke), "tenant", "connect", "{}")
    first, done = next(stream)
    assert not done
    assert [(op.id, op.title, op.prompt) for op in first.operations] == [("a", "First", "summarize")]
    final, done = next(stream)
    assert done
    assert final.operations == []
    assert final.clarification == "Which node?"


# spec: workflow-touch-and-talk/reject-invalid-edits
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

    stream = fragment.generate_fragment(ScriptedModel(invoke), "tenant", "move and link", "{}")
    preview, done = next(stream)
    assert not done
    assert len(preview.operations) == 1
    with pytest.raises(fragment.FragmentError, match="rejected operation"):
        next(stream)


# spec: workflow-touch-and-talk/stream-edits-before-completion
@pytest.mark.parametrize("size", [48, 49])
def test_operation_limit_across_serial_turns(size: int) -> None:
    ids = iter(range(size))

    def invoke(*_args: object, **_kwargs: object) -> Iterator[LLMResultChunk]:
        index = next(ids, None)
        if index is None:
            yield tool_chunk(("final_result", "{}"))
        else:
            yield tool_chunk(("emit_operation", json.dumps({"kind": "move", "id": str(index)})))

    if size == 48:
        assert len(generate(ScriptedModel(invoke), "move", "{}").operations) == 48
    else:
        with pytest.raises(fragment.FragmentError, match="48 operation limit"):
            generate(ScriptedModel(invoke), "move", "{}")


# spec: workflow-touch-and-talk/repeat-dictation-on-a-changed-canvas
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


# spec: workflow-touch-and-talk/install-a-missing-integration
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


# spec: workflow-touch-and-talk/edit-the-full-node-catalog
@pytest.mark.parametrize("name", [*fragment.get_node_type_classes_mapping(), "agent-v2", "human-input-v2"])
def test_editor_node_schema_is_discoverable(name: str) -> None:
    result = fragment.describe_node_type(name)
    assert result["schema"]
    assert isinstance(result["defaults"], dict)


# spec: workflow-touch-and-talk/ask-the-agent-to-repair-a-failed-edit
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


# spec: workflow-touch-and-talk/edit-a-touched-node-in-place
def test_update_accepts_partial_nested_model_settings() -> None:
    operation = fragment.FragmentOperation(
        kind="update",
        id="target",
        node_type="llm",
        config={"model": {"completion_params": {"temperature": 0.2}}},
    )
    plan = fragment.FragmentPlan(operations=[operation])
    assert fragment._resolve_plan(plan, {}).operations == [operation]


# spec: workflow-touch-and-talk/insert-a-guard-on-an-existing-path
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


# spec: workflow-touch-and-talk/configure-an-explicit-processing-chain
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


# spec: workflow-touch-and-talk/configure-an-explicit-processing-chain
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


# spec: workflow-touch-and-talk/add-a-fragment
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


# spec: workflow-touch-and-talk/reject-invalid-edits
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


# spec: workflow-touch-and-talk/repeat-dictation-on-a-changed-canvas
def test_task_files_are_bounded_and_isolated() -> None:
    first = fragment.TaskFiles('{"nodes":["first"]}')
    second = fragment.TaskFiles('{"nodes":["second"]}')
    assert first.write_file("/scratch/plan", "private") == "Saved"
    assert first.read_file("/scratch/plan") == "private"
    assert second.list_files() == ["/canvas.json", "/dsl.md"]
    assert second.read_file("/scratch/plan") == "File or offset unavailable"
    assert second.read_file("/canvas.json") == '{"nodes":["second"]}'
    for path in ("/canvas.json", "/dsl.md", "/scratch/../canvas.json", "/etc/passwd"):
        assert first.write_file(path, "overwrite") != "Saved"
    assert first.write_file("/scratch/plan", "字" * 6000) == "Scratch limit reached"
    first.clear()
    assert first.list_files() == []


# spec: workflow-touch-and-talk/repeat-dictation-on-a-changed-canvas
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


# spec: workflow-touch-and-talk/repeat-dictation-on-a-changed-canvas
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
    stream = fragment.generate_fragment(instance, "tenant", "move Search here", "{}", is_chatflow=False)
    assert not next(stream)[1]
    stream.close()
    assert closed
    assert files.list_files() == []
