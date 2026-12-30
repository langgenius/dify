from __future__ import annotations

import json
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Event
from typing import Protocol, override, runtime_checkable
from unittest.mock import patch

import pytest
from celery import current_app
from dify_app_proto.application.v1.application_pb2 import InvokeRequest
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.account import Account, TenantAccountJoin, TenantAccountRole
from models.enums import AppTriggerType, WorkflowRunTriggeredFrom, WorkflowTriggerStatus
from models.model import App, AppMode, EndUser, Tenant
from models.trigger import WorkflowTriggerLog
from models.workflow import Workflow, WorkflowPause, WorkflowRun, WorkflowType
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResult,
    RetrievableDataset,
)
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow.entities import TriggerData, WorkflowTaskData
from tasks import async_workflow_tasks
from tests.helpers.unit.model_factories import make_account, make_end_user, make_tenant

SQLITE_MODELS = (
    Tenant,
    Account,
    TenantAccountJoin,
    EndUser,
    App,
    Workflow,
    WorkflowTriggerLog,
    WorkflowRun,
    WorkflowPause,
)
pytestmark = [
    pytest.mark.usefixtures("sqlite_session"),
    pytest.mark.parametrize("sqlite_session", [SQLITE_MODELS], indirect=True),
]


@dataclass(frozen=True)
class _KnowledgeServices:
    retrieval: KnowledgeRetriever


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


@runtime_checkable
class _RunnableTask(Protocol):
    acks_late: bool
    reject_on_worker_lost: bool

    def run(self, task_data: dict[str, str]) -> None: ...


class _UnusedKnowledgeRetriever:
    """Complete retrieval fake for workflow tests that never issue a knowledge query."""

    @staticmethod
    def list_datasets(*, tenant_id: str, dataset_ids: Sequence[str]) -> list[RetrievableDataset]:
        del tenant_id, dataset_ids
        raise AssertionError("this workflow test must not list knowledge datasets")

    @staticmethod
    def retrieve(
        request: KnowledgeRetrievalRequest,
        *,
        request_metadata: Mapping[str, object] | None,
    ) -> KnowledgeRetrievalResult:
        del request, request_metadata
        raise AssertionError("this workflow test must not retrieve knowledge")


_UNUSED_KNOWLEDGE_RETRIEVER: KnowledgeRetriever = _UnusedKnowledgeRetriever()


class _OwnedExecutionLease:
    @staticmethod
    def renew() -> bool:
        return True


@dataclass
class _RedisLock:
    acquire_result: bool
    reacquire_results: list[bool | Exception] = field(default_factory=list)
    released: bool = False

    def acquire(self, *, blocking: bool, token: str) -> bool:
        assert blocking is False
        assert token
        return self.acquire_result

    def reacquire(self) -> bool:
        result = self.reacquire_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def release(self) -> None:
        self.released = True


class _TransientHeartbeatRedisLock(_RedisLock):
    def __init__(self) -> None:
        super().__init__(acquire_result=True)
        self.transient_seen = Event()
        self.recovered = Event()
        self._reacquire_calls = 0

    @override
    def reacquire(self) -> bool:
        self._reacquire_calls += 1
        if self._reacquire_calls == 1:
            self.transient_seen.set()
            raise RedisError("temporary heartbeat transport failure")
        self.recovered.set()
        return True


@dataclass(frozen=True)
class _RedisClient:
    execution_lock: _RedisLock

    def lock(
        self,
        name: str,
        *,
        timeout: float | None,
        blocking: bool,
        thread_local: bool,
    ) -> _RedisLock:
        assert name.endswith("workflow-trigger-execution:trigger-1")
        assert timeout == async_workflow_tasks._EXECUTION_LEASE_TIMEOUT_SECONDS
        assert blocking is False
        assert thread_local is False
        return self.execution_lock


def _trigger_data() -> TriggerData:
    return TriggerData(
        app_id="app-1",
        tenant_id="tenant-1",
        workflow_id="workflow-1",
        root_node_id="root-1",
        inputs={"name": "dify"},
        files=[],
        trigger_type=AppTriggerType.UNKNOWN,
        trigger_from=WorkflowRunTriggeredFrom.APP_RUN,
        trigger_metadata=None,
    )


