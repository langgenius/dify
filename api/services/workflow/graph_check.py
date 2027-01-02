"""Problems in a workflow graph that would fail at import, in the editor or at run time, each located."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy.orm import Session

from constants.trigger import TRIGGER_NODE_TYPES
from core.workflow.human_input_adapter import adapt_node_config_for_graph, parse_human_input_delivery_methods
from core.workflow.node_factory import DifyNodeFactory, resolve_workflow_node_class
from core.workflow.variable_prefixes import ROOT_VARIABLE_NODE_IDS
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDictAdapter
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.base.node import Node
from graphon.nodes.end.entities import EndNodeData
from graphon.variables import VariableBase
from models import AppMode
from services.workflow.node_defaults import complete_sub_models, editor_defaults, node_data_type
from services.workflow.output_conflicts import (
    ConflictKind,
    OutputAnalysisEdge,
    OutputAnalysisNode,
    OutputDecl,
    output_conflicts,
)
from services.workflow.tool_credential_validation import check_tool_credentials
from services.workflow_service import WorkflowService
from services.workflow_variable_reference_validator import SOURCE_HANDLE, branch_handles

logger = logging.getLogger(__name__)

GRAPH_MODES: Final = frozenset({AppMode.WORKFLOW, AppMode.ADVANCED_CHAT})
MESSAGE_MODES: Final = frozenset({AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.COMPLETION})
CONTAINER_NODE_TYPES: Final = frozenset({BuiltinNodeTypes.ITERATION, BuiltinNodeTypes.LOOP})
_CANVAS_NOTE_TYPE: Final = "custom-note"


class IssueSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class IssueCode(StrEnum):
    GRAPH_INVALID = "graph_invalid"
    MODE_INCOMPATIBLE = "mode_incompatible"
    UNKNOWN_NODE_TYPE = "unknown_node_type"
    NODE_DATA_INVALID = "node_data_invalid"
    EDGE_ENDPOINT_MISSING = "edge_endpoint_missing"
    BRANCH_HANDLE_INVALID = "branch_handle_invalid"
    REFERENCE_MISSING = "reference_missing"
    CONTAINER_START_MISSING = "container_start_missing"
    OUTPUT_NAME_DUPLICATE = "output_name_duplicate"
    OUTPUT_TYPE_CONFLICT = "output_type_conflict"
    BRANCH_UNCONNECTED = "branch_unconnected"
    RESOURCE_UNAVAILABLE = "resource_unavailable"

    @property
    def severity(self) -> IssueSeverity:
        return IssueSeverity.WARNING if self in _WARNING_CODES else IssueSeverity.ERROR


_WARNING_CODES: Final = frozenset({IssueCode.BRANCH_UNCONNECTED, IssueCode.RESOURCE_UNAVAILABLE})


@dataclass(frozen=True)
class GraphIssue:
    code: IssueCode
    message: str
    node_id: str | None = None
    loc: tuple[str | int, ...] = field(default_factory=tuple)
    subject: tuple[str, ...] = field(default_factory=tuple, repr=False, compare=False)


ResourceCheck = Callable[[Mapping[str, Any]], str | None]


def is_canvas_note(node: Mapping[str, Any]) -> bool:
    """Canvas notes are persisted with the graph but have no executable data."""
    return node.get("type") == _CANVAS_NOTE_TYPE


def validate_runtime_node(node: Mapping[str, Any]) -> BaseNodeData:
    """Use the execution schema without supplying editor defaults or creating a node."""
    _, typed, _, resolved = DifyNodeFactory.validate_node_config(node)
    if typed["data"].type == BuiltinNodeTypes.HUMAN_INPUT:
        parse_human_input_delivery_methods(resolved)
    return resolved


def refused_node_types(mode: AppMode) -> frozenset[str]:
    if mode == AppMode.ADVANCED_CHAT:
        return frozenset({BuiltinNodeTypes.END, *TRIGGER_NODE_TYPES})
    return frozenset({BuiltinNodeTypes.ANSWER})


def credential_check(workspace_id: str, environment: Mapping[str, VariableBase], session: Session) -> ResourceCheck:
    """A `ResourceCheck` reporting what publish's credential check would refuse for one node."""

    service = WorkflowService()

    def check(node: Mapping[str, Any]) -> str | None:
        try:
            service.validate_node_credentials(workspace_id, node, environment, session=session)
        except ValueError as error:
            return str(error)
        return None

    return check


