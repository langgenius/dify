"""Fill in what Dify manages in a workflow graph an agent wrote, so the agent writes only the app's logic.

The agent keeps editing its own copy for many rounds and never reads the filled values back. So a missing value
that Dify manages means "keep the saved one, or make one", never "delete it".

Invariants:
- A step or connection sent as it was shown is left exactly as it is, so nothing filled in reads as an edit.
- A value the agent wrote is never replaced, and a choice only the agent can make (a model, a branch, a prompt)
  is never guessed; the graph check reports it.
- The same graph always completes to the same result.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any, Final

from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE, TRIGGER_WEBHOOK_NODE_TYPE
from graphon.enums import BuiltinNodeTypes
from graphon.graph.scoping import resolve_container_id
from services.workflow.graph_check import CONTAINER_NODE_TYPES, is_canvas_note, shape_issues
from services.workflow.node_defaults import complete_new_node_data, fill_node_data
from services.workflow_variable_reference_validator import SOURCE_HANDLE, branch_handles

_TARGET_HANDLE: Final = "target"
_CANVAS_TYPE: Final = "custom"
_AUTHORED_GRAPH_KEYS: Final = frozenset({"nodes", "edges"})

# Settings Dify makes and export shows blank or as they are; the save puts the stored value back under a blank one.
_SERVER_SETTINGS: Final[Mapping[str, tuple[str, ...]]] = {
    TRIGGER_WEBHOOK_NODE_TYPE: ("webhook_url", "webhook_debug_url"),
    TRIGGER_PLUGIN_NODE_TYPE: ("subscription_id",),
    BuiltinNodeTypes.ITERATION: ("start_node_id", "width", "height"),
    BuiltinNodeTypes.LOOP: ("start_node_id", "width", "height"),
}


@dataclass(frozen=True)
class _Container:
    """How the canvas stores one kind of container: its entry step and the marks its inner steps carry."""

    start_type: str
    start_canvas_type: str
    inside_key: str
    owner_key: str


_CONTAINERS: Final[Mapping[str, _Container]] = {
    BuiltinNodeTypes.ITERATION: _Container(
        BuiltinNodeTypes.ITERATION_START, "custom-iteration-start", "isInIteration", "iteration_id"
    ),
    BuiltinNodeTypes.LOOP: _Container(BuiltinNodeTypes.LOOP_START, "custom-loop-start", "isInLoop", "loop_id"),
}
_INSIDE_MARKS: Final = tuple(key for kind in _CONTAINERS.values() for key in (kind.inside_key, kind.owner_key))
_START_CANVAS_TYPES: Final = {kind.start_type: kind.start_canvas_type for kind in _CONTAINERS.values()}

# The canvas's own measures (web/app/components/workflow/constants.ts, node-start.ts and node-resizer.tsx).
_ORIGIN: Final = (80.0, 282.0)
_INNER_ORIGIN: Final = (128.0, 68.0)
_START_POSITION: Final = {"x": 24.0, "y": 68.0}
_START_SIZE: Final = 44.0
_STEP_WIDTH: Final = 240.0
_STEP_HEIGHT: Final = 100.0
_GAP_X: Final = 60.0
_GAP_Y: Final = 39.0
_CONTAINER_MIN: Final = (258.0, 152.0)
_CONTAINER_PADDING: Final = (16.0, 20.0)

_Node = dict[str, Any]

# The defaults of a tool's inputs, by the part of the step they are written in.
type ToolDefaults = Mapping[str, Mapping[str, Any]]
type ToolDefaultsOf = Callable[[Mapping[str, Any]], ToolDefaults]
_TOOL_VERSION_WITH_TYPED_INPUTS: Final = "2"


def no_tool_defaults(_data: Mapping[str, Any]) -> ToolDefaults:
    return {}


def complete_graph(
    sent: Mapping[str, Any], *, shown: Mapping[str, Any], tool_defaults: ToolDefaultsOf = no_tool_defaults
) -> dict[str, Any]:
    """``sent`` with every value Dify manages filled in, from ``shown`` where the step or connection is the same.

    ``tool_defaults`` answers with the defaults of the tool a step calls; it is asked only about new or edited steps.

    Preconditions: ``shown`` is the saved graph as export shows it, or empty for an app with none. Postconditions:
    changes no argument; a graph the check calls malformed comes back as it was sent.
    """
    graph = copy.deepcopy(dict(sent))
    if shape_issues(graph):
        return graph
    saved = {node["id"]: node for node in shown.get("nodes") or []}
    owners, saved_owners = _owners(graph["nodes"]), _owners(list(saved.values()))
    nodes = [
        _known_node(node, saved.get(node["id"]), moved=owners.get(node["id"]) != saved_owners.get(node["id"]))
        for node in graph["nodes"]
    ]
    kinds = {node["id"]: _CONTAINERS[_type_of(node)] for node in nodes if _type_of(node) in _CONTAINERS}
    nodes = [_completed_node(node, saved.get(node["id"]), owners, kinds, tool_defaults) for node in nodes]
    edges = list(graph.get("edges") or [])
    nodes, edges = _with_container_starts(nodes, edges, saved, shown.get("edges") or [])
    # The canvas lays out an app saved without positions itself, so such a step is not Dify's to move here.
    _place(nodes, edges, skip={node_id for node_id, node in saved.items() if not _has_position(node)})
    kept = {key: copy.deepcopy(value) for key, value in shown.items() if key not in _AUTHORED_GRAPH_KEYS}
    return {**kept, **graph, "nodes": nodes, "edges": _completed_edges(edges, nodes, shown.get("edges") or [])}


def _type_of(node: Mapping[str, Any]) -> str:
    return str(node["data"].get("type", ""))


def _known_node(node: _Node, saved: Mapping[str, Any] | None, *, moved: bool) -> _Node:
    """The step with what Dify already knows about it: its place on the canvas and the settings Dify made.

    A step ``moved`` into or out of a container keeps neither its place nor the marks of where it was.
    """
    if saved is None:
        return node
    dropped = {"data", "parentId", "position", "positionAbsolute"} if moved else {"data"}
    kept = {key: copy.deepcopy(value) for key, value in saved.items() if key not in dropped}
    server_keys = _SERVER_SETTINGS.get(_type_of(node), ()) if _type_of(node) == _type_of(saved) else ()
    settings = {
        key: copy.deepcopy(saved["data"][key])
        for key in (*server_keys, *(() if moved else _INSIDE_MARKS))
        if key in saved["data"]
    }
    return {**kept, **node, "data": {**settings, **node["data"]}}


def _owners(nodes: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The container each inner step runs in, read as the engine reads it; a step it cannot read has none."""
    by_id = {node["id"]: node for node in nodes}
    owners: dict[str, str] = {}
    for node in nodes:
        try:
            owner = resolve_container_id(node, nodes_by_id=by_id)
        except (TypeError, ValueError):
            owner = ""
        if owner in by_id and _type_of(by_id[owner]) in CONTAINER_NODE_TYPES:
            owners[node["id"]] = owner
    return owners


