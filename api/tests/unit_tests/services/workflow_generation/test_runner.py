"""
Unit tests for ``WorkflowGenerator``.

The runner is pure domain logic — we mock the injected ``model_instance`` and
assert that the postprocessor produces a structurally valid graph for both
Workflow and Advanced-Chat modes, plus that obvious failure paths surface a
readable error envelope.
"""

import json
import re
import threading
import time
from copy import deepcopy
from decimal import Decimal
from itertools import pairwise, permutations, starmap
from typing import Any, ClassVar, cast, override
from unittest.mock import MagicMock, patch

import pytest
from jinja2 import Template

from core.workflow.generator.tool_catalogue import ToolCatalogueEntry
from core.workflow.generator.types import (
    GraphDict,
    WorkflowGenerateResultDict,
    WorkflowGenerationMode,
    WorkflowGenerationModeRequest,
)
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.llm.reasoning import split_reasoning
from services.workflow_generation.runner import (
    WorkflowGenerator,
    _clamp_for_planner,
    _find_planned_tool_entry,
    _parse_node_outputs,
    _stage_error_to_envelope_code,
    _StageJSONError,
    _StageSchemaError,
)
from tests.helpers.unit.config_override import apply_config_overrides


def _llm_result(text: str) -> MagicMock:
    """Build a stand-in for ``LLMResult`` that the runner only reads as text."""
    result = MagicMock()
    result.message.get_text_content.return_value = text
    return result


def _node(node_id: str, node_type: str, **data: object) -> dict[str, Any]:
    return {"id": node_id, "type": "custom", "position": {"x": 0, "y": 0}, "data": {"type": node_type, **data}}


def _prompt_node(node_id: str, text: str, **data: object) -> dict[str, Any]:
    return _node(node_id, "llm", title="LLM", prompt_template=[{"role": "user", "text": text}], **data)


def _prompt_text(node: dict[str, Any]) -> str:
    return node["data"]["prompt_template"][0]["text"]


def _draft_graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> GraphDict:
    """Partial draft graph that keeps the given node objects."""
    graph: Any = {"nodes": nodes, "edges": edges}
    return graph


def _data(graph: GraphDict, node_id: str) -> dict[str, Any]:
    return next(node["data"] for node in graph["nodes"] if node["id"] == node_id)


def _summary_nodes(*start_variables: dict[str, Any]) -> list[dict[str, Any]]:
    """start -> llm -> end, where the llm prompt reads the start input ``url``."""
    return [
        _node("node1", "start", title="Start", variables=list(start_variables)),
        _prompt_node("node2", "Summarize {{#node1.url#}}"),
        _node("node3", "end", title="End", outputs=[{"variable": "summary", "value_selector": ["node2", "text"]}]),
    ]


def _url_variable() -> dict[str, Any]:
    return {
        "variable": "url",
        "label": "URL",
        "type": "text-input",
        "required": True,
        "max_length": 256,
        "options": [],
    }


def _plan(nodes: list[dict[str, Any]], edges: list[dict[str, Any]] | None = None, **fields: object) -> dict[str, Any]:
    """Planner answer for ``nodes``; without ``edges`` the top-level nodes form a chain."""
    if edges is None:
        ids = [node["id"] for node in nodes if "parentId" not in node]
        edges = [{"source": source, "target": target} for source, target in pairwise(ids)]
    edge_keys = ("source", "target", "source_handle", "sourceHandle")
    return {
        "title": "x",
        "description": "x",
        "nodes": [
            {
                "id": node["id"],
                "label": node["data"]["title"],
                "node_type": node["data"]["type"],
                "purpose": node.get("purpose", "x"),
                **({"parent": node["parentId"]} if "parentId" in node else {}),
                **({"action": node["action"]} if "action" in node else {}),
            }
            for node in nodes
        ],
        "edges": [{key: edge[key] for key in edge_keys if key in edge} for edge in edges],
        **fields,
    }


def _graph_model(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]] | None = None,
    *,
    barrier_parties: int = 0,
    **plan_fields: object,
) -> "_ParallelBuilderModel":
    """Model that plans ``nodes`` and answers each builder call with that node's data."""
    configs = {node["id"]: node["data"] for node in nodes}
    return _ParallelBuilderModel(_plan(nodes, edges, **plan_fields), configs, barrier_parties=barrier_parties)


def _generate(
    model: object,
    *,
    mode: WorkflowGenerationModeRequest = "workflow",
    instruction: str = "x",
    tool_catalogue_text: str = "",
    tool_catalogue_entries: list[ToolCatalogueEntry] | None = None,
    installed_tools: set[tuple[str, str]] | None = None,
    current_graph: dict[str, Any] | None = None,
) -> WorkflowGenerateResultDict:
    return WorkflowGenerator.generate_workflow_graph(
        model_instance=model,
        model_parameters={},
        provider="openai",
        model_name="gpt-4o",
        model_mode="chat",
        mode=mode,
        instruction=instruction,
        tool_catalogue_text=tool_catalogue_text,
        tool_catalogue_entries=tool_catalogue_entries,
        installed_tools=installed_tools,
        current_graph=current_graph,
    )


def _stream(model: object, *, mode: WorkflowGenerationModeRequest = "workflow") -> list[tuple[str, dict[str, Any]]]:
    return list(
        WorkflowGenerator.generate_workflow_graph_stream(
            model_instance=model,
            model_parameters={},
            provider="openai",
            model_name="gpt-4o",
            model_mode="chat",
            mode=mode,
            instruction="x",
        )
    )


