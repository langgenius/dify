"""Version visibility, listing, detail and restoration persistence."""

from dataclasses import asdict
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from repositories.agent.agent_version_queries import visible_version_operations
from repositories.agent.agent_version_repository import SQLAlchemyAgentVersionRepository
from services.agent.version_store import AgentVersionUnavailableError
from services.app.console_service import ConsoleResourceQuotaDisabledError
from services.entities.agent_entities import AgentSoulConfig
from tests.helpers.unit.agent_model_factories import agent_soul_with_model, make_test_agent, make_test_agent_snapshot


def test_roster_versions_and_detail(sqlite_session: Session) -> None:
    session = sqlite_session
    listed_version = AgentConfigSnapshot(
        id="version-4",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=4,
        config_snapshot=AgentSoulConfig(),
    )
    listed_version_created_at = datetime(2026, 1, 5, 3, 4, 5, tzinfo=UTC)
    listed_version.created_at = listed_version_created_at
    older_listed_version = AgentConfigSnapshot(
        id="version-2",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=2,
        config_snapshot='{"prompt":{}}',
    )
    older_listed_version.created_at = datetime(2026, 1, 4, 3, 4, 5, tzinfo=UTC)
    revision_created_at = datetime(2026, 1, 6, 3, 4, 5, tzinfo=UTC)
    revision = AgentConfigRevision(
        id="revision-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        previous_snapshot_id=None,
        current_snapshot_id="version-2",
        revision=1,
        operation=AgentConfigRevisionOperation.SAVE_NEW_VERSION,
        summary=None,
        version_note=None,
        created_by="account-1",
    )
    revision.created_at = revision_created_at
    listed_revision = AgentConfigRevision(
        tenant_id="tenant-1",
        agent_id="agent-1",
        previous_snapshot_id="version-2",
        current_snapshot_id="version-4",
        revision=2,
        operation=AgentConfigRevisionOperation.SAVE_NEW_VERSION,
        created_by="account-1",
    )
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Analyst",
        description="old",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    session.add_all([agent, listed_version, older_listed_version, revision, listed_revision])
    session.commit()
    versions_repo = SQLAlchemyAgentVersionRepository(session_factory=sessionmaker(bind=session.get_bind()))
    versions = [asdict(item) for item in versions_repo.list_versions(tenant_id="tenant-1", agent_id="agent-1")]
    detail = asdict(versions_repo.get_version(tenant_id="tenant-1", agent_id="agent-1", version_id="version-2"))

    assert versions[0]["id"] == "version-4"
    assert versions[0]["version"] == 2
    assert versions[0]["display_version"] == 2
    assert versions[0]["snapshot_version"] == 4
    assert versions[1]["id"] == "version-2"
    assert versions[1]["version"] == 1
    assert versions[1]["snapshot_version"] == 2
    assert versions[0]["created_at"] == int(listed_version_created_at.replace(tzinfo=None).timestamp())
    assert detail["version"] == 1
    assert detail["display_version"] == 1
    assert detail["snapshot_version"] == 2
    assert AgentSoulConfig.model_validate(detail["config_snapshot"]) == AgentSoulConfig()
    assert detail["created_at"] == int(older_listed_version.created_at.replace(tzinfo=None).timestamp())
    assert detail["revisions"][0]["created_at"] == int(revision_created_at.replace(tzinfo=None).timestamp())


