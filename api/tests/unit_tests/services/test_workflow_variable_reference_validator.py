"""Unit tests for the preflight workflow variable-reference validator.

See GitHub issue #34358. A node that can read a producer on a skipped branch
is flagged. A producer that always runs, a parallel branch, and an aggregator
are not.
"""

from collections.abc import Mapping

import pytest

from models import AppMode
from services.workflow.graph_check import check_graph
from services.workflow_variable_reference_validator import (
    branch_handles,
    format_variable_reference_errors,
    validate_variable_references,
)


def _node(node_id: str, node_type: str, title: str = "", *, selector: list[str] | None = None) -> dict[str, object]:
    data: dict[str, object] = {"type": node_type, "title": title or node_id}
    if selector is not None:
        data["variables"] = [{"value_selector": selector, "variable": "x"}]
    return {"id": node_id, "data": data}


def _edge(source: str, target: str, handle: str = "source") -> dict[str, str]:
    return {"source": source, "target": target, "sourceHandle": handle}


def _node_data(node: dict[str, object]) -> dict[str, object]:
    raw = node["data"]
    if not isinstance(raw, dict):
        raise AssertionError("node data must be a mapping")
    return raw


def _routed_graph(router: dict[str, object], edges: str) -> dict[str, object]:
    """A graph where ``cons`` reads ``prod``; edges are ``source>target:handle`` after ``start>router``."""
    parsed = [_edge("start", "router")]
    for edge in edges.split():
        path, _, handle = edge.partition(":")
        source, _, target = path.partition(">")
        parsed.append(_edge(source, target, handle or "source"))
    return {
        "nodes": [
            _node("start", "start"),
            {"id": "router", "data": router},
            _node("prod", "tool", "Producer"),
            _node("other", "tool"),
            _node("cons", "llm", "Consumer", selector=["prod", "text"]),
        ],
        "edges": parsed,
    }


def _issue_ids(graph: Mapping[str, object]) -> list[tuple[str, str]]:
    return [(issue.node_id, issue.referenced_node_id) for issue in validate_variable_references(graph)]


def _routed_agent(*route_ids: str, error_strategy: str | None = None, enabled: object = True) -> dict[str, object]:
    data: dict[str, object] = {
        "type": "agent",
        "agent_output_routes": {"enabled": enabled, "routes": [{"id": route_id} for route_id in route_ids]},
    }
    if error_strategy is not None:
        data["error_strategy"] = error_strategy
    return data


class TestBranchHandles:
    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            ({"type": "if-else", "cases": [{"case_id": "a"}, {"case_id": "b"}]}, {"a", "b", "false"}),
            ({"type": "if-else"}, {"true", "false"}),
            ({"type": "question-classifier", "classes": [{"id": "c1"}, {"id": "c2"}]}, {"c1", "c2"}),
            ({"type": "human-input", "user_actions": [{"id": "ok"}]}, {"ok", "__timeout"}),
            ({"type": "tool", "error_strategy": "fail-branch"}, {"source", "fail-branch"}),
            (
                {"type": "if-else", "cases": [{"case_id": "a"}], "error_strategy": "fail-branch"},
                {"a", "false", "fail-branch"},
            ),
            (
                {"type": "question-classifier", "classes": [{"id": "c1"}], "error_strategy": "fail-branch"},
                {"c1", "fail-branch"},
            ),
            (
                {"type": "human-input", "user_actions": [{"id": "ok"}], "error_strategy": "fail-branch"},
                {"ok", "__timeout", "fail-branch"},
            ),
            (_routed_agent("yes", "no"), {"yes", "no"}),
            (_routed_agent("yes", "no", error_strategy="fail-branch"), {"yes", "no", "fail-branch"}),
            (_routed_agent("yes", "no", enabled=False, error_strategy="fail-branch"), {"source", "fail-branch"}),
        ],
    )
    def test_branch_nodes_list_their_handles(self, data: dict[str, object], expected: set[str]) -> None:
        assert branch_handles(data) == expected

    @pytest.mark.parametrize(
        "data",
        [
            {"type": "tool"},
            {"type": "llm", "error_strategy": "default-value"},
            _routed_agent("yes", "no", enabled=False),
            _routed_agent("yes", "no", enabled="true"),
            {"type": "agent", "agent_output_routes": None},
            {"type": "agent"},
            {"type": "future-node-type"},
            {},
        ],
    )
    def test_nodes_that_follow_every_edge_have_none(self, data: dict[str, object]) -> None:
        assert branch_handles(data) is None

    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            ({"type": "question-classifier", "classes": [{"name": "no id"}, "c", None, {"id": "c1"}]}, {"c1"}),
            ({"type": "question-classifier", "classes": None}, set()),
            ({"type": "human-input", "user_actions": 5}, {"__timeout"}),
            ({"type": "if-else", "cases": [{"id": "x"}, {"case_id": "a"}]}, {"a", "false"}),
            ({"type": "agent", "agent_output_routes": {"enabled": True, "routes": [{"name": "x"}, 3]}}, set()),
            ({"type": "agent", "agent_output_routes": {"enabled": True, "routes": "yes"}}, set()),
        ],
    )
    def test_malformed_items_are_skipped(self, data: dict[str, object], expected: set[str]) -> None:
        assert branch_handles(data) == expected


