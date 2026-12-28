"""Draft publication matching in Agent App persistence."""

from sqlalchemy.orm import Session

from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
)
from repositories.agent.agent_drafts import agent_soul_matches_active_config
from services.entities.agent_entities import AgentSoulConfig


def test_agent_app_draft_match_does_not_mark_create_version_as_published(sqlite_session: Session) -> None:
    agent_soul = AgentSoulConfig()
    agent = Agent(
        name="Agent",
        scope=AgentScope.ROSTER,
        id="agent-1",
        tenant_id="tenant-1",
        source=AgentSource.AGENT_APP,
        active_config_snapshot_id="snapshot-1",
    )
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=agent_soul,
        home_snapshot_id="home-1",
    )
    session = sqlite_session
    session.add(snapshot)
    session.flush()

    assert (
        agent_soul_matches_active_config(
            session=session,
            tenant_id="tenant-1",
            agent=agent,
            agent_soul=agent_soul,
            home_snapshot_id="home-1",
        )
        is False
    )


def test_agent_app_draft_match_marks_publish_visible_revision_as_published(sqlite_session: Session) -> None:
    agent_soul = AgentSoulConfig()
    agent = Agent(
        name="Agent",
        scope=AgentScope.ROSTER,
        id="agent-1",
        tenant_id="tenant-1",
        source=AgentSource.AGENT_APP,
        active_config_snapshot_id="snapshot-1",
    )
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=agent_soul,
        home_snapshot_id="home-1",
    )
    session = sqlite_session
    session.add(
        AgentConfigRevision(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            current_snapshot_id=agent.active_config_snapshot_id,
            revision=1,
            operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
        )
    )
    session.commit()
    session.add(snapshot)
    session.flush()

    assert (
        agent_soul_matches_active_config(
            session=session,
            tenant_id="tenant-1",
            agent=agent,
            agent_soul=agent_soul,
            home_snapshot_id="home-1",
        )
        is True
    )
