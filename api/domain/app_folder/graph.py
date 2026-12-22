"""Fill in what Dify manages in a workflow graph an agent wrote, so the agent writes only the app's logic.

The agent keeps editing its own copy for many rounds and never reads the filled values back. So a missing value
that Dify manages means "keep the saved one, or make one", never "delete it". ``steps`` completes each step; this
module completes what is between them: containers, connections and places.

Invariants:
- A step or connection sent as it was shown is left exactly as it is, so nothing filled in reads as an edit.
- The same graph always completes to the same result.
"""

import copy
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Self

from domain.app_folder.document import JsonMapping, readable_connections, readable_steps
from domain.app_folder.layout import START_POSITION, has_position, place_steps
from domain.app_folder.steps import (
    CANVAS_TYPE,
    CONFIGURATION,
    WHERE_IT_RUNS,
    Node,
    PreparedStep,
    StepEdit,
    StepSchema,
    ToolDefaults,
)
from domain.workflow.canvas import CANVAS_STATE_KEYS, CANVAS_VIEW_KEY, SOURCE_HANDLE, is_canvas_note
from domain.workflow.containers import CONTAINERS, START_CANVAS_TYPES, Container, read_scopes
from domain.workflow.http_keys import TypedKey
from libs.canonical_json import same_value

_TARGET_HANDLE: Final = "target"
_HANDLE_KEYS: Final = frozenset({"sourceHandle", "targetHandle"})
_EDGE_ID_PARTS: Final = ("source", "sourceHandle", "target", "targetHandle")
_AUTHORED_GRAPH_KEYS: Final = frozenset({"nodes", "edges"})
# Kept settings nobody has to look at again: the canvas's own, and what every step says about itself.
_NOT_WORTH_NAMING: Final = frozenset(
    {*CANVAS_STATE_KEYS, *CONFIGURATION, *WHERE_IT_RUNS, "start_node_id", "width", "height"}
)


@dataclass(frozen=True)
class PreparedGraph:
    """An edited graph whose steps are complete but for the defaults only their tools know."""

    sent: JsonMapping
    shown: JsonMapping
    steps: Sequence[PreparedStep]
    schema: StepSchema

    @property
    def tool_steps(self) -> dict[str, JsonMapping]:
        """The settings of each new or edited step that calls a tool, by step id."""
        return {step.node["id"]: step.node["data"] for step in self.steps if step.calls_tool}

    def completed(self, tool_defaults: Mapping[str, ToolDefaults]) -> dict[str, Any]:
        """The whole graph. ``tool_defaults`` has the defaults of the tools ``tool_steps`` call, by step id."""
        saved = _saved_drawing(self.shown)
        owners = read_scopes(self.sent["nodes"]).owners
        nodes = [copy.deepcopy(step.with_tool_defaults(tool_defaults.get(step.node["id"], {}))) for step in self.steps]
        kinds = {node["id"]: kind for node in nodes if (kind := CONTAINERS.get(_type_of(node)))}
        nodes = [
            node
            if same_value(node, saved.nodes.get(node["id"]))
            else _marked_inside(node, owners.get(node["id"]), kinds)
            for node in nodes
        ]
        drawing = _with_container_starts(_Drawing.of(nodes, copy.deepcopy(self.sent.get("edges") or [])), saved)
        # The canvas lays out an app saved without positions itself, so such a step is not Dify's to move here.
        unplaced = {node_id for node_id, node in saved.nodes.items() if not has_position(node)}
        place_steps(drawing.nodes, drawing.edges, drawing.owners, skip=unplaced)
        kept = {key: copy.deepcopy(value) for key, value in self.shown.items() if key not in _AUTHORED_GRAPH_KEYS}
        written = {key: value for key, value in self.sent.items() if key != CANVAS_VIEW_KEY}
        return {
            **kept,
            **written,
            "nodes": list(drawing.nodes.values()),
            "edges": _completed_edges(drawing, saved.edges, self.schema),
        }


