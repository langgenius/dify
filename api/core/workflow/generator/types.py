"""
Typed payloads for workflow generation.

These TypedDicts describe the planner payload and the runtime graph assembled
from builder LLM responses after ``json_repair`` parsing. The graph types mirror
the shape consumed by ``WorkflowService.sync_draft_workflow`` so the output can
be written straight into a draft workflow.
"""

from enum import StrEnum
from typing import Literal, NotRequired, Self, TypedDict

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema


class _InlineStringEnum(StrEnum):
    """Keep DTO string choices inline in JSON Schema and serialized as plain strings."""

    @classmethod
    def __get_pydantic_core_schema__(
        cls: type[Self], _source_type: type[Self], _handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        choices = core_schema.literal_schema([member.value for member in cls])
        return core_schema.no_info_after_validator_function(
            cls,
            choices,
            serialization=core_schema.plain_serializer_function_ser_schema(str, return_schema=choices),
        )


class WorkflowGraphMode(_InlineStringEnum):
    WORKFLOW = "workflow"
    ADVANCED_CHAT = "advanced-chat"


WorkflowGenerationMode = Literal["workflow", "advanced-chat"]

# The mode accepted at the API boundary. ``auto`` is a sentinel that delegates
# the choice to the planner: it echoes a concrete mode in its ``mode`` output
# field (falling back to terminal-node inference, then ``advanced-chat``) —
# see ``runner._resolve_generation_mode``. No extra LLM call is involved.
WorkflowGenerationModeRequest = Literal["workflow", "advanced-chat", "auto"]


# Machine-readable error codes returned in ``WorkflowGenerateResultDict.errors``.
# Frontend maps these to localised copy via ``workflow.generator.errors.<code>``
# i18n keys, so any change here MUST be mirrored in the FE i18n map.
class WorkflowGenerateErrorCode(StrEnum):
    INVALID_JSON = "INVALID_JSON"
    INVALID_SCHEMA = "INVALID_SCHEMA"
    EMPTY_INSTRUCTION = "EMPTY_INSTRUCTION"
    INSTRUCTION_TOO_LONG = "INSTRUCTION_TOO_LONG"
    DUPLICATE_NODE_ID = "DUPLICATE_NODE_ID"
    GRAPH_CYCLE = "GRAPH_CYCLE"
    EMPTY_PLAN = "EMPTY_PLAN"
    UNKNOWN_NODE_REFERENCE = "UNKNOWN_NODE_REFERENCE"
    INVALID_CONTAINER = "INVALID_CONTAINER"
    UNRESOLVED_REFERENCE = "UNRESOLVED_REFERENCE"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    MISSING_TERMINAL = "MISSING_TERMINAL"
    MISSING_START = "MISSING_START"
    DANGLING_EDGE = "DANGLING_EDGE"
    # An edge leaving a branch node (if-else / question-classifier /
    # human-input / fail-branch) on a handle the node does not declare: the
    # arm would silently never run (ESQ1-303).
    INVALID_BRANCH_HANDLE = "INVALID_BRANCH_HANDLE"
    # A json / raw-text / binary http-request body with a number of items
    # other than one: the executor rejects it at run time (ESQ1-302).
    INVALID_HTTP_BODY = "INVALID_HTTP_BODY"
    MODEL_ERROR = "MODEL_ERROR"


class WorkflowGenerateErrorDict(TypedDict):
    """One structured error from the workflow generator.

    ``code`` is the stable machine-readable identifier listed in
    ``WorkflowGenerateErrorCode``. ``detail`` is the raw human-readable
    diagnostic (English). ``node_id`` is set when the error is tied to a
    specific node so the frontend can highlight it on the preview canvas.
    """

    code: str
    detail: str
    node_id: NotRequired[str]


class PlannerNodeDict(TypedDict):
    """One node from the planner's high-level plan."""

    id: NotRequired[str]
    label: str
    node_type: str
    purpose: str
    parent: NotRequired[str]
    action: NotRequired[Literal["keep", "update", "add"]]
    tool: NotRequired[dict[str, str]]


class PlannerEdgeDict(TypedDict):
    """Compact topology emitted by the planner for parallel node building."""

    source: str
    target: str
    source_handle: NotRequired[str]
    target_handle: NotRequired[str]


class PlannerStartInputDict(TypedDict):
    """One user-supplied input the start node will declare.

    The planner emits this list so the builder can populate
    ``start.data.variables`` and downstream ``{#start.<var>#}`` references
    resolve at run time. Optional — older prompts may omit it; the runner's
    postprocess walker still auto-fixes missing references.
    """

    variable: str
    label: str
    type: str  # "text-input" | "paragraph" | "number" | "select" | "file" | "file-list"


class PlannerOutputContractDict(TypedDict):
    """Bounded planner intent for a dynamic output, not runtime validation."""

    meaning: str
    representation: str


class PlannerResultDict(TypedDict):
    """Top-level planner response."""

    title: str
    description: str
    # Concrete mode the planner chose ("workflow" / "advanced-chat"). Parsed
    # leniently — an ``auto`` request infers the mode from the terminal node
    # when this is missing or invalid, so a bad value never fails the plan.
    mode: NotRequired[str]
    app_name: NotRequired[str]
    icon: NotRequired[str]
    start_inputs: NotRequired[list[PlannerStartInputDict]]
    # ``{"<node id>": ["<output name>", …]}`` for the producers whose output
    # names their own config chooses (code / parameter-extractor /
    # human-input / structured-output llm). Optional — a plan without it
    # builds exactly as it did before, with each isolated node builder
    # guessing the names again.
    node_outputs: NotRequired[dict[str, list[str]]]
    node_output_contracts: NotRequired[dict[str, dict[str, PlannerOutputContractDict]]]
    nodes: list[PlannerNodeDict]
    edges: NotRequired[list[PlannerEdgeDict]]


class GraphNodePositionDict(TypedDict):
    x: float
    y: float


class GraphNodeDict(TypedDict):
    """A workflow graph node as serialised in the draft graph JSON."""

    id: str
    type: str  # ReactFlow custom-node key, e.g. "custom"
    position: GraphNodePositionDict
    data: dict
    parentId: NotRequired[str]
    extent: NotRequired[Literal["parent"] | list[list[float]]]
    zIndex: NotRequired[int]
    width: NotRequired[int]
    height: NotRequired[int]
    positionAbsolute: NotRequired[GraphNodePositionDict]
    sourcePosition: NotRequired[str]
    targetPosition: NotRequired[str]
    selected: NotRequired[bool]
    dragging: NotRequired[bool]


class GraphEdgeDict(TypedDict):
    """A workflow graph edge as serialised in the draft graph JSON."""

    id: str
    source: str
    target: str
    type: str  # always "custom" for Dify's custom-edge renderer
    sourceHandle: NotRequired[str]
    targetHandle: NotRequired[str]
    zIndex: NotRequired[int]
    data: NotRequired[dict]


class GraphViewportDict(TypedDict):
    x: float
    y: float
    zoom: float


class GraphDict(TypedDict):
    """Full graph payload — matches ``WorkflowService.sync_draft_workflow``."""

    nodes: list[GraphNodeDict]
    edges: list[GraphEdgeDict]
    viewport: GraphViewportDict


class WorkflowGenerateResultDict(TypedDict):
    """What the runner returns. ``error`` is "" on success.

    ``app_name`` and ``icon`` are populated from the planner output when the
    LLM emits them (newer prompts) and default to empty strings when it
    doesn't. The frontend's ``applyToNewApp`` consumes them with its own
    fallback so old prompts and missing fields stay safe.

    ``errors`` is the structured-error sibling of ``error``. ``error`` is a
    human-readable concatenation kept for backwards compat with the original
    envelope; ``errors`` carries the machine-readable codes so the frontend
    can localise the message and tie failures to specific nodes. On success
    both ``error == ""`` and ``errors == []``.
    """

    graph: GraphDict
    message: str
    app_name: str
    icon: str
    error: str
    errors: list[WorkflowGenerateErrorDict]
    # Resolved concrete generation mode ("workflow" / "advanced-chat"). Stamped
    # onto every envelope so a ``mode="auto"`` request can tell the frontend
    # which app type to create; present for explicit modes too for uniformity.
    mode: NotRequired[str]
