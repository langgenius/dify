import datetime
import json
import logging
from collections.abc import Callable, Generator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from typing import NoReturn, override

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql import Executable, Select

from enums import CloudPlan, DeploymentEdition
from extensions.ext_storage import Storage
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import FileTransferMethod, FileType
from models.account import Tenant
from models.enums import (
    ConversationFromSource,
    ConversationStatus,
    CreatorUserRole,
    FeedbackFromSource,
    FeedbackRating,
    MessageChainType,
    WorkflowRunTriggeredFrom,
)
from models.model import (
    App,
    AppAnnotationHitHistory,
    AppMode,
    Conversation,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
)
from models.web import SavedMessage
from models.workflow import (
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from services import clear_free_plan_tenant_expired_logs as service_module
from services.clear_free_plan_tenant_expired_logs import ClearFreePlanTenantExpiredLogs, MessageRelatedRecord


@pytest.fixture(autouse=True)
def _community_edition(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)


REAL_DATETIME = datetime.datetime
SQLITE_MODELS = (
    Tenant,
    App,
    Conversation,
    Message,
    MessageFeedback,
    MessageFile,
    MessageAnnotation,
    MessageChain,
    MessageAgentThought,
    AppAnnotationHitHistory,
    SavedMessage,
    WorkflowAppLog,
)

pytestmark = [
    pytest.mark.usefixtures("sqlite_session"),
    pytest.mark.parametrize("sqlite_session", [SQLITE_MODELS], indirect=True),
]


def _create_tenant(
    tenant_id: str,
    *,
    created_at: datetime.datetime | None = None,
) -> Tenant:
    """Create a tenant with a stable ID and optional batch-selection timestamp."""
    tenant = Tenant(name=f"Tenant {tenant_id}")
    tenant.id = tenant_id
    if created_at is not None:
        tenant.created_at = created_at
    return tenant


def _create_app(app_id: str, tenant_id: str) -> App:
    """Create a persisted app used to scope cleanup queries by tenant."""
    return App(
        id=app_id,
        tenant_id=tenant_id,
        name=f"App {app_id}",
        description="",
        mode=AppMode.CHAT,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


def _create_conversation(
    conversation_id: str,
    app_id: str,
    *,
    updated_at: datetime.datetime,
) -> Conversation:
    """Create a conversation with the fields required by backup serialization."""
    conversation = Conversation(
        id=conversation_id,
        app_id=app_id,
        mode=AppMode.CHAT,
        name=f"Conversation {conversation_id}",
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.API,
        from_end_user_id="end-user-1",
    )
    conversation._inputs = {}
    conversation.updated_at = updated_at
    return conversation


def _create_message(
    message_id: str,
    app_id: str,
    conversation_id: str,
    *,
    created_at: datetime.datetime,
) -> Message:
    """Create a message with the fields required by backup serialization."""
    message = Message(
        id=message_id,
        app_id=app_id,
        conversation_id=conversation_id,
        query="question",
        message={"role": "user", "content": "question"},
        answer="answer",
        message_unit_price=Decimal("0.0001"),
        answer_unit_price=Decimal("0.0002"),
        currency="USD",
        from_source=ConversationFromSource.API,
    )
    message._inputs = {}
    message.created_at = created_at
    message.updated_at = created_at
    return message


def _create_workflow_app_log(
    log_id: str,
    tenant_id: str,
    app_id: str,
    *,
    created_at: datetime.datetime,
) -> WorkflowAppLog:
    """Create a workflow app log eligible for retention cleanup."""
    log = WorkflowAppLog(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id="workflow-1",
        workflow_run_id=f"run-{log_id}",
        created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )
    log.id = log_id
    log.created_at = created_at
    return log


def _create_workflow_node_execution(execution_id: str) -> WorkflowNodeExecutionModel:
    """Create a real mapped node execution returned by the repository boundary."""
    execution = WorkflowNodeExecutionModel(
        id=execution_id,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id="workflow-run-1",
        index=1,
        predecessor_node_id=None,
        node_execution_id=execution_id,
        node_id="node-1",
        node_type="start",
        title="Start",
        agent_workspace_binding_id=None,
        inputs="{}",
        process_data=None,
        outputs="{}",
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        error=None,
        elapsed_time=0.1,
        execution_metadata="{}",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=REAL_DATETIME(2026, 1, 1, 0, 0, 1),
    )
    execution.created_at = REAL_DATETIME(2026, 1, 1)
    return execution


def _create_workflow_run(run_id: str) -> WorkflowRun:
    """Create a real mapped workflow run returned by the repository boundary."""
    workflow_run = WorkflowRun(
        id=run_id,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED,
        outputs="{}",
        error=None,
        elapsed_time=0.1,
        total_tokens=0,
        total_steps=1,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=REAL_DATETIME(2026, 1, 1, 0, 0, 1),
        exceptions_count=0,
    )
    workflow_run.created_at = REAL_DATETIME(2026, 1, 1)
    return workflow_run


def _create_related_records(message_id: str) -> list[MessageRelatedRecord]:
    """Create one real row for every message-related table cleaned by the service."""
    return [
        MessageFeedback(
            app_id="app-1",
            conversation_id="conversation-1",
            message_id=message_id,
            rating=FeedbackRating.LIKE,
            from_source=FeedbackFromSource.USER,
        ),
        MessageFile(
            message_id=message_id,
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            created_by_role=CreatorUserRole.END_USER,
            created_by="end-user-1",
        ),
        MessageAnnotation(
            app_id="app-1",
            question="question",
            content="answer",
            account_id="account-1",
            message_id=message_id,
        ),
        MessageChain(message_id=message_id, type=MessageChainType.SYSTEM, input="input", output="output"),
        MessageAgentThought(
            message_id=message_id,
            position=1,
            created_by_role=CreatorUserRole.END_USER,
            created_by="end-user-1",
            tool_labels_str="{}",
            tool_meta_str="{}",
        ),
        AppAnnotationHitHistory(
            app_id="app-1",
            annotation_id="annotation-1",
            source="annotation",
            question="question",
            account_id="account-1",
            score=1.0,
            message_id=message_id,
            annotation_question="question",
            annotation_content="answer",
        ),
        SavedMessage(
            app_id="app-1",
            message_id=message_id,
            created_by_role=CreatorUserRole.END_USER,
            created_by="end-user-1",
        ),
    ]


class _RecordingStorage(Storage):
    def __init__(self, *, fail: bool = False) -> None:
        self.saved: list[tuple[str, bytes]] = []
        self.fail = fail

    @override
    def save(self, filename: str, data: bytes) -> None:
        if self.fail:
            raise RuntimeError("storage error")
        self.saved.append((filename, data))


def _clear_message_related_records(
    read_session: Session,
    engine: Engine,
    tenant_id: str,
    message_ids: list[str],
    storage_service: Storage,
    *,
    serialize_record: Callable[[object], bytes] | None = None,
) -> None:
    """Back up related records outside a transaction, then delete them in a short write transaction."""
    backups = ClearFreePlanTenantExpiredLogs._collect_message_related_backups(
        read_session, message_ids, serialize_record=serialize_record
    )
    read_session.commit()
    ClearFreePlanTenantExpiredLogs._save_message_related_backups(tenant_id, backups, storage_service)
    with Session(engine) as write_session, write_session.begin():
        ClearFreePlanTenantExpiredLogs._delete_message_related_backups(write_session, tenant_id, backups)


class TestClearFreePlanTenantExpiredLogs:
    """Exercise message-related cleanup through a caller-owned SQLite transaction."""

    def test_related_records_are_backed_up_and_deleted(
        self,
        sqlite_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        records = _create_related_records("msg-1")
        sqlite_session.add_all(records)
        sqlite_session.commit()
        record_keys = [(type(record), record.id) for record in records]
        storage = _RecordingStorage()

        _clear_message_related_records(sqlite_session, sqlite_engine, "tenant-123", ["msg-1"], storage)

        assert len(storage.saved) == len(records)
        backed_up_payloads = [json.loads(data) for _filename, data in storage.saved]
        assert all(payload for payload in backed_up_payloads)
        with Session(sqlite_engine) as verification_session:
            assert all(verification_session.get(model, record_id) is None for model, record_id in record_keys)

    def test_storage_failure_still_deletes_records(
        self,
        sqlite_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        record = MessageChain(message_id="msg-1", type=MessageChainType.SYSTEM, input="input", output="output")
        sqlite_session.add(record)
        sqlite_session.commit()
        storage = _RecordingStorage(fail=True)

        _clear_message_related_records(sqlite_session, sqlite_engine, "tenant-123", ["msg-1"], storage)

        with Session(sqlite_engine) as verification_session:
            assert verification_session.get(MessageChain, record.id) is None

    def test_serialization_failure_skips_backup_but_deletes_records(
        self,
        sqlite_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        record = SavedMessage(
            app_id="app-1",
            message_id="msg-1",
            created_by_role=CreatorUserRole.END_USER,
            created_by="end-user-1",
        )
        sqlite_session.add(record)
        sqlite_session.commit()
        storage = _RecordingStorage()

        def fail_serialization(_record: object) -> NoReturn:
            raise RuntimeError("serialization error")

        _clear_message_related_records(
            sqlite_session, sqlite_engine, "tenant-123", ["msg-1"], storage, serialize_record=fail_serialization
        )

        assert storage.saved == []
        with Session(sqlite_engine) as verification_session:
            assert verification_session.get(SavedMessage, record.id) is None

    def test_deletion_is_scoped_to_requested_message_ids(
        self,
        sqlite_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        target = MessageChain(message_id="msg-1", type=MessageChainType.SYSTEM, input="input", output="output")
        retained = MessageChain(message_id="msg-2", type=MessageChainType.SYSTEM, input="input", output="output")
        sqlite_session.add_all([target, retained])
        sqlite_session.commit()

        _clear_message_related_records(sqlite_session, sqlite_engine, "tenant-123", ["msg-1"], _RecordingStorage())

        with Session(sqlite_engine) as verification_session:
            assert verification_session.get(MessageChain, target.id) is None
            assert verification_session.get(MessageChain, retained.id) is not None


class _ImmediateFuture[T](Future[T]):
    """Run submitted test work synchronously while preserving the Future interface."""

    def __init__(self, fn: Callable[[], T]) -> None:
        super().__init__()
        self._fn = fn

    @override
    def result(self, timeout: float | None = None) -> T:
        return self._fn()


class _ImmediateExecutor(ThreadPoolExecutor):
    """Deterministic ThreadPoolExecutor replacement for orchestration tests."""

    @override
    def submit[**P, T](self, fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        def run() -> T:
            return fn(*args, **kwargs)

        return _ImmediateFuture(run)


def _configure_process_boundaries() -> _ImmediateExecutor:
    """Make thread scheduling deterministic for orchestration tests."""
    return _ImmediateExecutor()


@contextmanager
def _recorded_interval_counts(sqlite_engine: Engine) -> Generator[list[str]]:
    """Collect the tenant counts that choose the size of each batch interval."""
    interval_counts: list[str] = []

    def record_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "count(tenants.id)" in statement.lower() and "between" in statement.lower():
            interval_counts.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record_statement)
    try:
        yield interval_counts
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_statement)


def test_process_tenant_processes_and_persists_all_batches(
    sqlite_session: Session,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    flask_app = service_module.Flask("test-app")
    old = REAL_DATETIME.now() - datetime.timedelta(days=30)
    recent = REAL_DATETIME.now()
    sqlite_session.add_all(
        [
            _create_app("app-1", "tenant-1"),
            _create_app("app-2", "tenant-2"),
            _create_conversation("conversation-old", "app-1", updated_at=old),
            _create_conversation("conversation-recent", "app-1", updated_at=recent),
            _create_conversation("conversation-other", "app-2", updated_at=old),
            _create_message("message-old", "app-1", "conversation-old", created_at=old),
            _create_message("message-recent", "app-1", "conversation-recent", created_at=recent),
            _create_message("message-other", "app-2", "conversation-other", created_at=old),
            _create_workflow_app_log("log-old", "tenant-1", "app-1", created_at=old),
            _create_workflow_app_log("log-recent", "tenant-1", "app-1", created_at=recent),
            _create_workflow_app_log("log-other", "tenant-2", "app-2", created_at=old),
        ]
    )
    sqlite_session.commit()
    storage = _RecordingStorage()

    node_execution = _create_workflow_node_execution("node-execution-1")
    node_execution.created_at = old
    workflow_run = _create_workflow_run("workflow-run-1")
    workflow_run.created_at = old
    sqlite_session.add_all([node_execution, workflow_run])
    sqlite_session.commit()
    with _guard_workflow_batch_reads(sqlite_engine) as batch_reads:
        ClearFreePlanTenantExpiredLogs.process_tenant(
            flask_app,
            "tenant-1",
            days=7,
            batch=1,
            session_factory=sqlite_session_factory,
            storage_service=storage,
        )

    assert batch_reads == {WorkflowNodeExecutionModel.__tablename__: 2, WorkflowRun.__tablename__: 2}
    assert len(storage.saved) == 5
    with Session(sqlite_engine) as verification_session:
        assert verification_session.get(WorkflowNodeExecutionModel, "node-execution-1") is None
        assert verification_session.get(WorkflowRun, "workflow-run-1") is None
        assert verification_session.get(Message, "message-old") is None
        assert verification_session.get(Conversation, "conversation-old") is None
        assert verification_session.get(WorkflowAppLog, "log-old") is None
        assert verification_session.get(Message, "message-recent") is not None
        assert verification_session.get(Message, "message-other") is not None
        assert verification_session.get(Conversation, "conversation-recent") is not None
        assert verification_session.get(Conversation, "conversation-other") is not None
        assert verification_session.get(WorkflowAppLog, "log-recent") is not None
        assert verification_session.get(WorkflowAppLog, "log-other") is not None


def test_process_tenant_backs_up_related_records_created_during_upload(
    sqlite_session: Session,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    flask_app = service_module.Flask("test-app")
    old = REAL_DATETIME(2023, 4, 3, 10, 0, 0) - datetime.timedelta(days=30)
    sqlite_session.add_all(
        [
            _create_app("app-1", "tenant-1"),
            _create_conversation("conversation-1", "app-1", updated_at=old),
            _create_message("message-1", "app-1", "conversation-1", created_at=old),
        ]
    )
    sqlite_session.commit()

    class _ConcurrentFeedbackStorage(Storage):
        def __init__(self) -> None:
            self.saved: list[tuple[str, bytes]] = []
            self.added = False

        @override
        def save(self, filename: str, data: bytes) -> None:
            self.saved.append((filename, data))
            if "/messages/" in filename and not self.added:
                with Session(sqlite_engine) as concurrent_session, concurrent_session.begin():
                    concurrent_session.add(
                        MessageFeedback(
                            app_id="app-1",
                            conversation_id="conversation-1",
                            message_id="message-1",
                            rating=FeedbackRating.LIKE,
                            from_source=FeedbackFromSource.USER,
                        )
                    )
                self.added = True

    storage = _ConcurrentFeedbackStorage()

    ClearFreePlanTenantExpiredLogs.process_tenant(
        flask_app,
        "tenant-1",
        days=7,
        batch=10,
        session_factory=sqlite_session_factory,
        storage_service=storage,
        now=lambda: REAL_DATETIME(2023, 4, 3, 10, 0, 0),
    )

    assert any("/message_feedbacks/" in filename for filename, _data in storage.saved)
    with Session(sqlite_engine) as verification_session:
        assert verification_session.get(Message, "message-1") is None
        assert verification_session.scalar(select(func.count()).select_from(MessageFeedback)) == 0


def test_serialize_record_falls_back_to_table_columns() -> None:
    record = _create_workflow_node_execution("node-execution-1")

    serialized = ClearFreePlanTenantExpiredLogs._serialize_record(record)

    assert serialized["id"] == "node-execution-1"
    assert serialized["node_id"] == "node-1"
    assert set(serialized) == {column.name for column in WorkflowNodeExecutionModel.__table__.columns}


def test_process_with_tenant_ids_filters_by_plan_and_logs_errors(
    caplog: pytest.LogCaptureFixture,
    sqlite_session: Session,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    old = REAL_DATETIME.now() - datetime.timedelta(days=30)
    recent = REAL_DATETIME.now()
    sqlite_session.add_all(
        [
            _create_tenant("tenant-sandbox"),
            _create_tenant("tenant-paid"),
            _create_tenant("tenant-fail"),
            _create_app("app-sandbox", "tenant-sandbox"),
            _create_app("app-paid", "tenant-paid"),
            _create_conversation("conv-sandbox", "app-sandbox", updated_at=recent),
            _create_conversation("conv-paid", "app-paid", updated_at=recent),
            _create_message("msg-sandbox-old", "app-sandbox", "conv-sandbox", created_at=old),
            _create_message("msg-paid-old", "app-paid", "conv-paid", created_at=old),
        ]
    )
    sqlite_session.commit()
    executor = _configure_process_boundaries()
    storage = _RecordingStorage()

    def fake_get_workspace_plan(tenant_id: str) -> CloudPlan:
        if tenant_id == "tenant-sandbox":
            return CloudPlan.SANDBOX
        if tenant_id == "tenant-fail":
            raise RuntimeError("billing failure")
        return CloudPlan.TEAM

    flask_app = service_module.Flask("test-app")
    with caplog.at_level(logging.ERROR, logger=service_module.logger.name):
        ClearFreePlanTenantExpiredLogs.process(
            days=7,
            batch=10,
            tenant_ids=["tenant-sandbox", "tenant-paid", "tenant-fail"],
            session_factory=sqlite_session_factory,
            storage_service=storage,
            flask_app=flask_app,
            executor=executor,
            plan_lookup=fake_get_workspace_plan,
        )

    assert "Failed to process tenant tenant-fail" in caplog.messages
    assert "Failed to process tenant tenant-sandbox" not in caplog.messages
    with Session(sqlite_engine) as verification_session:
        assert verification_session.get(Message, "msg-sandbox-old") is None
        assert verification_session.get(Message, "msg-paid-old") is not None


def test_process_without_tenant_ids_batches_and_scales_interval(
    sqlite_session: Session,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    started_at = REAL_DATETIME(2023, 4, 3, 8, 59, 24)
    fixed_now = started_at + datetime.timedelta(hours=2)
    old = fixed_now - datetime.timedelta(days=30)
    recent = fixed_now
    selected_tenants = [
        _create_tenant("tenant-a", created_at=started_at + datetime.timedelta(minutes=30)),
        _create_tenant("tenant-b", created_at=started_at + datetime.timedelta(hours=1)),
    ]
    future_tenants = [
        _create_tenant(f"future-{index}", created_at=started_at + datetime.timedelta(hours=4)) for index in range(100)
    ]
    sqlite_session.add_all(
        [
            *selected_tenants,
            *future_tenants,
            _create_app("app-a", "tenant-a"),
            _create_app("app-b", "tenant-b"),
            _create_app("app-future", "future-0"),
            _create_conversation("conv-a", "app-a", updated_at=recent),
            _create_conversation("conv-b", "app-b", updated_at=recent),
            _create_conversation("conv-future", "app-future", updated_at=recent),
            _create_message("msg-a-old", "app-a", "conv-a", created_at=old),
            _create_message("msg-b-old", "app-b", "conv-b", created_at=old),
            _create_message("msg-future-old", "app-future", "conv-future", created_at=old),
        ]
    )
    sqlite_session.commit()

    executor = _configure_process_boundaries()
    storage = _RecordingStorage()
    flask_app = service_module.Flask("test-app")
    with _recorded_interval_counts(sqlite_engine) as interval_counts:
        ClearFreePlanTenantExpiredLogs.process(
            days=7,
            batch=10,
            tenant_ids=[],
            session_factory=sqlite_session_factory,
            storage_service=storage,
            flask_app=flask_app,
            executor=executor,
            now=lambda: fixed_now,
        )

    assert len(interval_counts) == 4
    with Session(sqlite_engine) as verification_session:
        assert verification_session.get(Message, "msg-a-old") is None
        assert verification_session.get(Message, "msg-b-old") is None
        assert verification_session.get(Message, "msg-future-old") is not None


def test_process_with_tenant_ids_emits_progress_every_100(
    capsys: pytest.CaptureFixture[str],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant_ids = [f"tenant-{index}" for index in range(100)]
    sqlite_session.add_all([_create_tenant(tenant_id) for tenant_id in tenant_ids])
    sqlite_session.commit()
    executor = _configure_process_boundaries()

    ClearFreePlanTenantExpiredLogs.process(
        days=7,
        batch=10,
        tenant_ids=tenant_ids,
        session_factory=sqlite_session_factory,
        storage_service=_RecordingStorage(),
        flask_app=service_module.Flask("test-app"),
        executor=executor,
    )

    assert "Processed 100 tenants" in capsys.readouterr().out


def test_process_without_tenant_ids_all_intervals_too_many_uses_min_interval(
    sqlite_session: Session,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    started_at = REAL_DATETIME(2023, 4, 3, 8, 59, 24)
    fixed_now = started_at + datetime.timedelta(minutes=30)
    old = fixed_now - datetime.timedelta(days=30)
    recent = fixed_now
    sqlite_session.add_all(
        [
            _create_tenant("tenant-in-range", created_at=started_at + datetime.timedelta(minutes=15)),
            _create_app("app-in-range", "tenant-in-range"),
            _create_conversation("conv-in-range", "app-in-range", updated_at=recent),
            _create_message("msg-in-range-old", "app-in-range", "conv-in-range", created_at=old),
            _create_app("app-later", "later-0"),
            _create_conversation("conv-later", "app-later", updated_at=recent),
            _create_message("msg-later-old", "app-later", "conv-later", created_at=old),
        ]
    )
    sqlite_session.add_all(
        [
            _create_tenant(f"later-{index}", created_at=started_at + datetime.timedelta(minutes=45))
            for index in range(100)
        ]
    )
    sqlite_session.commit()

    executor = _configure_process_boundaries()
    storage = _RecordingStorage()
    with _recorded_interval_counts(sqlite_engine) as interval_counts:
        ClearFreePlanTenantExpiredLogs.process(
            days=7,
            batch=10,
            tenant_ids=[],
            session_factory=sqlite_session_factory,
            storage_service=storage,
            flask_app=service_module.Flask("test-app"),
            executor=executor,
            now=lambda: fixed_now,
        )

    assert len(interval_counts) == 5
    with Session(sqlite_engine) as verification_session:
        assert verification_session.get(Message, "msg-in-range-old") is None
        assert verification_session.get(Message, "msg-later-old") is not None


@contextmanager
def _guard_workflow_batch_reads(sqlite_engine: Engine) -> Generator[dict[str, int]]:
    """Count the two workflow batch queries during one full-batch cleanup.

    The caller seeds one full batch per workflow table; the next read should
    find no records. Fail on a third read and always detach before verification.
    """
    workflow_tables = {
        WorkflowNodeExecutionModel.__tablename__: WorkflowNodeExecutionModel.__table__,
        WorkflowRun.__tablename__: WorkflowRun.__table__,
    }
    reads = dict.fromkeys(workflow_tables, 0)

    def count_workflow_reads(
        _connection: Connection,
        statement: Executable,
        _multiparams: Sequence[Mapping[str, object]],
        _params: Mapping[str, object],
        _execution_options: Mapping[str, object],
    ) -> None:
        if isinstance(statement, Select):
            tables = statement.get_final_froms()
            for name, table in workflow_tables.items():
                if any(source.is_derived_from(table) for source in tables):
                    reads[name] += 1
                    assert reads[name] <= 2, f"unexpected third cleanup batch SELECT from {name}"

    event.listen(sqlite_engine, "before_execute", count_workflow_reads)
    try:
        yield reads
    finally:
        event.remove(sqlite_engine, "before_execute", count_workflow_reads)
