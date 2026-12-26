import json
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol, cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from core.repositories.sqlalchemy_workflow_node_execution_repository import SQLAlchemyWorkflowNodeExecutionRepository
from enums.creator import CreatorUserRole
from graphon.entities import WorkflowNodeExecution
from graphon.entities.workflow_node_execution import WorkflowNodeExecutionMetadataKey
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus, WorkflowNodeExecutionStatus, WorkflowType
from models import Account
from models.enums import WorkflowRunTriggeredFrom
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom, WorkflowRun
from models.workflow import WorkflowType as ModelWorkflowType
from services.file_adapters import build_file_service
from tasks.workflow_node_execution_tasks import (
    _create_node_execution_from_domain,
    _update_node_execution_from_domain,
    save_workflow_node_execution_task,
    save_workflow_node_executions_task,
)


def test_celery_update_preserves_workflow_agent_binding_identity() -> None:
    stored = WorkflowNodeExecutionModel(
        process_data='{"workflow_agent_binding_id": "workflow-binding-1"}',
    )
    incoming = WorkflowNodeExecution(
        id="execution-1",
        workflow_id="workflow-1",
        node_id="node-1",
        node_type="agent",
        title="Agent",
        index=1,
        created_at=datetime.now(UTC),
        process_data={"retry": True},
    )

    _update_node_execution_from_domain(stored, incoming)

    assert stored.process_data_dict == {
        "retry": True,
        "workflow_agent_binding_id": "workflow-binding-1",
    }


"""SQLite-backed tests for asynchronous workflow node-execution persistence."""


TENANT_ID = "00000000-0000-0000-0000-000000000010"
APP_ID = "00000000-0000-0000-0000-000000000020"
WORKFLOW_ID = "00000000-0000-0000-0000-000000000030"
WORKFLOW_RUN_ID = "00000000-0000-0000-0000-000000000040"
ACCOUNT_ID = "00000000-0000-0000-0000-000000000050"
EXECUTION_ID = "00000000-0000-0000-0000-000000000060"


class _ExecutionTaskKwargs(TypedDict, closed=True):
    tenant_id: str
    app_id: str
    triggered_from: str
    creator_user_id: str
    creator_user_role: str


class _TaskWithRequestContext(Protocol):
    def push_request(self, *, retries: int) -> None: ...

    def pop_request(self) -> None: ...