def _with_fail_branch(**data: object) -> dict[str, object]:
    return {**data, "error_strategy": "fail-branch"}


_IF_ELSE: dict[str, object] = {"type": "if-else"}
_TOOL: dict[str, object] = {"type": "tool"}


class TestValidateVariableReferences:
    @pytest.mark.parametrize(
        ("router", "edges"),
        [
            pytest.param(_IF_ELSE, "router>prod:true router>cons:false", id="opposite-branches"),
            pytest.param(_IF_ELSE, "router>cons:true router>prod:false prod>cons", id="join-after-a-skipped-branch"),
            pytest.param(_IF_ELSE, "router>prod:true start>cons", id="unwired-legacy-else"),
            pytest.param(
                {"type": "if-else", "cases": [{"case_id": "true"}, {"case_id": "elif"}]},
                "start>cons router>prod:true router>prod:elif",
                id="unwired-else-of-cases",
            ),
            pytest.param(
                {"type": "question-classifier", "classes": [{"id": "billing"}, {"id": "shipping"}]},
                "start>cons router>prod:billing",
                id="unwired-class",
            ),
            pytest.param(
                {"type": "human-input", "user_actions": [{"id": "approve"}]},
                "start>cons router>prod:approve",
                id="unwired-timeout",
            ),
            pytest.param(_with_fail_branch(type="tool"), "router>prod:success start>cons", id="success-handle"),
            pytest.param(_with_fail_branch(type="tool"), "start>cons router>prod:fail-branch", id="fail-branch-handle"),
            pytest.param(_routed_agent("yes", "no"), "router>prod:yes router>cons:no", id="other-agent-route"),
            pytest.param(_routed_agent("yes", "no"), "router>prod:yes start>cons", id="unwired-agent-route"),
        ],
    )
    def test_a_producer_that_the_router_can_skip_is_flagged(self, router: dict[str, object], edges: str) -> None:
        assert _issue_ids(_routed_graph(router, edges)) == [("cons", "prod")]

    @pytest.mark.parametrize(
        ("router", "edges"),
        [
            pytest.param(_IF_ELSE, "router>prod:true router>cons:true router>other:false", id="same-handle"),
            pytest.param(_IF_ELSE, "router>prod:true", id="disconnected-consumer"),
            pytest.param(_IF_ELSE, "router>prod:true router>prod:false start>cons", id="every-branch-runs-it"),
            pytest.param(_IF_ELSE, "router>prod:true router>cons:false prod>cons start>prod", id="always-on-path"),
            pytest.param(_TOOL, "router>prod router>other prod>cons other>cons", id="parallel-branches"),
            pytest.param(_TOOL, "router>prod router>cons", id="fan-out"),
            pytest.param(_routed_agent("yes", "no", enabled=False), "router>prod prod>cons", id="disabled-routes"),
            pytest.param(
                _with_fail_branch(type="question-classifier", classes=[{"id": "c1"}, {"id": "c2"}]),
                "start>cons router>prod:c1 router>prod:c2 router>prod:fail-branch",
                id="every-class-and-the-fail-branch-run-it",
            ),
            pytest.param(
                {"type": "question-classifier", "classes": [{"name": "no id"}, {"id": "c1"}]},
                "router>prod:c1 prod>cons",
                id="branch-item-without-id",
            ),
        ],
    )
    def test_a_producer_that_always_runs_first_is_not_flagged(self, router: dict[str, object], edges: str) -> None:
        assert _issue_ids(_routed_graph(router, edges)) == []

    def test_upstream_always_run_reference_is_safe(self) -> None:
        """Reading a node that runs before the branch split is safe."""
        graph = {
            "nodes": [
                _node("start", "start"),
                _node("norm", "tool"),
                _node("router", "if-else"),
                _node("b", "llm", selector=["norm", "text"]),
            ],
            "edges": [_edge("start", "norm"), _edge("norm", "router"), _edge("router", "b", "true")],
        }
        assert validate_variable_references(graph) == []

    @pytest.mark.parametrize(
        ("producer_id", "consumer", "flagged"),
        [
            ("input_check", {"prompt": "Use {{#input_check.text#}} here"}, True),
            ("input-check", {"prompt": "Use {{#input-check.text#}} here"}, True),
            ("a", {"parameters": [{"type": "variable", "value": ["a", "text"]}]}, True),
            ("a", {"prompt": "see #a.text# (not a placeholder)"}, False),
            ("a", {"query_selector": ["sys", "query"], "prompt": "{{#conversation.foo#}} {{#env.bar#}}"}, False),
        ],
        ids=["template", "template-dashed-id", "variable-parameter", "bare-hash-text", "reserved-heads"],
    )
    def test_references_are_read_from_templates_and_typed_parameters(
        self, producer_id: str, consumer: dict[str, object], flagged: bool
    ) -> None:
        graph = {
            "nodes": [
                _node("start", "start"),
                _node("router", "if-else"),
                _node(producer_id, "tool"),
                {"id": "b", "data": {"type": "llm", **consumer}},
            ],
            "edges": [_edge("start", "router"), _edge("router", producer_id, "true"), _edge("router", "b", "false")],
        }
        assert _issue_ids(graph) == ([("b", producer_id)] if flagged else [])

    def test_assigner_v2_source_on_skipped_branch_is_flagged(self) -> None:
        """A valid v2 assignment reports a source that only runs on the opposite branch."""
        router = _node("router", "if-else")
        _node_data(router)["cases"] = [
            {
                "case_id": "true",
                "logical_operator": "and",
                "conditions": [{"variable_selector": ["sys", "query"], "comparison_operator": "is", "value": "yes"}],
            }
        ]
        producer = _node("producer", "code")
        _node_data(producer).update(
            variables=[],
            code_language="python3",
            code='def main():\n    return {"text": "hello"}',
            outputs={"text": {"type": "string"}},
        )
        assigner = _node("assigner", "assigner")
        _node_data(assigner).update(
            version="2",
            items=[
                {
                    "variable_selector": ["conversation", "saved"],
                    "operation": "over-write",
                    "input_type": "variable",
                    "value": ["producer", "text"],
                }
            ],
        )
        graph = {
            "nodes": [_node("start", "start"), router, producer, assigner],
            "edges": [
                _edge("start", "router"),
                _edge("router", "producer", "true"),
                _edge("router", "assigner", "false"),
            ],
        }

        assert check_graph(graph, mode=AppMode.ADVANCED_CHAT) == []
        assert _issue_ids(graph) == [("assigner", "producer")]

    def test_trigger_can_run_without_the_manual_start_path(self) -> None:
        graph = {
            "nodes": [
                _node("start", "start"),
                _node("trigger", "trigger-webhook"),
                _node("prod", "tool"),
                _node("cons", "llm", selector=["prod", "text"]),
            ],
            "edges": [_edge("start", "prod"), _edge("trigger", "cons")],
        }
        assert _issue_ids(graph) == [("cons", "prod")]

    def test_empty_graph_returns_no_issues(self) -> None:
        """An empty or node-less graph is accepted without issues."""
        assert validate_variable_references({}) == []
        assert validate_variable_references({"nodes": [], "edges": []}) == []

    def test_variable_aggregator_reference_is_exempt(self) -> None:
        """A Variable Aggregator merging branch outputs is exempt."""
        agg = _node("agg", "variable-aggregator", "Aggregator")
        _node_data(agg)["variables"] = [["a", "text"], ["b", "text"]]
        graph = {
            "nodes": [
                _node("start", "start"),
                _node("router", "if-else", "Router"),
                _node("a", "tool", "A"),
                _node("b", "tool", "B"),
                agg,
            ],
            "edges": [
                _edge("start", "router"),
                _edge("router", "a", "true"),
                _edge("router", "b", "false"),
                _edge("a", "agg"),
                _edge("b", "agg"),
            ],
        }
        assert validate_variable_references(graph) == []

    def test_nested_parent_nodes_are_not_root_references(self) -> None:
        """Nodes inside a nested graph are neither consumers nor producers of the root check."""
        nested_prod = _node("nested-prod", "tool", "Nested producer")
        nested_prod["parentId"] = "loop-1"
        nested_cons = _node("nested-cons", "llm", "Nested consumer", selector=["prod", "text"])
        nested_cons["parentId"] = "loop-1"
        graph = {
            "nodes": [
                _node("start", "start"),
                _node("router", "if-else", "Router"),
                _node("prod", "tool", "Producer"),
                nested_prod,
                nested_cons,
                _node("root-cons", "llm", "Root consumer", selector=["nested-prod", "text"]),
            ],
            "edges": [
                _edge("start", "router"),
                _edge("router", "prod", "true"),
                _edge("router", "nested-prod", "true"),
                _edge("router", "nested-cons", "false"),
                _edge("router", "root-cons", "false"),
            ],
        }
        assert validate_variable_references(graph) == []