def _trigger_log(
    *,
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    created_by: str = "end-user-1",
) -> WorkflowTriggerLog:
    log = WorkflowTriggerLog(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_run_id=None,
        root_node_id="root-1",
        trigger_metadata="{}",
        trigger_type=AppTriggerType.UNKNOWN,
        trigger_data=_trigger_data().model_dump_json(),
        inputs='{"name": "dify"}',
        outputs=None,
        status=WorkflowTriggerStatus.PENDING,
        error=None,
        queue_name="workflow",
        celery_task_id=None,
        created_by_role=created_by_role,
        created_by=created_by,
        retry_count=0,
        elapsed_time=None,
        total_tokens=None,
        triggered_at=None,
        finished_at=None,
    )
    log.id = "trigger-1"
    return log


def _workflow() -> Workflow:
    return Workflow(
        id="workflow-1",
        tenant_id="tenant-1",
        app_id="app-1",
        type=WorkflowType.WORKFLOW,
        version="1",
        graph=json.dumps(
            {
                "nodes": [
                    {
                        "id": "root-1",
                        "data": {
                            "type": "trigger-schedule",
                            "title": "Schedule",
                            "mode": "cron",
                            "cron_expression": "0 * * * *",
                            "timezone": "UTC",
                        },
                    },
                    {"id": "end", "data": {"type": "end", "title": "End", "outputs": []}},
                ],
                "edges": [{"id": "edge", "source": "root-1", "target": "end"}],
            }
        ),
        _features="{}",
        created_by="account-1",
    )


def _app() -> App:
    return App(
        id="app-1",
        tenant_id="tenant-1",
        name="Async workflow app",
        description="",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


def _bind_task_session(monkeypatch: pytest.MonkeyPatch, session: Session) -> None:
    monkeypatch.setattr(async_workflow_tasks.session_factory, "create_session", lambda: nullcontext(session))
    monkeypatch.setattr(
        async_workflow_tasks,
        "_hold_workflow_execution",
        lambda _trigger_log_id: nullcontext(_OwnedExecutionLease()),
    )


def test_execution_lease_busy_is_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    execution_lock = _RedisLock(acquire_result=False)
    monkeypatch.setattr(async_workflow_tasks, "redis_client", _RedisClient(execution_lock))

    with pytest.raises(async_workflow_tasks.WorkflowExecutionBusyError):
        with async_workflow_tasks._hold_workflow_execution("trigger-1"):
            raise AssertionError("a busy execution lock must not enter the task body")


def test_execution_lease_loss_is_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    execution_lock = _RedisLock(acquire_result=True, reacquire_results=[False])
    monkeypatch.setattr(async_workflow_tasks, "redis_client", _RedisClient(execution_lock))

    with pytest.raises(async_workflow_tasks.WorkflowExecutionLeaseLostError):
        with async_workflow_tasks._hold_workflow_execution("trigger-1") as lease:
            assert lease is not None

    assert execution_lock.released is False


def test_heartbeat_start_failure_releases_execution_lease_and_is_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    execution_lock = _RedisLock(acquire_result=True)
    monkeypatch.setattr(async_workflow_tasks, "redis_client", _RedisClient(execution_lock))

    with (
        patch.object(async_workflow_tasks.Thread, "start", side_effect=RuntimeError("cannot start new thread")),
        pytest.raises(async_workflow_tasks.WorkflowExecutionBusyError, match="Cannot start"),
        async_workflow_tasks._hold_workflow_execution("trigger-1"),
    ):
        pytest.fail("execution must not start without its heartbeat")

    assert execution_lock.released is True


def test_transient_heartbeat_error_does_not_forfeit_execution_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    execution_lock = _TransientHeartbeatRedisLock()
    monkeypatch.setattr(async_workflow_tasks, "redis_client", _RedisClient(execution_lock))
    monkeypatch.setattr(async_workflow_tasks, "_EXECUTION_LEASE_HEARTBEAT_SECONDS", 0.001)

    with async_workflow_tasks._hold_workflow_execution("trigger-1"):
        assert execution_lock.transient_seen.wait(timeout=1)
        assert execution_lock.recovered.wait(timeout=1)

    assert execution_lock.released is True


def test_synchronous_ownership_check_propagates_transient_redis_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    execution_lock = _RedisLock(
        acquire_result=True,
        reacquire_results=[RedisError("temporary ownership check failure")],
    )
    monkeypatch.setattr(async_workflow_tasks, "redis_client", _RedisClient(execution_lock))

    with pytest.raises(RedisError, match="temporary ownership check failure"):
        with async_workflow_tasks._hold_workflow_execution("trigger-1"):
            pass

    assert execution_lock.released is True


def test_missing_trigger_log_is_acknowledged_without_execution(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    sqlite_session: Session,
) -> None:
    _bind_task_session(monkeypatch, sqlite_session)

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Unclaimable delivery must not be dispatched")

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", unexpected)

    async_workflow_tasks._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id="missing"),
    )

    assert "Workflow trigger log not found: missing" in caplog.text