def _execution(
    *,
    execution_id: str = EXECUTION_ID,
    status: WorkflowNodeExecutionStatus = WorkflowNodeExecutionStatus.RUNNING,
    inputs: dict[str, object] | None = None,
    process_data: dict[str, object] | None = None,
    outputs: dict[str, object] | None = None,
    error: str | None = None,
    elapsed_time: float = 0,
    created_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> WorkflowNodeExecution:
    return WorkflowNodeExecution(
        id=execution_id,
        node_execution_id="runtime-node-execution-1",
        workflow_id=WORKFLOW_ID,
        workflow_execution_id=WORKFLOW_RUN_ID,
        index=3,
        predecessor_node_id="previous-node",
        node_id="llm-node",
        node_type=BuiltinNodeTypes.LLM,
        title="Generate answer",
        inputs=inputs if inputs is not None else {"question": "hello"},
        process_data=process_data if process_data is not None else {"attempt": 1},
        outputs=outputs,
        status=status,
        error=error,
        elapsed_time=elapsed_time,
        metadata={
            WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: 12,
            WorkflowNodeExecutionMetadataKey.TOTAL_PRICE: Decimal("0.01"),
        },
        created_at=created_at or datetime(2026, 8, 12, 1, tzinfo=UTC),
        finished_at=finished_at,
    )


def _stored_execution(
    *,
    execution_id: str = EXECUTION_ID,
    tenant_id: str = TENANT_ID,
    app_id: str = APP_ID,
    process_data: dict[str, object] | None = None,
) -> WorkflowNodeExecutionModel:
    run = WorkflowNodeExecutionModel(
        id=execution_id,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=WORKFLOW_ID,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id=WORKFLOW_RUN_ID,
        index=1,
        predecessor_node_id=None,
        node_execution_id="old-runtime-id",
        node_id="llm-node",
        node_type=BuiltinNodeTypes.LLM,
        title="Old title",
        agent_workspace_binding_id="00000000-0000-0000-0000-000000000070",
        inputs=json.dumps({"old": "input"}),
        process_data=json.dumps(process_data or {"workflow_agent_binding_id": "workflow-binding-1"}),
        outputs=json.dumps({"old": "output"}),
        status=WorkflowNodeExecutionStatus.RUNNING,
        error=None,
        elapsed_time=0,
        execution_metadata="{}",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=ACCOUNT_ID,
        finished_at=None,
    )
    run.created_at = datetime(2026, 8, 12, 1)
    return run


def test_create_helper_builds_real_mapped_model_with_serialized_runtime_values() -> None:
    execution = _execution(outputs={"answer": "world"})

    model = _create_node_execution_from_domain(
        execution,
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        creator_user_id=ACCOUNT_ID,
        creator_user_role=CreatorUserRole.ACCOUNT,
    )

    assert isinstance(model, WorkflowNodeExecutionModel)
    assert model.id == EXECUTION_ID
    assert model.tenant_id == TENANT_ID
    assert model.workflow_run_id == WORKFLOW_RUN_ID
    assert model.node_type == BuiltinNodeTypes.LLM
    assert model.inputs_dict == {"question": "hello"}
    assert model.process_data_dict == {"attempt": 1}
    assert model.outputs_dict == {"answer": "world"}
    assert json.loads(model.execution_metadata or "{}") == {"total_tokens": 12, "total_price": 0.01}


def test_update_helper_preserves_binding_identity_and_immutable_ownership() -> None:
    stored = _stored_execution()
    incoming = _execution(
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        process_data={"attempt": 2},
        outputs={"answer": "updated"},
        elapsed_time=1.25,
        finished_at=datetime(2026, 8, 12, 1, 0, 2, tzinfo=UTC),
    )

    _update_node_execution_from_domain(stored, incoming)

    assert stored.tenant_id == TENANT_ID
    assert stored.app_id == APP_ID
    assert stored.workflow_id == WORKFLOW_ID
    assert stored.created_by == ACCOUNT_ID
    assert stored.node_execution_id == "old-runtime-id"
    assert stored.process_data_dict == {
        "attempt": 2,
        "workflow_agent_binding_id": "workflow-binding-1",
    }
    assert stored.outputs_dict == {"answer": "updated"}
    assert stored.status is WorkflowNodeExecutionStatus.SUCCEEDED
    assert stored.elapsed_time == 1.25


def test_task_creates_and_commits_node_execution(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    execution = _execution(outputs={"answer": "created"})

    result = save_workflow_node_execution_task.run(
        execution_data=execution.model_dump(),
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
        creator_user_id=ACCOUNT_ID,
        creator_user_role=CreatorUserRole.ACCOUNT.value,
    )

    assert result is True
    with sqlite_session_factory() as observer:
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.tenant_id == TENANT_ID
        assert persisted.app_id == APP_ID
        assert persisted.outputs_dict == {"answer": "created"}
        assert persisted.created_by_role is CreatorUserRole.ACCOUNT
        assert persisted.created_by == ACCOUNT_ID


def test_task_updates_only_mutable_execution_state(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(_stored_execution())
    finished_at = datetime(2026, 8, 12, 1, 0, 3, tzinfo=UTC)
    execution = _execution(
        status=WorkflowNodeExecutionStatus.FAILED,
        inputs={"question": "updated"},
        process_data={"attempt": 3},
        outputs={"partial": True},
        error="provider failed",
        elapsed_time=2.5,
        created_at=datetime(2026, 8, 12, 2, tzinfo=UTC),
        finished_at=finished_at,
    )

    result = save_workflow_node_execution_task.run(
        execution_data=execution.model_dump(),
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP.value,
        creator_user_id="different-account",
        creator_user_role=CreatorUserRole.END_USER.value,
    )

    assert result is True
    with sqlite_session_factory() as observer:
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.triggered_from is WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
        assert persisted.created_by_role is CreatorUserRole.ACCOUNT
        assert persisted.created_by == ACCOUNT_ID
        assert persisted.created_at == datetime(2026, 8, 12, 1)
        assert persisted.inputs_dict == {"question": "updated"}
        assert persisted.process_data_dict == {
            "attempt": 3,
            "workflow_agent_binding_id": "workflow-binding-1",
        }
        assert persisted.outputs_dict == {"partial": True}
        assert persisted.status is WorkflowNodeExecutionStatus.FAILED
        assert persisted.error == "provider failed"
        assert persisted.elapsed_time == 2.5
        assert persisted.finished_at == finished_at.replace(tzinfo=None)


def test_task_does_not_overwrite_same_id_from_another_tenant(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    other_tenant_id = "00000000-0000-0000-0000-000000000099"
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(_stored_execution(tenant_id=other_tenant_id))
    retry = MagicMock(side_effect=RuntimeError("retry requested"))
    monkeypatch.setattr(save_workflow_node_execution_task, "retry", retry)

    with pytest.raises(RuntimeError, match="retry requested"):
        save_workflow_node_execution_task.run(
            execution_data=_execution(outputs={"unsafe": True}).model_dump(),
            tenant_id=TENANT_ID,
            app_id=APP_ID,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
            creator_user_id=ACCOUNT_ID,
            creator_user_role=CreatorUserRole.ACCOUNT.value,
        )

    retry.assert_called_once()
    assert retry.call_args.kwargs["countdown"] == 60
    with sqlite_session_factory() as observer:
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.tenant_id == other_tenant_id
        assert persisted.outputs_dict == {"old": "output"}


def test_task_retries_invalid_payload_without_committing(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    retry = MagicMock(side_effect=RuntimeError("retry requested"))
    monkeypatch.setattr(save_workflow_node_execution_task, "retry", retry)
    invalid_payload = _execution().model_dump()
    invalid_payload["node_id"] = None

    with pytest.raises(RuntimeError, match="retry requested"):
        save_workflow_node_execution_task.run(
            execution_data=invalid_payload,
            tenant_id=TENANT_ID,
            app_id=APP_ID,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
            creator_user_id=ACCOUNT_ID,
            creator_user_role=CreatorUserRole.ACCOUNT.value,
        )

    retry.assert_called_once()
    with sqlite_session_factory() as observer:
        assert observer.get(WorkflowNodeExecutionModel, EXECUTION_ID) is None


def test_task_uses_exponential_retry_delay_for_redelivery(monkeypatch: pytest.MonkeyPatch) -> None:
    retry = MagicMock(side_effect=RuntimeError("retry requested"))
    monkeypatch.setattr(save_workflow_node_execution_task, "retry", retry)
    task = cast(_TaskWithRequestContext, save_workflow_node_execution_task)

    task.push_request(retries=2)
    try:
        with pytest.raises(RuntimeError, match="retry requested"):
            save_workflow_node_execution_task.run(
                execution_data={"id": EXECUTION_ID},
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
                creator_user_id=ACCOUNT_ID,
                creator_user_role=CreatorUserRole.ACCOUNT.value,
            )
    finally:
        task.pop_request()

    assert retry.call_args.kwargs["countdown"] == 240


def test_task_repeated_delivery_updates_one_row(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    created_at = datetime(2026, 8, 12, 1, tzinfo=UTC)
    first = _execution(created_at=created_at, outputs={"delivery": 1})
    second = _execution(
        created_at=created_at + timedelta(minutes=1),
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        outputs={"delivery": 2},
        finished_at=created_at + timedelta(seconds=5),
    )
    task_kwargs: _ExecutionTaskKwargs = {
        "tenant_id": TENANT_ID,
        "app_id": APP_ID,
        "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
        "creator_user_id": ACCOUNT_ID,
        "creator_user_role": CreatorUserRole.ACCOUNT.value,
    }

    assert save_workflow_node_execution_task.run(execution_data=first.model_dump(), **task_kwargs)
    assert save_workflow_node_execution_task.run(execution_data=second.model_dump(), **task_kwargs)

    with sqlite_session_factory() as observer:
        assert observer.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel)) == 1
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.outputs_dict == {"delivery": 2}
    assert persisted.created_at == created_at.replace(tzinfo=None)


@pytest.mark.usefixtures("sqlite_session_factory")
def test_task_fences_upload_files_newly_referenced_by_insert_and_update(monkeypatch: pytest.MonkeyPatch) -> None:
    fenced: list[tuple[str, list[object], list[object], list[object], list[object]]] = []

    def record_fence(
        session: Session,
        *,
        tenant_id: str,
        previous_payloads: Iterable[object] = (),
        current_payloads: Iterable[object] = (),
        previous_result_payloads: Iterable[object] = (),
        current_result_payloads: Iterable[object] = (),
        direct_upload_file_ids: Iterable[str] = (),
    ) -> None:
        assert session.in_transaction()
        assert not list(direct_upload_file_ids)
        fenced.append(
            (
                tenant_id,
                list(previous_payloads),
                list(current_payloads),
                list(previous_result_payloads),
                list(current_result_payloads),
            )
        )

    monkeypatch.setattr(
        "tasks.workflow_node_execution_tasks.lock_new_workflow_upload_file_references",
        record_fence,
    )
    created_at = datetime(2026, 8, 12, 1, tzinfo=UTC)
    first = _execution(created_at=created_at, outputs={"delivery": 1})
    second = _execution(
        created_at=created_at,
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        outputs={"delivery": 2},
        finished_at=created_at + timedelta(seconds=5),
    )
    task_kwargs: _ExecutionTaskKwargs = {
        "tenant_id": TENANT_ID,
        "app_id": APP_ID,
        "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
        "creator_user_id": ACCOUNT_ID,
        "creator_user_role": CreatorUserRole.ACCOUNT.value,
    }

    assert save_workflow_node_execution_task.run(execution_data=first.model_dump(), **task_kwargs)
    assert save_workflow_node_execution_task.run(execution_data=second.model_dump(), **task_kwargs)

    assert [(tenant_id, *(len(payloads) for payloads in groups)) for tenant_id, *groups in fenced] == [
        (TENANT_ID, 0, 1, 0, 3),
        (TENANT_ID, 1, 1, 3, 3),
    ]
    inserted_outputs = fenced[0][4][1]
    previous_outputs = fenced[1][3][1]
    updated_outputs = fenced[1][4][1]
    assert isinstance(inserted_outputs, str)
    assert isinstance(previous_outputs, str)
    assert isinstance(updated_outputs, str)
    assert json.loads(inserted_outputs) == {"delivery": 1}
    assert json.loads(previous_outputs) == {"delivery": 1}
    assert json.loads(updated_outputs) == {"delivery": 2}


@pytest.mark.parametrize(
    "terminal_status",
    [
        WorkflowNodeExecutionStatus.SUCCEEDED,
        WorkflowNodeExecutionStatus.FAILED,
        WorkflowNodeExecutionStatus.EXCEPTION,
        WorkflowNodeExecutionStatus.STOPPED,
    ],
)
@pytest.mark.parametrize(
    "late_status",
    [WorkflowNodeExecutionStatus.RUNNING, WorkflowNodeExecutionStatus.PAUSED, WorkflowNodeExecutionStatus.RETRY],
)
def test_task_out_of_order_live_delivery_does_not_revive_finished_node(
    sqlite_session_factory: sessionmaker[Session],
    terminal_status: WorkflowNodeExecutionStatus,
    late_status: WorkflowNodeExecutionStatus,
) -> None:
    """The finish save can be delivered before the start save of the same execution."""
    created_at = datetime(2026, 8, 12, 1, tzinfo=UTC)
    finished_at = created_at + timedelta(seconds=5)
    finished = _execution(
        created_at=created_at,
        status=terminal_status,
        outputs={"answer": "final"},
        elapsed_time=5,
        finished_at=finished_at,
    )
    late = _execution(created_at=created_at, status=late_status)
    task_kwargs: _ExecutionTaskKwargs = {
        "tenant_id": TENANT_ID,
        "app_id": APP_ID,
        "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
        "creator_user_id": ACCOUNT_ID,
        "creator_user_role": CreatorUserRole.ACCOUNT.value,
    }

    assert save_workflow_node_execution_task.run(execution_data=finished.model_dump(), **task_kwargs)
    assert save_workflow_node_execution_task.run(execution_data=late.model_dump(), **task_kwargs)

    with sqlite_session_factory() as observer:
        assert observer.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel)) == 1
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.status == terminal_status
        assert persisted.outputs_dict == {"answer": "final"}
        assert persisted.elapsed_time == 5
        assert persisted.finished_at == finished_at.replace(tzinfo=None)


@pytest.mark.parametrize(
    ("competing_status", "delivered_status"),
    [
        pytest.param(
            WorkflowNodeExecutionStatus.RUNNING,
            WorkflowNodeExecutionStatus.SUCCEEDED,
            id="start-wins-insert",
        ),
        pytest.param(
            WorkflowNodeExecutionStatus.SUCCEEDED,
            WorkflowNodeExecutionStatus.RUNNING,
            id="finish-wins-insert",
        ),
    ],
)
def test_task_applies_delivery_as_update_when_concurrent_delivery_inserts_first(
    sqlite_session_factory: sessionmaker[Session],
    competing_status: WorkflowNodeExecutionStatus,
    delivered_status: WorkflowNodeExecutionStatus,
) -> None:
    """Two deliveries for one execution can both miss the row and both try to insert it.

    The task is called directly, so a delivery that still fell back to a Celery retry would
    raise here instead of returning ``True``.
    """
    created_at = datetime(2026, 8, 12, 1, tzinfo=UTC)
    finished_at = created_at + timedelta(seconds=5)

    def delivery(status: WorkflowNodeExecutionStatus) -> WorkflowNodeExecution:
        if status == WorkflowNodeExecutionStatus.SUCCEEDED:
            return _execution(
                created_at=created_at,
                status=status,
                outputs={"answer": "final"},
                finished_at=finished_at,
            )
        return _execution(created_at=created_at, status=status)

    competing = delivery(competing_status)
    competing_inserts: list[str] = []

    def insert_competing_row(*_: object) -> None:
        # Runs after the task looked for the row and before it writes its own insert.
        if not competing_inserts:
            competing_inserts.append(competing.id)
            with sqlite_session_factory.begin() as competing_session:
                competing_session.add(
                    _create_node_execution_from_domain(
                        competing,
                        TENANT_ID,
                        APP_ID,
                        WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                        ACCOUNT_ID,
                        CreatorUserRole.ACCOUNT,
                    )
                )

    event.listen(sqlite_session_factory, "before_flush", insert_competing_row)
    try:
        result = save_workflow_node_execution_task.run(
            execution_data=delivery(delivered_status).model_dump(),
            tenant_id=TENANT_ID,
            app_id=APP_ID,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
            creator_user_id=ACCOUNT_ID,
            creator_user_role=CreatorUserRole.ACCOUNT.value,
        )
    finally:
        event.remove(sqlite_session_factory, "before_flush", insert_competing_row)

    assert result is True
    assert competing_inserts == [EXECUTION_ID]
    with sqlite_session_factory() as observer:
        assert observer.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel)) == 1
        persisted = observer.get(WorkflowNodeExecutionModel, EXECUTION_ID)
        assert persisted is not None
        assert persisted.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert persisted.outputs_dict == {"answer": "final"}
        assert persisted.finished_at == finished_at.replace(tzinfo=None)


