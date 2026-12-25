"""Exercise Console log CSV exports with real conversation queries."""

import csv
import json
from datetime import UTC, datetime
from functools import partial
from io import StringIO
from typing import override

import pytest
from psycopg2 import InterfaceError as PostgresInterfaceError
from psycopg2 import OperationalError as PostgresOperationalError
from psycopg2 import errors as postgres_errors
from sqlalchemy import Connection, Engine, event, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from graphon.enums import WorkflowExecutionStatus
from machinery.context import RequestContext
from models.enums import (
    ConversationFromSource,
    CreatorUserRole,
    EndUserType,
    FeedbackFromSource,
    FeedbackRating,
    InvokeFrom,
    WorkflowRunTriggeredFrom,
)
from models.model import AppMode, Conversation, EndUser, MessageFeedback
from models.workflow import WorkflowRun, WorkflowType
from repositories import conversation_repository, log_export_queries
from repositories.conversation_repository import ConversationRepository
from services.entities.conversation_entities import (
    ConsoleConversationLogFilters,
    ConsoleConversationScope,
    ConversationLogExportRow,
)
from services.retention.conversation.log_export_csv import ConversationLogCsvWriter
from services.retention.log_export_storage import (
    issue_log_export_download_url,
    open_log_export_csv_stream,
    store_log_export_csv,
)
from services.retention.log_export_task import (
    ConversationLogExportTask,
    LogExportKind,
    LogExportLeaseBusyError,
    LogExportTaskService,
)
from services.retention.log_export_task_cache import RedisLogExportTasks
from tasks.log_export_tasks import dispatch_log_export_head
from tests.helpers.unit.log_export_fixtures import LogExportRedisIo, LogExportStorageIo
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_message

_RECOVERY_CANCELLED = "canceling statement due to conflict with recovery"
_RECOVERY_TERMINATED = "terminating connection due to conflict with recovery"
_CONNECTION_RESET = "connection reset by peer"
_MESSAGE_PAGE_QUERY = "FROM messages JOIN conversations"


@pytest.fixture
def export(sqlite_session_factory: sessionmaker[Session]) -> ConversationLogCsvWriter:
    return ConversationLogCsvWriter(logs=ConversationRepository(session_factory=sqlite_session_factory))


@pytest.fixture
def task_service(
    export: ConversationLogCsvWriter, log_export_redis: LogExportRedisIo
) -> LogExportTaskService[ConsoleConversationLogFilters]:
    return LogExportTaskService(
        task_type=ConversationLogExportTask,
        export_kind=LogExportKind.CONVERSATION,
        storage_prefix="conversation-log-exports",
        write_csv=export.write_csv,
        tasks=RedisLogExportTasks(
            redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
        ),
        dispatch=partial(dispatch_log_export_head, redis=log_export_redis.client),
        store_csv=store_log_export_csv,
        issue_download_url=issue_log_export_download_url,
        open_csv=open_log_export_csv_stream,
    )


def test_completion_csv_writes_saved_inputs_and_counts_each_generation_once(
    sqlite_session_factory: sessionmaker[Session],
    export: ConversationLogCsvWriter,
) -> None:
    """Keep variable values and legacy prompts while matching the export row preview."""
    account = make_account(timezone="UTC")
    app = make_app(mode=AppMode.COMPLETION)
    conversation = make_conversation(
        app_id=app.id, mode=app.mode, from_source=ConversationFromSource.CONSOLE, from_account_id=account.id
    )
    variables: dict[str, object] = {"topic": "中文标题", "count": 0, "include_tags": False, "empty": None}
    generations: list[tuple[str, dict[str, object], str]] = [
        ("generation-1", variables, ""),
        ("generation-2", {}, "Legacy prompt"),
    ]
    messages = [
        make_message(
            message_id=message_id,
            app_id=app.id,
            conversation_id=conversation.id,
            inputs=inputs,
            query=query,
            answer="Generated result",
            from_source=ConversationFromSource.CONSOLE,
            created_at=datetime(2026, 1, 15, 6),
            currency="USD",
        )
        for message_id, inputs, query in generations
    ]
    with sqlite_session_factory.begin() as session:
        session.add_all([account, app, conversation, *messages])

    context = RequestContext(request_id="test", trace_id=None, account_id=account.id, active_workspace_id=app.tenant_id)
    filters = ConsoleConversationLogFilters(
        keyword="result", start=None, end=None, annotation_status="all", sort_by="-created_at"
    )
    repository = ConversationRepository(session_factory=sqlite_session_factory)
    scope = repository.get_console_log_export_scope(context, app.id)
    counts = repository.get_console_log_export_counts(scope=scope, filters=filters)
    assert counts is not None
    assert (counts.conversation_count, counts.message_count) == (1, 2)

    output = StringIO(newline="")
    assert export.write_csv(context, app.id, filters=filters, output=output) == counts.message_count
    reader = csv.DictReader(StringIO(output.getvalue().removeprefix("\ufeff")))
    assert reader.fieldnames == [
        "app_id",
        "app_type",
        "end_user_id",
        "account_id",
        "account_name",
        "message_id",
        "created_at",
        "user_input",
        "app_response",
        "feedback_rating",
        "feedback_content",
    ]
    first, second = reader
    assert first["app_type"] == "Text Generator"
    assert first["account_id"] == account.id
    assert first["message_id"] == "generation-1"
    assert json.loads(first["user_input"]) == variables
    assert first["app_response"] == "Generated result"
    assert second["message_id"] == "generation-2"
    assert second["user_input"] == "Legacy prompt"


@pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.AGENT_CHAT])
def test_chat_csv_header_includes_conversation_and_message_ids_on_an_empty_export(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, export: ConversationLogCsvWriter
) -> None:
    account = make_account(timezone="UTC")
    app = make_app(mode=mode)
    with sqlite_session_factory.begin() as session:
        session.add_all([account, app])
    context = RequestContext(request_id="test", trace_id=None, account_id=account.id, active_workspace_id=app.tenant_id)
    output = StringIO(newline="")
    filters = ConsoleConversationLogFilters(
        keyword=None, start=None, end=None, annotation_status="all", sort_by="-created_at"
    )

    assert export.write_csv(context, app.id, filters=filters, output=output) == 0
    (header,) = csv.reader(StringIO(output.getvalue().removeprefix("\ufeff")))
    assert {"conversation_id", "message_id"} <= set(header)
    assert {"agent_id", "run_id", "status", "trigger_by", "source"}.isdisjoint(header)


@pytest.mark.parametrize("outcome", ["busy", "failed", "ready"])
def test_prepare_export_records_only_claimed_work(
    outcome: str,
    sqlite_session_factory: sessionmaker[Session],
    task_service: LogExportTaskService[ConsoleConversationLogFilters],
    log_export_redis: LogExportRedisIo,
    log_export_storage: LogExportStorageIo,
) -> None:
    """Store a file only for the winning worker and publish its final state."""
    app = make_app()
    account = make_account(timezone="UTC")
    with sqlite_session_factory.begin() as session:
        session.add_all([app, account])
    task = ConversationLogExportTask.pending(
        tenant_id=app.tenant_id,
        app_id=app.id,
        requested_by=account.id,
        filters=ConsoleConversationLogFilters(
            keyword=None, start=None, end=None, annotation_status="all", sort_by="-updated_at"
        ),
    )
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    store.save(task)
    if outcome == "busy":
        assert store.claim(task) is not None
        with pytest.raises(LogExportLeaseBusyError):
            task_service.prepare_task(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
        log_export_storage.save_from_path.assert_not_called()
        return
    if outcome == "failed":
        log_export_storage.save_from_path.side_effect = OSError("upload failed")

    if outcome == "failed":
        with pytest.raises(OSError, match="upload failed"):
            task_service.prepare_task(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
    else:
        task_service.prepare_task(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)

    storage_key = f"conversation-log-exports/{task.tenant_id}/{task.app_id}/{task.task_id}/1.csv"
    assert log_export_storage.save_from_path.call_args.args[0] == storage_key
    current = store.get(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
    assert current is not None
    assert current.status == outcome
    assert current.storage_key == (storage_key if outcome == "ready" else None)
    task_service.prepare_task(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
    log_export_storage.save_from_path.assert_called_once()


def test_console_log_csv_exports_all_turns_of_matching_conversations_in_batches(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    export: ConversationLogCsvWriter,
) -> None:
    """Check that CSV uses the Console filters and yields each message once across batch boundaries."""
    monkeypatch.setattr(conversation_repository, "_LOG_EXPORT_BATCH_SIZE", 1)
    account = make_account(timezone="Asia/Shanghai", name="Alex, Morgan")
    app = make_app(mode=AppMode.ADVANCED_CHAT)
    end_user = EndUser(
        id="user-1", tenant_id=app.tenant_id, app_id=app.id, type=EndUserType.SERVICE_API, session_id="customer-42"
    )
    unmatched = make_conversation(
        conversation_id="conversation-0",
        mode=app.mode,
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
        invoke_from=InvokeFrom.SERVICE_API,
    )
    conversation = make_conversation(
        mode=app.mode,
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
        invoke_from=InvokeFrom.SERVICE_API,
    )
    account_conversation = make_conversation(
        conversation_id="account-conversation",
        mode=app.mode,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=account.id,
        invoke_from=InvokeFrom.EXPLORE,
    )
    debug = make_conversation(
        conversation_id="conversation-3",
        mode=app.mode,
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
        invoke_from=InvokeFrom.DEBUGGER,
    )
    runs = [
        WorkflowRun(
            tenant_id=app.tenant_id,
            app_id=app.id,
            workflow_id="workflow-1",
            type=WorkflowType.CHAT,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="1",
            status=status,
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user.id,
        )
        for status in (WorkflowExecutionStatus.FAILED, WorkflowExecutionStatus.PAUSED)
    ]
    messages = [
        make_message(
            app_id=app.id,
            conversation_id=owner.id,
            from_source=owner.from_source,
            message_id=f"message-{index}",
            query=query,
            answer=answer,
            message=[],
            currency="USD",
            workflow_run_id=workflow_run_id,
            created_at=datetime(2026, 1, 15, 6, 30),
        )
        for index, (owner, query, answer, workflow_run_id) in enumerate(
            [
                (conversation, "Needle", "=answer,\n你好", runs[0].id),
                (conversation, "Follow-up", "Second answer", runs[1].id),
                (account_conversation, "Needle", "Account answer", None),
                (debug, "Needle", "Debug output", None),
                (unmatched, "Other topic", "Unmatched output", None),
            ],
            1,
        )
    ]
    feedback = MessageFeedback(
        app_id=app.id,
        conversation_id=conversation.id,
        message_id=messages[0].id,
        rating=FeedbackRating.DISLIKE,
        from_source=FeedbackFromSource.USER,
        content="Needs details",
    )
    admin_feedback = MessageFeedback(
        app_id=app.id,
        conversation_id=conversation.id,
        message_id=messages[0].id,
        rating=FeedbackRating.LIKE,
        from_source=FeedbackFromSource.ADMIN,
    )
    conversations = [unmatched, conversation, account_conversation, debug]
    start = datetime(2026, 1, 15, 6)
    end = datetime(2026, 1, 15, 6, 1)
    for item in (unmatched, conversation, debug):
        item.created_at = start
    # The later page must include this conversation even though its ID sorts earlier.
    account_conversation.created_at = end
    with sqlite_session_factory.begin() as session:
        session.add_all([account, app, end_user, *conversations, *runs, *messages])
        session.add_all([feedback, admin_feedback])

    context = RequestContext(request_id="test", trace_id=None, account_id=account.id, active_workspace_id=app.tenant_id)
    filters = ConsoleConversationLogFilters(
        keyword="needle",
        start=start,
        end=end,
        annotation_status="all",
        sort_by="-created_at",
        end_user_ids=(end_user.id,),
        account_ids=(account.id,),
    )
    repository = ConversationRepository(session_factory=sqlite_session_factory)
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    class Output(StringIO):
        @override
        def write(self, text: str, /) -> int:
            assert pool.checkedout() == 0
            return super().write(text)

    output = Output(newline="")

    message_queries = 0

    def count_message_queries(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: object,
    ) -> None:
        nonlocal message_queries
        if "FROM messages JOIN conversations" in statement:
            message_queries += 1

    event.listen(sqlite_engine, "before_cursor_execute", count_message_queries)
    try:
        assert export.write_csv(context, app.id, filters=filters, output=output) == 3
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", count_message_queries)

    assert message_queries == 3
    scope = repository.get_console_scope(context, app.id, kind="chat")
    counts = repository.get_console_log_export_counts(scope=scope, filters=filters)
    assert counts is not None
    assert (counts.conversation_count, counts.message_count) == (2, 3)

    contents = output.getvalue()
    assert contents.startswith("\ufeff")
    reader = csv.DictReader(StringIO(contents.removeprefix("\ufeff")))
    assert reader.fieldnames == [
        "app_id",
        "app_type",
        "end_user_id",
        "account_id",
        "account_name",
        "conversation_id",
        "message_id",
        "created_at",
        "user_input",
        "app_response",
        "feedback_rating",
        "feedback_content",
        "status",
    ]
    first, second, account_row = list(reader)
    assert [first["message_id"], second["message_id"], account_row["message_id"]] == [
        "message-1",
        "message-2",
        "message-3",
    ]
    assert first["app_type"] == "Chatflow"
    assert first["end_user_id"] == "customer-42"
    assert first["app_response"] == "'=answer,\n你好"
    assert first["created_at"] == "2026-01-15T06:30:00+00:00"
    assert first["feedback_rating"] == "dislike"
    assert first["feedback_content"] == "Needs details"
    assert first["status"] == second["status"] == "paused"
    assert second["user_input"] == "Follow-up"
    assert account_row["account_id"] == account.id
    assert account_row["account_name"] == "Alex, Morgan"
    assert account_row["status"] == ""


@pytest.fixture
def paged_chatflow(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> tuple[ConsoleConversationScope, ConsoleConversationLogFilters]:
    """Seed two small conversation pages, with two timestamp-tied messages on the first page."""
    monkeypatch.setattr(conversation_repository, "_LOG_EXPORT_BATCH_SIZE", 1)
    app = make_app(mode=AppMode.ADVANCED_CHAT)
    created_at = datetime(2026, 1, 15, 6)
    conversations = [
        make_conversation(
            conversation_id=f"conversation-{index}",
            app_id=app.id,
            mode=app.mode,
            from_source=ConversationFromSource.API,
            invoke_from=InvokeFrom.SERVICE_API,
        )
        for index in (1, 2)
    ]
    for conversation in conversations:
        conversation.created_at = created_at
    messages = [
        make_message(
            message_id=f"message-{message_id}",
            app_id=app.id,
            conversation_id=conversations[conversation_index].id,
            query="Question",
            message=[],
            answer="Answer",
            from_source=ConversationFromSource.API,
            created_at=created_at,
        )
        for message_id, conversation_index in ((2, 0), (1, 0), (3, 1))
    ]
    with sqlite_session_factory.begin() as session:
        session.add_all([app, *conversations, *messages])
    scope = ConsoleConversationScope(app_id=app.id, tenant_id=app.tenant_id, app_mode=app.mode, timezone="UTC")
    filters = ConsoleConversationLogFilters(
        keyword=None, start=None, end=None, annotation_status="all", sort_by="-created_at"
    )
    return scope, filters


@pytest.mark.parametrize(
    ("query", "message", "sqlstate", "confirmed_standby", "fail_rollback", "rows_before_retry"),
    [
        ("SELECT conversations.created_at", _RECOVERY_CANCELLED, "40001", False, False, 2),
        (_MESSAGE_PAGE_QUERY, _RECOVERY_TERMINATED, None, False, False, 1),
        ("FROM messages LEFT OUTER JOIN workflow_runs", _RECOVERY_CANCELLED, "40001", False, True, 2),
        ("SELECT conversations.created_at", _CONNECTION_RESET, None, True, False, 2),
        (_MESSAGE_PAGE_QUERY, _CONNECTION_RESET, None, True, False, 1),
    ],
    ids=("conversation-page", "message-page", "status-and-rollback", "conversation-reset", "message-reset"),
)
def test_chatflow_csv_retries_the_failed_page_without_rewriting_rows(
    query: str,
    message: str,
    sqlstate: str | None,
    confirmed_standby: bool,
    fail_rollback: bool,
    rows_before_retry: int,
    paged_chatflow: tuple[ConsoleConversationScope, ConsoleConversationLogFilters],
    export: ConversationLogCsvWriter,
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Replay the same bound query on a fresh connection, keeping existing CSV rows intact."""
    scope, filters = paged_chatflow
    baseline = StringIO(newline="")
    output = StringIO(newline="")
    assert export.write_scoped_csv(scope=scope, filters=filters, output=baseline) == 3
    reader = csv.DictReader(StringIO(baseline.getvalue().removeprefix("\ufeff")))
    assert [row["message_id"] for row in reader] == ["message-1", "message-2", "message-3"]

    progress: list[int] = []
    attempts: list[tuple[str, tuple[object, ...], int]] = []
    attempt_connections: list[object] = []
    rollback_failed = False
    connections_held_during_retry: list[int] = []
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    def record_sleep(_delay: float) -> None:
        connections_held_during_retry.append(pool.checkedout())

    def interrupt_page(
        connection: Connection,
        _cursor: object,
        statement: str,
        parameters: tuple[object, ...],
        _context: object,
        _executemany: object,
    ) -> None:
        if query in statement:
            attempts.append((statement, parameters, len(progress)))
            attempt_connections.append(connection.connection.dbapi_connection)
            if len(attempts) == 2:
                error: PostgresOperationalError
                if sqlstate is None:
                    error = PostgresOperationalError(message)
                else:
                    error = postgres_errors.SerializationFailure(message)
                    # Restore the native diagnostic field that libpq normally populates.
                    error.__setstate__({"pgcode": sqlstate})
                raise OperationalError(statement, parameters, error, connection_invalidated=sqlstate is None)

    def interrupt_rollback(_connection: Connection) -> None:
        nonlocal rollback_failed
        if fail_rollback and len(attempts) == 2 and not rollback_failed:
            rollback_failed = True
            raise InterfaceError(None, None, PostgresInterfaceError("rollback failed"))

    monkeypatch.setattr(log_export_queries, "_log_export_requires_standby", lambda _session: confirmed_standby)
    monkeypatch.setattr(log_export_queries, "sleep", record_sleep)
    event.listen(sqlite_engine, "before_cursor_execute", interrupt_page)
    event.listen(sqlite_engine, "rollback", interrupt_rollback)
    try:
        assert export.write_scoped_csv(scope=scope, filters=filters, output=output, report_rows=progress.append) == 3
    finally:
        event.remove(sqlite_engine, "rollback", interrupt_rollback)
        event.remove(sqlite_engine, "before_cursor_execute", interrupt_page)

    assert connections_held_during_retry == [0]
    assert rollback_failed is fail_rollback
    assert attempts[1] == attempts[2]
    assert attempt_connections[1] is not attempt_connections[2]
    _, _, written_rows = attempts[1]
    assert written_rows == rows_before_retry
    assert progress == [1, 2, 3]
    assert output.getvalue() == baseline.getvalue()


@pytest.mark.parametrize(
    ("error_type", "message", "sqlstate", "connection_invalidated", "confirmed_standby", "expected_attempts"),
    [
        (postgres_errors.SerializationFailure, _RECOVERY_CANCELLED, "40001", False, False, 4),
        (
            postgres_errors.SerializationFailure,
            "could not serialize access due to concurrent update",
            "40001",
            False,
            False,
            1,
        ),
        (postgres_errors.QueryCanceled, "canceling statement due to statement timeout", "57014", False, False, 1),
        (postgres_errors.DatabaseDropped, _RECOVERY_TERMINATED, "57P04", True, False, 1),
        (PostgresOperationalError, _CONNECTION_RESET, None, True, False, 1),
        (PostgresOperationalError, _CONNECTION_RESET, None, False, True, 1),
        (PostgresOperationalError, _CONNECTION_RESET, None, True, True, 4),
    ],
    ids=(
        "recovery-budget-exhausted",
        "ordinary-serialization-failure",
        "statement-timeout",
        "database-dropped",
        "standby-unconfirmed",
        "connection-not-invalidated",
        "reset-budget-exhausted",
    ),
)
def test_chatflow_csv_propagates_unretryable_or_exhausted_page_errors(
    error_type: type[PostgresOperationalError],
    message: str,
    sqlstate: str | None,
    connection_invalidated: bool,
    confirmed_standby: bool,
    expected_attempts: int,
    paged_chatflow: tuple[ConsoleConversationScope, ConsoleConversationLogFilters],
    export: ConversationLogCsvWriter,
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leave the last database error visible when a page cannot be recovered."""
    scope, filters = paged_chatflow
    errors: list[OperationalError] = []
    retry_delays: list[float] = []

    def interrupt_page(
        _connection: Connection,
        _cursor: object,
        statement: str,
        parameters: tuple[object, ...],
        _context: object,
        _executemany: object,
    ) -> None:
        if _MESSAGE_PAGE_QUERY in statement:
            error = error_type(message)
            if sqlstate is not None:
                error.__setstate__({"pgcode": sqlstate})
            wrapped = OperationalError(statement, parameters, error, connection_invalidated=connection_invalidated)
            errors.append(wrapped)
            raise wrapped

    monkeypatch.setattr(log_export_queries, "_log_export_requires_standby", lambda _session: confirmed_standby)
    monkeypatch.setattr(log_export_queries, "sleep", retry_delays.append)
    event.listen(sqlite_engine, "before_cursor_execute", interrupt_page)
    try:
        with pytest.raises(OperationalError, match=message) as failure:
            export.write_scoped_csv(scope=scope, filters=filters, output=StringIO(newline=""))
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", interrupt_page)

    assert len(errors) == expected_attempts
    assert len(retry_delays) == expected_attempts - 1
    assert failure.value is errors[-1]


def test_conversation_export_filters_bind_naive_utc_and_fallback_empty_session_id(
    sqlite_session: Session,
    export: ConversationLogCsvWriter,
) -> None:
    created_at = datetime(2026, 2, 1, 9, 0)
    app = make_app(app_id="app-fallback", tenant_id="tenant-1", mode=AppMode.CHAT)
    end_user = EndUser(
        id="end-user-empty", tenant_id="tenant-1", app_id=app.id, type=EndUserType.SERVICE_API, session_id=""
    )
    conversation = make_conversation(
        conversation_id="conv-empty",
        app_id=app.id,
        mode=AppMode.CHAT,
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
        invoke_from=InvokeFrom.WEB_APP,
    )
    conversation.created_at = created_at
    conversation.updated_at = created_at
    message = make_message(
        message_id="msg-empty",
        app_id=app.id,
        conversation_id=conversation.id,
        query="hello",
        answer="world",
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
    )
    message.created_at = created_at
    sqlite_session.add_all([app, end_user, conversation, message])
    sqlite_session.commit()

    aware_filters = ConsoleConversationLogFilters(
        keyword=None,
        start=datetime(2026, 2, 1, 0, 0, tzinfo=UTC),
        end=datetime(2026, 2, 1, 23, 59, 59, 999_999, tzinfo=UTC),
        annotation_status="all",
        sort_by="-created_at",
    )
    stmt, _ = ConversationRepository._filter_console_conversations(
        select(Conversation.id), app_id=app.id, mode=AppMode.CHAT, filters=aware_filters
    )
    bound_datetimes = [value for value in stmt.compile().params.values() if isinstance(value, datetime)]
    assert all(dt.tzinfo is None for dt in bound_datetimes)

    output = StringIO(newline="")
    count = export.write_scoped_csv(
        scope=ConsoleConversationScope(app_id=app.id, tenant_id="tenant-1", app_mode=AppMode.CHAT, timezone="UTC"),
        filters=aware_filters,
        output=output,
    )
    assert count == 1
    rows = list(csv.DictReader(StringIO(output.getvalue().removeprefix("\ufeff"))))
    assert rows[0]["end_user_id"] == "end-user-empty"


def test_completion_csv_preserves_ascii_escapes_for_lone_surrogate_inputs() -> None:
    created_at = datetime(2026, 2, 1, 9, 0)

    class _StubSource:
        def get_console_log_export_scope(self, context: RequestContext, app_id: str) -> ConsoleConversationScope:
            del context, app_id
            raise AssertionError("not used")

        def iter_console_log_export_rows(
            self, *, scope: ConsoleConversationScope, filters: ConsoleConversationLogFilters
        ) -> list[ConversationLogExportRow]:
            del scope, filters
            return [
                ConversationLogExportRow(
                    conversation_id="conv-1",
                    message_id="msg-1",
                    created_at=created_at,
                    end_user_id="user-1",
                    account_id=None,
                    account_name=None,
                    user_input="",
                    app_response="ok",
                    feedback_rating=None,
                    feedback_content=None,
                    input_variables={"prompt": "bad\ud800text", "zh": "你好"},
                    status=None,
                )
            ]

    output = StringIO(newline="")
    writer = ConversationLogCsvWriter(logs=_StubSource())
    count = writer.write_scoped_csv(
        scope=ConsoleConversationScope(
            app_id="app-1", tenant_id="tenant-1", app_mode=AppMode.COMPLETION, timezone="UTC"
        ),
        filters=ConsoleConversationLogFilters(
            keyword=None, start=None, end=None, annotation_status="all", sort_by="-created_at"
        ),
        output=output,
    )

    assert count == 1
    rendered = output.getvalue()
    # Output must be strictly UTF-8 encodable for writing to disk/object storage.
    rendered.encode("utf-8")
    rows = list(csv.DictReader(StringIO(rendered.removeprefix("\ufeff"))))
    assert json.loads(rows[0]["user_input"]) == {"prompt": "bad\ud800text", "zh": "你好"}
