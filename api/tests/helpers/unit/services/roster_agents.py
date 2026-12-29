"""Standalone Agents for tests of use cases that only look them up."""

from collections.abc import Collection, Mapping
from datetime import datetime

from machinery.context import RequestContext
from services.agent.roster_directory import RosterAgentSummary


def make_roster_agent_summary(*, agent_id: str, app_id: str, name: str, published: bool = True) -> RosterAgentSummary:
    return RosterAgentSummary(
        agent_id=agent_id,
        app_id=app_id,
        name=name,
        description="",
        role="",
        published=published,
        draft_is_live=published,
        updated_at=datetime(2026, 1, 1),
        service_api_enabled=False,
    )


class RosterAgentsInMemory:
    """The workspace has ``agents``; the caller sees all of them but those whose app is in ``unseen``."""

    def __init__(self, agents: Collection[RosterAgentSummary], *, unseen: Collection[str] = ()) -> None:
        self._agents = agents
        self._unseen = unseen

    def usable(self, context: RequestContext, app_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        assert app_ids
        return {
            agent.app_id: agent
            for agent in self._agents
            if agent.app_id in app_ids and agent.app_id not in self._unseen
        }

    def visible(self, context: RequestContext, agent_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        assert agent_ids
        return {
            agent.agent_id: agent
            for agent in self._agents
            if agent.agent_id in agent_ids and agent.app_id not in self._unseen
        }

    def callable_ids(self, context: RequestContext, agent_ids: Collection[str]) -> Collection[str]:
        assert agent_ids
        return {agent.agent_id for agent in self._agents if agent.agent_id in agent_ids and agent.published}
