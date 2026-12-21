import copy
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml

from services.workflow.graph_completion import complete_graph


def _step(step_id: str, step_type: str = "template-transform", **wrapper: object) -> dict[str, object]:
    data: dict[str, object] = {"type": step_type, "title": step_id}
    extra = wrapper.pop("data", {})
    assert isinstance(extra, dict)
    return {"id": step_id, "data": {**data, **extra}, **wrapper}


def _saved(step_id: str, x: float, step_type: str = "template-transform", **wrapper: object) -> dict[str, object]:
    return _step(step_id, step_type, type="custom", position={"x": x, "y": 282.0}, **wrapper)


def _link(source: str, target: str, **more: object) -> dict[str, object]:
    return {"source": source, "target": target, **more}


def _graph(nodes: list[dict[str, object]], *edges: dict[str, object]) -> dict[str, object]:
    return {"nodes": nodes, "edges": list(edges)}


def _by_id(graph: dict[str, object]) -> dict[str, dict[str, object]]:
    nodes = graph["nodes"]
    assert isinstance(nodes, list)
    return {node["id"]: node for node in nodes}


def _positions(graph: dict[str, object]) -> dict[str, tuple[float, float]]:
    found: dict[str, tuple[float, float]] = {}
    for step_id, node in _by_id(graph).items():
        position = node["position"]
        assert isinstance(position, dict)
        found[step_id] = (position["x"], position["y"])
    return found


def _data(graph: dict[str, object], step_id: str) -> dict[str, object]:
    data = _by_id(graph)[step_id]["data"]
    assert isinstance(data, dict)
    return data


def test_a_new_app_of_steps_and_connections_only_is_laid_out_left_to_right() -> None:
    sent = _graph(
        [_step("start", "start"), _step("a"), _step("b"), _step("end", "end")],
        _link("start", "a"),
        _link("start", "b"),
        _link("a", "end"),
        _link("b", "end"),
    )

    completed = complete_graph(sent, shown={})

    assert _positions(completed) == {
        "start": (80.0, 282.0),
        "a": (380.0, 282.0),
        "b": (380.0, 421.0),
        "end": (680.0, 282.0),
    }
    assert completed["edges"][0] == {
        "id": "start-source-a-target",
        "source": "start",
        "sourceHandle": "source",
        "target": "a",
        "targetHandle": "target",
        "type": "custom",
    }
    assert complete_graph(sent, shown={}) == completed


def test_a_completed_graph_completes_to_itself() -> None:
    completed = complete_graph(
        _graph([_step("start", "start"), _step("loop", "loop"), _step("in", parentId="loop")], _link("start", "loop")),
        shown={},
    )

    assert complete_graph(completed, shown=completed) == completed
    assert complete_graph(completed, shown={}) == completed


def test_a_second_round_without_the_filled_values_changes_nothing() -> None:
    first = _graph(
        [_step("start", "start"), _step("loop", "loop"), _step("in", parentId="loop")], _link("start", "loop")
    )
    shown = {**complete_graph(first, shown={}), "viewport": {"x": 1, "y": 2, "zoom": 1}}

    assert complete_graph(first, shown=shown) == shown


def test_what_was_sent_as_shown_stays_as_it_is_even_when_unfinished() -> None:
    shown = _graph(
        [
            _step("start", "start"),
            _step("ask", "llm"),
            _step("loop", "loop", data={"start_node_id": "first"}),
            _step("first", "loop-start", parentId="loop"),
            _step("in", parentId="loop"),
        ],
        _link("start", "ask"),
    )

    assert complete_graph(copy.deepcopy(shown), shown=shown) == shown


def test_an_edited_step_keeps_the_place_and_address_dify_gave_it() -> None:
    shown = _graph(
        [
            _saved("hook", 900.0, "trigger-webhook", data={"webhook_url": "", "webhook_debug_url": ""}),
            _saved("a", 1200.0),
        ],
        _link("hook", "a", id="e-1", sourceHandle="source", targetHandle="target", type="custom", data={"k": 1}),
    )
    sent = _graph([_step("hook", "trigger-webhook", data={"title": "Order in"}), _step("a")], _link("hook", "a"))

    completed = complete_graph(sent, shown=shown)

    assert _positions(completed) == {"hook": (900.0, 282.0), "a": (1200.0, 282.0)}
    hook = _data(completed, "hook")
    assert (hook["title"], hook["webhook_url"], hook["webhook_debug_url"]) == ("Order in", "", "")
    assert completed["edges"] == shown["edges"]


