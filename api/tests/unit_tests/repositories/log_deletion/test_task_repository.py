"""SQLAlchemy repository tests for durable per-application log-deletion tasks."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from psycopg2.errors import DeadlockDetected, NotNullViolation, QueryCanceled, SerializationFailure, UniqueViolation
from psycopg2.extensions import Diagnostics
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from domain.log_deletion import (
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from models.log_deletion import AppLogDeletionTask
from repositories.log_deletion import (
    SQLAlchemyLogDeletionTaskRepository,
    lock_active_log_deletion_task_in_session,
    record_log_deletion_batch_progress_in_session,
)
from services.log_deletion.errors import (
    LogDeletionRetryableError,
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
)

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_OTHER_TENANT_ID = "99999999-9999-9999-9999-999999999999"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_OTHER_APP_ID = "33333333-3333-3333-3333-333333333333"
_ACCOUNT_ID = "44444444-4444-4444-4444-444444444444"


def _make_workflow_task(*, app_id: str = _APP_ID, now: datetime, tenant_id: str = _TENANT_ID) -> LogDeletionTaskAgg:
    return LogDeletionTaskAgg.create(
        task_id=str(uuid4()),
        tenant_id=tenant_id,
        app_id=app_id,
        requested_by=_ACCOUNT_ID,
        filters=WorkflowLogDeletionFilters(
            created_at_after=datetime(2026, 1, 1, 0, 0, 0),
            created_at_before=datetime(2026, 6, 1, 0, 0, 0),
            status=WorkflowTerminalStatus.SUCCEEDED,
            end_user_ids=(str(uuid4()),),
        ),
        now=now,
        estimated_count=42,
    )


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (OperationalError(None, None, DeadlockDetected()), LogDeletionRetryableError),
        (OperationalError(None, None, SerializationFailure()), LogDeletionRetryableError),
        (OperationalError(None, None, PyMySQLOperationalError(1205, "timeout")), LogDeletionRetryableError),
        (OperationalError(None, None, PyMySQLOperationalError(1213, "deadlock")), LogDeletionRetryableError),
        (DBAPIError("sensitive SQL", None, OSError(), connection_invalidated=True), LogDeletionRetryableError),
        (SQLAlchemyTimeoutError("pool timeout"), LogDeletionRetryableError),
        (OperationalError(None, None, PyMySQLOperationalError(1045, "access denied")), OperationalError),
        (OperationalError(None, None, PyMySQLOperationalError(3024, "statement timeout")), OperationalError),
        (OperationalError(None, None, QueryCanceled()), OperationalError),
        (IntegrityError(None, None, ValueError()), IntegrityError),
    ],
)
def test_prepare_next_batch_only_translates_transient_database_errors(
    sqlite_session_factory: sessionmaker[Session], error: Exception, expected: type[Exception]
) -> None:
    """Expose a safe retry message on transient failures and propagate other database failures unchanged."""
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)

    @event.listens_for(sqlite_session_factory, "do_orm_execute")
    def fail_query(_state: ORMExecuteState) -> None:
        """Fail the batch preparation query with the given driver error."""
        raise error

    with pytest.raises(expected) as caught:
        repo.prepare_next_batch(task_id=str(uuid4()), claim_token="worker", now=datetime(2026, 6, 1))
    if isinstance(caught.value, LogDeletionRetryableError):
        assert str(caught.value) == "Temporary database error during log deletion."
        assert caught.value.__cause__ is error
    else:
        assert caught.value is error


# spec: app-log-deletion/a-second-submission-conflicts-with-active-work
def test_create_enforces_single_active_task_per_app_and_preserves_history(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)

    first = repo.create(_make_workflow_task(now=t0))
    loaded = repo.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=first.id)
    assert loaded is not None
    assert loaded.id == first.id
    assert loaded.requested_by == _ACCOUNT_ID
    assert loaded.filters == first.filters
    assert loaded.estimated_count == 42

    # Tenant & app scoping isolate reads.
    assert repo.get(tenant_id=_OTHER_TENANT_ID, app_id=_APP_ID, task_id=first.id) is None
    assert repo.get(tenant_id=_TENANT_ID, app_id=_OTHER_APP_ID, task_id=first.id) is None

    # Concurrent active task on same app is rejected.
    with pytest.raises(LogDeletionTaskInProgressError):
        repo.create(_make_workflow_task(now=t0 + timedelta(seconds=1)))

    # Concurrent active task on a different app in the same workspace is allowed.
    other = repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=t0 + timedelta(seconds=2)))
    assert other.app_id == _OTHER_APP_ID

    # Completing the first task allows a subsequent task for the same app and retains audit history.
    claimed = repo.claim_next_for_task(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        task_id=first.id,
        claim_token="lease-1",
        now=t0 + timedelta(seconds=3),
        lease_duration=timedelta(seconds=60),
        max_attempts=3,
    )
    assert claimed is not None
    completed = repo.complete(task_id=first.id, claim_token="lease-1", now=t0 + timedelta(seconds=4))
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED

    # An ID collision with completed history must surface as an integrity error.
    with pytest.raises(IntegrityError):
        repo.create(first)

    second = repo.create(_make_workflow_task(now=t0 + timedelta(seconds=5)))
    latest = repo.get_latest(tenant_id=_TENANT_ID, app_id=_APP_ID)
    assert latest is not None
    assert latest.id == second.id
    assert repo.get_latest(tenant_id=_TENANT_ID, app_id=_APP_ID, log_kind=LogDeletionKind.CONVERSATION) is None

    page_items, total = repo.list_for_app(tenant_id=_TENANT_ID, app_id=_APP_ID, page=1, limit=1)
    assert total == 2
    assert len(page_items) == 1
    assert page_items[0].id == second.id


# spec: app-log-deletion/a-second-submission-conflicts-with-active-work
def test_create_uses_postgres_constraint_even_if_the_winning_task_already_ended(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Classify the failed insert even when the active task changes before rollback completes."""

    class ActiveTaskDiagnostics(Diagnostics):
        constraint_name = "uq_app_log_deletion_active_app"

    class ActiveTaskViolation(UniqueViolation):
        diag = ActiveTaskDiagnostics(UniqueViolation())

    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    now = datetime(2026, 6, 1)
    first = repo.create(_make_workflow_task(now=now))
    repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=first.id, now=now)
    repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=now))
    errors = iter((ActiveTaskViolation(), UniqueViolation(), NotNullViolation()))

    @event.listens_for(sqlite_session_factory, "before_flush")
    def fail_insert(_session: Session, _context: object, _instances: object) -> None:
        raise IntegrityError(None, None, next(errors))

    with pytest.raises(LogDeletionTaskInProgressError):
        repo.create(_make_workflow_task(now=now))

    # An active task must not mask different integrity failures for its app.
    for expected in (UniqueViolation, NotNullViolation):
        with pytest.raises(IntegrityError) as caught:
            repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=now))
        assert isinstance(caught.value.orig, expected)


