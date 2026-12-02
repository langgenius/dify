"""Check that Conversation exports are delivered through the shared task."""

from unittest.mock import MagicMock, patch

import pytest
from celery.exceptions import Retry
from flask import Flask
from redis.exceptions import AuthenticationError, NoPermissionError, ResponseError, SlotNotCoveredError

from extensions import ext_application_services
from extensions.ext_application_services import application_services, init_app
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.retention.log_export_task import (
    ConversationLogExportTask,
    LogExportKind,
    LogExportLeaseBusyError,
    LogExportStatus,
)
from services.retention.log_export_task_cache import (
    _LOG_EXPORT_QUEUED_TENANTS_KEY,
    _QUEUED_TENANT_PRUNE_GRACE_MS,
    _RECORD_LOG_EXPORT_QUEUE_TENANT,
    RedisLogExportTasks,
    iter_log_export_queue_tenants,
    prune_empty_log_export_queue_tenant,
)
from tasks import log_export_tasks
from tests.helpers.unit.log_export_fixtures import LogExportRedisIo
from tests.helpers.unit.tasks.task_options import task_options


@pytest.fixture
def conversation_export_task() -> ConversationLogExportTask:
    """Build a pending task routed to the Conversation export service."""
    return ConversationLogExportTask.pending(
        tenant_id="tenant",
        app_id="app",
        requested_by="account",
        filters=ConsoleConversationLogFilters(
            keyword=None, start=None, end=None, annotation_status="all", sort_by="-updated_at"
        ),
    )


