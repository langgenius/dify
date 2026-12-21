"""What changed between two versions of a workflow, ignoring editor layout and import defaults."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from pydantic import BaseModel, Field

from constants.trigger import TRIGGER_NODE_TYPES
from core.db.session_factory import session_factory
from graphon.enums import BuiltinNodeTypes
from graphon.variables import SecretVariable, VariableBase
from libs import helper
from models.model import App
from models.workflow import Workflow
from services.workflow.node_defaults import fill_node_data

DATA_UI_KEYS: Final = frozenset({"selected", "_connectedSourceHandleIds", "_connectedTargetHandleIds"})
_ENTRY_TYPES: Final = frozenset({BuiltinNodeTypes.START, BuiltinNodeTypes.DATASOURCE, *TRIGGER_NODE_TYPES})


@dataclass(frozen=True)
class WorkflowSnapshot:
    graph: Mapping[str, Any]
    features: Mapping[str, Any]
    environment_variable_names: frozenset[str]


class NodeChange(BaseModel):
    id: str
    type: str
    title: str
    fields: list[str]


class WorkflowDiff(BaseModel):
    published: bool = Field(description="false when the app was never published; then everything counts as added")
    nodes_added: list[NodeChange]
    nodes_removed: list[NodeChange]
    nodes_changed: list[NodeChange]
    edges_added: list[str]
    edges_removed: list[str]
    features_changed: bool
    env_added: list[str]
    env_removed: list[str]


def _nodes(graph: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(n.get("id")): n for n in graph.get("nodes") or [] if isinstance(n, Mapping)}


def _data(node: Mapping[str, Any]) -> dict[str, Any]:
    """Node data with import defaults filled, so a default added only by an import is not a change."""
    data = node.get("data")
    if not isinstance(data, Mapping):
        return {}
    return {k: v for k, v in fill_node_data(data).items() if k not in DATA_UI_KEYS}


def _change(node: Mapping[str, Any], fields: list[str] | None = None) -> NodeChange:
    data = _data(node)
    return NodeChange(
        id=str(node.get("id")), type=str(data.get("type", "")), title=str(data.get("title", "")), fields=fields or []
    )


def _edges(graph: Mapping[str, Any]) -> set[str]:
    return {
        f"{e.get('source')} → {e.get('target')} ({e.get('sourceHandle', 'source')})"
        for e in graph.get("edges") or []
        if isinstance(e, Mapping)
    }


def _runnable(graph: Mapping[str, Any]) -> dict[str, Any]:
    """The graph as a run sees it: the editor's layout and selection state don't count."""
    nodes = _nodes(graph)
    return {
        "nodes": {i: {"data": _data(n), "parent": n.get("parentId")} for i, n in nodes.items()},
        # A run without a chosen entry starts at the first of these, and follows a step's edges in their order.
        "entries": [i for i, n in nodes.items() if _data(n).get("type") in _ENTRY_TYPES],
        "edges": [
            [e.get("source"), e.get("sourceHandle") or "source", e.get("target"), e.get("targetHandle") or "target"]
            for e in graph.get("edges") or []
            if isinstance(e, Mapping)
        ],
    }


def same_graph(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    # As JSON, because Python takes true and 1 for equal.
    return json.dumps(_runnable(a), sort_keys=True) == json.dumps(_runnable(b), sort_keys=True)


def _variable(variable: VariableBase) -> dict[str, Any]:
    return variable.model_dump(mode="json", exclude={"value"} if isinstance(variable, SecretVariable) else None)


def draft_token(draft: Workflow) -> str:
    """Changes when anything a DSL import replaces changes; editor layout and secret values don't count."""
    content = {
        "graph": _runnable(draft.graph_dict),
        "features": draft.features_dict,
        "environment_variables": [_variable(v) for v in draft.environment_variables],
        "conversation_variables": [_variable(v) for v in draft.conversation_variables],
    }
    return helper.generate_text_hash(json.dumps(content, sort_keys=True))


def current_draft_token(tenant_id: str, app_id: str) -> str | None:
    """The app draft's `draft_token`, read in its own session; None when the app has no draft."""
    from services.workflow_service import WorkflowService

    with session_factory.create_session() as session:
        app = session.get(App, app_id)
        if app is None or app.tenant_id != tenant_id:
            return None
        draft = WorkflowService.get_draft_workflow(app, session=session)
        return draft_token(draft) if draft else None


def diff_workflows(published: WorkflowSnapshot | None, draft: WorkflowSnapshot) -> WorkflowDiff:
    base = published or WorkflowSnapshot(graph={}, features={}, environment_variable_names=frozenset())
    old, new = _nodes(base.graph), _nodes(draft.graph)
    changed = []
    for node_id in sorted(old.keys() & new.keys()):
        before, after = _data(old[node_id]), _data(new[node_id])
        fields = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        if fields:
            changed.append(_change(new[node_id], fields))
    old_edges, new_edges = _edges(base.graph), _edges(draft.graph)
    return WorkflowDiff(
        published=published is not None,
        nodes_added=[_change(new[i]) for i in sorted(new.keys() - old.keys())],
        nodes_removed=[_change(old[i]) for i in sorted(old.keys() - new.keys())],
        nodes_changed=changed,
        edges_added=sorted(new_edges - old_edges),
        edges_removed=sorted(old_edges - new_edges),
        features_changed=dict(base.features) != dict(draft.features) if published else False,
        env_added=sorted(draft.environment_variable_names - base.environment_variable_names),
        env_removed=sorted(base.environment_variable_names - draft.environment_variable_names),
    )