def test_claim_progress_cancel_and_max_attempts_exhaustion(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    conv_task = LogDeletionTaskAgg.create(
        task_id=str(uuid4()),
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        requested_by=_ACCOUNT_ID,
        filters=ConversationLogDeletionFilters(
            start=datetime(2026, 1, 1),
            end=datetime(2026, 6, 1),
            annotation_status=ConversationAnnotationFilter.ALL,
        ),
        now=t0,
    )
    repo.create(conv_task)

    # Missing task on cancel raises not found.
    with pytest.raises(LogDeletionTaskNotFoundError):
        repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=str(uuid4()), now=t0)

    claimed = repo.claim_next_for_task(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        task_id=conv_task.id,
        claim_token="lease-a",
        now=t0 + timedelta(seconds=1),
        lease_duration=timedelta(seconds=30),
        max_attempts=2,
    )
    assert claimed is not None
    assert claimed.attempt == 1

    # Live lease prevents second claim.
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=conv_task.id,
            claim_token="lease-b",
            now=t0 + timedelta(seconds=10),
            lease_duration=timedelta(seconds=30),
            max_attempts=2,
        )
        is None
    )

    # Concurrent cancel marks cancel_requested while processing.
    canceling = repo.request_cancel(
        tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=conv_task.id, now=t0 + timedelta(seconds=11)
    )
    assert canceling.status is LogDeletionStatus.PROCESSING
    assert canceling.cancel_requested is True

    # Progress update sees cancel_requested=True and rejects wrong lease.
    with sqlite_session_factory.begin() as session:
        assert (
            record_log_deletion_batch_progress_in_session(
                session,
                task_id=conv_task.id,
                claim_token="wrong-lease",
                deleted_logs=2,
                deleted_rows=6,
                skipped=0,
                now=t0 + timedelta(seconds=12),
                lease_duration=timedelta(seconds=30),
            )
            is None
        )
        refreshed = record_log_deletion_batch_progress_in_session(
            session,
            task_id=conv_task.id,
            claim_token="lease-a",
            deleted_logs=2,
            deleted_rows=6,
            skipped=1,
            next_cursor="2026-05-01T00:00:00|conv-2",
            now=t0 + timedelta(seconds=12),
            lease_duration=timedelta(seconds=30),
        )
    assert refreshed is not None
    assert refreshed.cancel_requested is True
    assert refreshed.last_cursor == "2026-05-01T00:00:00|conv-2"
    assert (refreshed.deleted_log_count, refreshed.deleted_row_count, refreshed.skipped_count) == (2, 6, 1)

    # Calling complete() while cancel_requested=True atomically transitions to CANCELED.
    finished = repo.complete(task_id=conv_task.id, claim_token="lease-a", now=t0 + timedelta(seconds=13))
    assert finished is not None
    assert finished.status is LogDeletionStatus.CANCELED

    with pytest.raises(LogDeletionTaskNotCancelableAppError):
        repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=conv_task.id, now=t0 + timedelta(seconds=14))

    # Exhausting max_attempts on stale claim marks task failed cleanly.
    exhausted = repo.create(_make_workflow_task(now=t0 + timedelta(seconds=20)))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=exhausted.id,
            claim_token="l1",
            now=t0 + timedelta(seconds=21),
            lease_duration=timedelta(seconds=10),
            max_attempts=1,
        )
        is not None
    )
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=exhausted.id,
            claim_token="l2",
            now=t0 + timedelta(seconds=40),
            lease_duration=timedelta(seconds=10),
            max_attempts=1,
        )
        is None
    )
    failed = repo.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=exhausted.id)
    assert failed is not None
    assert failed.status is LogDeletionStatus.FAILED
    assert failed.error_code == "max_attempts_exceeded"


