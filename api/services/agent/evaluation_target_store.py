"""Detached snapshots and store contracts for Agent V2 evaluation targets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from core.agent.workspace import WorkspaceOwnerScope
from models.agent import AgentConfigVersionKind
from models.agent_config_entities import AgentSoulConfig
from services.agent.workspace_binding_store import CreatedWorkspaceBinding, WorkspaceBindingStore


@dataclass(frozen=True, slots=True)
class AgentEvaluationTargetSnapshot:
    """Detached persisted snapshot metadata loaded before Agent Soul validation."""

    agent_id: str
    agent_name: str
    app_id: str
    config_snapshot_id: str
    home_snapshot_id: str | None
    config_snapshot: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class ResolvedAgentEvaluationTarget:
    """Validated immutable Agent evaluation target detached from SQLAlchemy sessions."""

    agent_id: str
    agent_name: str
    app_id: str
    config_snapshot_id: str
    home_snapshot_id: str | None
    agent_soul: AgentSoulConfig


class AgentEvaluationTargetStore(WorkspaceBindingStore, Protocol):
    """Read immutable evaluation target snapshots and participate in row-binding transactions."""

    def load_target_snapshot(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        snapshot_id: str | None = None,
    ) -> AgentEvaluationTargetSnapshot:
        """Load the published or pinned Agent snapshot and its runtime App inside the caller session.

        Preconditions: ``tenant_id`` and ``agent_id`` identify the target workspace and Agent.
        When ``snapshot_id`` is ``None``, the Agent must have a publish-visible active snapshot;
        when provided, the explicit pinned snapshot is resolved regardless of later publications.
        Postconditions: returns a detached ``AgentEvaluationTargetSnapshot`` without mutating
        database state; raises ``ValueError`` if the Agent, publication, snapshot, or runtime App
        is unavailable.
        """
        ...

    def get_checkpoint_binding(
        self,
        *,
        tenant_id: str,
        binding_id: str,
    ) -> CreatedWorkspaceBinding | None:
        """Look up a checkpointed evaluation row binding regardless of lifecycle status.

        Preconditions: ``tenant_id`` and ``binding_id`` come from a persisted evaluation run item.
        Postconditions: returns a detached ``CreatedWorkspaceBinding`` if present in ``tenant_id``,
        or ``None`` when absent. Does not mutate database state.
        """
        ...

    def find_matching_row_binding(
        self,
        *,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        binding_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> CreatedWorkspaceBinding | None:
        """Return an active owned binding if it matches ``agent_id`` and the target generation.

        Preconditions: ``scope`` identifies the evaluation run item workspace owner.
        Postconditions: returns a detached ``CreatedWorkspaceBinding`` when an active binding
        exists in ``scope`` for ``agent_id`` and passes generation validation, or ``None`` when
        no matching active binding exists; raises ``AgentWorkspaceBindingGenerationMismatchError``
        when an active binding for ``agent_id`` belongs to a different config or Home generation.
        """
        ...
