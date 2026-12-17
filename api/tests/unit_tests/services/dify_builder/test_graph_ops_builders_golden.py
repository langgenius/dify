"""Golden: Dify Builder's step and edge builders, before they move into a shared builder.

Pins the exact ids, shapes and positions the builders produce today, which the existing
graph_ops tests only check loosely.
"""

import pytest

from services.dify_builder import graph_ops
from services.dify_builder.graph_ops import apply_connect, apply_create_node


def _node(node_id: str, x: float | None = None) -> dict:
    node: dict = {"id": node_id, "type": "custom", "data": {"type": "end", "title": node_id}}
    if x is not None:
        node["position"] = {"x": x, "y": 40.0}
    return node


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        pytest.param(set(), "llm", id="unused base"),
        pytest.param({"llm"}, "llm_2", id="base taken"),
        pytest.param({"llm", "llm_2"}, "llm_3", id="base and _2 taken"),
        pytest.param({"llm", "llm_3"}, "llm_2", id="gap is filled"),
        pytest.param({"llm_2"}, "llm", id="only a suffix taken"),
    ],
)
def test_next_unique_id_bumps_with_an_underscore_suffix_from_2(existing: set, expected: str):
    assert graph_ops._next_unique_id("llm", existing) == expected


def test_an_edge_is_source_dash_target_with_custom_type_and_default_handles():
    graph = {"nodes": [_node("a"), _node("b")], "edges": []}

    new_graph, _ = apply_connect(graph, "a", "b")

    assert new_graph["edges"] == [
        {
            "id": "a-b",
            "source": "a",
            "target": "b",
            "type": "custom",
            "sourceHandle": "source",
            "targetHandle": "target",
        }
    ]


def test_an_edge_id_collision_takes_the_next_suffix_and_keeps_given_handles():
    edge = graph_ops._make_edge("a", "b", "true", "in", {"a-b", "a-b_2"})

    assert edge == {
        "id": "a-b_3",
        "source": "a",
        "target": "b",
        "type": "custom",
        "sourceHandle": "true",
        "targetHandle": "in",
    }


def test_the_edge_id_ignores_the_handle():
    first = graph_ops._make_edge("a", "b", "true", None, set())
    second = graph_ops._make_edge("a", "b", "false", None, {first["id"]})

    assert (first["id"], second["id"]) == ("a-b", "a-b_2")


@pytest.mark.parametrize(
    ("nodes", "expected"),
    [
        pytest.param([], {"x": 100.0, "y": 100.0}, id="empty graph"),
        pytest.param([_node("a", 400.0)], {"x": 660.0, "y": 100.0}, id="right of the only node"),
        pytest.param([_node("a", 400.0), _node("b", -50.0)], {"x": 660.0, "y": 100.0}, id="right of the rightmost"),
        pytest.param([_node("a")], {"x": 260.0, "y": 100.0}, id="a node without a position counts as x 0"),
    ],
)
def test_a_new_node_without_a_position_goes_260_right_of_the_rightmost_at_y_100(nodes: list, expected: dict):
    new_graph, (new_id,) = apply_create_node({"nodes": nodes, "edges": []}, "end", {})

    created = next(node for node in new_graph["nodes"] if node["id"] == new_id)
    assert created["position"] == expected


def test_a_new_top_level_node_has_exactly_id_type_position_data_in_that_order():
    new_graph, (new_id,) = apply_create_node({"nodes": [], "edges": []}, "end", {})

    created = new_graph["nodes"][0]
    assert new_id == "end"
    assert list(created) == ["id", "type", "position", "data"]
    assert created["type"] == "custom"
    assert created["data"]["type"] == "end"
    assert created["data"]["title"] == "end"
    assert created["data"]["desc"] == ""
    assert created["data"]["selected"] is False


def test_the_node_type_wins_over_a_type_in_config_and_given_title_and_desc_are_kept():
    new_graph, _ = apply_create_node(
        {"nodes": [], "edges": []}, "end", {"type": "llm", "title": "Finish", "desc": "last step", "selected": True}
    )

    data = new_graph["nodes"][0]["data"]
    assert (data["type"], data["title"], data["desc"], data["selected"]) == ("end", "Finish", "last step", True)


def test_generated_node_ids_follow_the_type_then_bump():
    graph, _ = apply_create_node({"nodes": [], "edges": []}, "end", {})
    graph, _ = apply_create_node(graph, "end", {})
    graph, _ = apply_create_node(graph, "end", {})

    assert [node["id"] for node in graph["nodes"]] == ["end", "end_2", "end_3"]


def test_a_child_node_adds_parent_extent_and_z_index_at_node_level():
    container = {"id": "loop", "type": "custom", "position": {"x": 0.0, "y": 0.0}, "data": {"type": "loop"}}

    new_graph, (new_id,) = apply_create_node(
        {"nodes": [container], "edges": []}, "end", {}, position={"x": 10.0, "y": 20.0}, parent_id="loop"
    )

    created = next(node for node in new_graph["nodes"] if node["id"] == new_id)
    assert list(created) == ["id", "type", "position", "data", "parentId", "extent", "zIndex"]
    assert (created["parentId"], created["extent"], created["zIndex"]) == ("loop", "parent", 1002)
