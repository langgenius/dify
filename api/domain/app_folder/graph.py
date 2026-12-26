"""Fill in what Dify manages in a workflow graph an agent wrote, so the agent writes only the app's logic.

The agent keeps editing its own copy for many rounds and never reads the filled values back. So a missing value
that Dify manages means "keep the saved one, or make one", never "delete it". ``steps`` completes each step; this
module completes what is between them: containers, connections and places.

Invariants:
- A step or connection sent as it was shown is left exactly as it is, so nothing filled in reads as an edit.
- The same graph always completes to the same result.
"""

import copy
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Self

from domain.app_folder.document import JsonMapping, readable_connections, readable_steps
from domain.app_folder.layout import START_POSITION, has_position, place_steps
from domain.app_folder.steps import (
    CANVAS_TYPE,
    Node,
    PreparedStep,
    StepEdit,
    StepSchema,
    ToolDefaults,
)
from domain.workflow.canvas import CANVAS_VIEW_KEY, SOURCE_HANDLE, is_canvas_note
from domain.workflow.containers import CONTAINERS, START_CANVAS_TYPES, Container, read_scopes
from domain.workflow.http_keys import TypedKey
from libs.canonical_json import same_value

_TARGET_HANDLE: Final = "target"
_HANDLE_KEYS: Final = frozenset({"sourceHandle", "targetHandle"})
_EDGE_ID_PARTS: Final = ("source", "sourceHandle", "target", "targetHandle")
_AUTHORED_GRAPH_KEYS: Final = frozenset({"nodes", "edges"})


@dataclass(frozen=True)
class PreparedGraph:
    """An edited graph whose steps are complete but for the defaults only their tools know."""

    sent: JsonMapping
    shown: JsonMapping
    saved: "_Drawing"
    owners: Mapping[str, str | None]
    steps: Sequence[PreparedStep]
    schema: StepSchema

    @property
    def tool_steps(self) -> dict[str, JsonMapping]:
        """The settings of each new or edited step that calls a tool, by step id."""
        return {step.node["id"]: step.node["data"] for step in self.steps if step.calls_tool}

    def completed(self, tool_defaults: Mapping[str, ToolDefaults]) -> dict[str, Any]:
        """The whole graph. ``tool_defaults`` has the defaults of the tools ``tool_steps`` call, by step id."""
        saved = self.saved
        nodes = [copy.deepcopy(step.with_tool_defaults(tool_defaults.get(step.node["id"], {}))) for step in self.steps]
        kinds = {node["id"]: kind for node in nodes if (kind := CONTAINERS.get(_type_of(node)))}
        nodes = [
            node
            if same_value(node, saved.nodes.get(node["id"]))
            else _marked_inside(node, self.owners.get(node["id"]), kinds)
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
    saved = _Drawing.of(readable_steps(shown), readable_connections(shown))
    owners = read_scopes(sent["nodes"]).owners
    edits = (
        StepEdit(
            node,
            saved.nodes.get(node["id"]),
            moved=owners.get(node["id"]) != saved.owners.get(node["id"]),
            saved_key=saved_keys.get(node["id"]),
        )
        for node in sent["nodes"]
    )
    return PreparedGraph(sent, shown, saved, owners, [edit.prepare(schema) for edit in edits], schema)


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
        """The steps of a container, its entry step included, and the connections between them."""
        steps = frozenset(
            node_id
            for node_id, owner in self.owners.items()
            if owner == container_id and not is_canvas_note(self.nodes[node_id])
        )
        links = ((str(edge.get("source")), str(edge.get("target"))) for edge in self.edges)
        return steps, frozenset((source, target) for source, target in links if source in steps and target in steps)

    def entry_of(self, container_id: str) -> str | None:
        """The entry step a container holds."""
        steps, _ = self.inside(container_id)
        return next((step_id for step_id in sorted(steps) if self._is_entry(step_id)), None)

    def first_step(self, container_id: str) -> str | None:
        """The one inner step no other leads to, None when that is not exactly one."""
        steps, links = self.inside(container_id)
        first = [step_id for step_id in steps - {target for _, target in links} if not self._is_entry(step_id)]
        return first[0] if len(first) == 1 else None

    def _is_entry(self, step_id: str) -> bool:
        return _type_of(self.nodes[step_id]) in START_CANVAS_TYPES


def _type_of(node: Mapping[str, Any]) -> str:
    return str(node["data"].get("type", ""))


def _marked_inside(node: Node, owner: str | None, kinds: Mapping[str, Container]) -> Node:
    if owner is None or is_canvas_note(node):
        return node
    marks = {kinds[owner].inside_key: True, kinds[owner].owner_key: owner}
    return {**node, "parentId": owner, "data": {**node["data"], **marks}}


def _with_container_starts(sent: _Drawing, saved: _Drawing) -> _Drawing:
    """Give each container the entry step the engine starts it from, connected to the step the run begins with.

    An entry the agent named stays as named, and a container sent as it was shown stays as unfinished as it was.
    """
    nodes = dict(sent.nodes)
    edges = list(sent.edges)
    # A container whose entry is not named by a string is left alone for the check to report.
    containers = {
        node_id: kind
        for node_id, node in sent.nodes.items()
        if (kind := CONTAINERS.get(_type_of(node))) and isinstance(_named_start(node), str | None)
    }
    taken = {*sent.nodes, *saved.nodes, *(_named_start(sent.nodes[container_id]) for container_id in containers)}
    edited = {
        container_id: kind
        for container_id, kind in containers.items()
        if sent.nodes[container_id] != saved.nodes.get(container_id)
        or sent.inside(container_id) != saved.inside(container_id)
    }
    for container_id, kind in edited.items():
        container = nodes[container_id]
        start_id = _named_start(container) or sent.entry_of(container_id) or _free_id(f"{container_id}start", taken)
        taken.add(start_id)
        nodes[container_id] = {**container, "data": {**container["data"], "start_node_id": start_id}}
        start = nodes.setdefault(start_id, _start_node(start_id, container_id, kind))
        steps, links = sent.inside(container_id)
        first = sent.first_step(container_id)
        is_own_entry = _type_of(start) == kind.start_type and (start_id in steps or start_id not in sent.nodes)
        if first is not None and is_own_entry and all(source != start_id for source, _ in links):
            edges.append({"source": start_id, "target": first})
    return _Drawing.of(list(nodes.values()), edges)


def _named_start(container: Mapping[str, Any]) -> Any:
    return container["data"].get("start_node_id")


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
