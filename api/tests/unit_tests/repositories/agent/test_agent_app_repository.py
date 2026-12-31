"""Runtime App materialization must persist or roll back as one transaction."""

from collections.abc import Iterator
from enum import StrEnum
from uuid import uuid4

import pytest
from psycopg2.errors import StringDataRightTruncation
from sqlalchemy import Select, event, select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.model import App, AppMode, AppModelConfig, Tag
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_runtime_app import resolve_agent_runtime_app
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.dsl_entities import AgentPackageMetadata
from services.entities.agent_entities import AgentSoulConfig
from services.entities.app_entities import AppListParams, UpdateAppParams
from services.errors.app import AgentAppMetadataTooLongError
from services.evaluation_service import EvaluationService
from tests.helpers.unit.agent_model_factories import agent_soul_with_model, make_test_agent, make_test_agent_snapshot
from tests.helpers.unit.model_factories import make_app


class Resolver(StrEnum):
    REPOSITORY = "repository"
    CALLER_SESSION = "caller-session"


@pytest.mark.usefixtures("_inline_agent")
def test_tracing_owner_rejects_inline_without_materializing_app(sqlite_session_factory: sessionmaker[Session]) -> None:
    repository = AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    with pytest.raises(AgentAppNotFoundError):
        repository.resolve_roster_app_id(tenant_id="tenant-1", agent_id="inline-agent")
    with sqlite_session_factory() as session:
        assert session.scalar(select(App)) is None
        agent = session.get(Agent, "inline-agent")
        assert agent is not None
        assert agent.backing_app_id is None