def test_list_recoverable_tasks_returns_only_stalled_pending_and_expired_processing(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """An older backlog must not hide a lost worker or wake a busy workspace."""
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)

    old_pending = repo.create(_make_workflow_task(app_id=_APP_ID, now=t0))
    repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=t0 + timedelta(seconds=90)))
    third_app_id = "66666666-6666-6666-6666-666666666666"
    expired_processing = repo.create(
        _make_workflow_task(tenant_id=_OTHER_TENANT_ID, app_id=third_app_id, now=t0 + timedelta(seconds=1))
    )
    fourth_app_id = "77777777-7777-7777-7777-777777777777"
    busy_tenant = str(uuid4())
    live_processing = repo.create(_make_workflow_task(tenant_id=busy_tenant, app_id=fourth_app_id, now=t0))
    queued = repo.create(_make_workflow_task(tenant_id=busy_tenant, app_id=str(uuid4()), now=t0 + timedelta(seconds=2)))

    assert (
        repo.claim_next_for_task(
            tenant_id=_OTHER_TENANT_ID,
            app_id=third_app_id,
            task_id=expired_processing.id,
            claim_token="stale",
            now=t0 + timedelta(seconds=1),
            lease_duration=timedelta(seconds=30),
            max_attempts=3,
        )
        is not None
    )
    assert (
        repo.claim_next_for_task(
            tenant_id=busy_tenant,
            app_id=fourth_app_id,
            task_id=live_processing.id,
            claim_token="live",
            now=t0 + timedelta(seconds=95),
            lease_duration=timedelta(seconds=60),
            max_attempts=3,
        )
        is not None
    )

    now = t0 + timedelta(seconds=100)
    grace = timedelta(seconds=60)
    [first] = repo.list_recoverable_tasks(now=now, pending_grace=grace, limit=1)
    assert first.id == expired_processing.id
    recoverable = repo.list_recoverable_tasks(now=now, pending_grace=grace, limit=10)
    assert [task.id for task in recoverable] == [expired_processing.id, old_pending.id]

    repo.complete(task_id=live_processing.id, claim_token="live", now=now)
    recoverable = repo.list_recoverable_tasks(now=now, pending_grace=grace, limit=10)
    assert [task.id for task in recoverable] == [expired_processing.id, old_pending.id, queued.id]

    # Verify log_kind filtering on list_for_app works cleanly.
    wf_items, wf_total = repo.list_for_app(
        tenant_id=_TENANT_ID, app_id=_APP_ID, log_kind=LogDeletionKind.WORKFLOW, page=1, limit=10
    )
    assert wf_total == 1
    assert wf_items[0].id == old_pending.id
    conv_items, conv_total = repo.list_for_app(
        tenant_id=_TENANT_ID, app_id=_APP_ID, log_kind=LogDeletionKind.CONVERSATION, page=1, limit=10
    )
    assert conv_total == 0
    assert conv_items == ()


