from decimal import Decimal

import pytest
from sqlalchemy import Table, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.dml import Delete

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentHomeSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus, ConversationFromSource, ConversationStatus
from models.model import App, AppMode, Conversation, Message
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from services.agent.resource_collection_store import AgentDeletionInvariantError


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> AgentResourceCollectionRepository:
    """Use the same short-lived SQLite sessions as the resource collector."""
    return AgentResourceCollectionRepository(session_factory=sqlite_session_factory)


def _archived_agent(
    *,
    agent_id: str = "agent-1",
    tenant_id: str = "tenant-1",
    status: AgentStatus = AgentStatus.ARCHIVED,
) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id=tenant_id,
        name="Agent",
        description="",
        role="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=status,
    )


def test_purge_archived_agent_deletes_complete_aggregate_and_preserves_workflow_binding(
    repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    agent = _archived_agent()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    dangling_binding = WorkflowAgentNodeBinding(
        id="workflow-binding-1",
        tenant_id=agent.tenant_id,
        app_id="missing-app",
        workflow_id="missing-workflow",
        workflow_version="old-version",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config={},
    )
    rows = [
        agent,
        snapshot,
        AgentConfigDraft(
            id="draft-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            draft_owner_key="",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentConfigDraft(
            id="build-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            account_id="account-1",
            draft_owner_key="account-1",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentConfigRevision(
            id="revision-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            revision=1,
            operation=AgentConfigRevisionOperation.CREATE_VERSION,
        ),
        AgentDebugConversation(
            id="debug-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            app_id="app-1",
            account_id="account-1",
            draft_type=AgentConfigDraftType.DRAFT,
            conversation_id="conversation-1",
        ),
        AgentHomeSnapshot(
            id="home-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            snapshot_ref="home-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
        AgentWorkspaceBinding(
            id="binding-1",
            tenant_id=agent.tenant_id,
            app_id="app-1",
            workspace_id="workspace-1",
            agent_id=agent.id,
            agent_config_version_id=snapshot.id,
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="binding-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
    ]
    sibling = _archived_agent(agent_id="agent-2")
    other_tenant = _archived_agent(agent_id="agent-3", tenant_id="tenant-2")
    unrelated_app = App(
        id="unrelated-app",
        tenant_id=agent.tenant_id,
        name="Unrelated",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
    )
    conversation = Conversation(
        id="conversation-1",
        app_id=unrelated_app.id,
        mode=AppMode.AGENT_CHAT,
        name="Preserved conversation",
        _inputs={},
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="account-1",
    )
    preserved_rows = [
        sibling,
        other_tenant,
        AgentConfigDraft(
            id="sibling-draft",
            tenant_id=sibling.tenant_id,
            agent_id=sibling.id,
            draft_type=AgentConfigDraftType.DRAFT,
            draft_owner_key="",
            config_snapshot=AgentSoulConfig(),
        ),
        AgentHomeSnapshot(
            id="other-home",
            tenant_id=other_tenant.tenant_id,
            agent_id=other_tenant.id,
            snapshot_ref="other-home-ref",
            status=AgentWorkingResourceStatus.RETIRED,
        ),
        unrelated_app,
        AgentWorkspace(
            id="workspace-1",
            tenant_id=agent.tenant_id,
            app_id=unrelated_app.id,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=conversation.id,
            owner_scope_key="root",
            backend_workspace_ref="workspace-ref",
            status=AgentWorkingResourceStatus.ACTIVE,
            active_guard=1,
        ),
        conversation,
        Message(
            id="message-1",
            app_id=unrelated_app.id,
            conversation_id=conversation.id,
            _inputs={},
            query="hello",
            message={"role": "user", "content": "hello"},
            answer="world",
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id="account-1",
        ),
    ]
    sqlite_session.add_all([*rows, dangling_binding, *preserved_rows])
    sqlite_session.commit()

    repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id])

    with sqlite_session_factory() as observer_session:
        for row in rows:
            assert observer_session.get(type(row), row.id) is None
        preserved_binding = observer_session.get(WorkflowAgentNodeBinding, dangling_binding.id)
        assert preserved_binding is not None
        assert preserved_binding.agent_id == agent.id
        for row in preserved_rows:
            assert observer_session.get(type(row), row.id) is not None


def test_purge_bulk_deletes_aggregate_dependencies_before_agent(
    repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    agent = _archived_agent()
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        draft_owner_key="",
        config_snapshot=AgentSoulConfig(),
    )
    home_snapshot = AgentHomeSnapshot(
        id="home-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        snapshot_ref="home-ref",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    sibling = _archived_agent(agent_id="agent-2")
    sqlite_session.add_all([agent, draft, home_snapshot, sibling])
    sqlite_session.commit()

    deleted_tables: list[str] = []

    def record_bulk_delete(_connection: object, statement: object, *_args: object) -> None:
        if isinstance(statement, Delete):
            assert isinstance(statement.table, Table)
            deleted_tables.append(statement.table.name)

    event.listen(sqlite_engine, "before_execute", record_bulk_delete)
    try:
        repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id])
    finally:
        event.remove(sqlite_engine, "before_execute", record_bulk_delete)

    assert deleted_tables == [
        model.__tablename__
        for model in (
            AgentDebugConversation,
            AgentConfigRevision,
            AgentConfigDraft,
            AgentConfigSnapshot,
            AgentHomeSnapshot,
            AgentWorkspaceBinding,
            Agent,
        )
    ]
    with sqlite_session_factory() as observer_session:
        for row in (agent, draft, home_snapshot):
            assert observer_session.get(type(row), row.id) is None
        assert observer_session.get(Agent, sibling.id) is not None


@pytest.mark.parametrize(
    ("invariant", "expected_error"),
    [
        ("non_archived", "must be ARCHIVED"),
        ("active_binding", "still has ACTIVE Binding"),
        ("active_home", "still has ACTIVE Home Snapshot"),
    ],
)
def test_purge_rejects_invalid_aggregate_invariants(
    repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    invariant: str,
    expected_error: str,
) -> None:
    agent = _archived_agent(status=AgentStatus.ACTIVE if invariant == "non_archived" else AgentStatus.ARCHIVED)
    other_candidate = _archived_agent(agent_id="agent-2")
    related: AgentWorkspaceBinding | AgentHomeSnapshot | None = None
    if invariant == "active_binding":
        related = AgentWorkspaceBinding(
            id="binding-1",
            tenant_id=agent.tenant_id,
            app_id="app-1",
            workspace_id="workspace-1",
            agent_id=agent.id,
            agent_config_version_id="snapshot-1",
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="binding-ref",
            status=AgentWorkingResourceStatus.ACTIVE,
        )
    elif invariant == "active_home":
        related = AgentHomeSnapshot(
            id="home-1",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            snapshot_ref="home-ref",
            status=AgentWorkingResourceStatus.ACTIVE,
        )
    sqlite_session.add_all([agent, other_candidate])
    if related is not None:
        sqlite_session.add(related)
    sqlite_session.commit()

    with pytest.raises(AgentDeletionInvariantError, match=expected_error):
        repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent.id, other_candidate.id])

    sqlite_session.expire_all()
    assert sqlite_session.get(Agent, agent.id) is not None
    assert sqlite_session.get(Agent, other_candidate.id) is not None
    if related is not None:
        assert sqlite_session.get(type(related), related.id) is not None