def _reconcile(nodes: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    """Repair references in place and return the code and node of every error that is left."""
    WorkflowGenerator._reconcile_variable_references(nodes=nodes, mode="workflow")
    errors = WorkflowGenerator._collect_unresolved_refs(nodes=nodes, mode="workflow")
    return [(error["code"], error.get("node_id")) for error in errors]


def _tool_entry(provider: str, tool: str, *, label: str = "", description: str = "") -> ToolCatalogueEntry:
    return ToolCatalogueEntry(
        provider_name=provider,
        provider_type="builtin",
        plugin_id="",
        tool_name=tool,
        tool_label=label,
        description=description,
        needs_credentials=False,
    )


class TestDynamicToolRouting:
    @staticmethod
    def _resolve(
        model: object,
        entries: list[ToolCatalogueEntry],
        *,
        instruction: str = "Use an external capability",
        ideal_output: str = "",
        model_parameters: dict[str, Any] | None = None,
        current_graph: dict[str, Any] | None = None,
    ) -> str:
        return WorkflowGenerator._resolve_prompt_tool_catalogue(
            model_instance=model,
            model_parameters=model_parameters or {},
            instruction=instruction,
            ideal_output=ideal_output,
            tool_catalogue_text="",
            tool_catalogue_entries=entries,
            current_graph=current_graph,
        )

    def test_small_catalogue_is_injected_without_router_call(self):
        model = MagicMock()
        entries = [_tool_entry("provider", f"tool_{index:02d}") for index in range(24)]

        text = self._resolve(model, entries, model_parameters={"temperature": 0.8})

        assert len(text.splitlines()) == 24
        model.invoke_llm.assert_not_called()

    def test_large_catalogue_routes_chinese_instruction_to_relevant_english_tool(self):
        model = MagicMock()
        model.invoke_llm.return_value = _llm_result(
            json.dumps(
                {
                    "needs_tools": True,
                    "queries": [
                        {
                            "capability": "web search",
                            "keywords": ["internet", "current", "results"],
                        }
                    ],
                }
            )
        )
        entries = [
            *[
                _tool_entry(f"provider_{index}", "records", description="Manage stored records.")
                for index in range(499)
            ],
            _tool_entry(
                "langgenius/google/google",
                "search",
                label="Google Search",
                description="Search the current web and return internet results.",
            ),
        ]

        text = self._resolve(
            model,
            entries,
            instruction="搜索今天的人工智能新闻",
            ideal_output="包含来源链接",
            model_parameters={"temperature": 0.9, "max_tokens": 4096},
        )

        assert "langgenius/google/google/search" in text
        assert "provider_0/records" not in text
        call_kwargs = model.invoke_llm.call_args.kwargs
        assert call_kwargs["model_parameters"] == {"temperature": 0.1, "max_tokens": 256}
        assert "搜索今天的人工智能新闻" in str(call_kwargs["prompt_messages"][1].content)

    def test_router_needs_no_tools_but_keeps_existing_refine_tool(self):
        model = MagicMock()
        model.invoke_llm.return_value = _llm_result(json.dumps({"needs_tools": False, "queries": []}))
        entries = [
            *[_tool_entry(f"provider_{index}", "generic") for index in range(30)],
            _tool_entry("langgenius/time/time", "current_time", label="Current Time"),
        ]
        current_graph = {
            "nodes": [
                {
                    "id": "time-node",
                    "data": {
                        "type": "tool",
                        "provider_id": "langgenius/time/time",
                        "tool_name": "current_time",
                    },
                }
            ]
        }

        text = self._resolve(model, entries, instruction="Only rename the app", current_graph=current_graph)

        assert text.count("\n") == 0
        assert "langgenius/time/time/current_time" in text

    @pytest.mark.parametrize(
        "router_response",
        [
            "not a json object",
            '{"needs_tools": "yes", "queries": []}',
            '{"needs_tools": true, "queries": "not-an-array"}',
            '{"needs_tools": true, "queries": [null]}',
            '{"needs_tools": true, "queries": [{"capability": ["not", "a", "string"]}]}',
        ],
    )
    def test_invalid_router_response_falls_back_to_legacy_80_tool_prompt(self, router_response: str):
        model = MagicMock()
        model.invoke_llm.return_value = _llm_result(router_response)
        entries = [_tool_entry("provider", f"tool_{index:03d}") for index in range(100)]

        text = self._resolve(model, entries)

        assert len(text.splitlines()) == 80
        assert model.invoke_llm.call_count == 1

    def test_router_json_parser_exception_falls_back_to_legacy_prompt(self):
        model = MagicMock()
        model.invoke_llm.return_value = _llm_result("invalid")
        entries = [_tool_entry("provider", f"tool_{index:03d}") for index in range(100)]

        with patch("services.workflow_generator_response.json_repair.loads", side_effect=ValueError("bad JSON")):
            text = self._resolve(model, entries)

        assert len(text.splitlines()) == 80
        assert model.invoke_llm.call_count == 1

    def test_unmatched_router_query_logs_capped_omitted_tool_preview(self, caplog: pytest.LogCaptureFixture):
        model = MagicMock()
        model.invoke_llm.return_value = _llm_result(
            json.dumps(
                {
                    "needs_tools": True,
                    "queries": [{"capability": "quantum melody", "keywords": ["qubits", "music"]}],
                }
            )
        )
        entries = [_tool_entry("provider", f"tool_{index:03d}", description="Manage records.") for index in range(101)]

        text = self._resolve(model, entries, instruction="Create something external")

        assert len(text.splitlines()) == 80
        assert "reason=unmatched_query" in caplog.text
        assert "candidates=80" in caplog.text
        assert "omitted=21" in caplog.text
        assert "overflow=0" in caplog.text
        assert "omitted_tools=provider/tool_080" in caplog.text
        assert "provider/tool_099,...(+1)" in caplog.text

    def test_router_exception_logs_pinned_fallback_tool(self, caplog: pytest.LogCaptureFixture):
        model = MagicMock()
        model.invoke_llm.side_effect = RuntimeError("router unavailable")
        entries = [_tool_entry("provider", f"tool_{index:03d}") for index in range(100)]

        text = self._resolve(model, entries, instruction="Use provider/tool_099 exactly.")

        assert len(text.splitlines()) == 80
        assert model.invoke_llm.call_count == 1
        assert "reason=RuntimeError" in caplog.text
        assert "candidates=80" in caplog.text
        assert "omitted=20" in caplog.text
        assert "pinned=1" in caplog.text
        assert "overflow=0" in caplog.text

    def test_router_failure_does_not_surface_as_model_error(self):
        class _UnroutableModel(_ParallelBuilderModel):
            @override
            def invoke_llm(self, *, prompt_messages, model_parameters, stream):
                if "route workflow requirements" in str(prompt_messages[0].content).lower():
                    return _llm_result("not a json object")
                return super().invoke_llm(
                    prompt_messages=prompt_messages, model_parameters=model_parameters, stream=stream
                )

        nodes = _summary_nodes(_url_variable())
        model = _UnroutableModel(_plan(nodes), {node["id"]: node["data"] for node in nodes}, barrier_parties=0)
        entries = [_tool_entry("provider", f"tool_{index:03d}") for index in range(100)]

        result = _generate(
            model,
            instruction="Summarize text",
            tool_catalogue_entries=entries,
            installed_tools={(entry["provider_name"], entry["tool_name"]) for entry in entries},
        )

        assert result["errors"] == []
        assert result["error"] == ""
        assert [node["id"] for node in result["graph"]["nodes"]] == ["node1", "node2", "node3"]
        planner_prompt = "\n".join(str(message.content) for message in model.planner_prompt_messages)
        assert "provider/tool_079" in planner_prompt
        assert "provider/tool_080" not in planner_prompt


class _ParallelBuilderModel:
    """Thread-safe fake that blocks the first ``barrier_parties`` node builders together."""

    def __init__(
        self,
        planner: dict[str, Any],
        configs: dict[str, dict[str, Any]],
        *,
        barrier_parties: int | None = None,
        responses_by_node: dict[str, list[str]] | None = None,
    ) -> None:
        self._planner = planner
        self._configs = configs
        self._responses_by_node = responses_by_node or {}
        self.messages_by_node: dict[str, list[list[Any]]] = {}
        self._barrier_parties = barrier_parties if barrier_parties is not None else (2 if len(configs) >= 2 else 0)
        self._barrier = threading.Barrier(self._barrier_parties) if self._barrier_parties >= 2 else None
        self._lock = threading.Lock()
        self._builder_calls = 0
        self._calls_by_node: dict[str, int] = {}
        self._active_builders = 0
        self.max_active_builders = 0
        self.planner_calls = 0
        self.planner_prompt_messages: list[Any] = []

    @property
    def builder_calls(self) -> int:
        return self._builder_calls

    def calls_for(self, node_id: str) -> int:
        return self._calls_by_node.get(node_id, 0)

    def invoke_llm(self, *, prompt_messages, model_parameters, stream):
        system_prompt = str(prompt_messages[0].content)
        if "workflow planner" in system_prompt.lower():
            with self._lock:
                self.planner_calls += 1
                self.planner_prompt_messages = list(prompt_messages)
            return _llm_result(json.dumps(self._planner))

        user_prompt = "\n".join(str(message.content) for message in prompt_messages)
        node_id = next(node_id for node_id in self._configs if f"id={node_id}, type=" in user_prompt)
        with self._lock:
            call_index = self._builder_calls
            self._builder_calls += 1
            self._calls_by_node[node_id] = self._calls_by_node.get(node_id, 0) + 1
            node_call_index = self._calls_by_node[node_id] - 1
            self.messages_by_node.setdefault(node_id, []).append(list(prompt_messages))
            self._active_builders += 1
            self.max_active_builders = max(self.max_active_builders, self._active_builders)
        try:
            if self._barrier is not None and call_index < self._barrier_parties:
                self._barrier.wait(timeout=2)
            if node_id in self._responses_by_node:
                responses = self._responses_by_node[node_id]
                return _llm_result(responses[min(node_call_index, len(responses) - 1)])
            return _llm_result(json.dumps({"config": self._configs[node_id]}))
        finally:
            with self._lock:
                self._active_builders -= 1


class TestParallelNodeBuilder:
    def test_builder_concurrency_caps_at_configured_workers(self, monkeypatch):
        apply_config_overrides(monkeypatch, WORKFLOW_GENERATOR_NODE_BUILDER_MAX_WORKERS=2)
        model = _graph_model(_summary_nodes(_url_variable()), barrier_parties=2)

        result = _generate(model, instruction="Summarize a URL")

        assert result["error"] == ""
        assert model.builder_calls == 3
        assert model.max_active_builders == 2
        assert [node["data"]["type"] for node in result["graph"]["nodes"]] == ["start", "llm", "end"]
        assert [edge["source"] for edge in result["graph"]["edges"]] == ["node1", "node2"]

    @pytest.mark.parametrize("error_type", [RuntimeError, ValueError])
    def test_failed_builder_cancels_queued_builders(self, error_type: type[Exception], monkeypatch):
        # One worker: node1's builder fails immediately, node2's blocks the
        # worker briefly, node3 sits in the queue. The failure must cancel
        # node3 before the worker frees up — no LLM call for it at all.
        apply_config_overrides(monkeypatch, WORKFLOW_GENERATOR_NODE_BUILDER_MAX_WORKERS=1)
        planner = _plan(_summary_nodes())
        builder_calls: list[str] = []

        class _FailFastModel:
            def invoke_llm(self, *, prompt_messages, model_parameters, stream):
                if "workflow planner" in str(prompt_messages[0].content).lower():
                    return _llm_result(json.dumps(planner))
                user_prompt = "\n".join(str(message.content) for message in prompt_messages)
                node_id = next(n for n in ("node1", "node2", "node3") if f"id={n}, type=" in user_prompt)
                builder_calls.append(node_id)
                if node_id == "node1":
                    raise error_type("permanent provider failure")
                time.sleep(0.3)
                return _llm_result(json.dumps({"config": {}}))

        result = _generate(_FailFastModel())

        assert result["errors"][0]["code"] == "MODEL_ERROR"
        assert "permanent provider failure" in result["error"]
        assert "node3" not in builder_calls

    @pytest.mark.parametrize("needs_correction", [False, True])
    def test_refine_reuses_keep_nodes_and_only_builds_updated_nodes(self, needs_correction):
        outputs = [{"variable": "summary", "value_selector": ["llm_existing", "text"]}]
        start = _node("start_existing", "start", title="Start", variables=[_url_variable()])
        llm = _prompt_node("llm_existing", "Summarize {{#start_existing.url#}}")
        end = _node("end_existing", "end", title="End", outputs=outputs)
        updated_llm = _prompt_node("llm_existing", "Summarize {{#start_existing.url#}} in one sentence.")
        model = _graph_model(
            [{**start, "action": "keep"}, {**updated_llm, "action": "update"}, {**end, "action": "keep"}]
        )
        if needs_correction:
            model._responses_by_node["llm_existing"] = ["{}", json.dumps({"config": updated_llm["data"]})]
        current_graph = {
            "nodes": [{**start, "position": {"x": 10, "y": 10}}, llm, end],
            "edges": [
                {"source": "start_existing", "target": "llm_existing"},
                {"source": "llm_existing", "target": "end_existing"},
            ],
            "viewport": {"x": 0, "y": 0, "zoom": 0.7},
        }

        result = _generate(model, instruction="Make the summary one sentence", current_graph=current_graph)

        assert result["error"] == ""
        assert [(node["id"], node["data"]["type"]) for node in result["graph"]["nodes"]] == [
            ("start_existing", "start"),
            ("llm_existing", "llm"),
            ("end_existing", "end"),
        ]
        assert _data(result["graph"], "end_existing")["outputs"] == outputs
        assert model.builder_calls == (2 if needs_correction else 1)
        assert model.calls_for("start_existing") == model.calls_for("end_existing") == 0
        assert _data(result["graph"], "start_existing")["variables"][0]["variable"] == "url"
        assert _prompt_text(result["graph"]["nodes"][1]) == "Summarize {{#start_existing.url#}} in one sentence."
        assert current_graph["nodes"][0]["position"] == {"x": 10, "y": 10}

        # Planner: refine framing + compact summary (node ids/types).
        planner_prompt = str(model.planner_prompt_messages[1].content)
        assert "Existing graph to refine" in planner_prompt
        assert "REFINING" in planner_prompt
        assert "type='llm'" in planner_prompt
        assert "start_existing -> llm_existing" in planner_prompt
        # The updated node builder sees its own existing config.
        builder_prompt = str(model.messages_by_node["llm_existing"][0][1].content)
        assert "Existing config to preserve" in builder_prompt
        assert "{{#start_existing.url#}}" in builder_prompt

    def test_create_mode_injects_no_existing_graph_section(self):
        # With no current_graph no stray "refine" framing may leak into a
        # from-scratch generation.
        model = _graph_model(_summary_nodes())

        _generate(model)

        assert "Existing graph to refine" not in str(model.planner_prompt_messages[1].content)
        assert "Existing graph to refine" not in str(model.messages_by_node["node2"][0][1].content)

    def test_human_input_outputs_and_action_handles_follow_main_contract(self):
        model = _graph_model(
            [
                _node("node1", "start", title="Start", variables=[]),
                _node(
                    "node2",
                    "human-input",
                    title="Review",
                    delivery_methods=[{"id": "webapp", "type": "webapp", "enabled": True}],
                    form_content="Approve this request.",
                    inputs=[
                        {
                            "type": "paragraph",
                            "output_variable_name": "comment",
                            "default": {"type": "constant", "selector": [], "value": ""},
                        }
                    ],
                    user_actions=[{"id": "approve", "title": "Approve", "button_style": "primary"}],
                    timeout=3,
                    timeout_unit="day",
                ),
                _node(
                    "node3",
                    "end",
                    title="End",
                    outputs=[{"variable": "comment", "value_selector": ["node2", "comment"]}],
                ),
            ],
            [
                {"source": "node1", "target": "node2"},
                {"source": "node2", "target": "node3", "source_handle": "approve"},
            ],
        )

        result = _generate(model, instruction="Ask for approval")

        assert result["error"] == ""
        review_edge = next(edge for edge in result["graph"]["edges"] if edge["source"] == "node2")
        assert review_edge["sourceHandle"] == "approve"

    def test_planner_schema_retries_once_then_uses_single_builder_contract(self):
        fixture = _graph_model(_summary_nodes())
        plan_without_ids = {"nodes": [{"label": "Start", "node_type": "start"}, {"label": "End", "node_type": "end"}]}
        rejected = iter([_llm_result(json.dumps(plan_without_ids))])
        model = MagicMock()
        model.invoke_llm.side_effect = lambda **kwargs: next(rejected, None) or fixture.invoke_llm(**kwargs)

        result = _generate(model)

        assert result["error"] == ""
        assert [node["id"] for node in result["graph"]["nodes"]] == ["node1", "node2", "node3"]
        # The accepted retry carried the schema hint.
        assert "required topology schema" in str(fixture.planner_prompt_messages[-1].content)


class TestBoundedFragmentRecovery:
    _PLAN: ClassVar[dict[str, Any]] = {
        "title": "Recovery flow",
        "description": "Return a summary.",
        "nodes": [
            {"id": "node1", "label": "Start", "node_type": "start", "purpose": "Start."},
            {"id": "node2", "label": "Summary", "node_type": "llm", "purpose": "Summarize."},
            {"id": "node3", "label": "End", "node_type": "end", "purpose": "Return summary."},
        ],
        "edges": [{"source": "node1", "target": "node2"}, {"source": "node2", "target": "node3"}],
    }
    _CONFIGS: ClassVar[dict[str, dict[str, Any]]] = {
        "node1": {"variables": []},
        "node2": {
            "model": {"provider": "openai", "name": "gpt-4o", "mode": "chat", "completion_params": {}},
            "prompt_template": [{"role": "user", "text": "Return a concise summary."}],
            "context": {"enabled": False, "variable_selector": []},
            "vision": {"enabled": False},
        },
        "node3": {"outputs": [{"variable": "summary", "value_selector": ["node2", "text"]}]},
    }

    @pytest.mark.parametrize("rejected", [{}, {"config": []}, {"config": "private-rejected-value"}, {"config": None}])
    def test_invalid_config_corrects_only_the_rejected_node(self, rejected, caplog):
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        model = _ParallelBuilderModel(
            self._PLAN,
            self._CONFIGS,
            barrier_parties=3,
            responses_by_node={"node2": [json.dumps(rejected), json.dumps({"config": self._CONFIGS["node2"]})]},
        )

        result = _generate(model)

        assert result["errors"] == []
        assert result["error"] == ""
        assert [node["id"] for node in result["graph"]["nodes"]] == ["node1", "node2", "node3"]
        assert len(result["graph"]["edges"]) == 2
        assert model.calls_for("node2") == 2
        assert model.calls_for("node1") == model.calls_for("node3") == 1
        nodes = {node["id"]: node for node in result["graph"]["nodes"]}
        assert nodes["node2"]["data"]["prompt_template"] == [{"role": "user", "text": "Return a concise summary."}]
        assert nodes["node3"]["data"]["outputs"] == [{"variable": "summary", "value_selector": ["node2", "text"]}]
        correction = str(model.messages_by_node["node2"][1][-1].content)
        assert "private-rejected-value" not in correction + caplog.text

    @pytest.mark.parametrize("rejected", [{}, {"config": []}, {"config": "private-rejected-value"}])
    def test_invalid_config_exhaustion_returns_schema_error_and_empty_graph(self, rejected, caplog):
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        model = _ParallelBuilderModel(
            self._PLAN,
            self._CONFIGS,
            barrier_parties=3,
            responses_by_node={"node2": [json.dumps(rejected)]},
        )

        result = _generate(model)

        assert result["graph"]["nodes"] == result["graph"]["edges"] == []
        assert [error["code"] for error in result["errors"]] == ["INVALID_SCHEMA"]
        assert "Builder node2 schema invalid" in result["errors"][0]["detail"]
        assert "'config'" in result["error"]
        assert model.calls_for("node2") == 2
        assert model.calls_for("node1") == model.calls_for("node3") == 1
        assert "private-rejected-value" not in result["error"] + caplog.text

    @pytest.mark.parametrize(
        ("responses", "expected_code"),
        [(["[]", "{}"], "INVALID_SCHEMA"), (["{}", "[]"], "INVALID_JSON"), (["[]", "[]"], "INVALID_JSON")],
    )
    def test_json_and_config_failures_share_two_attempts(self, responses, expected_code):
        model = _ParallelBuilderModel(
            self._PLAN, self._CONFIGS, barrier_parties=3, responses_by_node={"node2": responses}
        )

        result = _generate(model)

        assert result["graph"]["nodes"] == result["graph"]["edges"] == []
        assert [error["code"] for error in result["errors"]] == [expected_code]
        assert model.calls_for("node2") == 2
        assert model.calls_for("node1") == model.calls_for("node3") == 1

    @pytest.mark.parametrize(
        ("stage", "rejected", "shape", "code"),
        [
            ("Planner", "[]", "list", "INVALID_JSON"),
            ("Planner", '"private-rejected-value"', "str", "INVALID_JSON"),
            ("Builder node2", "[]", "list", "INVALID_JSON"),
            ("Builder node2", '"private-rejected-value"', "str", "INVALID_JSON"),
            ("Builder node2", '{"config": []}', "list", "INVALID_SCHEMA"),
            ("Builder node2", "{}", None, "INVALID_SCHEMA"),
        ],
    )
    def test_rejection_feedback_enables_correction_at_the_model_boundary(self, rejected, shape, stage, code, caplog):
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        base = _ParallelBuilderModel(self._PLAN, self._CONFIGS, barrier_parties=0)
        attempts = 0

        class _FeedbackDrivenModel:
            def invoke_llm(self, *, prompt_messages, model_parameters, stream):
                nonlocal attempts
                is_planner = "workflow planner" in str(prompt_messages[0].content).lower()
                prompt = "\n".join(str(message.content) for message in prompt_messages)
                is_target = is_planner if stage == "Planner" else not is_planner and "id=node2, type=" in prompt
                if is_target:
                    attempts += 1
                    if attempts == 1:
                        return _llm_result(rejected)
                    try:
                        feedback = json.loads(str(prompt_messages[-1].content))
                    except ValueError:
                        return _llm_result(rejected)
                    # This model needs the rejected stage and shape to choose
                    # its correction; a generic object instruction cannot do so.
                    if feedback.get("stage") != stage or feedback.get("code") != code:
                        return _llm_result(rejected)
                    detail = feedback.get("detail", "")
                    if shape is not None and not detail.endswith(shape):
                        return _llm_result(rejected)
                    if code == "INVALID_SCHEMA" and "config" not in detail:
                        return _llm_result(rejected)
                    assert "private-rejected-value" not in str(prompt_messages[-1].content)
                return base.invoke_llm(
                    prompt_messages=prompt_messages, model_parameters=model_parameters, stream=stream
                )

        result = _generate(_FeedbackDrivenModel())

        assert result["errors"] == []
        assert len(result["graph"]["nodes"]) == 3
        assert len(result["graph"]["edges"]) == 2
        assert attempts == 2
        assert base.calls_for("node1") == base.calls_for("node3") == 1
        assert "private-rejected-value" not in caplog.text

    @pytest.mark.parametrize("recover", [False, True])
    def test_parser_exception_response_text_is_not_echoed_or_logged(self, recover, caplog):
        from services import workflow_generator_response
        from services.workflow_generation import runner

        caplog.set_level("INFO", logger=runner.__name__)
        responses = ["parser-rejection-trigger"]
        if recover:
            responses.append(json.dumps({"config": self._CONFIGS["node2"]}))
        model = _ParallelBuilderModel(
            self._PLAN, self._CONFIGS, barrier_parties=3, responses_by_node={"node2": responses}
        )
        original_loads = workflow_generator_response.json_repair.loads

        def loads(text):
            if text == "parser-rejection-trigger":
                raise ValueError("private-parser-response-body")
            return original_loads(text)

        with patch.object(workflow_generator_response.json_repair, "loads", side_effect=loads):
            result = _generate(model)

        if recover:
            assert result["errors"] == []
            assert len(result["graph"]["nodes"]) == 3
        else:
            assert [error["code"] for error in result["errors"]] == ["INVALID_JSON"]
            assert result["graph"]["nodes"] == result["graph"]["edges"] == []
        assert model.calls_for("node2") == 2
        correction = str(model.messages_by_node["node2"][1][-1].content)
        assert "private-parser-response-body" not in correction + result["error"] + caplog.text


class _ReasoningEnvelopeModel(_ParallelBuilderModel):
    """Wrap one external model stage in the provider's inline reasoning envelope."""

    def __init__(
        self,
        planner,
        configs,
        *,
        stage,
        answers=None,
        prefix='<think><!--dify-deepseek-reasoning-->{"config": {}}</think>\n',
    ):
        super().__init__(planner, configs, barrier_parties=0)
        self._stage = stage
        self._answers = answers
        self._prefix = prefix

    @override
    def invoke_llm(self, *, prompt_messages, model_parameters, stream):
        result = super().invoke_llm(prompt_messages=prompt_messages, model_parameters=model_parameters, stream=stream)
        is_planner = "workflow planner" in str(prompt_messages[0].content).lower()
        prompt = "\n".join(str(message.content) for message in prompt_messages)
        is_target = is_planner if self._stage == "Planner" else not is_planner and "id=end, type=end" in prompt
        if not is_target:
            return result

        answer = result.message.get_text_content()
        if self._answers is not None:
            attempt = self.planner_calls if is_planner else self.calls_for("end")
            answer = self._answers[min(attempt - 1, len(self._answers) - 1)]
        # Synthetic JSON inside the envelope must never become part of the
        # answer object. This contains no captured provider reasoning.
        return _llm_result(self._prefix + answer)


class TestReasoningEnvelopeParsing:
    _PLAN: ClassVar[dict[str, Any]] = {
        "title": "Team announcement",
        "description": "Return the announcement unchanged.",
        "nodes": [
            {"id": "start", "label": "Start", "node_type": "start", "purpose": "Receive announcement."},
            {"id": "end", "label": "End", "node_type": "end", "purpose": "Return announcement as result."},
        ],
        "edges": [{"source": "start", "target": "end"}],
        "start_inputs": [{"variable": "announcement", "label": "Announcement", "type": "text-input"}],
    }
    _CONFIGS: ClassVar[dict[str, dict[str, Any]]] = {
        "start": {
            "variables": [
                {
                    "variable": "announcement",
                    "label": "Announcement",
                    "type": "text-input",
                    "required": True,
                    "max_length": 4096,
                    "options": [],
                }
            ]
        },
        "end": {"outputs": [{"variable": "result", "value_selector": ["start", "announcement"]}]},
    }

    @staticmethod
    def _generate(model):
        return WorkflowGenerator.generate_workflow_graph(
            model_instance=model,
            model_parameters={},
            provider="langgenius/deepseek/deepseek",
            model_name="deepseek-v4-pro",
            model_mode="chat",
            mode="workflow",
            instruction=(
                "Start accepts required text announcement; End returns it unchanged as result. Use only Start and End."
            ),
        )

    @staticmethod
    def _assert_announcement_graph(result):
        assert result["error"] == ""
        assert result["errors"] == []
        nodes = {node["id"]: node["data"] for node in result["graph"]["nodes"]}
        assert set(nodes) == {"start", "end"}
        assert nodes["start"]["type"] == "start"
        assert nodes["start"]["variables"] == [
            {
                "variable": "announcement",
                "label": "Announcement",
                "type": "text-input",
                "required": True,
                "max_length": 4096,
                "options": [],
            }
        ]
        assert nodes["end"]["type"] == "end"
        assert nodes["end"]["outputs"] == [{"variable": "result", "value_selector": ["start", "announcement"]}]
        assert [(edge["source"], edge["target"]) for edge in result["graph"]["edges"]] == [("start", "end")]

    @pytest.mark.parametrize("stage", ["Planner", "Builder end"])
    def test_provider_reasoning_json_does_not_contaminate_valid_answer(self, stage):
        model = _ReasoningEnvelopeModel(self._PLAN, self._CONFIGS, stage=stage)

        result = self._generate(model)

        self._assert_announcement_graph(result)
        # Clean answers succeed on their first parse, without spending the
        # stage's corrective model call on the provider-owned envelope.
        assert model.planner_calls == model.calls_for("start") == model.calls_for("end") == 1

    def test_inline_reasoning_envelope_preserves_think_tags_in_answer_strings(self):
        planner = deepcopy(self._PLAN)
        planner["nodes"][0]["label"] = "<think>Announcement label</think>"
        model = _ReasoningEnvelopeModel(planner, self._CONFIGS, stage="Planner")

        result = self._generate(model)

        self._assert_announcement_graph(result)
        start = next(node for node in result["graph"]["nodes"] if node["id"] == "start")
        assert start["data"]["title"] == "<think>Announcement label</think>"
        assert model.planner_calls == 1

    @pytest.mark.parametrize("stage", ["Planner", "Builder end"])
    def test_unclosed_reasoning_envelope_does_not_extract_reasoning_json(self, stage):
        model = _ReasoningEnvelopeModel(
            self._PLAN,
            self._CONFIGS,
            stage=stage,
            # The otherwise valid object is still inside an unclosed envelope;
            # it is not an answer and must not be repaired into a usable graph.
            prefix="<think><!--dify-deepseek-reasoning-->",
        )

        result = self._generate(model)

        assert [error["code"] for error in result["errors"]] == ["INVALID_JSON"]
        assert stage in result["errors"][0]["detail"]
        assert result["graph"]["nodes"] == result["graph"]["edges"] == []
        assert (model.planner_calls if stage == "Planner" else model.calls_for("end")) == 2
        if stage == "Planner":
            assert model.builder_calls == 0

    @pytest.mark.parametrize("stage", ["Planner", "Builder end"])
    @pytest.mark.parametrize("recover", [False, True])
    def test_genuine_answer_array_keeps_two_attempt_correction_budget(self, stage, recover):
        valid_answer = self._PLAN if stage == "Planner" else {"config": self._CONFIGS["end"]}
        answers = [json.dumps([valid_answer])]
        if recover:
            answers.append(json.dumps(valid_answer))
        model = _ReasoningEnvelopeModel(self._PLAN, self._CONFIGS, stage=stage, answers=answers)

        result = self._generate(model)

        if recover:
            self._assert_announcement_graph(result)
        else:
            assert [error["code"] for error in result["errors"]] == ["INVALID_JSON"]
            assert stage in result["errors"][0]["detail"]
            assert result["graph"]["nodes"] == result["graph"]["edges"] == []
        assert (model.planner_calls if stage == "Planner" else model.calls_for("end")) == 2
        if stage == "Planner" and not recover:
            assert model.builder_calls == 0


class TestPlanDeclaredNodeOutputs:
    """B1: the planner declares each producer's output names so the isolated
    parallel builders stop inventing them.

    ``_parse_node_outputs`` is the gate — the value comes straight from an LLM,
    so every shape but ``{"<planned producer id>": ["<name>", ...]}`` is
    dropped rather than trusted or raised on.
    """

    _PLAN_NODES = [
        {"id": "node1", "node_type": "start"},
        {"id": "node2", "node_type": "code"},
        {"id": "node3", "node_type": "end"},
        {"id": "node4", "node_type": "parameter-extractor"},
        {"id": "node5", "node_type": "http-request"},
    ]

    def test_a_type_with_fixed_outputs_may_not_redeclare_them(self):
        # An http-request node exposes body / status_code / headers / files no
        # matter what the planner says; honouring a declaration here would tell
        # every consumer to reference a name the engine never publishes.
        assert _parse_node_outputs({"node5": ["response"], "node3": ["result"]}, self._PLAN_NODES) == {}

    def test_an_unplanned_node_id_is_dropped(self):
        assert _parse_node_outputs({"nodeX": ["whatever"]}, self._PLAN_NODES) == {}

    @pytest.mark.parametrize("unreferenceable", ["x" * 31, "slides-json", "slides json", "2slides", "a.b", "-"])
    def test_a_name_the_reference_grammar_rejects_is_dropped(self, unreferenceable):
        """A declared name must be referenceable, or declaring it only makes a
        producer expose an output nothing can read: the run-time selector
        pattern is ``[a-zA-Z_][a-zA-Z0-9_]{0,29}`` per segment (graphon
        ``variable_template_parser``), so a hyphen, a space, a dot, a leading
        digit or a 31st character makes the name invisible to the walker."""
        assert _parse_node_outputs({"node2": [unreferenceable, "ok"]}, self._PLAN_NODES) == {"node2": ["ok"]}

    def test_a_padded_plan_id_still_finds_its_own_declaration(self):
        """``_parse_node_outputs`` keys are stripped, so every lookup built
        from the plan must strip too — otherwise a padded id silently loses
        both its producer instruction and its llm reference form."""
        captured: list[str] = []

        class _Model:
            def invoke_llm(self, *, prompt_messages, model_parameters, stream):
                captured.append(str(prompt_messages[-1].content))
                return _llm_result(json.dumps({"config": {}}))

        WorkflowGenerator._run_node_builder(
            model_instance=_Model(),
            model_parameters={},
            provider="openai",
            model_name="gpt-4o",
            model_mode="chat",
            mode_section="",
            instruction="build it",
            ideal_output="",
            target_node={"id": " node2 ", "node_type": "code", "label": "Build", "purpose": "shape it"},
            plan_json="{}",
            tool_catalogue_text="",
            tool_catalogue_entries=[],
            start_inputs=[],
            node_outputs={"node2": ["slides_json"], "node3": ["headline"]},
            node_types={" node2 ": "code", "node3": "llm"},
            existing_node=None,
        )

        assert "This node MUST expose exactly these output names" in captured[0]
        assert "'slides_json'" in captured[0]
        assert "node3 (llm structured output): 'structured_output.headline'" in captured[0]
        # Its own entry is the producer half, never repeated in the list.
        assert "node2: 'slides_json'" not in captured[0]

    # node2 is a code producer (flat names), node3 an llm producer with
    # structured output (schema fields, referenced through structured_output).
    _DECLARED = {"node2": ["slides_json"], "node3": ["headline"]}

    def _model(self, *, barrier_parties: int = 0, **plan_fields: object) -> _ParallelBuilderModel:
        topic = {**_url_variable(), "variable": "topic", "label": "Topic"}
        return _graph_model(
            [
                _node("node1", "start", title="Start", variables=[topic]),
                _node(
                    "node2",
                    "code",
                    title="Build Slides",
                    code_language="python3",
                    code="def main(topic: str) -> dict:\n    return {'slides_json': topic}",
                    variables=[{"variable": "topic", "value_selector": ["node1", "topic"]}],
                    outputs={"slides_json": {"type": "string", "children": None}},
                ),
                _prompt_node(
                    "node3",
                    "Title {{#node2.slides_json#}}",
                    structured_output_enabled=True,
                    structured_output={"schema": {"properties": {"headline": {"type": "string"}}}},
                ),
                _node(
                    "node4",
                    "end",
                    title="End",
                    outputs=[
                        {"variable": "deck", "value_selector": ["node2", "slides_json"]},
                        {"variable": "headline", "value_selector": ["node3", "text"]},
                    ],
                ),
            ],
            start_inputs=[{"variable": "topic", "label": "Topic", "type": "text-input"}],
            node_outputs=self._DECLARED,
            barrier_parties=barrier_parties,
            **plan_fields,
        )

    @staticmethod
    def _prompts(model: _ParallelBuilderModel) -> dict[str, str]:
        return {node_id: str(calls[0][-1].content) for node_id, calls in model.messages_by_node.items()}

    def test_declared_outputs_reach_the_producer_and_its_consumers(self):
        model = self._model()
        result = _generate(model)
        prompts = self._prompts(model)

        assert result["error"] == ""
        # The producer is told to declare exactly the planned names ...
        assert "Declared outputs" in prompts["node2"]
        assert "'slides_json'" in prompts["node2"]
        # ... and every consumer is told those are the only names it may use.
        assert "node2: 'slides_json'" in prompts["node4"]
        # An llm producer's names are schema fields, so the consumer is given
        # the 3-segment form -- never the flat one the engine cannot resolve.
        assert "node3 (llm structured output): 'structured_output.headline'" in prompts["node4"]
        assert "node3: 'headline'" not in prompts["node4"]
        # The declarations reach the builders ONLY through that type-aware
        # section: the shared plan payload would have to render them flat.
        for node_id, prompt in prompts.items():
            assert "node_outputs" not in prompt
            if node_id != "node3":
                # Only node3's own producer half may name its schema field
                # flat -- that is the name it has to put in its schema.
                assert "'headline'" not in prompt.replace("'structured_output.headline'", "")

    def test_output_representations_reach_both_builders_without_changing_runtime_data(self):
        model = self._model(
            node_output_contracts={
                "node2": {"slides_json": {"meaning": "Slides", "representation": "JSON text containing an array"}},
                "node3": {"headline": {"meaning": "Heading", "representation": "Plain text"}},
            }
        )
        result = _generate(model)
        prompts = self._prompts(model)

        assert result == _generate(self._model())
        assert set(prompts) == {"node1", "node2", "node3", "node4"}
        assert "JSON text containing an array" in prompts["node2"]
        assert "JSON text containing an array" in prompts["node4"]
        assert "node3.structured_output.headline" in prompts["node4"]
        assert "node3.headline" not in prompts["node4"]
        assert "node_output_contracts" not in prompts["node4"]

    def test_representation_contracts_preserve_parallel_call_count_and_public_events(self, monkeypatch):
        apply_config_overrides(monkeypatch, WORKFLOW_GENERATOR_NODE_BUILDER_MAX_WORKERS=4)
        # A 4-party barrier times out unless all four builders run in one wave.
        model = self._model(
            barrier_parties=4,
            node_output_contracts={
                "node2": {"slides_json": {"meaning": "Slides", "representation": "JSON text containing an array"}}
            },
        )

        events = _stream(model)

        assert model.planner_calls == 1
        assert model.builder_calls == model.max_active_builders == 4
        assert [event for event, _ in events] == ["plan", "result"]
        assert events[-1][1]["error"] == ""
        assert "JSON text containing an array" in str(model.messages_by_node["node4"][0][-1].content)
        assert "node_output_contracts" not in json.dumps(events)
        assert "JSON text containing an array" not in json.dumps(events)


class TestWorkflowGeneratorModes:
    """Generation ends with ``end`` in workflow mode and with ``answer`` in advanced-chat mode."""

    def test_happy_path_returns_valid_graph(self):
        result = _generate(_graph_model(_summary_nodes()), instruction="Summarize a URL")

        assert result["error"] == ""
        assert result["errors"] == []
        graph = result["graph"]
        assert [n["data"]["type"] for n in graph["nodes"]] == ["start", "llm", "end"]
        end = _data(graph, "node3")
        assert (end["title"], end["outputs"]) == ("End", [{"variable": "summary", "value_selector": ["node2", "text"]}])

        # Postprocessor must lay nodes out left-to-right, all on the same Y.
        xs = [n["position"]["x"] for n in graph["nodes"]]
        assert xs == sorted(xs)
        assert len(set(xs)) == len(xs)
        assert len({n["position"]["y"] for n in graph["nodes"]}) == 1

        assert [e["id"] for e in graph["edges"]] == ["node1-source-node2-target", "node2-source-node3-target"]

        # Edge data.sourceType / targetType must be populated from node lookup.
        first_edge = graph["edges"][0]
        assert first_edge["data"]["sourceType"] == "start"
        assert first_edge["data"]["targetType"] == "llm"

        # Viewport must be float-coerced.
        assert isinstance(graph["viewport"]["zoom"], float)

    def test_happy_path_terminates_with_answer(self):
        nodes = [_node("node1", "start", title="Start"), _node("node2", "answer", title="Reply", answer="Hi!")]

        result = _generate(_graph_model(nodes), mode="advanced-chat", instruction="Greet me")

        assert result["error"] == ""
        assert [n["data"]["type"] for n in result["graph"]["nodes"]] == ["start", "answer"]
        reply = _data(result["graph"], "node2")
        assert (reply["title"], reply["answer"]) == ("Reply", "Hi!")

    @pytest.mark.parametrize(
        ("mode", "last_type", "terminal"), [("workflow", "llm", "end"), ("advanced-chat", "end", "answer")]
    )
    def test_missing_terminal_node_returns_error(self, mode, last_type, terminal):
        nodes = [_node("node1", "start", title="Start"), _node("node2", last_type, title="Last")]

        result = _generate(_graph_model(nodes), mode=mode)

        assert "MISSING_TERMINAL" in [e["code"] for e in result["errors"]]
        assert f"'{terminal}'" in result["error"]


class TestAutoModeResolution:
    """``mode="auto"`` resolves from the planner output — no extra LLM call."""

    @staticmethod
    def _nodes() -> list[dict[str, Any]]:
        outputs = [{"variable": "summary", "value_selector": ["node1", "url"]}]
        return [
            _node("node1", "start", title="Start", variables=[_url_variable()]),
            _node("node2", "end", title="End", outputs=outputs),
        ]

    def test_auto_without_mode_field_infers_from_terminal_node(self):
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _node("node2", "answer", title="Hi", answer="Hi!"),
        ]

        result = _generate(_graph_model(nodes), mode="auto")

        assert result["error"] == ""
        assert result["mode"] == "advanced-chat"

    def test_auto_ignores_invalid_planner_mode_value(self):
        result = _generate(_graph_model(self._nodes(), mode="chatbot-3000"), mode="auto")

        assert result["error"] == ""
        assert result["mode"] == "workflow"

    def test_explicit_mode_wins_over_contradictory_planner_mode(self):
        result = _generate(_graph_model(self._nodes(), mode="advanced-chat"), mode="workflow")

        assert result["error"] == ""
        assert result["mode"] == "workflow"

    def test_auto_planner_failure_stamps_conversational_default(self):
        model_instance = MagicMock()
        model_instance.invoke_llm.return_value = _llm_result("not json at all")

        result = _generate(model_instance, mode="auto")

        assert result["error"]
        assert result["mode"] == "advanced-chat"

    def test_auto_with_no_terminal_node_defaults_to_conversational(self):
        from services.workflow_generation.runner import _resolve_generation_mode

        plan = cast(Any, {"title": "x", "description": "x", "nodes": [{"node_type": "llm"}]})
        assert _resolve_generation_mode("auto", plan) == "advanced-chat"

    def test_auto_prompt_and_plan_event_carry_resolved_mode(self):
        model = _graph_model(self._nodes(), mode="workflow")

        (plan_name, plan), (result_name, result) = _stream(model, mode="auto")

        assert (plan_name, result_name) == ("plan", "result")
        assert plan["mode"] == result["mode"] == "workflow"
        assert result["error"] == ""
        assert "auto (choose workflow or advanced-chat)" in str(model.planner_prompt_messages[-1].content)
        # exactly one planner call + one builder per node — no classification call
        assert model.planner_calls == 1
        assert model.builder_calls == 2


