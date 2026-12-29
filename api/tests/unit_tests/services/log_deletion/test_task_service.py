"""Orchestration tests for LogDeletionTaskService, workspace FIFO queueing, cancellation, and recovery."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Never, override
from uuid import uuid4

import pytest
import redis
from redis.commands.core import Script
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from domain.log_deletion import (
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from extensions.ext_redis import RedisClientWrapper
from repositories.log_deletion import (
    SQLAlchemyLogDeletionTaskRepository,
    record_log_deletion_batch_progress_in_session,
)
from services.log_deletion import (
    CreateLogDeletionTaskCommand,
    LogDeletionBatchResult,
    LogDeletionExecutorNotConfiguredError,
    LogDeletionInvalidFilterAppError,
    LogDeletionRetryableError,
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
    LogDeletionTaskService,
    LogDeletionUnsupportedAppModeAppError,
)
from services.log_deletion.queue_adapters import RedisLogDeletionWorkspaceQueue, _decode_member, _encode_member

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_APP_1 = "22222222-2222-2222-2222-222222222222"
_APP_2 = "33333333-3333-3333-3333-333333333333"
_ACCOUNT_ID = "44444444-4444-4444-4444-444444444444"


@dataclass
class _SteppingClock:
    current: datetime

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> datetime:
        self.current += timedelta(seconds=seconds)
        return self.current


@dataclass
class _InMemoryWorkspaceQueue:
    queues: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    dispatched: dict[str, tuple[str, str]] = field(default_factory=dict)
    fail_operations: bool = False

    def enqueue(self, *, tenant_id: str, app_id: str, task_id: str) -> bool:
        if self.fail_operations:
            raise RuntimeError("redis down")
        items = self.queues.setdefault(tenant_id, [])
        entry = (app_id, task_id)
        if entry not in items:
            items.append(entry)
        return items[0] == entry

    def reserve_head(self, *, tenant_id: str) -> tuple[str, str] | None:
        if self.fail_operations:
            raise RuntimeError("redis down")
        items = self.queues.get(tenant_id)
        if not items or tenant_id in self.dispatched:
            return None
        self.dispatched[tenant_id] = items[0]
        return items[0]

    def release_and_peek_next(self, *, tenant_id: str, app_id: str, task_id: str) -> tuple[str, str] | None:
        if self.fail_operations:
            raise RuntimeError("redis down")
        entry = (app_id, task_id)
        items = self.queues.get(tenant_id, [])
        self.queues[tenant_id] = [item for item in items if item != entry]
        if self.dispatched.get(tenant_id) == entry:
            del self.dispatched[tenant_id]
        remaining = self.queues[tenant_id]
        if not remaining:
            self.queues.pop(tenant_id, None)
            return None
        return remaining[0]

    def release_dispatch_lease(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        if self.fail_operations:
            raise RuntimeError("redis down")
        if self.dispatched.get(tenant_id) == (app_id, task_id):
            self.dispatched.pop(tenant_id, None)


@dataclass(frozen=True, slots=True)
class _BatchSpec:
    deleted_logs: int
    deleted_rows: int
    skipped: int
    has_more: bool
    next_cursor: str | None = None
    on_before_commit: Callable[[str | None], None] | None = None
    on_after_commit: Callable[[str | None], None] | None = None
    upload_file_ids: tuple[str, ...] = ()
    tool_file_ids: tuple[str, ...] = ()


@dataclass
class _RecordingDispatcher:
    dispatched: list[tuple[str, str, str]] = field(default_factory=list)
    countdowns: list[int] = field(default_factory=list)
    fail_dispatch: bool = False

    def dispatch(self, *, tenant_id: str, app_id: str, task_id: str, countdown: int = 0) -> None:
        if self.fail_dispatch:
            raise RuntimeError("broker unavailable")
        self.dispatched.append((tenant_id, app_id, task_id))
        self.countdowns.append(countdown)


@dataclass
class _ScriptedDeleter:
    session_factory: sessionmaker[Session]
    steps: list[_BatchSpec | Exception | Callable[[str, str, str | None], _BatchSpec]]
    cursors_seen: list[str | None] = field(default_factory=list)
    cutoffs_seen: list[datetime] = field(default_factory=list)

    def delete_next_batch(
        self,
        *,
        task_id: str,
        claim_token: str,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        cutoff_at: datetime,
        submitted_at: datetime,
        after_cursor: str | None,
        clock: Callable[[], datetime],
        lease_duration: timedelta,
    ) -> LogDeletionBatchResult:
        del tenant_id, app_id, filters, submitted_at
        self.cursors_seen.append(after_cursor)
        self.cutoffs_seen.append(cutoff_at)
        assert self.steps, "Scripted deleter received more batch calls than expected"
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        spec = step(task_id, claim_token, after_cursor) if callable(step) else step
        if spec.on_before_commit is not None:
            spec.on_before_commit(after_cursor)
        with self.session_factory.begin() as session:
            updated = record_log_deletion_batch_progress_in_session(
                session,
                task_id=task_id,
                claim_token=claim_token,
                deleted_logs=spec.deleted_logs,
                deleted_rows=spec.deleted_rows,
                skipped=spec.skipped,
                next_cursor=spec.next_cursor,
                now=clock(),
                lease_duration=lease_duration,
            )
        if updated is not None and spec.on_after_commit is not None:
            spec.on_after_commit(after_cursor)
        return LogDeletionBatchResult(
            task=updated, has_more=spec.has_more, upload_file_ids=spec.upload_file_ids, tool_file_ids=spec.tool_file_ids
        )


def _workflow_command(*, app_id: str = _APP_1, app_mode: str = "workflow") -> CreateLogDeletionTaskCommand:
    return CreateLogDeletionTaskCommand(
        tenant_id=_TENANT_ID,
        app_id=app_id,
        app_mode=app_mode,
        log_kind=LogDeletionKind.WORKFLOW,
        requested_by=_ACCOUNT_ID,
        filters=WorkflowLogDeletionFilters(
            created_at_after=datetime(2026, 1, 1, 0, 0, 0),
            created_at_before=datetime(2026, 12, 31, 0, 0, 0),
            status=WorkflowTerminalStatus.SUCCEEDED,
        ),
    )


@pytest.mark.parametrize("initial_count", [0, 100])
def test_reclaim_files_every_five_commits_and_drain_an_empty_tail(
    sqlite_session_factory: sessionmaker[Session], initial_count: int
) -> None:
    """Count the first partial group after a split, deduplicate by kind and drain before completion."""
    calls = []
    initial = tuple(str(uuid4()) for _ in range(initial_count))
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(1, 1, 0, True, upload_file_ids=(*initial, "shared"), tool_file_ids=("tool",)),
            *[_BatchSpec(1, 1, 0, True, upload_file_ids=("shared",), tool_file_ids=("tool",)) for _ in range(4)],
            _BatchSpec(1, 1, 0, True, upload_file_ids=("last",)),
            _BatchSpec(0, 0, 1, False),
        ],
    )

    def reclaim(
        *,
        tenant_id: str,
        task_id: str,
        upload_file_ids: tuple[str, ...],
        tool_file_ids: tuple[str, ...],
        deadline: float,
    ) -> tuple[str, ...]:
        """Record the batch boundary at which the reclaimer receives the IDs."""
        del task_id, deadline
        calls.append((len(deleter.cursors_seen), tenant_id, upload_file_ids, tool_file_ids))
        return ()

    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=reclaim,
        clock=_SteppingClock(datetime(2026, 6, 1)),
    )
    task = service.create_task(_workflow_command())
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert (result.deleted_log_count, result.skipped_count) == (6, 1)
    expected = [(1, _TENANT_ID, tuple(sorted(initial)), ())] if initial else []
    assert calls == [*expected, (5, _TENANT_ID, ("shared",), ("tool",)), (7, _TENANT_ID, ("last",), ())]


@pytest.mark.parametrize(
    ("elapsed", "deadlines", "skipped"),
    [(0, [45, 45], 51), (95, [105], 151), (105, [], 251)],
)
def test_file_groups_share_time_left_before_lease_renewal(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    elapsed: int,
    deadlines: list[int],
    skipped: int,
) -> None:
    """A slow commit or blob delete limits this claim's checks without failing committed log batches."""
    start = datetime(2026, 6, 1)
    clock = _SteppingClock(start)
    monkeypatch.setattr("services.log_deletion.file_cleanup.monotonic", lambda: (clock() - start).total_seconds())
    uploads = tuple(str(uuid4()) for _ in range(250))
    later = str(uuid4())
    calls: list[float] = []

    def after_commit(_cursor: str | None) -> None:
        """Simulate time already spent before the worker receives committed IDs."""
        clock.advance(elapsed)

    def reclaim(
        *,
        tenant_id: str,
        task_id: str,
        upload_file_ids: tuple[str, ...],
        tool_file_ids: tuple[str, ...],
        deadline: float,
    ) -> tuple[str, ...]:
        """Simulate a successful metadata commit followed by a slow storage request."""
        assert tenant_id == _TENANT_ID
        assert task_id == task.task_id
        assert len(upload_file_ids) == 100
        assert not tool_file_ids
        calls.append(deadline)
        clock.advance(23)
        return upload_file_ids

    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(1, 1, 0, True, upload_file_ids=uploads, on_after_commit=after_commit),
            _BatchSpec(1, 1, 0, False, upload_file_ids=(later,)),
        ],
    )
    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=reclaim,
        clock=clock,
    )
    task = service.create_task(_workflow_command())
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert result.deleted_log_count == 2
    assert calls == deadlines
    assert f"skipped={skipped}" in caplog.text
    assert uploads[-1] in caplog.text
    assert later in caplog.text
    assert "status=failed" not in caplog.text


