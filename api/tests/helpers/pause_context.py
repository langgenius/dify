import json
from collections.abc import Mapping
from dataclasses import dataclass
from graphlib import TopologicalSorter
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.layers.pause_state_persist_layer import (
    WorkflowResumptionContext as HistoricalContext,
)
from core.app.layers.pause_state_persist_layer import (
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from graphon.engine.filter import ResponseStreamFilter
from graphon.enums import NodeState
from graphon.graph.scoping import resolve_container_id

__all__ = [
    "PauseStateLayerConfig",
    "WorkflowResumptionContext",
    "_AdvancedChatAppGenerateEntityWrapper",
    "_WorkflowGenerateEntityWrapper",
]


class WorkflowResumptionContext(HistoricalContext):
    def legacy_workflow_root_node_id(self, graph: Mapping[str, Any]) -> str | None:
        """Recover the original entry from a validated legacy snapshot and its workflow DAG.

        Every executed top-level node is reachable from the entry, so the first
        taken node in topological order is the original entry. Child graphs have
        their own entries. Return None if no top-level node was scheduled.
        """
        runtime = json.loads(self.serialized_graph_runtime_state)
        states = runtime["graph_state"]["nodes"] if runtime["version"] == "1.0" else runtime["graph_node_states"]
        nodes = {node["id"]: node for node in graph.get("nodes", ()) if node.get("type") != "custom-note"}
        predecessors: dict[str, list[str]] = {
            node_id: [] for node_id, node in nodes.items() if not resolve_container_id(node, nodes_by_id=nodes)
        }
        for edge in graph.get("edges", ()):
            source, target = edge["source"], edge["target"]
            if source in predecessors and target in predecessors:
                predecessors[target].append(source)
        order = TopologicalSorter(predecessors).static_order()
        return next((node_id for node_id in order if states.get(node_id) == NodeState.TAKEN), None)

    def get_response_stream_filter(self) -> ResponseStreamFilter:
        if self.serialized_response_stream_filter_state is None:
            return ResponseStreamFilter.for_legacy_resume()
        response_stream_filter = ResponseStreamFilter()
        response_stream_filter.loads(self.serialized_response_stream_filter_state)
        return response_stream_filter


@dataclass(frozen=True)
class PauseStateLayerConfig:
    """Persistence configuration for resumable workflow runs."""

    session_factory: Engine | sessionmaker[Session]
    state_owner_user_id: str