def test_purge_is_idempotent_for_empty_missing_and_repeated_ids(
    repository: AgentResourceCollectionRepository, sqlite_session: Session
) -> None:
    agent = _archived_agent()
    sqlite_session.add(agent)
    sqlite_session.commit()

    agent_id = agent.id
    tenant_id = agent.tenant_id

    repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[])
    assert sqlite_session.get(Agent, agent_id) is not None

    repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=["missing-agent"])
    assert sqlite_session.get(Agent, agent_id) is not None

    repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id, agent_id])
    sqlite_session.expire_all()
    assert sqlite_session.get(Agent, agent_id) is None

    repository.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id])
    assert sqlite_session.get(Agent, agent_id) is None


@pytest.mark.parametrize("failure_stage", ["delete", "commit"])
def test_purge_failure_rolls_back_complete_aggregate(
    repository: AgentResourceCollectionRepository,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    failure_stage: str,
) -> None:
    agent = _archived_agent()
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        draft_owner_key="",
        config_snapshot=AgentSoulConfig(),
    )
    sqlite_session.add_all([agent, draft])
    sqlite_session.commit()
    agent_id = agent.id
    draft_id = draft.id

    def refuse_commit(session: Session) -> None:
        """Flush staged deletes then fail before the transaction commits."""
        session.flush()
        raise RuntimeError("purge commit failed")

    if failure_stage == "delete":
        sqlite_session.execute(
            text(
                "CREATE TRIGGER reject_agent_purge BEFORE DELETE ON agents "
                "BEGIN SELECT RAISE(ABORT, 'purge delete failed'); END"
            )
        )
        sqlite_session.commit()
        error = IntegrityError
    else:
        event.listen(sqlite_session_factory, "before_commit", refuse_commit, once=True)
        error = RuntimeError

    with pytest.raises(error, match=f"purge {failure_stage} failed"):
        repository.purge_archived_agents(tenant_id=agent.tenant_id, agent_ids=[agent_id])

    with sqlite_session_factory() as observer_session:
        assert observer_session.get(Agent, agent_id) is not None
        assert observer_session.get(AgentConfigDraft, draft_id) is not None
