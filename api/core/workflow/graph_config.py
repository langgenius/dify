"""The graph contracts used by `Graph.init`, draft saving, and JSON-mode internal consumers.

`Graph.init` takes a plain `Mapping[str, Any]` and re-validates the nodes it needs, so callers were left
building untyped dicts and hoping the shape matched. `WorkflowGraphConfigDict` is that execution contract,
`WorkflowDraftGraph` preserves editable draft payloads without running execution-time node validators,
and `WorkflowGraphJSONDict` types the normalized JSON-mode representation with structured records for
node metadata, fallback entries, retry config, and viewport.

Invariants:
- Every validated execution node entry keys `id` and `data`; `data` is a `BaseNodeData` subclass instance.
- Every draft node entry keys `id` and `data`; fallback values keep their raw authored value verbatim.
- Every edge keys `source` and `target`; legacy edges may omit `id`, and editor-specific keys are preserved.
"""

from typing import NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, TypeAdapter, with_config

from graphon.entities.base_node_data import DefaultValueType
from graphon.entities.graph_config import NodeConfigDict
from graphon.enums import ErrorStrategy

__all__ = [
    "WorkflowDraftDefaultValue",
    "WorkflowDraftEdge",
    "WorkflowDraftGraph",
    "WorkflowDraftNode",
    "WorkflowDraftNodeData",
    "WorkflowDraftRetryConfig",
    "WorkflowGraphAgentBindingDict",
    "WorkflowGraphConfigDict",
    "WorkflowGraphDefaultValueDict",
    "WorkflowGraphEdgeDict",
    "WorkflowGraphJSONDict",
    "WorkflowGraphNodeDataJSONDict",
    "WorkflowGraphNodeJSONDict",
    "WorkflowGraphRetryConfigDict",
    "WorkflowGraphViewport",
    "WorkflowGraphViewportDict",
    "normalize_workflow_graph_config",
]


class WorkflowGraphViewport(BaseModel):
    """Editor canvas viewport persisted with a workflow graph."""

    model_config = ConfigDict(extra="allow")

    x: float
    y: float
    zoom: float


class WorkflowDraftDefaultValue(BaseModel):
    """Authored fallback value saved in a draft without execution-time coercion.

    Precondition: `key` and `type` identify the fallback record in the editor.
    Postcondition: `value` preserves the authored value verbatim (for example,
    incomplete JSON text like `'{'` or valid JSON text like `'{"a": 1}'`) until
    execution or publication validates and converts it.
    """

    model_config = ConfigDict(extra="allow")

    key: str
    type: str
    value: object = None


class WorkflowDraftRetryConfig(BaseModel):
    """Draft retry configuration persisted without applying execution defaults."""

    model_config = ConfigDict(extra="allow")

    max_retries: int | None = None
    retry_interval: int | None = None
    retry_enabled: bool | None = None


class WorkflowDraftNodeData(BaseModel):
    """Editable node data accepted at the draft-save boundary.

    Execution-time `BaseNodeData` validation (including fallback parsing and
    node-subclass invariants) is deferred until run or publication.
    """

    model_config = ConfigDict(extra="allow")

    type: str | None = None
    title: str = ""
    desc: str | None = None
    version: str = "1"
    error_strategy: str | None = None
    default_value: list[WorkflowDraftDefaultValue] | None = None
    retry_config: WorkflowDraftRetryConfig | None = None


class WorkflowDraftNode(BaseModel):
    """A graph node as submitted when saving an editable draft."""

    model_config = ConfigDict(extra="allow")

    id: str
    data: WorkflowDraftNodeData


class WorkflowDraftEdge(BaseModel):
    """An edge as submitted when saving an editable draft."""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    source: str
    target: str


class WorkflowDraftGraph(BaseModel):
    """External draft-save payload preserving editable values verbatim."""

    model_config = ConfigDict(extra="allow")

    nodes: list[WorkflowDraftNode]
    edges: list[WorkflowDraftEdge]
    viewport: WorkflowGraphViewport | None = None


@with_config(extra="allow")
class WorkflowGraphViewportDict(TypedDict):
    """Editor canvas viewport coordinates."""

    x: float
    y: float
    zoom: float


@with_config(extra="allow")
class WorkflowGraphRetryConfigDict(TypedDict):
    """JSON-mode node retry configuration."""

    max_retries: NotRequired[int]
    retry_interval: NotRequired[int]
    retry_enabled: NotRequired[bool]


@with_config(extra="allow")
class WorkflowGraphDefaultValueDict(TypedDict):
    """JSON-mode fallback value record for a node output."""

    key: str
    type: DefaultValueType
    value: NotRequired[object]


@with_config(extra="allow")
class WorkflowGraphAgentBindingDict(TypedDict):
    """JSON-mode binding metadata inspected during external-agent RBAC checks."""

    binding_type: NotRequired[str]
    agent_id: NotRequired[str | None]
    binding_epoch: NotRequired[str | None]


@with_config(extra="allow")
class WorkflowGraphNodeDataJSONDict(TypedDict):
    """JSON-mode node data retaining `BaseNodeData` fields and node-specific extras."""

    type: NotRequired[str]
    title: NotRequired[str]
    desc: NotRequired[str | None]
    version: NotRequired[str]
    error_strategy: NotRequired[ErrorStrategy | None]
    default_value: NotRequired[list[WorkflowGraphDefaultValueDict] | None]
    retry_config: NotRequired[WorkflowGraphRetryConfigDict]
    agent_node_kind: NotRequired[str]
    agent_binding: NotRequired[WorkflowGraphAgentBindingDict]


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
    viewport: NotRequired[WorkflowGraphViewportDict]


@with_config(extra="allow")
class WorkflowGraphNodeJSONDict(TypedDict):
    """A graph node after its Pydantic data model has been serialized."""

    id: str
    data: WorkflowGraphNodeDataJSONDict


@with_config(extra="allow")
class WorkflowGraphJSONDict(TypedDict):
    """JSON-mode graph shape used by mapping and serialization consumers."""

    nodes: list[WorkflowGraphNodeJSONDict]
    edges: list[WorkflowGraphEdgeDict]
    viewport: NotRequired[WorkflowGraphViewportDict]


_WORKFLOW_GRAPH_CONFIG_ADAPTER = TypeAdapter(WorkflowGraphConfigDict)
_WORKFLOW_GRAPH_JSON_ADAPTER = TypeAdapter(WorkflowGraphJSONDict)


def normalize_workflow_graph_config(graph: WorkflowGraphConfigDict) -> WorkflowGraphJSONDict:
    """Normalize a validated graph to JSON-mode mappings for downstream consumers.

    Precondition: node data has already passed the graphon node-data validation boundary.
    Postcondition: concrete subclass fields and explicit editor fields are preserved in JSON-compatible
    mappings, and edges without legacy IDs remain valid.
    """
    serialized = _WORKFLOW_GRAPH_CONFIG_ADAPTER.dump_python(
        graph,
        mode="json",
        exclude_unset=True,
        serialize_as_any=True,
    )
    return _WORKFLOW_GRAPH_JSON_ADAPTER.validate_python(serialized)
