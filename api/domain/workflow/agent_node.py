"""Identify Dify Agent nodes without importing their execution runtime."""

from collections.abc import Iterator, Mapping
from typing import Any

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes

AGENT_NODE_KIND = "dify_agent"
AGENT_NODE_VERSION = "2"
# In a portable graph: the packaged Agent a step uses, inside its binding, and the step's settings for a run.
AGENT_PACKAGE_REF_KEY = "package_ref"
AGENT_NODE_JOB_DSL_KEY = "agent_job"


def is_dify_agent_node_data(node_data: Mapping[str, Any] | BaseNodeData) -> bool:
    """Return whether node data explicitly identifies the new Dify Agent node."""

    if isinstance(node_data, Mapping):
        node_type = node_data.get("type")
        node_version = node_data.get("version")
        agent_node_kind = node_data.get("agent_node_kind")
    else:
        serialized_node_data = node_data.model_dump(mode="python")
        node_type = serialized_node_data.get("type")
        node_version = serialized_node_data.get("version")
        agent_node_kind = serialized_node_data.get("agent_node_kind")

    return (
        node_type == BuiltinNodeTypes.AGENT
        and str(node_version) == AGENT_NODE_VERSION
        and agent_node_kind == AGENT_NODE_KIND
    )


def iter_agent_v2_nodes(graph_dict: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Yield ``(node_id, node_data)`` pairs for every native Dify Agent V2 node in graph order.

    Preconditions: ``graph_dict`` is a decoded workflow graph mapping.
    Postconditions: pure traversal with no mutation, persistence, or runtime imports.
    """
    nodes = graph_dict.get("nodes")
    if not isinstance(nodes, list):
        return
    for node in nodes:
        if isinstance(node, Mapping):
            node_id = node.get("id")
            node_data = node.get("data")
            if isinstance(node_id, str) and isinstance(node_data, Mapping) and is_dify_agent_node_data(node_data):
                yield node_id, node_data
