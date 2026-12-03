"""Allocate an Agent participant and stage its ledger through the workspace store."""

import logging
from collections.abc import Callable

from dify_agent.client import DifyAgentClientError
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse

from core.agent.workspace import AgentWorkspaceError, WorkspaceOwnerScope
from libs.uuid_utils import uuidv7
from models.agent import AgentConfigVersionKind
from services.agent.workspace_binding_store import CreatedWorkspaceBinding, WorkspaceBindingStore

logger = logging.getLogger(__name__)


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

        A missing or unavailable Home Snapshot or a backend failure leaves the
        ledger unstaged. A ``DifyAgentClientError`` from ``allocate`` is logged
        with server diagnostics and raised as ``AgentWorkspaceError`` with the
        public message ``Agent workspace allocation failed.``.

        The owner commits the staged rows and its pointer together. After
        backend allocation succeeds, a later flush or commit failure can still
        leave an orphan for future reconciliation.
        """
        target = store.prepare_binding_target(
            scope=scope, agent_id=agent_id, base_home_snapshot_id=base_home_snapshot_id
        )
        binding_id = str(uuidv7())
        try:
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
        except DifyAgentClientError as exc:
            logger.warning(
                "Agent workspace allocation failed: tenant_id=%s agent_id=%s", scope.tenant_id, agent_id, exc_info=True
            )
            raise AgentWorkspaceError("Agent workspace allocation failed.") from exc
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
