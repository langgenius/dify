"""Destroy retired Agent resources and finalize their ledger entries."""

import logging
from collections.abc import Iterable

from core.db.session_factory import session_factory
from repositories.agent_build_collection_repository import AgentBuildCollectionRepository
from services.agent.resource_collection_store import (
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
        attempts = AgentBuildCollectionRepository(session_factory.get_session_maker())
        binding = self._store.get_retired_binding_reference(tenant_id=tenant_id, binding_id=binding_id)
        if binding is None:
            with session_factory.create_session() as session:
                expected_attempt = attempts.current_attempt(session=session, tenant_id=tenant_id, binding_id=binding_id)
                attempts.complete(
                    session=session, tenant_id=tenant_id, binding_id=binding_id, expected_attempt=expected_attempt
                )
                session.commit()
            return
        if binding.retired_workspace_id is not None:
            self.collect_retired_workspace(tenant_id=tenant_id, workspace_id=binding.retired_workspace_id)
            return
        with session_factory.create_session() as session:
            expected_attempt = attempts.current_attempt(session=session, tenant_id=tenant_id, binding_id=binding_id)
        with self._backend.binding_destroyer() as destroy_binding:
            destroy_binding(binding_ref=binding.backend_binding_ref, workspace_ref=None, destroy_workspace=False)
        self._store.delete_retired_binding(
            tenant_id=tenant_id,
            binding_id=binding_id,
            backend_binding_ref=binding.backend_binding_ref,
            expected_attempt=expected_attempt,
        )

    def collect_retired_workspace(self, *, tenant_id: str, workspace_id: str) -> None:
        """Collect an owned retired workspace through its earliest retired binding.

        An unavailable workspace is skipped. Attempt every retired binding
        before propagating failures. Finalize the ledger after all deletes succeed.
        """
        references = self._store.get_retired_workspace_references(tenant_id=tenant_id, workspace_id=workspace_id)
        if references is None:
            return
        if not references.bindings:
            raise AgentResourceCollectionError(
                f"RETIRED Workspace has no RETIRED Binding: tenant_id={tenant_id}, workspace_id={workspace_id}"
            )

        attempts = AgentBuildCollectionRepository(session_factory.get_session_maker())
        with session_factory.create_session() as session:
            expected_attempts = {
                binding_id: attempts.current_attempt(session=session, tenant_id=tenant_id, binding_id=binding_id)
                for binding_id, _backend_binding_ref in references.bindings
            }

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

    def collect_retired_home_snapshot(self, *, tenant_id: str, home_snapshot_id: str) -> None:
        """Collect an owned retired snapshot and leave its ledger for retry on backend failure."""
        snapshot_ref = self._store.get_retired_home_snapshot_ref(tenant_id=tenant_id, home_snapshot_id=home_snapshot_id)
        if snapshot_ref is None:
            return
        self._backend.delete_home_snapshot(snapshot_ref)
        self._store.delete_retired_home_snapshot(
            tenant_id=tenant_id, home_snapshot_id=home_snapshot_id, snapshot_ref=snapshot_ref
        )
