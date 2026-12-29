"""Detached sources, commands, and store contracts for portable Workflow Agent packages."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from services.agent.dsl_entities import AgentPackageMetadata, AgentPackageWorkspaceSkill
from services.agent.package_store import AgentPackageExportSource, PackageSoulFacts
from services.entities.dsl_entities import DslImportWarning


@dataclass(frozen=True, slots=True)
class WorkflowAgentYamlPackageSource:
    """Agent metadata, the bound Soul, and its published Skills without file payload references."""

    metadata: AgentPackageMetadata
    soul: AgentSoulConfig
    workspace_skills: tuple[AgentPackageWorkspaceSkill, ...]


@dataclass(frozen=True, slots=True)
class WorkflowAgentNodeExportBinding:
    """One native Agent node's persisted binding and validated node job.

    The source key pairs the Agent ID with the exact config snapshot ID recorded
    by the workflow version, rather than the Agent's current active version.
    """

    node_id: str
    source_key: tuple[str, str]
    binding_type: str
    node_job: WorkflowNodeJobConfig


@dataclass(frozen=True, slots=True)
class WorkflowAgentPackageExportData:
    """A detached graph and its ordered native Agent package sources.

    The graph is an independent copy owned by the export operation. Bindings
    follow graph order; package sources are indexed by distinct Agent/snapshot
    pairs and contain only the metadata required by the requested format.
    """

    graph: dict[str, Any]
    bindings: tuple[WorkflowAgentNodeExportBinding, ...]
    packages: Mapping[tuple[str, str], WorkflowAgentYamlPackageSource | AgentPackageExportSource]


@dataclass(frozen=True, slots=True)
class PreparedWorkflowAgentNodeImport:
    """Validated, localized node package payload ready for transaction staging."""

    node_id: str
    metadata: AgentPackageMetadata
    soul: AgentSoulConfig
    workspace_skills: tuple[AgentPackageWorkspaceSkill, ...]
    node_job: WorkflowNodeJobConfig
    soul_warnings: tuple[DslImportWarning, ...]


@dataclass(frozen=True, slots=True)
class SavedWorkflowAgent:
    """An Agent step's saved settings, read before an in-place update writes over them."""

    soul: AgentSoulConfig
    node_job: WorkflowNodeJobConfig


@dataclass(frozen=True, slots=True)
class MaterializedWorkflowAgentNodeBinding:
    """Detached identifiers returned after staging one imported workflow-only Agent node."""

    node_id: str
    agent_id: str
    snapshot_id: str
    missing_workspace_skills: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowAgentPackageImportResult:
    """Rewritten workflow graph, ordered import warnings, and retired inline Agent IDs."""

    graph: dict[str, Any]
    warnings: list[DslImportWarning]
    retirement_candidates: set[str]


class WorkflowAgentPackageImportStore(Protocol):
    """Transaction-participant persistence contract for importing Workflow Agent packages."""

    def load_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Read existing tenant-owned Soul references inside the caller's transaction.

        Preconditions: ``tenant_id`` identifies the destination workspace.
        Postconditions: returns detached ``PackageSoulFacts`` without mutating rows.
        """
        ...

    def replace_draft_bindings(
        self, *, items: Sequence[PreparedWorkflowAgentNodeImport], in_place: bool
    ) -> tuple[list[MaterializedWorkflowAgentNodeBinding], set[str]]:
        """Replace the workflow draft's Agent bindings with the imported Agents.

        Preconditions: all items in ``items`` have already been schema-validated and
        localized in the destination workspace.
        Postconditions: deletes prior draft ``WorkflowAgentNodeBinding`` rows, stages each
        new workflow-only Agent, snapshot, revision, workspace skill binding, upload file
        locks/usage flags, and node binding in the caller's uncommitted transaction, and
        returns detached binding results in ``items`` order alongside retired inline Agent IDs.
        With ``in_place``, a step that already had an active private Agent keeps that Agent,
        its binding and its history; changed settings become the Agent's next version.
        """
        ...

    def persist_workflow_graph(self, *, graph: Mapping[str, Any]) -> None:
        """Serialize and flush the rewritten graph onto the caller's draft Workflow.

        Preconditions: ``graph`` contains concrete materialized inline Agent bindings.
        Postconditions: updates ``workflow.graph`` and flushes inside the caller's
        uncommitted transaction without committing.
        """
        ...