@pytest.mark.parametrize("timeout", [True, False])
def test_reclamation_failure_limits_one_claim_and_reports_candidates(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, timeout: bool
) -> None:
    """Split a large batch, stop only on timeout and keep later tasks independent of the failure."""
    uploads = tuple(str(uuid4()) for _ in range(99))
    first, second, later, fresh = (str(uuid4()) for _ in range(4))
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(1, 1, 0, True, upload_file_ids=uploads, tool_file_ids=(first, second)),
            _BatchSpec(1, 1, 0, False, upload_file_ids=(later,)),
            _BatchSpec(1, 1, 0, False, upload_file_ids=(fresh,)),
        ],
    )
    calls = []

    def reclaim(
        *,
        tenant_id: str,
        task_id: str,
        upload_file_ids: tuple[str, ...],
        tool_file_ids: tuple[str, ...],
        deadline: float,
    ) -> tuple[str, ...]:
        """Fail the first group after recording the bounded set of candidates."""
        del deadline
        calls.append((tenant_id, task_id, upload_file_ids, tool_file_ids))
        if len(calls) == 1:
            raise TimeoutError() if timeout else RuntimeError()
        return ()

    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=reclaim,
        clock=_SteppingClock(datetime(2026, 6, 1)),
    )
    task = service.create_task(_workflow_command())
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert result.deleted_log_count == 2
    assert calls[0] == (_TENANT_ID, task.task_id, tuple(sorted(uploads)), (first,))
    assert task.task_id in caplog.text
    assert "status=failed" in caplog.text
    assert first in caplog.text
    if timeout:
        assert len(calls) == 1
        assert "skipped=2" in caplog.text
        assert second in caplog.text
        assert later in caplog.text
    else:
        assert calls[1:] == [(_TENANT_ID, task.task_id, (later,), (second,))]
    next_task = service.create_task(_workflow_command())
    service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=next_task.task_id)
    assert calls[-1] == (_TENANT_ID, next_task.task_id, (fresh,), ())


