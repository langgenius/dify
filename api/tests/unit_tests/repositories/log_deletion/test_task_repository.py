"""SQLAlchemy repository tests for durable per-application log-deletion tasks."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import (
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionActorType,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from repositories.log_deletion import (
    SQLAlchemyLogDeletionTaskRepository,
    record_log_deletion_batch_progress_in_session,
)
from services.log_deletion.errors import (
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
        actor_type=LogDeletionActorType.SERVICE_API_TOKEN,
        requested_by=_ACCOUNT_ID,
        filters=WorkflowLogDeletionFilters(
            created_at_after=datetime(2026, 1, 1, 0, 0, 0),
            created_at_before=datetime(2026, 6, 1, 0, 0, 0),
            status=WorkflowTerminalStatus.SUCCEEDED,
            end_user_session_ids=("user-1",),
        ),
        now=now,
        estimated_count=42,
    )


def test_create_enforces_single_active_task_per_app_and_preserves_history(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)

    first = repo.create(_make_workflow_task(now=t0))
    loaded = repo.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=first.id)
    assert loaded is not None
    assert loaded.id == first.id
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

    second = repo.create(_make_workflow_task(now=t0 + timedelta(seconds=5)))
    latest = repo.get_latest(tenant_id=_TENANT_ID, app_id=_APP_ID)
    assert latest is not None
    assert latest.id == second.id

    page_items, total = repo.list_for_app(tenant_id=_TENANT_ID, app_id=_APP_ID, page=1, limit=1)
    assert total == 2
    assert len(page_items) == 1
    assert page_items[0].id == second.id


def test_claim_progress_cancel_and_max_attempts_exhaustion(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    conv_task = LogDeletionTaskAgg.create(
        task_id=str(uuid4()),
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        actor_type=LogDeletionActorType.CONSOLE_ACCOUNT,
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
    assert (
        repo.record_batch_progress(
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
    refreshed = repo.record_batch_progress(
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

    # Calling complete() while cancel_requested=True is rejected; finalize_after_batches transitions to CANCELED.
    assert repo.complete(task_id=conv_task.id, claim_token="lease-a", now=t0 + timedelta(seconds=13)) is None
    finished = repo.finalize_after_batches(task_id=conv_task.id, claim_token="lease-a", now=t0 + timedelta(seconds=13))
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
    repo = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    t0 = datetime(2026, 6, 1, 10, 0, 0)

    old_pending = repo.create(_make_workflow_task(app_id=_APP_ID, now=t0))
    fresh_pending = repo.create(_make_workflow_task(app_id=_OTHER_APP_ID, now=t0 + timedelta(seconds=90)))
    third_app_id = "66666666-6666-6666-6666-666666666666"
    expired_processing = repo.create(_make_workflow_task(app_id=third_app_id, now=t0))
    fourth_app_id = "77777777-7777-7777-7777-777777777777"
    live_processing = repo.create(_make_workflow_task(app_id=fourth_app_id, now=t0))

    assert (
        repo.claim_next_for_task(
            tenant_id=_TENANT_ID,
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
            tenant_id=_TENANT_ID,
            app_id=fourth_app_id,
            task_id=live_processing.id,
            claim_token="live",
            now=t0 + timedelta(seconds=95),
            lease_duration=timedelta(seconds=60),
            max_attempts=3,
        )
        is not None
    )

    recoverable = repo.list_recoverable_tasks(
        now=t0 + timedelta(seconds=100),
        pending_grace=timedelta(seconds=60),
        limit=10,
    )
    recoverable_ids = [task.id for task in recoverable]
    assert old_pending.id in recoverable_ids
    assert expired_processing.id in recoverable_ids
    assert fresh_pending.id not in recoverable_ids
    assert live_processing.id not in recoverable_ids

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
