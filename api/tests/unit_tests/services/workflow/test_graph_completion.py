import copy
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
import yaml

from core.workflow.node_factory import get_node_type_classes_mapping
from domain.app_folder import graph
from domain.app_folder.document import JsonMapping
from domain.app_folder.steps import ToolDefaults
from services.workflow.step_schema import NodeStepSchema

_SCHEMA = NodeStepSchema()


def _no_defaults(_data: JsonMapping) -> ToolDefaults:
    return {}


def complete_graph(
    sent: JsonMapping, *, shown: JsonMapping, tool_defaults: Callable[[JsonMapping], ToolDefaults] = _no_defaults
) -> JsonMapping:
    prepared = graph.prepare_graph(sent, shown=shown, schema=_SCHEMA, saved_keys={})
    return prepared.completed({step_id: tool_defaults(data) for step_id, data in prepared.tool_steps.items()})


def kept_settings(sent: JsonMapping, *, completed: JsonMapping, shown: JsonMapping) -> dict[str, list[str]]:
    return graph.kept_settings(sent, completed=completed, shown=shown, schema=_SCHEMA)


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


def _by_id(graph: JsonMapping) -> dict[str, dict[str, object]]:
    nodes = graph["nodes"]
    assert isinstance(nodes, list)
    return {node["id"]: node for node in nodes}


def _positions(graph: JsonMapping) -> dict[str, tuple[float, float]]:
    found: dict[str, tuple[float, float]] = {}
    for step_id, node in _by_id(graph).items():
        position = node["position"]
        assert isinstance(position, dict)
        found[step_id] = (position["x"], position["y"])
    return found


def _data(graph: JsonMapping, step_id: str) -> dict[str, object]:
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


def _links(graph: JsonMapping) -> list[tuple[object, object]]:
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


def _basic_depth(_data: Mapping[str, object]) -> dict[str, dict[str, object]]:
    return {"tool_configurations": {"depth": "basic"}}


_MODEL = {"provider": "p", "name": "m", "mode": "chat"}
_WRITTEN: dict[str, dict[str, object]] = {
    "http-request": {"method": "get", "url": "https://x"},
    "llm": {"model": _MODEL, "prompt_template": [{"role": "system", "text": "x"}]},
    "tool": {"provider_type": "builtin", "provider_id": "tavily", "tool_name": "search"},
    "code": {"code": "x", "outputs": {}},
    "knowledge-retrieval": {"query_variable_selector": ["start", "q"], "dataset_ids": []},
    "question-classifier": {"model": _MODEL, "query_variable_selector": ["start", "q"], "classes": [{"id": "1"}]},
    "if-else": {"logical_operator": "and", "conditions": [{"variable_selector": ["start", "q"]}]},
    "loop": {"loop_count": 2, "logical_operator": "and"},
    "human-input": {"form_content": "x"},
}


@pytest.mark.parametrize(
    ("node_type", "version"),
    [(node_type, version) for node_type, versions in get_node_type_classes_mapping().items() for version in versions],
)
def test_the_same_graph_sent_three_times_is_one_edit(node_type: str, version: str) -> None:
    sent = _graph(
        [_step("start", "start"), _step("a", node_type, data={"version": version, **_WRITTEN.get(node_type, {})})],
        _link("start", "a"),
    )

    first = complete_graph(sent, shown={}, tool_defaults=_basic_depth)
    second = complete_graph(sent, shown=first, tool_defaults=_basic_depth)
    third = complete_graph(sent, shown=second, tool_defaults=_basic_depth)

    assert first == second == third


def test_an_edited_step_keeps_every_setting_it_leaves_out_and_a_setting_from_the_future() -> None:
    model = {**_MODEL, "completion_params": {"temperature": 0.1}}
    saved: dict[str, object] = {
        "model": model,
        "prompt_template": [],
        "context": {"enabled": True},
        "citations": {"on": True},
    }
    sent = _graph([_step("ask", "llm", data={"title": "Answer"})])

    ask = _data(complete_graph(sent, shown=_graph([_saved("ask", 80.0, "llm", data=saved)])), "ask")

    assert {key: ask[key] for key in saved} == saved
    assert ask["title"] == "Answer"


def test_a_step_of_another_type_starts_new() -> None:
    shown = _graph([_saved("a", 80.0, "llm", data={"model": _MODEL, "vision": {"enabled": True}})])

    completed = complete_graph(_graph([_step("a", "code", data={"code": "x"})]), shown=shown)

    assert _data(completed, "a") == {
        "type": "code",
        "title": "a",
        "code": "x",
        "code_language": "python3",
        "variables": [],
    }
    assert _positions(completed)["a"] == (80.0, 282.0)


