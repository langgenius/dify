"""Compose workflow Agent retirement for migrated and legacy Workflow callers.

This module is temporarily separate from agent.py because legacy App, Workflow,
and Snippet services import the compatibility entry point, while agent.py
imports those services (directly or transitively). Combining them now would
introduce circular imports.

TODO: once all legacy callers receive the retirement service through dependency
injection, remove the compatibility entry point, move the remaining wiring into
agent.py, and delete this module.
"""

from collections.abc import Iterable

from core.db.session_factory import get_session_maker
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from services.agent.resource_collection_store import WorkflowAgentRetirementStore
from services.agent.retirement_service import WorkflowAgentRetirementService
from tasks.collect_agent_resources_task import enqueue_agent_resource_collection
from tasks.remove_app_and_related_data_task import remove_app_and_related_data_task


def _publish_app_cleanup(*, tenant_id: str, app_id: str) -> None:
    """Enqueue cleanup after the hidden App has been retired; propagate publication failures."""
    remove_app_and_related_data_task.delay(tenant_id=tenant_id, app_id=app_id)


def build_workflow_agent_retirement_service(*, store: WorkflowAgentRetirementStore) -> WorkflowAgentRetirementService:
    """Wire the retirement transaction and publishers without starting either."""
    return WorkflowAgentRetirementService(
        store=store,
        publish_app_cleanup=_publish_app_cleanup,
        collect_resources=enqueue_agent_resource_collection,
    )


def retire_unowned_workflow_agents(*, tenant_id: str, agent_ids: Iterable[str], account_id: str | None) -> None:
    """Retire candidates after a legacy caller commits, without requiring Flask context.

    Empty inputs require no configured database.
    """
    candidates = tuple(agent_ids)
    if not any(candidates):
        return
    build_workflow_agent_retirement_service(
        store=AgentResourceCollectionRepository(session_factory=get_session_maker())
    ).retire_unowned(tenant_id=tenant_id, agent_ids=candidates, account_id=account_id)
