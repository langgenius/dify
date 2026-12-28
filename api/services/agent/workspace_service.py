"""Allocate an Agent participant and stage its ledger through the workspace store."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from dify_agent.client import DifyAgentClientError
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse

from core.agent.workspace import AgentWorkspaceError, WorkspaceOwnerScope
from libs.uuid_utils import uuidv7
from models.agent import AgentConfigVersionKind
from services.agent.workspace_binding_store import (
    CreatedWorkspaceBinding,
    WorkspaceBindingStore,
    WorkspaceBindingTarget,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PreparedBinding:
    """A detached allocation plan. No store, session or ORM object may cross the transport boundary."""

    scope: WorkspaceOwnerScope
    agent_id: str
    base_home_snapshot_id: str | None
    agent_config_version_id: str
    agent_config_version_kind: AgentConfigVersionKind
    target: WorkspaceBindingTarget
    binding_id: str

    def request(self) -> CreateExecutionBindingRequest:
        """Build a fresh wire request from the owned target without opening a transaction."""
        return CreateExecutionBindingRequest(
            tenant_id=self.scope.tenant_id,
            agent_id=self.agent_id,
            binding_id=self.binding_id,
            workspace_id=self.target.workspace_id,
            existing_workspace_ref=self.target.existing_workspace_ref,
            home_snapshot_ref=self.target.home_snapshot_ref,
        )

    def revalidate(self, store: WorkspaceBindingStore) -> None:
        """Under the owner lock, reject changed Home or Workspace references before staging."""
        current = store.prepare_binding_target(
            scope=self.scope, agent_id=self.agent_id, base_home_snapshot_id=self.base_home_snapshot_id
        )
        # A new workspace gets a random candidate ID on each lookup. Only
        # compare IDs for a workspace that was already active at preparation.
        if (
            current.existing_workspace_ref != self.target.existing_workspace_ref
            or current.home_snapshot_ref != self.target.home_snapshot_ref
            or (current.existing_workspace_ref is not None and current.workspace_id != self.target.workspace_id)
        ):
            raise AgentWorkspaceError("Workspace target changed during allocation")

    def stage(
        self, store: WorkspaceBindingStore, allocation: CreateExecutionBindingResponse
    ) -> CreatedWorkspaceBinding:
        """Stage an owned allocation without committing, rejecting changes to an existing Workspace."""
        existing = self.target.existing_workspace_ref
        if existing is not None and allocation.workspace_ref != existing:
            raise AgentWorkspaceError("backend changed the existing Workspace ref")
        binding = CreatedWorkspaceBinding(
            id=self.binding_id, workspace_id=self.target.workspace_id, backend_binding_ref=allocation.binding_ref
        )
        store.stage_binding(
            scope=self.scope,
            agent_id=self.agent_id,
            base_home_snapshot_id=self.base_home_snapshot_id,
            agent_config_version_id=self.agent_config_version_id,
            agent_config_version_kind=self.agent_config_version_kind,
            binding=binding,
            new_workspace_ref=allocation.workspace_ref if existing is None else None,
        )
        return binding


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
        plan = AgentWorkspaceService.prepare_binding(
            store=store,
            scope=scope,
            agent_id=agent_id,
            base_home_snapshot_id=base_home_snapshot_id,
            agent_config_version_id=agent_config_version_id,
            agent_config_version_kind=agent_config_version_kind,
        )
        try:
            allocation = allocate(plan.request())
        except DifyAgentClientError as exc:
            logger.warning(
                "Agent workspace allocation failed: tenant_id=%s agent_id=%s", scope.tenant_id, agent_id, exc_info=True
            )
            raise AgentWorkspaceError("Agent workspace allocation failed.") from exc
        return plan.stage(store, allocation)

    @staticmethod
    def prepare_binding(
        *,
        store: WorkspaceBindingStore,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
    ) -> PreparedBinding:
        """Read a validated target and reserve local identifiers without allocating or writing anything."""
        target = store.prepare_binding_target(
            scope=scope, agent_id=agent_id, base_home_snapshot_id=base_home_snapshot_id
        )
        return PreparedBinding(
            scope,
            agent_id,
            base_home_snapshot_id,
            agent_config_version_id,
            agent_config_version_kind,
            target,
            str(uuidv7()),
        )
