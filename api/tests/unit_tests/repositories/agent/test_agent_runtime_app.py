"""Agent runtime App resolution, creation and Build conversation persistence."""

import pytest
from psycopg2.errors import StringDataRightTruncation
from sqlalchemy import event, select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from models.agent import (
    Agent,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.enums import ConversationFromSource, ConversationStatus
from models.model import App, AppMode, Conversation
from repositories.agent.agent_debug_conversations import (
    find_current_agent_preview_conversation,
    stage_agent_preview_rotation,
)
from repositories.agent.agent_runtime_app import (
    create_backing_agent_for_app,
    create_workflow_only_agent,
    find_runtime_resolvable_agent,
    get_or_create_agent_build_conversation,
)
from services.entities.agent_entities import AgentSoulConfig
from services.errors.app import AgentAppMetadataTooLongError
from tests.helpers.unit.agent_model_factories import agent_soul_with_model, make_test_agent


def test_runtime_resolvable_agent_preserves_parent_app(sqlite_session: Session) -> None:
    """Resolve the inline Agent without materializing or replacing its runtime App."""
    agent = make_test_agent(scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW, app_id="parent-app-1")
    agent.backing_app_id = "backing-app-1"
    agent.workflow_id = "workflow-1"
    agent.workflow_node_id = "node-1"
    sqlite_session.add(agent)
    sqlite_session.commit()

    result = find_runtime_resolvable_agent(sqlite_session, tenant_id="tenant-1", agent_id=agent.id)

    assert result is agent
    assert result.app_id == "parent-app-1"
    assert result.backing_app_id == "backing-app-1"
    assert not sqlite_session.new
    assert not sqlite_session.dirty


def test_runtime_resolvable_agent_preserves_roster_app(sqlite_session: Session) -> None:
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="roster-app-1")
    sqlite_session.add(agent)
    sqlite_session.commit()

    result = find_runtime_resolvable_agent(sqlite_session, tenant_id="tenant-1", agent_id=agent.id)

    assert result is agent
    assert result.app_id == "roster-app-1"


def test_runtime_resolvable_agent_returns_none_for_missing_agent(sqlite_session: Session) -> None:
    assert find_runtime_resolvable_agent(sqlite_session, tenant_id="tenant-1", agent_id="agent-1") is None
    assert not sqlite_session.new
    assert not sqlite_session.dirty


def test_inline_agent_truncation_rolls_back_hidden_app(sqlite_session: Session) -> None:
    """A rejected inline Agent lets the caller roll back the entire creation."""

    def reject_role(_mapper: object, _connection: object, agent: Agent) -> None:
        """Reproduce the PostgreSQL driver failure during the inline insert."""
        raise DataError("insert", {"role": agent.role}, StringDataRightTruncation())

    event.listen(Agent, "before_insert", reject_role)
    try:
        with pytest.raises(AgentAppMetadataTooLongError, match="too long"), sqlite_session.begin():
            create_workflow_only_agent(
                sqlite_session,
                tenant_id="tenant-1",
                app_id="app-1",
                workflow_id="workflow-1",
                node_id="node-1",
                account_id="account-1",
                agent_soul=agent_soul_with_model(),
                role="a" * 65,
            )
    finally:
        event.remove(Agent, "before_insert", reject_role)
    assert sqlite_session.scalar(select(App.id)) is None
    assert sqlite_session.scalar(select(Agent.id)) is None


def test_inline_composer_creation_sets_published_model_state(sqlite_session: Session) -> None:
    agent_soul = agent_soul_with_model()
    workflow_agent, inline_snapshot = create_workflow_only_agent(
        sqlite_session,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="node-1",
        account_id="account-1",
        agent_soul=agent_soul,
    )

    assert workflow_agent.active_config_snapshot_id == inline_snapshot.id
    assert sqlite_session.get_one(AgentConfigSnapshot, inline_snapshot.id) is inline_snapshot
    assert inline_snapshot.tenant_id == workflow_agent.tenant_id
    assert inline_snapshot.agent_id == workflow_agent.id
    assert inline_snapshot.home_snapshot_id is None
    assert AgentSoulConfig.model_validate(inline_snapshot.config_snapshot_dict) == agent_soul
    assert workflow_agent.active_config_has_model is True
    assert workflow_agent.active_config_is_published is True
    assert workflow_agent.backing_app_id is not None
    hidden_app = sqlite_session.get_one(App, workflow_agent.backing_app_id)
    assert hidden_app.tenant_id == "tenant-1"
    assert hidden_app.name == "Workflow Agent node-1"
    assert hidden_app.mode == AppMode.AGENT


