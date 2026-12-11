"""Assemble portable Agent node bindings for Workflow and Snippet DSL export."""

from __future__ import annotations

import copy
from typing import Any, Protocol

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidator
from services.agent.dsl_entities import (
    AGENT_NODE_JOB_DSL_KEY,
    AGENT_PACKAGE_REF_KEY,
    AgentNodeBindingDict,
    AgentPackage,
    make_portable_agent_package_from_metadata,
)
from services.agent.package_store import AgentPackageExportSource
from services.agent.session_policy import apply_workflow_agent_session_policy_to_node_data
from services.workflow.agent_package_contracts import WorkflowAgentPackageExportData


class WorkflowAgentPackageCollector(Protocol):
    """Collect archive asset metadata for one portable package without database I/O."""

    def collect_package(self, *, source: AgentPackageExportSource, package_ref: str) -> AgentPackage:
        """Collect archive references from detached metadata without reading storage."""
        ...


def export_workflow_agent_packages(
    source: WorkflowAgentPackageExportData,
    *,
    resource_exporter: WorkflowAgentPackageCollector | None = None,
) -> tuple[dict[str, Any], dict[str, AgentPackage]]:
    """Build a portable graph and packages from an admitted, detached Workflow source.

    Preconditions: ``source`` has already resolved exact persisted node bindings and
    snapshot ownership in the caller's export transaction. Archive sources require a
    non-null ``resource_exporter``.
    Postconditions: produces one package per distinct ``(agent_id, snapshot_id)`` pair
    in graph order, rewrites portable bindings and saved session policies onto a deep
    copy without modifying ``source.graph``, and performs no database or storage I/O.
    """
    graph = copy.deepcopy(source.graph)
    nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(graph))
    packages: dict[str, AgentPackage] = {}
    package_refs: dict[tuple[str, str], str] = {}

    for binding in source.bindings:
        package_ref = package_refs.get(binding.source_key)
        if package_ref is None:
            package_ref = f"agent_{len(packages) + 1}"
            package_refs[binding.source_key] = package_ref
            package_source = source.packages[binding.source_key]
            if isinstance(package_source, AgentPackageExportSource):
                if resource_exporter is None:
                    raise ValueError("Asset-bearing Agent package export requires a resource exporter.")
                packages[package_ref] = resource_exporter.collect_package(
                    source=package_source, package_ref=package_ref
                )
            else:
                packages[package_ref] = make_portable_agent_package_from_metadata(
                    package_source.metadata,
                    package_source.soul,
                    workspace_skills=list(package_source.workspace_skills),
                )
        node_data = nodes[binding.node_id]
        if not isinstance(node_data, dict):
            raise TypeError("Workflow Agent node data must be a dictionary.")
        portable_binding: AgentNodeBindingDict = {
            "binding_type": binding.binding_type,
            AGENT_PACKAGE_REF_KEY: package_ref,
        }
        node_data["agent_binding"] = portable_binding
        node_data[AGENT_NODE_JOB_DSL_KEY] = binding.node_job.model_dump(mode="json")
        apply_workflow_agent_session_policy_to_node_data(node_data=node_data, node_job=binding.node_job)

    return graph, packages