def test_prepare_next_batch_in_session_progress_and_atomic_exhausted_fail(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    task = repo.create(_make_workflow_task(now=t0))

    claimed = repo.claim_next_for_task(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        task_id=task.id,
        claim_token="lease-1",
        now=t0 + timedelta(seconds=1),
        lease_duration=timedelta(seconds=30),
        max_attempts=1,
    )
    assert claimed is not None

    # Wrong claim token fails pre-batch verification.
    assert repo.prepare_next_batch(task_id=task.id, claim_token="stale", now=t0 + timedelta(seconds=2)) is None

    # Active owner gets fresh processing aggregate and can persist progress + cursor in the caller's DB session.
    ready = repo.prepare_next_batch(task_id=task.id, claim_token="lease-1", now=t0 + timedelta(seconds=2))
    assert ready is not None
    assert ready.status is LogDeletionStatus.PROCESSING
    with sqlite_session_factory.begin() as session:
        progressed = record_log_deletion_batch_progress_in_session(
            session,
            task_id=task.id,
            claim_token="lease-1",
            deleted_logs=4,
            deleted_rows=8,
            skipped=1,
            next_cursor="2026-05-01T00:00:00|run-4",
            now=t0 + timedelta(seconds=10),
            lease_duration=timedelta(seconds=60),
        )
    assert progressed is not None
    assert progressed.last_cursor == "2026-05-01T00:00:00|run-4"

    # Renewed lease (expires at t0 + 70s) prevents fail_if_expired_and_exhausted from killing the healthy task.
    assert (
        repo.fail_if_expired_and_exhausted(
            task_id=task.id,
            now=t0 + timedelta(seconds=40),
            max_attempts=1,
            error_code="max_attempts_exceeded",
            error_message="exhausted",
        )
        is None
    )

    # Once lease actually expires, fail_if_expired_and_exhausted atomically transitions it to FAILED.
    failed = repo.fail_if_expired_and_exhausted(
        task_id=task.id,
        now=t0 + timedelta(seconds=75),
        max_attempts=1,
        error_code="max_attempts_exceeded",
        error_message="exhausted",
    )
    assert failed is not None
    assert failed.status is LogDeletionStatus.FAILED

    # prepare_next_batch atomically cancels when cancel_requested was written after claim.
    task2 = repo.create(_make_workflow_task(now=t0 + timedelta(seconds=80)))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task2.id,
            claim_token="lease-2",
            now=t0 + timedelta(seconds=81),
            lease_duration=timedelta(seconds=30),
            max_attempts=3,
        )
        is not None
    )
    repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task2.id, now=t0 + timedelta(seconds=82))
    canceled = repo.prepare_next_batch(task_id=task2.id, claim_token="lease-2", now=t0 + timedelta(seconds=83))
    assert canceled is not None
    assert canceled.status is LogDeletionStatus.CANCELED


