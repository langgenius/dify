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
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any, Final

from graphon.enums import BuiltinNodeTypes
from services.workflow.containers import CONTAINERS, INSIDE_MARKS, START_CANVAS_TYPES, Container, read_scopes
from services.workflow.graph_check import is_canvas_note, shape_issues, well_formed_parts
from services.workflow.graph_diff import DATA_UI_KEYS
from services.workflow.http_keys import with_blank_key
from services.workflow.kept_values import same_value
from services.workflow.node_defaults import (
    TOOL_NODE_VERSION,
    complete_new_node_data,
    current_shape,
    fill_node_data,
)
from services.workflow.tool_credentials import ToolCredentialConfig
from services.workflow_variable_reference_validator import SOURCE_HANDLE, branch_handles

_TARGET_HANDLE: Final = "target"
_CANVAS_TYPE: Final = "custom"
_HANDLE_KEYS: Final = frozenset({"sourceHandle", "targetHandle"})
_EDGE_ID_PARTS: Final = ("source", "sourceHandle", "target", "targetHandle")
# Where the canvas was left; only the canvas moves it.
CANVAS_VIEW_KEY: Final = "viewport"
_AUTHORED_GRAPH_KEYS: Final = frozenset({"nodes", "edges"})

# What makes a saved step the same configuration, with what a step that does not say it has.
_CONFIGURATION: Final = {"type": "", "version": "1", "agent_node_kind": ""}
_WHERE_IT_RUNS: Final = frozenset({*INSIDE_MARKS, "container_id"})
_PROVIDER_KEYS: Final = ("provider_type", "provider_id")
_TOOL_KEYS: Final = (*_PROVIDER_KEYS, "tool_name", "tool_node_version")
# What a tool step says about the one tool, or the one provider, it calls; another one has its own.
_ABOUT_THE_TOOL: Final = frozenset(
    {
        "tool_label",
        "tool_description",
        "tool_parameters",
        "tool_configurations",
        "output_schema",
        "paramSchemas",
        "params",
    }
)
_ABOUT_THE_PROVIDER: Final = frozenset(
    {
        "provider_name",
        "provider_icon",
        "provider_icon_dark",
        "plugin_id",
        "plugin_unique_identifier",
        "is_team_authorization",
        *ToolCredentialConfig.model_fields,
    }
)
# Kept settings nobody has to look at again: the canvas's own, and what every step says about itself.
_NOT_WORTH_NAMING: Final = frozenset(
    {*DATA_UI_KEYS, *_CONFIGURATION, *_WHERE_IT_RUNS, "start_node_id", "width", "height"}
)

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
    saved = _Drawing.of(*well_formed_parts(shown))
    owners = read_scopes(graph["nodes"]).owners
    nodes = [
        _completed_node(node, saved.nodes.get(node["id"]), owner, saved.owners.get(node["id"]), tool_defaults)
        for node, owner in ((node, owners.get(node["id"])) for node in graph["nodes"])
    ]
    kinds = {node["id"]: kind for node in nodes if (kind := CONTAINERS.get(_type_of(node)))}
    nodes = [
        node if same_value(node, saved.nodes.get(node["id"])) else _marked_inside(node, owners.get(node["id"]), kinds)
        for node in nodes
    ]
    drawing = _with_container_starts(_Drawing.of(nodes, graph.get("edges") or []), saved)
    # The canvas lays out an app saved without positions itself, so such a step is not Dify's to move here.
    _place(drawing, skip={node_id for node_id, node in saved.nodes.items() if not _has_position(node)})
    kept = {key: copy.deepcopy(value) for key, value in shown.items() if key not in _AUTHORED_GRAPH_KEYS}
    written = {key: value for key, value in graph.items() if key != CANVAS_VIEW_KEY}
    return {**kept, **written, "nodes": list(drawing.nodes.values()), "edges": _completed_edges(drawing, saved.edges)}


@dataclass(frozen=True)
class _Drawing:
    """A graph with what the completion looks up in it: its steps by id and the container of each inner step."""

    nodes: Mapping[str, _Node]
    edges: Sequence[dict[str, Any]]
    owners: Mapping[str, str]

    @classmethod
    def of(cls, nodes: Sequence[_Node], edges: Sequence[dict[str, Any]]) -> _Drawing:
        return cls({node["id"]: node for node in nodes}, edges, read_scopes(nodes).owners)

    def inside(self, container_id: str) -> tuple[frozenset[str], frozenset[tuple[str, str]]]:
        """The steps of a container other than its entry step, and the connections between them."""
        steps = frozenset(
            node_id
            for node_id, owner in self.owners.items()
            if owner == container_id
            and _type_of(self.nodes[node_id]) not in START_CANVAS_TYPES
            and not is_canvas_note(self.nodes[node_id])
        )
        links = ((str(edge.get("source")), str(edge.get("target"))) for edge in self.edges)
        return steps, frozenset((source, target) for source, target in links if source in steps and target in steps)

    def first_steps(self, container_id: str) -> frozenset[str]:
        """The inner steps nothing in the container leads to."""
        steps, links = self.inside(container_id)
        return steps - {target for _, target in links}

    def is_entry_of(self, step_id: str, container_id: str, kind: Container) -> bool:
        node = self.nodes.get(step_id)
        return node is not None and _type_of(node) == kind.start_type and self.owners.get(step_id) == container_id