def test_a_new_step_goes_beside_the_one_before_it_without_covering_or_moving_others() -> None:
    saved = [_saved("start", 80.0, "start"), _saved("end", 380.0, "end")]
    shown = _graph(saved, _link("start", "end"))
    nodes = [*copy.deepcopy(saved), _step("new")]

    completed = complete_graph(_graph(nodes, _link("start", "new"), _link("new", "end")), shown=shown)

    assert _positions(completed) == {"start": (80.0, 282.0), "end": (380.0, 282.0), "new": (380.0, 421.0)}


def test_many_unconnected_steps_never_overlap() -> None:
    completed = complete_graph(_graph([_step(f"s{index}") for index in range(1500)]), shown={})

    assert len(set(_positions(completed).values())) == 1500


def test_a_new_loop_gets_its_start_its_marks_and_a_size_that_holds_its_steps() -> None:
    sent = _graph(
        [_step("loop", "loop"), _step("a", parentId="loop"), _step("b", parentId="loop")],
        _link("a", "b"),
    )

    completed = complete_graph(sent, shown={})

    nodes = _by_id(completed)
    assert _data(completed, "loop")["start_node_id"] == "loopstart"
    assert (nodes["loopstart"]["type"], nodes["loopstart"]["parentId"]) == ("custom-loop-start", "loop")
    assert [edge["target"] for edge in completed["edges"] if edge["source"] == "loopstart"] == ["a"]
    assert (_data(completed, "a")["isInLoop"], _data(completed, "a")["loop_id"]) == (True, "loop")
    assert _positions(completed)["a"] == (128.0, 68.0)
    assert _positions(completed)["b"] == (428.0, 68.0)
    assert (_data(completed, "loop")["width"], _data(completed, "loop")["height"]) == (684.0, 188.0)


def test_a_loop_whose_first_step_is_unclear_is_left_for_the_check() -> None:
    sent = _graph([_step("loop", "loop"), _step("a", parentId="loop"), _step("b", parentId="loop")])

    assert complete_graph(sent, shown={})["edges"] == []


def _links(graph: dict[str, object]) -> list[tuple[object, object]]:
    edges = graph["edges"]
    assert isinstance(edges, list)
    return [(edge["source"], edge["target"]) for edge in edges]


def test_the_entry_step_of_a_loop_never_takes_the_id_of_another_step() -> None:
    sent = _graph([_step("loop", "loop"), _step("loopstart"), _step("a", parentId="loop")], _link("loop", "loopstart"))

    completed = complete_graph(sent, shown={})

    assert _data(completed, "loop")["start_node_id"] == "loopstart-1"
    assert _data(completed, "loopstart")["type"] == "template-transform"
    assert _links(completed) == [("loop", "loopstart"), ("loopstart-1", "a")]


def test_the_first_step_put_into_an_empty_saved_loop_is_connected() -> None:
    shown = complete_graph(_graph([_step("loop", "loop")]), shown={})
    sent = _graph([_step("loop", "loop"), _step("a", parentId="loop")])

    assert _links(complete_graph(sent, shown=shown)) == [("loopstart", "a")]


def test_a_new_first_step_is_connected_and_a_stray_step_leaves_the_saved_entry_alone() -> None:
    inner = [_step("loop", "loop"), _step("a", parentId="loop")]
    shown = complete_graph(_graph(inner), shown={})
    more = [*inner, _step("b", parentId="loop")]

    before = complete_graph(_graph(more, _link("b", "a")), shown=shown)
    stray = complete_graph(_graph(more), shown=shown)

    assert sorted(_links(before)) == [("b", "a"), ("loopstart", "b")]
    assert _links(stray) == [("loopstart", "a")]


def test_an_entry_the_agent_named_wrongly_stays_for_the_check_to_report() -> None:
    sent = _graph([_step("loop", "loop", data={"start_node_id": "x"}), _step("x"), _step("a", parentId="loop")])

    completed = complete_graph(sent, shown={})

    assert _data(completed, "loop")["start_node_id"] == "x"
    assert _links(completed) == []


