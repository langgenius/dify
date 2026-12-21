"""Which container (iteration or loop) each step of a workflow graph runs in."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from graphon.enums import BuiltinNodeTypes
from graphon.graph.scoping import resolve_container_id

CONTAINER_NODE_TYPES: Final = frozenset({BuiltinNodeTypes.ITERATION, BuiltinNodeTypes.LOOP})


def container_owners(nodes: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """The container each inner step runs in, read as the engine reads it; a step it cannot read has none.

    Precondition: every node is a mapping with a string id and mapping data.
    """
    by_id = {node["id"]: node for node in nodes}
    owners: dict[str, str] = {}
    for node_id, node in by_id.items():
        try:
            owner = resolve_container_id(node, nodes_by_id=by_id)
        except (TypeError, ValueError):
            owner = ""
        if owner in by_id and str(by_id[owner]["data"].get("type")) in CONTAINER_NODE_TYPES:
            owners[node_id] = owner
    return owners