def test_execute_workflow_marks_running_before_generation(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    trigger_log = _trigger_log()
    app = _app()
    workflow = _workflow()
    user = make_end_user(app_id="app-1")
    sqlite_session.add_all([trigger_log, app, workflow, user, make_tenant()])
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)
    generated: list[InvokeRequest] = []

    def capture(request: InvokeRequest, *, streaming: bool) -> None:
        assert not streaming
        generated.append(request)

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", capture)

    with pytest.raises(async_workflow_tasks.WorkflowExecutionPublicationError):
        async_workflow_tasks._execute_workflow_common(
            WorkflowTaskData(workflow_trigger_log_id="trigger-1"),
        )

    assert trigger_log.status == WorkflowTriggerStatus.RUNNING
    assert trigger_log.error is None
    assert trigger_log.workflow_run_id is not None
    assert len(generated) == 1
    request = generated[0]
    assert request.app_id == app.id
    assert request.revision_id == workflow.id
    assert request.actor.user_id == user.id
    assert json.loads(request.inputs_json) == {"name": "dify"}
    assert request.root_node_id == "root-1"
    assert request.trigger_delivery_id == trigger_log.id
    assert request.run_id == trigger_log.workflow_run_id


@pytest.mark.parametrize("status", [WorkflowExecutionStatus.SUCCEEDED, WorkflowExecutionStatus.PAUSED])
def test_publication_failure_reconciles_committed_result_without_reexecution(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    status: WorkflowExecutionStatus,
) -> None:
    trigger_log = _trigger_log()
    sqlite_session.add_all([trigger_log, _app(), _workflow(), make_end_user(app_id="app-1"), make_tenant()])
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)
    generated_ids: list[str] = []

    def persist(request: InvokeRequest, *, streaming: bool) -> None:
        assert not streaming
        workflow_run_id = request.run_id
        generated_ids.append(workflow_run_id)
        sqlite_session.add(
            WorkflowRun(
                id=workflow_run_id,
                tenant_id="tenant-1",
                app_id="app-1",
                workflow_id="workflow-1",
                type=WorkflowType.WORKFLOW,
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                version="1",
                status=status,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account-1",
            )
        )
        if status == WorkflowExecutionStatus.PAUSED:
            sqlite_session.add(
                WorkflowPause(workflow_id="workflow-1", workflow_run_id=workflow_run_id, state_object_key="pause-state")
            )
        sqlite_session.commit()

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", persist)
    task_data = WorkflowTaskData(workflow_trigger_log_id=trigger_log.id)
    with pytest.raises(async_workflow_tasks.WorkflowExecutionPublicationError):
        async_workflow_tasks._execute_workflow_common(
            task_data,
        )

    sqlite_session.refresh(trigger_log)
    assert trigger_log.status == WorkflowTriggerStatus.RUNNING
    assert trigger_log.workflow_run_id == generated_ids[0]
    assert sqlite_session.get_one(WorkflowRun, generated_ids[0]).status == status

    # A new task invocation has no in-memory layer receipt. It must reconstruct
    # the result through the persisted identity and leave execution untouched.
    async_workflow_tasks._execute_workflow_common(
        task_data,
    )
    sqlite_session.refresh(trigger_log)
    assert trigger_log.status == (
        WorkflowTriggerStatus.PAUSED if status == WorkflowExecutionStatus.PAUSED else WorkflowTriggerStatus.SUCCEEDED
    )
    assert generated_ids == [trigger_log.workflow_run_id]
    assert trigger_log.error is None


