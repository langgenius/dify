"""Detached contracts for retiring and collecting Agent resources."""

from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import NamedTuple, Protocol


class AgentResourceCollectionError(RuntimeError):
    """Collection could not safely finalize a retired resource."""


class AgentDeletionInvariantError(AgentResourceCollectionError):
    """A stored Agent fails archived aggregate purge checks."""


@dataclass(frozen=True, slots=True)
class AgentBuildCollectionIntent:
    """Identify one immutable dispatch claim and its optional retained error."""

    tenant_id: str
    binding_id: str
    attempt_count: int
    last_error: str | None = None


class RetiredBindingReference(NamedTuple):
    """A retired binding and its parent ID when the parent is also retired."""

    backend_binding_ref: str
    retired_workspace_id: str | None


class RetiredWorkspaceReferences(NamedTuple):
    """A retired workspace and its ordered binding IDs and backend references."""

    backend_workspace_ref: str
    bindings: tuple[tuple[str, str], ...]


class WorkflowAgentRetirementPlan(NamedTuple):
    """Complete cleanup candidates after orphan retirement commits."""

    app_ids: tuple[str, ...]
    workspace_ids: tuple[str, ...]
    binding_ids: tuple[str, ...]
    home_snapshot_ids: tuple[str, ...]
    agent_ids: tuple[str, ...]


class WorkflowAgentRetirementStore(Protocol):
    """Retire unowned Workflow-only Agent aggregates atomically."""

    def retire_unowned_workflow_agents(
        self, *, tenant_id: str, agent_ids: tuple[str, ...], account_id: str | None
    ) -> WorkflowAgentRetirementPlan:
        """Archive orphan Agents and retire their resources before deleting hidden Apps.

        The caller invokes retirement after the Workflow owner transaction commits,
        with unique, nonempty candidate IDs. Only candidates in the given tenant
        with no exact persisted Workflow owner
        are eligible. A None account ID means retirement is not attributed to a user.
        Return detached cleanup IDs, including already-retired resources and
        archived Agents, only after the entire retirement transaction commits.
        Missing hidden App rows remain cleanup candidates on retry. On failure,
        roll back the transaction and never return a cleanup plan.
        """
        ...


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

    def get_build_collection_attempt(self, *, tenant_id: str, binding_id: str) -> int | None:
        """Read the Build cleanup claim generation before backend I/O, or None for legacy cleanup."""
        ...

    def get_build_collection_attempts(self, *, tenant_id: str, binding_ids: Iterable[str]) -> dict[str, int | None]:
        """Read Build cleanup claim generations for all requested bindings in one snapshot."""
        ...

    def settle_build_collection_attempt(self, *, tenant_id: str, binding_id: str) -> None:
        """Settle the current Build cleanup claim for an already-removed retired binding."""
        ...

    def pending_binding_ids(self, *, tenant_id: str, binding_ids: set[str]) -> set[str]:
        """Return the persisted Build subset without changing dispatch state."""
        ...

    def claim_next(
        self,
        *,
        tenant_id: str | None = None,
        binding_id: str | None = None,
        excluded_binding_ids: set[str] | None = None,
        retry_interval_seconds: float = 300.0,
        max_attempts: int = 100,
    ) -> AgentBuildCollectionIntent | None:
        """Commit at most one monotonic claim for the next eligible intent."""
        ...

    def record_error(self, *, intent: AgentBuildCollectionIntent, error_type: str) -> None:
        """Record only an exception type on the matching claim generation."""
        ...

    def exhausted(self, *, max_attempts: int) -> list[AgentBuildCollectionIntent]:
        """Return up to 100 retained exhausted intents for operator review."""
        ...

    def delete_retired_binding(
        self, *, tenant_id: str, binding_id: str, backend_binding_ref: str, expected_attempt: int | None
    ) -> None:
        """Remove the retired binding and settle its Build intent at the captured generation.

        The delete and the Build settlement commit in one transaction. An absent
        row is an idempotent success and still settles the observed generation.
        """
        ...

    def delete_retired_workspace(
        self,
        *,
        tenant_id: str,
        workspace_id: str,
        references: RetiredWorkspaceReferences,
        expected_attempts: dict[str, int | None],
    ) -> None:
        """Remove matching retired rows atomically and raise if the workspace still has bindings.

        Each Build intent settles at the generation captured before backend I/O,
        in the same transaction as the ledger deletes.
        """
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