def test_in_session_progress_refreshes_stale_identity_map_after_lease_takeover(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    task = repo.create(_make_workflow_task(now=t0))

    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task.id,
            claim_token="old-worker",
            now=t0 + timedelta(seconds=1),
            lease_duration=timedelta(seconds=30),
            max_attempts=3,
        )
        is not None
    )

    # Preload the task row into an open session's identity map with the old claim token.
    with sqlite_session_factory() as stale_session:
        cached = stale_session.get(AppLogDeletionTask, task.id)
        assert cached is not None
        assert cached.claim_token == "old-worker"

        # Another worker takes over after lease expiry and commits newer counts + cursor.
        reclaimed = repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task.id,
            claim_token="new-worker",
            now=t0 + timedelta(seconds=45),
            lease_duration=timedelta(seconds=60),
            max_attempts=3,
        )
        assert reclaimed is not None
        with sqlite_session_factory.begin() as worker_session:
            assert (
                record_log_deletion_batch_progress_in_session(
                    worker_session,
                    task_id=task.id,
                    claim_token="new-worker",
                    deleted_logs=5,
                    deleted_rows=10,
                    skipped=1,
                    next_cursor="c-new",
                    now=t0 + timedelta(seconds=50),
                    lease_duration=timedelta(seconds=60),
                )
                is not None
            )

        # Even in the session with the stale cached ORM row, populate_existing=True reloads
        # the new claim token and rejects the stale worker so its batch rolls back cleanly.
        rejected = record_log_deletion_batch_progress_in_session(
            stale_session,
            task_id=task.id,
            claim_token="old-worker",
            deleted_logs=99,
            deleted_rows=99,
            skipped=0,
            next_cursor="c-stale",
            now=t0 + timedelta(seconds=55),
            lease_duration=timedelta(seconds=60),
        )
        assert rejected is None
        stale_session.rollback()

    # A delayed worker cannot finalize, cancel or release a replacement worker's lease.
    for transition in (repo.complete, repo.finish_canceled, repo.release_for_retry):
        assert transition(task_id=task.id, claim_token="old-worker", now=t0 + timedelta(seconds=56)) is None

    after = repo.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.id)
    assert after is not None
    assert after.claim_token == "new-worker"
    assert (after.deleted_log_count, after.deleted_row_count, after.skipped_count) == (5, 10, 1)
    assert after.last_cursor == "c-new"