def test_agent_app_build_conversation_create_reuse_and_recreate(sqlite_session: Session) -> None:
    """Reuse a live Build mapping; replace a deleted conversation in the caller transaction."""
    session = sqlite_session
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        app_id="app-1",
        name="Analyst",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    session.add(agent)
    session.commit()
    created_id = get_or_create_agent_build_conversation(
        session,
        tenant_id="tenant-1",
        agent_id="agent-1",
        account_id="account-1",
    )
    assert created_id is not None
    session.commit()
    created_conversation = session.get(Conversation, created_id)
    created_mapping = session.scalar(
        select(AgentDebugConversation).where(
            AgentDebugConversation.agent_id == agent.id,
            AgentDebugConversation.account_id == "account-1",
            AgentDebugConversation.draft_type == AgentConfigDraftType.DEBUG_BUILD,
        )
    )
    assert created_conversation is not None
    assert created_mapping is not None
    assert created_id == created_mapping.conversation_id
    assert created_conversation.app_id == "app-1"
    assert created_conversation.from_account_id == "account-1"
    assert created_mapping.tenant_id == "tenant-1"
    assert created_mapping.agent_id == "agent-1"
    assert created_mapping.account_id == "account-1"
    assert created_mapping.draft_type == AgentConfigDraftType.DEBUG_BUILD

    reused_id = get_or_create_agent_build_conversation(
        session,
        tenant_id="tenant-1",
        agent_id="agent-1",
        account_id="account-1",
    )
    assert reused_id == created_id

    created_conversation.is_deleted = True
    session.commit()
    recreated_id = get_or_create_agent_build_conversation(
        session,
        tenant_id="tenant-1",
        agent_id="agent-1",
        account_id="account-1",
    )
    assert recreated_id is not None
    session.commit()
    assert recreated_id == created_mapping.conversation_id
    assert recreated_id != created_id
    assert session.get(Conversation, recreated_id) is not None


def test_agent_app_debug_conversations_are_isolated_by_draft_type(sqlite_session: Session) -> None:
    """Keep the Build and Preview mappings separate and read Preview only for its editor."""
    session = sqlite_session
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        app_id="app-1",
        name="Analyst",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    session.add(agent)
    session.commit()
    build_conversation_id = get_or_create_agent_build_conversation(
        session,
        tenant_id="tenant-1",
        agent_id="agent-1",
        account_id="account-1",
    )
    assert build_conversation_id is not None
    assert (
        find_current_agent_preview_conversation(
            session, tenant_id="tenant-1", agent_id="agent-1", account_id="account-1"
        )
        is None
    )
    preview_conversation_id, retired_binding_id = stage_agent_preview_rotation(
        session, tenant_id="tenant-1", agent_id="agent-1", app_id="app-1", account_id="account-1"
    )
    assert retired_binding_id is None
    session.commit()
    assert (
        find_current_agent_preview_conversation(
            session, tenant_id="tenant-1", agent_id="agent-1", account_id="account-1"
        )
        == preview_conversation_id
    )
    assert (
        find_current_agent_preview_conversation(
            session, tenant_id="other-tenant", agent_id="agent-1", account_id="account-1"
        )
        is None
    )
    assert (
        find_current_agent_preview_conversation(
            session, tenant_id="tenant-1", agent_id="agent-1", account_id="other-account"
        )
        is None
    )

    mappings = list(session.scalars(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent.id)))
    assert build_conversation_id != preview_conversation_id
    assert {mapping.draft_type for mapping in mappings} == {
        AgentConfigDraftType.DRAFT,
        AgentConfigDraftType.DEBUG_BUILD,
    }


