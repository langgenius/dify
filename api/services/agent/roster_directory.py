"""The standalone Agents a caller can see, from what is published and without the console's Build conversations."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from libs.pagination import PaginatedResult
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.invite_options import AgentListVisibility


@dataclass(frozen=True, slots=True)
class RosterAgentSummary:
    """``published`` says that a version exists which a run can use, also when the draft was edited since.

    ``draft_is_live`` says that this version has everything the draft has.
    """

    agent_id: str
    app_id: str
    name: str
    description: str
    role: str
    published: bool
    draft_is_live: bool
    updated_at: datetime
    service_api_enabled: bool


@dataclass(frozen=True, slots=True)
class RosterAgentQuery:
    page: int
    limit: int
    name: str | None = None
    published: bool | None = None
    app_ids: Collection[str] | None = None
    agent_ids: Collection[str] | None = None


class RosterAgentStore(Protocol):
    def list_roster_agents(
        self, context: RequestContext, query: RosterAgentQuery, *, accessible_agent_ids: set[str] | None
    ) -> PaginatedResult[RosterAgentSummary]:
        """The workspace's active standalone Agents, newest first, limited to the accessible ones and the caller's own.

        None limits nothing. A token for selected apps sees only those.
        """
        ...

    def find_roster_agent(self, *, tenant_id: str, app_id: str) -> RosterAgentSummary | None: ...

    def callable_agent_ids(self, *, tenant_id: str, agent_ids: Collection[str]) -> set[str]:
        """The Agents among ``agent_ids`` that a workflow of the workspace can run now, also those without an App."""
        ...


class RosterAgentDirectory:
    def __init__(self, *, store: RosterAgentStore, visibility: AgentListVisibility) -> None:
        self._store = store
        self._visibility = visibility

    def list_agents(self, context: RequestContext, query: RosterAgentQuery) -> PaginatedResult[RosterAgentSummary]:
        """The Agents the console's list shows this caller, whatever their API says. Writes nothing."""
        return self._store.list_roster_agents(
            context, query, accessible_agent_ids=self._visibility.visible_ids(context)
        )

    def usable(self, context: RequestContext, app_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        """The Agents ``list_agents`` shows this caller among ``app_ids``, by app id. Precondition: they are UUIDs."""
        listed = self.list_agents(context, RosterAgentQuery(page=1, limit=len(app_ids), app_ids=app_ids))
        return {agent.app_id: agent for agent in listed.items}

    def visible(self, context: RequestContext, agent_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        """The Agents ``list_agents`` shows this caller among ``agent_ids``, by Agent id."""
        listed = self.list_agents(context, RosterAgentQuery(page=1, limit=len(agent_ids), agent_ids=agent_ids))
        return {agent.agent_id: agent for agent in listed.items}

    def callable_ids(self, context: RequestContext, agent_ids: Collection[str]) -> Collection[str]:
        """Those of ``agent_ids`` a workflow step can run now, also ones this caller cannot see."""
        return self._store.callable_agent_ids(tenant_id=context.active_workspace_id, agent_ids=agent_ids)

    def get(self, context: RequestContext, app_id: str) -> RosterAgentSummary:
        """The standalone Agent behind an App of the workspace. Raises AgentAppNotFoundError."""
        agent = self._store.find_roster_agent(tenant_id=context.active_workspace_id, app_id=app_id)
        if agent is None:
            raise AgentAppNotFoundError
        return agent