@pytest.mark.parametrize("writer", ["celery", "celery-batch", "sql", "sql-batch", "sql-data"])
@pytest.mark.parametrize("existing", [False, True])
def test_delayed_nonterminal_node_write_cannot_revive_or_insert_a_live_node_after_stop(
    sqlite_session_factory: sessionmaker[Session], writer: str, existing: bool
) -> None:
    finished_at = datetime(2026, 8, 12, 1, 1)
    with sqlite_session_factory.begin() as session:
        session.add(
            WorkflowRun(
                id=WORKFLOW_RUN_ID,
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                workflow_id=WORKFLOW_ID,
                type=ModelWorkflowType(WorkflowType.WORKFLOW),
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                version="1",
                status=WorkflowExecutionStatus.STOPPED,
                error="User requested stop",
                stop_requested_at=finished_at,
                finished_at=finished_at,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=ACCOUNT_ID,
            )
        )
    for status in (
        WorkflowNodeExecutionStatus.RUNNING,
        WorkflowNodeExecutionStatus.PAUSED,
        WorkflowNodeExecutionStatus.RETRY,
    ):
        with sqlite_session_factory.begin() as session:
            previous = session.get(WorkflowNodeExecutionModel, EXECUTION_ID)
            if previous is not None:
                session.delete(previous)
                session.flush()
            if existing:
                node = _stored_execution()
                node.status = WorkflowNodeExecutionStatus.FAILED
                node.finished_at = finished_at
                node.error = "User requested stop"
                session.add(node)
        execution = _execution(status=status)
        if writer.startswith("celery"):
            kwargs: _ExecutionTaskKwargs = {
                "tenant_id": TENANT_ID,
                "app_id": APP_ID,
                "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
                "creator_user_id": ACCOUNT_ID,
                "creator_user_role": CreatorUserRole.ACCOUNT.value,
            }
            if writer == "celery":
                assert save_workflow_node_execution_task.run(execution_data=execution.model_dump(), **kwargs)
            else:
                assert save_workflow_node_executions_task.run(executions_data=[execution.model_dump()], **kwargs)
        else:
            user = Account(name="Test", email="test@example.com")
            user.id = ACCOUNT_ID
            repository = SQLAlchemyWorkflowNodeExecutionRepository(
                session_factory=sqlite_session_factory,
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                user=user,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                files=build_file_service(session_factory=sqlite_session_factory),
            )
            if writer == "sql":
                repository.save(execution)
            elif writer == "sql-batch":
                repository.save_many([execution])
            else:
                repository._save_execution_data(execution)
        with sqlite_session_factory() as session:
            stored = session.get(WorkflowNodeExecutionModel, EXECUTION_ID)
            assert stored is not None
            assert stored.status == WorkflowNodeExecutionStatus.FAILED
            assert stored.finished_at == finished_at
            assert stored.error == "User requested stop"