def test_conversation_log_export_uses_shared_task(
    log_export_publish: MagicMock,
    log_export_redis: LogExportRedisIo,
    conversation_export_task: ConversationLogExportTask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = conversation_export_task
    worker = log_export_tasks.prepare_log_export_task
    app = Flask(__name__)
    init_app(app)
    monkeypatch.setattr(log_export_tasks, "redis_client", log_export_redis.client)
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    store.save(task)

    log_export_tasks.dispatch_log_export_head(task.tenant_id, redis=log_export_redis.client)

    args = {"tenant_id": task.tenant_id, "app_id": task.app_id, "task_id": task.task_id}
    message = {**args, "export_kind": "conversation"}
    assert worker.name == "tasks.log_export_tasks.prepare_log_export_task"
    assert task_options(worker)["queue"] == "retention"
    assert worker.acks_late
    assert worker.reject_on_worker_lost
    log_export_publish.assert_called_once_with(kwargs=message, task_id=task.task_id)

    with (
        app.app_context(),
        patch.object(application_services().conversation_log_exports, "prepare_task", return_value=None) as prepare,
    ):
        worker.run(**message)
        prepare.assert_called_once_with(**args)


@pytest.mark.parametrize("command", ["get", "claim"])
@pytest.mark.parametrize(
    ("redis_error_type", "retryable"),
    [
        (SlotNotCoveredError, True),
        (BrokenPipeError, True),
        (AuthenticationError, False),
        (NoPermissionError, False),
        (ResponseError, False),
    ],
)
def test_worker_retries_only_transient_redis_failures(
    command: str,
    redis_error_type: type[Exception],
    retryable: bool,
    monkeypatch: pytest.MonkeyPatch,
    log_export_redis: LogExportRedisIo,
    conversation_export_task: ConversationLogExportTask,
) -> None:
    """Exercise Celery retry through the real task and state adapter before export begins."""
    task = conversation_export_task
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    store.save(task)
    error = redis_error_type("Redis operation failed")
    if command == "get":
        log_export_redis.get.side_effect = error
    else:
        log_export_redis.claim_error = error

    monkeypatch.setattr(ext_application_services, "redis_client", log_export_redis.client)
    monkeypatch.setattr(log_export_tasks, "redis_client", log_export_redis.client)
    app = Flask(__name__)
    init_app(app)
    worker = log_export_tasks.prepare_log_export_task
    with (
        app.app_context(),
        patch.object(worker, "retry", side_effect=Retry()) as retry,
        pytest.raises(Retry if retryable else redis_error_type) as failure,
    ):
        worker.run(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id, export_kind="conversation")

    if retryable:
        retry.assert_called_once()
        retry_error = retry.call_args.kwargs["exc"]
        assert isinstance(retry_error, LogExportLeaseBusyError)
        assert retry_error.__cause__ is error
    else:
        assert failure.value is error
        retry.assert_not_called()


def test_worker_dispatches_next_workspace_export_after_failure(
    log_export_publish: MagicMock,
    log_export_redis: LogExportRedisIo,
    conversation_export_task: ConversationLogExportTask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publish the next waiting export when the previous attempt records a terminal failure."""
    first = conversation_export_task
    second = first.model_copy(update={"task_id": "next", "app_id": "other-app"})
    monkeypatch.setattr(log_export_tasks, "redis_client", log_export_redis.client)
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    assert store.save(first)
    assert not store.save(second)

    def prepare_task(**_scope: str) -> None:
        processing = store.claim(first)
        assert processing is not None
        assert store.finish(processing, status=LogExportStatus.FAILED) is not None
        raise OSError("CSV upload failed")

    app = Flask(__name__)
    init_app(app)
    with (
        app.app_context(),
        patch.object(application_services().conversation_log_exports, "prepare_task", new=prepare_task),
        pytest.raises(OSError, match="CSV upload failed"),
    ):
        log_export_tasks.prepare_log_export_task.run(
            tenant_id=first.tenant_id, app_id=first.app_id, task_id=first.task_id, export_kind="conversation"
        )

    log_export_publish.assert_called_once_with(
        kwargs={
            "tenant_id": second.tenant_id,
            "app_id": second.app_id,
            "task_id": second.task_id,
            "export_kind": "conversation",
        },
        task_id=second.task_id,
    )


def test_recover_log_export_queues_dispatches_indexed_tenants_without_keyspace_scan(
    log_export_publish: MagicMock,
    log_export_redis: LogExportRedisIo,
    conversation_export_task: ConversationLogExportTask,
) -> None:
    """Recover queued heads via the ZSet index and prune empty workspaces only after the grace window."""
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    pending = conversation_export_task.model_copy(update={"tenant_id": "tenant-pending", "task_id": "pending-task"})
    completed = conversation_export_task.model_copy(update={"tenant_id": "tenant-done", "task_id": "done-task"})
    assert store.save(pending)
    assert store.save(completed)
    claimed = store.claim(completed)
    assert claimed is not None
    assert store.finish(claimed, status=LogExportStatus.READY, storage_key="done.csv") is not None

    with patch.object(
        log_export_redis.client,
        "_require_client",
        side_effect=AssertionError("recovery must not fall back to raw Redis commands like scan_iter"),
    ):
        log_export_tasks.recover_log_export_queues.run()

        log_export_publish.assert_called_once_with(
            kwargs={
                "tenant_id": pending.tenant_id,
                "app_id": pending.app_id,
                "task_id": pending.task_id,
                "export_kind": "conversation",
            },
            task_id=pending.task_id,
        )
        assert set(log_export_redis.queued_tenants) == {"tenant-pending", "tenant-done"}

        log_export_redis.clock_ms += _QUEUED_TENANT_PRUNE_GRACE_MS
        log_export_tasks.recover_log_export_queues.run()

    log_export_publish.assert_called_once()
    assert set(log_export_redis.queued_tenants) == {"tenant-pending"}


def test_prune_empty_queue_tenant_skips_when_concurrent_save_bumps_index_score(
    log_export_redis: LogExportRedisIo,
    conversation_export_task: ConversationLogExportTask,
) -> None:
    """Keep a workspace indexed if a newer save registers it before recovery finishes pruning."""
    store = RedisLogExportTasks(
        redis=log_export_redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    assert store.save(conversation_export_task)
    claimed = store.claim(conversation_export_task)
    assert claimed is not None
    assert store.finish(claimed, status=LogExportStatus.READY, storage_key="done.csv") is not None

    log_export_redis.clock_ms += _QUEUED_TENANT_PRUNE_GRACE_MS
    (snapshot,) = list(iter_log_export_queue_tenants(log_export_redis.client))

    record_tenant = log_export_redis.client.register_script(_RECORD_LOG_EXPORT_QUEUE_TENANT)
    bumped_score = record_tenant(keys=[_LOG_EXPORT_QUEUED_TENANTS_KEY], args=[conversation_export_task.tenant_id])
    assert bumped_score > snapshot.recorded_at_ms

    assert not prune_empty_log_export_queue_tenant(log_export_redis.client, snapshot)
    assert conversation_export_task.tenant_id in log_export_redis.queued_tenants
