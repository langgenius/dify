import pytest

from services.workflow.containers import read_scopes


def _node(node_id: str, node_type: str = "code", **more: object) -> dict[str, object]:
    data = more.pop("data", {})
    assert isinstance(data, dict)
    return {"id": node_id, "data": {"type": node_type, **data}, **more}


def test_each_inner_step_belongs_to_its_nearest_container() -> None:
    scopes = read_scopes(
        [
            _node("start", "start"),
            _node("each", "iteration"),
            _node("loop", "loop", parentId="each"),
            _node("a", parentId="loop"),
            _node("b", data={"iteration_id": "each", "loop_id": "loop"}),
            _node("c", data={"container_id": "each"}, parentId="loop"),
        ]
    )

    assert scopes.owners == {"loop": "each", "a": "loop", "b": "loop", "c": "each"}
    assert scopes.problems == {}
    assert scopes.same("a", "b")
    assert not scopes.same("start", "a")


@pytest.mark.parametrize(
    ("nodes", "problem"),
    [
        ([_node("a", parentId="gone")], "Step 'a' is inside 'gone', which is not in the graph"),
        (
            [_node("a", parentId="b"), _node("b")],
            "Step 'a' is inside 'b', which is not an iteration or a loop",
        ),
        ([_node("a", "loop", parentId="a")], "Step 'a' is inside itself"),
        ([_node("a", data={"loop_id": 3})], "Node 'a' data.loop_id must be a string"),
    ],
)
def test_a_container_that_cannot_be_told_is_a_problem_and_never_a_guess(
    nodes: list[dict[str, object]], problem: str
) -> None:
    scopes = read_scopes(nodes)

    assert scopes.owners == {}
    assert scopes.problems == {"a": problem}


def test_a_step_in_a_loop_that_contains_itself_still_belongs_to_it() -> None:
    nodes = [_node("x", "loop", parentId="y"), _node("y", "loop", parentId="x"), _node("a", parentId="x")]

    scopes = read_scopes(nodes)

    assert scopes.owners == {"a": "x"}
    assert set(scopes.problems) == {"x", "y"}