class TestPlannerSchemaValidation:
    """Planner responses missing the topology contract are rejected with a stage error."""

    @pytest.mark.parametrize(
        ("plan", "message"),
        [
            ({"nodes": "start,llm,end"}, "missing 'nodes' array"),
            ({"nodes": [{"id": "node1", "label": "Start"}]}, "malformed node entry"),
            ({"edges": []}, "missing non-empty 'edges' array"),
            ({"edges": ["node1->node2"]}, "malformed edge entry"),
            ({"edges": [{"source": "node1", "target": 2}]}, "edge missing source or target"),
            ({"edges": [{"source": "node1", "target": "ghost"}]}, "edge references unknown node: .*'ghost'"),
        ],
    )
    def test_malformed_plan_is_rejected(self, plan, message):
        nodes = [{"id": "node1", "label": "Start", "node_type": "start", "purpose": "x"}]
        with pytest.raises(ValueError, match=message):
            WorkflowGenerator._validate_planner_schema({"nodes": nodes, **plan})

    def test_unknown_edge_endpoint_is_named_in_the_error_envelope(self):
        nodes = [_node("node1", "start", title="Start"), _node("node2", "end", title="End")]

        result = _generate(_graph_model(nodes, [{"source": "node1", "target": "ghost"}]))

        assert "ghost" in result["error"]


class TestAssembleParallelGraph:
    """Direct assembly contracts not exercised by the fixture-driven pipeline tests."""

    @pytest.mark.parametrize("reasoning_format", [None, "tagged", "separated"])
    @pytest.mark.parametrize("action", ["add", "keep", "update"])
    def test_llm_reasoning_default_applies_only_to_new_nodes(self, reasoning_format, action):
        config = {
            "model": {"provider": "deepseek", "name": "deepseek-v4-pro", "mode": "chat", "completion_params": {}},
            "prompt_template": [{"role": "user", "text": "Generate the daily report."}],
            "context": {"enabled": False},
        }
        if reasoning_format is not None:
            config["reasoning_format"] = reasoning_format
        existing = {"id": "report", "data": {"type": "llm", "title": "Report", **deepcopy(config)}}
        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=[{"id": "report", "node_type": "llm", "label": "Report", "action": action}],
            plan_edges=[],
            configs_by_id={"report": deepcopy(config)},
            existing_by_id={} if action == "add" else {"report": existing},
        )
        data = graph["nodes"][0]["data"]
        expected = reasoning_format or ("separated" if action == "add" else "tagged")
        node_data = LLMNodeData.model_validate(data)
        raw = (
            "<think>\n<!--dify-deepseek-reasoning-->reasoning\n</think>"
            "已支付订单数：2；取消订单数：1；实收金额：350.00元"
        )
        clean, reasoning = split_reasoning(raw, node_data.reasoning_format)
        assert clean == (raw.split("</think>")[1] if expected == "separated" else raw)
        assert node_data.reasoning_format == expected
        assert bool(reasoning) == (expected == "separated")
        if action != "add" and reasoning_format is None:
            assert "reasoning_format" not in data
        if action == "keep":
            assert data == existing["data"]
        assert ("reasoning_format" in config) == (reasoning_format is not None)

    def test_loop_children_are_stamped_and_wired_to_loop_start(self):
        plan_nodes = [
            {"id": "node1", "label": "Retry Loop", "node_type": "loop", "purpose": "x"},
            {"id": "node2", "label": "Step", "node_type": "llm", "purpose": "x", "parent": "Retry Loop"},
        ]

        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=plan_nodes,
            plan_edges=[],
            configs_by_id={"node1": {}, "node2": {}},
            existing_by_id={},
        )

        child = next(node for node in graph["nodes"] if node["id"] == "node2")
        assert child["parentId"] == "node1"
        assert child["data"]["isInLoop"] is True
        assert child["data"]["loop_id"] == "node1"
        loop_start = next(node for node in graph["nodes"] if node["id"] == "node1start")
        assert loop_start["data"]["type"] == "loop-start"
        assert any(edge["source"] == "node1start" and edge["target"] == "node2" for edge in graph["edges"])

    def test_planned_edge_handles_are_copied_to_graph_edges(self):
        plan_nodes = [
            {"id": "node1", "label": "Branch", "node_type": "if-else", "purpose": "x"},
            {"id": "node2", "label": "Then", "node_type": "llm", "purpose": "x"},
        ]

        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=plan_nodes,
            plan_edges=[{"source": "node1", "target": "node2", "source_handle": "case1", "target_handle": "target"}],
            configs_by_id={"node1": {}, "node2": {}},
            existing_by_id={},
        )

        edge = graph["edges"][0]
        assert edge["sourceHandle"] == "case1"
        assert edge["targetHandle"] == "target"

    def test_kept_child_without_planned_parent_recovers_containment(self):
        # Refine plans rarely re-state ``parent`` on kept children; the
        # deepcopied wrapper's parentId must keep the child wired to the
        # container's synthetic start node.
        plan_nodes = [
            {"id": "node1", "label": "Per Item", "node_type": "iteration", "purpose": "x", "action": "keep"},
            {"id": "node2", "label": "Step", "node_type": "llm", "purpose": "x", "action": "keep"},
        ]
        existing_by_id = {
            "node1": {
                "id": "node1",
                "data": {"type": "iteration", "title": "Per Item", "start_node_id": "node1start"},
            },
            "node2": {
                "id": "node2",
                "parentId": "node1",
                "extent": "parent",
                "position": {"x": 240, "y": 60},
                "data": {"type": "llm", "title": "Step", "isInIteration": True, "iteration_id": "node1"},
            },
        }

        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=plan_nodes,
            plan_edges=[],
            configs_by_id={},
            existing_by_id=existing_by_id,
            existing_edges=[{"source": "node1start", "target": "node2"}],
        )

        child = next(node for node in graph["nodes"] if node["id"] == "node2")
        assert child["parentId"] == "node1"
        assert any(edge["source"] == "node1start" and edge["target"] == "node2" for edge in graph["edges"])

    def test_refine_entry_edge_keeps_existing_target_over_plan_order(self):
        # The planner lists container children in arbitrary order; a kept
        # container's entry edge must follow the existing draft, not the list.
        plan_nodes = [
            {"id": "it", "label": "Per Item", "node_type": "iteration", "purpose": "x"},
            {"id": "b", "label": "B", "node_type": "llm", "purpose": "x", "parent": "Per Item"},
            {"id": "a", "label": "A", "node_type": "llm", "purpose": "x", "parent": "Per Item"},
        ]

        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=plan_nodes,
            plan_edges=[{"source": "a", "target": "b"}],
            configs_by_id={"it": {}, "a": {}, "b": {}},
            existing_by_id={},
            existing_edges=[{"source": "itstart", "target": "a"}],
        )

        entry = next(edge for edge in graph["edges"] if edge["source"] == "itstart")
        assert entry["target"] == "a"

    def test_kept_node_with_removed_container_sheds_stale_markers(self):
        plan_nodes = [{"id": "node2", "label": "Step", "node_type": "llm", "purpose": "x", "action": "keep"}]
        existing_by_id = {
            "node2": {
                "id": "node2",
                "parentId": "gone",
                "extent": "parent",
                "zIndex": 1002,
                "position": {"x": 240, "y": 60},
                "data": {"type": "llm", "title": "Step", "isInIteration": True, "iteration_id": "gone"},
            }
        }

        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=plan_nodes,
            plan_edges=[],
            configs_by_id={},
            existing_by_id=existing_by_id,
            existing_edges=[],
        )

        node = graph["nodes"][0]
        for wrapper_key in ("parentId", "extent", "zIndex", "position"):
            assert wrapper_key not in node
        for marker_key in ("isInIteration", "iteration_id"):
            assert marker_key not in node["data"]


class TestSoleDeclaredVariable:
    """Human-input output inference feeds the variable-reference reconciler."""

    def test_single_human_input_output_is_inferred(self):
        node = {
            "data": {
                "type": "human-input",
                "inputs": [{"output_variable_name": "approval"}, "junk entry"],
            }
        }
        assert WorkflowGenerator._sole_declared_variable(node) == "approval"

    def test_multiple_human_input_outputs_are_ambiguous(self):
        node = {
            "data": {
                "type": "human-input",
                "inputs": [{"output_variable_name": "a"}, {"output_variable_name": "b"}],
            }
        }
        assert WorkflowGenerator._sole_declared_variable(node) is None

    def test_single_parameter_extractor_output_is_inferred(self):
        node = {"data": {"type": "parameter-extractor", "parameters": [{"name": "city"}]}}
        assert WorkflowGenerator._sole_declared_variable(node) == "city"

    def test_existing_llm_context_placeholder_is_left_untouched(self):
        llm_data = {"prompt_template": [{"role": "user", "text": "Answer using {{#context#}}"}]}
        WorkflowGenerator._ensure_llm_context_placeholder(llm_data)
        assert llm_data["prompt_template"] == [{"role": "user", "text": "Answer using {{#context#}}"}]


class TestMissingResultEvent:
    def test_missing_result_event_falls_back_to_stamped_empty_envelope(self, monkeypatch: pytest.MonkeyPatch):
        # The envelope must still carry a concrete mode, never the ``auto`` sentinel.
        monkeypatch.setattr(WorkflowGenerator, "_iter_generation_events", MagicMock(return_value=iter([])))

        result = _generate(MagicMock(), mode="auto")

        assert result["graph"]["nodes"] == []
        assert result["mode"] == "advanced-chat"


class TestWorkflowGeneratorTransientRetry:
    """
    A single transient provider blip (connection drop, 503, rate-limit)
    used to kill the whole two-call generation. The runner now retries
    transient invoke errors with bounded backoff, while permanent errors
    (auth, bad-request) still fail fast so the user isn't billed for
    pointless retries against a misconfigured model.
    """

    @pytest.fixture(autouse=True)
    def _skip_backoff(self, monkeypatch: pytest.MonkeyPatch):
        import services.workflow_generation.runner as _runner_mod

        monkeypatch.setattr(_runner_mod.time, "sleep", lambda _s: None)

    def test_retries_transient_invoke_error_then_succeeds(self):
        from graphon.model_runtime.errors.invoke import InvokeConnectionError

        fixture_model = _graph_model(_summary_nodes())
        first_call = True

        def invoke_with_one_failure(**kwargs):
            nonlocal first_call
            if first_call:
                first_call = False
                raise InvokeConnectionError("connection reset")
            return fixture_model.invoke_llm(**kwargs)

        model_instance = MagicMock()
        model_instance.invoke_llm.side_effect = invoke_with_one_failure

        result = _generate(model_instance)

        assert result["error"] == ""
        assert [node["id"] for node in result["graph"]["nodes"]] == ["node1", "node2", "node3"]

    def test_gives_up_after_exhausting_transient_retries(self):
        # Once the retry budget is exhausted the failure surfaces as a normal
        # error envelope rather than hanging or looping forever.
        from graphon.model_runtime.errors.invoke import InvokeServerUnavailableError
        from services.workflow_generation.runner import _INVOKE_MAX_ATTEMPTS

        model_instance = MagicMock()
        model_instance.invoke_llm.side_effect = InvokeServerUnavailableError("503 from upstream")

        result = _generate(model_instance)

        assert result["error"]
        assert model_instance.invoke_llm.call_count == _INVOKE_MAX_ATTEMPTS

    def test_does_not_retry_permanent_invoke_error(self):
        # An auth error is permanent — retrying just burns latency and quota.
        from graphon.model_runtime.errors.invoke import InvokeAuthorizationError

        model_instance = MagicMock()
        model_instance.invoke_llm.side_effect = InvokeAuthorizationError("bad key")

        result = _generate(model_instance)

        assert result["error"]
        assert model_instance.invoke_llm.call_count == 1


class TestWorkflowGeneratorEdgeCases:
    """
    Smaller behaviours that aren't part of the happy path but matter for
    coverage and resilience.
    """

    @pytest.mark.parametrize(
        ("parameters", "expected"),
        [
            ({"temperature": 0.9, "max_tokens": 1024}, {"temperature": 0.2, "max_tokens": 1024}),
            ({"temperature": 0.3}, {"temperature": 0.3, "max_tokens": 16384}),
            ({"max_tokens": 8192}, {"temperature": 0.2, "max_tokens": 8192}),
        ],
    )
    def test_clamp_for_planner_lowers_a_high_temperature_and_fills_defaults(
        self, parameters: dict[str, float], expected: dict[str, float]
    ):
        assert _clamp_for_planner(parameters) == expected

    def test_planner_no_nodes_surfaces_clear_error(self):
        # The planner returned a malformed plan (empty nodes list). The runner
        # must refuse and tell the caller — never proceed to the builder.
        planner = json.dumps({"title": "x", "description": "x", "nodes": []})
        model_instance = MagicMock()
        model_instance.invoke_llm.return_value = _llm_result(planner)

        result = _generate(model_instance)

        assert "no nodes" in result["error"].lower()
        # Builder must NOT have been called.
        assert model_instance.invoke_llm.call_count == 1

    def test_tool_catalogue_reaches_planner_and_only_the_tool_builder(self):
        catalogue = "- google/search — Search."
        model = _graph_model(
            [
                _node("node1", "start", title="Start"),
                _node("node2", "tool", title="Search", provider_id="google", tool_name="search"),
                _node("node3", "end", title="End"),
            ]
        )

        _generate(model, tool_catalogue_text=catalogue)

        assert sum(str(message.content).count(catalogue) for message in model.planner_prompt_messages) == 1
        assert {
            node_id: sum(str(message.content).count(catalogue) for message in messages)
            for node_id, (messages,) in model.messages_by_node.items()
        } == {"node1": 0, "node2": 1, "node3": 0}

    def test_structured_tool_selection_hydrates_trusted_installed_metadata(self):
        entry = cast(
            ToolCatalogueEntry,
            {
                "provider_name": "langgenius/google/google",
                "provider_type": "builtin",
                "plugin_id": "langgenius/google",
                "plugin_unique_identifier": "langgenius/google:1.0@checksum",
                "tool_name": "search",
                "tool_label": "Google Search",
                "description": "Search the web.",
                "parameters": [
                    {
                        "name": "query",
                        "type": "string",
                        "form": "llm",
                        "required": True,
                        "default": None,
                        "options": [],
                    },
                    {
                        "name": "safe_search",
                        "type": "select",
                        "form": "form",
                        "required": False,
                        "default": "moderate",
                        "options": [{"value": "moderate"}],
                    },
                ],
                "output_schema": {"type": "object", "properties": {"text": {"type": "string"}}},
            },
        )
        plan_nodes = [
            {
                "id": "node2",
                "node_type": "tool",
                "purpose": "Search using langgenius/google/google/search.",
                "tool": {"provider_id": "langgenius/google/google", "tool_name": "search"},
            }
        ]
        graph = cast(
            GraphDict,
            {
                "nodes": [
                    {
                        "id": "node2",
                        "type": "custom",
                        "position": {"x": 0, "y": 0},
                        "data": {
                            "type": "tool",
                            "provider_id": "hallucinated",
                            "provider_type": "plugin",
                            "tool_name": "fake",
                            "tool_parameters": {
                                "query": {"type": "mixed", "value": "{{#node1.query#}}"},
                                "invented": {"type": "constant", "value": "wrong"},
                            },
                            "tool_configurations": {
                                "safe_search": {"type": "constant", "value": "strict"},
                                "invented": {"type": "constant", "value": "wrong"},
                            },
                            "params": {"invented": ""},
                        },
                    }
                ],
                "edges": [],
                "viewport": {"x": 0, "y": 0, "zoom": 0.7},
            },
        )

        WorkflowGenerator._hydrate_tool_nodes(
            graph=graph,
            plan_nodes=plan_nodes,
            tool_catalogue_entries=[entry],
        )

        data = graph["nodes"][0]["data"]
        assert data["provider_id"] == "langgenius/google/google"
        assert data["provider_type"] == "builtin"
        assert data["plugin_id"] == "langgenius/google"
        assert data["tool_name"] == "search"
        assert data["tool_parameters"]["query"]["value"] == "{{#node1.query#}}"
        assert "invented" not in data["tool_parameters"]
        assert data["tool_configurations"] == {"safe_search": {"type": "constant", "value": "strict"}}
        assert data["params"] == {"query": "", "safe_search": ""}
        assert data["paramSchemas"][0]["name"] == "query"
        assert data["output_schema"]["properties"]["text"]["type"] == "string"

    def test_tool_selection_falls_back_to_exact_identifier_in_purpose(self):
        entry = cast(
            ToolCatalogueEntry,
            {
                "provider_name": "langgenius/google/google",
                "provider_type": "builtin",
                "plugin_id": "langgenius/google",
                "tool_name": "search",
                "tool_label": "Google Search",
                "description": "Search the web.",
            },
        )

        selected = _find_planned_tool_entry(
            {
                "purpose": "Search using langgenius/google/google/search.",
                "tool": {"provider_id": "wrong/provider", "tool_name": "search"},
            },
            [entry],
        )

        assert selected == entry

    def test_purpose_fallback_does_not_select_a_prefix_tool(self):
        short_entry = _tool_entry("provider", "search")
        exact_entry = _tool_entry("provider", "search-web")

        selected = _find_planned_tool_entry(
            {"purpose": "Search using provider/search-web."},
            [short_entry, exact_entry],
        )

        assert selected == exact_entry

    def test_tool_hydration_skips_unrelated_nodes_and_can_resolve_from_graph_data(self):
        entry = cast(
            ToolCatalogueEntry,
            {
                "provider_name": "time",
                "provider_type": "builtin",
                "plugin_id": "",
                "tool_name": "current_time",
                "tool_label": "Current Time",
                "description": "Return the current time.",
                "parameters": [],
            },
        )
        plan_nodes = [
            {"id": "no-data", "node_type": "tool", "purpose": "Broken data."},
            {"id": "from-data", "node_type": "tool", "purpose": "Return the time."},
            {"id": "not-installed", "node_type": "tool", "purpose": "Use missing/tool."},
        ]
        graph = cast(
            GraphDict,
            {
                "nodes": [
                    {"id": "unplanned", "data": {"type": "tool"}},
                    {"id": "no-data", "data": "invalid"},
                    {
                        "id": "from-data",
                        "data": {
                            "type": "tool",
                            "provider_id": "time",
                            "tool_name": "current_time",
                            "plugin_id": "stale/plugin",
                            "plugin_unique_identifier": "stale/plugin:1.0@checksum",
                            "tool_parameters": ["invalid"],
                            "tool_configurations": None,
                            "params": {"stale": ""},
                            "output_schema": {"stale": True},
                        },
                    },
                    {
                        "id": "not-installed",
                        "data": {"type": "tool", "provider_id": "missing", "tool_name": "tool"},
                    },
                ],
                "edges": [],
                "viewport": {"x": 0, "y": 0, "zoom": 0.7},
            },
        )

        WorkflowGenerator._hydrate_tool_nodes(
            graph=graph,
            plan_nodes=plan_nodes,
            tool_catalogue_entries=[entry],
        )

        hydrated = graph["nodes"][2]["data"]
        assert hydrated["provider_id"] == "time"
        assert "plugin_id" not in hydrated
        assert "plugin_unique_identifier" not in hydrated
        assert hydrated["tool_parameters"] == {}
        assert hydrated["tool_configurations"] == {}
        assert hydrated["params"] == {}
        assert hydrated["output_schema"] == {}
        assert graph["nodes"][3]["data"]["provider_id"] == "missing"

    def test_postprocess_dedupes_repeated_edges(self):
        # LLMs frequently emit the same edge twice; visual duplicates must collapse.
        nodes = [_node("node1", "start", title="Start"), _node("node2", "end", title="End")]

        result = _generate(_graph_model(nodes, [{"source": "node1", "target": "node2"}] * 2))

        assert len(result["graph"]["edges"]) == 1