def test_disabled_agent_keeps_version_history_but_cannot_restore(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        agent = make_test_agent()
        agent.status = AgentStatus.DISABLED
        tenant_id, agent_id = agent.tenant_id, agent.id
        version = make_test_agent_snapshot(tenant_id=tenant_id, agent_id=agent_id)
        version_id = version.id
        session.add_all([agent, version])
        session.add(
            AgentConfigRevision(
                tenant_id=tenant_id,
                agent_id=agent_id,
                current_snapshot_id=version_id,
                revision=1,
                operation=AgentConfigRevisionOperation.SAVE_NEW_VERSION,
            )
        )

    repository = SQLAlchemyAgentVersionRepository(session_factory=sqlite_session_factory)
    assert [item.id for item in repository.list_versions(tenant_id=tenant_id, agent_id=agent_id)] == [version_id]
    with pytest.raises(ConsoleResourceQuotaDisabledError):
        repository.restore_version(
            tenant_id=tenant_id, agent_id=agent_id, version_id=version_id, account_id="account-1"
        )
    with sqlite_session_factory() as session:
        assert session.scalar(select(AgentConfigDraft.id).where(AgentConfigDraft.agent_id == agent_id)) is None


def test_agent_app_visible_versions_exclude_draft_saves() -> None:
    agent_app = Agent(tenant_id="tenant-1", name="Agent", scope=AgentScope.ROSTER, source=AgentSource.AGENT_APP)
    roster_agent = Agent(tenant_id="tenant-1", name="Agent", scope=AgentScope.ROSTER, source=AgentSource.ROSTER)

    agent_app_operations = visible_version_operations(agent_app)
    roster_operations = visible_version_operations(roster_agent)

    assert agent_app_operations == {
        AgentConfigRevisionOperation.PUBLISH_DRAFT,
        AgentConfigRevisionOperation.SAVE_NEW_VERSION,
        AgentConfigRevisionOperation.SAVE_TO_ROSTER,
        AgentConfigRevisionOperation.RESTORE_VERSION,
    }
    assert AgentConfigRevisionOperation.SAVE_CURRENT_VERSION not in agent_app_operations
    assert AgentConfigRevisionOperation.CREATE_VERSION in roster_operations
    assert AgentConfigRevisionOperation.RESTORE_VERSION in roster_operations
    assert AgentConfigRevisionOperation.SAVE_CURRENT_VERSION not in roster_operations


def test_restore_roster_agent_version_switches_active_snapshot(sqlite_session: Session) -> None:
    session = sqlite_session
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Analyst",
        description="old",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-4",
        active_config_is_published=True,
    )
    version = AgentConfigSnapshot(
        id="version-2",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=2,
        home_snapshot_id="home-version-2",
        config_snapshot=agent_soul_with_model(),
    )
    revision = AgentConfigRevision(
        tenant_id="tenant-1",
        agent_id=agent.id,
        current_snapshot_id=version.id,
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
    )
    session.add_all([agent, version, revision])
    session.commit()

    versions_repo = SQLAlchemyAgentVersionRepository(session_factory=sessionmaker(bind=session.get_bind()))
    restored = asdict(
        versions_repo.restore_version(
            tenant_id="tenant-1",
            agent_id="agent-1",
            version_id="version-2",
            account_id="account-1",
        )
    )
    session.expire_all()

    assert restored == {
        "result": "success",
        "active_config_snapshot_id": "version-4",
        "draft_config_id": restored["draft_config_id"],
        "restored_version_id": "version-2",
    }
    assert agent.active_config_snapshot_id == "version-4"
    assert agent.active_config_is_published is False
    assert agent.updated_by == "account-1"
    draft = session.get(AgentConfigDraft, restored["draft_config_id"])
    assert draft is not None
    assert draft.tenant_id == "tenant-1"
    assert draft.agent_id == "agent-1"
    assert draft.draft_type == AgentConfigDraftType.DRAFT
    assert draft.base_snapshot_id == "version-2"
    assert draft.home_snapshot_id == "home-version-2"
    assert draft.config_snapshot_dict == agent_soul_with_model().model_dump(mode="json")
    assert draft.updated_by == "account-1"


def test_restore_roster_agent_version_rejects_invisible_versions(sqlite_session: Session) -> None:
    session = sqlite_session
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Analyst",
        description="old",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-4",
    )
    version = AgentConfigSnapshot(
        id="version-2",
        tenant_id="tenant-1",
        agent_id=agent.id,
        version=2,
        config_snapshot=agent_soul_with_model(),
    )
    session.add_all([agent, version])
    session.commit()

    versions_repo = SQLAlchemyAgentVersionRepository(session_factory=sessionmaker(bind=session.get_bind()))
    with pytest.raises(AgentVersionUnavailableError):
        versions_repo.restore_version(
            tenant_id="tenant-1",
            agent_id="agent-1",
            version_id="version-2",
            account_id="account-1",
        )

    assert agent.active_config_snapshot_id == "version-4"
    assert session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent.id)) is None
