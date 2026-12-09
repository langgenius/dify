from typing import Any

from models.agent import Agent, AgentConfigRevisionOperation, AgentSource
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from repositories.agent.agent_runtime_app import (
    create_backing_agent_for_app,
    create_hidden_backing_app,
)


class AgentRosterService:
    """Compatibility for legacy callers that still own their SQLAlchemy session.

    The DSL import, App creation and Skill management paths stage backing Apps
    or Agents in the caller's transaction. Remove this facade when those callers
    migrate to the injected application services.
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