@pytest.mark.parametrize(
    ("tenant_id", "agent_id", "status", "app_id"),
    [
        ("tenant-1", "missing", AgentStatus.ACTIVE, "app-1"),
        ("other-tenant", "agent-1", AgentStatus.ACTIVE, "app-1"),
        ("tenant-1", "agent-1", AgentStatus.ARCHIVED, "app-1"),
        ("tenant-1", "agent-1", AgentStatus.ACTIVE, None),
    ],
)
def test_build_conversation_rejects_unavailable_agent(
    sqlite_session: Session,
    tenant_id: str,
    agent_id: str,
    status: AgentStatus,
    app_id: str | None,
) -> None:
    """An unavailable Agent cannot stage a Build conversation or a mapping."""
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id=app_id)
    agent.status = status
    sqlite_session.add(agent)
    sqlite_session.commit()

    assert (
        get_or_create_agent_build_conversation(
            sqlite_session, tenant_id=tenant_id, agent_id=agent_id, account_id="account-1"
        )
        is None
    )
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None
    assert sqlite_session.scalar(select(Conversation.id)) is None


def test_build_conversation_creates_runtime_app_for_workflow_agent(sqlite_session: Session) -> None:
    """Stage an inline Agent's hidden App and Build mapping in the same caller transaction."""
    session = sqlite_session
    workflow_agent = Agent(
        id="agent-3",
        tenant_id="tenant-1",
        app_id=None,
        name="Workflow only",
        description="",
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        workflow_id="workflow-1",
        workflow_node_id="node-1",
    )

    session.add(workflow_agent)
    session.commit()

    conversation_id = get_or_create_agent_build_conversation(
        session, tenant_id="tenant-1", agent_id=workflow_agent.id, account_id="account-1"
    )
    assert conversation_id is not None
    session.commit()

    mapping = session.scalars(select(AgentDebugConversation)).one()
    assert mapping.draft_type == AgentConfigDraftType.DEBUG_BUILD
    assert mapping.conversation_id == conversation_id
    assert mapping.app_id == workflow_agent.backing_app_id


class TestAgentAppBackingAgent:
    """S1: an Agent App (mode=agent) is backed 1:1 by a roster Agent linked via
    ``Agent.app_id``. ``AppService.create_app`` builds the backing agent inside
    its own transaction, so the helper must add+flush without committing."""

    def test_create_backing_agent_for_app_links_app_and_seeds_default_soul(self, sqlite_session: Session) -> None:
        session = sqlite_session
        transaction = session.begin()
        agent = create_backing_agent_for_app(
            session,
            tenant_id="tenant-1",
            account_id="account-1",
            app_id="app-1",
            name="Iris",
            description="clarifier",
            role="research assistant",
        )

        # Agent is bound to the app and is a roster/agent_app entry.
        assert agent.app_id == "app-1"
        assert agent.scope == AgentScope.ROSTER
        assert agent.source == AgentSource.AGENT_APP
        assert agent.status == AgentStatus.ACTIVE
        assert agent.agent_kind == AgentKind.DIFY_AGENT
        assert agent.name == "Iris"
        assert agent.role == "research assistant"
        # A v1 snapshot + revision are seeded and wired as the active version.
        snapshots = list(session.scalars(select(AgentConfigSnapshot).where(AgentConfigSnapshot.agent_id == agent.id)))
        assert len(snapshots) == 1
        assert snapshots[0].version == 1
        assert snapshots[0].home_snapshot_id is None
        assert agent.active_config_snapshot_id == snapshots[0].id
        revisions = list(
            session.scalars(
                select(AgentConfigRevision).where(
                    AgentConfigRevision.agent_id == agent.id,
                    AgentConfigRevision.operation == AgentConfigRevisionOperation.CREATE_VERSION,
                )
            )
        )
        assert len(revisions) == 1
        conversations = list(session.scalars(select(Conversation).where(Conversation.app_id == "app-1")))
        assert len(conversations) == 1
        assert conversations[0].app_id == "app-1"
        assert conversations[0].mode == "agent"
        assert conversations[0].status == ConversationStatus.NORMAL
        assert conversations[0].from_source == ConversationFromSource.CONSOLE
        assert conversations[0].from_account_id == "account-1"
        debug_mappings = list(
            session.scalars(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent.id))
        )
        assert len(debug_mappings) == 1
        assert debug_mappings[0].tenant_id == "tenant-1"
        assert debug_mappings[0].agent_id == agent.id
        assert debug_mappings[0].app_id == "app-1"
        assert debug_mappings[0].account_id == "account-1"
        assert debug_mappings[0].conversation_id == conversations[0].id
        # Caller (AppService.create_app) owns the commit — helper must not commit.
        assert transaction.is_active