class TestWorkflowGeneratorContainerNodes:
    def test_container_children_keep_their_position_and_are_wired_inside_the_container(self):
        outputs = [{"variable": "summaries", "value_selector": ["node2", "output"]}]
        nodes = [
            _node("node1", "start", title="Start"),
            _node(
                "node2",
                "iteration",
                title="Per URL",
                iterator_selector=["node1", "urls"],
                output_selector=["node3", "text"],
            ),
            {**_node("node3", "llm", title="Summarize"), "parentId": "node2"},
            _node("node4", "end", title="End", outputs=outputs),
        ]

        graph = _generate(_graph_model(nodes))["graph"]

        # Container children carry positions relative to their parent — the
        # auto-layout step must NOT override them.
        inner = next(n for n in graph["nodes"] if n["id"] == "node3")
        assert inner["position"] == {"x": 240, "y": 60}
        assert inner["zIndex"] == 1002
        assert inner["extent"] == "parent"

        # 3 top-level nodes: start, iteration container, end — left-to-right.
        xs = [n["position"]["x"] for n in graph["nodes"] if not n.get("parentId")]
        assert xs == sorted(xs)
        assert len(set(xs)) == 3

        # Only the edge between two children of node2 is flagged isInIteration.
        edges_by_id = {e["id"]: e for e in graph["edges"]}
        inner_edge = edges_by_id["node2start-source-node3-target"]
        assert inner_edge["data"]["isInIteration"] is True
        assert inner_edge["data"]["iteration_id"] == "node2"
        assert inner_edge["zIndex"] == 1002
        outside_edge = edges_by_id["node1-source-node2-target"]
        assert outside_edge["data"]["isInIteration"] is False
        assert outside_edge["data"]["isInLoop"] is False


class TestWorkflowGeneratorAppMetadata:
    @pytest.mark.parametrize(
        ("plan_fields", "expected"),
        [
            ({"app_name": "   URL Summarizer   ", "icon": "  📰  "}, ("URL Summarizer", "📰")),
            ({}, ("", "")),
        ],
    )
    def test_planner_app_name_and_icon_are_stripped_and_default_to_empty(self, plan_fields, expected):
        result = _generate(_graph_model(_summary_nodes(), **plan_fields))

        assert result["error"] == ""
        assert (result["app_name"], result["icon"]) == expected


class TestWorkflowGeneratorVariableReferences:
    """
    The builder used to emit ``{{#node1.url#}}`` inside an LLM prompt while
    the start node declared ``"variables": []`` — so the workflow saved
    fine but failed at run time with "variable not found" the moment the
    user clicked Run. Postprocess now walks every reference and auto-fixes
    the dominant failure mode (missing start-node variable).
    """

    def test_auto_injects_missing_start_variable(self):
        # Even when the planner forgets to declare ``url`` in start_inputs and
        # the builder emits the dangling reference, postprocess must inject a
        # default ``url`` variable on the start node so the run-time resolver
        # can satisfy the LLM prompt.
        nodes = _summary_nodes()
        nodes[1]["data"]["prompt_template"].insert(0, {"role": "system", "text": "You summarize URLs."})

        result = _generate(_graph_model(nodes))

        (injected,) = _data(result["graph"], "node1")["variables"]
        assert injected["variable"] == "url"
        assert injected["label"] == "Url"
        assert injected["type"] == "paragraph"
        # And the generation still succeeds (no error envelope).
        assert result["error"] == ""

    def test_normalizes_start_select_variable_with_empty_options(self):
        # A bool requirement can't be a native Dify start variable; the generator
        # sometimes emits it as a `select` with NO options -> an empty, unfillable
        # dropdown in the test form (user can't submit). Convert such a select to a
        # fillable text-input; a select that DOES declare options is left intact.
        nodes = [
            {
                "id": "start",
                "data": {
                    "type": "start",
                    "variables": [
                        {
                            "variable": "include_key_points",
                            "label": "Include Key Points",
                            "type": "select",
                            "required": True,
                            "options": [],
                        },
                        {
                            "variable": "junk_opts",
                            "label": "Junk",
                            "type": "select",
                            "options": ["", None],
                        },
                        {
                            "variable": "tone",
                            "label": "Tone",
                            "type": "select",
                            "options": ["formal", "casual"],
                        },
                    ],
                },
            }
        ]

        WorkflowGenerator._normalize_start_select_variables(nodes=nodes)

        by_name = {v["variable"]: v for v in nodes[0]["data"]["variables"]}
        assert by_name["include_key_points"]["type"] == "text-input"  # empty options -> fillable text input
        assert by_name["include_key_points"].get("options") == []
        assert by_name["junk_opts"]["type"] == "text-input"  # no usable options -> text input
        assert by_name["tone"]["type"] == "select"  # real options preserved
        assert by_name["tone"]["options"] == ["formal", "casual"]

    def test_does_not_re_inject_declared_start_variable(self):
        # The builder-chosen declaration stays as it is: no duplicate, and no
        # change of its type (text-input → paragraph would regress UX).
        result = _generate(_graph_model(_summary_nodes(_url_variable())))

        assert _data(result["graph"], "node1")["variables"] == [_url_variable()]

    def test_value_selector_references_are_walked(self):
        # A dangling start-node variable in a selector should be
        # auto-injected, same as in a prompt placeholder.
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _node(
                "node2",
                "code",
                title="Process",
                code_language="python3",
                code="def main(topic): return {'result': topic}",
                variables=[{"variable": "topic", "value_selector": ["node1", "topic"]}],
                outputs={"result": {"type": "string", "children": None}},
            ),
            _node("node3", "end", title="End", outputs=[{"variable": "out", "value_selector": ["node2", "result"]}]),
        ]

        result = _generate(_graph_model(nodes))

        assert [v["variable"] for v in _data(result["graph"], "node1")["variables"]] == ["topic"]

    def test_sys_query_is_resolved_in_advanced_chat_mode(self):
        # ``{{#sys.query#}}`` is an automatic system variable, NOT something
        # the start node declares. The walker must not try to auto-inject
        # ``sys`` as a node-id or ``query`` as a start variable.
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _node("node2", "answer", title="Reply", variables=[], answer="You said: {{#sys.query#}}"),
        ]

        result = _generate(_graph_model(nodes), mode="advanced-chat")

        assert _data(result["graph"], "node1")["variables"] == []
        assert result["error"] == ""

    @pytest.mark.parametrize(
        "consumer_data",
        [
            {
                "type": "llm",
                "prompt_template": [{"role": "user", "text": "Question: {{#sys,query#}}"}],
            },
            {"type": "question-classifier", "query_variable_selector": ["sys.query"]},
            {"type": "knowledge-retrieval", "query_variable_selector": "sys.query"},
            {
                "type": "if-else",
                "cases": [{"conditions": [{"variable_selector": ["sys,query"]}]}],
            },
            {"type": "parameter-extractor", "query": ["sys", "query"]},
            {"type": "variable-aggregator", "variables": [["sys.query"]]},
            {
                "type": "tool",
                "tool_parameters": {"query": {"type": "variable", "value": ["sys,query"]}},
            },
        ],
    )
    @pytest.mark.parametrize(("mode", "expected_node_id"), [("advanced-chat", "sys"), ("workflow", "node1")])
    def test_normalizes_sys_query_references_across_node_types(self, consumer_data, mode, expected_node_id):
        # ``options`` holds literals, not a selector, even though its value
        # happens to resemble one.
        start = _node("node1", "start", title="Start", variables=[], options=["sys", "query"])
        consumer = _node("node2", consumer_data["type"], title="Consumer")
        consumer["data"].update(deepcopy(consumer_data))
        graph = _draft_graph([start, consumer], [])

        result = WorkflowGenerator._postprocess_graph(graph=graph, mode=mode)

        refs: set[tuple[str, str]] = set()
        WorkflowGenerator._collect_refs_in_data(_data(result, "node2"), refs)
        assert refs == {(expected_node_id, "query")}

        start_data = _data(result, "node1")
        assert start_data["options"] == ["sys", "query"]
        expected_start_variables = [] if mode == "advanced-chat" else ["query"]
        assert [variable["variable"] for variable in start_data["variables"]] == expected_start_variables

    @pytest.mark.parametrize(
        ("mode", "selector", "start_variables"),
        [("advanced-chat", ["sys", "query"], []), ("workflow", ["node1", "query"], ["query"])],
    )
    def test_normalizes_malformed_sys_query_selector(
        self, mode: WorkflowGenerationMode, selector: list[str], start_variables: list[str]
    ):
        start = _node("node1", "start", title="Start", variables=[])
        code = _node("node2", "code", variables=[{"variable": "query", "value_selector": ["sys,query"]}])

        result = WorkflowGenerator._postprocess_graph(graph=_draft_graph([start, code], []), mode=mode)

        assert _data(result, "node2")["variables"][0]["value_selector"] == selector
        assert [variable["variable"] for variable in _data(result, "node1")["variables"]] == start_variables
        assert WorkflowGenerator._collect_unresolved_refs(nodes=result["nodes"], mode=mode) == []

    def test_repairs_llm_that_uses_only_one_of_two_incoming_retrieval_results(self):
        selector = ["node1", "query"]
        graph = _draft_graph(
            [
                _node("node1", "start", title="Start", variables=[{"variable": "query", "type": "paragraph"}]),
                _node("node2", "knowledge-retrieval", title="Knowledge A", query_variable_selector=selector),
                _node("node3", "knowledge-retrieval", title="Knowledge B", query_variable_selector=selector),
                _prompt_node(
                    "node4",
                    "Answer using all retrieved knowledge.",
                    context={"enabled": True, "variable_selector": ["node2", "result"]},
                ),
                _node(
                    "node5",
                    "end",
                    title="End",
                    outputs=[{"variable": "answer", "value_selector": ["node4", "text"]}],
                ),
            ],
            [
                {"source": "node1", "target": "node2"},
                {"source": "node1", "target": "node3"},
                {"source": "node2", "target": "node4"},
                {"source": "node3", "target": "node4"},
                {"source": "node4", "target": "node5"},
            ],
        )

        result = WorkflowGenerator._postprocess_graph(graph=graph, mode="workflow")

        llm = next(node for node in result["nodes"] if node["id"] == "node4")
        template = next(node for node in result["nodes"] if node["data"]["type"] == "template-transform")

        template_refs: set[tuple[str, str]] = set()
        WorkflowGenerator._collect_refs_in_data(template["data"], template_refs)
        assert template_refs == {("node2", "result"), ("node3", "result")}
        rendered_context = Template(template["data"]["template"]).render(
            knowledge_1=[{"content": "Alpha result"}],
            knowledge_2=[{"content": "Beta result"}],
        )
        assert "## Knowledge source 1\nAlpha result" in rendered_context
        assert "## Knowledge source 2\nBeta result" in rendered_context
        assert llm["data"]["context"] == {
            "enabled": True,
            "variable_selector": [template["id"], "output"],
        }
        assert llm["data"]["prompt_template"][0]["text"] == ("Answer using all retrieved knowledge.\n\n{{#context#}}")
        assert {edge["source"] for edge in result["edges"] if edge["target"] == template["id"]} == {
            "node2",
            "node3",
        }
        assert {edge["source"] for edge in result["edges"] if edge["target"] == "node4"} == {template["id"]}
        assert WorkflowGenerator._validate_structure(graph=result, mode="workflow") == []

    def test_start_inputs_flow_into_builder_user_prompt(self):
        # The planner's ``start_inputs`` must be visible to the builder so
        # it can populate ``start.data.variables`` proactively.
        start_inputs = [{"variable": "url", "label": "URL", "type": "text-input"}]
        model = _graph_model(_summary_nodes(), start_inputs=start_inputs)

        _generate(model)

        builder_user_prompt = str(model.messages_by_node["node1"][0][1].content)
        # The Start inputs section must list ``url`` with its declared type.
        assert "Start inputs" in builder_user_prompt
        assert "variable='url'" in builder_user_prompt
        assert "type='text-input'" in builder_user_prompt

    def test_walker_matches_only_placeholders_the_run_time_resolves(self):
        # Dify's run-time placeholder is ``{{#node.var#}}`` (DOUBLE braces, no
        # hyphen in the node id) — see graphon.runtime.variable_pool.VARIABLE_PATTERN.
        refs: set[tuple[str, str]] = set()
        WorkflowGenerator._collect_refs_in_data(
            {
                "prompt_template": [{"text": "{#node1.url#} {{#node-1.url#}}"}, {"text": "Good: {{#node2.text#}}"}],
                "outputs": [{"variable": "out", "value_selector": ["node3", "text", "headline"]}],
            },
            refs,
        )

        assert refs == {("node2", "text")}


class TestWorkflowGeneratorNodeIdHyphens:
    """
    Dify's run-time placeholder regex
    (``graphon.runtime.variable_pool.VARIABLE_PATTERN``) accepts only
    ``[a-zA-Z0-9_]`` in the node-id slot. The builder LLM frequently
    emits ``node-1`` style hyphenated ids — left unfixed, every
    ``{{#node-1.var#}}`` placeholder silently fails to match at run time
    and the literal string survives into the LLM prompt, producing the
    "I got {{#node-1.text#}} back instead of real text" failure mode.

    Postprocess defensively strips hyphens out of every id + cross-
    reference before the rest of the pipeline touches them.
    """

    def test_strips_hyphens_from_every_node_id_and_reference(self):
        outputs = [{"variable": "result", "value_selector": ["node-2", "text"]}]
        nodes = [
            _node("node-1", "start", title="Start", variables=[{**_url_variable(), "variable": "text"}]),
            _prompt_node("node-2", "Translate {{#node-1.text#}} to en, es, fr, de."),
            _node("node-3", "end", title="End", outputs=outputs),
        ]

        graph = _generate(_graph_model(nodes))["graph"]

        assert [n["id"] for n in graph["nodes"]] == ["node1", "node2", "node3"]
        assert [(e["source"], e["target"]) for e in graph["edges"]] == [("node1", "node2"), ("node2", "node3")]
        assert _prompt_text(graph["nodes"][1]) == "Translate {{#node1.text#}} to en, es, fr, de."
        assert _data(graph, "node3")["outputs"][0]["value_selector"] == ["node2", "text"]


class TestWorkflowGeneratorStructuredErrors:
    """
    The runner emits a ``errors: list[WorkflowGenerateErrorDict]`` sibling of
    ``error: str`` so the frontend can map machine-readable codes to localised
    copy and tie failures to specific nodes. These tests pin the codes the
    validator emits for each unhappy path; the FE i18n map (and any consumer
    decoding the envelope) relies on them being stable.
    """

    @staticmethod
    def _codes(*nodes: dict[str, Any], installed_tools: set[tuple[str, str]] | None = None) -> list[str]:
        """Error codes of a generated start -> ``nodes`` -> end chain."""
        model = _graph_model([_node("node1", "start", title="Start"), *nodes, _node("node3", "end", title="End")])
        return [error["code"] for error in _generate(model, installed_tools=installed_tools)["errors"]]

    def test_validator_rejects_dangling_parent_id(self):
        # That would silently render a free-floating node in the canvas at run
        # time; we fail at generation time instead.
        assert "UNKNOWN_NODE_REFERENCE" in self._codes(_node("node2", "llm", title="LLM", parentId="ghostcontainer"))

    def test_validator_rejects_container_without_children(self):
        # An iteration node with no inner children would deadlock at run time.
        # The start marker the generator adds itself does not count as a child.
        nodes = [_node("node1", "start", title="Start"), _node("node2", "iteration", title="Loop")]

        result = _generate(_graph_model([*nodes, _node("node3", "end", title="End")]))

        assert "INVALID_CONTAINER" in [error["code"] for error in result["errors"]]
        assert "no child nodes" in result["error"]

    # ``installed_tools=None`` is the sentinel the service uses when the
    # catalogue build itself failed (e.g. plugin daemon down). We must NOT
    # reject every tool node in that case.
    @pytest.mark.parametrize(("installed_tools", "rejected"), [({("google", "real_search")}, True), (None, False)])
    def test_validator_rejects_unknown_tool_only_with_a_catalogue(self, installed_tools, rejected):
        tool = _node(
            "node2", "tool", title="Search", provider_id="google", provider_name="google", tool_name="fake_search"
        )

        assert ("UNKNOWN_TOOL" in self._codes(tool, installed_tools=installed_tools)) is rejected

    def test_keeps_unresolved_reference_when_source_outputs_are_ambiguous(self):
        outputs = {"summary": {"type": "string"}, "details": {"type": "string"}}
        nodes = [_node("node2", "code", outputs=outputs), _prompt_node("node3", "Look at {{#node2.mystery#}}.")]

        WorkflowGenerator._reconcile_variable_references(nodes=nodes, mode="workflow")

        errors = WorkflowGenerator._collect_unresolved_refs(nodes=nodes, mode="workflow")
        assert errors == [
            {
                "code": "UNRESOLVED_REFERENCE",
                "detail": "Reference {#node2.mystery#} not declared on node 'node2'",
                "node_id": "node2",
            }
        ]

    def test_rejects_undeclared_code_reference_even_with_one_output(self):
        # A sole declared output does not establish what an invented name meant.
        end_outputs = [{"variable": "out", "value_selector": ["node2", "mystery"]}]
        nodes = [
            _node("node1", "start", title="Start"),
            _node("node2", "code", title="Code", outputs={"summary": {"type": "string"}}),
            _prompt_node("node3", "Look at {{#node2.mystery#}}."),
            _node("node4", "end", title="End", outputs=end_outputs),
        ]

        result = _generate(_graph_model(nodes))

        assert [error["code"] for error in result["errors"]] == ["UNRESOLVED_REFERENCE"]
        prompt = _data(result["graph"], "node3")["prompt_template"][0]["text"]
        assert prompt == "Look at {{#node2.mystery#}}."
        assert _data(result["graph"], "node4")["outputs"][0]["value_selector"] == ["node2", "mystery"]

    def test_repairs_http_request_response_reference_to_body(self):
        # HTTP-request nodes expose {body, status_code, headers, files} and never a
        # `response` output, but LLMs routinely wire downstream refs to
        # `{#httpNode.response#}`. The sole-output repair can't help (4 outputs), so
        # without a targeted alias the ref stays unresolved and the whole build fails
        # with an empty graph. Repair `response` -> `body` (the response body).
        nodes = [
            _node("node2", "http-request", title="HTTP", method="get", url="https://example.com"),
            _prompt_node("node3", "Summarize {{#node2.response#}}."),
        ]

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[1]) == "Summarize {{#node2.body#}}."

    def test_keeps_structured_output_reference_unresolved_on_a_real_structured_output_llm(self):
        # An invented name on an LLM node that really has structured output
        # enabled (and a schema) must NOT be guessed away.
        nodes = [
            _llm_node(structured_output_enabled=True, schema_properties={"answer": {"type": "string"}}),
            _prompt_node("node3", "Summarize {{#node2.output#}}."),
        ]

        assert _reconcile(nodes) == [("UNRESOLVED_REFERENCE", "node2")]
        assert _prompt_text(nodes[1]) == "Summarize {{#node2.output#}}."

    def test_planner_json_failure_retries_only_once_then_gives_up(self):
        # Both planner attempts return junk. After the retry exhausts we
        # surface INVALID_JSON in the envelope and do NOT call the builder.
        model_instance = MagicMock()
        model_instance.invoke_llm.side_effect = [
            _llm_result("[]"),  # non-dict on first try
            _llm_result("[]"),  # non-dict on retry — give up
        ]

        result = _generate(model_instance)

        assert [e["code"] for e in result["errors"]] == ["INVALID_JSON"]
        assert result["graph"]["nodes"] == []
        # Exactly TWO calls — no third retry, no builder call.
        assert model_instance.invoke_llm.call_count == 2

    def test_cyclic_builder_output_surfaces_graph_cycle_code(self):
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _node("node2", "llm", title="LLM"),
            _node("node3", "end", title="End", outputs=[]),
        ]
        edges = [("node1", "node2"), ("node2", "node2"), ("node2", "node3")]

        result = _generate(_graph_model(nodes, [{"source": source, "target": target} for source, target in edges]))

        assert [(e["code"], e.get("node_id")) for e in result["errors"]] == [("GRAPH_CYCLE", "node2")]
        assert "itself" in result["error"]

    def test_duplicate_planner_ids_surface_a_schema_error(self):
        nodes = [_node("node1", "start", title="Start"), _node("node1", "end", title="End")]

        result = _generate(_graph_model(nodes))

        assert {e["code"] for e in result["errors"]} == {"INVALID_SCHEMA"}