@pytest.mark.parametrize("during_check", [True, False])
def test_interrupted_claim_reports_only_committed_candidates(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, during_check: bool
) -> None:
    """A controlled exit while buffering or checking files reports only committed candidate IDs."""
    committed, untouched = str(uuid4()), str(uuid4())
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(1, 1, 0, not during_check, upload_file_ids=(committed, "untrusted input")),
            _BatchSpec(1, 1, 0, False, tool_file_ids=(untouched,)),
        ],
    )

    def interrupt(**kwargs: object) -> Never:
        """Stop at the first cleanup or pacing boundary."""
        assert bool(kwargs) is during_check
        raise SystemExit

    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=interrupt,
        pace_between_batches=interrupt,
        clock=_SteppingClock(datetime(2026, 6, 1)),
    )
    task = service.create_task(_workflow_command())
    with caplog.at_level(logging.INFO), pytest.raises(SystemExit):
        service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert task.task_id in caplog.text
    assert untouched not in caplog.text
    assert "untrusted input" not in caplog.text
    for status in ("pending", "unprocessed"):
        assert any(f"status={status}" in message and committed in message for message in caplog.messages)


def test_workspace_fifo_serialization_chunk_cursor_and_pacing(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    pacing_calls: list[int] = []
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(deleted_logs=10, deleted_rows=10, skipped=1, has_more=True, next_cursor="c-1"),
            _BatchSpec(deleted_logs=5, deleted_rows=5, skipped=2, has_more=False, next_cursor="c-2"),
            _BatchSpec(deleted_logs=4, deleted_rows=4, skipped=0, has_more=False, next_cursor="c-3"),
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        pace_between_batches=lambda: pacing_calls.append(1),
    )

    task_a = service.create_task(_workflow_command(app_id=_APP_1))
    task_b = service.create_task(_workflow_command(app_id=_APP_2))

    # Only workspace head (task_a) is dispatched initially.
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_1, task_a.task_id)]

    # Concurrent second task on _APP_1 is rejected.
    with pytest.raises(LogDeletionTaskInProgressError):
        service.create_task(_workflow_command(app_id=_APP_1))

    # A misrouted delivery cannot claim the matching ID under a different app or release the true head.
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_a.task_id) is None
    assert service.get_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id) == task_a
    assert queue.dispatched[_TENANT_ID] == (_APP_1, task_a.task_id)

    # Executing task_a runs both batches, paces once between them, completes, and wakes task_b.
    clock.advance(5)
    result_a = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id)
    assert result_a is not None
    assert result_a.status is LogDeletionStatus.COMPLETED
    assert (result_a.deleted_log_count, result_a.deleted_row_count, result_a.skipped_count) == (15, 15, 3)
    assert deleter.cursors_seen == [None, "c-1"]
    assert len(pacing_calls) == 1
    assert dispatcher.dispatched == [
        (_TENANT_ID, _APP_1, task_a.task_id),
        (_TENANT_ID, _APP_2, task_b.task_id),
    ]

    result_b = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_b.task_id)
    assert result_b is not None
    assert result_b.status is LogDeletionStatus.COMPLETED
    assert result_b.deleted_log_count == 4


