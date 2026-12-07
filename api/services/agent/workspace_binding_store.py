"""Detached values and persistence operations for Agent Binding allocation."""

from typing import NamedTuple, Protocol

from core.agent.workspace import WorkspaceOwnerScope
from models.agent import AgentConfigVersionKind


class WorkspaceBindingTarget(NamedTuple):
    """The workspace identity and backend resources to restore or reuse.

    Missing workspace and Home refs select a new workspace and the backend's
    default Home, respectively.
    """

    workspace_id: str
    existing_workspace_ref: str | None
    home_snapshot_ref: str | None


class CreatedWorkspaceBinding(NamedTuple):
    """The identity of a newly allocated binding and its initially empty session."""

    id: str
    workspace_id: str
    backend_binding_ref: str
    session_snapshot: None = None


class WorkspaceBindingStore(Protocol):
    """Prepare and stage a binding in the same transaction as its owning pointer."""

    def prepare_binding_target(
        self, *, scope: WorkspaceOwnerScope, agent_id: str, base_home_snapshot_id: str | None
    ) -> WorkspaceBindingTarget:
        """Resolve the workspace and an owned Home Snapshot before backend allocation."""
        ...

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
        """Stage the binding and, when a new workspace ref is present, its workspace."""
        ...