class TestWorkflowGeneratorFileVariables:
    """The reported bug: a file-input workflow ("takes in a file, extract its
    content, summarize") generated a start node whose file variable lacked the
    required ``allowed_file_types``, so Studio rejected the draft with
    "supported file types is required". The builder now documents the field and
    the postprocessor backfills it as a final safety net."""

    @staticmethod
    def _model() -> _ParallelBuilderModel:
        # The builder declares a file variable but (the bug) omits
        # allowed_file_types / upload methods.
        return _graph_model(
            [
                _node(
                    "node1",
                    "start",
                    title="Start",
                    variables=[{"variable": "doc", "label": "Document", "type": "file"}],
                ),
                _node(
                    "node2",
                    "document-extractor",
                    title="Extract",
                    variable_selector=["node1", "doc"],
                    is_array_file=False,
                ),
                _prompt_node("node3", "Summarize {{#node2.text#}}"),
                _node("node4", "end", title="End", outputs=[{"variable": "out", "value_selector": ["node3", "text"]}]),
            ],
            start_inputs=[{"variable": "doc", "label": "Document", "type": "file"}],
        )

    def test_backfills_allowed_file_types_so_draft_loads(self):
        result = _generate(self._model())

        assert result["error"] == ""
        (doc,) = _data(result["graph"], "node1")["variables"]
        assert doc["type"] == "file"
        # The required field is now present and non-empty — the whole point.
        assert doc["allowed_file_types"]
        assert doc["allowed_file_upload_methods"] == ["local_file", "remote_url"]

    def test_builder_prompt_is_scoped_to_planned_node_types(self):
        model = self._model()

        _generate(model)

        builder_prompt = str(model.messages_by_node["node2"][0][0].content)
        assert "- document-extractor:" in builder_prompt
        # A node builder receives no schema for any other node type.
        assert "- start:" not in builder_prompt
        assert "- if-else:" not in builder_prompt
        assert "- tool" not in builder_prompt

    @pytest.mark.parametrize("extractor", [{"is_array_file": False}, {}], ids=["single-file", "flag-omitted"])
    def test_promotes_mistyped_var_consumed_by_document_extractor(self, extractor: dict[str, bool]):
        # A document-extractor reading a paragraph-typed start var forces it to a file type.
        nodes = [
            _node("s", "start", variables=[{"variable": "doc", "label": "Doc", "type": "paragraph"}]),
            _node("x", "document-extractor", variable_selector=["s", "doc"], **extractor),
        ]
        WorkflowGenerator._normalize_start_file_variables(nodes=nodes)
        doc = nodes[0]["data"]["variables"][0]
        assert doc["type"] == "file"
        assert doc["allowed_file_types"] == ["document"]

    @pytest.mark.parametrize(
        ("variable", "changes"),
        [
            pytest.param(
                {"type": "file", "allowed_file_types": ["custom"], "allowed_file_extensions": []},
                {
                    "allowed_file_types": ["document", "image", "audio", "video"],
                    "allowed_file_upload_methods": ["local_file", "remote_url"],
                },
                id="custom-without-extensions",
            ),
            pytest.param(
                {
                    "type": "file",
                    "allowed_file_types": ["image"],
                    "allowed_file_upload_methods": ["local_file"],
                    "allowed_file_extensions": [],
                },
                {},
                id="valid-file",
            ),
            pytest.param({"type": "text-input"}, {}, id="not-a-file"),
        ],
    )
    def test_only_incomplete_file_variables_are_changed(self, variable, changes):
        nodes = [_node("s", "start", variables=[{"variable": "f", "label": "F", **deepcopy(variable)}])]

        WorkflowGenerator._normalize_start_file_variables(nodes=nodes)

        assert nodes[0]["data"]["variables"] == [{"variable": "f", "label": "F", **variable, **changes}]


class TestWorkflowGeneratorIdSanitization:
    """
    Beyond hyphens: the sanitize pass must handle ANY character the run-time
    placeholder regex rejects (dots, spaces, unicode) and must stay
    collision-safe when stripping makes two ids identical — silently merging
    ``node-1`` and ``node1`` would point every reference at one node.
    """

    def test_collision_between_stripped_and_existing_id_gets_a_suffix(self):
        nodes = [_node("node1", "start", variables=[]), _prompt_node("node-1", "{{#node-1.text#}} and {{#node1.x#}}")]
        edges = [{"id": "e", "source": "node1", "target": "node-1"}]

        WorkflowGenerator._sanitize_node_ids(nodes=nodes, edges=edges)

        ids = [n["id"] for n in nodes]
        assert len(set(ids)) == 2
        assert ids[0] == "node1"
        renamed = ids[1]
        assert renamed != "node1"
        # Edge target follows the rename; references to the untouched sibling
        # stay untouched.
        assert edges[0]["target"] == renamed
        text = nodes[1]["data"]["prompt_template"][0]["text"]
        assert f"{{{{#{renamed}.text#}}}}" in text
        assert "{{#node1.x#}}" in text

    def test_sanitizes_dots_and_spaces(self):
        nodes = [_node("step.one", "start", variables=[]), _prompt_node("step two", "{{#step two.text#}}")]
        edges = [{"id": "e", "source": "step.one", "target": "step two"}]

        WorkflowGenerator._sanitize_node_ids(nodes=nodes, edges=edges)

        assert [n["id"] for n in nodes] == ["stepone", "steptwo"]
        assert (edges[0]["source"], edges[0]["target"]) == ("stepone", "steptwo")
        assert "{{#steptwo.text#}}" in nodes[1]["data"]["prompt_template"][0]["text"]

    def test_id_with_no_valid_characters_gets_a_fallback(self):
        nodes = [
            {"id": "节点", "data": {"type": "start", "variables": []}},
            {"id": "node2", "data": {"type": "end", "outputs": []}},
        ]
        edges = [{"id": "e", "source": "节点", "target": "node2"}]

        WorkflowGenerator._sanitize_node_ids(nodes=nodes, edges=edges)

        new_id = nodes[0]["id"]
        assert new_id
        assert new_id != "节点"
        assert edges[0]["source"] == new_id


class TestWorkflowGeneratorLayeredLayout:
    """
    Top-level layout is computed from topology (longest-path layering), not
    array order: branches that run in parallel share a column and stack in
    lanes, and a join lands to the right of its deepest input.
    """

    @staticmethod
    def _layout(node_types: dict[str, str], edges: list[tuple[str, str]]) -> dict[str, dict[str, float]]:
        nodes = list(starmap(_node, node_types.items()))
        WorkflowGenerator._layout_top_level_nodes(
            nodes=nodes, edges=[{"source": source, "target": target} for source, target in edges]
        )
        return {n["id"]: n["position"] for n in nodes}

    def test_diamond_branches_share_a_column_in_separate_lanes(self):
        pos = self._layout(
            {"start": "start", "branch": "if-else", "a": "llm", "b": "llm", "join": "variable-aggregator"},
            [("start", "branch"), ("branch", "a"), ("branch", "b"), ("a", "join"), ("b", "join")],
        )

        assert pos["start"]["x"] < pos["branch"]["x"] < pos["a"]["x"] < pos["join"]["x"]
        # The two arms share the column but not the lane.
        assert pos["a"]["x"] == pos["b"]["x"]
        assert pos["a"]["y"] != pos["b"]["y"]

    def test_out_of_order_node_array_still_flows_left_to_right(self):
        # Builder emitted the array end-first; topology must win.
        pos = self._layout({"end": "end", "middle": "llm", "start": "start"}, [("start", "middle"), ("middle", "end")])

        assert pos["start"]["x"] < pos["middle"]["x"] < pos["end"]["x"]

    def test_join_lands_right_of_its_deepest_branch(self):
        # start → a → b → join, start → join: BFS depth would put join at 1;
        # longest-path layering must put it at 3.
        pos = self._layout(
            {"start": "start", "a": "llm", "b": "llm", "join": "end"},
            [("start", "a"), ("a", "b"), ("b", "join"), ("start", "join")],
        )

        assert pos["join"]["x"] > pos["b"]["x"] > pos["a"]["x"] > pos["start"]["x"]

    def test_container_children_are_not_repositioned(self):
        inner = {**_node("inner", "llm"), "parentId": "iter", "position": {"x": 60.0, "y": 78.0}}
        nodes = [_node("start", "start"), _node("iter", "iteration"), inner, _node("end", "end")]

        WorkflowGenerator._layout_top_level_nodes(
            nodes=nodes, edges=[{"source": "start", "target": "iter"}, {"source": "iter", "target": "end"}]
        )

        assert inner["position"] == {"x": 60.0, "y": 78.0}

    def test_cycle_members_are_parked_instead_of_hanging(self):
        # A cycle must not hang the layout pass; its members still get a
        # position (validation flags the cycle itself).
        nodes = [_node("start", "start"), _node("a", "llm"), _node("b", "llm")]
        for node in nodes:
            del node["position"]
        edges = [("start", "a"), ("a", "b"), ("b", "a")]

        WorkflowGenerator._layout_top_level_nodes(
            nodes=nodes, edges=[{"source": source, "target": target} for source, target in edges]
        )

        assert all("position" in node for node in nodes)


class TestWorkflowGeneratorStream:
    """``generate_workflow_graph_stream`` yields a ``plan`` event then a ``result`` event."""

    def test_stream_emits_plan_then_result(self):
        start, *others = _summary_nodes()
        nodes = [{**start, "purpose": "User submits URL."}, *others]
        model = _graph_model(nodes, title="URL Summarizer", app_name="Summarizer")

        (plan_name, plan), (result_name, result) = _stream(model)

        assert (plan_name, result_name) == ("plan", "result")
        assert plan["title"] == "URL Summarizer"
        assert plan["app_name"] == "Summarizer"
        assert plan["mode"] == "workflow"
        assert [n["node_type"] for n in plan["nodes"]] == ["start", "llm", "end"]
        assert plan["nodes"][0]["label"] == "Start"
        assert [n["purpose"] for n in plan["nodes"]] == ["User submits URL.", "x", "x"]

        assert result["error"] == ""
        assert result["mode"] == "workflow"
        assert [n["data"]["type"] for n in result["graph"]["nodes"]] == ["start", "llm", "end"]
        # The streaming ``result`` event must equal the blocking return value.
        assert result == _generate(model)

    def test_stream_and_blocking_validation_failures_match(self):
        model = _graph_model(_summary_nodes())

        result = _stream(model, mode="advanced-chat")[-1][1]

        assert "MISSING_TERMINAL" in [error["code"] for error in result["errors"]]
        assert result == _generate(model, mode="advanced-chat")

    def test_stream_planner_failure_emits_only_result(self, monkeypatch):
        from tests.helpers.unit.core.model_fixtures import make_model_instance

        model_instance = make_model_instance(provider="openai", model="gpt-4o")

        def failed(**_kwargs):
            raise RuntimeError("planner exploded")

        monkeypatch.setattr(model_instance, "invoke_llm", failed)

        ((name, result),) = _stream(model_instance)

        assert name == "result"
        assert "planner exploded" in result["error"]
        assert result["graph"]["nodes"] == []
        assert result["mode"] == "workflow"


_PARSED_SCHEMA = {"properties": {"parsed": {"type": "string"}}}


@pytest.mark.parametrize(
    ("data", "variable", "declared"),
    [
        ({"type": "llm"}, "text", True),
        ({"type": "code", "outputs": {"code_var": "str"}}, "code_var", True),
        ({"type": "knowledge-retrieval"}, "result", True),
        ({"type": "http-request"}, "body", True),
        ({"type": "template-transform"}, "output", True),
        ({"type": "parameter-extractor", "parameters": [{"name": "param1"}]}, "param1", True),
        ({"type": "list-operator"}, "first_record", True),
        ({"type": "list-operator"}, "not_an_output", False),
        ({"type": "unknown"}, "anything", False),
        # A tool publishes its fixed envelope plus its output schema properties.
        ({"type": "tool", "output_schema": _PARSED_SCHEMA}, "text", True),
        ({"type": "tool", "output_schema": _PARSED_SCHEMA}, "files", True),
        ({"type": "tool", "output_schema": _PARSED_SCHEMA}, "json", True),
        ({"type": "tool", "output_schema": _PARSED_SCHEMA}, "parsed", True),
        # ESQ1-296 / ESQ1-289: `result` is the reference the model invents.
        ({"type": "tool", "output_schema": _PARSED_SCHEMA}, "result", False),
        # cmd+K safety: a tool we cannot describe keeps today's behaviour.
        ({"type": "tool"}, "anything", True),
        ({"type": "tool", "output_schema": {}}, "anything", True),
    ],
)
def test_declares_variable(data: dict[str, Any], variable: str, declared: bool):
    assert WorkflowGenerator._declares_variable({"data": data}, variable) is declared


def test_tool_result_is_aliased_to_text_without_a_provider_type():
    node = _node("node2", "tool", title="JSON Parse", provider_name="json_process", output_schema=_PARSED_SCHEMA)

    assert WorkflowGenerator._aliased_output(node, "result") == "text"


def test_collect_container_errors_parent_is_not_a_container():
    nodes = [_node("n1", "llm"), _node("n2", "code", parentId="n1")]

    errors = WorkflowGenerator._collect_container_errors(nodes=nodes)

    assert [(error["code"], error.get("node_id")) for error in errors] == [("INVALID_CONTAINER", "n2")]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (_StageJSONError("Planner", "bad"), "INVALID_JSON"),
        (_StageSchemaError("Planner", "bad"), "INVALID_SCHEMA"),
        # Both stage errors are ValueErrors; an ordinary one is a provider failure.
        (ValueError("bad"), "MODEL_ERROR"),
    ],
)
def test_only_stage_errors_map_to_a_response_format_code(error: Exception, code: str):
    assert _stage_error_to_envelope_code(error) == code


def test_collect_container_errors_cycle():
    nodes = [_node("n1", "iteration", parentId="n2"), _node("n2", "iteration", parentId="n1")]

    errors = WorkflowGenerator._collect_container_errors(nodes=nodes)

    assert errors
    assert "Cycle" in errors[0]["detail"]


def test_collect_unknown_tools_reports_a_missing_identity():
    nodes = [
        _node("n1", "tool", provider_id="", tool_name=""),
        _node("n2", "tool", provider_id="p1", tool_name="t1"),
    ]

    errors = WorkflowGenerator._collect_unknown_tools(nodes=nodes, installed_tools={("p1", "t1")})

    assert [(error["code"], error.get("node_id")) for error in errors] == [("UNKNOWN_TOOL", "n1")]
    assert "missing provider" in errors[0]["detail"]


def test_two_node_cycle_is_flagged_once():
    edges = [("start", "a"), ("a", "b"), ("b", "a")]
    graph: GraphDict = {
        "nodes": [],
        "edges": [
            {"id": f"{source}-{target}", "source": source, "target": target, "type": "custom"}
            for source, target in edges
        ],
        "viewport": {"x": 0, "y": 0, "zoom": 0.7},
    }

    errors = WorkflowGenerator._collect_edge_cycle_errors(graph=graph, known_ids={"start", "a", "b"})

    assert [error["code"] for error in errors] == ["GRAPH_CYCLE"]
    assert errors[0]["detail"].endswith("affected nodes: a, b")


class TestKnownCodeToolOutputContract:
    """Printed JSON must not become invented named tool outputs (ENG-1117)."""

    @staticmethod
    def _producer(**overrides) -> dict[str, Any]:
        data = {
            "title": "Code Interpreter",
            "provider_type": "builtin",
            "provider_id": "code",
            "tool_name": "simple_code",
            "output_schema": {},
            "tool_parameters": {"code": {"type": "constant", "value": "private-code-value"}},
        }
        data.update(overrides)
        return _node("node2", "tool", **data)

    @staticmethod
    def _graph(producer, variables=("valid", "items")) -> GraphDict:
        cases = [
            {
                "case_id": branch,
                "logical_operator": "and",
                "conditions": [
                    {"variable_selector": ["node2", variables[0]], "comparison_operator": "is", "value": value}
                ],
            }
            for branch, value in (("valid", "true"), ("invalid", "false"))
        ]
        outputs = [{"variable": variable, "value_selector": ["node2", variable]} for variable in variables]
        return _draft_graph(
            [
                _node("node1", "start", title="Start", variables=[]),
                producer,
                _node("node3", "if-else", title="Validate", cases=cases),
                _node("node4", "end", title="End", outputs=outputs),
            ],
            [
                {"source": "node1", "target": "node2"},
                {"source": "node2", "target": "node3"},
                {"source": "node3", "sourceHandle": "valid", "target": "node4"},
                {"source": "node3", "sourceHandle": "invalid", "target": "node4"},
            ],
        )

    @staticmethod
    def _postprocess_and_validate(graph: GraphDict):
        graph = WorkflowGenerator._postprocess_graph(graph=graph, mode="workflow")
        return graph, WorkflowGenerator._validate_structure(graph=graph, mode="workflow")

    @pytest.mark.parametrize(
        "schema",
        [None, {}, {"properties": {"valid": {"type": "boolean"}, "items": {"type": "array"}}}],
    )
    def test_named_json_fields_stay_unresolved_even_with_forged_node_schema(self, schema):
        graph, errors = self._postprocess_and_validate(self._graph(self._producer(output_schema=schema)))

        assert [(error["code"], error["node_id"]) for error in errors] == [
            ("UNRESOLVED_REFERENCE", "node2"),
            ("UNRESOLVED_REFERENCE", "node2"),
        ]
        for error, variable in zip(errors, ("items", "valid"), strict=True):
            assert f"node2.{variable}" in error["detail"]
            assert "builtin/code/simple_code" in error["detail"]
            assert all(root in error["detail"] for root in ("text", "files", "json"))
            assert "Code" in error["detail"]
            assert "pars" in error["detail"].lower()
            assert "private-code-value" not in error["detail"]
        conditions = graph["nodes"][2]["data"]["cases"]
        assert [case["conditions"][0]["variable_selector"] for case in conditions] == [
            ["node2", "valid"],
            ["node2", "valid"],
        ]
        assert [case["conditions"][0]["value"] for case in conditions] == ["true", "false"]
        assert graph["nodes"][3]["data"]["outputs"][1]["value_selector"] == ["node2", "items"]

    @pytest.mark.parametrize("variables", [("valid", "items"), ("result",)])
    def test_generation_returns_failure_for_the_known_impossible_reference(self, variables):
        graph = self._graph(self._producer(), variables)
        model = _graph_model(graph["nodes"], graph["edges"])

        result = _generate(model, instruction="Validate JSON and uppercase its items")

        assert result["error"]
        assert [error["code"] for error in result["errors"]] == ["UNRESOLVED_REFERENCE"] * len(variables)
        assert result["graph"]["nodes"][2]["data"]["cases"][0]["conditions"][0]["variable_selector"] == [
            "node2",
            variables[0],
        ]

    @pytest.mark.parametrize("padded", [False, True])
    @pytest.mark.parametrize("producer_type", ["simple_code", "boolean", "array[string]"])
    @pytest.mark.parametrize("variable", ["result", "invented"])
    def test_illegal_outputs_are_not_guessed_from_alias_or_sole_declaration(self, producer_type, variable, padded):
        producer = self._producer()
        if producer_type != "simple_code":
            producer["data"] = {
                "type": "code",
                "title": "Typed validation",
                "code_language": "python3",
                "variables": [],
                "code": "def main():\n    return {'actual': " + ("False" if producer_type == "boolean" else "[]") + "}",
                "outputs": {"actual": {"type": producer_type}},
            }
        graph = self._graph(producer, (variable,))
        selector = [" node2 ", f" {variable} "] if padded else ["node2", variable]
        graph["nodes"][3]["data"]["outputs"][0]["value_selector"] = selector
        graph["nodes"][3]["data"]["description"] = "Read {{#node2." + variable + "#}}"

        graph, errors = self._postprocess_and_validate(graph)

        assert [(error["code"], error["node_id"]) for error in errors] == [("UNRESOLVED_REFERENCE", "node2")]
        assert graph["nodes"][2]["data"]["cases"][0]["conditions"][0]["variable_selector"] == ["node2", variable]
        assert graph["nodes"][3]["data"]["outputs"][0]["value_selector"] == selector
        assert graph["nodes"][3]["data"]["description"] == "Read {{#node2." + variable + "#}}"

    @pytest.mark.parametrize(
        "identity",
        [
            {"provider_type": "api"},
            {"provider_type": None},
            {"provider_id": "other", "provider_name": "code"},
            {"tool_name": "other"},
        ],
    )
    def test_other_schema_less_tool_identities_keep_dynamic_output_compatibility(self, identity):
        graph, errors = self._postprocess_and_validate(self._graph(self._producer(**identity)))

        assert errors == []
        assert graph["nodes"][3]["data"]["outputs"][0]["value_selector"] == ["node2", "valid"]

    @pytest.mark.parametrize("declared", [True, False])
    def test_other_tool_result_declaration_and_unambiguous_alias_remain_compatible(self, declared):
        producer = self._producer(
            provider_id="other",
            output_schema={"properties": {"result" if declared else "parsed": {"type": "string"}}},
        )
        graph, errors = self._postprocess_and_validate(self._graph(producer, ("result",)))

        assert errors == []
        assert graph["nodes"][3]["data"]["outputs"][0]["value_selector"] == [
            "node2",
            "result" if declared else "text",
        ]

    @pytest.mark.parametrize("boolean_output", ["valid", "result"])
    def test_native_code_declared_boolean_and_array_outputs_are_accepted(self, boolean_output):
        producer = {
            "id": "node2",
            "data": {
                "type": "code",
                "title": "Typed validation",
                "code_language": "python3",
                "variables": [],
                "code": "def main() -> dict:\n    return {" + repr(boolean_output) + ": False, 'items': []}",
                "outputs": {boolean_output: {"type": "boolean"}, "items": {"type": "array[string]"}},
            },
        }
        graph = self._graph(producer, (boolean_output, "items"))
        for case in graph["nodes"][2]["data"]["cases"]:
            case["conditions"][0].update(varType="boolean", value=case["case_id"] == "valid")
        graph, errors = self._postprocess_and_validate(graph)

        assert errors == []
        assert graph["nodes"][2]["data"]["cases"][0]["conditions"][0]["variable_selector"] == ["node2", boolean_output]
        assert graph["nodes"][3]["data"]["outputs"][1]["value_selector"] == ["node2", "items"]

    def test_known_scalar_text_placeholder_cannot_expose_json_fields(self):
        graph = self._graph(self._producer(), ("text",))
        graph["nodes"][3]["data"]["description"] = "{{#node2.text.valid#}}"
        _, errors = self._postprocess_and_validate(graph)

        assert [error["code"] for error in errors] == ["UNRESOLVED_REFERENCE"]
        assert "node2.text.valid" in errors[0]["detail"]

    def test_arbitrary_three_string_data_remains_untouched(self):
        graph = self._graph(self._producer(), ("text",))
        graph["nodes"][3]["data"]["tags"] = ["node2", "text", "valid"]
        graph, errors = self._postprocess_and_validate(graph)

        assert errors == []
        assert graph["nodes"][3]["data"]["tags"] == ["node2", "text", "valid"]