class TestFormatVariableReferenceErrors:
    def test_message_includes_titles_and_count(self) -> None:
        """The rendered message names both nodes and reports the issue count."""
        graph = _routed_graph(_IF_ELSE, "router>prod:true router>cons:false")
        message = format_variable_reference_errors(validate_variable_references(graph))
        assert "Consumer" in message
        assert "Producer" in message
        assert "1 variable reference " in message

    def test_message_truncates_after_ten_issues(self) -> None:
        """Only the first ten pairs are listed; the rest are a count."""
        nodes: list[dict[str, object]] = [_node("start", "start"), _node("router", "if-else", "Router")]
        edges = [_edge("start", "router")]
        for index in range(11):
            producer_id = f"p{index:02d}"
            consumer_id = f"c{index:02d}"
            nodes.extend(
                (
                    _node(producer_id, "tool", f"Producer {index:02d}"),
                    _node(consumer_id, "llm", f"Consumer {index:02d}", selector=[producer_id, "text"]),
                )
            )
            edges.extend((_edge("router", producer_id, "true"), _edge("router", consumer_id, "false")))
        issues = validate_variable_references({"nodes": nodes, "edges": edges})
        assert len(issues) == 11
        message = format_variable_reference_errors(issues)
        assert "11 variable references " in message
        assert message.count("←") == 10
        assert "+1 more" in message
        assert "Consumer 10" not in message
        assert "Producer 10" not in message
