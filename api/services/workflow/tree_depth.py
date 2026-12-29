"""Publication-time depth validation for the outer workflow graph, not nested workflow calls."""

from collections.abc import Mapping
from graphlib import CycleError, TopologicalSorter
from typing import Any

from services.workflow.reachability import ENTRY_NODE_TYPES, reached_from


def validate_workflow_tree_depth(graph: Mapping[str, Any], limit: int) -> None:
    """Given a saved graph and a positive limit, reject branches longer than the limit without writes.

    Count entry nodes and follow canvas edges, not container membership. Only nodes reachable
    from a Start or trigger participate. A reachable cycle has no finite branch depth.
    """
    nodes = {
        node["id"]: node for node in graph.get("nodes", []) if node.get("id") and node.get("type") != "custom-note"
    }
    successors: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for edge in graph.get("edges", []):
        source, target = edge.get("source"), edge.get("target")
        if source in nodes and target in nodes:
            successors[source].append(target)

    entries = [node_id for node_id, node in nodes.items() if node.get("data", {}).get("type") in ENTRY_NODE_TYPES]
    reachable = {node_id: successors[node_id] for node_id in reached_from(entries, successors)}

    # Sorting by successors visits leaves first, so a shared suffix is measured just once.
    depths: dict[str, int] = {}
    try:
        for node_id in TopologicalSorter(reachable).static_order():
            depth = 1 + max((depths[target] for target in reachable[node_id]), default=0)
            if depth > limit:
                raise ValueError(f"Maximum limit of {limit} nodes per workflow branch")
            depths[node_id] = depth
    except CycleError as exc:
        raise ValueError("Workflow branches cannot contain cycles") from exc
