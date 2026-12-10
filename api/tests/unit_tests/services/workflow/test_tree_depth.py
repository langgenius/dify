import pytest

from services.workflow.tree_depth import validate_workflow_tree_depth


@pytest.mark.parametrize("entry", ["start", "trigger-webhook", "trigger-schedule", "trigger-plugin"])
def test_depth_uses_longest_reachable_branch_through_a_join(entry: str) -> None:
    graph = {
        "nodes": [
            {"id": "root", "data": {"type": entry}},
            *({"id": n, "data": {"type": "code"}} for n in ["a", "b", "join", "end", "unreachable"]),
        ],
        "edges": [
            {"source": source, "target": target}
            for source, target in [
                ("root", "join"),
                ("root", "a"),
                ("a", "b"),
                ("b", "join"),
                ("join", "end"),
                ("unreachable", "join"),
            ]
        ],
    }
    validate_workflow_tree_depth(graph, 5)
    with pytest.raises(ValueError, match="4 nodes per workflow branch"):
        validate_workflow_tree_depth(graph, 4)


def test_only_reachable_cycles_invalidate_depth() -> None:
    graph = {
        "nodes": [{"id": "root", "data": {"type": "start"}}, {"id": "other", "data": {"type": "code"}}],
        "edges": [{"source": "other", "target": "other"}],
    }
    validate_workflow_tree_depth(graph, 1)
    graph["edges"].append({"source": "root", "target": "other"})
    with pytest.raises(ValueError, match="cycles"):
        validate_workflow_tree_depth(graph, 100)
