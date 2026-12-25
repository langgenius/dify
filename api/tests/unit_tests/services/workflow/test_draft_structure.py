import pytest

from services.workflow.draft_structure import DraftStructureIssue, draft_structure_issues


def _graph(*steps: dict[str, object]) -> dict[str, object]:
    return {"nodes": [{"id": step["type"], "data": step} for step in steps], "edges": []}


_START: dict[str, object] = {"type": "start"}
_HOOK: dict[str, object] = {"type": "trigger-webhook"}
_FORM: dict[str, object] = {"type": "human-input", "title": "Ask", "form_content": 1}
_TOOL: dict[str, object] = {"type": "tool", "credential_source": "other"}


def test_every_reason_is_listed_in_the_order_the_editor_meets_them() -> None:
    found = list(draft_structure_issues(_graph(_TOOL, _FORM, _HOOK, _START)))

    assert [issue.node_id for issue in found] == [None, "human-input", "tool"]
    assert found[0] == DraftStructureIssue("Start node and trigger nodes cannot coexist in the same workflow")
    assert found[1].message == "Node 'Ask' (human-input) requires text for form_content."
    assert found[1].path == ("form_content",)
    assert found[2].message.startswith("Node tool (credential_source): ")
    assert found[2].path == ("credential_source",)


@pytest.mark.parametrize(
    "graph",
    [
        {},
        {"nodes": []},
        _graph(_START),
        _graph(_HOOK),
        _graph({"type": "llm"}),
        _graph({"type": "tool"}),
        {"nodes": [{"id": "note", "type": "custom-note", "data": _FORM}]},
    ],
)
def test_an_unfinished_graph_can_be_stored(graph: dict[str, object]) -> None:
    assert list(draft_structure_issues(graph)) == []


@pytest.mark.parametrize(
    ("nodes", "reason"),
    [
        (None, "nodes must be a list"),
        ([None], "nodes[0] must be an object"),
        ([{"data": _START}, {"data": None}], "nodes[1].data must be an object"),
        ([{"data": {"type": []}}], "nodes[0].data.type must be text"),
    ],
)
def test_a_graph_that_cannot_be_read_has_only_that_reason(nodes: object, reason: str) -> None:
    assert list(draft_structure_issues({"nodes": nodes})) == [DraftStructureIssue(f"Invalid workflow graph: {reason}.")]