@pytest.mark.parametrize(
    ("node_type", "saved", "sent", "result"),
    [
        (
            "llm",
            {"structured_output_switch_on": False},
            {"structured_output_enabled": True},
            {"structured_output_enabled": True},
        ),
        (
            "llm",
            {"structured_output_enabled": False},
            {"structured_output_switch_on": True},
            {"structured_output_enabled": True},
        ),
        (
            "if-else",
            {"cases": [{"case_id": "vip", "logical_operator": "and", "conditions": []}]},
            {"conditions": [], "logical_operator": "or"},
            {"cases": [{"case_id": "true", "logical_operator": "or", "conditions": []}]},
        ),
        (
            "if-else",
            {"conditions": [], "logical_operator": "or"},
            {"cases": [{"case_id": "vip", "logical_operator": "and", "conditions": []}]},
            {"cases": [{"case_id": "vip", "logical_operator": "and", "conditions": []}]},
        ),
    ],
)
def test_a_saved_setting_under_its_old_name_never_overrides_a_written_one(
    node_type: str, saved: dict[str, object], sent: dict[str, object], result: dict[str, object]
) -> None:
    shown = _graph([_saved("a", 80.0, node_type, data=saved)])

    data = _data(complete_graph(_graph([_step("a", node_type, data=sent)]), shown=shown), "a")

    assert {key: data[key] for key in result} == result
    assert "structured_output_switch_on" not in data


_SAVED_TOOL: dict[str, object] = {
    "provider_type": "builtin",
    "provider_id": "tavily",
    "provider_name": "tavily",
    "plugin_id": "langgenius/tavily",
    "credential_source": "end_user",
    "tool_name": "search",
    "tool_label": "Search",
    "tool_node_version": "2",
    "tool_parameters": {"query": {"type": "constant", "value": "x"}},
    "tool_configurations": {"depth": {"type": "constant", "value": "deep"}},
    "output_schema": {"properties": {"hits": {}}},
    "retry_config": {"max_retries": 7},
}


def _tool_after(**sent: object) -> dict[str, object]:
    shown = _graph([_saved("t", 80.0, "tool", data=_SAVED_TOOL)])
    return _data(complete_graph(_graph([_step("t", "tool", data=sent)]), shown=shown, tool_defaults=_basic_depth), "t")


def test_a_tool_step_keeps_the_tool_it_does_not_mention() -> None:
    data = _tool_after(title="Find")

    assert {key: data[key] for key in _SAVED_TOOL} == _SAVED_TOOL


@pytest.mark.parametrize("sent", [{"tool_name": "extract"}, {"tool_name": "extract", "tool_configurations": {}}])
def test_another_tool_gets_its_own_defaults_and_keeps_its_providers_account(sent: dict[str, object]) -> None:
    data = _tool_after(**sent)

    assert data["tool_configurations"] == {"depth": {"type": "constant", "value": "basic"}}
    assert data["tool_parameters"] == {}
    assert {"tool_label", "output_schema"}.isdisjoint(data)
    assert (data["plugin_id"], data["credential_source"]) == ("langgenius/tavily", "end_user")
    assert data["retry_config"] == {"max_retries": 7}


def test_another_provider_keeps_nothing_of_the_old_ones_account() -> None:
    data = _tool_after(provider_id="google", tool_name="search")

    assert {"plugin_id", "provider_name", "credential_source", "output_schema"}.isdisjoint(data)


def test_a_value_of_another_type_is_an_edit() -> None:
    shown = _graph([_saved("a", 80.0, data={"limit": False})])

    assert _data(complete_graph(_graph([_step("a", data={"limit": 0})]), shown=shown), "a")["limit"] == 0
    assert complete_graph(_graph([_step("a", data={"limit": 0})]), shown=shown) != shown


def test_only_the_chosen_settings_a_changed_step_left_out_are_named() -> None:
    saved: dict[str, object] = {
        "model": _MODEL,
        "prompt_template": [],
        "context": {"enabled": False, "variable_selector": []},
        "memory": {},
    }
    shown = _graph(
        [
            _saved("ask", 80.0, "llm", data={**saved, "model_selector": ["env", "M"], "selected": True}),
            _saved("same", 380.0, "llm", data={**saved, "model_selector": ["env", "M"]}),
        ]
    )
    sent = _graph([_step("ask", "llm", data={"model": {**_MODEL, "name": "n"}}), _step("same", "llm"), _step("new")])

    kept = kept_settings(sent, completed=complete_graph(sent, shown=shown), shown=shown)

    assert kept == {"ask": ["model_selector"]}


def test_going_back_to_the_old_condition_list_is_an_edit() -> None:
    def old(value: str) -> dict[str, object]:
        return {"logical_operator": "and", "conditions": [{"variable_selector": ["start", "q"], "value": value}]}

    def cases(value: str) -> dict[str, object]:
        return {"cases": [{"case_id": "true", **old(value)}]}

    shown = _graph([_saved("a", 80.0, "if-else", data={**old("one"), **cases("two")})])

    completed = complete_graph(_graph([_step("a", "if-else", data=old("one"))]), shown=shown)

    assert _data(completed, "a")["cases"] == cases("one")["cases"]
    assert "conditions" not in _data(completed, "a")