def test_an_old_loop_that_starts_at_an_ordinary_step_keeps_it() -> None:
    loop = _step("loop", "loop", data={"start_node_id": "a"})
    sent = _graph([loop, _step("a", parentId="loop"), _step("b", parentId="loop")], _link("a", "b"))

    completed = complete_graph(sent, shown={})

    assert sorted(_by_id(completed)) == ["a", "b", "loop"]
    assert _links(completed) == [("a", "b")]


def test_a_saved_loop_without_an_entry_stays_unfinished_until_it_is_edited() -> None:
    shown = _graph([_step("loop", "loop", data={"loop_count": 3})])

    assert complete_graph(copy.deepcopy(shown), shown=shown) == shown
    edited = complete_graph(_graph([_step("loop", "loop", data={"loop_count": 4})]), shown=shown)
    assert _data(edited, "loop")["start_node_id"] == "loopstart"


def test_an_entry_the_loop_does_not_name_is_used() -> None:
    sent = _graph(
        [_step("loop", "loop"), _step("first", "loop-start", parentId="loop"), _step("a", parentId="loop")],
    )

    completed = complete_graph(sent, shown={})

    assert _data(completed, "loop")["start_node_id"] == "first"
    assert _links(completed) == [("first", "a")]


def test_a_connection_with_empty_handles_is_the_same_as_one_without() -> None:
    saved = _link("a", "b", id="a-b", sourceHandle=None, targetHandle=None, type="custom")
    shown = _graph([_saved("a", 80.0), _saved("b", 380.0)], saved)

    assert complete_graph(_graph([_step("a"), _step("b")], _link("a", "b")), shown=shown)["edges"] == [saved]
    [new] = complete_graph(_graph([_step("a"), _step("b")], _link("a", "b", sourceHandle=None)), shown={})["edges"]
    assert (new["sourceHandle"], new["targetHandle"]) == ("source", "target")


def test_a_step_marked_with_its_loop_only_in_its_data_is_placed_in_that_loop() -> None:
    sent = _graph([_step("each", "iteration"), _step("a", data={"iteration_id": "each"})])

    assert _by_id(complete_graph(sent, shown={}))["a"]["parentId"] == "each"


def test_a_step_moved_out_of_a_loop_keeps_no_mark_of_it() -> None:
    inner = _saved("a", 128.0, parentId="loop", data={"isInLoop": True, "loop_id": "loop"})
    shown = _graph([_saved("loop", 80.0, "loop"), inner])

    completed = complete_graph(_graph([_step("loop", "loop"), _step("a")]), shown=shown)

    assert "parentId" not in _by_id(completed)["a"]
    assert {"isInLoop", "loop_id"}.isdisjoint(_data(completed, "a"))
    assert _positions(completed)["a"] == (80.0, 473.0)


def test_a_connection_saved_with_an_old_handle_keeps_it() -> None:
    old = _link("a", "b", id="a-b", sourceHandle="source", targetHandle="a", type="custom")
    shown = _graph([_saved("a", 80.0), _saved("b", 380.0)], old)

    assert complete_graph(_graph([_step("a"), _step("b")], _link("a", "b")), shown=shown)["edges"] == [old]


def test_a_step_moved_into_a_loop_gets_a_new_place() -> None:
    shown = _graph([_saved("loop", 80.0, "loop"), _saved("a", 5000.0)])
    sent = _graph([_saved("loop", 80.0, "loop"), _step("a", parentId="loop")])

    assert _positions(complete_graph(sent, shown=shown))["a"] == (128.0, 68.0)


def test_a_missing_choice_is_not_filled_in() -> None:
    sent = _graph(
        [_step("ask", "llm"), _step("if", "if-else", data={"cases": [{"case_id": "vip"}]}), _step("a")],
        _link("if", "a"),
    )

    completed = complete_graph(sent, shown={})

    ask = _data(completed, "ask")
    assert "model" not in ask
    assert "prompt_template" not in ask
    assert ask["context"] == {"enabled": False, "variable_selector": []}
    assert "sourceHandle" not in completed["edges"][0]


def test_an_old_tool_step_does_not_become_a_new_version_when_edited() -> None:
    shown = _graph([_saved("search", 80.0, "tool", data={"tool_configurations": {"top_k": 3}})])
    sent = _graph([_step("search", "tool", data={"title": "Find", "tool_configurations": {"top_k": 3}})])

    assert "tool_node_version" not in _data(complete_graph(sent, shown=shown), "search")
    assert _data(complete_graph(sent, shown={}), "search")["tool_node_version"] == "2"


