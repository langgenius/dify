"""Runtime App materialization must persist or roll back as one transaction."""

from collections.abc import Iterator
from enum import StrEnum

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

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
from models.enums import AppStatus
from models.model import App, AppMode, AppModelConfig
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_runtime_app import resolve_agent_runtime_app
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.app.console_service import ConsoleResourceQuotaDisabledError
from services.entities.agent_entities import AgentSoulConfig
from services.entities.app_entities import AppListParams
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
        app = resolve_agent_runtime_app(session, tenant_id="tenant-1", agent_id="inline-agent")
        assert app is not None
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


@pytest.mark.usefixtures("_inline_agent")
def test_disabled_workflow_cannot_materialize_inline_runtime(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(
            make_app(app_id="workflow-app", tenant_id="tenant-1", mode=AppMode.WORKFLOW, status=AppStatus.DISABLED)
        )
    with pytest.raises(ConsoleResourceQuotaDisabledError, match="Agent disabled"):
        resolve_runtime_app(sqlite_session_factory, Resolver.REPOSITORY)
    with sqlite_session_factory() as session:
        assert session.get_one(Agent, "inline-agent").backing_app_id is None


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
        assert resolved is app
        session.rollback()

    with sqlite_session_factory() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert app.name == "Inline Agent"


# spec: agent-v2-lifecycle/preserve-an-unresolved-list-entry
def test_list_apps_does_not_create_build_conversation_for_empty_agent_id(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Historical empty Agent ids must not become owners of Build conversations."""
    valid_agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Valid",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id="app-1",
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
        app_id="app-2",
        status=AgentStatus.ACTIVE,
    )

    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(app_id="app-1", mode=AppMode.AGENT),
                make_app(app_id="app-2", mode=AppMode.AGENT),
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
    assert by_app_id["app-1"].agent_id == "agent-1"
    assert by_app_id["app-1"].debug_conversation_id is not None
    assert by_app_id["app-2"].agent_id is None
    assert by_app_id["app-2"].agent_status is None
    assert by_app_id["app-2"].debug_conversation_id is None


@pytest.fixture
def agent_app_repo(sqlite_session_factory: sessionmaker[Session]) -> AgentAppRepository:
    return AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )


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