@dataclass(frozen=True)
class _Node:
    """One node read once: its data with editor defaults filled, what reading it found wrong,
    and the variables it references (empty when its data could not be read)."""

    id: str
    data: Mapping[str, Any]
    issues: tuple[GraphIssue, ...] = ()
    references: Mapping[str, Sequence[str]] = field(default_factory=dict)
    outputs: tuple[OutputDecl, ...] = ()

    @property
    def type(self) -> str:
        return str(self.data.get("type", ""))


@dataclass(frozen=True)
class _Graph:
    nodes: Mapping[str, _Node]
    edges: Sequence[Mapping[str, Any]]
    # Node id -> its Iteration / Loop container id, "" at the top level.
    parents: Mapping[str, str] = field(default_factory=dict)


def _data_loc(node_id: str, *path: str | int) -> tuple[str | int, ...]:
    return ("nodes", node_id, "data", *path)


def _references(node_class: type[Node], config: Mapping[str, Any]) -> Mapping[str, Sequence[str]]:
    """The node's own references; a container's children are read on their own, so it gets a graph of itself."""
    return node_class.extract_variable_selector_to_variable_mapping(
        graph_config={"nodes": [config], "edges": []}, config=NodeConfigDictAdapter.validate_python(config)
    )


def _read_known_node(node_id: str, raw_data: Mapping[str, Any], node_class: type[Node]) -> _Node:
    data = editor_defaults(raw_data)
    model = node_data_type(node_class.node_type, node_class)
    config = adapt_node_config_for_graph({"id": node_id, "data": data})
    try:
        validated = model.model_validate(config["data"])
    except ValidationError as error:
        problems = error.errors(include_url=False, include_input=False, include_context=False)
        issues = tuple(
            GraphIssue(IssueCode.NODE_DATA_INVALID, p["msg"], node_id, _data_loc(node_id, *p["loc"])) for p in problems
        )
        return _Node(node_id, data, issues)
    outputs = (
        tuple(
            OutputDecl(index=index, variable=variable, value_type=output.value_type.value)
            for index, output in enumerate(validated.outputs)
            if (variable := output.variable.strip())
        )
        if isinstance(validated, EndNodeData)
        else ()
    )
    return _Node(
        node_id,
        complete_sub_models(model, data),
        references=_references(node_class, config),
        outputs=outputs,
    )


def _read_node(node_id: str, raw: Mapping[str, Any]) -> _Node:
    raw_data: Mapping[str, Any] = raw["data"]
    node_type = str(raw_data.get("type", ""))
    try:
        node_class = resolve_workflow_node_class(
            node_type=node_type, node_version=str(raw_data.get("version", "1")), node_data=raw_data
        )
    except ValueError:
        issue = GraphIssue(
            IssueCode.UNKNOWN_NODE_TYPE, f"Unknown node type {node_type!r}", node_id, _data_loc(node_id, "type")
        )
        return _Node(node_id, raw_data, (issue,))
    try:
        return _read_known_node(node_id, raw_data, node_class)
    except Exception as error:
        # A validator or reference reader can raise other errors on bad or newer data; report this node, check the rest.
        logger.warning("node %s data could not be read (%s)", node_id, type(error).__name__)
        message = f"The node data could not be read ({type(error).__name__}: {error})"
        return _Node(
            node_id, raw_data, (GraphIssue(IssueCode.NODE_DATA_INVALID, message, node_id, _data_loc(node_id)),)
        )


def _mode_issues(graph: _Graph, mode: AppMode) -> Iterable[GraphIssue]:
    refused = refused_node_types(mode)
    for node in graph.nodes.values():
        if node.type in refused:
            yield GraphIssue(
                IssueCode.MODE_INCOMPATIBLE,
                f"A {mode} app can't hold a {node.type} node",
                node.id,
                _data_loc(node.id, "type"),
            )


def _node_issues(graph: _Graph) -> Iterable[GraphIssue]:
    for node in graph.nodes.values():
        yield from node.issues
        start = node.data.get("start_node_id")
        if node.type in CONTAINER_NODE_TYPES and start and start not in graph.nodes:
            yield GraphIssue(
                IssueCode.CONTAINER_START_MISSING,
                f"start_node_id {start!r} is not in the graph",
                node.id,
                _data_loc(node.id, "start_node_id"),
            )