def test_lost_queue_cannot_start_another_app_before_the_worker_finishes(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A new queue head must wait for the original worker, then wake without a recovery sweep."""
    clock = _SteppingClock(datetime(2026, 6, 1, 12))
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)

    def lose_queue(_task: str, _token: str, _cursor: str | None) -> _BatchSpec:
        queue.queues.clear()
        queue.dispatched.clear()
        second = service.create_task(_workflow_command(app_id=_APP_2))
        assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=second.task_id) is None
        assert service.get_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=second.task_id) == second
        assert len(dispatcher.dispatched) == 2
        return _BatchSpec(1, 1, 0, False)

    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={
            LogDeletionKind.WORKFLOW: _ScriptedDeleter(sqlite_session_factory, [lose_queue, _BatchSpec(1, 1, 0, False)])
        },
        clock=clock,
    )
    first = service.create_task(_workflow_command())
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=first.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert [app for _, app, _ in dispatcher.dispatched] == [_APP_1, _APP_2, _APP_2]
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=dispatcher.dispatched[-1][2])
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED


# spec: app-log-deletion/resume-after-interruption
def test_expired_worker_is_recovered_ahead_of_a_rebuilt_queue(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """An expired lease permits takeover of the original task only, even if Redis lost that head."""
    clock = _SteppingClock(datetime(2026, 6, 1, 12))
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: _ScriptedDeleter(sqlite_session_factory, [_BatchSpec(1, 1, 0, False)])},
        clock=clock,
    )
    first = service.create_task(_workflow_command())
    assert (
        store.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_1,
            task_id=first.task_id,
            claim_token="lost",
            now=clock(),
            lease_duration=timedelta(seconds=120),
            max_attempts=3,
        )
        is not None
    )
    queue.queues.clear()
    queue.dispatched.clear()
    clock.advance(121)
    second = service.create_task(_workflow_command(app_id=_APP_2))
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=second.task_id) is None
    assert service.recover_stalled_tasks() == 1
    assert dispatcher.dispatched[-1] == (_TENANT_ID, _APP_1, first.task_id)
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=first.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert result.attempt == 2
    assert dispatcher.dispatched[-1] == (_TENANT_ID, _APP_2, second.task_id)


# spec: app-log-deletion/cancel-while-cleanup-is-in-progress
def test_cancel_pending_wakes_next_and_cancel_processing_stops_between_batches(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()

    service_holder: list[LogDeletionTaskService] = []
    task_b_id_holder: list[str] = []

    def _batch_one_then_cancel(_task_id: str, _claim_token: str, _cursor: str | None) -> _BatchSpec:
        # Simulate user cancelling task_b while batch 1 is running.
        service_holder[0].cancel_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_b_id_holder[0])
        return _BatchSpec(deleted_logs=7, deleted_rows=7, skipped=0, has_more=True, next_cursor="c-next")

    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _batch_one_then_cancel,
            # Batch 2 should never be called once cancellation is observed after batch 1.
            _BatchSpec(deleted_logs=99, deleted_rows=99, skipped=0, has_more=False, next_cursor=None),
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
    )
    service_holder.append(service)

    task_a = service.create_task(_workflow_command(app_id=_APP_1))
    task_b = service.create_task(_workflow_command(app_id=_APP_2))
    task_b_id_holder.append(task_b.task_id)

    # Cancelling pending task_a transitions it immediately and wakes task_b.
    canceled_a = service.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id)
    assert canceled_a.status is LogDeletionStatus.CANCELED
    assert dispatcher.dispatched == [
        (_TENANT_ID, _APP_1, task_a.task_id),
        (_TENANT_ID, _APP_2, task_b.task_id),
    ]

    # Executing task_b halts after batch 1 and preserves permanently deleted count.
    canceled_b = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_b.task_id)
    assert canceled_b is not None
    assert canceled_b.status is LogDeletionStatus.CANCELED
    assert canceled_b.deleted_log_count == 7
    assert len(deleter.steps) == 1

    # Cancelling a terminal task fails cleanly.
    with pytest.raises(LogDeletionTaskNotCancelableAppError):
        service.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_b.task_id)


# spec: app-log-deletion/log-deletion-fails-partway-through
def test_retryable_errors_retry_up_to_max_attempts_and_fatal_errors_fail_safely(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            LogDeletionRetryableError("temporary storage timeout", error_code="storage_timeout"),
            _BatchSpec(deleted_logs=3, deleted_rows=3, skipped=0, has_more=False, next_cursor="c-done"),
            RuntimeError("sensitive stack trace detail"),
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        max_attempts=2,
    )

    task_retry = service.create_task(_workflow_command(app_id=_APP_1))
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_retry.task_id) is None
    assert len(dispatcher.dispatched) == 2

    clock.advance(5)
    retried = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_retry.task_id)
    assert retried is not None
    assert retried.status is LogDeletionStatus.COMPLETED
    assert retried.attempt == 2

    # Unexpected exception transitions to FAILED with sanitized message.
    task_fatal = service.create_task(_workflow_command(app_id=_APP_1))
    failed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_fatal.task_id)
    assert failed is not None
    assert failed.status is LogDeletionStatus.FAILED
    assert failed.error_code == "log_deletion_execution_failed"
    assert failed.error_message is not None
    assert "sensitive stack trace" not in failed.error_message


# spec: app-log-deletion/log-deletion-fails-partway-through
def test_retry_exhaustion_during_queue_outage_preserves_committed_counts_and_wakes_next_on_redelivery(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A terminal delivery can repair queue handoff without re-executing the failed deletion."""
    clock = _SteppingClock(datetime(2026, 6, 1, 12))
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(deleted_logs=10, deleted_rows=10, skipped=2, has_more=True, next_cursor="checkpoint"),
            LogDeletionRetryableError("temporary outage"),
            LogDeletionRetryableError("lock wait timeout", error_code="lock_timeout"),
        ],
    )
    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        max_attempts=2,
    )
    first = service.create_task(_workflow_command())
    second = service.create_task(_workflow_command(app_id=_APP_2))

    dispatcher.fail_dispatch = True
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=first.task_id) is None
    dispatcher.fail_dispatch = False
    assert service.recover_stalled_tasks() == 0
    clock.advance(5)
    assert service.recover_stalled_tasks() == 1
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_1, first.task_id)] * 2

    queue.fail_operations = True
    failed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=first.task_id)
    assert failed is not None
    assert failed.status is LogDeletionStatus.FAILED
    assert (failed.error_code, failed.error_message) == ("lock_timeout", "lock wait timeout")
    assert (failed.deleted_log_count, failed.skipped_count, failed.attempt) == (10, 2, 2)

    queue.fail_operations = False
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=first.task_id) is None
    assert dispatcher.dispatched[-1] == (_TENANT_ID, _APP_2, second.task_id)
    (saved,) = service.list_tasks(tenant_id=_TENANT_ID, app_id=_APP_1).items
    assert (saved.status, saved.error_code, saved.deleted_log_count) == (LogDeletionStatus.FAILED, "lock_timeout", 10)
    assert deleter.cursors_seen == [None, "checkpoint", "checkpoint"]