def test_execute_workflow_persists_terminal_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    trigger_log = _trigger_log()
    sqlite_session.add_all([trigger_log, _app(), _workflow(), make_end_user(app_id="app-1"), make_tenant()])
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)

    def dispatch(_request: InvokeRequest, **_kwargs: object) -> None:
        raise RuntimeError("generation failed")

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", dispatch)

    async_workflow_tasks._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id="trigger-1"),
    )

    assert trigger_log.status == WorkflowTriggerStatus.FAILED
    assert trigger_log.error == "generation failed"
    assert isinstance(trigger_log.finished_at, datetime)
    assert trigger_log.finished_at.tzinfo == UTC
    assert trigger_log.elapsed_time is not None
    assert trigger_log.elapsed_time >= 0
    sqlite_session.expire_all()
    stored = sqlite_session.get(WorkflowTriggerLog, trigger_log.id)
    assert stored is not None
    assert stored.status == WorkflowTriggerStatus.FAILED
    assert stored.error == "generation failed"


@pytest.mark.parametrize(
    "terminal_status",
    [
        WorkflowTriggerStatus.SUCCEEDED,
        WorkflowTriggerStatus.FAILED,
        WorkflowTriggerStatus.PAUSED,
        WorkflowTriggerStatus.RATE_LIMITED,
    ],
)
def test_redelivery_does_not_restart_terminal_or_paused_trigger(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    terminal_status: WorkflowTriggerStatus,
) -> None:
    trigger_log = _trigger_log()
    trigger_log.status = terminal_status
    sqlite_session.add(trigger_log)
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Unclaimable delivery must not be dispatched")

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", unexpected)

    async_workflow_tasks._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id=trigger_log.id),
    )

    sqlite_session.refresh(trigger_log)
    assert trigger_log.status == terminal_status


def test_running_trigger_with_unknown_result_is_not_replayed(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    trigger_log = _trigger_log()
    trigger_log.status = WorkflowTriggerStatus.RUNNING
    sqlite_session.add(trigger_log)
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Unclaimable delivery must not be dispatched")

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", unexpected)

    async_workflow_tasks._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id=trigger_log.id),
    )

    sqlite_session.refresh(trigger_log)
    assert trigger_log.status == WorkflowTriggerStatus.FAILED
    assert trigger_log.workflow_run_id is None
    assert trigger_log.error is not None
    assert "automatic replay was refused" in trigger_log.error
    assert trigger_log.finished_at is not None


