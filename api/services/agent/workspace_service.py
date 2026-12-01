"""Allocate Agent backend resources and stage their Workspace ledger rows."""

from __future__ import annotations

from dify_agent.protocol import CreateExecutionBindingRequest
from sqlalchemy import select
from sqlalchemy.orm import Session

from clients.agent_backend.factory import create_workspace_client
from core.agent.workspace import (
    AgentWorkspaceBindingGenerationMismatchError,
    AgentWorkspaceError,
    AgentWorkspaceNotFoundError,
    WorkspaceOwnerScope,
)
from libs.uuid_utils import uuidv7
from models.agent import (
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
)
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository


class AgentWorkspaceService:
    """Allocate a participant and stage its Binding in the caller's transaction."""

    @staticmethod
    def create_binding(
        *,
        session: Session,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> AgentWorkspaceBinding:
        """Allocate one new participant in the caller-owned transaction.

        After backend creation returns successfully, any later Python, flush,
        or commit failure may leave an orphan. Dify API does not perform
        cross-system compensation; a future global reconciler is responsible
        for those orphans. Backend-local cleanup applies only when creation
        fails before the backend returns success.
        """

        home_snapshot_ref: str | None = None
        if base_home_snapshot_id is not None:
            home_snapshot = session.scalar(
                select(AgentHomeSnapshot).where(
                    AgentHomeSnapshot.id == base_home_snapshot_id,
                    AgentHomeSnapshot.tenant_id == scope.tenant_id,
                    AgentHomeSnapshot.agent_id == agent_id,
                    AgentHomeSnapshot.status == AgentWorkingResourceStatus.ACTIVE,
                )
            )
            if home_snapshot is None:
                raise AgentWorkspaceNotFoundError("base Home Snapshot is unavailable")
            home_snapshot_ref = home_snapshot.snapshot_ref
        workspace = AgentWorkspaceRepository(session=session).resolve_active_workspace(scope=scope)
        workspace_id = workspace.id if workspace is not None else str(uuidv7())
        binding_id = str(uuidv7())
        with create_workspace_client() as client:
            allocation = client.create_execution_binding_sync(
                CreateExecutionBindingRequest(
                    tenant_id=scope.tenant_id,
                    agent_id=agent_id,
                    binding_id=binding_id,
                    workspace_id=workspace_id,
                    existing_workspace_ref=workspace.backend_workspace_ref if workspace is not None else None,
                    home_snapshot_ref=home_snapshot_ref,
                )
            )
        if workspace is not None and allocation.workspace_ref != workspace.backend_workspace_ref:
            raise AgentWorkspaceError("backend changed the existing Workspace ref")
        if workspace is None:
            workspace = AgentWorkspace(
                id=workspace_id,
                tenant_id=scope.tenant_id,
                app_id=scope.app_id,
                owner_type=scope.owner_type,
                owner_id=scope.owner_id,
                owner_scope_key=scope.owner_scope_key,
                backend_workspace_ref=allocation.workspace_ref,
                status=AgentWorkingResourceStatus.ACTIVE,
                active_guard=1,
            )
            session.add(workspace)
        binding = AgentWorkspaceBinding(
            id=binding_id,
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
            backend_binding_ref=allocation.binding_ref,
            status=AgentWorkingResourceStatus.ACTIVE,
        )
        session.add(binding)
        return binding


__all__ = [
    "AgentWorkspaceBindingGenerationMismatchError",
    "AgentWorkspaceError",
    "AgentWorkspaceNotFoundError",
    "AgentWorkspaceService",
    "WorkspaceOwnerScope",
]
