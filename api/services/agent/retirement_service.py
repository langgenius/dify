"""Workflow-only Agent retirement after product transactions commit."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Protocol

from services.agent.resource_collection_store import WorkflowAgentRetirementStore

logger = logging.getLogger(__name__)


class PublishHiddenAppCleanup(Protocol):
    def __call__(self, *, tenant_id: str, app_id: str) -> None:
        """Publish cleanup of an already retired hidden App, propagating publication failures."""
        ...


class PublishRetiredAgentResources(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        workspace_ids: tuple[str, ...],
        binding_ids: tuple[str, ...],
        home_snapshot_ids: tuple[str, ...],
        purge_agent_ids: tuple[str, ...],
    ) -> None:
        """Publish the committed resource collection plan; an empty plan is a no-op."""
        ...


class WorkflowAgentRetirementService:
    """Retire unowned workflow-only Agents and schedule their committed cleanup."""

    def __init__(
        self,
        *,
        store: WorkflowAgentRetirementStore,
        publish_app_cleanup: PublishHiddenAppCleanup,
        collect_resources: PublishRetiredAgentResources,
    ) -> None:
        """Use the supplied retirement transaction and post-commit publishers."""
        self._store = store
        self._publish_app_cleanup = publish_app_cleanup
        self._collect_resources = collect_resources

    def retire_unowned(
        self,
        *,
        tenant_id: str,
        agent_ids: Iterable[str],
        account_id: str | None,
    ) -> None:
        """Retire orphan Agents after the caller commits the owner changes.

        The supplied tenant scopes all candidates; None for account_id records
        retirement without an attributable account. The store atomically archives
        orphans, retires their resources and removes hidden Apps. Publish each
        hidden-App cleanup before resource collection, after the store commits
        and closes its session. Database and publication failures propagate.

        Archived Agents and already-retired resources remain cleanup candidates
        so failed publication can be retried with the complete payload.
        """
        candidates = tuple(sorted({agent_id for agent_id in agent_ids if agent_id}))
        if not candidates:
            return
        try:
            plan = self._store.retire_unowned_workflow_agents(
                tenant_id=tenant_id,
                agent_ids=candidates,
                account_id=account_id,
            )
        except Exception:
            logger.exception(
                "Failed to retire unowned Workflow Agents",
                extra={"tenant_id": tenant_id, "agent_ids": candidates},
            )
            raise

        for app_id in plan.app_ids:
            try:
                self._publish_app_cleanup(tenant_id=tenant_id, app_id=app_id)
            except Exception:
                logger.exception(
                    "Failed to enqueue hidden Agent App cleanup",
                    extra={"tenant_id": tenant_id, "app_id": app_id},
                )
                raise
        self._collect_resources(
            tenant_id=tenant_id,
            workspace_ids=plan.workspace_ids,
            binding_ids=plan.binding_ids,
            home_snapshot_ids=plan.home_snapshot_ids,
            purge_agent_ids=plan.agent_ids,
        )


__all__ = ["WorkflowAgentRetirementService"]