@pytest.mark.parametrize(
    "status",
    [WorkflowNodeExecutionStatus.RUNNING, WorkflowNodeExecutionStatus.PAUSED, WorkflowNodeExecutionStatus.RETRY],
)
def test_delayed_write_preserves_node_cleanup_before_workflow_summary_finishes(
    sqlite_session_factory: sessionmaker[Session], status: WorkflowNodeExecutionStatus
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(
            WorkflowRun(
                id=WORKFLOW_RUN_ID,
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                workflow_id=WORKFLOW_ID,
                type=ModelWorkflowType(WorkflowType.WORKFLOW),
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                version="1",
                status=WorkflowExecutionStatus.RUNNING,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=ACCOUNT_ID,
            )
        )
        node = _stored_execution()
        node.status = WorkflowNodeExecutionStatus.FAILED
        node.finished_at = datetime(2026, 8, 12, 1, 1)
        node.elapsed_time = 60
        node.error = "Execution aborted"
        session.add(node)
        session.flush()
        original = dict(session.execute(select(WorkflowNodeExecutionModel.__table__)).mappings().one())

    assert save_workflow_node_execution_task.run(
        execution_data=_execution(status=status).model_dump(),
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN.value,
        creator_user_id=ACCOUNT_ID,
        creator_user_role=CreatorUserRole.ACCOUNT.value,
    )

    with sqlite_session_factory() as session:
        assert dict(session.execute(select(WorkflowNodeExecutionModel.__table__)).mappings().one()) == original
        run = session.get(WorkflowRun, WORKFLOW_RUN_ID)
        assert run is not None
        assert run.status == WorkflowExecutionStatus.RUNNING
        assert run.stop_requested_at is None