def _edge_issues(graph: _Graph) -> Iterable[GraphIssue]:
    for index, edge in enumerate(graph.edges):
        edge_id = str(edge.get("id", index))
        for end in ("source", "target"):
            endpoint = edge.get(end)
            if not isinstance(endpoint, str) or endpoint not in graph.nodes:
                yield GraphIssue(
                    IssueCode.EDGE_ENDPOINT_MISSING,
                    f"Edge {end} {endpoint!r} is not a node",
                    None,
                    ("edges", edge_id, end),
                    (repr(endpoint),),
                )
        source = graph.nodes.get(str(edge.get("source")))
        valid = branch_handles(source.data) if source else None
        handle = str(edge.get("sourceHandle", SOURCE_HANDLE))
        if valid is not None and handle not in valid:
            yield GraphIssue(
                IssueCode.BRANCH_HANDLE_INVALID,
                f"sourceHandle {handle!r} is not a branch of {edge.get('source')!r}; use one of {sorted(valid)}",
                str(edge.get("source")),
                ("edges", edge_id, "sourceHandle"),
                (str(edge.get("source")), handle),
            )


def _unconnected_branch_issues(graph: _Graph) -> Iterable[GraphIssue]:
    for node in graph.nodes.values():
        handles = branch_handles(node.data)
        if handles is None:
            continue
        used = {str(e.get("sourceHandle", SOURCE_HANDLE)) for e in graph.edges if e.get("source") == node.id}
        for handle in sorted(handles - used):
            yield GraphIssue(
                IssueCode.BRANCH_UNCONNECTED,
                f"Branch {handle!r} of {node.id!r} has no edge; a run that takes it stops there",
                node.id,
                ("nodes", node.id),
            )


def _output_name_issues(graph: _Graph) -> Iterable[GraphIssue]:
    """End nodes share one set of workflow outputs. Like the editor, a name may repeat only on End nodes that never
    run together (mutually exclusive branches), and then only with one declared type."""
    admitted_nodes = [
        OutputAnalysisNode(
            id=node.id,
            node_type=node.type,
            parent_id=graph.parents.get(node.id, ""),
            selects_one_branch=branch_handles(node.data) is not None,
            outputs=node.outputs,
        )
        for node in graph.nodes.values()
        if not node.issues
    ]
    admitted_edges: list[OutputAnalysisEdge] = []
    for edge in graph.edges:
        source = edge.get("source")
        target = edge.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            continue
        source_handle = edge.get("sourceHandle")
        edge_data = edge.get("data")
        admitted_edges.append(
            OutputAnalysisEdge(
                source=source,
                target=target,
                source_handle=source_handle if isinstance(source_handle, str) and source_handle else SOURCE_HANDLE,
                is_temp=bool(isinstance(edge_data, Mapping) and edge_data.get("_isTemp")),
            )
        )
    for conflict in output_conflicts(admitted_nodes, admitted_edges):
        loc = _data_loc(conflict.node_id, "outputs", conflict.output_index, "variable")
        if conflict.kind is ConflictKind.DUPLICATE_NAME:
            yield GraphIssue(
                IssueCode.OUTPUT_NAME_DUPLICATE,
                f"Output {conflict.variable!r} is used by End node outputs that can run in the same execution; "
                "rename one, or move them onto mutually exclusive branches",
                conflict.node_id,
                loc,
            )
        else:
            yield GraphIssue(
                IssueCode.OUTPUT_TYPE_CONFLICT,
                f"Output {conflict.variable!r} is declared as {', '.join(conflict.types)} on branches that never "
                "run together; End nodes reusing a name must declare the same type",
                conflict.node_id,
                loc,
            )


def _reference_issues(graph: _Graph) -> Iterable[GraphIssue]:
    for node in graph.nodes.values():
        for key, selector in node.references.items():
            if selector and selector[0] not in ROOT_VARIABLE_NODE_IDS and selector[0] not in graph.nodes:
                yield GraphIssue(
                    IssueCode.REFERENCE_MISSING,
                    f"{key} reads node {selector[0]!r}, which is not in the graph",
                    node.id,
                    _data_loc(node.id),
                    (key, *selector),
                )


_CHECKS: Final[tuple[Callable[[_Graph], Iterable[GraphIssue]], ...]] = (
    _node_issues,
    _edge_issues,
    _unconnected_branch_issues,
    _output_name_issues,
    _reference_issues,
)