def test_concurrent_redelivery_does_not_dispatch_twice(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    trigger_log = _trigger_log()
    sqlite_session.add_all([trigger_log, _app(), _workflow(), make_end_user(app_id="app-1"), make_tenant()])
    sqlite_session.commit()
    engine = sqlite_session.get_bind()
    lease_active = False

    @contextmanager
    def create_session() -> Generator[Session]:
        with Session(engine) as session:
            yield session

    @contextmanager
    def hold_execution(_trigger_log_id: str) -> Generator[_OwnedExecutionLease]:
        nonlocal lease_active
        if lease_active:
            raise async_workflow_tasks.WorkflowExecutionBusyError("execution already active")
        lease_active = True
        try:
            yield _OwnedExecutionLease()
        finally:
            lease_active = False

    monkeypatch.setattr(async_workflow_tasks.session_factory, "create_session", create_session)
    monkeypatch.setattr(async_workflow_tasks, "_hold_workflow_execution", hold_execution)
    generator_calls: list[str] = []

    def dispatch(request: InvokeRequest, *, streaming: bool) -> None:
        assert request.trigger_delivery_id == trigger_log.id
        assert not streaming
        generator_calls.append("started")
        with pytest.raises(async_workflow_tasks.WorkflowExecutionBusyError):
            async_workflow_tasks._execute_workflow_common(
                WorkflowTaskData(workflow_trigger_log_id=trigger_log.id),
            )

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", dispatch)

    # This probe's generator only exercises concurrent delivery; it does not
    # publish a terminal result, so the owner must request reconciliation.
    with pytest.raises(async_workflow_tasks.WorkflowExecutionPublicationError):
        async_workflow_tasks._execute_workflow_common(
            WorkflowTaskData(workflow_trigger_log_id=trigger_log.id),
        )

    assert generator_calls == ["started"]


def test_failure_does_not_overwrite_terminal_state_published_by_another_worker(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    trigger_log = _trigger_log()
    sqlite_session.add_all([trigger_log, _app(), _workflow(), make_end_user(app_id="app-1"), make_tenant()])
    sqlite_session.commit()
    engine = sqlite_session.get_bind()
    _bind_task_session(monkeypatch, sqlite_session)

    def dispatch(request: InvokeRequest, *, streaming: bool) -> None:
        assert request.trigger_delivery_id == trigger_log.id
        assert not streaming
        with Session(engine) as winner:
            current = winner.get_one(WorkflowTriggerLog, trigger_log.id)
            current.status = WorkflowTriggerStatus.SUCCEEDED
            current.outputs = '{"answer":"winner"}'
            winner.commit()
        raise RuntimeError("late worker failure")

    monkeypatch.setattr("adapters.app_runner.trigger.dispatch_remote", dispatch)

    async_workflow_tasks._execute_workflow_common(
        WorkflowTaskData(workflow_trigger_log_id=trigger_log.id),
    )

    sqlite_session.expire_all()
    stored = sqlite_session.get_one(WorkflowTriggerLog, trigger_log.id)
    assert stored.status == WorkflowTriggerStatus.SUCCEEDED
    assert stored.outputs == '{"answer":"winner"}'
    assert stored.error is None


@pytest.mark.parametrize(
    "task",
    [
        async_workflow_tasks.execute_workflow_professional,
        async_workflow_tasks.execute_workflow_team,
        async_workflow_tasks.execute_workflow_sandbox,
    ],
)
def test_queue_entrypoints_validate_payload(
    monkeypatch: pytest.MonkeyPatch,
    task: object,
) -> None:
    calls: list[WorkflowTaskData] = []
    monkeypatch.setattr(async_workflow_tasks, "_execute_workflow_common", calls.append)

    assert isinstance(task, _RunnableTask)
    task.run({"workflow_trigger_log_id": "trigger-1"})

    assert calls == [WorkflowTaskData(workflow_trigger_log_id="trigger-1")]
    assert task.acks_late is True
    assert task.reject_on_worker_lost is True


def test_no_local_resume_task() -> None:
    assert "resume_workflow_execution" not in current_app.tasks
    assert "resume_app_execution" not in current_app.tasks


def test_membership_removed_after_enqueue_fails_before_generation(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = make_tenant()
    account = make_account()
    membership = TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER)
    trigger = _trigger_log(created_by_role=CreatorUserRole.ACCOUNT, created_by=account.id)
    sqlite_session.add_all([tenant, account, membership, _app(), _workflow(), trigger])
    sqlite_session.commit()
    sqlite_session.delete(membership)
    sqlite_session.commit()
    _bind_task_session(monkeypatch, sqlite_session)

    with patch("adapters.app_runner.trigger.dispatch_remote") as generator:
        async_workflow_tasks._execute_workflow_common(WorkflowTaskData(workflow_trigger_log_id=trigger.id))

    generator.assert_not_called()
    assert trigger.status == WorkflowTriggerStatus.FAILED
    assert trigger.error == f"User not found: {account.id}"
