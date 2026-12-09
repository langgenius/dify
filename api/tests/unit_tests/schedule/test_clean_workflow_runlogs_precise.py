import importlib.util
import sqlite3
import sys
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
from sqlalchemy import Connection, create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from dify_graph.enums import WorkflowExecutionStatus
from models.base import Base
from models.enums import ConversationFromSource, CreatorUserRole, WorkflowRunTriggeredFrom
from models.model import (
    AppAnnotationHitHistory,
    AppMode,
    Conversation,
    DatasetRetrieverResource,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
)
from models.trigger import WorkflowTriggerLog
from models.web import SavedMessage
from models.workflow import (
    ConversationVariable,
    WorkflowAppLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
    WorkflowType,
)
from repositories.factory import DifyAPIRepositoryFactory

TABLES = [
    Base.metadata.tables[model.__tablename__]
    for model in (
        Conversation,
        Message,
        AppAnnotationHitHistory,
        DatasetRetrieverResource,
        MessageAgentThought,
        MessageChain,
        MessageFile,
        MessageAnnotation,
        MessageFeedback,
        SavedMessage,
        ConversationVariable,
        WorkflowRun,
        WorkflowNodeExecutionModel,
        WorkflowNodeExecutionOffload,
        WorkflowAppLog,
        WorkflowPause,
        WorkflowPauseReason,
        WorkflowTriggerLog,
    )
]

CONVERSATION_VARIABLE_DATA = '{"value": "remembered across turns"}'


class _CeleryStub:
    def task(self, *_args: object, **_kwargs: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
        def decorator(func: Callable[..., object]) -> Callable[..., object]:
            return func

        return decorator


class _AppStub(ModuleType):
    celery = _CeleryStub()


@pytest.fixture
def cleanup_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # Load a private copy so the Celery stub cannot leak through the schedule package's import cache.
    path = Path(__file__).resolve().parents[3] / "schedule" / "clean_workflow_runlogs_precise.py"
    spec = importlib.util.spec_from_file_location("_test_clean_workflow_runlogs_precise", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "app", _AppStub("app"))
        spec.loader.exec_module(module)
    return module


@pytest.fixture
def session_maker() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: sqlite3.Connection, _record: ConnectionPoolEntry) -> None:
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys=ON")

    @event.listens_for(engine, "begin")
    def begin_transaction(connection: Connection) -> None:
        # Python 3.12's SQLite legacy mode otherwise releases a savepoint outside the outer transaction.
        connection.exec_driver_sql("BEGIN")

    try:
        Base.metadata.create_all(engine, tables=TABLES)
        # LTS repositories open their own session. Keep it on the same connection
        # so their commits release a savepoint within the caller's transaction.
        with engine.connect() as connection:
            yield sessionmaker(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    finally:
        engine.dispose()


def _seed_conversation(session: Session, turns: int) -> tuple[str, list[WorkflowRun]]:
    tenant_id, app_id, workflow_id, user_id, conversation_id = (str(uuid4()) for _ in range(5))
    runs = [
        WorkflowRun(
            id=str(uuid4()),
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            type=WorkflowType.CHAT,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="1",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=user_id,
        )
        for _ in range(turns)
    ]
    conversation = Conversation(
        id=conversation_id,
        app_id=app_id,
        mode=AppMode.ADVANCED_CHAT,
        name="cleanup test",
        _inputs={},
        from_source=ConversationFromSource.CONSOLE,
    )
    session.add_all([*runs, conversation])
    session.flush()
    messages = [
        Message(
            id=str(uuid4()),
            app_id=app_id,
            conversation_id=conversation_id,
            workflow_run_id=run.id,
            _inputs={},
            query="question",
            message={},
            answer="answer",
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.CONSOLE,
        )
        for run in runs
    ]
    variable = ConversationVariable(
        id=str(uuid4()), conversation_id=conversation_id, app_id=app_id, data=CONVERSATION_VARIABLE_DATA
    )
    session.add_all([*messages, variable])
    session.flush()
    return conversation_id, runs


def test_delete_batch_only_deletes_conversations_without_remaining_messages(
    cleanup_module: ModuleType,
    session_maker: sessionmaker[Session],
) -> None:
    with session_maker.begin() as session:
        active_conversation_id, (expired_run, live_run) = _seed_conversation(session, turns=2)
        _, inactive_runs = _seed_conversation(session, turns=2)
        unrelated_id, (unrelated_run,) = _seed_conversation(session, turns=1)

    repository = DifyAPIRepositoryFactory.create_api_workflow_run_repository(session_maker)
    with session_maker.begin() as session:
        assert cleanup_module._delete_batch(session, repository, [expired_run, *inactive_runs], attempt_count=0)

    with session_maker() as session:
        remaining_conversations = {active_conversation_id, unrelated_id}
        remaining_runs = {live_run.id, unrelated_run.id}
        assert set(session.scalars(select(Conversation.id))) == remaining_conversations
        assert set(session.scalars(select(Message.workflow_run_id))) == remaining_runs
        assert set(session.scalars(select(WorkflowRun.id))) == remaining_runs
        assert set(
            session.execute(select(ConversationVariable.conversation_id, ConversationVariable.data)).tuples()
        ) == {
            (active_conversation_id, CONVERSATION_VARIABLE_DATA),
            (unrelated_id, CONVERSATION_VARIABLE_DATA),
        }

    with session_maker.begin() as session:
        assert cleanup_module._delete_batch(session, repository, [live_run], attempt_count=0)

    with session_maker() as session:
        assert list(session.scalars(select(Conversation.id))) == [unrelated_id]
        assert list(session.scalars(select(ConversationVariable.conversation_id))) == [unrelated_id]
        assert list(session.scalars(select(Message.workflow_run_id))) == [unrelated_run.id]