def _type_of(node: Mapping[str, Any]) -> str:
    return str(node["data"].get("type", ""))


def _completed_node(
    node: _Node,
    saved: Mapping[str, Any] | None,
    owner: str | None,
    saved_owner: str | None,
    tool_defaults: ToolDefaultsOf,
) -> _Node:
    """The step with what it leaves out: from its saved version, or as a new step gets it.

    A step moved into or out of a container keeps neither its place nor the marks of where it was.
    """
    sent, wrapper, settings = node["data"], node, None
    if saved is not None:
        # A step that does not say its type keeps it, whatever else changes.
        sent = {**{key: value for key, value in saved["data"].items() if key == "type"}, **sent}
        moved = owner != saved_owner
        dropped = {"data", "parentId", "position", "positionAbsolute"} if moved else {"data"}
        wrapper = {**{key: copy.deepcopy(value) for key, value in saved.items() if key not in dropped}, **node}
        known = current_shape(saved["data"])
        as_shown = {**wrapper, "data": with_blank_key({**known, **current_shape(sent)})}
        if not moved and same_value(as_shown, {**saved, "data": with_blank_key(known)}):
            return copy.deepcopy(dict(saved))
        settings = _kept_settings(sent, saved["data"], moved=moved)
    if is_canvas_note(wrapper):
        return {**wrapper, "data": {**(settings or {}), **sent}}
    data = _completed_data(sent, settings, tool_defaults)
    kind = str(data.get("type", ""))
    return {"type": START_CANVAS_TYPES.get(kind, _CANVAS_TYPE), **wrapper, "data": data}


def _kept_settings(sent: Mapping[str, Any], saved: Mapping[str, Any], *, moved: bool) -> dict[str, Any] | None:
    """The saved settings a step keeps where it leaves them out; None when it is another kind of step now."""
    if _differs(sent, saved, _CONFIGURATION, _CONFIGURATION):
        return None
    dropped: frozenset[str] = _WHERE_IT_RUNS if moved else frozenset()
    if saved.get("type") == BuiltinNodeTypes.TOOL and _differs(sent, saved, _TOOL_KEYS):
        dropped |= _ABOUT_THE_TOOL
    if saved.get("type") == BuiltinNodeTypes.TOOL and _differs(sent, saved, _PROVIDER_KEYS):
        dropped |= _ABOUT_THE_PROVIDER
    return {key: copy.deepcopy(value) for key, value in current_shape(saved).items() if key not in dropped}


def _differs(
    sent: Mapping[str, Any], saved: Mapping[str, Any], keys: Iterable[str], unsaid: Mapping[str, str] | None = None
) -> bool:
    """Whether ``sent`` says something else than ``saved`` about any of ``keys``; leaving one out says the same."""
    default = unsaid or {}
    return any(key in sent and sent[key] != saved.get(key, default.get(key)) for key in keys)


def _completed_data(
    sent: Mapping[str, Any], settings: Mapping[str, Any] | None, tool_defaults: ToolDefaultsOf
) -> dict[str, Any]:
    if settings is None:
        data, untouched = complete_new_node_data(with_blank_key(sent)), {}
    else:
        written = with_blank_key({**settings, **current_shape(sent)})
        # A setting still as shown stays as it is: filling inside it would hide that the save must keep its secrets.
        untouched = {key: value for key, value in settings.items() if same_value(written[key], value)}
        data = {**fill_node_data(written), **untouched}
    if data.get("type") == BuiltinNodeTypes.TOOL and data.get("tool_node_version") == TOOL_NODE_VERSION:
        defaults = {place: values for place, values in tool_defaults(data).items() if place not in untouched}
        return _with_tool_defaults(data, defaults)
    return data


def _marked_inside(node: _Node, owner: str | None, kinds: Mapping[str, Container]) -> _Node:
    if owner is None or is_canvas_note(node):
        return node
    marks = {kinds[owner].inside_key: True, kinds[owner].owner_key: owner}
    return {**node, "parentId": owner, "data": {**node["data"], **marks}}


