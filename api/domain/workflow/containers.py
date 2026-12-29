"""The containers of a workflow graph (iteration and loop): how the canvas stores one, and which step runs in which."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from graphon.enums import BuiltinNodeTypes
from graphon.graph.scoping import resolve_container_id


@dataclass(frozen=True)
class Container:
    """One kind of container: its entry step and the marks each step inside it carries in its data."""

    start_type: str
    start_canvas_type: str
    inside_key: str
    owner_key: str


CONTAINERS: Final[Mapping[str, Container]] = {
    BuiltinNodeTypes.ITERATION: Container(
        BuiltinNodeTypes.ITERATION_START, "custom-iteration-start", "isInIteration", "iteration_id"
    ),
    BuiltinNodeTypes.LOOP: Container(BuiltinNodeTypes.LOOP_START, "custom-loop-start", "isInLoop", "loop_id"),
}
START_CANVAS_TYPES: Final[Mapping[str, str]] = {kind.start_type: kind.start_canvas_type for kind in CONTAINERS.values()}
INSIDE_MARKS: Final[tuple[str, ...]] = tuple(
    mark for kind in CONTAINERS.values() for mark in (kind.inside_key, kind.owner_key)
)


@dataclass(frozen=True)
class ContainerScopes:
    """The container each inner step runs in, and why the container of any other step cannot be told."""

    owners: Mapping[str, str]
    problems: Mapping[str, str]

    def same(self, first_id: str, second_id: str) -> bool:
        """Whether two steps run in the same place, so a connection between them can run."""
        return self.owners.get(first_id) == self.owners.get(second_id)


def read_scopes(nodes: Iterable[Mapping[str, Any]]) -> ContainerScopes:
    """Which step runs in which container, read as the engine reads it.

    Precondition: every node is a mapping with a string id and mapping data.
    """
    by_id = {node["id"]: node for node in nodes}
    owners: dict[str, str] = {}
    problems: dict[str, str] = {}
    for node_id, node in by_id.items():
        try:
            owner = resolve_container_id(node, nodes_by_id=by_id)
        except (TypeError, ValueError) as error:
            problems[node_id] = str(error)
        else:
            if owner and owner not in by_id:
                problems[node_id] = f"Step {node_id!r} is inside {owner!r}, which is not in the graph"
            elif owner and str(by_id[owner]["data"].get("type")) not in CONTAINERS:
                problems[node_id] = f"Step {node_id!r} is inside {owner!r}, which is not an iteration or a loop"
            elif owner:
                owners[node_id] = owner
    circular = {node_id for node_id in owners if _runs_in_itself(node_id, owners)}
    problems |= {node_id: f"Step {node_id!r} is inside itself" for node_id in circular}
    return ContainerScopes({key: owner for key, owner in owners.items() if key not in circular}, problems)


def _runs_in_itself(node_id: str, owners: Mapping[str, str]) -> bool:
    seen: set[str] = set()
    current: str | None = owners.get(node_id)
    while current is not None and current not in seen and current != node_id:
        seen.add(current)
        current = owners.get(current)
    return current == node_id