_INVENTED_STRUCTURED_OUTPUT_NAMES = (
    "__structured_output__",
    "__structured_output",
    "structured_output",
    "output",
    "result",
)


def _llm_node(node_id="node2", *, structured_output_enabled=None, schema_properties=None):
    """Build a raw graph ``llm`` node dict. ``structured_output_enabled=None``
    means the key is omitted entirely (never planned). ``structured_output_enabled``
    is the only key real graph data ever carries: it's the wire/JSON key
    graphon's ``LLMNodeData`` serialises, while ``structured_output_switch_on``
    is only that field's internal Python attribute name and is never a dict
    key (see ``test_node_factory.py::test_create_node_passes_alias_preserving_llm_data_to_constructor``,
    which asserts ``"structured_output_switch_on" not in data``)."""
    data: dict[str, Any] = {}
    if structured_output_enabled is not None:
        data["structured_output_enabled"] = structured_output_enabled
    if schema_properties is not None:
        data["structured_output"] = {"schema": {"properties": schema_properties}}
    return _prompt_node(node_id, "hi", **data)


@pytest.mark.parametrize(
    ("structured_output_enabled", "schema_properties", "expected"),
    [
        # No structured-output key at all: the node's only real output is ``text``.
        (None, None, "text"),
        # The enable flag, not just schema presence, decides schema-less-ness:
        # a disabled node with a leftover schema still publishes only ``text``.
        (False, {"answer": {"type": "string"}}, "text"),
        # A real structured-output node may mean one of these names as an
        # actual schema property; the alias must not paper over that.
        (True, {"answer": {"type": "string"}}, None),
    ],
)
@pytest.mark.parametrize("invented_name", _INVENTED_STRUCTURED_OUTPUT_NAMES)
def test_invented_structured_output_name_aliases_to_text_only_on_a_schemaless_llm(
    invented_name, structured_output_enabled, schema_properties, expected
):
    node = _llm_node(structured_output_enabled=structured_output_enabled, schema_properties=schema_properties)

    assert WorkflowGenerator._aliased_output(node, invented_name) == expected


class TestLlmNodeDeclaresTheEngineOutputs:
    """B2: what an ``llm`` node really exposes is what graphon publishes.

    ``LLMNode._build_run_outputs`` (graphon nodes/llm/node.py ~721-740) ALWAYS
    sets ``text`` / ``reasoning_content`` / ``usage`` / ``finish_reason``, adds
    ``files`` when the node saved any, and adds ``structured_output`` -- an
    OBJECT, addressed as ``{{#<id>.structured_output.<field>#}}`` -- only when
    structured output is enabled with a schema. A schema property is never a
    top-level output, so the old flat ``<llm>.<property>`` acceptance said yes
    to a reference the engine can never resolve.
    """

    _SCHEMA = {"answer": {"type": "string"}}

    def test_structured_output_is_declared_only_when_really_enabled_with_a_schema(self):
        real = _llm_node(structured_output_enabled=True, schema_properties=self._SCHEMA)

        assert WorkflowGenerator._declares_variable(real, "structured_output") is True
        # The walker hands us the whole dotted tail of a 3-segment
        # placeholder, which is how the engine addresses a schema field.
        assert WorkflowGenerator._declares_variable(real, "structured_output.answer") is True

        # Never planned, flag off with a leftover schema, or enabled with no
        # schema: no structured_output output exists on any of them.
        assert WorkflowGenerator._declares_variable(_llm_node(), "structured_output") is False
        assert (
            WorkflowGenerator._declares_variable(
                _llm_node(structured_output_enabled=False, schema_properties=self._SCHEMA), "structured_output"
            )
            is False
        )
        assert (
            WorkflowGenerator._declares_variable(_llm_node(structured_output_enabled=True), "structured_output")
            is False
        )

    @pytest.mark.parametrize("name", ["presentation", "__structured_output__"])
    def test_an_invented_name_on_a_drifted_node_is_repaired_end_to_end(self, name: str):
        nodes = [_llm_node(schema_properties=self._SCHEMA), _prompt_node("node3", f"Use {{{{#node2.{name}#}}}}.")]

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[1]) == "Use {{#node2.text#}}."

    @classmethod
    def _graph_referencing(cls, selector: list[str], *, enabled: bool | None = True) -> GraphDict:
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _llm_node("node2", structured_output_enabled=enabled, schema_properties=cls._SCHEMA),
            _node("node3", "end", title="End", outputs=[{"variable": "out", "value_selector": selector}]),
        ]
        edges = [{"source": "node1", "target": "node2"}, {"source": "node2", "target": "node3"}]
        return _draft_graph(nodes, edges)

    def test_a_structured_output_shaped_tag_on_a_code_node_is_not_rewritten(self):
        """The damage the ``llm`` gate prevents is the REWRITE, not the report:
        this tag used to be collapsed to ``["n2", "a"]`` against the code
        node's sole output, silently editing data. It is now left exactly as
        written and reported, which is loud and recoverable."""
        nodes = [
            _node("n2", "code", title="Code", outputs={"a": {"type": "string"}}),
            _node("n3", "end", title="End", tags=["n2", "structured_output", "x"], outputs=[]),
        ]

        assert _reconcile(nodes) == [("UNRESOLVED_REFERENCE", "n2")]
        assert nodes[1]["data"]["tags"] == ["n2", "structured_output", "x"]

    def test_a_structured_output_selector_resolves_on_a_real_structured_output_node(self):
        graph = self._graph_referencing(["node2", "structured_output", "answer"])

        assert WorkflowGenerator._validate_structure(graph=graph, mode="workflow") == []

    # Flag never turned on, schema left behind: the node produces `text` only,
    # so the selector is rewritten to it -- exactly what happens to
    # `{{#node2.structured_output.answer#}}`. Padded segments are repaired too.
    @pytest.mark.parametrize(
        "selector", [["node2", "structured_output", "answer"], ["node2 ", " structured_output", "answer "]]
    )
    def test_a_structured_output_selector_on_a_drifted_llm_is_repaired_like_the_placeholder(self, selector):
        graph = self._graph_referencing(selector, enabled=None)
        nodes: Any = graph["nodes"]

        assert _reconcile(nodes) == []
        assert _data(graph, "node3")["outputs"][0]["value_selector"] == ["node2", "text"]

    @pytest.mark.parametrize(
        "consumer",
        [
            _node("node2", "end", outputs=[{"variable": "out", "value_selector": ["node1", "structured_output", "x"]}]),
            _prompt_node("node2", "Use {{#node1.structured_output.x#}}"),
        ],
        ids=["selector", "placeholder"],
    )
    def test_a_dotted_reference_to_the_start_node_is_never_injected_as_an_input(self, consumer: dict[str, Any]):
        """Widening the walker to dotted names made this reachable from a
        selector too: a start node cannot carry a variable called
        ``structured_output.answer`` -- the run-time grammar has no dot inside
        a segment -- so injecting it would add a form input that can never
        resolve. And the root names nothing the start node declares, so there
        is nothing to repair it to: report it.

        The START-NODE shape specifically. A start node is never an ``llm``, so
        gating the 3-element harvest on the target's type made this selector
        vanish from validation entirely."""
        nodes = [_node("node1", "start", title="Start", variables=[]), deepcopy(consumer)]

        assert _reconcile(nodes) == [("UNRESOLVED_REFERENCE", "node1")]
        assert nodes[0]["data"]["variables"] == []
        assert nodes[1] == consumer

    def test_validate_structure_rejects_a_flat_schema_property_reference(self):
        """This used to be accepted, so a graph referencing ``{{#node2.answer#}}``
        saved clean and failed at run time. It is now a loud generation failure."""
        errors = WorkflowGenerator._validate_structure(
            graph=self._graph_referencing(["node2", "answer"]), mode="workflow"
        )

        assert [(e["code"], e.get("node_id")) for e in errors] == [("UNRESOLVED_REFERENCE", "node2")]


class TestAnIterationPublishesItemAndIndex:
    """Live-verification defect (FINDINGS.md B8), verified against graphon.

    ``IterationNode._create_graph_engine`` (nodes/iteration/iteration_node.py
    :827-828) adds ``[<node_id>, "index"]`` and ``[<node_id>, "item"]`` to a
    DEEP COPY of the pool that only the child engine sees, so those two names
    resolve for a node INSIDE the iteration. The node's own result publishes
    ``outputs={"output": flattened_outputs}`` (:551, :565, :631), which is what
    a consumer outside reads.

    ``_declares_variable`` accepted ``output`` only, so a CORRECT
    ``{{#node4.item#}}`` was treated as unresolved and silently rewritten to
    ``{{#node4.output#}}`` -- the container's whole array instead of this
    item's value. It fired on 9 of 9 live attempts. Silently rewriting a
    reference the engine resolves is the one thing the repair path must never
    do; it is worse than the loud failure it replaces.

    A ``loop`` is NOT the same shape: it publishes each declared
    ``loop_variables[].label`` into the MAIN pool
    (nodes/loop/loop_node.py:279-286, visible inside and out) and reports
    ``loop_round`` plus those labels as its outputs (:489-492). It never
    publishes ``item`` or ``index``.
    """

    @staticmethod
    def _iteration_graph(reference: str) -> list[dict[str, Any]]:
        return [
            _node("node1", "start", title="Start", variables=[{"variable": "slides", "type": "paragraph"}]),
            _node(
                "node4",
                "iteration",
                title="Per Slide",
                iterator_selector=["node1", "slides"],
                output_selector=["node5", "text"],
                start_node_id="node4start",
            ),
            {**_prompt_node("node5", f"Write {reference}"), "parentId": "node4"},
        ]

    @pytest.mark.parametrize("published", ["item", "index", "output"])
    def test_a_real_iteration_output_survives_the_repair_path_untouched(self, published: str):
        nodes = self._iteration_graph(f"{{{{#node4.{published}#}}}}")

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[2]) == f"Write {{{{#node4.{published}#}}}}"

    def test_an_invented_name_on_an_iteration_is_reported_not_guessed(self):
        """An iteration exposes THREE names now, so it no longer has a "sole
        declared output" to fall back on -- guessing ``output`` is exactly the
        "which value did the workflow mean?" the repairer refuses to answer
        everywhere else. Reported instead."""
        nodes = self._iteration_graph("{{#node4.slide#}}")

        assert _reconcile(nodes) == [("UNRESOLVED_REFERENCE", "node4")]
        assert _prompt_text(nodes[2]) == "Write {{#node4.slide#}}"

    @pytest.mark.parametrize("published", ["tally", "loop_round", "summary"])
    def test_a_real_loop_output_survives_the_repair_path_untouched(self, published: str):
        # A declared loop variable's label, the engine's own ``loop_round``,
        # and a configured ``outputs`` key -- none of them ``item`` / ``index``.
        loop_variables = [{"label": "tally", "var_type": "number", "value_type": "constant", "value": 0}]
        nodes = [
            _node("node5", "loop", loop_count=5, loop_variables=loop_variables, outputs={"summary": None}),
            {**_prompt_node("node6", f"Use {{{{#node5.{published}#}}}}"), "parentId": "node5"},
        ]

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[1]) == f"Use {{{{#node5.{published}#}}}}"

    def test_a_non_container_node_still_has_its_invented_name_repaired(self):
        # Regression guard for dropping the container types from
        # ``_sole_declared_variable``: every OTHER single-output type keeps the
        # rewrite it has always had.
        nodes = [
            _node("node1", "template-transform", title="T", template="hi"),
            _prompt_node("node2", "Use {{#node1.rendered#}}"),
        ]

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[1]) == "Use {{#node1.output#}}"


class TestReferenceRepairDoesNotDependOnWalkOrder:
    """``_reconcile_variable_references`` MUTATES the start node's declarations
    while it walks, and the dotted-reference repair READS them ("is the root a
    declared input?"), so the walk order decided the outcome. The harvest is a
    ``set`` of string tuples, so the order was ``PYTHONHASHSEED``: on a graph
    carrying both ``{{#node1.docs#}}`` and ``{{#node1.docs.url#}}`` with
    ``docs`` undeclared, seeds 0-6 repaired the dotted form and 7-9 returned
    UNRESOLVED_REFERENCE -- the exact cmd+K abort the repair exists to remove,
    arriving at random, which is worse than the deterministic bug it replaced.

    The fix is structural, not a sort: missing start INPUTS are declared in a
    first pass, and only then does a second pass evaluate dotted roots against
    the completed declarations. These tests drive the order explicitly rather
    than hoping for a lucky seed, so they fail if either pass is folded back
    into the other.
    """

    _REFS = [("node1", "docs"), ("node1", "docs.url")]

    @pytest.mark.parametrize("order", sorted(permutations(_REFS)))
    def test_every_walk_order_produces_the_same_repair(self, order: tuple[tuple[str, str], ...]):
        """Exhaustive over both orders the set could have yielded."""
        nodes = [
            _node("node1", "start", title="Start", variables=[]),
            _prompt_node("node2", "Read {{#node1.docs.url#}} and {{#node1.docs#}}"),
        ]

        with patch.object(WorkflowGenerator, "_ordered_refs", classmethod(lambda _cls, _nodes: list(order))):
            WorkflowGenerator._reconcile_variable_references(nodes=nodes, mode="workflow")

        assert nodes[1]["data"]["prompt_template"][0]["text"] == "Read {{#node1.docs#}} and {{#node1.docs#}}"
        assert [v["variable"] for v in nodes[0]["data"]["variables"]] == ["docs"]
        # Unpatched: the real walk must agree with every driven one.
        assert WorkflowGenerator._collect_unresolved_refs(nodes=nodes, mode="workflow") == []

    def test_the_reported_errors_come_out_in_a_stable_order(self):
        # ``_collect_unresolved_refs`` builds a user-visible list; a set would
        # shuffle it per process and make the failure card non-reproducible.
        nodes = [_prompt_node("node2", "{{#zz.b#}} {{#aa.b#}} {{#aa.a#}}")]

        errors = WorkflowGenerator._collect_unresolved_refs(nodes=nodes, mode="workflow")

        assert [e["node_id"] for e in errors] == ["aa", "aa", "zz"]
        assert "aa.a" in errors[0]["detail"]
        assert "aa.b" in errors[1]["detail"]


class TestDottedReferencesResolveByTheirRoot:
    """A dotted reference is a path INTO an output, so it is validated by its
    ROOT segment — the engine owns the depth.

    ``VariablePool.get`` (graphon runtime/variable_pool.py ~211-231) resolves a
    selector longer than 2 segments against the SEGMENT it found: a
    ``FileSegment`` through ``_get_file_attribute_segment`` (the
    ``FileAttribute`` set: type / size / name / mime_type / transfer_method /
    url / extension / related_id), anything else through
    ``_get_nested_segment``, which walks a mapping's keys. So a ``file`` start
    variable's ``{{#node1.doc.url#}}`` is engine-valid and must not be reported.
    """

    # ``file`` and ``json_object`` are the two start types the pool CAN
    # traverse. ``ArrayFileSegment`` is not a ``FileSegment`` and a text input is
    # a string, so those dotted forms would render as their own literal text at
    # run time: the root form resolves, so they are repaired to it instead of
    # aborting a generation that cmd+K never retries. A root that names nothing
    # has no value to fall back to and stays reported.
    @pytest.mark.parametrize(
        ("name", "input_type", "reference", "repaired", "errors"),
        [
            ("docs", "file-list", "docs.url", "docs", []),
            ("topic", "text-input", "topic.url", "topic", []),
            ("doc", "file", "doc.url", "doc.url", []),
            ("payload", "json_object", "payload.id", "payload.id", []),
            ("topic", "text-input", "missing.url", "missing.url", [("UNRESOLVED_REFERENCE", "node1")]),
        ],
    )
    def test_a_dotted_start_reference_is_kept_repaired_or_reported(self, name, input_type, reference, repaired, errors):
        nodes = [
            _node("node1", "start", title="Start", variables=[{"variable": name, "label": name, "type": input_type}]),
            _prompt_node("node2", f"Use {{{{#node1.{reference}#}}}}"),
        ]

        assert _reconcile(nodes) == errors
        assert _prompt_text(nodes[1]) == f"Use {{{{#node1.{repaired}#}}}}"
        # A dotted name is NEVER added to the start node: the run-time grammar
        # has no dot inside a segment, so such a form field can never resolve.
        assert [v["variable"] for v in nodes[0]["data"]["variables"]] == [name]

    def test_file_url_and_name_references_in_one_prompt_are_kept(self):
        text = "Read {{#node1.doc.url#}} named {{#node1.doc.name#}}"
        nodes = [
            _node("node1", "start", title="Start", variables=[{"variable": "doc", "label": "doc", "type": "file"}]),
            _prompt_node("node2", text),
        ]

        assert _reconcile(nodes) == []
        assert _prompt_text(nodes[1]) == text
        assert [v["variable"] for v in nodes[0]["data"]["variables"]] == ["doc"]

    def test_an_object_output_named_structured_output_is_addressed_not_repaired(self):
        """The 3-element harvest is type-blind, so a code node whose declared
        output IS an object called ``structured_output`` used to have its
        perfectly valid selector rewritten to the object itself."""
        selector = ["node2", "structured_output", "headline"]
        nodes = [
            _node("node2", "code", outputs={"structured_output": {"type": "object", "children": None}}),
            _node("node3", "end", outputs=[{"variable": "out", "value_selector": list(selector)}]),
        ]

        assert _reconcile(nodes) == []
        assert nodes[1]["data"]["outputs"][0]["value_selector"] == selector


class TestPostprocessGraphNormalizers:
    """The shared postprocess applies the pure ``services.workflow_generation.graph_normalizers``
    so cmd+K ``/create`` / ``/refine`` and the Builder heal the same defects the
    same way. Driven by the REAL ESQ1-303 dev draft (value 60, invented
    handles) and the REAL ESQ1-302 http-request node (body items without type)."""

    _FIXTURES = __import__("pathlib").Path(__file__).resolve().parents[2] / "core/workflow/fixtures"

    def _esq1_303(self) -> GraphDict:
        return json.loads((self._FIXTURES / "esq1_303_draft_graph.json").read_text(encoding="utf-8"))

    def test_postprocess_heals_the_esq1_303_draft(self):
        graph = self._esq1_303()

        out = WorkflowGenerator._postprocess_graph(graph=graph, mode="workflow")

        node2 = next(n for n in out["nodes"] if n["id"] == "node2")
        condition = node2["data"]["cases"][0]["conditions"][0]
        assert condition["value"] == "60"  # was the JSON number 60: graphon refused to start
        assert condition["varType"] == "number"  # ``score`` is a number start variable
        by_target = {e["target"]: e["sourceHandle"] for e in out["edges"] if e["source"] == "node2"}
        assert by_target == {"node3": "true", "node4": "false"}  # was score_equals_60 / else
        # edge ids are derived from the REPAIRED handles
        assert {e["id"] for e in out["edges"] if e["source"] == "node2"} == {
            "node2-true-node3-target",
            "node2-false-node4-target",
        }

    def test_postprocess_fills_the_esq1_302_body_item_types_but_does_not_collapse_items(self):
        items = [
            {"value": "{{#node3.text#}}", "key": "slides"},
            {"value": "{{#node1.output_filename#}}", "key": "filename"},
        ]
        http = _node("node4", "http-request", title="Call PPT API", body={"type": "json", "data": deepcopy(items)})
        graph = _draft_graph([_node("node1", "start", title="Start", variables=[]), http], [])

        out = WorkflowGenerator._postprocess_graph(graph=graph, mode="workflow")

        # two items stay two items -- the validator rejects, nothing guesses
        assert _data(out, "node4")["body"]["data"] == [{**item, "type": "text"} for item in items]


@pytest.mark.parametrize(
    ("class_ids", "edges", "expected"),
    [
        (["1", "2"], [{"source": "qc", "target": "a"}, {"source": "qc", "target": "b"}], ["1", "2"]),
        (["c1"], [{"source": "qc", "target": "a", "sourceHandle": ""}], ["c1"]),
    ],
)
def test_question_classifier_edges_without_a_handle_get_class_ids(
    class_ids: list[str], edges: list[dict[str, Any]], expected: list[str]
):
    edges = deepcopy(edges)
    classes = [{"id": class_id, "name": class_id} for class_id in class_ids]

    WorkflowGenerator._repair_branch_edge_handles(
        nodes=[_node("qc", "question-classifier", classes=classes)], edges=edges
    )

    assert [edge["sourceHandle"] for edge in edges] == expected


@pytest.mark.parametrize(
    ("node_type", "handles", "expected"),
    [
        ("if-else", ["source", None], ["true", "false"]),
        ("if-else", ["true", "source"], ["true", "false"]),
        # Three default edges, only two free handles: guessing could swap the arms.
        ("if-else", ["source", "source", "source"], ["source", "source", "source"]),
        ("llm", ["source"], ["source"]),
    ],
)
def test_default_edge_handles_are_repaired_only_when_unambiguous(
    node_type: str, handles: list[str | None], expected: list[str]
):
    branch = _node("branch", node_type, cases=[{"case_id": "true", "conditions": []}])
    edges: list[dict[str, Any]] = [
        {"source": "branch", "target": f"n{index}", **({} if handle is None else {"sourceHandle": handle})}
        for index, handle in enumerate(handles)
    ]

    WorkflowGenerator._repair_branch_edge_handles(nodes=[branch], edges=edges)

    assert [edge["sourceHandle"] for edge in edges] == expected


