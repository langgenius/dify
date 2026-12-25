"""Exercise the result index and retry admission with persisted export tasks and real Redis."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import TextIO
from uuid import uuid4

import pytest

from extensions.ext_redis import RedisClientWrapper
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import utc_now
from machinery.context import RequestContext
from services.agent.observability_contracts import AgentLogExportFilters
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.retention.log_export_csv import CsvRowProgress
from services.retention.log_export_task import (
    AgentLogExportTask,
    ConversationLogExportTask,
    LogExportKind,
    LogExportLimitReachedError,
    LogExportStatus,
    LogExportTaskNotFoundError,
    LogExportTaskService,
    WorkflowLogExportTask,
)
from services.retention.log_export_task_cache import (
    RedisLogExportResults,
    RedisLogExportTasks,
    log_export_task_key,
    reserve_log_export_dispatch,
)
from services.workflow_app_log_contracts import WorkflowLogExportFilters


def _workflow_store(redis: RedisClientWrapper) -> RedisLogExportTasks[WorkflowLogExportFilters]:
    return RedisLogExportTasks(redis=redis, task_type=WorkflowLogExportTask, export_kind=LogExportKind.WORKFLOW)


def _workflow_task(
    *, tenant_id: str = "tenant", app_id: str = "workflow", requested_by: str = "owner"
) -> WorkflowLogExportTask:
    return WorkflowLogExportTask.pending(
        tenant_id=tenant_id,
        app_id=app_id,
        requested_by=requested_by,
        filters=WorkflowLogExportFilters(
            keyword="synthetic filter",
            status=WorkflowExecutionStatus.FAILED,
            created_at_after=datetime(2026, 1, 1, 1, 2, 3),
            created_at_before=datetime(2026, 1, 2, 3, 4, 5),
            account_ids=(str(uuid4()),),
            end_user_ids=(str(uuid4()),),
        ),
        estimated_rows=72,
    )


def _key(task: WorkflowLogExportTask) -> str:
    return log_export_task_key(
        tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id, export_kind=LogExportKind.WORKFLOW
    )


def test_results_recover_all_kinds_and_exclude_other_requesters(application_redis: RedisClientWrapper) -> None:
    results = RedisLogExportResults(redis=application_redis)
    workflow = _workflow_store(application_redis)
    conversation = RedisLogExportTasks(
        redis=application_redis, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
    )
    agent = RedisLogExportTasks(redis=application_redis, task_type=AgentLogExportTask, export_kind=LogExportKind.AGENT)
    workflow_task = _workflow_task()
    conversation_task = ConversationLogExportTask.pending(
        tenant_id="tenant",
        app_id="chat",
        requested_by="owner",
        filters=ConsoleConversationLogFilters(
            keyword=None,
            start=None,
            end=None,
            annotation_status="all",
            sort_by="-created_at",
            end_user_ids=(),
            account_ids=(),
        ),
    )
    agent_task = AgentLogExportTask.pending(
        tenant_id="tenant",
        app_id="agent",
        requested_by="owner",
        filters=AgentLogExportFilters(sources=(), start=None, end=None, end_user_ids=(), account_ids=()),
    )
    other_account = _workflow_task(app_id="other", requested_by="member")
    other_workspace = _workflow_task(tenant_id="other")
    assert workflow.save(workflow_task)
    conversation.save(conversation_task)
    agent.save(agent_task)
    workflow.save(other_account)
    workflow.save(other_workspace)

    assert results.list_page(tenant_id="tenant", requested_by="owner", offset=0).has_active
    assert not results.list_page(tenant_id="other", requested_by="member", offset=0).has_active
    # Dismissing a running task must not erase recovery of its eventual result.
    results.dismiss(
        tenant_id="tenant",
        requested_by="owner",
        kind=LogExportKind.WORKFLOW,
        app_id=workflow_task.app_id,
        task_id=workflow_task.task_id,
    )
    processing = workflow.claim(workflow_task)
    assert processing is not None
    ready = workflow.finish(processing, status=LogExportStatus.READY, storage_key="synthetic.csv")
    assert ready is not None
    assert ready.expires_at is not None
    processing_conversation = conversation.claim(conversation_task)
    assert processing_conversation is not None
    failed = conversation.finish(processing_conversation, status=LogExportStatus.FAILED)
    assert failed is not None
    assert failed.expires_at is not None
    processing_agent = agent.claim(agent_task)
    assert processing_agent is not None
    assert agent.finish(processing_agent, status=LogExportStatus.READY, storage_key="agent.csv") is not None

    page = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
    assert not page.has_active
    assert page.next_offset is None
    assert {(item.kind, item.status, item.task_id) for item in page.results} == {
        (LogExportKind.WORKFLOW, LogExportStatus.READY, workflow_task.task_id),
        (LogExportKind.CONVERSATION, LogExportStatus.FAILED, conversation_task.task_id),
        (LogExportKind.AGENT, LogExportStatus.READY, agent_task.task_id),
    }
    assert ready.expires_at > utc_now() + timedelta(days=6)
    assert failed.expires_at < utc_now() + timedelta(days=1)
    assert results.list_page(tenant_id="tenant", requested_by="member", offset=0).results == ()
    assert results.list_page(tenant_id="other", requested_by="owner", offset=0).results == ()

    # Another account cannot consume the result; the requester can consume it twice safely.
    for requester in ("member", "owner", "owner"):
        results.dismiss(
            tenant_id="tenant",
            requested_by=requester,
            kind=LogExportKind.WORKFLOW,
            app_id=ready.app_id,
            task_id=ready.task_id,
        )
        visible = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
        assert any(item.task_id == ready.task_id for item in visible.results) == (requester == "member")
    assert workflow.get(tenant_id=ready.tenant_id, app_id=ready.app_id, task_id=ready.task_id) == ready
    assert workflow.finish(processing, status=LogExportStatus.READY, storage_key="stale.csv") is None
    assert all(
        item.task_id != ready.task_id
        for item in results.list_page(tenant_id="tenant", requested_by="owner", offset=0).results
    )


def test_expiry_cancellation_and_exhausted_claims(application_redis: RedisClientWrapper) -> None:
    store = _workflow_store(application_redis)
    results = RedisLogExportResults(redis=application_redis)
    canceled = _workflow_task(app_id="cancel")
    expired = _workflow_task(app_id="expire")
    exhausted = _workflow_task(app_id="exhaust")
    missing_file = _workflow_task(app_id="no-file")
    for task in (canceled, expired, exhausted, missing_file):
        store.save(task)
    store.cancel(canceled)
    processing = store.claim(expired)
    assert processing is not None
    assert store.finish(processing, status=LogExportStatus.READY, storage_key="expired.csv") is not None
    application_redis.expire(_key(expired), 0)
    task = exhausted
    for _ in range(3):
        claimed = store.claim(task)
        assert claimed is not None
        task = claimed
        application_redis.expire(f"{_key(task)}:lease", 0)
    assert store.claim(task) is None
    processing = store.claim(missing_file)
    assert processing is not None
    assert store.finish(processing, status=LogExportStatus.READY) is not None
    page = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
    assert not page.has_active
    assert [(item.task_id, item.status) for item in page.results] == [(exhausted.task_id, LogExportStatus.FAILED)]


def test_missing_queued_task_does_not_leave_an_unexpiring_result_reference(
    application_redis: RedisClientWrapper,
) -> None:
    store = _workflow_store(application_redis)
    original = _workflow_task()
    store.save(original)
    application_redis.expire(_key(original), 0)
    assert reserve_log_export_dispatch(application_redis, "tenant") is None
    assert application_redis.pttl("log_export_results:{tenant}:owner") == -2


def _unused_write(
    context: RequestContext,
    app_id: str,
    /,
    *,
    filters: WorkflowLogExportFilters,
    output: TextIO,
    report_rows: CsvRowProgress,
) -> int:
    del context, app_id, filters, output, report_rows
    raise AssertionError("Retry must only admit a task, not generate its CSV synchronously.")


def test_retry_is_idempotent_and_keeps_normalized_filters(application_redis: RedisClientWrapper) -> None:
    store = _workflow_store(application_redis)
    results = RedisLogExportResults(redis=application_redis)
    service = LogExportTaskService(
        task_type=WorkflowLogExportTask,
        export_kind=LogExportKind.WORKFLOW,
        tasks=store,
        dispatch=lambda _tenant: None,
        storage_prefix="unused",
        store_csv=lambda _key, _writer: 0,
        write_csv=_unused_write,
        issue_download_url=lambda **_kwargs: (_ for _ in ()).throw(AssertionError("unused")),
        open_csv=lambda _key: (_ for _ in ()).throw(AssertionError("unused")),
    )
    original = _workflow_task()
    store.save(original)
    claimed = store.claim(original)
    assert claimed is not None
    failed = store.finish(claimed, status=LogExportStatus.FAILED)
    assert failed is not None
    scope = {"tenant_id": original.tenant_id, "app_id": original.app_id, "task_id": original.task_id}
    with pytest.raises(LogExportTaskNotFoundError):
        service.retry_task(**scope, requested_by="other")
    other_active = _workflow_task()
    store.save(other_active)
    with pytest.raises(LogExportLimitReachedError):
        service.retry_task(**scope, requested_by=original.requested_by)
    assert results.list_page(tenant_id="tenant", requested_by="owner", offset=0).results[0].task_id == original.task_id
    store.cancel(other_active)

    with ThreadPoolExecutor(max_workers=2) as pool:
        retries = list(pool.map(lambda _: service.retry_task(**scope, requested_by=original.requested_by), range(2)))
    assert retries[0] == retries[1]
    retried = retries[0]
    assert retried.task_id != original.task_id
    assert retried.filters == original.filters
    assert retried.estimated_rows == original.estimated_rows
    page = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
    assert page.has_active
    assert page.results == ()
    claimed = store.claim(retried)
    assert claimed is not None
    assert store.finish(claimed, status=LogExportStatus.FAILED) is not None
    assert service.retry_task(**scope, requested_by=original.requested_by).task_id == retried.task_id


def test_result_index_repairs_older_worker_completion_and_pages_backlog(application_redis: RedisClientWrapper) -> None:
    store = _workflow_store(application_redis)
    results = RedisLogExportResults(redis=application_redis)
    old_worker = _workflow_task()
    store.save(old_worker)
    # An older worker does not update the new requester index, but still writes the task state.
    terminal = old_worker.model_copy(
        update={
            "status": LogExportStatus.READY,
            "storage_key": "old-worker.csv",
            "expires_at": utc_now() + timedelta(days=7),
        }
    )
    application_redis.set(_key(old_worker), terminal.model_dump_json(), ex=604800)
    page = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
    assert not page.has_active
    assert page.results[0].task_id == old_worker.task_id
    # Remove only this simulated delivery from the existing queue before exercising paging.
    # The result remains recoverable and independent of the queue.
    application_redis.delete("log_export_queue:{tenant}", "log_export_active:{tenant}")
    expected = {old_worker.task_id}
    for _ in range(22):
        task = _workflow_task()
        store.save(task)
        claimed = store.claim(task)
        assert claimed is not None
        assert store.finish(claimed, status=LogExportStatus.READY, storage_key="synthetic.csv") is not None
        expected.add(task.task_id)
    first = results.list_page(tenant_id="tenant", requested_by="owner", offset=0)
    assert len(first.results) == 20
    assert first.next_offset is not None
    second = results.list_page(tenant_id="tenant", requested_by="owner", offset=first.next_offset)
    assert second.next_offset is None
    assert {item.task_id for item in (*first.results, *second.results)} == expected
    assert application_redis.pttl("log_export_results:{tenant}:owner") > 0
