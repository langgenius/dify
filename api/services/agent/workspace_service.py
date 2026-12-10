"""Allocate an Agent participant and stage its ledger through the workspace store."""

from collections.abc import Callable

from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse

from core.agent.workspace import AgentWorkspaceError, WorkspaceOwnerScope
from libs.uuid_utils import uuidv7
from models.agent import AgentConfigVersionKind
from services.agent.workspace_binding_store import CreatedWorkspaceBinding, WorkspaceBindingStore


class AgentWorkspaceService:
    """Coordinate backend allocation with the owner-supplied transaction participant."""

    @staticmethod
    def create_binding(
        *,
        store: WorkspaceBindingStore,
        allocate: Callable[[CreateExecutionBindingRequest], CreateExecutionBindingResponse],
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> CreatedWorkspaceBinding:
        """Allocate a participant in the transaction that will write its owner pointer.

        A missing Home Snapshot or a backend failure leaves the ledger unstaged.
        The owner commits the staged rows and its pointer together. A commit
        failure after successful backend allocation can still leave an orphan.
        """
        target = store.prepare_binding_target(
            scope=scope, agent_id=agent_id, base_home_snapshot_id=base_home_snapshot_id
        )
        binding_id = str(uuidv7())
        allocation = allocate(
            CreateExecutionBindingRequest(
                tenant_id=scope.tenant_id,
                agent_id=agent_id,
                binding_id=binding_id,
                workspace_id=target.workspace_id,
                existing_workspace_ref=target.existing_workspace_ref,
                home_snapshot_ref=target.home_snapshot_ref,
            )
        )
        if target.existing_workspace_ref is not None and allocation.workspace_ref != target.existing_workspace_ref:
            raise AgentWorkspaceError("backend changed the existing Workspace ref")

        binding = CreatedWorkspaceBinding(
            id=binding_id, workspace_id=target.workspace_id, backend_binding_ref=allocation.binding_ref
        )
        store.stage_binding(
            scope=scope,
            agent_id=agent_id,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
            binding=binding,
            new_workspace_ref=allocation.workspace_ref if target.existing_workspace_ref is None else None,
        )
        return binding