def test_missing_task_cannot_be_checkpointed_or_finalized_by_a_delayed_worker(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A delivery or recovery scan for a missing ID cannot affect a replacement task for the same app."""
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    now = datetime(2026, 6, 1)
    current = repo.create(_make_workflow_task(now=now))
    missing = str(uuid4())
    with sqlite_session_factory.begin() as session:
        assert lock_active_log_deletion_task_in_session(session, task_id=missing, claim_token="old") is None
        assert (
            record_log_deletion_batch_progress_in_session(
                session,
                task_id=missing,
                claim_token="old",
                deleted_logs=1,
                deleted_rows=2,
                skipped=0,
                now=now,
                lease_duration=timedelta(seconds=30),
            )
            is None
        )

    for transition in (repo.prepare_next_batch, repo.complete, repo.finish_canceled, repo.release_for_retry):
        assert transition(task_id=missing, claim_token="old", now=now) is None
    assert repo.fail(task_id=missing, claim_token="old", error_code="failure", error_message="failed", now=now) is None
    assert (
        repo.fail_if_expired_and_exhausted(
            task_id=missing, max_attempts=1, error_code="exhausted", error_message="expired", now=now
        )
        is None
    )
    assert repo.list_for_app(tenant_id=_TENANT_ID, app_id=_APP_ID, page=1, limit=10) == ((current,), 1)


def test_failure_and_exhaustion_paths_prioritize_persisted_cancel_request(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)

    # 1. fail() while cancel_requested=True atomically marks CANCELED and preserves counts.
    task1 = repo.create(_make_workflow_task(app_id=_APP_ID, now=t0))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task1.id,
            claim_token="l1",
            now=t0 + timedelta(seconds=1),
            lease_duration=timedelta(seconds=30),
            max_attempts=2,
        )
        is not None
    )
    with sqlite_session_factory.begin() as session:
        record_log_deletion_batch_progress_in_session(
            session,
            task_id=task1.id,
            claim_token="l1",
            deleted_logs=4,
            deleted_rows=4,
            skipped=0,
            next_cursor="c-1",
            now=t0 + timedelta(seconds=2),
            lease_duration=timedelta(seconds=30),
        )
    repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task1.id, now=t0 + timedelta(seconds=3))
    canceled1 = repo.fail(
        task_id=task1.id,
        claim_token="l1",
        error_code="boom",
        error_message="boom",
        now=t0 + timedelta(seconds=4),
    )
    assert canceled1 is not None
    assert canceled1.status is LogDeletionStatus.CANCELED
    assert canceled1.deleted_log_count == 4
    assert canceled1.error_code is None

    # 2. Expired exhausted recovery (fail_if_expired_and_exhausted) prioritizes CANCELED over FAILED.
    task2 = repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=t0 + timedelta(seconds=10)))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_OTHER_APP_ID,
            task_id=task2.id,
            claim_token="l2",
            now=t0 + timedelta(seconds=11),
            lease_duration=timedelta(seconds=20),
            max_attempts=1,
        )
        is not None
    )
    repo.request_cancel(tenant_id=_TENANT_ID, app_id=_OTHER_APP_ID, task_id=task2.id, now=t0 + timedelta(seconds=12))
    canceled2 = repo.fail_if_expired_and_exhausted(
        task_id=task2.id,
        now=t0 + timedelta(seconds=40),
        max_attempts=1,
        error_code="max_attempts_exceeded",
        error_message="exhausted",
    )
    assert canceled2 is not None
    assert canceled2.status is LogDeletionStatus.CANCELED
    assert canceled2.error_code is None

    # 3. Exhausted claim_next_for_task also prioritizes CANCELED over FAILED.
    task3 = repo.create(_make_workflow_task(app_id=_APP_ID, now=t0 + timedelta(seconds=50)))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task3.id,
            claim_token="l3",
            now=t0 + timedelta(seconds=51),
            lease_duration=timedelta(seconds=10),
            max_attempts=1,
        )
        is not None
    )
    repo.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task3.id, now=t0 + timedelta(seconds=52))
    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            task_id=task3.id,
            claim_token="l4",
            now=t0 + timedelta(seconds=70),
            lease_duration=timedelta(seconds=10),
            max_attempts=1,
        )
        is None
    )
    loaded3 = repo.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task3.id)
    assert loaded3 is not None
    assert loaded3.status is LogDeletionStatus.CANCELED
    assert loaded3.error_code is None