@pytest.fixture
def _inline_agent(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(
            Agent(
                id="inline-agent",
                tenant_id="tenant-1",
                app_id="workflow-app",
                workflow_id="workflow-1",
                workflow_node_id="node-1",
                name="Inline Agent",
                description="Internal runtime",
                agent_kind=AgentKind.DIFY_AGENT,
                scope=AgentScope.WORKFLOW_ONLY,
                source=AgentSource.WORKFLOW,
                status=AgentStatus.ACTIVE,
                created_by="account-1",
                updated_by="account-1",
            )
        )


@pytest.fixture(params=[Resolver.REPOSITORY, Resolver.CALLER_SESSION])
def resolver(request: pytest.FixtureRequest) -> Resolver:
    return Resolver(request.param)


def resolve_runtime_app(factory: sessionmaker[Session], resolver: Resolver) -> str:
    if resolver == Resolver.REPOSITORY:
        return AgentAppRepository(
            session_factory=factory, stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup
        ).resolve_runtime_app_id(tenant_id="tenant-1", agent_id="inline-agent")
    with factory() as session:
        target = resolve_agent_runtime_app(session, tenant_id="tenant-1", agent_id="inline-agent")
        assert target is not None
        agent, app = target
        assert agent.backing_app_id == app.id
        return app.id


@pytest.mark.usefixtures("_inline_agent")
def test_runtime_app_creation_commits_all_records_and_reuses_them(
    sqlite_session_factory: sessionmaker[Session], resolver: Resolver
) -> None:
    app_id = resolve_runtime_app(sqlite_session_factory, resolver)
    assert resolve_runtime_app(sqlite_session_factory, resolver) == app_id

    with sqlite_session_factory() as session:
        [agent] = session.scalars(select(Agent)).all()
        [app] = session.scalars(select(App)).all()
        [config] = session.scalars(select(AppModelConfig)).all()
        assert agent.backing_app_id == app.id == config.app_id == app_id
        assert app.app_model_config_id == config.id
        assert app.tenant_id == agent.tenant_id == "tenant-1"
        assert app.created_by == app.updated_by == config.created_by == "account-1"
        assert app.name == "Inline Agent"
        assert not app.enable_api
        assert not app.enable_site
        assert agent.scope == AgentScope.WORKFLOW_ONLY


@pytest.fixture(params=["config-insert", "commit"])
def failed_materialization(
    request: pytest.FixtureRequest, sqlite_session_factory: sessionmaker[Session], _inline_agent: None
) -> Iterator[None]:
    def fail(*_args: object) -> None:
        raise RuntimeError("materialization failed")

    target, event_name = (
        (AppModelConfig, "before_insert")
        if request.param == "config-insert"
        else (sqlite_session_factory, "before_commit")
    )
    event.listen(target, event_name, fail)
    try:
        yield
    finally:
        event.remove(target, event_name, fail)


@pytest.mark.usefixtures("failed_materialization")
def test_runtime_app_creation_failure_rolls_back_all_records(
    sqlite_session_factory: sessionmaker[Session], resolver: Resolver
) -> None:
    with pytest.raises(RuntimeError, match="materialization failed"):
        resolve_runtime_app(sqlite_session_factory, resolver)

    with sqlite_session_factory() as session:
        agent = session.get(Agent, "inline-agent")
        assert agent is not None
        assert agent.backing_app_id is None
        assert session.scalar(select(App)) is None
        assert session.scalar(select(AppModelConfig)) is None


@pytest.mark.usefixtures("_inline_agent")
def test_existing_runtime_app_resolution_does_not_commit_the_callers_transaction(
    sqlite_session_factory: sessionmaker[Session], resolver: Resolver
) -> None:
    app_id = resolve_runtime_app(sqlite_session_factory, resolver)
    with sqlite_session_factory() as session:
        app = session.get(App, app_id)
        assert app is not None
        app.name = "Uncommitted change"
        resolved = resolve_agent_runtime_app(session, tenant_id="tenant-1", agent_id="inline-agent")
        assert resolved is not None
        assert resolved[1] is app
        session.rollback()

    with sqlite_session_factory() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert app.name == "Inline Agent"


def test_list_apps_does_not_create_build_conversation_for_empty_agent_id(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Historical empty Agent ids must not become owners of Build conversations."""
    valid_app_id, broken_app_id = str(uuid4()), str(uuid4())
    valid_agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Valid",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=valid_app_id,
        status=AgentStatus.ACTIVE,
    )
    empty_id_agent = Agent(
        id="",
        tenant_id="tenant-1",
        name="Broken",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=broken_app_id,
        status=AgentStatus.ACTIVE,
    )

    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(app_id=valid_app_id, mode=AppMode.AGENT),
                make_app(app_id=broken_app_id, mode=AppMode.AGENT),
                valid_agent,
                empty_id_agent,
            ]
        )

    repository = AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    context = RequestContext("test", None, "account-1", "tenant-1")
    result = repository.list_apps(context, AppListParams(mode="agent"), accessible_agent_ids=None)

    by_app_id = {item.app.id: item for item in result.data}
    assert by_app_id[valid_app_id].agent_id == "agent-1"
    assert by_app_id[valid_app_id].debug_conversation_id is not None
    assert by_app_id[broken_app_id].agent_id is None
    assert by_app_id[broken_app_id].debug_conversation_id is None


@pytest.fixture
def agent_app_repo(sqlite_session_factory: sessionmaker[Session]) -> AgentAppRepository:
    return AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )


def test_import_translates_truncation_on_agent_icon_update(
    agent_app_repo: AgentAppRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """A rejected package icon override rolls back the previously flushed Agent and App."""
    background = "x" * 65

    def reject_background(_mapper: object, _connection: object, agent: Agent) -> None:
        """Fail only the second identity write, after the initial snapshot has been staged."""
        if agent.icon_background == background:
            raise DataError("update", {"icon_background": background}, StringDataRightTruncation())

    event.listen(Agent, "before_update", reject_background)
    try:
        with pytest.raises(AgentAppMetadataTooLongError, match="too long"):
            agent_app_repo.persist_import(
                tenant_id="tenant-1",
                account_id="account-1",
                interface_language="en-US",
                metadata=AgentPackageMetadata(name="Agent", icon_type="emoji", icon="🤖", icon_background=background),
                app_metadata=AgentPackageMetadata(
                    name="Agent", icon_type="emoji", icon="🤖", icon_background="#ffffff"
                ),
                soul=AgentSoulConfig(),
                allow_premium_site_settings=False,
                site_data=None,
            )
    finally:
        event.remove(Agent, "before_update", reject_background)
    with sqlite_session_factory() as session:
        assert session.scalar(select(Agent.id)) is None
        assert session.scalar(select(App.id)) is None
        assert session.scalar(select(AgentConfigSnapshot.id)) is None


@pytest.fixture
def owner_reads(sqlite_session_factory: sessionmaker[Session]) -> Iterator[list[tuple[str, ...]]]:
    """Record Agent, App and tag reads without counting identity refreshes after a commit."""
    reads: list[tuple[str, ...]] = []

    def observe(state: ORMExecuteState) -> None:
        if state.is_select and not state.is_column_load and isinstance(state.statement, Select):
            columns = state.statement.column_descriptions
            owners = tuple(
                model.__name__ for model in (Agent, App, Tag) if any(column["entity"] is model for column in columns)
            )
            if owners:
                reads.append(owners)

    event.listen(sqlite_session_factory, "do_orm_execute", observe)
    try:
        yield reads
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", observe)


@pytest.mark.parametrize("operation", ["access", "enable", "detail", "references", "update", "config"])
def test_resolve_agent_and_app_once_per_operation(
    sqlite_session_factory: sessionmaker[Session],
    agent_app_repo: AgentAppRepository,
    owner_reads: list[tuple[str, ...]],
    operation: str,
) -> None:
    """The admitted Agent is the owner throughout the operation, including response projection."""
    with sqlite_session_factory.begin() as session:
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        agent.active_config_snapshot_id = "snapshot-1"
        session.add_all([make_app(mode=AppMode.AGENT), agent, make_test_agent_snapshot()])
    context = RequestContext("test", None, "account-1", "tenant-1")
    if operation == "access":
        assert agent_app_repo.get_api_access(tenant_id="tenant-1", agent_id="agent-1").app_id == "app-1"
    elif operation == "enable":
        change = agent_app_repo.set_api_access(
            tenant_id="tenant-1", agent_id="agent-1", account_id="account-1", enabled=False
        )
        assert change.changed
    elif operation == "detail":
        assert agent_app_repo.get_agent_detail(context, "agent-1").agent_id == "agent-1"
    elif operation == "references":
        assert agent_app_repo.list_referencing_workflows(tenant_id="tenant-1", agent_id="agent-1") == []
    elif operation == "update":
        assert agent_app_repo.update_agent(context, "agent-1", UpdateAppParams(name="Edited")) == "app-1"
    else:
        selection = agent_app_repo.resolve_config_selection(
            context, "agent-1", version_id=None, build=False, for_write=False
        )
        assert selection.version_id == "snapshot-1"
    assert [read for read in owner_reads if "Agent" in read or "App" in read] == [("Agent", "App")]


def test_detail_preserves_the_binding_of_a_separate_runtime_app(
    sqlite_session_factory: sessionmaker[Session], agent_app_repo: AgentAppRepository
) -> None:
    """A roster Agent's runtime target does not make it the public owner of that App."""
    with sqlite_session_factory.begin() as session:
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        agent.backing_app_id = "runtime"
        session.add_all([make_app(mode=AppMode.AGENT), make_app(app_id="runtime", mode=AppMode.AGENT), agent])

    detail = agent_app_repo.get_agent_detail(RequestContext("test", None, "account-1", "tenant-1"), "agent-1")

    assert detail.agent_id == "agent-1"
    assert detail.app_id == "app-1"
    assert detail.app.id == detail.backing_app_id == "runtime"
    assert detail.app.bound_agent_id is None


def test_invalid_app_and_agent_lists_do_not_issue_sql() -> None:
    # An unbound session cannot execute SQL.
    with Session() as session:
        assert (
            AgentAppRepository._load_app_backing_agents_by_app_id(session, tenant_id="tenant", app_ids=["absent", " "])
            == {}
        )
        assert AgentAppRepository._load_app_ids_for_agents(session, tenant_id="tenant", agent_ids=["absent", " "]) == []


def test_agent_list_loads_agent_identity_and_tags_once_for_the_page(
    sqlite_session_factory: sessionmaker[Session],
    agent_app_repo: AgentAppRepository,
    owner_reads: list[tuple[str, ...]],
) -> None:
    with sqlite_session_factory.begin() as session:
        for index in range(3):
            app_id = str(uuid4())
            session.add(make_app(app_id=app_id, mode=AppMode.AGENT))
            session.add(
                make_test_agent(
                    agent_id=f"agent-{index}", name=f"Agent {index}", app_id=app_id, source=AgentSource.AGENT_APP
                )
            )
    page = agent_app_repo.list_apps(
        RequestContext("test", None, "account-1", "tenant-1"), AppListParams(mode="agent"), accessible_agent_ids=None
    )
    assert len(page.data) == 3
    assert all(item.app.bound_agent_id == item.agent_id for item in page.data)
    # One identity lookup and one direct-caller projection for the entire page.
    assert [read for read in owner_reads if "Agent" in read] == [("Agent",), ("Agent", "App")]
    assert [read for read in owner_reads if "Tag" in read] == [("Tag",)]


def test_save_agent_app_composer_updates_normal_draft(
    sqlite_session: Session, agent_app_repo: AgentAppRepository
) -> None:
    session = sqlite_session
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
    agent.active_config_snapshot_id = "version-1"
    agent.active_config_is_published = True
    agent.updated_by = None
    snapshot = make_test_agent_snapshot(snapshot_id="version-1", agent_soul=AgentSoulConfig())
    session.add_all([agent, snapshot])
    session.commit()

    result = agent_app_repo.save_composer(
        tenant_id="tenant-1", agent_id=agent.id, account_id="account-1", soul=agent_soul_with_model()
    )

    assert result.draft is not None
    assert result.draft.draft_type == AgentConfigDraftType.DRAFT
    assert result.draft.account_id is None
    assert AgentSoulConfig.model_validate(result.agent_soul) == agent_soul_with_model()
    assert result.active_config_is_published is False
    session.refresh(agent)
    assert agent.active_config_is_published is False
    assert snapshot.config_snapshot_dict == AgentSoulConfig().model_dump(mode="json")


def test_save_agent_app_composer_keeps_published_when_draft_matches_active_snapshot(
    sqlite_session: Session, agent_app_repo: AgentAppRepository
) -> None:
    agent_soul = agent_soul_with_model()
    session = sqlite_session
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
    agent.active_config_snapshot_id = "version-1"
    agent.active_config_is_published = False
    agent.updated_by = None
    revision = AgentConfigRevision(
        tenant_id="tenant-1",
        agent_id=agent.id,
        current_snapshot_id="version-1",
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
    )
    active_version = AgentConfigSnapshot(
        id="version-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        home_snapshot_id="home-initial",
        config_snapshot=agent_soul,
    )

    session.add_all([agent, revision, active_version])
    session.commit()

    result = agent_app_repo.save_composer(
        tenant_id="tenant-1", agent_id=agent.id, account_id="account-1", soul=agent_soul
    )

    session.refresh(agent)
    assert agent.active_config_is_published is True
    assert result.active_config_is_published is True