def test_recover_stalled_tasks_redrives_lost_dispatch_and_fails_exhausted_leases(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue(fail_operations=True)
    dispatcher = _RecordingDispatcher()
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={},
        clock=clock,
        lease_duration=timedelta(seconds=30),
        pending_recovery_grace=timedelta(seconds=60),
        max_attempts=1,
    )

    # Redis outage during create_task still commits task to DB cleanly.
    lost_pending = service.create_task(_workflow_command(app_id=_APP_1))
    assert dispatcher.dispatched == []

    # Simulate an expired processing task already at max_attempts=1 on another app.
    exhausted = service.create_task(_workflow_command(app_id=_APP_2))
    assert (
        store.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_2,
            task_id=exhausted.task_id,
            claim_token="crashed-worker",
            now=clock(),
            lease_duration=timedelta(seconds=30),
            max_attempts=1,
        )
        is not None
    )

    # Redis recovers; advance past grace window & lease expiry and run recovery sweep.
    queue.fail_operations = False
    clock.advance(65)
    recovered_count = service.recover_stalled_tasks(limit=10)
    assert recovered_count == 2
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_1, lost_pending.task_id)]

    exhausted_after = service.get_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=exhausted.task_id)
    assert exhausted_after.status is LogDeletionStatus.FAILED
    assert exhausted_after.error_code == "max_attempts_exceeded"


