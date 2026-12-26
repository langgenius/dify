"""Exercise Agent monitoring queries on the production database dialects."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models import Account, Tenant
from models.agent import Agent, AgentScope, AgentSource
from models.enums import ConversationFromSource, InvokeFrom
from models.model import App, AppMode, Message
from models.workflow import WorkflowNodeExecutionModel
from repositories.agent.agent_observability_repository import (
    AgentLogQueryParams,
    AgentObservabilityQueries,
    SQLAlchemyAgentObservabilityRepository,
)
from services.agent.observability_contracts import AgentStatisticsQuery
from tests.helpers.db_containers import skip_on_mysql
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message


def test_message_paging_compares_whole_seconds_and_uuid_on_the_database(db_session_with_containers: Session) -> None:
    """A bound execution between two message IDs occupies one slot even when their microseconds differ."""
    session = db_session_with_containers
    app = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()), mode=AppMode.AGENT)
    first, middle, last = sorted(str(uuid4()) for _ in range(3))
    session.add(app)
    session.add(
        make_conversation(
            conversation_id=middle,
            app_id=app.id,
            mode=AppMode.AGENT,
            inputs={},
            from_source=ConversationFromSource.CONSOLE,
        )
    )
    second = datetime(2026, 1, 1)
    for message_id, microsecond in ((first, 300000), (last, 100000)):
        session.add(
            make_message(
                message_id=message_id,
                app_id=app.id,
                conversation_id=middle,
                inputs={},
                query="hello",
                message={},
                answer="world",
                from_source=ConversationFromSource.CONSOLE,
                invoke_from=InvokeFrom.EXPLORE,
                created_at=second.replace(microsecond=microsecond),
            )
        )
    session.flush()
    session.expunge_all()

    # The pager receives the single execution already selected by the binding query.
    execution = WorkflowNodeExecutionModel(id=middle)
    execution.created_at = second
    webapp = select(Message).where(Message.app_id == app.id, Message.conversation_id == middle)
    queries = AgentObservabilityQueries(session)
    for page, expected in ((1, [first, middle]), (2, [last])):
        rows, total = queries._page_webapp_messages(
            webapp, execution, AgentLogQueryParams(page=page, limit=2, sort_by="created_at", sort_order="asc")
        )
        assert total == 3
        assert [row.id for row in rows] == expected


@skip_on_mysql("Explicitly overrides DB_TYPE='postgresql' to test PostgreSQL AT TIME ZONE SQL")
def test_statistics_aggregate_runs_in_postgres_with_account_timezone(db_session_with_containers: Session) -> None:
    session = db_session_with_containers
    account = Account(email=f"{uuid4()}@example.com", name="Agent owner", timezone="Asia/Shanghai")
    tenant = Tenant(name="Agent workspace")
    session.add_all([account, tenant])
    session.flush()
    app = App(
        tenant_id=tenant.id,
        name="Agent",
        mode=AppMode.AGENT,
        enable_site=False,
        enable_api=False,
        created_by=account.id,
        maintainer=account.id,
    )
    session.add(app)
    session.flush()
    agent = Agent(
        tenant_id=tenant.id,
        name="Agent",
        app_id=app.id,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        created_by=account.id,
    )
    session.add(agent)
    session.flush()
    conversation_id = str(uuid4())
    session.add(
        make_conversation(
            conversation_id=conversation_id,
            app_id=app.id,
            mode=AppMode.AGENT,
            inputs={},
            from_source=ConversationFromSource.CONSOLE,
        )
    )
    session.add(
        make_message(
            message_id=str(uuid4()),
            app_id=app.id,
            conversation_id=conversation_id,
            inputs={},
            query="hello",
            message={},
            answer="world",
            from_source=ConversationFromSource.CONSOLE,
            message_tokens=3,
            answer_tokens=4,
            created_at=datetime(2026, 1, 1, 20, tzinfo=UTC),
        )
    )
    session.commit()
    context = RequestContext("test", None, account.id, tenant.id)
    repository = SQLAlchemyAgentObservabilityRepository(
        session_factory=sessionmaker(bind=session.get_bind()), visible_agent_ids=lambda _: None
    )
    with config_overrides_context(DB_TYPE="postgresql"):
        rows = repository.read_daily_statistics(
            context, agent.id, AgentStatisticsQuery(source="webapp", start=None, end=None)
        )
    row = rows.webapp["2026-01-02"]
    assert row.message_count == 1
    assert row.token_count == 7