def _completed_node(
    node: _Node,
    saved: Mapping[str, Any] | None,
    owners: Mapping[str, str],
    kinds: Mapping[str, _Container],
    tool_defaults: ToolDefaultsOf,
) -> _Node:
    if node == saved or is_canvas_note(node):
        return node
    data = complete_new_node_data(node["data"]) if saved is None else fill_node_data(node["data"])
    if data.get("type") == BuiltinNodeTypes.TOOL and data.get("tool_node_version") == _TOOL_VERSION_WITH_TYPED_INPUTS:
        data = _with_tool_defaults(data, tool_defaults(data))
    if saved is not None:
        # A setting still as shown stays untouched: filling inside it would hide that the save must keep its secrets.
        unchanged = {key for key, value in node["data"].items() if key in saved["data"] and saved["data"][key] == value}
        data = {**data, **{key: node["data"][key] for key in unchanged}}
    completed = {"type": _START_CANVAS_TYPES.get(_type_of(node), _CANVAS_TYPE), **node, "data": data}
    owner = owners.get(node["id"])
    if owner is None:
        return completed
    data[kinds[owner].inside_key] = True
    data[kinds[owner].owner_key] = owner
    return {**completed, "parentId": owner}


def _with_tool_defaults(data: dict[str, Any], defaults: ToolDefaults) -> dict[str, Any]:
    """Add each input the step leaves out that its tool has a default for; a run would pass the tool nothing."""
    filled: dict[str, Any] = {}
    for place, values in defaults.items():
        written = data.get(place) or {}
        if isinstance(written, Mapping):
            filled[place] = {
                **{name: {"type": "constant", "value": value} for name, value in values.items()},
                **written,
            }
    return {**data, **filled}


