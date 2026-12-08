from typing import Any

from sqlalchemy import select

from models.agent import Agent, AgentConfigRevisionOperation, AgentSource, AgentStatus
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_debug_conversations import (
    find_current_agent_preview_conversation,
    stage_agent_preview_rotation,
)
from repositories.agent.agent_runtime_app import (
    create_backing_agent_for_app,
    create_hidden_backing_app,
    ensure_workflow_agent_backing_app,
    get_or_create_agent_build_conversation,
)
from services.agent.errors import AgentNotFoundError
from tasks.collect_agent_resources_task import enqueue_agent_resource_collection


class AgentRosterService:
    """Compatibility for legacy callers that still own their SQLAlchemy session.

    The DSL import, App creation and Skill management paths stage backing Apps
    or Agents in the caller's transaction. The legacy console completion path
    also owns the Build/Preview conversation lifecycle. Remove this facade when
    those callers migrate to the injected application services.
    """

    def __init__(self, session: Any):
        self._session = session

    def create_backing_agent_for_app(
        self,
        *,
        tenant_id: str,
        account_id: str,
        app_id: str,
        name: str,
        description: str = "",
        role: str = "",
        icon_type: Any = None,
        icon: str | None = None,
        icon_background: str | None = None,
        source: AgentSource = AgentSource.AGENT_APP,
        initial_soul: AgentSoulConfig | None = None,
        revision_operation: AgentConfigRevisionOperation = AgentConfigRevisionOperation.CREATE_VERSION,
    ) -> Agent:
        """Stage a backing Agent and its initial configuration in the caller's transaction."""
        return create_backing_agent_for_app(
            self._session,
            tenant_id=tenant_id,
            account_id=account_id,
            app_id=app_id,
            name=name,
            description=description,
            role=role,
            icon_type=icon_type,
            icon=icon,
            icon_background=icon_background,
            source=source,
            initial_soul=initial_soul,
            revision_operation=revision_operation,
        )

    def create_hidden_backing_app_for_workflow_agent(
        self,
        *,
        tenant_id: str,
        account_id: str | None,
        name: str,
        description: str = "",
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> App:
        """Stage an internal backing App in the existing roster transaction."""
        return create_hidden_backing_app(
            self._session,
            tenant_id=tenant_id,
            account_id=account_id,
            name=name,
            description=description,
            icon_type=icon_type,
            icon=icon,
            icon_background=icon_background,
        )

    def get_or_create_build_conversation(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        commit: bool = True,
    ) -> str:
        """Resolve the active tenant Agent's Build conversation, committing if requested.

        Raise AgentNotFoundError when the Agent or its backing App id is unavailable.
        """
        conversation_id = get_or_create_agent_build_conversation(
            self._session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id
        )
        if conversation_id is None:
            raise AgentNotFoundError()
        if commit:
            self._session.commit()
        return conversation_id

    def get_current_preview_conversation(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
    ) -> str | None:
        """Return the editor's current Preview conversation without creating one."""

        return find_current_agent_preview_conversation(
            self._session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id
        )

    def rotate_preview_conversation(self, *, tenant_id: str, agent_id: str, account_id: str) -> str:
        """Rotate Preview and retire its exact Conversation-owned Binding.

        The mapping update and exact CONVERSATION Binding retirement commit in
        one transaction. Validation failures fail fast; collection is enqueued
        only after commit.
        """

        agent = self._session.scalar(
            select(Agent).where(
                Agent.tenant_id == tenant_id,
                Agent.id == agent_id,
                Agent.status == AgentStatus.ACTIVE,
            )
        )
        if agent is None:
            raise AgentNotFoundError()
        backing_app_id = ensure_workflow_agent_backing_app(
            self._session,
            agent=agent,
            account_id=agent.updated_by or agent.created_by,
        )
        if not backing_app_id:
            raise AgentNotFoundError()

        try:
            conversation_id, retired_binding_id = stage_agent_preview_rotation(
                self._session, tenant_id=tenant_id, agent_id=agent_id, app_id=backing_app_id, account_id=account_id
            )
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        if retired_binding_id is not None:
            enqueue_agent_resource_collection(
                tenant_id=tenant_id,
                binding_ids=(retired_binding_id,),
            )
        return conversation_id

    def get_app_backing_agent(self, *, tenant_id: str, app_id: str) -> Agent | None:
        """Return the roster Agent that backs the given Agent App, if any."""
        return get_app_backing_agent(self._session, tenant_id=tenant_id, app_id=app_id)
