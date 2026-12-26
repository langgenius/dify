"""Every writer of a standalone Agent locks the Agent first, then its App, then its draft, then the draft's revision."""

from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import ClauseElement, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from machinery.context import RequestContext
from models.agent import Agent, AgentConfigDraft, AgentConfigRevision, AgentConfigRevisionOperation, AgentSource
from models.composer_candidate import ComposerDraftRevision
from models.model import App, AppMode
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_version_repository import SQLAlchemyAgentVersionRepository
from repositories.app.console_repository import ConsoleAppRepository
from services.entities.app_entities import UpdateAppParams
from services.evaluation_service import EvaluationService
from services.skill_management_service import SkillManagementService
from tests.helpers.unit.agent_model_factories import make_test_agent, make_test_agent_app, make_test_agent_snapshot

CONTEXT = RequestContext(account_id="account-1", active_workspace_id="tenant-1", request_id="request-1", trace_id=None)
ORDER = [Agent.__tablename__, App.__tablename__, AgentConfigDraft.__tablename__]
RENAMED = UpdateAppParams(name="Renamed")

type Write = Callable[[sessionmaker[Session]], object]

WRITES: dict[str, tuple[Write, list[str]]] = {
    "the Agent page saves the settings": (
        lambda factory: AgentAppRepository(
            session_factory=factory, stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup
        ).update_agent(CONTEXT, "agent-1", RENAMED),
        ORDER[:2],
    ),
    "the app settings are saved": (
        lambda factory: ConsoleAppRepository(session_factory=factory).update(CONTEXT, "app-1", RENAMED),
        ORDER[:2],
    ),
    "single settings are saved": (
        lambda factory: ConsoleAppRepository(session_factory=factory).update_fields(
            CONTEXT, "app-1", {"name": "Renamed"}
        ),
        ORDER[:2],
    ),
    "a rename": (
        lambda factory: ConsoleAppRepository(session_factory=factory).rename(CONTEXT, "app-1", "Renamed"),
        ORDER[:2],
    ),
    "a new icon": (
        lambda factory: ConsoleAppRepository(session_factory=factory).update_icon(
            CONTEXT, "app-1", icon="robot", icon_background="#FFFFFF", icon_type=None
        ),
        ORDER[:2],
    ),
    "a version is restored": (
        lambda factory: SQLAlchemyAgentVersionRepository(session_factory=factory).restore_version(
            tenant_id="tenant-1", agent_id="agent-1", version_id="snapshot-1", account_id="account-1"
        ),
        [ORDER[0], ORDER[2], ComposerDraftRevision.__tablename__],
    ),
    "the shared skills are replaced": (
        lambda factory: SkillManagementService(session=factory()).replace_agent_bindings(
            tenant_id="tenant-1", user_id="account-1", agent_id="agent-1", skill_ids=[]
        ),
        ORDER[:1],
    ),
}


@pytest.fixture
def agent(sqlite_session: Session) -> None:
    app = make_test_agent_app(mode=AppMode.AGENT)
    owner = make_test_agent(source=AgentSource.AGENT_APP, app_id=app.id)
    snapshot = make_test_agent_snapshot(agent_id=owner.id)
    owner.active_config_snapshot_id = snapshot.id
    published = AgentConfigRevision(
        tenant_id=app.tenant_id,
        agent_id=owner.id,
        current_snapshot_id=snapshot.id,
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
        created_by="account-1",
    )
    sqlite_session.add_all([app, owner, snapshot, published])
    sqlite_session.commit()


@pytest.fixture
def locked_tables(sqlite_session_factory: sessionmaker[Session]) -> Iterator[list[str]]:
    """The tables each executed statement locks, in order. SQLite takes no row locks, so Postgres' SQL is read."""
    tables: list[str] = []

    def note(execution: ORMExecuteState) -> None:
        statement = execution.statement
        assert isinstance(statement, ClauseElement)
        sql = str(statement.compile(dialect=postgresql.dialect()))
        if "FOR UPDATE" in sql:
            tables.append(sql.split("FROM ")[1].split()[0])

    event.listen(sqlite_session_factory.class_, "do_orm_execute", note)
    try:
        yield tables
    finally:
        event.remove(sqlite_session_factory.class_, "do_orm_execute", note)


@pytest.mark.usefixtures("agent")
@pytest.mark.parametrize(("write", "expected"), WRITES.values(), ids=WRITES.keys())
def test_a_write_locks_the_agent_first(
    sqlite_session_factory: sessionmaker[Session], locked_tables: list[str], write: Write, expected: list[str]
) -> None:
    write(sqlite_session_factory)

    assert locked_tables == expected
