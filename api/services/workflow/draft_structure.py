"""The rules a workflow graph must pass before Dify stores it as a draft; publishing checks far more."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from itertools import count
from typing import Any

from constants.trigger import is_trigger_node_type
from core.workflow.human_input_adapter import adapt_human_input_node_data_for_graph
from core.workflow.node_validation_error import NodeConfigValidationError, format_node_validation_error
from core.workflow.nodes.human_input.entities import HumanInputNodeData
from domain.workflow.canvas import is_canvas_note
from graphon.enums import BuiltinNodeTypes
from services.workflow.tool_credential_validation import check_tool_credentials


@dataclass(frozen=True)
class DraftStructureIssue:
    """Why Dify does not store a graph; ``path`` leads into the data of the step ``node_id``."""

    message: str
    node_id: str | None = None
    path: tuple[str | int, ...] = field(default_factory=tuple)


def _unreadable(graph: object) -> str | None:
    """What keeps the other rules from reading ``graph``."""
    if not isinstance(graph, Mapping):
        return "graph must be an object"
    nodes = graph.get("nodes", [])
    if not isinstance(nodes, list):
        return "nodes must be a list"
    return next((reason for reason in map(_unreadable_node, count(), nodes) if reason is not None), None)


def _unreadable_node(index: int, node: object) -> str | None:
    if not isinstance(node, Mapping):
        return f"nodes[{index}] must be an object"
    data = node.get("data", {})
    if not isinstance(data, Mapping):
        return f"nodes[{index}].data must be an object"
    if is_canvas_note(node):
        return None
    if not isinstance(data.get("type"), str | None):
        return f"nodes[{index}].data.type must be text"
    return None


def _human_input_error(node_id: str, data: Mapping[str, Any]) -> NodeConfigValidationError | None:
    adapted: Mapping[str, Any] | None = None
    try:
        adapted = adapt_human_input_node_data_for_graph(data)
        HumanInputNodeData.model_validate(adapted)
    except Exception as error:
        return format_node_validation_error(node_id=node_id, raw_data=data, adapted_data=adapted, error=error)
    return None


def draft_structure_issues(graph: Mapping[str, Any]) -> Iterator[DraftStructureIssue]:
    """Every reason the draft is refused, the one the editor shows first.

    A graph that cannot be read has only that reason.
    """
    unreadable = _unreadable(graph)
    if unreadable is not None:
        yield DraftStructureIssue(f"Invalid workflow graph: {unreadable}.")
        return
    steps = [
        (str(node.get("id", "")), node.get("data", {})) for node in graph.get("nodes", []) if not is_canvas_note(node)
    ]
    types = {data.get("type") for _, data in steps}
    if BuiltinNodeTypes.START in types and any(node_type and is_trigger_node_type(node_type) for node_type in types):
        yield DraftStructureIssue("Start node and trigger nodes cannot coexist in the same workflow")
    for node_id, data in steps:
        error = _human_input_error(node_id, data) if data.get("type") == BuiltinNodeTypes.HUMAN_INPUT else None
        if error is not None:
            yield DraftStructureIssue(str(error), node_id, error.field_loc)
    for issue in check_tool_credentials(graph, complete=False):
        location = ".".join(str(part) for part in issue.path)
        yield DraftStructureIssue(f"Node {issue.node_id} ({location}): {issue.message}", issue.node_id, issue.path)