def kept_settings(
    sent: Mapping[str, Any], *, completed: Mapping[str, Any], shown: Mapping[str, Any]
) -> dict[str, list[str]]:
    """The settings each changed step left out and kept from its saved version, by step id.

    Leaves out empty settings and those a new step gets as well, since nobody chose them. Preconditions:
    ``completed`` is what ``complete_graph`` made of ``sent`` and ``shown``, and none of them is malformed.
    """
    written = {node["id"]: node["data"] for node in sent["nodes"]}
    saved = {node["id"]: node["data"] for node in well_formed_parts(shown)[0]}
    changed = {
        node["id"]: node["data"]
        for node in completed["nodes"]
        if node["id"] in written and node["id"] in saved and not same_value(node["data"], saved[node["id"]])
    }
    named = {
        node_id: _chosen_before(data, written=written[node_id], saved=saved[node_id])
        for node_id, data in changed.items()
    }
    return {node_id: names for node_id, names in named.items() if names}


def _chosen_before(data: Mapping[str, Any], *, written: Mapping[str, Any], saved: Mapping[str, Any]) -> list[str]:
    new = complete_new_node_data({"type": data.get("type"), **written})
    return [
        key
        for key, value in data.items()
        if key not in written
        and key not in _NOT_WORTH_NAMING
        and key in saved
        and same_value(value, saved[key])
        and value not in (None, "", [], {})
        and not (key in new and same_value(value, new[key]))
    ]


def _with_tool_defaults(data: dict[str, Any], defaults: ToolDefaults) -> dict[str, Any]:
    """Add each input the step leaves out that its tool has a default for; a run would pass the tool nothing."""
    filled: dict[str, Any] = {}
    for place, values in defaults.items():
        written = data.get(place, {})
        if isinstance(written, Mapping):
            filled[place] = {
                **{name: {"type": "constant", "value": value} for name, value in values.items()},
                **written,
            }
    return {**data, **filled}


def _with_container_starts(sent: _Drawing, saved: _Drawing) -> _Drawing:
    """Give each container the entry step the engine starts it from, connected where the run has to begin.

    An entry the agent named stays as named, and a saved container left as it was stays as unfinished as it was.
    """
    nodes = dict(sent.nodes)
    starts: list[_Node] = []
    links: list[dict[str, Any]] = []
    # A container whose entry is not named by a string is left alone for the check to report.
    containers = {
        node_id: kind
        for node_id, node in nodes.items()
        if (kind := CONTAINERS.get(_type_of(node))) and isinstance(_named_start(node), str | None)
    }
    taken = {*nodes, *saved.nodes, *(_named_start(nodes[container_id]) for container_id in containers)}
    for container_id, kind in containers.items():
        container = nodes[container_id]
        edited = container != saved.nodes.get(container_id) or sent.inside(container_id) != saved.inside(container_id)
        start_id = _known_start_id(container, sent, kind) or (
            _free_id(f"{container_id}start", taken) if edited else None
        )
        taken.add(start_id)
        if edited and start_id is not None and _named_start(container) != start_id:
            nodes[container_id] = {**container, "data": {**container["data"], "start_node_id": start_id}}
        if start_id is not None and start_id not in nodes:
            restored = saved.is_entry_of(start_id, container_id, kind)
            if restored or edited:
                start = copy.deepcopy(saved.nodes[start_id]) if restored else _start_node(start_id, container_id, kind)
                starts.append(start)
        placed = {start["id"] for start in starts}
        if start_id is not None and (start_id in placed or sent.is_entry_of(start_id, container_id, kind)):
            links.extend(_entry_links(start_id, container_id, sent, saved))
    node_places = {node_id: index for index, node_id in enumerate(saved.nodes)}
    edge_places = {_ends(edge): index for index, edge in enumerate(saved.edges)}
    return _Drawing.of(
        _put_back(nodes.values(), starts, lambda node: node_places.get(node["id"])),
        _put_back(sent.edges, links, lambda edge: edge_places.get(_ends(edge))),
    )


def _known_start_id(container: _Node, sent: _Drawing, kind: Container) -> str | None:
    """The entry step a container names, or the one it holds without naming it."""
    held = (node_id for node_id in sent.nodes if sent.is_entry_of(node_id, container["id"], kind))
    return _named_start(container) or next(held, None)


def _named_start(container: Mapping[str, Any]) -> Any:
    return container["data"].get("start_node_id")


def _entry_links(start_id: str, container_id: str, sent: _Drawing, saved: _Drawing) -> list[dict[str, Any]]:
    """The connections out of an entry step that nothing leaves yet: the saved ones that still fit, or a new one."""
    if any(
        edge.get("source") == start_id and sent.owners.get(str(edge.get("target"))) == container_id
        for edge in sent.edges
    ):
        return []
    before = [
        copy.deepcopy(edge)
        for edge in saved.edges
        if edge.get("source") == start_id and saved.owners.get(str(edge.get("target"))) == container_id
    ]
    if container_id in saved.nodes and sent.inside(container_id) == saved.inside(container_id):
        return before
    first = sent.first_steps(container_id)
    kept = [edge for edge in before if edge.get("target") in first]
    return kept or [{"source": start_id, "target": step_id} for step_id in first if len(first) == 1]