# spec: app-log-deletion/reject-an-unsupported-mode-or-mismatched-log-kind
def test_service_validates_mode_mismatch_missing_task_and_missing_executor(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={},
        clock=clock,
    )

    command = _workflow_command()
    mismatched = replace(command, app_mode="chat", log_kind=LogDeletionKind.CONVERSATION)
    wrong_mode = _workflow_command(app_mode="chat")
    for selection, error in (
        (wrong_mode, LogDeletionUnsupportedAppModeAppError),
        (mismatched, LogDeletionInvalidFilterAppError),
        (command, LogDeletionExecutorNotConfiguredError),
    ):
        with pytest.raises(error):
            service.preview_logs(
                tenant_id=selection.tenant_id,
                app_id=selection.app_id,
                app_mode=selection.app_mode,
                log_kind=selection.log_kind,
                filters=selection.filters,
            )
    with pytest.raises(LogDeletionInvalidFilterAppError):
        service.create_task(mismatched)
    with pytest.raises(LogDeletionUnsupportedAppModeAppError):
        service.create_task(wrong_mode)
    assert service.get_latest_task(tenant_id=_TENANT_ID, app_id=_APP_1) is None
    assert not dispatcher.dispatched

    with pytest.raises(LogDeletionTaskNotFoundError):
        service.get_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id="00000000-0000-0000-0000-000000000000")

    # Executing when no deleter is registered marks task failed cleanly.
    task = service.create_task(_workflow_command(app_id=_APP_1))
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.FAILED
    assert result.error_code == "executor_not_configured"