def test_another_version_of_a_step_that_leaves_its_type_out_starts_new_with_that_type() -> None:
    shown = _graph([_saved("ask", 80.0, "human-input", data={"version": "1", "form_content": "old"})])
    sent = _graph([{"id": "ask", "data": {"title": "New", "version": "2"}}])

    data = _data(complete_graph(sent, shown=shown), "ask")

    assert (data["type"], data["version"], data["title"]) == ("human-input", "2", "New")
    assert "form_content" not in data


def test_an_edge_an_older_draft_left_malformed_does_not_stop_its_repair() -> None:
    nodes = [_saved("start", 80.0, "start"), _saved("end", 380.0, "end")]
    shown = _graph(nodes, {**_link("start", "end"), "id": "e", "sourceHandle": ["x"]})
    sent = _graph(nodes, _link("start", "end"))

    [edge] = complete_graph(sent, shown=shown)["edges"]

    assert (edge["source"], edge["target"], edge["sourceHandle"]) == ("start", "end", "source")


def test_a_malformed_entry_name_is_left_for_the_check() -> None:
    completed = complete_graph(_graph([_step("L", "loop", data={"start_node_id": ["z"]})]), shown={})

    assert [node["id"] for node in completed["nodes"]] == ["L"]
    assert _data(completed, "L")["start_node_id"] == ["z"]


def test_a_saved_container_that_never_named_its_entry_is_no_edit() -> None:
    entry = {**_saved("Lstart", 24.0, "loop-start"), "parentId": "L"}
    shown = _graph([_saved("L", 80.0, "loop"), entry])

    assert complete_graph(shown, shown=shown)["nodes"] == shown["nodes"]


def test_a_new_entry_never_takes_the_id_another_container_names() -> None:
    sent = _graph([_step("K", "loop", data={"start_node_id": "Lstart"}), _step("L", "loop")])

    completed = complete_graph(sent, shown={})

    starts = {node_id: _data(completed, node_id)["start_node_id"] for node_id in ("K", "L")}
    assert starts == {"K": "Lstart", "L": "Lstart-1"}
    assert {node["id"] for node in completed["nodes"]} == {"K", "L", "Lstart", "Lstart-1"}


def test_a_connection_out_of_the_container_does_not_stand_in_for_the_entrys_own() -> None:
    inner = [{**_step("X", "loop-start"), "parentId": "L"}, {**_step("a"), "parentId": "L"}]
    sent = _graph([_step("end", "end"), _step("L", "loop", data={"start_node_id": "X"}), *inner], _link("X", "end"))

    edges = {(edge["source"], edge["target"]) for edge in complete_graph(sent, shown={})["edges"]}

    assert edges == {("X", "end"), ("X", "a")}


def test_a_saved_connection_out_of_the_container_is_neither_doubled_nor_brought_back() -> None:
    inner = [{**_step("X", "loop-start"), "parentId": "L"}, {**_step("a"), "parentId": "L"}]
    steps = [_step("end", "end"), _step("L", "loop", data={"start_node_id": "X"}), *inner]
    saved = _graph(steps, _link("X", "end"))

    def ends(sent: dict[str, object]) -> list[tuple[str, str]]:
        return [(edge["source"], edge["target"]) for edge in complete_graph(sent, shown=saved)["edges"]]

    assert ends(saved) == [("X", "end")]
    assert ends(_graph(steps)) == []


def test_the_canvas_view_is_the_canvass_own() -> None:
    view = {"x": 1.0, "y": 2.0, "zoom": 0.5}
    step = _saved("start", 80.0, "start")
    moved: dict[str, object] = {"viewport": {"x": 9.0, "y": 9.0, "zoom": 1.0}}
    unsaid: dict[str, object] = {}

    for sent in (unsaid, moved):
        assert (
            complete_graph({**_graph([step]), **sent}, shown={**_graph([step]), "viewport": view})["viewport"] == view
        )
        assert "viewport" not in complete_graph({**_graph([step]), **sent}, shown={})


def test_a_connection_id_never_repeats() -> None:
    sent = _graph(
        [_step("a"), _step("b")],
        _link("a", "b"),
        _link("a", "b"),
        _link("b", "a", id="a-source-b-target"),
    )

    ids = [edge["id"] for edge in complete_graph(sent, shown={})["edges"]]

    assert ids == ["a-source-b-target-1", "a-source-b-target-2", "a-source-b-target"]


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


@pytest.mark.parametrize("config", [{"type": "bearer"}, {"type": "bearer", "api_key": "  "}])
def test_a_blank_key_on_an_older_step_is_no_change(config: dict[str, object]) -> None:
    def call(settings: dict[str, object]) -> dict[str, object]:
        data = {"type": "http-request", "url": "https://x", "authorization": {"type": "api-key", "config": settings}}
        return {"id": "call", "position": {"x": 80.0, "y": 282.0}, "data": data}

    shown = _graph([call({"type": "bearer", "api_key": ""})])

    assert complete_graph(_graph([call(config)]), shown=shown, tool_defaults=lambda _data: {}) == shown
