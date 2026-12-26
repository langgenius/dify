import pytest

from models.model import AppMode
from services.workflow.graph_check import inspect_graph
from services.workflow.step_reads import step_reads


def _reads(data: dict[str, object]) -> list[tuple[str, str]]:
    graph = inspect_graph({"nodes": [{"id": "step", "data": {"title": "Step", **data}}]}, mode=AppMode.WORKFLOW).view
    assert graph is not None
    return step_reads(graph.nodes["step"])


@pytest.mark.parametrize(
    ("data", "reads"),
    [
        (
            {"type": "end", "outputs": [{"variable": "x", "value_selector": ["ask", "structured_output", "title"]}]},
            [("ask", "structured_output.title")],
        ),
        ({"type": "variable-aggregator", "output_type": "string", "variables": [["a", "text"]]}, [("a", "text")]),
        (
            {
                "type": "variable-aggregator",
                "output_type": "string",
                "variables": [["old", "text"]],
                "advanced_settings": {
                    "group_enabled": True,
                    "groups": [{"group_name": "G", "output_type": "string", "variables": [["b", "text"]]}],
                },
            },
            [("b", "text")],
        ),
        (
            {
                "type": "list-operator",
                "variable": ["files", "result"],
                "filter_by": {
                    "enabled": True,
                    "conditions": [{"key": "name", "comparison_operator": "contains", "value": "{{#ask.text#}}"}],
                },
                "order_by": {"enabled": False},
                "limit": {"enabled": False},
                "extract_by": {"enabled": True, "serial": "{{#pick.number#}}"},
            },
            [("ask", "text"), ("files", "result"), ("pick", "number")],
        ),
        ({"type": "human-input", "form_content": "Approve {{#ask.text#}}"}, [("ask", "text")]),
        (
            {
                "type": "iteration",
                "start_node_id": "first",
                "iterator_selector": ["list", "result"],
                "output_selector": ["in", "text"],
            },
            [("in", "text"), ("list", "result")],
        ),
        (
            {
                "type": "loop",
                "start_node_id": "first",
                "loop_count": 2,
                "logical_operator": "and",
                "break_conditions": [
                    {"variable_selector": ["in", "done"], "comparison_operator": "=", "value": "{{#goal.count#}}"},
                    {"variable_selector": ["in", "text"], "comparison_operator": "empty", "value": "{{#old.x#}}"},
                ],
            },
            [("goal", "count"), ("in", "done"), ("in", "text")],
        ),
        (
            {
                "type": "if-else",
                "cases": [
                    {
                        "case_id": "true",
                        "logical_operator": "and",
                        "conditions": [
                            {"variable_selector": ["a", "x"], "comparison_operator": "is", "value": "{{#b.y#}}"}
                        ],
                    }
                ],
            },
            [("a", "x"), ("b", "y")],
        ),
        (
            {
                "type": "http-request",
                "method": "get",
                "url": "https://example.com",
                "params": "",
                "headers": "",
                "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": "{{#login.token#}}"}},
            },
            [("login", "token")],
        ),
        (
            {
                "type": "human-input",
                "version": "2",
                "recipients_spec": [{"type": "initiator"}],
                "message_template": {"subject": "Review", "body": "{{#ask.text#}} {{#url#}}"},
                "debug_mode": {"enabled": False, "channels": []},
                # Left behind by version 1, which this version does not read.
                "delivery_methods": [None],
            },
            [("ask", "text")],
        ),
    ],
)
def test_reads_the_engine_does_not_list_are_found(data: dict[str, object], reads: list[tuple[str, str]]) -> None:
    assert _reads(data) == reads


def test_a_read_the_engine_lists_is_found_once() -> None:
    template = {"variables": [{"variable": name, "value_selector": ["ask", "text"]} for name in ("a", "b")]}

    assert _reads({"type": "template-transform", "template": "", **template}) == [("ask", "text")]


@pytest.mark.parametrize(
    "outputs",
    ["broken", [None], [{"value_selector": []}], [{"value_selector": ["sys", "query"]}], [{"value_selector": [1, 2]}]],
)
def test_what_names_no_step_is_no_read(outputs: object) -> None:
    assert _reads({"type": "end", "outputs": outputs}) == []
