"""SQLAlchemy reads for Agent Knowledge authoring and execution admission."""

from collections.abc import Callable
from types import MappingProxyType

from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.account import TenantAccountJoin
from models.agent import Agent, AgentStatus, WorkflowAgentNodeBinding
from models.enums import AppStatus
from models.knowledge_fs import (
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceState,
)
from models.model import App, AppMode, EndUser
from repositories.agent.agent_app_composer_queries import read_composer_dataset_labels
from repositories.sqlalchemy_knowledge_fs_control_space_repository import resolve_local_roles
from services.agent.knowledge_store import AgentKnowledgeAuthoringFacts, AgentKnowledgeContextError


def _read_agent_knowledge_space_roles(
    session: Session, *, tenant_id: str, account_id: str, ids: list[str]
) -> dict[str, KnowledgeFSControlSpacePermissionRole | None]:
    """Read local roles for active spaces within the tenant, returning no ORM rows."""
    spaces = list(
        session.scalars(
            select(KnowledgeFSControlSpace).where(
                KnowledgeFSControlSpace.tenant_id == tenant_id,
                KnowledgeFSControlSpace.id.in_(ids),
                KnowledgeFSControlSpace.state == KnowledgeFSControlSpaceState.ACTIVE,
            )
        )
    )
    return resolve_local_roles(session, control_spaces=spaces, account_id=account_id)


class AgentKnowledgeRepository:
    """Resolve Knowledge authorization facts in bounded read transactions."""

    def __init__(self, *, session_factory: Callable[[], Session]) -> None:
        """Use the supplied session factory for every detached admission or authoring read."""
        self._session_factory = session_factory

    def require_execution_context(self, context: DifyExecutionContextLayerConfig) -> None:
        """Require the active tenant App, non-archived Agent, actor and applicable execution binding.

        Accept a complete context and raise AgentKnowledgeContextError on an
        unavailable or mismatched owner. No ORM rows or transactions escape.
        """
        with self._session_factory() as session:
            app = session.execute(
                select(App.mode).where(
                    App.id == context.app_id,
                    App.tenant_id == context.tenant_id,
                    App.status == AppStatus.NORMAL,
                )
            ).one_or_none()
            agent = session.execute(
                select(Agent.app_id, Agent.backing_app_id).where(
                    Agent.id == context.agent_id,
                    Agent.tenant_id == context.tenant_id,
                    Agent.status != AgentStatus.ARCHIVED,
                )
            ).one_or_none()
            if app is None or agent is None:
                raise AgentKnowledgeContextError("Agent application is unavailable.")
            if context.user_from == "account":
                if not _account_belongs_to_tenant(session, context.user_id, context.tenant_id):
                    raise AgentKnowledgeContextError("Workspace membership is unavailable.")
            elif (
                session.scalar(
                    select(EndUser.id).where(
                        EndUser.id == context.user_id,
                        EndUser.tenant_id == context.tenant_id,
                        EndUser.app_id == context.app_id,
                    )
                )
                is None
            ):
                raise AgentKnowledgeContextError("Application user is unavailable.")
            if context.agent_mode == "agent_app":
                (app_mode,) = app
                agent_app_id, backing_app_id = agent
                if app_mode != AppMode.AGENT or context.app_id not in {agent_app_id, backing_app_id}:
                    raise AgentKnowledgeContextError("Agent does not belong to this application.")
            elif context.agent_mode in {"workflow_run", "single_step"}:
                if (
                    not (context.workflow_id and context.node_id)
                    or session.scalar(
                        select(WorkflowAgentNodeBinding.id).where(
                            WorkflowAgentNodeBinding.tenant_id == context.tenant_id,
                            WorkflowAgentNodeBinding.app_id == context.app_id,
                            WorkflowAgentNodeBinding.workflow_id == context.workflow_id,
                            WorkflowAgentNodeBinding.node_id == context.node_id,
                            WorkflowAgentNodeBinding.agent_id == context.agent_id,
                            WorkflowAgentNodeBinding.current_snapshot_id == context.agent_config_version_id,
                        )
                    )
                    is None
                ):
                    raise AgentKnowledgeContextError("Workflow Agent binding changed.")
            else:
                raise AgentKnowledgeContextError("Unsupported Agent execution mode.")

    def read_authoring_facts(
        self,
        *,
        tenant_id: str,
        account_id: str,
        space_ids: list[str],
        dataset_ids: list[str],
    ) -> AgentKnowledgeAuthoringFacts:
        """Read the requested datasets first, then local roles if no dataset is missing.

        Retain request order for missing dataset IDs and omit unavailable spaces
        from the returned roles. Close the session before returning facts.
        """
        with self._session_factory() as session:
            datasets = read_composer_dataset_labels(session, tenant_id=tenant_id, dataset_ids=dataset_ids)
            missing_dataset_ids = tuple(dataset_id for dataset_id in dataset_ids if dataset_id not in datasets)
            roles = (
                _read_agent_knowledge_space_roles(session, tenant_id=tenant_id, account_id=account_id, ids=space_ids)
                if not missing_dataset_ids and space_ids
                else {}
            )
        return AgentKnowledgeAuthoringFacts(missing_dataset_ids=missing_dataset_ids, roles=MappingProxyType(roles))


def _account_belongs_to_tenant(session: Session, account_id: str | None, tenant_id: str) -> bool:
    """Return whether the supplied account has a membership in the specified tenant."""
    if not account_id:
        return False
    return (
        session.scalar(
            select(TenantAccountJoin.id)
            .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.account_id == account_id)
            .limit(1)
        )
        is not None
    )
