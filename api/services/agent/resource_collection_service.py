"""Destroy retired Agent resources and finalize their ledger entries."""

import logging
from collections.abc import Iterable

from services.agent.resource_collection_store import (
    AgentBuildCollectionIntent,
    AgentResourceCleanupBackend,
    AgentResourceCollectionError,
    AgentResourceCollectionStore,
)

logger = logging.getLogger(__name__)


class AgentResourceCollectionService:
    """Collect retired Agent resources and purge archived Agents.

    Destroy retired Workspaces, Bindings, and Home Snapshots outside database
    sessions. Purge archived Agents after all requested resource cleanup succeeds.
    """

    def __init__(self, *, store: AgentResourceCollectionStore, backend: AgentResourceCleanupBackend) -> None:
        """Use the detached collection store and the Agent backend cleanup client."""
        self._store = store
        self._backend = backend

    def collect_batch(
        self,
        *,
        tenant_id: str,
        binding_ids: Iterable[str],
        workspace_ids: Iterable[str],
        home_snapshot_ids: Iterable[str],
        purge_agent_ids: Iterable[str],
    ) -> None:
        """Attempt workspace, binding and Home cleanup in order, then purge archived Agents.

        Raise AgentResourceCollectionError after attempting all explicit
        resources if any cleanup failed, leaving the Agents for retry.
        Missing resources are safe to replay.
        """
        collectors = (
            (workspace_ids, "workspace_id", self.collect_retired_workspace),
            (binding_ids, "binding_id", self.collect_retired_binding),
            (
                home_snapshot_ids,
                "home_snapshot_id",
                self.collect_retired_home_snapshot,
            ),
        )
        failures: list[str] = []
        first_error: Exception | None = None
        for resource_ids, argument_name, collector in collectors:
            for resource_id in resource_ids:
                try:
                    collector(tenant_id=tenant_id, **{argument_name: resource_id})
                except Exception as exc:
                    resource_type = argument_name.removesuffix("_id")
                    failures.append(f"{resource_type}:{resource_id}")
                    if first_error is None:
                        first_error = exc
                    logger.exception(
                        "Failed to collect retired Agent resource",
                        extra={
                            "tenant_id": tenant_id,
                            "resource_type": resource_type,
                            "resource_id": resource_id,
                        },
                    )
        if failures:
            raise AgentResourceCollectionError(
                f"Failed to collect {len(failures)} retired Agent resource(s): {', '.join(failures)}"
            ) from first_error
        self._store.purge_archived_agents(tenant_id=tenant_id, agent_ids=purge_agent_ids)

    def collect_retired_binding(self, *, tenant_id: str, binding_id: str) -> None:
        """Collect an owned retired binding, or its whole workspace if also retired.

        Unavailable bindings are skipped. The ledger is removed only after the
        backend succeeds and the stored reference still matches. A Build intent
        is settled at the generation captured before backend I/O, or when the
        binding is already gone; failures keep it for a later retry.
        """
        binding = self._store.get_retired_binding_reference(tenant_id=tenant_id, binding_id=binding_id)
        if binding is None:
            self._store.settle_build_collection_attempt(tenant_id=tenant_id, binding_id=binding_id)
            return
        if binding.retired_workspace_id is not None:
            if not self.collect_retired_workspace(tenant_id=tenant_id, workspace_id=binding.retired_workspace_id):
                self._store.settle_build_collection_attempt(tenant_id=tenant_id, binding_id=binding_id)
            return
        expected_attempt = self._store.get_build_collection_attempt(tenant_id=tenant_id, binding_id=binding_id)
        with self._backend.binding_destroyer() as destroy_binding:
            destroy_binding(binding_ref=binding.backend_binding_ref, workspace_ref=None, destroy_workspace=False)
        self._store.delete_retired_binding(
            tenant_id=tenant_id,
            binding_id=binding_id,
            backend_binding_ref=binding.backend_binding_ref,
            expected_attempt=expected_attempt,
        )

    def collect_retired_workspace(self, *, tenant_id: str, workspace_id: str) -> bool:
        """Collect an owned retired workspace through its earliest retired binding.

        An unavailable workspace is skipped. Attempt every retired binding
        before propagating failures. Finalize the ledger after all deletes succeed.
        Return whether the workspace was still retired when it was read.
        """
        references = self._store.get_retired_workspace_references(tenant_id=tenant_id, workspace_id=workspace_id)
        if references is None:
            return False
        if not references.bindings:
            raise AgentResourceCollectionError(
                f"RETIRED Workspace has no RETIRED Binding: tenant_id={tenant_id}, workspace_id={workspace_id}"
            )

        expected_attempts = self._store.get_build_collection_attempts(
            tenant_id=tenant_id,
            binding_ids=[binding_id for binding_id, _backend_binding_ref in references.bindings],
        )

        failures: list[str] = []
        first_error: Exception | None = None
        with self._backend.binding_destroyer() as destroy_binding:
            for index, (binding_id, backend_binding_ref) in enumerate(references.bindings):
                destroy_workspace = index == 0
                try:
                    destroy_binding(
                        binding_ref=backend_binding_ref,
                        workspace_ref=references.backend_workspace_ref if destroy_workspace else None,
                        destroy_workspace=destroy_workspace,
                    )
                except Exception as exc:
                    failures.append(binding_id)
                    if first_error is None:
                        first_error = exc
                    logger.exception(
                        "Failed to destroy retired Agent Workspace Binding",
                        extra={
                            "tenant_id": tenant_id,
                            "workspace_id": workspace_id,
                            "binding_id": binding_id,
                            "destroy_workspace": destroy_workspace,
                        },
                    )
        if failures:
            if len(failures) == 1 and first_error is not None:
                raise first_error
            raise AgentResourceCollectionError(
                f"Failed to destroy {len(failures)} RETIRED Workspace Binding(s): {', '.join(failures)}"
            ) from first_error

        self._store.delete_retired_workspace(
            tenant_id=tenant_id, workspace_id=workspace_id, references=references, expected_attempts=expected_attempts
        )
        return True

    def collect_retired_home_snapshot(self, *, tenant_id: str, home_snapshot_id: str) -> None:
        """Collect an owned retired snapshot and leave its ledger for retry on backend failure."""
        snapshot_ref = self._store.get_retired_home_snapshot_ref(tenant_id=tenant_id, home_snapshot_id=home_snapshot_id)
        if snapshot_ref is None:
            return
        self._backend.delete_home_snapshot(snapshot_ref)
        self._store.delete_retired_home_snapshot(
            tenant_id=tenant_id, home_snapshot_id=home_snapshot_id, snapshot_ref=snapshot_ref
        )

    def pending_binding_ids(self, *, tenant_id: str, binding_ids: set[str]) -> set[str]:
        """Return the persisted Build subset without changing dispatch state."""
        return self._store.pending_binding_ids(tenant_id=tenant_id, binding_ids=binding_ids)

    def claim_next(
        self,
        *,
        tenant_id: str | None = None,
        binding_id: str | None = None,
        excluded_binding_ids: set[str] | None = None,
        retry_interval_seconds: float = 300.0,
        max_attempts: int = 100,
    ) -> AgentBuildCollectionIntent | None:
        """Commit at most one monotonic Build collection claim."""
        return self._store.claim_next(
            tenant_id=tenant_id,
            binding_id=binding_id,
            excluded_binding_ids=excluded_binding_ids,
            retry_interval_seconds=retry_interval_seconds,
            max_attempts=max_attempts,
        )

    def record_error(self, *, intent: AgentBuildCollectionIntent, error_type: str) -> None:
        """Record only an exception type on the matching Build claim generation."""
        self._store.record_error(intent=intent, error_type=error_type)

    def exhausted(self, *, max_attempts: int) -> list[AgentBuildCollectionIntent]:
        """Return up to 100 retained exhausted Build intents for operator review."""
        return self._store.exhausted(max_attempts=max_attempts)
