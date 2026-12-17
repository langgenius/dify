"""Tool authorization rules shared by snippet and knowledge pipeline imports."""

from collections.abc import Mapping
from typing import Any

from graphon.enums import BuiltinNodeTypes


def without_app_user_auth(graph: Mapping[str, Any]) -> dict[str, Any]:
    """Return a decoded DSL graph with App user tools reset to the workspace default.

    Keep node IDs and reuse references intact. Leave the source untouched, including
    unknown fields and malformed nodes for the importing editor's own validation.
    """
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return dict(graph)
    return {**graph, "nodes": [_reset_tool(node) for node in nodes]}


def _reset_tool(node: object) -> object:
    """Copy only App user tool nodes, dropping any stored connection IDs and user settings."""
    if not isinstance(node, Mapping):
        return node
    data = node.get("data")
    if (
        not isinstance(data, Mapping)
        or data.get("type") != BuiltinNodeTypes.TOOL
        or data.get("credential_source") != "end_user"
    ):
        return node
    updated = dict(data)
    updated["credential_source"] = "workspace"
    for key in ("credential_id", "end_user_auth", "test_credential_id", "reuse_node_id"):
        updated.pop(key, None)
    return {**node, "data": updated}