def _shape_issues(graph: Mapping[str, Any]) -> list[GraphIssue]:
    """The shape every later check reads: a list of nodes, each a mapping with a string id and mapping data,
    and a list of edge mappings."""
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return [GraphIssue(IssueCode.GRAPH_INVALID, "graph.nodes must be a list", None, ("nodes",))]
    issues: list[GraphIssue] = []
    seen_ids: set[str] = set()
    for index, node in enumerate(nodes):
        node_id = node.get("id") if isinstance(node, Mapping) else None
        if not isinstance(node, Mapping):
            issues.append(GraphIssue(IssueCode.GRAPH_INVALID, "A node must be a mapping", None, ("nodes", index)))
        elif not isinstance(node_id, str) or not node_id:
            issues.append(GraphIssue(IssueCode.GRAPH_INVALID, "A node needs a string id", None, ("nodes", index, "id")))
        elif node_id in seen_ids:
            issues.append(
                GraphIssue(
                    IssueCode.GRAPH_INVALID,
                    f"Node id {node_id!r} is used by more than one node; node ids must be unique",
                    node_id,
                    ("nodes", index, "id"),
                )
            )
        elif not isinstance(node.get("data"), Mapping):
            issues.append(
                GraphIssue(IssueCode.GRAPH_INVALID, "The node data must be a mapping", node_id, _data_loc(node_id))
            )
        if isinstance(node_id, str) and node_id:
            seen_ids.add(node_id)
    edges = graph.get("edges")
    if edges is None:
        return issues
    if not isinstance(edges, list):
        return [*issues, GraphIssue(IssueCode.GRAPH_INVALID, "graph.edges must be a list", None, ("edges",))]
    issues.extend(
        GraphIssue(IssueCode.GRAPH_INVALID, "An edge must be a mapping", None, ("edges", index))
        for index, edge in enumerate(edges)
        if not isinstance(edge, Mapping)
    )
    return issues


def _read_graph(graph: Mapping[str, Any]) -> tuple[_Graph, dict[str, Mapping[str, Any]]]:
    raw_nodes = {str(n["id"]): n for n in graph["nodes"] if not is_canvas_note(n)}
    view = _Graph(
        nodes={node_id: _read_node(node_id, raw) for node_id, raw in raw_nodes.items()},
        edges=graph.get("edges") or [],
        parents={node_id: str(raw.get("parentId") or "") for node_id, raw in raw_nodes.items()},
    )
    return view, raw_nodes


def new_graph_structure_issues(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[GraphIssue]:
    """Return newly broken graph shape, edges or references in a draft edit.

    A pre-existing broken link stays eligible for repair. The issue identity
    includes the invalid endpoint, handle or selector and ignores changes to
    suggestions in the diagnostic. Draft checks require no resources or mode.
    """

    def issues_for(graph: Mapping[str, Any]) -> list[GraphIssue]:
        shape_issues = _shape_issues(graph)
        if shape_issues:
            return shape_issues
        view, _ = _read_graph(graph)
        return [*_edge_issues(view), *_reference_issues(view)]

    def key(issue: GraphIssue) -> tuple[IssueCode, tuple[str | int, ...], tuple[str, ...]]:
        return issue.code, issue.loc, issue.subject or (issue.message,)

    issues = issues_for(after)
    if not issues:
        return []
    known = {key(issue) for issue in issues_for(before)}
    return [issue for issue in issues if key(issue) not in known]


def check_graph(graph: Mapping[str, Any], *, mode: AppMode, resources: ResourceCheck | None = None) -> list[GraphIssue]:
    shape_issues = _shape_issues(graph)
    if shape_issues:
        return shape_issues
    view, raw_nodes = _read_graph(graph)
    issues = list(_mode_issues(view, mode))
    issues.extend(issue for check in _CHECKS for issue in check(view))
    existing_locations = {(issue.node_id, issue.loc) for issue in issues}
    issues.extend(
        GraphIssue(IssueCode.NODE_DATA_INVALID, issue.message, issue.node_id, _data_loc(issue.node_id, *issue.path))
        for issue in check_tool_credentials(graph, complete=True)
        if (issue.node_id, _data_loc(issue.node_id, *issue.path)) not in existing_locations
    )
    if resources is not None:
        for node_id, raw in raw_nodes.items():
            problem = resources(raw)
            if problem:
                issues.append(GraphIssue(IssueCode.RESOURCE_UNAVAILABLE, problem, node_id, ("nodes", node_id)))
    return issues