# spec: app-log-deletion/cancel-while-cleanup-is-in-progress
def test_cancel_during_pacing_stops_before_next_batch_and_late_cancel_never_marks_completed(
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Cancellation between batches reports buffered candidates and prevents further work."""
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    active_task_id: list[str] = []
    buffered_id = str(uuid4())

    def _cancel_during_pacing() -> None:
        service.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=active_task_id[0])

    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(
                deleted_logs=5,
                deleted_rows=5,
                skipped=1,
                has_more=True,
                next_cursor="c-1",
                tool_file_ids=(buffered_id,),
            ),
            # Must NOT execute once cancellation arrives during pacing before batch 2.
            _BatchSpec(deleted_logs=99, deleted_rows=99, skipped=0, has_more=False, next_cursor="c-2"),
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        reclaim_files=lambda **_kwargs: pytest.fail("must not start a new check on cancellation"),
        pace_between_batches=_cancel_during_pacing,
    )

    task_pacing = service.create_task(_workflow_command(app_id=_APP_1))
    active_task_id.append(task_pacing.task_id)
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_pacing.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.CANCELED
    assert result.deleted_log_count == 5
    assert len(deleter.steps) == 1
    assert any("status=unprocessed kind=tool" in line and buffered_id in line for line in caplog.messages)

    # Late cancel right after final batch commits must finalize as CANCELED, never COMPLETED.
    task_late = service.create_task(_workflow_command(app_id=_APP_2))

    def _cancel_after_final_commit(_cursor: str | None) -> None:
        service_late.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_late.task_id)

    late_deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(
                deleted_logs=3,
                deleted_rows=3,
                skipped=0,
                has_more=False,
                next_cursor="c-final",
                on_after_commit=_cancel_after_final_commit,
            )
        ],
    )
    service_late = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: late_deleter},
        clock=clock,
    )
    late_result = service_late.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_late.task_id)
    assert late_result is not None
    assert late_result.status is LogDeletionStatus.CANCELED
    assert late_result.deleted_log_count == 3


# spec: app-log-deletion/resume-after-interruption
def test_retry_resumes_from_persisted_cursor_without_recounting_skipped_rows(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()
    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(deleted_logs=10, deleted_rows=10, skipped=2, has_more=True, next_cursor="2026-05-01|id-10"),
            LogDeletionRetryableError("transient db blip", error_code="db_retry"),
            LogDeletionRetryableError("second db blip", error_code="db_retry"),
            _BatchSpec(deleted_logs=5, deleted_rows=5, skipped=1, has_more=False, next_cursor="2026-05-02|id-15"),
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        max_attempts=3,
    )

    task = service.create_task(_workflow_command(app_id=_APP_1))
    for delay in (5, 15):
        assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id) is None
        assert dispatcher.countdowns[-1] == delay
        clock.advance(delay - 1)
        assert service.recover_stalled_tasks() == 0
        # An early duplicate delivery must not consume an attempt.
        assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id) is None
        clock.advance(1)
    assert dispatcher.countdowns == [0, 5, 15]
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert completed.attempt == 3
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (15, 15, 3)
    assert deleter.cursors_seen == [None, "2026-05-01|id-10", "2026-05-01|id-10", "2026-05-01|id-10"]


def test_stale_worker_losing_lease_does_not_release_reclaimed_queue_or_wake_next(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()

    def _takeover_then_raise(task_id: str, _claim_token: str, _cursor: str | None) -> _BatchSpec:
        # Simulate lease expiration and takeover by a healthy new worker before this stale worker fails.
        clock.advance(200)
        reclaimed = store.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_1,
            task_id=task_id,
            claim_token="new-worker-lease",
            now=clock(),
            lease_duration=timedelta(seconds=120),
            max_attempts=3,
        )
        assert reclaimed is not None
        raise RuntimeError("stale worker boom")

    deleter = _ScriptedDeleter(session_factory=sqlite_session_factory, steps=[_takeover_then_raise])
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        lease_duration=timedelta(seconds=120),
        max_attempts=3,
    )

    task_a = service.create_task(_workflow_command(app_id=_APP_1))
    task_b = service.create_task(_workflow_command(app_id=_APP_2))
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_1, task_a.task_id)]

    # Stale worker loses lease and fails; it must NOT clear task_a from the workspace queue or wake task_b.
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id) is None
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_1, task_a.task_id)]
    assert queue.queues[_TENANT_ID] == [(_APP_1, task_a.task_id), (_APP_2, task_b.task_id)]
    assert queue.dispatched[_TENANT_ID] == (_APP_1, task_a.task_id)

    # Redelivery during a live replacement lease must also preserve the queue.
    assert service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id) is None
    assert queue.dispatched[_TENANT_ID] == (_APP_1, task_a.task_id)
    still_running = store.get(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_a.task_id)
    assert still_running is not None
    assert still_running.status is LogDeletionStatus.PROCESSING
    assert still_running.claim_token == "new-worker-lease"


def test_recovery_sweep_does_not_fail_task_renewed_after_initial_scan(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    base_store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()

    class _RenewingScanStore(SQLAlchemyLogDeletionTaskRepository):
        @override
        def list_recoverable_tasks(
            self, *, now: datetime, pending_grace: timedelta, limit: int
        ) -> tuple[LogDeletionTaskAgg, ...]:
            rows = super().list_recoverable_tasks(now=now, pending_grace=pending_grace, limit=limit)
            for row in rows:
                if row.claim_token is not None:
                    # Live worker renews its lease right after the recovery scan finishes.
                    with sqlite_session_factory.begin() as session:
                        record_log_deletion_batch_progress_in_session(
                            session,
                            task_id=row.id,
                            claim_token=row.claim_token,
                            deleted_logs=1,
                            deleted_rows=1,
                            skipped=0,
                            next_cursor="c-renewed",
                            now=now,
                            lease_duration=timedelta(seconds=120),
                        )
            return rows

    store = _RenewingScanStore(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={},
        clock=clock,
        lease_duration=timedelta(seconds=30),
        max_attempts=1,
    )

    task = service.create_task(_workflow_command(app_id=_APP_1))
    assert (
        base_store.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_1,
            task_id=task.task_id,
            claim_token="live-worker",
            now=clock(),
            lease_duration=timedelta(seconds=30),
            max_attempts=1,
        )
        is not None
    )

    clock.advance(35)
    assert service.recover_stalled_tasks(limit=10) == 0

    current = base_store.get(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task.task_id)
    assert current is not None
    assert current.status is LogDeletionStatus.PROCESSING
    assert queue.queues[_TENANT_ID] == [(_APP_1, task.task_id)]


def test_exception_retry_and_recovery_exhaustion_honor_accepted_cancel_request(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clock = _SteppingClock(datetime(2026, 6, 1, 12, 0, 0))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    queue = _InMemoryWorkspaceQueue()
    dispatcher = _RecordingDispatcher()

    # 1. Retryable error while cancel_requested=True cancels immediately instead of retrying or failing.
    def _cancel_then_retryable(task_id: str, _claim_token: str, _cursor: str | None) -> _BatchSpec:
        service.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_id)
        raise LogDeletionRetryableError("transient timeout", error_code="storage_timeout")

    deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(deleted_logs=4, deleted_rows=4, skipped=0, has_more=True, next_cursor="c-1"),
            _cancel_then_retryable,
        ],
    )
    service = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        max_attempts=3,
    )

    task_retry_cancel = service.create_task(_workflow_command(app_id=_APP_1))
    task_waiting = service.create_task(_workflow_command(app_id=_APP_2))
    res_retry = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_retry_cancel.task_id)
    assert res_retry is not None
    assert res_retry.status is LogDeletionStatus.CANCELED
    assert res_retry.deleted_log_count == 4
    assert res_retry.error_code is None
    assert dispatcher.dispatched[-1] == (_TENANT_ID, _APP_2, task_waiting.task_id)

    # 2. Unexpected fatal error after cancel_requested=True finishes as CANCELED (never FAILED).
    def _cancel_then_fatal(task_id: str, _claim_token: str, _cursor: str | None) -> _BatchSpec:
        service_fatal.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_id)
        raise RuntimeError("unexpected storage crash")

    fatal_deleter = _ScriptedDeleter(
        session_factory=sqlite_session_factory,
        steps=[
            _BatchSpec(deleted_logs=6, deleted_rows=6, skipped=1, has_more=True, next_cursor="c-2"),
            _cancel_then_fatal,
        ],
    )
    service_fatal = LogDeletionTaskService(
        store=store,
        queue=queue,
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: fatal_deleter},
        clock=clock,
        max_attempts=1,
    )
    res_fatal = service_fatal.execute_task(tenant_id=_TENANT_ID, app_id=_APP_2, task_id=task_waiting.task_id)
    assert res_fatal is not None
    assert res_fatal.status is LogDeletionStatus.CANCELED
    assert (res_fatal.deleted_log_count, res_fatal.skipped_count) == (6, 1)
    assert res_fatal.error_code is None

    # 3. Recovery exhaustion on an expired lease with cancel_requested=True finalizes as CANCELED.
    task_expired = service_fatal.create_task(_workflow_command(app_id=_APP_1))
    assert (
        store.claim_next_for_task(
            tenant_id=_TENANT_ID,
            app_id=_APP_1,
            task_id=task_expired.task_id,
            claim_token="crashed-worker",
            now=clock(),
            lease_duration=timedelta(seconds=30),
            max_attempts=1,
        )
        is not None
    )
    with sqlite_session_factory.begin() as session:
        record_log_deletion_batch_progress_in_session(
            session,
            task_id=task_expired.task_id,
            claim_token="crashed-worker",
            deleted_logs=3,
            deleted_rows=3,
            skipped=0,
            next_cursor="c-3",
            now=clock(),
            lease_duration=timedelta(seconds=30),
        )
    service_fatal.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_expired.task_id)
    clock.advance(45)
    assert service_fatal.recover_stalled_tasks(limit=10) == 1

    recovered = service_fatal.get_task(tenant_id=_TENANT_ID, app_id=_APP_1, task_id=task_expired.task_id)
    assert recovered.status is LogDeletionStatus.CANCELED
    assert recovered.deleted_log_count == 3
    assert recovered.error_code is None
    assert _TENANT_ID not in queue.queues


def test_redis_workspace_queue_uses_cluster_hash_tags_and_prefixed_register_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoded = _encode_member(_APP_1, "task-1")
    assert _decode_member(encoded) == (_APP_1, "task-1")
    assert _decode_member(encoded.encode("utf-8")) == (_APP_1, "task-1")
    assert _decode_member(None) is None
    assert _decode_member("malformed") is None

    recorded_calls: list[tuple[tuple[str | bytes, ...], list[object] | tuple[object, ...] | None]] = []
    next_result: list[object] = [1]

    class _FakeScript(Script):
        def __init__(self, script: str | bytes) -> None:
            self.script = script
            self.sha = "fake-sha"

        def __call__(
            self,
            keys: list[str | bytes] | tuple[str | bytes, ...] = (),
            args: list[object] | tuple[object, ...] = (),
            client: object = None,
        ) -> object:
            del client
            recorded_calls.append((tuple(keys), args))
            return next_result[0]

    raw_redis = redis.Redis()
    monkeypatch.setattr(raw_redis, "register_script", _FakeScript)
    wrapper = RedisClientWrapper()
    wrapper.initialize(raw_redis)
    monkeypatch.setattr(dify_config, "REDIS_KEY_PREFIX", "dify-test")
    queue = RedisLogDeletionWorkspaceQueue(redis=wrapper)

    expected_queue_key = f"dify-test:gray_log_deletion_queue:{{{_TENANT_ID}}}"
    expected_dispatch_key = f"dify-test:gray_log_deletion_dispatch:{{{_TENANT_ID}}}"

    assert queue.enqueue(tenant_id=_TENANT_ID, app_id=_APP_1, task_id="task-1") is True
    next_result[0] = f"{_APP_1}:task-1".encode()
    assert queue.reserve_head(tenant_id=_TENANT_ID) == (_APP_1, "task-1")
    next_result[0] = f"{_APP_2}:task-2"
    assert queue.release_and_peek_next(tenant_id=_TENANT_ID, app_id=_APP_1, task_id="task-1") == (_APP_2, "task-2")
    next_result[0] = 1
    queue.release_dispatch_lease(tenant_id=_TENANT_ID, app_id=_APP_1, task_id="task-1")

    assert [keys for keys, _args in recorded_calls] == [
        (expected_queue_key,),
        (expected_queue_key, expected_dispatch_key),
        (expected_queue_key, expected_dispatch_key),
        (expected_dispatch_key,),
    ]
    # Both multi-key script keys share the exact same Redis Cluster hash tag.
    reserve_keys = recorded_calls[1][0]
    assert f"{{{_TENANT_ID}}}" in str(reserve_keys[0])
    assert f"{{{_TENANT_ID}}}" in str(reserve_keys[1])
