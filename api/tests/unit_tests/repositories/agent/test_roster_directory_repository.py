"""Which standalone Agents the directory shows, on a real store."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import App, AppMode
from repositories.agent.roster_directory_repository import RosterDirectoryRepository
from services.agent.roster_directory import RosterAgentDirectory, RosterAgentQuery

_TENANT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
_ACCOUNT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
_CONTEXT = RequestContext("request-1", None, _ACCOUNT, _TENANT)
_ALL = RosterAgentQuery(page=1, limit=20)


class _Roster:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions
        self.repository = RosterDirectoryRepository(session_factory=sessions)
        self._created = datetime(2026, 12, 1)

    def add(
        self,
        name: str,
        *,
        published: bool = False,
        draft_changed: bool = False,
        tenant_id: str = _TENANT,
        scope: AgentScope = AgentScope.ROSTER,
        status: AgentStatus = AgentStatus.ACTIVE,
        maintainer: str | None = None,
    ) -> Agent:
        """Add an Agent with its App, each one newer than the one before."""
        self._created += timedelta(days=1)
        app = App(tenant_id=tenant_id, name=name, mode=AppMode.AGENT, enable_site=False, enable_api=published)
        app.created_at = self._created
        app.maintainer = maintainer
        agent = Agent(
            tenant_id=tenant_id,
            name=name,
            role="Analyst",
            scope=scope,
            source=AgentSource.AGENT_APP,
            status=status,
            app_id=app.id,
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=tenant_id, agent_id=agent.id, version=1, config_snapshot=AgentSoulConfig()
        )
        agent.active_config_snapshot_id = snapshot.id
        agent.active_config_is_published = published and not draft_changed
        operation = (
            AgentConfigRevisionOperation.PUBLISH_DRAFT if published else AgentConfigRevisionOperation.CREATE_VERSION
        )
        revision = AgentConfigRevision(
            tenant_id=tenant_id,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            revision=1,
            operation=operation,
        )
        with self.sessions.begin() as session:
            session.add_all([app, agent, snapshot, revision])
        return agent

    def names(
        self,
        query: RosterAgentQuery = _ALL,
        *,
        context: RequestContext = _CONTEXT,
        accessible: set[str] | None = None,
    ) -> list[str]:
        page = self.repository.list_roster_agents(context, query, accessible_agent_ids=accessible)
        return [agent.name for agent in page.items]


@pytest.fixture
def roster(sqlite_session_factory: sessionmaker[Session]) -> _Roster:
    return _Roster(sqlite_session_factory)


def test_only_active_standalone_agents_of_the_workspace_are_listed_newest_first(roster: _Roster) -> None:
    roster.add("First")
    roster.add("Second", published=True)
    roster.add("Archived", status=AgentStatus.ARCHIVED)
    roster.add("Inside a workflow", scope=AgentScope.WORKFLOW_ONLY)
    roster.add("Elsewhere", tenant_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc")

    assert roster.names() == ["Second", "First"]


def test_an_agent_stays_published_when_its_draft_is_edited(roster: _Roster) -> None:
    roster.add("New")
    edited = roster.add("Edited", published=True, draft_changed=True)

    assert roster.names(RosterAgentQuery(page=1, limit=20, published=True)) == ["Edited"]
    assert roster.names(RosterAgentQuery(page=1, limit=20, published=False)) == ["New"]
    assert edited.app_id is not None
    found = roster.repository.find_roster_agent(tenant_id=_TENANT, app_id=edited.app_id)
    assert found is not None
    assert (found.agent_id, found.role, found.published, found.service_api_enabled) == (
        edited.id,
        "Analyst",
        True,
        True,
    )


@pytest.mark.parametrize(
    ("published", "draft_changed", "live"), [(True, False, True), (True, True, False), (False, False, False)]
)
def test_the_draft_is_live_until_it_is_edited(
    roster: _Roster, published: bool, draft_changed: bool, live: bool
) -> None:
    agent = roster.add("Desk", published=published, draft_changed=draft_changed)

    assert agent.app_id is not None
    found = roster.repository.find_roster_agent(tenant_id=_TENANT, app_id=agent.app_id)
    assert found is not None
    assert found.draft_is_live is live


def test_a_name_is_matched_as_plain_text(roster: _Roster) -> None:
    roster.add("Market watch")
    roster.add("100% sure")

    assert roster.names(RosterAgentQuery(page=1, limit=20, name="MARKET")) == ["Market watch"]
    assert roster.names(RosterAgentQuery(page=1, limit=20, name="%")) == ["100% sure"]


def test_a_limited_caller_sees_the_agents_shared_with_them_and_their_own(roster: _Roster) -> None:
    shared = roster.add("Shared")
    roster.add("Mine", maintainer=_ACCOUNT)
    roster.add("Hidden")

    assert roster.names(accessible={shared.id}) == ["Mine", "Shared"]
    assert roster.names(accessible=set()) == ["Mine"]


def test_a_token_for_selected_apps_sees_only_those(roster: _Roster) -> None:
    chosen = roster.add("Chosen")
    roster.add("Other")
    assert chosen.app_id is not None

    assert roster.names(context=_CONTEXT._replace(personal_app_ids=frozenset({chosen.app_id}))) == ["Chosen"]
    assert roster.names(context=_CONTEXT._replace(personal_app_ids=frozenset())) == []


def test_pages_count_every_match(roster: _Roster) -> None:
    for name in ("One", "Two", "Three"):
        roster.add(name)

    page = roster.repository.list_roster_agents(_CONTEXT, RosterAgentQuery(page=2, limit=2), accessible_agent_ids=None)

    assert ([agent.name for agent in page.items], page.total) == (["One"], 3)


def test_an_app_of_another_workspace_is_not_found(roster: _Roster) -> None:
    agent = roster.add("Elsewhere", tenant_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc")
    assert agent.app_id is not None

    assert roster.repository.find_roster_agent(tenant_id=_TENANT, app_id=agent.app_id) is None


class _Visibility:
    def __init__(self, visible: set[str] | None) -> None:
        self._visible = visible

    def visible_ids(self, context: RequestContext) -> set[str] | None:
        assert context == _CONTEXT
        return self._visible


def test_a_caller_finds_only_agents_they_see_but_a_step_may_run_any_published_one(roster: _Roster) -> None:
    mine, hidden, draft = roster.add("Mine", published=True), roster.add("Hidden", published=True), roster.add("Draft")
    elsewhere = roster.add("Elsewhere", published=True, tenant_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc")
    agents = [mine, hidden, draft, elsewhere]
    app_ids = [agent.app_id for agent in agents if agent.app_id is not None]
    agent_ids = [agent.id for agent in agents]
    directory = RosterAgentDirectory(store=roster.repository, visibility=_Visibility({mine.id}))

    assert {app_id: agent.name for app_id, agent in directory.usable(_CONTEXT, app_ids).items()} == {
        mine.app_id: "Mine"
    }
    assert {agent_id: agent.name for agent_id, agent in directory.visible(_CONTEXT, agent_ids).items()} == {
        mine.id: "Mine"
    }
    assert set(directory.callable_ids(_CONTEXT, agent_ids)) == {mine.id, hidden.id}


def test_a_direct_agent_without_an_app_can_run_in_a_step(roster: _Roster) -> None:
    agent = roster.add("Direct")
    with roster.sessions.begin() as session:
        stored = session.get_one(Agent, agent.id)
        stored.source, stored.app_id = AgentSource.ROSTER, None

    assert roster.repository.callable_agent_ids(tenant_id=_TENANT, agent_ids=[agent.id]) == {agent.id}
