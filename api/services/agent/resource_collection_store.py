"""Detached contracts for collecting retired Agent resources."""

from collections.abc import Iterable
from contextlib import AbstractContextManager
from typing import NamedTuple, Protocol


class AgentResourceCollectionError(RuntimeError):
    """Collection could not safely finalize a retired resource."""


class AgentDeletionInvariantError(AgentResourceCollectionError):
    """A stored Agent fails archived aggregate purge checks."""


class RetiredBindingReference(NamedTuple):
    """A retired binding and its parent ID when the parent is also retired."""

    backend_binding_ref: str
    retired_workspace_id: str | None


class RetiredWorkspaceReferences(NamedTuple):
    """A retired workspace and its ordered binding IDs and backend references."""

    backend_workspace_ref: str
    bindings: tuple[tuple[str, str], ...]


class AgentResourceCollectionStore(Protocol):
    """Read detached references and finalize collection in separate transactions."""

    def get_retired_binding_reference(self, *, tenant_id: str, binding_id: str) -> RetiredBindingReference | None:
        """Read an owned retired binding, or return None if it is unavailable."""
        ...

    def get_retired_workspace_references(
        self, *, tenant_id: str, workspace_id: str
    ) -> RetiredWorkspaceReferences | None:
        """Read an owned retired workspace and bindings, or return None if unavailable."""
        ...

    def get_retired_home_snapshot_ref(self, *, tenant_id: str, home_snapshot_id: str) -> str | None:
        """Read an owned retired snapshot's backend reference, or return None if unavailable."""
        ...

    def delete_retired_binding(self, *, tenant_id: str, binding_id: str, backend_binding_ref: str) -> None:
        """Remove the retired binding matching the backend reference that was destroyed."""
        ...

    def delete_retired_workspace(
        self, *, tenant_id: str, workspace_id: str, references: RetiredWorkspaceReferences
    ) -> None:
        """Remove matching retired rows atomically and raise if the workspace still has bindings."""
        ...

    def delete_retired_home_snapshot(self, *, tenant_id: str, home_snapshot_id: str, snapshot_ref: str) -> None:
        """Remove the retired snapshot matching the backend reference that was destroyed."""
        ...

    def purge_archived_agents(self, *, tenant_id: str, agent_ids: Iterable[str]) -> None:
        """Purge archived Agents without active resources and their owned rows in one transaction.

        Lock existing Agents in a consistent order to serialize duplicate purges.
        Skip missing IDs. Raise AgentDeletionInvariantError if a stored target
        is still active or has active Bindings or Home Snapshots.
        """
        ...


class DestroyAgentBinding(Protocol):
    def __call__(self, *, binding_ref: str, workspace_ref: str | None, destroy_workspace: bool) -> None:
        """Destroy a binding and its workspace when requested, propagating backend failures."""
        ...


class AgentResourceCleanupBackend(Protocol):
    def binding_destroyer(self) -> AbstractContextManager[DestroyAgentBinding]:
        """Open a backend client for one binding or one workspace's bindings."""
        ...

    def delete_home_snapshot(self, snapshot_ref: str) -> None:
        """Delete the referenced backend Home Snapshot, propagating failures for retry."""
        ...
