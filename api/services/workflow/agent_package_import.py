"""Pure graph preparation and orchestration for Workflow and Snippet Agent package imports."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from domain.workflow.agent_node import is_dify_agent_node_data, iter_agent_v2_nodes
from models.agent_config_entities import WorkflowNodeJobConfig
from services.agent.dsl_entities import (
    AGENT_NODE_JOB_DSL_KEY,
    AGENT_PACKAGE_REF_KEY,
    AgentNodeBindingDict,
    AgentPackage,
)
from services.agent.package_soul import (
    keep_hidden_soul_values,
    resolve_package_soul,
    workspace_skill_import_warnings,
)
from services.agent.session_policy import (
    apply_workflow_agent_session_policy_to_node_data,
    merge_workflow_agent_session_policy,
)
from services.entities.dsl_entities import DslImportWarning
from services.workflow.agent_package_contracts import (
    PreparedWorkflowAgentNodeImport,
    SavedWorkflowAgent,
    WorkflowAgentPackageImportResult,
    WorkflowAgentPackageImportStore,
)

_INLINE_BINDING_TYPE = "inline_agent"
_VALID_WORKFLOW_AGENT_BINDING_TYPES = frozenset({"roster_agent", _INLINE_BINDING_TYPE})


def is_agent_v2_graph(graph: Mapping[str, Any]) -> bool:
    """Return whether ``graph`` contains at least one native Dify Agent V2 node.

    Preconditions: ``graph`` is a decoded workflow graph mapping.
    Postconditions: pure inspection with no mutation or persistence access.
    """
    return any(
        isinstance(node.get("data"), Mapping) and is_dify_agent_node_data(node["data"])
        for node in graph.get("nodes", [])
        if isinstance(node, Mapping)
    )


def graph_without_package_bindings(graph: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deep copy of ``graph`` stripped of portable package bindings and jobs.

    Preconditions: ``graph`` is a decoded portable workflow graph mapping.
    Postconditions: returns an independent copy suitable for initial draft workflow sync
    before concrete inline Agent IDs are materialized; does not mutate ``graph``.
    """
    result = copy.deepcopy(dict(graph))
    for _node_id, raw_node_data in iter_agent_v2_nodes(result):
        if not isinstance(raw_node_data, dict):
            raise TypeError("Workflow Agent node data must be a dictionary.")
        binding = raw_node_data.get("agent_binding")
        if isinstance(binding, Mapping) and binding.get(AGENT_PACKAGE_REF_KEY):
            raw_node_data.pop("agent_binding", None)
        raw_node_data.pop(AGENT_NODE_JOB_DSL_KEY, None)
    return result


def import_workflow_agent_packages(
    *,
    store: WorkflowAgentPackageImportStore,
    tenant_id: str,
    portable_graph: Mapping[str, Any],
    raw_packages: Mapping[str, Any],
    saved_agents: Mapping[str, SavedWorkflowAgent] | None,
) -> WorkflowAgentPackageImportResult:
    """Validate, localize, and materialize portable Workflow Agent packages through ``store``.

    Preconditions: ``store`` participates in the caller's destination draft workflow
    transaction for ``tenant_id``; ``portable_graph`` and ``raw_packages`` come from an
    admitted Workflow or Snippet DSL import.
    Postconditions: validates every referenced package, binding type, and node job before
    staging writes through ``store``; rewrites each imported node to a materialized
    ``inline_agent`` binding with a fresh destination-owned session generation, flushes
    the updated graph through ``store``, and returns the rewritten graph, ordered
    warnings, and retirement candidates without mutating ``portable_graph``.
    ``saved_agents`` is None for a plain import, where every Agent is new. For an in-place
    update it maps step id to the Agent the step had: that Agent keeps its hidden values,
    session and history.
    """
    graph = copy.deepcopy(dict(portable_graph))
    packages = {key: AgentPackage.model_validate(value) for key, value in raw_packages.items()}

    prepared_nodes: list[tuple[PreparedWorkflowAgentNodeImport, dict[str, Any]]] = []
    for node_id, raw_node_data in iter_agent_v2_nodes(graph):
        if not isinstance(raw_node_data, dict):
            raise TypeError("Workflow Agent node data must be a dictionary.")
        raw_binding = raw_node_data.get("agent_binding")
        package_ref = raw_binding.get(AGENT_PACKAGE_REF_KEY) if isinstance(raw_binding, Mapping) else None
        if isinstance(raw_binding, Mapping) and isinstance(package_ref, str):
            package = packages.get(package_ref)
            if package is None:
                raise ValueError(f"Workflow Agent node {node_id} references unknown package {package_ref!r}.")
            if str(raw_binding.get("binding_type")) not in _VALID_WORKFLOW_AGENT_BINDING_TYPES:
                raise ValueError(f"Workflow Agent node {node_id} has an invalid binding type.")

            saved = saved_agents.get(node_id) if saved_agents is not None else None
            if saved is not None:
                package = package.model_copy(update={"soul": keep_hidden_soul_values(saved.soul, package.soul)})
            facts = store.load_soul_facts(tenant_id=tenant_id, soul=package.soul)
            soul, soul_warnings = resolve_package_soul(
                package=package,
                package_path=f"agent_packages.{package_ref}",
                facts=facts,
                previous=saved.soul if saved is not None else None,
            )
            raw_job = raw_node_data.get(AGENT_NODE_JOB_DSL_KEY) or {}
            node_job = WorkflowNodeJobConfig.model_validate(raw_job)
            node_job = merge_workflow_agent_session_policy(
                previous=saved.node_job if saved is not None else None,
                node_job=node_job,
                requested_enabled=node_job.continue_agent_session,
            )
            prepared_nodes.append(
                (
                    PreparedWorkflowAgentNodeImport(
                        node_id=node_id,
                        metadata=package.metadata,
                        soul=soul,
                        workspace_skills=tuple(package.workspace_skills),
                        node_job=node_job,
                        soul_warnings=tuple(soul_warnings),
                    ),
                    raw_node_data,
                )
            )

    materialized_bindings, retirement_candidates = store.replace_draft_bindings(
        items=[prepared for prepared, _node_data in prepared_nodes], in_place=saved_agents is not None
    )
    warnings: list[DslImportWarning] = []
    for (prepared, node_data), binding in zip(prepared_nodes, materialized_bindings, strict=True):
        apply_workflow_agent_session_policy_to_node_data(node_data=node_data, node_job=prepared.node_job)
        inline_binding: AgentNodeBindingDict = {
            "binding_type": _INLINE_BINDING_TYPE,
            "agent_id": binding.agent_id,
            "current_snapshot_id": binding.snapshot_id,
        }
        node_data["agent_binding"] = inline_binding
        node_data.pop(AGENT_NODE_JOB_DSL_KEY, None)
        warnings.extend(prepared.soul_warnings)
        warnings.extend(workspace_skill_import_warnings(binding.missing_workspace_skills))

    store.persist_workflow_graph(graph=graph)
    return WorkflowAgentPackageImportResult(
        graph=graph,
        warnings=warnings,
        retirement_candidates=retirement_candidates,
    )
