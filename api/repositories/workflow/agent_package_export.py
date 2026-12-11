"""Project Workflow Agent package sources within the caller's export transaction."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidator
from models.agent import Agent, WorkflowAgentNodeBinding
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.workflow import Workflow
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_package_resources import read_agent_package_source
from repositories.agent.agent_skill_bindings import read_package_workspace_skills
from repositories.external_agents.workflow_bindings import project_external_bindings
from services.agent.dsl_entities import agent_package_metadata
from services.agent.package_store import AgentPackageExportSource
from services.workflow.agent_package_contracts import (
    WorkflowAgentNodeExportBinding,
    WorkflowAgentPackageExportData,
    WorkflowAgentYamlPackageSource,
)


def _read_package_source(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    snapshot_id: str,
    include_assets: bool,
) -> WorkflowAgentYamlPackageSource | AgentPackageExportSource:
    """Load the tenant-owned Agent and its exact bound snapshot, or raise ``ValueError``.

    Preconditions: ``session`` is an open caller-owned transaction and ``(agent_id, snapshot_id)``
    came from an admitted ``WorkflowAgentNodeBinding`` in ``tenant_id``.
    Postconditions: returns detached format-specific metadata without mutating rows or reading storage.
    """
    agent = session.scalar(select(Agent).where(Agent.tenant_id == tenant_id, Agent.id == agent_id).limit(1))
    if agent is None:
        raise ValueError("Agent package source Agent is unavailable.")
    snapshot = find_agent_snapshot(session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=snapshot_id)
    if snapshot is None:
        raise ValueError("Agent package source snapshot is unavailable.")
    soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
    if include_assets:
        return read_agent_package_source(session, agent=agent, soul=soul, snapshot_id=snapshot.id)
    return WorkflowAgentYamlPackageSource(
        metadata=agent_package_metadata(agent),
        soul=soul,
        workspace_skills=tuple(
            read_package_workspace_skills(
                session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                snapshot_id=snapshot.id,
                include_draft=False,
            )
        ),
    )


def read_workflow_agent_package_source(
    session: Session,
    *,
    workflow: Workflow,
    graph: Mapping[str, Any],
    include_assets: bool,
) -> WorkflowAgentPackageExportData:
    """Read the admitted Workflow version's complete native Agent export inputs.

    Preconditions: the caller owns ``session`` and ``graph`` belongs to the admitted
    ``workflow``.
    Postconditions: external bindings are projected into a separate graph copy; all
    native nodes resolve valid bindings with tenant-owned Agent snapshots and saved
    node jobs. Each distinct ``(agent_id, snapshot_id)`` source is loaded once, reading
    file metadata only when ``include_assets`` is ``True``. Missing sources raise
    ``ValueError`` without mutating persisted state or ``graph``, and no ORM rows or
    storage reads cross this boundary.
    """
    portable_graph = project_external_bindings(session=session, workflow=workflow, graph=graph, portable=True)
    agent_nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(portable_graph))
    if not agent_nodes:
        return WorkflowAgentPackageExportData(graph=portable_graph, bindings=(), packages={})

    bindings = session.scalars(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
            WorkflowAgentNodeBinding.app_id == workflow.app_id,
            WorkflowAgentNodeBinding.workflow_id == workflow.id,
            WorkflowAgentNodeBinding.workflow_version == workflow.version,
            WorkflowAgentNodeBinding.node_id.in_(list(agent_nodes)),
        )
    ).all()
    bindings_by_node = {binding.node_id: binding for binding in bindings}
    packages: dict[tuple[str, str], WorkflowAgentYamlPackageSource | AgentPackageExportSource] = {}
    exported_bindings: list[WorkflowAgentNodeExportBinding] = []
    for node_id in agent_nodes:
        binding = bindings_by_node.get(node_id)
        if binding is None or not binding.agent_id or not binding.current_snapshot_id:
            raise ValueError(f"Workflow Agent node {node_id} has no complete persisted binding.")
        source_key = (binding.agent_id, binding.current_snapshot_id)
        if source_key not in packages:
            packages[source_key] = _read_package_source(
                session,
                tenant_id=workflow.tenant_id,
                agent_id=binding.agent_id,
                snapshot_id=binding.current_snapshot_id,
                include_assets=include_assets,
            )
        exported_bindings.append(
            WorkflowAgentNodeExportBinding(
                node_id=node_id,
                source_key=source_key,
                binding_type=binding.binding_type.value,
                node_job=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
            )
        )
    return WorkflowAgentPackageExportData(
        graph=portable_graph,
        bindings=tuple(exported_bindings),
        packages=packages,
    )
