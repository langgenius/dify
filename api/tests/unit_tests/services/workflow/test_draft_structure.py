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
    assert found[1].message.startswith("Invalid HumanInput node data: ")
    assert found[2].message.startswith("Node tool (credential_source): ")
    assert found[2].path == ("credential_source",)


@pytest.mark.parametrize(
    "graph",
    [{}, {"nodes": []}, _graph(_START), _graph(_HOOK), _graph({"type": "llm"}), _graph({"type": "tool"})],
)
def test_an_unfinished_graph_can_be_stored(graph: dict[str, object]) -> None:
    assert list(draft_structure_issues(graph)) == []