class TestValidateStructureBranchHandlesAndHttpBodies:
    """Fail-closed structural checks for two defects that used to reach the
    canvas silently: an edge leaving a branch node on a handle the node does not
    declare (ESQ1-303 -- the run "succeeds" with every arm skipped) and a
    json / raw-text / binary http-request body with a number of items other
    than one (ESQ1-302 -- rejected by the executor at run time).

    Both change what cmd+K /create and /refine return: a graph that used to
    come back clean now comes back with a structured error."""

    @staticmethod
    def _errors(node: dict[str, Any], edges: list[dict[str, Any]], code: str) -> list[dict[str, Any]]:
        nodes = [_node("node1", "start", variables=[]), node, _node("node6", "end", outputs=[])]
        graph = _draft_graph(nodes, edges)
        errors = WorkflowGenerator._validate_structure(graph=graph, mode="workflow")
        return [dict(error) for error in errors if error["code"] == code]

    def test_an_unrepairable_branch_handle_is_an_invalid_branch_handle_error_naming_the_node(self):
        branch = _node("node2", "if-else", cases=[{"case_id": "true", "logical_operator": "and", "conditions": []}])
        # "pass" / "fail": no alias, both unknown -- postprocess must NOT guess,
        # so the validator must reject.
        edges = [
            {"source": "node1", "target": "node2", "sourceHandle": "source"},
            {"source": "node2", "target": "node6", "sourceHandle": "pass"},
            {"source": "node2", "target": "node6", "sourceHandle": "fail"},
        ]

        branch_errors = self._errors(branch, edges, "INVALID_BRANCH_HANDLE")

        assert len(branch_errors) == 2
        assert all(e["node_id"] == "node2" for e in branch_errors)
        assert "'pass'" in branch_errors[0]["detail"]
        assert "['true', 'false']" in branch_errors[0]["detail"]

    def test_the_esq1_302_json_body_is_an_invalid_http_body_error_naming_the_node(self):
        items = [{"type": "text", "value": "a", "key": "slides"}, {"type": "text", "value": "b", "key": "filename"}]
        http = _node("node4", "http-request", title="Call PPT API", body={"type": "json", "data": items})
        edges = [{"source": "node1", "target": "node4"}, {"source": "node4", "target": "node6"}]

        body_errors = self._errors(http, edges, "INVALID_HTTP_BODY")

        assert len(body_errors) == 1
        assert body_errors[0]["node_id"] == "node4"
        assert "exactly one item" in body_errors[0]["detail"]


class TestNativeHttpResponseReferences:
    """HTTP aliases repair the response body without guessing among its four outputs."""

    @staticmethod
    def _nodes(variable: str, reference_form: str) -> list[dict[str, Any]]:
        if reference_form == "placeholder":
            consumer = _prompt_node("consumer", "Read {{#http." + variable + "#}}.")
        else:
            consumer = _node("consumer", "end", outputs=[{"variable": "result", "value_selector": ["http", variable]}])
        return [_node("http", "http-request", version="1", method="get", url="https://example.com"), consumer]

    @pytest.mark.parametrize(
        ("variable", "errors"),
        [
            ("body", []),
            ("status_code", []),
            ("payload", [("UNRESOLVED_REFERENCE", "http")]),
            ("result", [("UNRESOLVED_REFERENCE", "http")]),
            ("http_response_body.item", [("UNRESOLVED_REFERENCE", "http")]),
        ],
    )
    @pytest.mark.parametrize("reference_form", ["placeholder", "selector"])
    def test_references_other_than_the_exact_aliases_are_never_rewritten(self, variable, errors, reference_form):
        nodes = self._nodes(variable, reference_form)
        original = deepcopy(nodes)

        assert _reconcile(nodes) == errors
        assert nodes == original


class TestNativeHttpStatusComparisonValidation:
    """Graphon HTTP v1 emits numeric status_code; is/is not accepts string or boolean.

    The rejection holds whatever varType the builder authored. Unrelated or
    unknown producers retain their existing comparison behavior.
    """

    @staticmethod
    def _graph(
        producer_data: dict[str, Any], selector: list[str], var_type: str, value: str, comparison_operator: str
    ) -> GraphDict:
        condition = {
            "id": "status-condition",
            "variable_selector": selector,
            "varType": var_type,
            "comparison_operator": comparison_operator,
            "value": value,
        }
        cases = [{"case_id": "true", "logical_operator": "and", "conditions": [condition]}]
        return _draft_graph(
            [
                _node("start", "start", variables=[]),
                {**_node("http", "http-request"), "data": deepcopy(producer_data)},
                _node("check-status", "if-else", title="Check status", cases=cases),
                _node("end", "end", outputs=[]),
            ],
            [
                {"source": "start", "target": "http"},
                {"source": "http", "target": "check-status"},
                {"source": "check-status", "target": "end", "sourceHandle": "true"},
                {"source": "check-status", "target": "end", "sourceHandle": "false"},
            ],
        )

    @pytest.mark.parametrize("comparison_operator", ["is", "is not"])
    @pytest.mark.parametrize("var_type", ["number", "string"])
    def test_string_operator_on_native_http_status_is_a_numeric_operator_schema_error(
        self, comparison_operator: str, var_type: str
    ):
        producer = {"type": "http-request", "version": "1"}
        graph = self._graph(producer, ["http", "status_code"], var_type, "200", comparison_operator)

        errors = WorkflowGenerator._validate_structure(graph=graph, mode="workflow")

        assert [(error["code"], error.get("node_id")) for error in errors] == [("INVALID_SCHEMA", "check-status")]
        assert "status_code" in errors[0]["detail"]
        assert "number" in errors[0]["detail"]

    @pytest.mark.parametrize(
        ("producer_data", "selector", "var_type", "value"),
        [
            pytest.param(
                {"type": "http-request", "version": "1"}, ["http", "body"], "string", "200", id="http-body-string"
            ),
            pytest.param(
                {"type": "code", "outputs": {"status_code": {"type": "string"}}},
                ["http", "status_code"],
                "string",
                "200",
                id="code-string-status",
            ),
            pytest.param(
                {"type": "code", "outputs": {"ready": {"type": "boolean"}}},
                ["http", "ready"],
                "boolean",
                "true",
                id="code-boolean",
            ),
            pytest.param(
                {"type": "tool", "provider_type": "builtin", "provider_id": "custom", "tool_name": "fetch"},
                ["http", "status_code"],
                "string",
                "200",
                id="unknown-tool-status",
            ),
            pytest.param(
                {"type": "http-request", "version": "future"},
                ["http", "status_code"],
                "string",
                "200",
                id="unknown-http-version",
            ),
            pytest.param(
                {"type": "http-request", "version": "1"},
                ["http", "status_code", "detail"],
                "string",
                "200",
                id="nested-http-selector",
            ),
        ],
    )
    @pytest.mark.parametrize("comparison_operator", ["is", "is not"])
    def test_string_operator_outside_direct_native_http_status_keeps_existing_behavior(
        self, producer_data, selector, var_type, value, comparison_operator
    ):
        graph = self._graph(producer_data, selector, var_type, value, comparison_operator)

        assert WorkflowGenerator._validate_structure(graph=graph, mode="workflow") == []


class TestAJsonSchemaArrayIsNotAValueSelector:
    """Live-verification defect (docs/superpowers/triage/live-verify-2026-09-22/FINDINGS.md).

    The walker read ANY two-element list of strings as a
    ``["node_id", "variable"]`` selector. Once the llm snippet started teaching
    structured output, an ordinary JSON Schema reached the walker for the first
    time, and its ``required: ["content", "speaker_notes"]`` was harvested as a
    reference to a node called ``content`` -- aborting the whole generation
    with ``UNKNOWN_NODE_REFERENCE: points at unknown node 'content'``. Arity 2
    is the entire trigger: one name or three names harvest nothing.
    ``enum: ["formal", "casual"]`` and ``type: ["string", "null"]`` are exposed
    the same way, which is why the fix is on the keywords and the
    ``structured_output`` subtree, not on ``required`` alone.
    """

    @staticmethod
    def _llm_with_schema(prompt: str, *names: str) -> dict[str, Any]:
        schema = {"type": "object", "properties": {name: {"type": "string"} for name in names}, "required": list(names)}
        return _prompt_node("node3", prompt, structured_output_enabled=True, structured_output={"schema": schema})

    def test_a_genuine_selector_in_the_same_node_is_still_harvested(self):
        """THE regression guard. The exclusion must remove the false positive
        and nothing else -- a real ``[node_id, variable]`` selector sitting
        beside the schema has to stay visible to the walker, and stay
        validated. An exclusion that swallowed real references would quietly
        undo the walker's whole job."""
        node = self._llm_with_schema("Write about {{#node1.topic#}}", "content", "speaker_notes")
        node["data"]["vision"] = {"configs": {"variable_selector": ["node2", "image"]}}
        node["data"]["context"] = {"variable_selector": ["node2", "chunks"]}

        refs: set[tuple[str, str]] = set()
        WorkflowGenerator._collect_refs_in_data(node["data"], refs)
        assert refs == {("node1", "topic"), ("node2", "image"), ("node2", "chunks")}

        # …and still VALIDATED: pointing at a node that does not exist is
        # still an error, so the exclusion has not blinded the validator.
        errors = WorkflowGenerator._collect_unresolved_refs(nodes=[node], mode="workflow")
        assert {e["code"] for e in errors} == {"UNKNOWN_NODE_REFERENCE"}
        assert {e["node_id"] for e in errors} == {"node1", "node2"}

    def test_the_production_error_string_is_gone_from_a_whole_graph(self):
        """The byte-for-byte failure from the live run:
        ``Reference {#bullet_content.speaker_notes#} points at unknown node
        'bullet_content'``."""
        outputs = [{"variable": "r", "value_selector": ["node3", "structured_output", "bullet_content"]}]
        nodes = [
            _node("node1", "start", title="Start", variables=[{"variable": "topic", "type": "paragraph"}]),
            self._llm_with_schema("Write slide {{#node1.topic#}}", "bullet_content", "speaker_notes"),
            _node("node9", "end", title="End", outputs=outputs),
        ]
        edges = [{"source": "node1", "target": "node3"}, {"source": "node3", "target": "node9"}]

        errors = WorkflowGenerator._validate_structure(graph=_draft_graph(nodes, edges), mode="workflow")

        assert errors == []


class TestContainerMarkerOwnership:
    @pytest.mark.parametrize("marker_type", ["iteration-start", "loop-start"])
    def test_planner_cannot_own_container_start_markers(self, marker_type):
        parsed = {
            "nodes": [
                {"id": "container", "node_type": "loop"},
                {"id": "entry", "node_type": marker_type, "config": {"secret": "private-marker-config"}},
            ],
            "edges": [{"source": "container", "target": "entry"}],
        }
        with pytest.raises(_StageSchemaError, match="container start markers") as error:
            WorkflowGenerator._validate_planner_schema(parsed)
        assert "private-marker-config" not in str(error.value)

    @pytest.mark.parametrize(
        ("marker_type", "expected_wrapper"),
        [("iteration-start", "custom-iteration-start"), ("loop-start", "custom-loop-start")],
    )
    @pytest.mark.parametrize("wrapper", [None, "custom", "custom-iteration-start", "custom-loop-start"])
    def test_marker_defaults_canonicalize_wrapper_without_changing_topology(
        self, marker_type, expected_wrapper, wrapper
    ):
        node = {
            "id": "containerstart",
            "parentId": "container",
            "data": {"type": marker_type, "title": "", "condition": {"enabled": True}, "loop_id": "container"},
        }
        if wrapper is not None:
            node["type"] = wrapper
        original = deepcopy(node)
        WorkflowGenerator._fill_node_defaults(node)
        assert node["type"] == expected_wrapper
        assert node["id"] == original["id"]
        assert node["parentId"] == original["parentId"]
        assert node["data"] == {**original["data"], "desc": "", "selected": False}

    @pytest.mark.parametrize(
        ("container_type", "marker_type", "wrapper"),
        [("iteration", "iteration-start", "custom-iteration-start"), ("loop", "loop-start", "custom-loop-start")],
    )
    @pytest.mark.parametrize("child_order", [("a", "b"), ("b", "a")])
    def test_refine_entry_retains_one_canonical_marker_and_existing_child(
        self, container_type, marker_type, wrapper, child_order
    ):
        existing = {
            "container": {"id": "container", "data": {"type": container_type, "start_node_id": "containerstart"}},
            "containerstart": {
                "id": "containerstart",
                "type": wrapper,
                "parentId": "container",
                "data": {"type": marker_type},
            },
            "a": {"id": "a", "parentId": "container", "data": {"type": "llm"}},
            "b": {"id": "b", "parentId": "container", "data": {"type": "llm"}},
        }
        existing_edges = [{"source": "containerstart", "target": "a"}]
        original = deepcopy((existing, existing_edges))
        graph = WorkflowGenerator._assemble_parallel_graph(
            plan_nodes=[
                {"id": "container", "label": "Container", "node_type": container_type, "action": "keep"},
                *[{"id": child, "node_type": "llm", "action": "keep"} for child in child_order],
            ],
            plan_edges=[{"source": "a", "target": "b"}],
            configs_by_id={},
            existing_by_id=existing,
            existing_edges=existing_edges,
        )
        assert (existing, existing_edges) == original
        container = next(node for node in graph["nodes"] if node["id"] == "container")
        assert container["data"]["start_node_id"] == "containerstart"
        markers = [node for node in graph["nodes"] if node["data"]["type"] == marker_type]
        assert len(markers) == 1
        assert markers[0]["id"] == "containerstart"
        assert markers[0]["type"] == wrapper
        assert markers[0]["parentId"] == "container"
        entries = [edge for edge in graph["edges"] if edge["source"] == "containerstart"]
        assert entries == [{"source": "containerstart", "target": "a"}]


class TestResponseMetadata:
    @staticmethod
    def _invoke(responses, *, parameters, validate=None):
        from graphon.model_runtime.entities.message_entities import UserPromptMessage
        from tests.helpers.unit.core.model_fixtures import make_model_instance

        model = make_model_instance(provider="openai", model="gpt-4o")
        selected = iter(responses)
        patcher = patch.object(model, "invoke_llm", side_effect=lambda **_kwargs: next(selected))
        with patcher:
            return WorkflowGenerator._invoke_and_parse_json(
                model_instance=model,
                messages=[UserPromptMessage(content="private-prompt-sentinel")],
                model_parameters=parameters,
                stage="Planner",
                validate=validate,
            )

    @staticmethod
    def _records(caplog):
        return [record.getMessage() for record in caplog.records if "response metadata:" in record.getMessage()]

    @pytest.mark.parametrize("rejected", ['["private-response-sentinel"]', '{"secret":"private-response-sentinel"}'])
    def test_metadata_records_actual_usage_for_rejected_reply_and_successful_retry(self, rejected, caplog):
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

        def validate(parsed):
            if "config" not in parsed:
                raise _StageSchemaError("Planner", "missing config")

        usage = LLMUsage.empty_usage().model_copy(
            update={
                "prompt_tokens": 10,
                "completion_tokens": 20,
                "total_tokens": 30,
                "currency": "private-currency-sentinel",
            }
        )
        texts = [rejected, '{"config": {}}']
        responses = [
            LLMResult(
                model="private-model-sentinel",
                message=AssistantPromptMessage(content=text),
                usage=usage,
                reasoning_content="private-reasoning-sentinel",
                id="private-response-id-sentinel",
            )
            for text in texts
        ]
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        assert self._invoke(
            responses, parameters={"max_tokens": 4096, "secret": "private-parameter-sentinel"}, validate=validate
        ) == {"config": {}}
        records = self._records(caplog)
        assert records == [
            f"Workflow generator response metadata: stage=Planner attempt={attempt} "
            f"response_characters={len(text)} requested_max_tokens=4096 effective_provider_limit=unavailable "
            "prompt_tokens=10 completion_tokens=20 total_tokens=30 finish_reason=unavailable"
            for attempt, text in enumerate(texts, 1)
        ]
        assert "private-" not in caplog.text

    @pytest.mark.parametrize(
        ("usage", "parameters", "expected"),
        [
            (
                None,
                {},
                "requested_max_tokens=unavailable effective_provider_limit=unavailable "
                "prompt_tokens=unavailable completion_tokens=unavailable total_tokens=unavailable",
            ),
            (
                LLMUsage.empty_usage().model_copy(
                    update={"prompt_tokens": True, "completion_tokens": "7", "total_tokens": None}
                ),
                {"max_tokens": True},
                "requested_max_tokens=unavailable effective_provider_limit=unavailable "
                "prompt_tokens=unavailable completion_tokens=unavailable total_tokens=unavailable",
            ),
            (
                Decimal(7),
                {"max_tokens": Decimal(7)},
                "requested_max_tokens=unavailable effective_provider_limit=unavailable "
                "prompt_tokens=unavailable completion_tokens=unavailable total_tokens=unavailable",
            ),
            (
                LLMUsage.empty_usage().model_copy(
                    update={"prompt_tokens": 0, "completion_tokens": 2.5, "total_tokens": 7}
                ),
                {"max_tokens": "4096"},
                "requested_max_tokens=unavailable effective_provider_limit=unavailable "
                "prompt_tokens=0 completion_tokens=unavailable total_tokens=7",
            ),
        ],
    )
    def test_metadata_unavailable_counters_are_not_coerced(self, usage, parameters, expected, caplog):
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

        response = LLMResult(
            model="gpt-4o",
            prompt_messages=[],
            message=AssistantPromptMessage(content="{}"),
            usage=LLMUsage.empty_usage(),
        ).model_copy(update={"usage": usage})
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        assert self._invoke([response], parameters=parameters) == {}
        assert self._records(caplog) == [
            "Workflow generator response metadata: stage=Planner attempt=1 response_characters=2 "
            f"{expected} finish_reason=unavailable"
        ]
        assert "MagicMock" not in caplog.text

    def test_metadata_is_recorded_before_parser_exception_and_preserves_two_attempt_limit(self, caplog):
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
        from services.workflow_generation.runner import _StageJSONError

        response = LLMResult(
            model="gpt-4o",
            prompt_messages=[],
            message=AssistantPromptMessage(content="private-response-sentinel"),
            usage=LLMUsage.empty_usage(),
        ).model_copy(update={"usage": None})
        caplog.set_level("INFO", logger="services.workflow_generation.runner")
        with patch(
            "services.workflow_generator_response.json_repair.loads", side_effect=ValueError("private-parser-sentinel")
        ):
            with pytest.raises(_StageJSONError):
                self._invoke([response, response], parameters={})
        records = self._records(caplog)
        assert len(records) == 2
        assert "attempt=1 response_characters=25" in records[0]
        assert "attempt=2 response_characters=25" in records[1]
        assert "private-" not in caplog.text