def _with_container_starts(
    nodes: list[_Node],
    edges: list[dict[str, Any]],
    saved: Mapping[str, Mapping[str, Any]],
    shown_edges: Sequence[Mapping[str, Any]],
) -> tuple[list[_Node], list[dict[str, Any]]]:
    """Give each container the entry step the engine starts it from, connected when only one inner step can be first."""
    ids = {node["id"] for node in nodes}
    shown_sources = {edge.get("source") for edge in shown_edges}
    completed: list[_Node] = []
    added: list[_Node] = []
    links: list[dict[str, Any]] = []
    for node in nodes:
        kind = _CONTAINERS.get(_type_of(node))
        if kind is None:
            completed.append(node)
            continue
        start_id = str(node["data"].get("start_node_id") or f"{node['id']}start")
        completed.append(
            node
            if node["data"].get("start_node_id") == start_id
            else {**node, "data": {**node["data"], "start_node_id": start_id}}
        )
        if start_id not in ids:
            added.append(copy.deepcopy(dict(saved.get(start_id) or _start_node(start_id, node["id"], kind))))
        entry = _only_entry(node["id"], start_id, nodes, edges)
        # A saved start that led nowhere is unfinished work on the canvas, not something this edit left out.
        was_linked = node["id"] not in saved or start_id in shown_sources
        if entry is not None and was_linked and all(edge.get("source") != start_id for edge in edges):
            links.append({"source": start_id, "target": entry})
    return [*completed, *added], [*edges, *links]


def _start_node(start_id: str, container_id: str, kind: _Container) -> _Node:
    return {
        "id": start_id,
        "type": kind.start_canvas_type,
        "parentId": container_id,
        "position": dict(_START_POSITION),
        "selectable": False,
        "draggable": False,
        "data": {"type": kind.start_type, "title": "", "desc": "", kind.inside_key: True, kind.owner_key: container_id},
    }


def _only_entry(
    container_id: str, start_id: str, nodes: Sequence[_Node], edges: Sequence[Mapping[str, Any]]
) -> str | None:
    targets = {edge.get("target") for edge in edges}
    entries = [
        node["id"]
        for node in nodes
        if node.get("parentId") == container_id
        and node["id"] != start_id
        and node["id"] not in targets
        and not is_canvas_note(node)
    ]
    return entries[0] if len(entries) == 1 else None


