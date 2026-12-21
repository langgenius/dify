"""The rules a workflow graph must pass before Dify stores it as a draft; publishing checks far more."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from constants.trigger import is_trigger_node_type
from core.workflow.human_input_adapter import adapt_human_input_node_data_for_graph
from core.workflow.nodes.human_input.entities import HumanInputNodeData
from graphon.enums import BuiltinNodeTypes
from services.workflow.tool_credential_validation import check_tool_credentials


@dataclass(frozen=True)
class DraftStructureIssue:
    """Why Dify does not store a graph; ``path`` leads into the data of the step ``node_id``."""

    message: str
    node_id: str | None = None
    path: tuple[str | int, ...] = field(default_factory=tuple)


def _human_input_error(data: Mapping[str, Any]) -> str | None:
    try:
        HumanInputNodeData.model_validate(adapt_human_input_node_data_for_graph(data))
    except Exception as error:
        return str(error)
    return None


def draft_structure_issues(graph: Mapping[str, Any]) -> Iterator[DraftStructureIssue]:
    """Every reason the draft is refused, the one the editor shows first.

    Precondition: ``graph`` holds a list of node mappings, or no nodes.
    """
    nodes = [(node.get("id"), node.get("data", {})) for node in graph.get("nodes") or []]
    types = {data.get("type") for _, data in nodes}
    if BuiltinNodeTypes.START in types and any(node_type and is_trigger_node_type(node_type) for node_type in types):
        yield DraftStructureIssue("Start node and trigger nodes cannot coexist in the same workflow")
    for node_id, data in nodes:
        error = _human_input_error(data) if data.get("type") == BuiltinNodeTypes.HUMAN_INPUT else None
        if error is not None:
            yield DraftStructureIssue(f"Invalid HumanInput node data: {error}", node_id)
    for issue in check_tool_credentials(graph, complete=False):
        location = ".".join(str(part) for part in issue.path)
        yield DraftStructureIssue(f"Node {issue.node_id} ({location}): {issue.message}", issue.node_id, issue.path)