class TestNativeConstantAndMutableProducerMessages:
    """Real planner and isolated-consumer messages carry qualified native producer facts."""

    _HEADING = "# Native constant and mutation producer contracts"
    _TARGET = "consumer_bound_73"
    _INSTRUCTION = (
        "ORIGINAL_GOAL_AUTHORITY_73: GET each supplied URL, compare status_code = 200, "
        "return exactly healthy or unhealthy, and combine branch results before End. "
        "Preserve USER_AUTHORED_METADATA_73 and the existing mutable target USER_MUTABLE_TARGET_73."
    )

    @classmethod
    def _contract(cls, user: str) -> dict[str, Any] | None:
        if cls._HEADING not in user:
            return None
        payload, _ = json.JSONDecoder().raw_decode(user.split(cls._HEADING, 1)[1].lstrip())
        assert isinstance(payload, dict)
        return payload

    @classmethod
    def _planner_messages(cls):
        plan = {
            "nodes": [
                {"id": "node1", "node_type": "start", "label": "USER_START_LABEL_73"},
                {"id": cls._TARGET, "node_type": "end", "label": "End"},
            ],
            "edges": [{"source": "node1", "target": cls._TARGET}],
        }
        model = _ParallelBuilderModel(plan, {}, barrier_parties=0)
        result = WorkflowGenerator._run_planner(
            model_instance=model,
            model_parameters={},
            mode="workflow",
            instruction=cls._INSTRUCTION,
            ideal_output="USER_IDEAL_OUTPUT_73",
            tool_catalogue_text="",
            current_graph={"nodes": [{"id": "node1", "data": {"type": "start", "title": "USER_START_LABEL_73"}}]},
        )
        assert result == plan
        assert model.planner_calls == 1
        return model.planner_prompt_messages

    @classmethod
    def _build_messages(
        cls,
        plan_nodes: list[dict[str, Any]],
        plan_edges: list[dict[str, Any]],
        *,
        current_nodes: list[dict[str, Any]] | None = None,
        target_type: str = "end",
    ):
        nodes = [*deepcopy(plan_nodes), {"id": cls._TARGET, "node_type": target_type, "label": "Consumer"}]
        current_graph = {"nodes": deepcopy(current_nodes or []), "edges": []}
        configs_by_type = {
            "start": {"variables": [{"variable": "api_url", "label": "URL", "type": "text-input"}]},
            "template-transform": {"template": "healthy", "variables": []},
            "assigner": {
                "version": "2",
                "items": [
                    {
                        "variable_selector": ["conversation", "USER_MUTABLE_TARGET_73"],
                        "input_type": "constant",
                        "operation": "over-write",
                        "value": "unhealthy",
                    }
                ],
            },
            "variable-aggregator": {"variables": []},
            "http-request": {"method": "get", "url": "USER_ENDPOINT_LITERAL_73", "body": {"type": "none"}},
            "if-else": {"cases": [{"case_id": "true", "logical_operator": "and", "conditions": []}]},
            "end": {"outputs": []},
        }
        existing_ids = {node["id"] for node in current_graph["nodes"]}
        configs = {
            node["id"]: deepcopy(configs_by_type.get(node["node_type"], {}))
            for node in nodes
            if not (node.get("action") == "keep" and node["id"] in existing_ids)
        }
        model = _ParallelBuilderModel({}, configs, barrier_parties=0)
        original = deepcopy((nodes, plan_edges, current_graph))
        graph = WorkflowGenerator._run_parallel_node_builders(
            model_instance=model,
            model_parameters={},
            provider="openai",
            model_name="gpt-4o",
            model_mode="chat",
            mode="workflow",
            instruction=cls._INSTRUCTION,
            ideal_output="USER_IDEAL_OUTPUT_73",
            plan_nodes=nodes,
            plan_edges=plan_edges,
            tool_catalogue_text="",
            tool_catalogue_entries=[],
            start_inputs=[],
            node_outputs={},
            current_graph=current_graph,
        )
        assert (nodes, plan_edges, current_graph) == original
        return model.messages_by_node[cls._TARGET][0], graph

    @classmethod
    def _transitive_messages(cls, target_type: str = "end"):
        nodes = [
            {"id": "entry_bound_73", "node_type": "start", "label": "USER_START_LABEL_73"},
            {"id": "literal_bound_73", "node_type": "template-transform", "label": "USER_LITERAL_LABEL_73"},
            {"id": "mutation_bound_73", "node_type": "assigner", "action": "keep", "label": "Mutation"},
            {"id": "bridge_bound_73", "node_type": "variable-aggregator"},
            {"id": "unrelated_literal_73", "node_type": "template-transform"},
            {"id": "dynamic_tool_73", "node_type": "tool", "action": "keep"},
        ]
        edges = [
            {"source": "entry_bound_73", "target": "literal_bound_73"},
            {"source": "entry_bound_73", "target": "mutation_bound_73"},
            {"source": "entry_bound_73", "target": "unrelated_literal_73"},
            {"source": "literal_bound_73", "target": "bridge_bound_73"},
            {"source": "mutation_bound_73", "target": "bridge_bound_73"},
            {"source": "dynamic_tool_73", "target": "bridge_bound_73"},
            {"source": "bridge_bound_73", "target": cls._TARGET},
        ]
        current = [
            {
                "id": "mutation_bound_73",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "USER_AUTHORED_METADATA_73",
                    "items": [
                        {
                            "variable_selector": ["conversation", "USER_MUTABLE_TARGET_73"],
                            "input_type": "constant",
                            "operation": "over-write",
                            "value": "unhealthy",
                        }
                    ],
                },
            },
            {
                "id": "dynamic_tool_73",
                "data": {
                    "type": "tool",
                    "provider_type": "builtin",
                    "provider_id": "USER_DYNAMIC_PROVIDER_73",
                    "tool_name": "fetch",
                    "output_schema": {"properties": {"status": {"type": "string"}}},
                },
            },
        ]
        return cls._build_messages(nodes, edges, current_nodes=current, target_type=target_type)

    def test_shared_planner_keeps_original_goal_and_authored_metadata_in_user_message(self):
        system, user = self._planner_messages()

        for value in (
            "ORIGINAL_GOAL_AUTHORITY_73",
            "healthy",
            "unhealthy",
            "USER_AUTHORED_METADATA_73",
            "USER_MUTABLE_TARGET_73",
            "USER_IDEAL_OUTPUT_73",
            "USER_START_LABEL_73",
        ):
            assert value in str(user.content)
            assert value not in str(system.content)

    def test_consumer_user_context_binds_only_relevant_qualified_transitive_producers(self):
        from operator import itemgetter

        messages, _ = self._transitive_messages()

        contract = self._contract(str(messages[1].content))
        assert contract is not None
        assert contract["state"] == "known"
        assert sorted(contract["producers"], key=itemgetter("node_id")) == [
            {
                "node_id": "entry_bound_73",
                "node_type": "start",
                "version": "1",
                "identity_source": "planned-schema",
                "output_declarations": "not_asserted",
            },
            {
                "node_id": "literal_bound_73",
                "node_type": "template-transform",
                "version": "1",
                "identity_source": "planned-schema",
                "output_roots": {"output": "string"},
            },
            {
                "node_id": "mutation_bound_73",
                "node_type": "assigner",
                "version": "2",
                "identity_source": "retained-config",
                "output_roots": {},
            },
        ]

    def test_consumer_keeps_authored_literals_metadata_and_mutable_assignment_unchanged(self):
        messages, graph = self._transitive_messages()
        system, user = (str(message.content) for message in messages)

        for value in (
            "entry_bound_73",
            "literal_bound_73",
            "mutation_bound_73",
            "healthy",
            "unhealthy",
            "USER_AUTHORED_METADATA_73",
            "USER_MUTABLE_TARGET_73",
            "ORIGINAL_GOAL_AUTHORITY_73",
        ):
            assert value in user
            assert value not in system
        literal = next(node["data"] for node in graph["nodes"] if node["id"] == "literal_bound_73")
        assert literal["template"] == "healthy"
        assert literal["variables"] == []
        mutation = next(node["data"] for node in graph["nodes"] if node["id"] == "mutation_bound_73")
        assert mutation == {
            "type": "assigner",
            "version": "2",
            "title": "USER_AUTHORED_METADATA_73",
            "items": [
                {
                    "variable_selector": ["conversation", "USER_MUTABLE_TARGET_73"],
                    "input_type": "constant",
                    "operation": "over-write",
                    "value": "unhealthy",
                }
            ],
        }

    @pytest.mark.parametrize("start_id", ["node1", "start"])
    @pytest.mark.parametrize("target_type", ["http-request", "if-else", "end"])
    def test_each_consumer_receives_actual_fresh_start_id_without_invented_inputs(self, start_id, target_type):
        messages, _ = self._build_messages(
            [{"id": start_id, "node_type": "start", "label": "USER_START_LABEL_73"}],
            [{"source": start_id, "target": self._TARGET}],
            target_type=target_type,
        )
        contract = self._contract(str(messages[1].content))

        assert contract is not None
        assert contract["producers"] == [
            {
                "node_id": start_id,
                "node_type": "start",
                "version": "1",
                "identity_source": "planned-schema",
                "output_declarations": "not_asserted",
            }
        ]
        assert "actual bound producer ID" in str(messages[0].content)
        assert "labels are not automatic IDs" in str(messages[0].content)
        assert "unavailable input declarations establish no variable names or types" in str(messages[0].content)
        assert "Use only explicitly supplied input declarations" in str(messages[0].content)

    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            ({"type": "assigner", "version": "2"}, {"version": "2", "output_roots": {}}),
            ({"type": "template-transform", "version": "1"}, {"version": "1", "output_roots": {"output": "string"}}),
            ({"type": "template-transform"}, {"version": "1", "output_roots": {"output": "string"}}),
            ({"type": "start", "version": "1"}, {"version": "1", "output_declarations": "not_asserted"}),
            ({"type": "start"}, {"version": "1", "output_declarations": "not_asserted"}),
        ],
    )
    def test_kept_actual_type_and_version_override_the_planners_claim(
        self, data: dict[str, object], expected: dict[str, object]
    ):
        data = {**data, "title": "USER_KEPT_METADATA_73"}
        messages, graph = self._build_messages(
            [{"id": "kept_bound_73", "node_type": "code", "action": "keep"}],
            [{"source": "kept_bound_73", "target": self._TARGET}],
            current_nodes=[{"id": "kept_bound_73", "data": data}],
        )
        contract = self._contract(str(messages[1].content))

        assert contract is not None
        assert contract["producers"] == [
            {"node_id": "kept_bound_73", "node_type": data["type"], "identity_source": "retained-config", **expected}
        ]
        assert _data(graph, "kept_bound_73") == data

    @pytest.mark.parametrize(
        "data",
        [
            {"type": "assigner"},
            {"type": "assigner", "version": "1"},
            {"type": "assigner", "version": None},
            {"type": "assigner", "version": 2},
            {"type": "template-transform", "version": "future"},
            {"type": "start", "version": None},
            {"type": "start", "version": 1},
            {"type": "code", "version": "1"},
            {"type": "tool", "version": "1"},
        ],
    )
    def test_unknown_or_dynamic_kept_producer_does_not_gain_a_native_contract(self, data: dict[str, object]):
        data = {**data, "output_schema": {"properties": {"status": {"type": "string"}}}}
        messages, graph = self._build_messages(
            [{"id": "unknown_bound_73", "node_type": "template-transform", "action": "keep"}],
            [{"source": "unknown_bound_73", "target": self._TARGET}],
            current_nodes=[{"id": "unknown_bound_73", "data": data}],
        )
        contract = self._contract(str(messages[1].content))

        assert contract is None or contract["producers"] == []
        assert _data(graph, "unknown_bound_73") == data

    def test_unrelated_constant_producer_is_not_added_to_consumer_contract(self):
        messages, _ = self._build_messages([{"id": "unrelated_bound_73", "node_type": "template-transform"}], [])

        assert self._contract(str(messages[1].content)) is None

    @pytest.mark.parametrize("duplicate_source", ["plan", "current"])
    def test_duplicate_start_identity_does_not_gain_a_native_contract(self, duplicate_source: str):
        planned: list[dict[str, Any]] = [{"id": "ambiguous_bound_73", "node_type": "start", "action": "keep"}]
        current: list[dict[str, Any]] = [{"id": "ambiguous_bound_73", "data": {"type": "start", "version": "1"}}]
        if duplicate_source == "plan":
            planned.append(deepcopy(planned[0]))
        else:
            current.append({"id": "ambiguous_bound_73", "data": {"type": "tool"}})
        messages, _ = self._build_messages(
            planned, [{"source": "ambiguous_bound_73", "target": self._TARGET}], current_nodes=current
        )

        contract = self._contract(str(messages[1].content))
        assert contract is None or contract["producers"] == []


class TestNativeHttpTimeoutMessages:
    """The actual HTTP builder must learn durations without promoting user data."""

    @staticmethod
    def _messages():
        plan_nodes = [{"id": "request_timeout_10", "node_type": "http-request", "label": "HTTP"}]
        model = _ParallelBuilderModel(
            {},
            {"request_timeout_10": {"method": "get", "url": "https://timeout.invalid/check"}},
            barrier_parties=0,
        )
        WorkflowGenerator._run_parallel_node_builders(
            model_instance=model,
            model_parameters={},
            provider="openai",
            model_name="gpt-4o",
            model_mode="chat",
            mode="workflow",
            instruction="CONFIRMED_HTTP_DURATION_10: 请求超时时间（秒）10. Preserve AUTHORED_TIMEOUT_CHOICE_10.",
            ideal_output="",
            plan_nodes=plan_nodes,
            plan_edges=[],
            tool_catalogue_text="",
            tool_catalogue_entries=[],
            start_inputs=[],
            node_outputs={},
            current_graph=None,
        )
        return model.messages_by_node["request_timeout_10"][0]

    def test_confirmed_duration_and_authored_choice_remain_only_in_http_builder_user_message(self):
        system, user = (str(message.content) for message in self._messages())

        for literal in ("CONFIRMED_HTTP_DURATION_10", "AUTHORED_TIMEOUT_CHOICE_10", "请求超时时间（秒）10"):
            assert literal in user
            assert literal not in system
        assert re.search(r"(?<!\d)10(?!\d)", user)
        assert re.search(r"(?<!\d)10(?!\d)", system) is None


class TestNativeEndPublicOutputMessages:
    """The End model boundary separates requested public names from selector roots."""

    @staticmethod
    def _messages_and_graph(public_name: str):
        plan_nodes = [
            {"id": "entry_public_91", "node_type": "start", "action": "keep"},
            {"id": "literal_public_91", "node_type": "template-transform", "action": "keep"},
            {"id": "aggregate_public_91", "node_type": "variable-aggregator", "action": "keep"},
            {
                "id": "end_public_91",
                "node_type": "end",
                "label": "AUTHORED_END_LABEL_91",
                "purpose": f"Return the final public field {public_name}; preserve END_PURPOSE_91.",
            },
        ]
        plan_edges = [
            {"source": "entry_public_91", "target": "literal_public_91"},
            {"source": "literal_public_91", "target": "aggregate_public_91"},
            {"source": "aggregate_public_91", "target": "end_public_91"},
        ]
        current_graph = {
            "nodes": [
                {"id": "entry_public_91", "data": {"type": "start", "variables": []}},
                {
                    "id": "literal_public_91",
                    "data": {"type": "template-transform", "template": "healthy", "variables": []},
                },
                {
                    "id": "aggregate_public_91",
                    "data": {
                        "type": "variable-aggregator",
                        "variables": [["literal_public_91", "output"]],
                        "output_type": "string",
                    },
                },
            ],
            "edges": [],
        }
        model = _ParallelBuilderModel(
            {},
            {
                "end_public_91": {
                    "outputs": [{"variable": public_name, "value_selector": ["aggregate_public_91", "output"]}]
                }
            },
            barrier_parties=0,
        )
        original = deepcopy((plan_nodes, plan_edges, current_graph))
        graph = WorkflowGenerator._run_parallel_node_builders(
            model_instance=model,
            model_parameters={},
            provider="openai",
            model_name="gpt-4o",
            model_mode="chat",
            mode="workflow",
            instruction=(
                "ORIGINAL_PUBLIC_GOAL_91: GET api_url, compare status_code to 200, "
                f"and return healthy or unhealthy under public output field {public_name}."
            ),
            ideal_output="",
            plan_nodes=plan_nodes,
            plan_edges=plan_edges,
            tool_catalogue_text="",
            tool_catalogue_entries=[],
            start_inputs=[],
            node_outputs={},
            current_graph=current_graph,
        )
        assert (plan_nodes, plan_edges, current_graph) == original
        return model.messages_by_node["end_public_91"][0], graph

    @pytest.mark.parametrize("public_name", ["status", "quality_signal_91"])
    def test_requested_end_name_and_original_purpose_stay_in_user_message_without_renaming_selector(self, public_name):
        messages, graph = self._messages_and_graph(public_name)
        system, user = (str(message.content) for message in messages)

        for dynamic in (
            public_name,
            "ORIGINAL_PUBLIC_GOAL_91",
            "END_PURPOSE_91",
            "AUTHORED_END_LABEL_91",
            "aggregate_public_91",
        ):
            assert dynamic in user
            assert dynamic not in system
        end = next(node["data"] for node in graph["nodes"] if node["id"] == "end_public_91")
        assert end["outputs"] == [{"variable": public_name, "value_selector": ["aggregate_public_91", "output"]}]


@pytest.mark.parametrize(
    ("requirements", "code", "error_strategy"),
    [
        (
            {"error_status_value": 0, "continue_on_post_failure": False, "post_success_status": 200},
            "def main():\n    raise RuntimeError('POST failed; http_status=0')",
            None,
        ),
        (
            {"health_success_status": 404, "continue_on_post_failure": False},
            "def main():\n    return {'http_status': 404}",
            None,
        ),
        (
            {"error_status_value": 0, "continue_on_post_failure": True, "fallback": "return diagnostic"},
            "def main():\n    return {'http_status': 0}",
            "default-value",
        ),
    ],
)
def test_generator_carries_failure_and_http_contract_to_real_code_builder(requirements, code, error_strategy):
    """Catch lost source/rules at the provider boundary; do not pretend a fake evaluates the prompt."""
    planner = {
        "title": "Receipt",
        "description": "POST receipt then check health",
        "nodes": [
            {"id": "start", "label": "Start", "node_type": "start", "purpose": "Start"},
            {"id": "code", "label": "Calls", "node_type": "code", "purpose": "Call the endpoints"},
            {"id": "end", "label": "End", "node_type": "end", "purpose": "Return status"},
        ],
        "edges": [{"source": "start", "target": "code"}, {"source": "code", "target": "end"}],
    }
    code_config = {
        "code_language": "python3",
        "code": code,
        "variables": [],
        "outputs": {"http_status": {"type": "number", "children": None}},
    }
    if error_strategy:
        code_config["error_strategy"] = error_strategy
    model = _ParallelBuilderModel(
        planner,
        {
            "start": {"variables": []},
            "code": code_config,
            "end": {"outputs": [{"variable": "http_status", "value_selector": ["code", "http_status"]}]},
        },
    )
    source = "ORIGINAL GOAL:\nPOST then fetch health\nCONFIRMED REQUIREMENTS:\n" + json.dumps(requirements)

    result = WorkflowGenerator.generate_workflow_graph(
        model_instance=model,
        model_parameters={},
        provider="openai",
        model_name="gpt-4o",
        model_mode="chat",
        mode="workflow",
        instruction=source,
    )

    assert result["error"] == ""
    messages = model.messages_by_node["code"][0]
    assert source in str(messages[1].content)
    system = str(messages[0].content)
    assert "stop-on-error" in system
    assert "raise" in system
    assert "HTTP success contract" in system
    assert "404" in system
    assert "Preserve existing error_strategy" in system
    assert "explicitly requested fallback" in system
    planner_system = str(model.planner_prompt_messages[0].content)
    assert "stop-on-error" in planner_system
    actual_code = next(node["data"] for node in result["graph"]["nodes"] if node["id"] == "code")
    assert actual_code["code"] == code
    assert actual_code.get("error_strategy") == error_strategy
    assert actual_code["outputs"] == {"http_status": {"type": "number", "children": None}}


@pytest.mark.parametrize(
    ("reply_language", "expected_title"), [("zh-CN", "检索产品 + 检索政策"), (None, "Combine Knowledge")]
)
def test_inserted_retrieval_template_uses_existing_localized_titles(
    reply_language: str | None, expected_title: str
) -> None:
    graph: GraphDict = {
        "viewport": {"x": 0, "y": 0, "zoom": 0.7},
        "nodes": [
            {
                "type": "custom",
                "position": {"x": 0, "y": 0},
                "id": "first",
                "data": {"type": "knowledge-retrieval", "title": "检索产品"},
            },
            {
                "type": "custom",
                "position": {"x": 0, "y": 0},
                "id": "second",
                "data": {"type": "knowledge-retrieval", "title": "检索政策"},
            },
            {
                "type": "custom",
                "position": {"x": 0, "y": 0},
                "id": "llm",
                "data": {"type": "llm", "context": {"enabled": True, "variable_selector": ["first", "result"]}},
            },
        ],
        "edges": [
            {"type": "custom", "id": "edge0", "source": "first", "target": "llm"},
            {"type": "custom", "id": "edge1", "source": "second", "target": "llm"},
        ],
    }
    result = WorkflowGenerator._postprocess_graph(graph=graph, mode="workflow", reply_language=reply_language)
    template = next(node for node in result["nodes"] if node["data"]["type"] == "template-transform")
    assert template["data"]["title"] == expected_title
    assert template["data"]["variables"] == [
        {"variable": "knowledge_1", "value_selector": ["first", "result"]},
        {"variable": "knowledge_2", "value_selector": ["second", "result"]},
    ]
    assert "## Knowledge source 1" in template["data"]["template"]


# Golden: what each step type declares as an output today, pinned before this rule moves into the
# per-step-type contracts. Covers the branches the tests above do not reach directly.
_START = {
    "type": "start",
    "variables": [
        {"variable": "doc", "type": "file"},
        {"variable": "docs", "type": "file-list"},
        {"variable": "cfg", "type": "json_object"},
        {"variable": "name", "type": "text-input"},
    ],
}
_SIMPLE_CODE = {"type": "tool", "provider_type": "builtin", "provider_id": "code", "tool_name": "simple_code"}
_CUSTOM_TOOL = {"type": "tool", "provider_type": "plugin", "provider_id": "acme/search/search", "tool_name": "find"}


@pytest.mark.parametrize(
    ("data", "var", "declared"),
    [
        pytest.param(_START, "name", True, id="start: declared scalar"),
        pytest.param(_START, "missing", False, id="start: undeclared"),
        pytest.param(_START, "name.first", False, id="start: dotted scalar"),
        pytest.param(_START, "doc.url", True, id="start: dotted file"),
        pytest.param(_START, "cfg.key", True, id="start: dotted json_object"),
        pytest.param(_START, "docs.url", False, id="start: dotted file-list is not addressable"),
        pytest.param({"type": "llm"}, "files", True, id="llm: files"),
        pytest.param({"type": "llm"}, "usage", True, id="llm: usage"),
        pytest.param({"type": "llm"}, "finish_reason", True, id="llm: finish_reason"),
        pytest.param({"type": "llm"}, "reasoning_content", True, id="llm: reasoning_content"),
        pytest.param({"type": "llm"}, "structured_output", False, id="llm: structured_output without schema"),
        pytest.param(
            {
                "type": "llm",
                "structured_output_enabled": "false",
                "structured_output": {"schema": {"properties": {"answer": {}}}},
            },
            "structured_output",
            False,
            id="llm: structured_output switched off as text",
        ),
        pytest.param({"type": "llm"}, "text.x", False, id="llm: dotted text"),
        pytest.param({"type": "question-classifier"}, "class_id", True, id="classifier: class_id"),
        pytest.param({"type": "question-classifier"}, "class_name", True, id="classifier: class_name"),
        pytest.param({"type": "question-classifier"}, "usage", False, id="classifier: usage"),
        pytest.param({"type": "document-extractor"}, "text", True, id="extractor: text"),
        pytest.param({"type": "document-extractor"}, "files", False, id="extractor: files"),
        pytest.param({"type": "variable-aggregator"}, "output", True, id="aggregator: output"),
        pytest.param({"type": "variable-aggregator"}, "output.x", True, id="aggregator: dotted output"),
        pytest.param({"type": "variable-assigner"}, "output", True, id="legacy aggregator: output"),
        pytest.param({"type": "variable-aggregator"}, "result", False, id="aggregator: result"),
        pytest.param(
            {"type": "human-input", "inputs": [{"output_variable_name": "approved"}]},
            "approved",
            True,
            id="human: input",
        ),
        pytest.param(
            {"type": "human-input", "inputs": [{"output_variable_name": "approved"}]}, "other", False, id="human: other"
        ),
        pytest.param({"type": "human-input"}, "approved", False, id="human: no inputs"),
        pytest.param({"type": "loop", "outputs": {"summary": {}}}, "summary", True, id="loop: declared output"),
        pytest.param(
            {"type": "loop", "loop_variables": [{"label": "tally"}]}, "tally", True, id="loop: variable label"
        ),
        pytest.param({"type": "loop"}, "output", True, id="loop: legacy output"),
        pytest.param({"type": "loop"}, "loop_round", True, id="loop: loop_round"),
        pytest.param({"type": "loop"}, "item", False, id="loop: no item"),
        pytest.param({"type": "iteration"}, "item.name", True, id="iteration: dotted item"),
        pytest.param(_SIMPLE_CODE, "text", True, id="simple_code: text"),
        pytest.param(_SIMPLE_CODE, "text.x", False, id="simple_code: dotted text"),
        pytest.param(_SIMPLE_CODE, "json.key", True, id="simple_code: dotted json"),
        pytest.param(_SIMPLE_CODE, "result", False, id="simple_code: other root"),
        pytest.param(_CUSTOM_TOOL, "anything", True, id="custom tool: no schema accepts any root"),
        pytest.param(
            {**_CUSTOM_TOOL, "output_schema": {"properties": {"links": {}}}},
            "links",
            True,
            id="custom tool: schema root",
        ),
        pytest.param(
            {**_CUSTOM_TOOL, "output_schema": {"properties": {"links": {}}}},
            "other",
            False,
            id="custom tool: off schema",
        ),
        pytest.param(
            {**_CUSTOM_TOOL, "output_schema": {"properties": {"links": {}}}}, "text", True, id="custom tool: envelope"
        ),
        pytest.param({"type": "if-else"}, "result", False, id="if-else: nothing"),
        pytest.param({"type": "iteration-start"}, "item", False, id="iteration-start: nothing"),
        pytest.param({"type": "end"}, "output", False, id="end: nothing"),
        pytest.param({}, "text", False, id="no type: nothing"),
    ],
)
def test_declares_variable_golden(data: dict[str, object], var: str, declared: bool) -> None:
    assert WorkflowGenerator._declares_variable({"data": data}, var) is declared