def _completed_edges(
    edges: Sequence[dict[str, Any]], nodes: Sequence[_Node], shown: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Give each connection its ends, type and a unique id; the canvas adds the rest when it opens the app.

    A connection that leaves a branching step without saying which branch stays that way for the check to report.
    """
    data = {node["id"]: node["data"] for node in nodes}
    saved: dict[tuple[object, object], list[Mapping[str, Any]]] = {}
    for edge in shown:
        saved.setdefault((edge.get("source"), edge.get("target")), []).append(edge)
    taken = {edge["id"] for edge in edges if edge.get("id")}
    completed: list[dict[str, Any]] = []
    for edge in edges:
        candidates = saved.get((edge.get("source"), edge.get("target")), [])
        known = next((other for other in candidates if _same_handles(edge, other)), None)
        if known is not None:
            candidates.remove(known)
            if edge.get("id") or known.get("id") not in taken:
                edge = {**copy.deepcopy(dict(known)), **edge}
            if edge == known:
                taken.add(edge.get("id"))
                completed.append(edge)
                continue
        handles = branch_handles(data.get(edge.get("source"), {}))
        source = {"sourceHandle": SOURCE_HANDLE} if handles is None or SOURCE_HANDLE in handles else {}
        full = {"type": _CANVAS_TYPE, **source, "targetHandle": _TARGET_HANDLE, **edge}
        if not full.get("id"):
            full["id"] = _free_edge_id(full, taken)
        taken.add(full["id"])
        completed.append(full)
    return completed


def _same_handles(edge: Mapping[str, Any], saved: Mapping[str, Any]) -> bool:
    """Whether two connections between the same steps are one; ``edge`` may leave out an old target handle."""
    return edge.get("sourceHandle", SOURCE_HANDLE) == saved.get("sourceHandle", SOURCE_HANDLE) and edge.get(
        "targetHandle", saved.get("targetHandle")
    ) == saved.get("targetHandle")


def _free_edge_id(edge: Mapping[str, Any], taken: Collection[str]) -> str:
    source_handle = edge.get("sourceHandle", SOURCE_HANDLE)
    base = f"{edge.get('source')}-{source_handle}-{edge.get('target')}-{edge.get('targetHandle')}"
    names = (base if index == 0 else f"{base}-{index}" for index in range(len(taken) + 1))
    return next(name for name in names if name not in taken)


def _place(nodes: Sequence[_Node], edges: Sequence[Mapping[str, Any]], *, skip: Collection[str]) -> None:
    """Give a position to each step without one and not in ``skip``, a container's inner steps before itself."""
    scopes: dict[str | None, list[_Node]] = {}
    for node in nodes:
        scopes.setdefault(node.get("parentId"), []).append(node)
    by_id = {node["id"]: node for node in nodes}
    for parent_id in sorted(scopes, key=lambda scope: _depth(scope, by_id), reverse=True):
        origin = _ORIGIN if parent_id is None else _INNER_ORIGIN
        placed_any = _place_scope(scopes[parent_id], edges, origin=origin, skip=skip)
        if placed_any and parent_id in by_id:
            _fit(by_id[parent_id], scopes[parent_id])


def _depth(node_id: str | None, by_id: Mapping[str, _Node]) -> int:
    seen: set[str] = set()
    while node_id in by_id and node_id not in seen:
        seen.add(node_id)
        node_id = by_id[node_id].get("parentId")
    return len(seen)


def _place_scope(
    steps: Sequence[_Node],
    edges: Sequence[Mapping[str, Any]],
    *,
    origin: tuple[float, float],
    skip: Collection[str],
) -> bool:
    """Place each step right of the steps before it, moved down past any step already there."""
    by_id = {step["id"]: step for step in steps}
    before: dict[str, list[str]] = {step["id"]: [] for step in steps}
    for edge in edges:
        if edge.get("source") in by_id and edge.get("target") in by_id and edge["source"] != edge["target"]:
            before[edge["target"]].append(edge["source"])
    missing = [step_id for step_id in _in_order(before) if step_id not in skip and not _has_position(by_id[step_id])]
    boxes = {step["id"]: _box(step) for step in steps if _has_position(step)}
    for step_id in missing:
        step = by_id[step_id]
        previous = [boxes[other] for other in before[step_id] if other in boxes]
        x = max((left + width + _GAP_X for left, _, width, _ in previous), default=origin[0])
        y = previous[0][1] if previous else origin[1]
        width, height = _size(step)
        box = _free_box((x, y, width, height), list(boxes.values()))
        boxes[step_id] = box
        step["position"] = {"x": box[0], "y": box[1]}
    return bool(missing)


_Box = tuple[float, float, float, float]


def _free_box(box: _Box, others: Sequence[_Box]) -> _Box:
    x, y, width, height = box
    column = sorted((top, top + tall) for left, top, wide, tall in others if x < left + wide and left < x + width)
    for top, bottom in column:
        if top < y + height and y < bottom:
            y = bottom + _GAP_Y
    return x, y, width, height


def _in_order(before: Mapping[str, Sequence[str]]) -> list[str]:
    try:
        return list(TopologicalSorter(before).static_order())
    except CycleError:
        return list(before)


def _has_position(node: Mapping[str, Any]) -> bool:
    position = node.get("position")
    return isinstance(position, Mapping) and all(_is_number(position.get(axis)) for axis in ("x", "y"))


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(value: object, default: float) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _size(node: Mapping[str, Any]) -> tuple[float, float]:
    kind = _type_of(node)
    default = (
        (_START_SIZE, _START_SIZE)
        if kind in _START_CANVAS_TYPES
        else _CONTAINER_MIN
        if kind in CONTAINER_NODE_TYPES
        else (_STEP_WIDTH, _STEP_HEIGHT)
    )
    return _number(node.get("width"), default[0]), _number(node.get("height"), default[1])


def _box(node: Mapping[str, Any]) -> _Box:
    return (float(node["position"]["x"]), float(node["position"]["y"]), *_size(node))


def _fit(container: _Node, steps: Sequence[_Node]) -> None:
    """Grow the container to hold its steps; the canvas reads the size from the data, the engine from neither."""
    boxes = [_box(step) for step in steps if _has_position(step)]
    least = _size(container)
    right = max((x + width for x, _, width, _ in boxes), default=0.0) + _CONTAINER_PADDING[0]
    bottom = max((y + height for _, y, _, height in boxes), default=0.0) + _CONTAINER_PADDING[1]
    width, height = max(least[0], right), max(least[1], bottom)
    container.update(width=width, height=height)
    container["data"].update(width=width, height=height)
