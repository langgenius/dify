"""The graph config `Graph.init` accepts, typed: one `NodeConfigDict` per node, plus the editor's edges.

`Graph.init` takes a plain `Mapping[str, Any]` and re-validates the nodes it needs, so callers were left
building untyped dicts and hoping the shape matched. The shapes below are that contract, and callers parse
their raw config once at the boundary (`TypeAdapter(WorkflowGraphConfigDict).validate_python(raw)`) and keep
the typed value.

Invariants:
- Every node entry keys `id` and `data`; `data` is a `BaseNodeData` subclass instance once validated.
- Every edge keys `source` and `target`; legacy edges may omit `id`, and editor-specific keys are preserved.
"""

from typing import NotRequired, TypedDict

from pydantic import TypeAdapter, with_config

from graphon.entities.graph_config import NodeConfigDict

__all__ = [
    "WorkflowGraphConfigDict",
    "WorkflowGraphEdgeDict",
    "WorkflowGraphJSONDict",
    "WorkflowGraphNodeJSONDict",
    "normalize_workflow_graph_config",
]


@with_config(extra="allow")
class WorkflowGraphEdgeDict(TypedDict):
    """An edge as the editor stores it.

    Precondition: `source` and `target` name node ids present in the same graph config, resolved later by
    `Graph.init`. Postcondition: graphon reads only `id`, `source`, `target` and `sourceHandle`, so any other
    stored key is carried along untouched instead of being rejected.
    """

    id: NotRequired[str]
    source: str
    target: str


@with_config(extra="allow")
class WorkflowGraphConfigDict(TypedDict):
    """A graph config whose nodes already carry typed node data.

    Precondition: each `nodes` entry has an `id` and a `data` the graphon entity for that node type parses.
    Postcondition: `Graph.init(graph_config=cfg, ...)` accepts the value unchanged, because graphon normalises
    `BaseNodeData` instances back to mapping form itself.
    """

    nodes: list[NodeConfigDict]
    edges: list[WorkflowGraphEdgeDict]


@with_config(extra="allow")
class WorkflowGraphNodeJSONDict(TypedDict):
    """A graph node after its Pydantic data model has been serialized."""

    id: str
    data: dict[str, object]


@with_config(extra="allow")
class WorkflowGraphJSONDict(TypedDict):
    """JSON-mode graph shape used by mapping and serialization consumers."""

    nodes: list[WorkflowGraphNodeJSONDict]
    edges: list[WorkflowGraphEdgeDict]
    viewport: NotRequired[dict[str, object]]


_WORKFLOW_GRAPH_CONFIG_ADAPTER = TypeAdapter(WorkflowGraphConfigDict)
_WORKFLOW_GRAPH_JSON_ADAPTER = TypeAdapter(WorkflowGraphJSONDict)


def normalize_workflow_graph_config(graph: WorkflowGraphConfigDict) -> WorkflowGraphJSONDict:
    """Normalize a validated graph to JSON-mode mappings for downstream consumers.

    Precondition: node data has already passed the graphon node-data validation boundary.
    Postcondition: node data is a JSON-compatible dictionary, explicit editor fields are preserved, and
    edges without legacy IDs remain valid.
    """
    serialized = _WORKFLOW_GRAPH_CONFIG_ADAPTER.dump_python(graph, mode="json", exclude_unset=True)
    return _WORKFLOW_GRAPH_JSON_ADAPTER.validate_python(serialized)