def prepare_graph(
    sent: JsonMapping, *, shown: JsonMapping, schema: StepSchema, saved_keys: Mapping[str, TypedKey]
) -> PreparedGraph:
    """``sent`` with each step completed from ``shown``, the saved graph as a folder shows it, or as a new one.

    ``saved_keys`` are the API keys the saved steps hold, by step id. Precondition: ``sent`` is well formed.
    """
    saved, owners = _saved_drawing(shown), read_scopes(sent["nodes"]).owners
    edits = (
        StepEdit(
            node,
            saved.nodes.get(node["id"]),
            moved=owners.get(node["id"]) != saved.owners.get(node["id"]),
            saved_key=saved_keys.get(node["id"]),
        )
        for node in sent["nodes"]
    )
    return PreparedGraph(sent, shown, [edit.prepare(schema) for edit in edits], schema)


def kept_settings(
    sent: JsonMapping, *, completed: JsonMapping, shown: JsonMapping, schema: StepSchema
) -> dict[str, list[str]]:
    """The settings each changed step left out and kept from its saved version, by step id.

    Leaves out empty settings and those a new step gets as well, since nobody chose them. Preconditions:
    ``completed`` is what ``PreparedGraph`` made of ``sent`` and ``shown``, and ``sent`` is well formed.
    """
    written = {node["id"]: node["data"] for node in sent["nodes"]}
    saved = {node["id"]: node["data"] for node in readable_steps(shown)}
    named = {
        node["id"]: _chosen_before(node["data"], written[node["id"]], saved[node["id"]], schema)
        for node in completed["nodes"]
        if node["id"] in written and node["id"] in saved and not same_value(node["data"], saved[node["id"]])
    }
    return {node_id: names for node_id, names in named.items() if names}


def _chosen_before(data: JsonMapping, written: JsonMapping, saved: JsonMapping, schema: StepSchema) -> list[str]:
    new = schema.filled_as_new({"type": data.get("type"), **written})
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


@dataclass(frozen=True)
class _Drawing:
    """A graph with what the completion looks up in it: its steps by id and the container of each inner step."""

    nodes: Mapping[str, Node]
    edges: Sequence[dict[str, Any]]
    owners: Mapping[str, str]

    @classmethod
    def of(cls, nodes: Sequence[Node], edges: Sequence[dict[str, Any]]) -> Self:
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


def _saved_drawing(shown: JsonMapping) -> _Drawing:
    return _Drawing.of(readable_steps(shown), readable_connections(shown))


def _type_of(node: Mapping[str, Any]) -> str:
    return str(node["data"].get("type", ""))


def _marked_inside(node: Node, owner: str | None, kinds: Mapping[str, Container]) -> Node:
    if owner is None or is_canvas_note(node):
        return node
    marks = {kinds[owner].inside_key: True, kinds[owner].owner_key: owner}
    return {**node, "parentId": owner, "data": {**node["data"], **marks}}


def _with_container_starts(sent: _Drawing, saved: _Drawing) -> _Drawing:
    """Give each container the entry step the engine starts it from, connected where the run has to begin.

    An entry the agent named stays as named, and a saved container left as it was stays as unfinished as it was.
    """
    nodes = dict(sent.nodes)
    starts: list[Node] = []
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


def _known_start_id(container: Node, sent: _Drawing, kind: Container) -> str | None:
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


def _start_node(start_id: str, container_id: str, kind: Container) -> Node:
    return {
        "id": start_id,
        "type": kind.start_canvas_type,
        "parentId": container_id,
        "position": dict(START_POSITION),
        "selectable": False,
        "draggable": False,
        "data": {"type": kind.start_type, "title": "", "desc": "", kind.inside_key: True, kind.owner_key: container_id},
    }


def _completed_edges(drawing: _Drawing, shown: Sequence[Mapping[str, Any]], schema: StepSchema) -> list[dict[str, Any]]:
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
        full = edge if edge == known else _full_edge(edge, drawing, schema, taken)
        taken.add(full.get("id"))
        completed.append(full)
    return completed


def _full_edge(
    edge: Mapping[str, Any], drawing: _Drawing, schema: StepSchema, taken: Collection[object]
) -> dict[str, Any]:
    source_step = drawing.nodes.get(str(edge.get("source")))
    branches = schema.branches(source_step["data"]) if source_step else None
    source = {"sourceHandle": SOURCE_HANDLE} if branches is None or SOURCE_HANDLE in branches else {}
    written = {key: value for key, value in edge.items() if value is not None or key not in _HANDLE_KEYS}
    full = {"type": CANVAS_TYPE, **source, "targetHandle": _TARGET_HANDLE, **written}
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