def _put_back[T](items: Iterable[T], returned: Iterable[T], place_of: Callable[[T], int | None]) -> list[T]:
    """``items`` with each returned one where it was saved, before the first item saved after it; a new one is last."""
    placed = list(items)
    for item in returned:
        place = place_of(item)
        places = [place_of(other) for other in placed] if place is not None else []
        later = [
            index for index, other in enumerate(places) if place is not None and other is not None and other > place
        ]
        placed.insert(min(later, default=len(placed)), item)
    return placed


def _ends(edge: Mapping[str, Any]) -> tuple[object, ...]:
    return edge.get("source"), edge.get("sourceHandle") or SOURCE_HANDLE, edge.get("target")


def _start_node(start_id: str, container_id: str, kind: Container) -> _Node:
    return {
        "id": start_id,
        "type": kind.start_canvas_type,
        "parentId": container_id,
        "position": dict(_START_POSITION),
        "selectable": False,
        "draggable": False,
        "data": {"type": kind.start_type, "title": "", "desc": "", kind.inside_key: True, kind.owner_key: container_id},
    }


def _completed_edges(drawing: _Drawing, shown: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Give each connection its ends, type and a unique id; the canvas adds the rest when it opens the app.

    A connection that leaves a branching step without saying which branch stays that way for the check to report.
    """
    saved: dict[tuple[object, object], list[Mapping[str, Any]]] = {}
    for edge in shown:
        saved.setdefault((edge.get("source"), edge.get("target")), []).append(edge)
    taken: set[object] = {edge["id"] for edge in drawing.edges if edge.get("id")}
    completed: list[dict[str, Any]] = []
    for edge in drawing.edges:
        candidates = saved.get((edge.get("source"), edge.get("target")), [])
        known = next((other for other in candidates if _same_handles(edge, other)), None)
        if known is not None:
            candidates.remove(known)
            if edge.get("id") or known.get("id") not in taken:
                edge = {**copy.deepcopy(dict(known)), **edge}
        full = edge if edge == known else _full_edge(edge, drawing, taken)
        taken.add(full.get("id"))
        completed.append(full)
    return completed


def _full_edge(edge: Mapping[str, Any], drawing: _Drawing, taken: Collection[object]) -> dict[str, Any]:
    source_step = drawing.nodes.get(str(edge.get("source")))
    branches = branch_handles(source_step["data"]) if source_step else None
    source = {"sourceHandle": SOURCE_HANDLE} if branches is None or SOURCE_HANDLE in branches else {}
    written = {key: value for key, value in edge.items() if value is not None or key not in _HANDLE_KEYS}
    full = {"type": _CANVAS_TYPE, **source, "targetHandle": _TARGET_HANDLE, **written}
    if not full.get("id"):
        full["id"] = _free_id("-".join(str(full.get(key) or SOURCE_HANDLE) for key in _EDGE_ID_PARTS), taken)
    return full


def _same_handles(edge: Mapping[str, Any], saved: Mapping[str, Any]) -> bool:
    """Whether two connections between the same steps are one; ``edge`` may leave out an old target handle."""
    same_branch = (edge.get("sourceHandle") or SOURCE_HANDLE) == (saved.get("sourceHandle") or SOURCE_HANDLE)
    return same_branch and (edge.get("targetHandle") or saved.get("targetHandle")) == saved.get("targetHandle")


def _free_id(base: str, taken: Collection[object]) -> str:
    names = (base if index == 0 else f"{base}-{index}" for index in range(len(taken) + 1))
    return next(name for name in names if name not in taken)


def _place(drawing: _Drawing, *, skip: Collection[str]) -> None:
    """Give a position to each step without one and not in ``skip``, a container's inner steps before itself."""
    scopes: dict[str | None, list[_Node]] = {}
    for node_id, node in drawing.nodes.items():
        scopes.setdefault(drawing.owners.get(node_id), []).append(node)
    for owner in sorted(scopes, key=lambda scope: _depth(scope, drawing.owners), reverse=True):
        origin = _ORIGIN if owner is None else _INNER_ORIGIN
        placed_any = _place_scope(scopes[owner], drawing.edges, origin=origin, skip=skip)
        if placed_any and owner is not None:
            _fit(drawing.nodes[owner], scopes[owner])


def _depth(node_id: str | None, owners: Mapping[str, str]) -> int:
    return 0 if node_id is None else 1 + _depth(owners.get(node_id), owners)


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
        if kind in START_CANVAS_TYPES
        else _CONTAINER_MIN
        if kind in CONTAINERS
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
