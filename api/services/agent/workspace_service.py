"""Own Workspace and AgentWorkspaceBinding product lifecycle.

Dify API keeps the lifecycle ledger, and the Agent backend allocates resources.
Retire methods stage changes in the caller's transaction. The resource collector
handles physical cleanup after commit.
"""

from __future__ import annotations

import logging

from dify_agent.client import DifyAgentClientError
from dify_agent.protocol import CreateExecutionBindingRequest
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from clients.agent_backend.factory import create_workspace_client
from core.agent.workspace import (
    AgentWorkspaceBindingGenerationMismatchError,
    AgentWorkspaceError,
    AgentWorkspaceNotFoundError,
    WorkspaceOwnerScope,
)
from core.db.session_factory import session_factory
from libs.uuid_utils import uuidv7
from models.agent import (
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from repositories.agent.agent_workspace_repository import (
    AgentWorkspaceRepository,
    validate_binding_generation,
    workflow_tool_workspace_owned_by_app,
)
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.file_reference_parser import added_trusted_upload_file_ids

logger = logging.getLogger(__name__)


class AgentWorkspaceService:
    """Allocate and manage working-environment resources.

    A Binding ID is the participant identity. Product callers persist that ID
    and use :meth:`get_active_binding`; Agent and Workspace attributes are not
    participant lookup keys.
    """

    @classmethod
    def resolve_active_workspace(cls, *, session: Session, scope: WorkspaceOwnerScope) -> AgentWorkspace | None:
        return session.scalar(
            select(AgentWorkspace).where(
                AgentWorkspace.tenant_id == scope.tenant_id,
                AgentWorkspace.app_id == scope.app_id,
                AgentWorkspace.owner_type == scope.owner_type,
                AgentWorkspace.owner_id == scope.owner_id,
                AgentWorkspace.owner_scope_key == scope.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
        )

    @classmethod
    def get_active_binding(
        cls,
        *,
        session: Session,
        tenant_id: str,
        binding_id: str,
        expected_owner_scope: WorkspaceOwnerScope,
    ) -> AgentWorkspaceBinding | None:
        return AgentWorkspaceRepository(session=session).get_active_binding(
            tenant_id=tenant_id, binding_id=binding_id, expected_owner_scope=expected_owner_scope
        )

    @classmethod
    def resolve_active_binding_for_scope(
        cls,
        *,
        session: Session,
        scope: WorkspaceOwnerScope,
        agent_id: str,
    ) -> AgentWorkspaceBinding | None:
        """Return the ACTIVE participant for a stable Workspace owner scope."""

        return session.scalar(
            select(AgentWorkspaceBinding)
            .join(
                AgentWorkspace,
                (AgentWorkspace.tenant_id == AgentWorkspaceBinding.tenant_id)
                & (AgentWorkspace.id == AgentWorkspaceBinding.workspace_id),
            )
            .where(
                AgentWorkspaceBinding.tenant_id == scope.tenant_id,
                AgentWorkspaceBinding.app_id == scope.app_id,
                AgentWorkspaceBinding.agent_id == agent_id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                AgentWorkspace.tenant_id == scope.tenant_id,
                AgentWorkspace.app_id == scope.app_id,
                AgentWorkspace.owner_type == scope.owner_type,
                AgentWorkspace.owner_id == scope.owner_id,
                AgentWorkspace.owner_scope_key == scope.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .order_by(AgentWorkspaceBinding.created_at.desc())
            .limit(1)
        )

    @classmethod
    def create_binding(
        cls,
        *,
        session: Session,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> AgentWorkspaceBinding:
        """Allocate one new participant in the caller-owned transaction.

        A client allocation failure raises AgentWorkspaceError with a public message
        before any Workspace or Binding rows are added. Diagnostics stay in server logs.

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
        workspace = cls.resolve_active_workspace(session=session, scope=scope)
        workspace_id = workspace.id if workspace is not None else str(uuidv7())
        binding_id = str(uuidv7())
        try:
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
        except DifyAgentClientError as exc:
            logger.warning(
                "Agent workspace allocation failed: tenant_id=%s agent_id=%s", scope.tenant_id, agent_id, exc_info=True
            )
            raise AgentWorkspaceError("Agent workspace allocation failed.") from exc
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

    @classmethod
    def save_binding_session_snapshot(
        cls,
        *,
        tenant_id: str,
        binding_id: str,
        session_snapshot: str,
    ) -> None:
        with session_factory.create_session() as session:
            binding = session.scalar(
                select(AgentWorkspaceBinding)
                .where(
                    AgentWorkspaceBinding.id == binding_id,
                    AgentWorkspaceBinding.tenant_id == tenant_id,
                    AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if binding is None:
                raise AgentWorkspaceNotFoundError("ACTIVE Binding is unavailable")
            added_file_ids = added_trusted_upload_file_ids(
                previous=binding.session_snapshot,
                current=session_snapshot,
            )
            if added_file_ids:
                lock_and_validate_owned_upload_files_in_session(
                    session,
                    tenant_id=tenant_id,
                    upload_file_ids=tuple(added_file_ids),
                )
            binding.session_snapshot = session_snapshot
            session.commit()

    @classmethod
    def retire_binding(cls, *, session: Session, tenant_id: str, binding_id: str) -> str | None:
        """Stage retirement of an active binding in the caller's transaction."""
        return AgentWorkspaceRepository(session=session).retire_binding(tenant_id=tenant_id, binding_id=binding_id)

    @classmethod
    def retire_workspace(cls, *, session: Session, tenant_id: str, workspace_id: str) -> str | None:
        return AgentWorkspaceRepository(session=session).retire_workspace(
            tenant_id=tenant_id, workspace_id=workspace_id
        )

    @classmethod
    def retire_all_for_app(cls, *, session: Session, tenant_id: str, app_id: str) -> list[str]:
        """Stage retirement of the active tenant workspaces owned by the App."""
        return AgentWorkspaceRepository(session=session).retire_all_for_app(tenant_id=tenant_id, app_id=app_id)

    @classmethod
    def retire_workflow_run(cls, *, session: Session, tenant_id: str, app_id: str, workflow_run_id: str) -> list[str]:
        """Retire run participants and include already-retired Workspaces for collection retries."""
        workspaces = session.scalars(
            select(AgentWorkspace).where(
                AgentWorkspace.tenant_id == tenant_id,
                or_(AgentWorkspace.app_id == app_id, workflow_tool_workspace_owned_by_app(tenant_id, app_id)),
                AgentWorkspace.owner_type == AgentWorkspaceOwnerType.WORKFLOW_RUN,
                AgentWorkspace.owner_id == workflow_run_id,
                AgentWorkspace.status.in_((AgentWorkingResourceStatus.ACTIVE, AgentWorkingResourceStatus.RETIRED)),
            )
        ).all()
        retired: list[str] = []
        for workspace in workspaces:
            if workspace.status == AgentWorkingResourceStatus.RETIRED:
                retired.append(workspace.id)
            elif workspace_id := cls.retire_workspace(session=session, tenant_id=tenant_id, workspace_id=workspace.id):
                retired.append(workspace_id)
        return retired

    @classmethod
    def retire_all_for_conversation(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        conversation_id: str,
    ) -> list[str]:
        """Retire all ACTIVE conversation-owned Workspaces for one Chatflow conversation."""
        return AgentWorkspaceRepository(session=session).retire_all_for_conversation(
            tenant_id=tenant_id, app_id=app_id, conversation_id=conversation_id
        )

    @staticmethod
    def validate_binding_generation(
        binding: AgentWorkspaceBinding,
        *,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> None:
        """Require an owner-checked binding to match the expected Agent config and Home generation."""
        validate_binding_generation(
            binding,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
        )


__all__ = [
    "AgentWorkspaceBindingGenerationMismatchError",
    "AgentWorkspaceError",
    "AgentWorkspaceNotFoundError",
    "AgentWorkspaceService",
    "WorkspaceOwnerScope",
]
