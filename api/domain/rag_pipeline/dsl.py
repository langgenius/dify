"""The knowledge pipeline DSL document and the rules for importing and exporting it.

Invariants:

- A ``PipelineDsl`` exists only for a document whose envelope is valid: a mapping with a text version and
  pipeline data. Its workflow is validated separately, because an import that needs confirmation is held
  without looking at the workflow.
- The workflow graph and variables are stored verbatim, so they stay JSON mappings whose unknown keys
  survive. Transformations return new values and never change their input.
- Everything here is decided from values alone. Nothing performs I/O.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Self

import yaml

from domain.rag_pipeline.errors import (
    ChunkStructureConflictError,
    InvalidPipelineDslError,
    PipelineDslWorkflowError,
)
from graphon.enums import BuiltinNodeTypes
from graphon.variables.types import SegmentType

CURRENT_PIPELINE_DSL_VERSION = "0.1.0"
PIPELINE_DSL_KIND = "rag_pipeline"
KNOWLEDGE_INDEX_NODE_TYPE = "knowledge-index"
MAX_PIPELINE_NAME_LENGTH = 255

_DEFAULT_EXPORT_ICON = "📙"
_DEFAULT_EXPORT_ICON_TYPE = "emoji"
_DEFAULT_EXPORT_ICON_BACKGROUND = "#FFEAD5"

type JsonMapping = Mapping[str, Any]


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineIcon:
    """A knowledge base icon as a DSL document or a caller states it. None means the field was not given."""

    icon: str | None = None
    icon_type: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None

    def stored(self) -> dict[str, str | None]:
        """The icon as the knowledge base keeps it. Fields that were not given are stored as null."""
        return {
            "icon_type": self.icon_type,
            "icon": self.icon,
            "icon_background": self.icon_background,
            "icon_url": self.icon_url,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineWorkflowDsl:
    """The workflow part of a document: a graph whose nodes are mappings, and three variable lists."""

    graph: JsonMapping
    environment_variables: tuple[JsonMapping, ...]
    conversation_variables: tuple[JsonMapping, ...]
    rag_pipeline_variables: tuple[Any, ...]

    @property
    def nodes(self) -> tuple[JsonMapping, ...]:
        return tuple(self.graph.get("nodes", ()))

    def without_viewport(self) -> Self:
        """Drop the source canvas position, which must not decide the imported pipeline's first view."""
        return self._with_graph({key: value for key, value in self.graph.items() if key != "viewport"})

    def with_dataset_references(self, restore: Callable[[object], str | None]) -> Self:
        """Replace exported knowledge base references in retrieval nodes with the ids ``restore`` returns.

        References for which ``restore`` returns None are dropped. Other nodes are kept as they are.
        """
        if "nodes" not in self.graph:
            return self
        return self._with_graph(
            {**self.graph, "nodes": [_with_restored_references(node, restore) for node in self.nodes]}
        )

    def knowledge_index_nodes(self) -> tuple[JsonMapping, ...]:
        """The data of every Knowledge Index node, in graph order.

        Raises ``PipelineDslWorkflowError`` when the workflow has none, because the pipeline's
        knowledge base is configured from it.
        """
        found = tuple(
            _node_data(node) for node in self.nodes if _node_data(node).get("type") == KNOWLEDGE_INDEX_NODE_TYPE
        )
        if not found:
            raise PipelineDslWorkflowError("DSL is not valid, please check the Knowledge Index node.")
        return found

    def _with_graph(self, graph: JsonMapping) -> Self:
        return type(self)(
            graph=graph,
            environment_variables=self.environment_variables,
            conversation_variables=self.conversation_variables,
            rag_pipeline_variables=self.rag_pipeline_variables,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineMetadata:
    """What a document says about the pipeline itself.

    A ``name`` or ``description`` of None means the document does not have the field: an overwrite keeps
    the existing value. A field given as null is refused.
    """

    name: str | None
    description: str | None
    icon: PipelineIcon


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineDsl:
    """A document whose envelope is a valid knowledge pipeline DSL.

    Only the envelope is validated on construction. The parts are validated when they are asked for, so a
    document that is held for confirmation is not rejected for a part nobody has read yet.

    The three parts are kept as written: ``metadata`` validates ``pipeline_source``, ``require_workflow``
    validates ``workflow_source``, and the plugin runtime's adapter validates ``dependencies``.
    """

    version: str
    pipeline_source: object
    dependencies: object
    workflow_source: object

    @classmethod
    def from_yaml(cls, content: str) -> Self:
        """Read a document's text. Raises ``InvalidPipelineDslError`` when it is not YAML, and as ``parse`` does."""
        try:
            document = yaml.safe_load(content)
        except yaml.YAMLError as error:
            raise InvalidPipelineDslError(f"Invalid YAML format: {error}") from error
        return cls.parse(document)

    @classmethod
    def parse(cls, document: object) -> Self:
        """Validate a parsed YAML document's envelope.

        Accepts any value. Returns a ``PipelineDsl`` whose version defaults to the current DSL version.
        Raises ``InvalidPipelineDslError`` when the document is not a mapping, its version is not text, or
        it has no pipeline data.
        """
        if not isinstance(document, Mapping):
            raise InvalidPipelineDslError("Invalid YAML format: content must be a mapping")
        version = document.get("version") or CURRENT_PIPELINE_DSL_VERSION
        if not isinstance(version, str):
            raise InvalidPipelineDslError(f"Invalid version type, expected str, got {type(version)}")
        pipeline_source = document.get(PIPELINE_DSL_KIND)
        if not pipeline_source:
            raise InvalidPipelineDslError("Missing rag_pipeline data in YAML content")
        return cls(
            version=version,
            pipeline_source=pipeline_source,
            dependencies=document.get("dependencies"),
            workflow_source=document.get("workflow"),
        )

    def metadata(self) -> PipelineMetadata:
        """Validate the pipeline data.

        Raises ``InvalidPipelineDslError`` when it is not a mapping, one of its fields is not text, its name
        or description is given as null, or its name is longer than a pipeline name can be.
        """
        source = self.pipeline_source
        if not isinstance(source, Mapping):
            raise InvalidPipelineDslError("Invalid rag_pipeline data in YAML content: must be a mapping")
        return PipelineMetadata(
            name=_pipeline_name(source),
            description=_text_when_given(source, "description"),
            icon=PipelineIcon(
                icon=_optional_text(source, "icon"),
                icon_type=_optional_text(source, "icon_type"),
                icon_background=_optional_text(source, "icon_background"),
                icon_url=_optional_text(source, "icon_url"),
            ),
        )

    def require_workflow(self) -> PipelineWorkflowDsl:
        """Validate the workflow part.

        Raises ``PipelineDslWorkflowError`` when the workflow is missing or not a mapping, when its
        graph is not a mapping, when its nodes or variable lists have the wrong shape, or when a knowledge
        retrieval node's knowledge base references are not a collection.
        """
        workflow = self.workflow_source
        if not workflow or not isinstance(workflow, Mapping):
            raise PipelineDslWorkflowError("Missing workflow data for rag pipeline")
        graph = workflow.get("graph", {})
        if not isinstance(graph, Mapping):
            raise PipelineDslWorkflowError("Workflow graph must be a mapping")
        nodes = _list_of_mappings(graph.get("nodes", []), "workflow.graph.nodes")
        if not all(isinstance(node.get("data", {}), Mapping) for node in nodes):
            raise PipelineDslWorkflowError("Invalid workflow.graph.nodes: node data must be a mapping")
        if not all(_has_iterable_references(_node_data(node)) for node in nodes):
            raise PipelineDslWorkflowError(
                "Invalid workflow.graph.nodes: dataset_ids of a knowledge retrieval node must be a list"
            )
        return PipelineWorkflowDsl(
            graph=graph,
            environment_variables=_list_of_mappings(
                workflow.get("environment_variables", []), "workflow.environment_variables"
            ),
            conversation_variables=_list_of_mappings(
                workflow.get("conversation_variables", []), "workflow.conversation_variables"
            ),
            rag_pipeline_variables=_list(workflow.get("rag_pipeline_variables", []), "workflow.rag_pipeline_variables"),
        )


def require_chunk_structure_kept(*, published: bool, current: str | None, incoming: str) -> None:
    """Refuse a document whose chunk structure differs from the one a published pipeline indexes with.

    Raises ``ChunkStructureConflictError``. A pipeline that is not published accepts any chunk structure.
    """
    if published and current != incoming:
        raise ChunkStructureConflictError


def build_export_document(
    *,
    name: str,
    description: str,
    icon: JsonMapping | None,
    workflow: JsonMapping,
    dependencies: Sequence[JsonMapping],
    include_secret: bool,
    export_reference: Callable[[str], str],
) -> dict[str, Any]:
    """Build the exported document from a pipeline's stored values.

    ``icon`` is the knowledge base's stored icon, or None when it has none. ``workflow`` is the draft
    workflow's content as stored, secrets included. Unless ``include_secret`` is set, the values of secret
    environment variables are blanked and credential references on tool nodes and agent tools are
    removed. Knowledge base ids in retrieval nodes are always replaced with ``export_reference`` of the
    id. Inputs are not changed.
    """
    graph = workflow.get("graph", {})
    if not include_secret and "environment_variables" in workflow:
        workflow = {
            **workflow,
            "environment_variables": [
                _without_secret_value(variable) for variable in workflow["environment_variables"]
            ],
        }
    return {
        "version": CURRENT_PIPELINE_DSL_VERSION,
        "kind": PIPELINE_DSL_KIND,
        PIPELINE_DSL_KIND: {
            "name": name,
            "icon": icon.get("icon", _DEFAULT_EXPORT_ICON) if icon else _DEFAULT_EXPORT_ICON,
            "icon_type": icon.get("icon_type", _DEFAULT_EXPORT_ICON_TYPE) if icon else _DEFAULT_EXPORT_ICON_TYPE,
            "icon_background": (
                icon.get("icon_background", _DEFAULT_EXPORT_ICON_BACKGROUND)
                if icon
                else _DEFAULT_EXPORT_ICON_BACKGROUND
            ),
            "icon_url": icon.get("icon_url") if icon else None,
            "description": description,
        },
        "workflow": {
            **workflow,
            "graph": {
                **graph,
                "nodes": [
                    _exported_node(node, include_secret=include_secret, export_reference=export_reference)
                    for node in graph.get("nodes", [])
                ],
            },
        }
        if "graph" in workflow
        else dict(workflow),
        "dependencies": list(dependencies),
    }


def _exported_node(
    node: JsonMapping, *, include_secret: bool, export_reference: Callable[[str], str]
) -> dict[str, Any]:
    data = node.get("data", {})
    if not data:
        return dict(node)
    node_type = data.get("type", "")
    exported = dict(data)
    if node_type == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
        exported["dataset_ids"] = [export_reference(dataset_id) for dataset_id in data.get("dataset_ids", [])]
    if not include_secret and node_type == BuiltinNodeTypes.TOOL:
        exported.pop("credential_id", None)
    if not include_secret and node_type == BuiltinNodeTypes.AGENT:
        exported = _without_agent_tool_credentials(exported)
    return {**node, "data": exported}


def _without_secret_value(variable: JsonMapping) -> JsonMapping:
    if variable.get("value_type") != SegmentType.SECRET:
        return variable
    return {**variable, "value": ""}


def _without_agent_tool_credentials(data: dict[str, Any]) -> dict[str, Any]:
    parameters = data.get("agent_parameters", {})
    tools = parameters.get("tools", {})
    if not tools.get("value"):
        return data
    stripped = [{key: value for key, value in tool.items() if key != "credential_id"} for tool in tools["value"]]
    return {**data, "agent_parameters": {**parameters, "tools": {**tools, "value": stripped}}}


def _has_iterable_references(node_data: JsonMapping) -> bool:
    """Whether a node's knowledge base references can be walked. Only retrieval nodes carry any.

    The entries are not checked: one that cannot be restored is dropped, whatever its type.
    """
    if node_data.get("type", "") != BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL or "dataset_ids" not in node_data:
        return True
    return isinstance(node_data["dataset_ids"], Iterable)


def _with_restored_references(node: JsonMapping, restore: Callable[[object], str | None]) -> JsonMapping:
    data = _node_data(node)
    if data.get("type", "") != BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
        return node
    restored = [dataset_id for reference in data.get("dataset_ids", []) if (dataset_id := restore(reference))]
    return {**node, "data": {**data, "dataset_ids": restored}}


def _node_data(node: JsonMapping) -> JsonMapping:
    return node.get("data", {})


def _optional_text(pipeline_data: JsonMapping, field: str) -> str | None:
    value = pipeline_data.get(field)
    if value is not None and not isinstance(value, str):
        raise InvalidPipelineDslError(f"Invalid rag_pipeline.{field} in YAML content: must be text")
    return value


def _text_when_given(pipeline_data: JsonMapping, field: str) -> str | None:
    """A field that must be text when the document has it. None only when the document does not have it."""
    if field not in pipeline_data:
        return None
    value = pipeline_data[field]
    if not isinstance(value, str):
        raise InvalidPipelineDslError(f"Invalid rag_pipeline.{field} in YAML content: must be text")
    return value


def _pipeline_name(pipeline_data: JsonMapping) -> str | None:
    name = _text_when_given(pipeline_data, "name")
    if name is not None and len(name) > MAX_PIPELINE_NAME_LENGTH:
        raise InvalidPipelineDslError(
            f"Invalid rag_pipeline.name in YAML content: must be at most {MAX_PIPELINE_NAME_LENGTH} characters"
        )
    return name


def _list(value: object, where: str) -> tuple[Any, ...]:
    if not isinstance(value, Sequence) or isinstance(value, str):
        raise PipelineDslWorkflowError(f"Invalid {where}: must be a list")
    return tuple(value)


def _list_of_mappings(value: object, where: str) -> tuple[JsonMapping, ...]:
    items = _list(value, where)
    if not all(isinstance(item, Mapping) for item in items):
        raise PipelineDslWorkflowError(f"Invalid {where}: every item must be a mapping")
    return items