def test_a_tool_input_left_out_gets_the_tools_default_and_a_written_one_stays() -> None:
    asked: list[object] = []

    def tool_defaults(data: Mapping[str, object]) -> dict[str, dict[str, object]]:
        asked.append(data["title"])
        return {"tool_parameters": {"limit": 5}, "tool_configurations": {"depth": "basic", "raw": False}}

    written = {"depth": {"type": "constant", "value": "deep"}}
    old = _saved("old", 80.0, "tool", data={"tool_configurations": {"depth": "basic"}})
    sent = _graph(
        [
            copy.deepcopy(old),
            _step("new", "tool", data={"tool_configurations": written}),
            _step("broken", "tool", data={"tool_parameters": "x", "tool_configurations": None}),
        ]
    )

    completed = complete_graph(sent, shown=_graph([old]), tool_defaults=tool_defaults)

    assert _data(completed, "new")["tool_parameters"] == {"limit": {"type": "constant", "value": 5}}
    assert _data(completed, "new")["tool_configurations"] == {**written, "raw": {"type": "constant", "value": False}}
    assert (_data(completed, "broken")["tool_parameters"], _data(completed, "broken")["tool_configurations"]) == (
        "x",
        None,
    )
    assert _by_id(completed)["old"] == old
    assert asked == ["new", "broken"]


def test_a_connection_id_never_repeats() -> None:
    sent = _graph(
        [_step("a"), _step("b")],
        _link("a", "b"),
        _link("a", "b"),
        _link("b", "a", id="a-source-b-target"),
    )

    ids = [edge["id"] for edge in complete_graph(sent, shown={})["edges"]]

    assert ids == ["a-source-b-target-1", "a-source-b-target-2", "a-source-b-target"]


def test_a_malformed_graph_comes_back_as_sent() -> None:
    malformed: list[dict[str, object]] = [
        {},
        {"nodes": "x"},
        {"nodes": [1]},
        {"nodes": [{"id": "a"}]},
        _graph([_step("a"), _step("a")]),
        _graph([_step("a", parentId=[])]),
        _graph([_step("a")], _link("a", "a", id=[1])),
    ]
    for sent in malformed:
        assert complete_graph(sent, shown=_graph([_saved("a", 80.0)])) == sent


def test_completing_changes_neither_argument() -> None:
    sent = _graph([_step("loop", "loop"), _step("a", parentId="loop")])
    shown = _graph([_saved("loop", 80.0, "loop")])
    before = copy.deepcopy((sent, shown))

    complete_graph(sent, shown=shown)

    assert (sent, shown) == before


_APPS = sorted((Path(__file__).parents[3] / "fixtures" / "workflow").glob("*.yml"))
_STARTS = ("iteration-start", "loop-start")
_MANAGED_DATA = ("start_node_id", "width", "height", "isInIteration", "isInLoop", "iteration_id", "loop_id")


def _as_an_agent_keeps_it(graph: dict[str, list[dict[str, object]]]) -> dict[str, object]:
    """Only what an agent writes: each step's own settings and its container, and which step leads to which."""
    nodes: list[dict[str, object]] = []
    starts: set[object] = set()
    for node in graph["nodes"]:
        data = node["data"]
        assert isinstance(data, dict)
        if data.get("type") in _STARTS:
            starts.add(node["id"])
        else:
            own = {key: value for key, value in data.items() if key not in _MANAGED_DATA}
            nodes.append({key: node[key] for key in ("id", "parentId") if key in node} | {"data": own})
    edges = [
        {key: edge[key] for key in ("source", "sourceHandle", "target") if edge.get(key) not in (None, "source")}
        for edge in graph["edges"]
        if edge["source"] not in starts
    ]
    return {"nodes": nodes, "edges": edges}


@pytest.mark.parametrize("path", _APPS, ids=lambda path: path.stem)
def test_a_real_app_comes_back_whole_from_only_what_an_agent_writes(path: Path) -> None:
    shown = yaml.safe_load(path.read_text())["workflow"]["graph"]
    before = copy.deepcopy(shown)

    completed = complete_graph(_as_an_agent_keeps_it(shown), shown=shown)

    assert completed["nodes"] == shown["nodes"]
    assert completed["edges"] == shown["edges"]
    assert complete_graph(shown, shown=shown) == before
