"""SQLAlchemy transaction-participant persistence for Agent V2 evaluation targets."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from core.agent.workspace import WorkspaceOwnerScope
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentScope,
    AgentStatus,
    AgentWorkspaceBinding,
)
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository, validate_binding_generation
from services.agent.evaluation_target_store import AgentEvaluationTargetSnapshot
from services.agent.workspace_binding_store import CreatedWorkspaceBinding, WorkspaceBindingTarget


class AgentEvaluationTargetRepository:
    """Resolve immutable evaluation target snapshots and stage row bindings in a caller session."""

    def __init__(self, *, session: Session) -> None:
        """Bind queries and workspace staging to the caller-owned SQLAlchemy ``session``.

        Preconditions: ``session`` is an open SQLAlchemy session owned by the caller's transaction.
        Postconditions: no database I/O occurs during construction.
        """
        self._session = session
        self._workspaces = AgentWorkspaceRepository(session=session)

    def load_target_snapshot(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        snapshot_id: str | None = None,
    ) -> AgentEvaluationTargetSnapshot:
        """Load the active/pinned Agent snapshot and validate its runtime App availability.

        Preconditions: ``tenant_id`` and ``agent_id`` identify the workspace and roster Agent.
        Postconditions: performs read-only queries in ``self._session`` and returns a detached
        ``AgentEvaluationTargetSnapshot``; raises ``ValueError`` when the Agent is missing,
        unpublished (for unpinned reads), missing its pinned snapshot, or backed by an
        unavailable runtime App.
        """
        agent = self._session.scalar(
            select(Agent).where(
                Agent.id == agent_id,
                Agent.tenant_id == tenant_id,
                Agent.scope == AgentScope.ROSTER,
                Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                Agent.status == AgentStatus.ACTIVE,
                Agent.app_id.is_not(None),
            )
        )
        if agent is None or agent.app_id is None:
            raise ValueError("Agent evaluation target not found.")
        if snapshot_id is None and not agent_has_workflow_callable_active_snapshot(session=self._session, agent=agent):
            raise ValueError("The Agent evaluation target must have a published configuration.")

        # Admission pins the currently published snapshot. Worker retries pass
        # that explicit ID so later draft/publish changes cannot redirect a run.
        resolved_snapshot_id = snapshot_id or agent.active_config_snapshot_id
        if not resolved_snapshot_id:
            raise ValueError("The Agent evaluation target must have a published configuration.")
        snapshot = self._session.scalar(
            select(AgentConfigSnapshot).where(
                AgentConfigSnapshot.id == resolved_snapshot_id,
                AgentConfigSnapshot.tenant_id == tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
            )
        )
        if snapshot is None:
            raise ValueError(f"Pinned Agent configuration {resolved_snapshot_id} no longer exists.")

        app_id = agent.backing_app_id or agent.app_id
        app = self._session.scalar(
            select(App).where(
                App.id == app_id,
                App.tenant_id == tenant_id,
                App.mode == AppMode.AGENT,
                App.status == AppStatus.NORMAL,
            )
        )
        if app is None:
            raise ValueError("The Agent runtime app is unavailable.")

        return AgentEvaluationTargetSnapshot(
            agent_id=agent.id,
            agent_name=agent.name,
            app_id=app.id,
            config_snapshot_id=snapshot.id,
            home_snapshot_id=snapshot.home_snapshot_id,
            config_snapshot=snapshot.config_snapshot_dict,
        )

    def get_checkpoint_binding(
        self,
        *,
        tenant_id: str,
        binding_id: str,
    ) -> CreatedWorkspaceBinding | None:
        """Read a checkpointed binding identity by ID within ``tenant_id``.

        Preconditions: ``tenant_id`` and ``binding_id`` identify the persisted row binding.
        Postconditions: returns a detached ``CreatedWorkspaceBinding`` or ``None`` without
        mutating database state.
        """
        binding = self._session.scalar(
            select(AgentWorkspaceBinding).where(
                AgentWorkspaceBinding.id == binding_id,
                AgentWorkspaceBinding.tenant_id == tenant_id,
            )
        )
        if binding is None:
            return None
        return CreatedWorkspaceBinding(
            id=binding.id,
            workspace_id=binding.workspace_id,
            backend_binding_ref=binding.backend_binding_ref,
        )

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
        """Load an active owned binding, validate its generation, and return its detached identity.

        Preconditions: ``scope`` identifies the evaluation run item workspace owner.
        Postconditions: returns a detached ``CreatedWorkspaceBinding`` when an active binding
        exists in ``scope`` for ``agent_id`` and matches the expected generation, or ``None``
        otherwise. Raises ``AgentWorkspaceBindingGenerationMismatchError`` on generation mismatch.
        """
        binding = self._workspaces.get_active_binding(
            tenant_id=scope.tenant_id,
            binding_id=binding_id,
            expected_owner_scope=scope,
        )
        if binding is None or binding.agent_id != agent_id:
            return None
        validate_binding_generation(
            binding,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
        )
        return CreatedWorkspaceBinding(
            id=binding.id,
            workspace_id=binding.workspace_id,
            backend_binding_ref=binding.backend_binding_ref,
        )

    def prepare_binding_target(
        self,
        *,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
    ) -> WorkspaceBindingTarget:
        """Delegate workspace and Home snapshot resolution to ``AgentWorkspaceRepository``.

        Preconditions: ``scope`` and ``agent_id`` identify the evaluation row owner and Agent.
        Postconditions: returns a detached ``WorkspaceBindingTarget`` without mutating rows.
        """
        return self._workspaces.prepare_binding_target(
            scope=scope,
            agent_id=agent_id,
            base_home_snapshot_id=base_home_snapshot_id,
        )

    def stage_binding(
        self,
        *,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
        binding: CreatedWorkspaceBinding,
        new_workspace_ref: str | None,
    ) -> None:
        """Stage the newly allocated binding and workspace in ``self._session``.

        Preconditions: ``binding`` was allocated for ``scope`` and ``agent_id``.
        Postconditions: stages ORM rows into the caller's uncommitted transaction.
        """
        self._workspaces.stage_binding(
            scope=scope,
            agent_id=agent_id,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
            binding=binding,
            new_workspace_ref=new_workspace_ref,
        )
