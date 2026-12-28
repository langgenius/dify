from collections.abc import Callable
from datetime import datetime
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from kombu.serialization import dumps, loads
from pydantic import JsonValue
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.repositories.celery_workflow_node_execution_repository import CeleryWorkflowNodeExecutionRepository
from core.repositories.sqlalchemy_workflow_node_execution_repository import SQLAlchemyWorkflowNodeExecutionRepository
from core.workflow.node_execution import WorkflowNodeExecution as DifyWorkflowNodeExecution
from core.workflow.node_execution_process_data import WORKFLOW_TOOL_ROOT_APP_ID_KEY
from enums.creator import CreatorUserRole
from extensions.logstore.aliyun_logstore import AliyunLogStore
from extensions.logstore.repositories.logstore_workflow_node_execution_repository import (
    LogstoreWorkflowNodeExecutionRepository,
)
from graphon.entities.workflow_node_execution import WorkflowNodeExecution
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.variables.segments import ArrayFileSegment, ArrayObjectSegment, StringSegment
from libs.datetime_utils import naive_utc_now
from models import Account, EndUser
from models.enums import ExecutionOffLoadType
from models.model import UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
)
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.file_adapters import build_file_service
from services.workflow.persistence import WorkflowNodeExecutionRepository
from tasks import workflow_node_execution_tasks
from tasks.workflow_node_execution_tasks import (
    save_workflow_node_execution_task,
    save_workflow_node_executions_task,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account, make_end_user, make_tenant, make_upload_file

"""
Unit tests for CeleryWorkflowNodeExecutionRepository.

These tests verify the Celery-based asynchronous storage functionality
for workflow node execution data.
"""


RESOURCE_TENANT_ID = "resource-tenant-id"

type ExecutionPayload = dict[str, JsonValue | datetime]


def _repository(
    session_factory: sessionmaker[Session],
    tenant_id: str,
    user: Account | EndUser,
    app_id: str | None,
    triggered_from: WorkflowNodeExecutionTriggeredFrom | None,
) -> CeleryWorkflowNodeExecutionRepository:
    return CeleryWorkflowNodeExecutionRepository(
        session_factory=session_factory,
        tenant_id=tenant_id,
        user=user,
        app_id=app_id,
        triggered_from=triggered_from,
        files=build_file_service(session_factory=session_factory),
    )


def _run_repository(
    session_factory: sessionmaker[Session], user: Account | EndUser
) -> CeleryWorkflowNodeExecutionRepository:
    """Build the repository a workflow run of ``test-app`` in the resource tenant uses."""
    return _repository(
        session_factory, RESOURCE_TENANT_ID, user, "test-app", WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
    )


def _account_in_another_workspace() -> Account:
    return make_account(account_id="account-2", tenant=make_tenant(tenant_id="current-tenant"))


def _run_id(execution: WorkflowNodeExecution) -> str:
    """Return the workflow execution id of a sample node execution, asserting it is set."""
    assert execution.workflow_execution_id is not None
    return execution.workflow_execution_id


class TestCeleryWorkflowNodeExecutionRepositoryCases:
    @staticmethod
    @pytest.fixture
    def account() -> Account:
        return _account_in_another_workspace()

    @staticmethod
    @pytest.fixture
    def end_user() -> EndUser:
        return make_end_user()

    @staticmethod
    @pytest.fixture
    def sample_workflow_node_execution() -> WorkflowNodeExecution:
        """Sample WorkflowNodeExecution for testing."""
        return WorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id=str(uuid4()),
            index=1,
            node_id="test_node",
            node_type=BuiltinNodeTypes.START,
            title="Test Node",
            inputs={"input1": "value1"},
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_at=naive_utc_now(),
        )

    class TestCeleryWorkflowNodeExecutionRepository:
        """Test cases for CeleryWorkflowNodeExecutionRepository."""

        @pytest.mark.parametrize("writer", ["save", "save_many"])
        def test_async_save_preserves_typed_cache_and_plain_history(
            self,
            writer: str,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            repo = _run_repository(sqlite_session_factory, account)
            literal_object = {"value_type": "string", "value": "user data"}
            execution = sample_workflow_node_execution
            execution.node_type = BuiltinNodeTypes.TOOL
            execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
            execution.inputs = {"prompt": StringSegment(value="input")}
            execution.process_data = {"nested": {"messages": [StringSegment(value="processing")]}}
            execution.outputs = {
                "text": StringSegment(value="done"),
                "files": ArrayFileSegment(value=[]),
                "json": ArrayObjectSegment(value=[literal_object]),
                "literal_object": literal_object,
            }
            task = save_workflow_node_execution_task if writer == "save" else save_workflow_node_executions_task
            with patch.object(task, "delay") as delay:
                if writer == "save":
                    repo.save(execution)
                else:
                    repo.save_many([execution])

            delay.assert_called_once()
            assert task.run(**delay.call_args.kwargs) is True

            expected_outputs = {
                "text": "done",
                "files": list[object](),
                "json": [literal_object],
                "literal_object": literal_object,
            }
            with sqlite_session_factory() as observer:
                stored = observer.get(WorkflowNodeExecutionModel, execution.id)
                assert stored is not None
                assert stored.inputs_dict == {"prompt": "input"}
                assert stored.process_data_dict == {"nested": {"messages": ["processing"]}}
                assert stored.outputs_dict == expected_outputs

            (cached,) = repo.get_by_workflow_execution(_run_id(execution))
            assert cached is execution
            assert cached.inputs is not None
            assert cached.process_data is not None
            assert cached.outputs is not None
            nested_messages = cached.process_data["nested"]
            assert isinstance(nested_messages, dict)
            assert isinstance(cached.inputs["prompt"], StringSegment)
            assert isinstance(nested_messages["messages"][0], StringSegment)
            assert isinstance(cached.outputs["text"], StringSegment)
            assert isinstance(cached.outputs["files"], ArrayFileSegment)
            assert isinstance(cached.outputs["json"], ArrayObjectSegment)
            assert cached.outputs["literal_object"] == literal_object

            history_repo = _run_repository(sqlite_session_factory, account)
            (restored,) = history_repo.get_by_workflow_execution(_run_id(execution))
            assert restored.inputs == {"prompt": "input"}
            assert restored.process_data == {"nested": {"messages": ["processing"]}}
            assert restored.outputs == expected_outputs

        def test_trace_read_keeps_source_nodes_out_of_runtime_cache(
            self,
            sqlite_session_factory: sessionmaker[Session],
            end_user: EndUser,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            caller = _repository(
                session_factory=sqlite_session_factory,
                tenant_id=RESOURCE_TENANT_ID,
                user=end_user,
                app_id="caller-app",
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            )
            root = sample_workflow_node_execution
            caller.save_synchronously(root)
            source = caller.for_workflow_tool("source-app")
            child = root.model_copy(
                update={
                    "id": "child",
                    "node_execution_id": "child",
                    "process_data": {WORKFLOW_TOOL_ROOT_APP_ID_KEY: "caller-app"},
                }
            )
            source.save_synchronously(child)
            assert [node.id for node in caller.get_by_workflow_execution(_run_id(root))] == [root.id]
            assert [node.id for node in source.get_by_workflow_execution(_run_id(root))] == [child.id]
            assert [node.id for node in caller.get_by_workflow_execution(_run_id(root))] == [root.id]

        @patch("core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task")
        def test_workflow_tool_scope_keeps_async_backend_and_isolates_same_app_history(
            self,
            mock_task: Mock,
            sqlite_session_factory: sessionmaker[Session],
            end_user: EndUser,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            caller = _repository(
                session_factory=sqlite_session_factory,
                tenant_id=RESOURCE_TENANT_ID,
                user=end_user,
                app_id="caller-app",
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            )
            source = caller.for_workflow_tool("caller-app")
            root_node = sample_workflow_node_execution
            source_node = root_node.model_copy(update={"id": "source-exec", "node_execution_id": "source-exec"})
            caller.save_synchronously(root_node)
            source.save_synchronously(source_node)
            source_node.status = WorkflowNodeExecutionStatus.SUCCEEDED
            source_node.outputs = {"answer": "ok"}
            source.save_with_execution_data(source_node)

            assert [node.id for node in caller.get_by_workflow_execution(_run_id(root_node))] == [root_node.id]
            assert [node.id for node in source.get_by_workflow_execution(_run_id(root_node))] == [source_node.id]
            restored_source = caller.for_workflow_tool("caller-app")
            assert [node.id for node in restored_source.get_by_workflow_execution(_run_id(root_node))] == [
                source_node.id
            ]
            mock_task.delay.assert_called_once_with(
                execution_data=source_node.model_dump(),
                tenant_id=RESOURCE_TENANT_ID,
                app_id="caller-app",
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL.value,
                creator_user_id=end_user.id,
                creator_user_role="end_user",
            )

        @pytest.mark.parametrize(
            ("make_user", "tenant_id", "app_id", "triggered_from", "created_by", "created_by_role"),
            [
                pytest.param(
                    _account_in_another_workspace,
                    "tenant-a",
                    "app-a",
                    WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    "account-2",
                    CreatorUserRole.ACCOUNT,
                    id="account-in-another-workspace",
                ),
                pytest.param(
                    make_account,
                    "tenant-b",
                    "app-b",
                    WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                    "account-1",
                    CreatorUserRole.ACCOUNT,
                    id="account-without-current-workspace",
                ),
                pytest.param(
                    make_end_user,
                    "tenant-c",
                    "app-c",
                    WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    "end-user-1",
                    CreatorUserRole.END_USER,
                    id="end-user",
                ),
            ],
        )
        def test_save_queues_the_complete_execution_for_the_resource_owner(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session_factory: sessionmaker[Session],
            sample_workflow_node_execution: WorkflowNodeExecution,
            make_user: Callable[[], Account | EndUser],
            tenant_id: str,
            app_id: str,
            triggered_from: WorkflowNodeExecutionTriggeredFrom,
            created_by: str,
            created_by_role: CreatorUserRole,
        ) -> None:
            expected_payloads = [sample_workflow_node_execution.model_dump()]

            def deliver(
                *,
                execution_data: ExecutionPayload,
                tenant_id: str,
                app_id: str,
                triggered_from: str,
                creator_user_id: str,
                creator_user_role: str,
            ) -> None:
                assert execution_data == expected_payloads.pop(0)
                save_workflow_node_execution_task.run(
                    execution_data=execution_data,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    triggered_from=triggered_from,
                    creator_user_id=creator_user_id,
                    creator_user_role=creator_user_role,
                )

            monkeypatch.setattr(save_workflow_node_execution_task, "delay", deliver)
            repo = _repository(sqlite_session_factory, tenant_id, make_user(), app_id, triggered_from)

            repo.save(sample_workflow_node_execution)

            assert expected_payloads == []
            with sqlite_session_factory() as session:
                stored = session.get(WorkflowNodeExecutionModel, sample_workflow_node_execution.id)
                assert stored is not None
                assert (stored.tenant_id, stored.app_id, stored.triggered_from) == (tenant_id, app_id, triggered_from)
                assert (stored.created_by, stored.created_by_role) == (created_by, created_by_role)
                assert stored.inputs_dict == {"input1": "value1"}

        def test_init_without_tenant_id_raises_error(self, sqlite_session_factory: sessionmaker[Session]) -> None:
            """Test that initialization fails without tenant_id."""
            with pytest.raises(ValueError, match="tenant_id is required"):
                _repository(
                    session_factory=sqlite_session_factory,
                    tenant_id="",
                    user=make_account(),
                    app_id="test-app",
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                )

        def test_save_synchronously_uses_sql_repository_without_queueing(
            self,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            repo = _run_repository(sqlite_session_factory, account)
            repo.save_synchronously(sample_workflow_node_execution)

            with sqlite_session_factory() as observer:
                stored = observer.get(WorkflowNodeExecutionModel, sample_workflow_node_execution.id)
                assert stored is not None
                assert stored.id == sample_workflow_node_execution.id
            assert repo._execution_cache[sample_workflow_node_execution.id] is sample_workflow_node_execution

        @patch("core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task")
        def test_save_handles_celery_failure(
            self,
            mock_task: Mock,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            """Test that save operation handles Celery task failures."""
            mock_task.delay.side_effect = Exception("Celery is down")

            repo = _run_repository(sqlite_session_factory, account)

            with pytest.raises(Exception, match="Celery is down"):
                repo.save(sample_workflow_node_execution)

        @patch("core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task")
        def test_get_by_workflow_execution_from_cache(
            self,
            mock_task: Mock,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            """Test that get_by_workflow_execution retrieves executions from cache."""
            repo = _run_repository(sqlite_session_factory, account)

            # Save execution to cache first
            repo.save(sample_workflow_node_execution)

            workflow_execution_id = _run_id(sample_workflow_node_execution)
            result = repo.get_by_workflow_execution(workflow_execution_id)

            # Verify results were retrieved from cache
            assert len(result) == 1
            assert result[0].id == sample_workflow_node_execution.id
            assert result[0] is sample_workflow_node_execution

        def test_get_by_workflow_execution_empty(
            self, sqlite_session_factory: sessionmaker[Session], account: Account
        ) -> None:
            """Nothing is cached and nothing is stored."""
            repo = _run_repository(sqlite_session_factory, account)

            assert repo.get_by_workflow_execution("workflow-run-id") == []

        def test_get_by_workflow_execution_loads_persisted_executions_on_cache_miss(
            self,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            _run_repository(sqlite_session_factory, account).save_synchronously(sample_workflow_node_execution)
            repo = _run_repository(sqlite_session_factory, account)

            (loaded,) = repo.get_by_workflow_execution(_run_id(sample_workflow_node_execution))

            assert loaded.id == sample_workflow_node_execution.id
            assert loaded.inputs == {"input1": "value1"}
            (cached,) = repo.get_by_workflow_execution(_run_id(sample_workflow_node_execution))
            assert cached is loaded

        @patch("core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task")
        def test_get_by_workflow_execution_merges_database_and_newer_cache(
            self,
            mock_task: Mock,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            historical = sample_workflow_node_execution.model_copy(
                update={
                    "id": str(uuid4()),
                    "node_execution_id": str(uuid4()),
                    "index": 0,
                    "node_id": "start",
                }
            )
            writer = _run_repository(sqlite_session_factory, account)
            writer.save_synchronously(sample_workflow_node_execution.model_copy(deep=True))
            writer.save_synchronously(historical)
            repo = _run_repository(sqlite_session_factory, account)
            sample_workflow_node_execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
            repo.save(sample_workflow_node_execution)

            result = repo.get_by_workflow_execution(_run_id(sample_workflow_node_execution))

            assert len(result) == 2
            results_by_id = {execution.id: execution for execution in result}
            assert set(results_by_id) == {historical.id, sample_workflow_node_execution.id}
            assert results_by_id[sample_workflow_node_execution.id] is sample_workflow_node_execution

        @patch("core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task")
        def test_multiple_executions_same_workflow(
            self,
            mock_task: Mock,
            sqlite_session_factory: sessionmaker[Session],
            account: Account,
            sample_workflow_node_execution: WorkflowNodeExecution,
        ) -> None:
            """Queued executions of one run are returned in the order they were saved."""
            repo = _run_repository(sqlite_session_factory, account)
            second = sample_workflow_node_execution.model_copy(
                update={
                    "id": str(uuid4()),
                    "node_execution_id": str(uuid4()),
                    "index": 0,
                    "node_id": "node2",
                    "node_type": BuiltinNodeTypes.LLM,
                }
            )

            repo.save(sample_workflow_node_execution)
            repo.save(second)

            first_result, second_result = repo.get_by_workflow_execution(_run_id(sample_workflow_node_execution))
            assert first_result is sample_workflow_node_execution
            assert second_result is second


"""Batch cleanup persists exact records without losing ownership or stored data."""


def _execution() -> DifyWorkflowNodeExecution:
    return DifyWorkflowNodeExecution(
        id=str(uuid4()),
        node_execution_id=str(uuid4()),
        workflow_id="source-workflow",
        workflow_execution_id="root-run",
        triggered_from_workflow_id="caller-workflow",
        triggered_from_node_execution_id="caller-execution",
        index=1,
        node_id="tool",
        node_type="tool",
        title="Nested tool",
        created_at=datetime(2026, 9, 23),
        process_data={"workflow_agent_binding_id": "binding"},
    )


class TestWorkflowNodeExecutionBatchCases:
    @staticmethod
    @pytest.mark.parametrize("backend", ["sql", "celery", "logstore"])
    def test_batch_creates_missing_rows_and_updates_only_supplied_records(
        sqlite_session_factory: sessionmaker[Session],
        sqlite_engine: Engine,
        monkeypatch: pytest.MonkeyPatch,
        backend: str,
    ) -> None:
        expiring_session_factory = sessionmaker(sqlite_engine)
        sql = SQLAlchemyWorkflowNodeExecutionRepository(
            expiring_session_factory,
            "tenant",
            make_account(),
            "source-app",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            files=build_file_service(session_factory=expiring_session_factory),
        )
        existing, missing, untouched = (_execution() for _ in range(3))
        sql.save(existing)
        sql.save(untouched)
        with sqlite_session_factory.begin() as session:
            session.add(make_upload_file(file_id="offloaded-inputs", tenant_id="tenant"))
            row = session.get(WorkflowNodeExecutionModel, existing.id)
            assert row is not None
            row.inputs = '{"large": "stored preview"}'
            session.add(
                WorkflowNodeExecutionOffload(
                    tenant_id="tenant",
                    app_id="source-app",
                    node_execution_id=existing.id,
                    type_=ExecutionOffLoadType.INPUTS,
                    file_id="offloaded-inputs",
                )
            )
        existing.inputs = {"large": "full content restored from offload"}
        for execution in (existing, missing):
            execution.status = WorkflowNodeExecutionStatus.FAILED
            execution.error = "workflow stopped"
            execution.finished_at = datetime(2026, 9, 23, 0, 0, 1)
            execution.process_data = {"partial": "result"}

        queued: list[dict[str, object]] = []
        logstore_records: list[dict[str, str]] = []
        if backend == "celery":
            task = workflow_node_execution_tasks.save_workflow_node_executions_task
            monkeypatch.setattr(task, "delay", lambda **kwargs: queued.append(kwargs))
            repository = _repository(
                expiring_session_factory,
                "tenant",
                make_account(),
                "source-app",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            )
        elif backend == "logstore":
            apply_config_overrides(monkeypatch, LOGSTORE_DUAL_WRITE_ENABLED=True)
            monkeypatch.setattr(AliyunLogStore, "_instance", None)
            monkeypatch.setattr(AliyunLogStore, "_initialized", False)
            monkeypatch.setenv("ALIYUN_SLS_ENDPOINT", "localhost")
            monkeypatch.setattr(AliyunLogStore, "_check_endpoint_connectivity", staticmethod(lambda *_: None))
            monkeypatch.setattr(
                AliyunLogStore,
                "put_log",
                lambda _self, _name, record: logstore_records.append(dict(record)),
            )
            repository = LogstoreWorkflowNodeExecutionRepository(
                expiring_session_factory,
                "tenant",
                make_account(),
                "source-app",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                files=build_file_service(session_factory=expiring_session_factory),
            )
        else:
            repository = sql

        commits: list[None] = []
        event.listen(sqlite_engine, "commit", lambda _connection: commits.append(None))
        repository.save_many([existing, missing])
        repository.save_many([])
        if backend == "celery":
            assert len(queued) == 1
            assert commits == []
            content_type, encoding, payload = dumps(queued[0], serializer="json")
            workflow_node_execution_tasks.save_workflow_node_executions_task.run(
                **loads(payload, content_type, encoding, accept={content_type})
            )
        assert len(commits) == 1

        with sqlite_session_factory() as session:
            rows = {
                row.id: row
                for row in session.scalars(
                    WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
                )
            }
            assert set(rows) == {existing.id, missing.id, untouched.id}
            assert rows[untouched.id].status == WorkflowNodeExecutionStatus.RUNNING
            for execution in (existing, missing):
                row = rows[execution.id]
                assert row.status == WorkflowNodeExecutionStatus.FAILED
                assert row.error == "workflow stopped"
                assert row.finished_at == execution.finished_at
                assert (row.tenant_id, row.app_id, row.triggered_from) == (
                    "tenant",
                    "source-app",
                    WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                )
                assert (row.workflow_id, row.workflow_run_id) == ("source-workflow", "root-run")
                assert (row.triggered_from_workflow_id, row.triggered_from_node_execution_id) == (
                    "caller-workflow",
                    "caller-execution",
                )
            assert rows[existing.id].process_data_dict == {"partial": "result", "workflow_agent_binding_id": "binding"}
            assert rows[existing.id].inputs_dict == {"large": "stored preview"}
            assert rows[existing.id].offload_data[0].file_id == "offloaded-inputs"
        if backend == "logstore":
            assert {row["id"] for row in logstore_records} == {existing.id, missing.id}
            assert all(row["status"] == "failed" and row["log_version"] for row in logstore_records)
            assert all(row["triggered_from_node_execution_id"] == "caller-execution" for row in logstore_records)

    @staticmethod
    @pytest.mark.parametrize("backend", ["sql", "celery"])
    @pytest.mark.parametrize("owner", ["tenant_id", "app_id", "triggered_from", "workflow_id", "workflow_run_id"])
    def test_owner_mismatch_rolls_back_the_whole_batch(
        sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, backend: str, owner: str
    ) -> None:
        repository = SQLAlchemyWorkflowNodeExecutionRepository(
            sqlite_session_factory,
            "tenant",
            make_account(),
            "source-app",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            files=build_file_service(session_factory=sqlite_session_factory),
        )
        valid, foreign = _execution(), _execution()
        repository.save(valid)
        repository.save(foreign)
        with sqlite_session_factory.begin() as session:
            row = session.get(WorkflowNodeExecutionModel, foreign.id)
            assert row is not None
            setattr(
                row, owner, WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN if owner == "triggered_from" else "other"
            )
        for execution in (valid, foreign):
            execution.status = WorkflowNodeExecutionStatus.FAILED
        if backend == "celery":
            task = workflow_node_execution_tasks.save_workflow_node_executions_task
            monkeypatch.setattr(task, "retry", lambda **kwargs: kwargs["exc"])
            with pytest.raises(IntegrityError):
                task.run(
                    executions_data=[execution.model_dump() for execution in (valid, foreign)],
                    tenant_id="tenant",
                    app_id="source-app",
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL.value,
                    creator_user_id="account",
                    creator_user_role="account",
                )
        else:
            with pytest.raises(IntegrityError):
                repository.save_many([valid, foreign])
        with sqlite_session_factory() as session:
            assert all(
                row.status == WorkflowNodeExecutionStatus.RUNNING
                for row in session.scalars(select(WorkflowNodeExecutionModel))
            )

    @staticmethod
    @pytest.mark.parametrize(
        "status",
        [
            WorkflowNodeExecutionStatus.FAILED,
            WorkflowNodeExecutionStatus.PAUSED,
            WorkflowNodeExecutionStatus.RETRY,
        ],
    )
    def test_delayed_start_cannot_undo_completed_failure_cleanup(
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        status: WorkflowNodeExecutionStatus,
    ) -> None:
        queued: list[dict[str, object]] = []
        start_task = workflow_node_execution_tasks.save_workflow_node_execution_task
        batch_task = workflow_node_execution_tasks.save_workflow_node_executions_task
        monkeypatch.setattr(start_task, "delay", lambda **kwargs: queued.append(kwargs))
        monkeypatch.setattr(batch_task, "delay", lambda **kwargs: queued.append(kwargs))
        repository = _repository(
            sqlite_session_factory,
            "tenant",
            make_account(),
            "source-app",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
        )
        execution = _execution()
        repository.save(execution)
        execution.status = status
        execution.error = "workflow stopped"
        execution.finished_at = datetime(2026, 9, 23, 0, 0, 1)
        repository.save_many([execution])

        for task, kwargs in zip((batch_task, start_task), reversed(queued), strict=True):
            content_type, encoding, payload = dumps(kwargs, serializer="json")
            task.run(**loads(payload, content_type, encoding, accept={content_type}))

        with sqlite_session_factory() as session:
            row = session.get(WorkflowNodeExecutionModel, execution.id)
            assert row is not None
            if status == WorkflowNodeExecutionStatus.FAILED:
                assert (row.status, row.error, row.finished_at) == (status, execution.error, execution.finished_at)
            else:
                assert row.status == WorkflowNodeExecutionStatus.RUNNING
                assert row.finished_at is None


"""Caller identity survives storage updates independently of node payloads."""


class TestWorkflowNodeExecutionCallersCases:
    @staticmethod
    @pytest.mark.parametrize("backend", ["sql", "celery", "logstore"])
    def test_caller_locators_survive_storage_round_trip_and_updates(
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        backend: str,
    ) -> None:
        apply_config_overrides(monkeypatch, LOGSTORE_DUAL_WRITE_ENABLED=False)
        logstore_records: list[dict[str, str]] = []
        sql = SQLAlchemyWorkflowNodeExecutionRepository(
            sqlite_session_factory,
            "tenant",
            make_account(),
            "source-app",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            files=build_file_service(session_factory=sqlite_session_factory),
        )
        execution = DifyWorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id="child-execution",
            workflow_id=str(uuid4()),
            workflow_execution_id="root-run",
            triggered_from_workflow_id=str(uuid4()),
            triggered_from_node_execution_id="call/" + "x" * 250,
            index=1,
            node_id="reused-canvas-node",
            node_type="tool",
            title="Nested Tool",
            created_at=datetime(2026, 9, 23),
        )
        repository: WorkflowNodeExecutionRepository
        if backend == "celery":

            def deliver(**kwargs: object) -> None:
                content_type, encoding, payload = dumps(kwargs, serializer="json")
                save_workflow_node_execution_task.run(**loads(payload, content_type, encoding, accept={content_type}))

            monkeypatch.setattr(save_workflow_node_execution_task, "delay", deliver)
            repository = _repository(
                sqlite_session_factory,
                "tenant",
                make_account(),
                "source-app",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            )
        elif backend == "logstore":
            monkeypatch.setattr(AliyunLogStore, "_instance", None)
            monkeypatch.setattr(AliyunLogStore, "_initialized", False)
            monkeypatch.setenv("ALIYUN_SLS_ENDPOINT", "localhost")
            monkeypatch.setattr(AliyunLogStore, "_check_endpoint_connectivity", staticmethod(lambda *_: None))
            monkeypatch.setattr(
                AliyunLogStore,
                "put_log",
                lambda _self, _name, record: logstore_records.append(dict(record)),
            )
            repository = LogstoreWorkflowNodeExecutionRepository(
                sqlite_session_factory,
                "tenant",
                make_account(),
                "source-app",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                files=build_file_service(session_factory=sqlite_session_factory),
            )
        else:
            repository = sql

        repository.save(execution)
        execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
        execution.process_data = {"result": "no caller identifiers in this payload"}
        execution.finished_at = datetime(2026, 9, 23, 0, 0, 1)
        repository.save_with_execution_data(execution)

        if backend == "logstore":
            row = logstore_records[-1]
            monkeypatch.setattr(AliyunLogStore, "execute_sql", lambda *_args, **_kwargs: [row])
            restored = repository.get_by_workflow_execution("root-run")[0]
            apply_config_overrides(
                monkeypatch,
                API_WORKFLOW_NODE_EXECUTION_REPOSITORY=(
                    "extensions.logstore.repositories.logstore_api_workflow_node_execution_repository."
                    "LogstoreAPIWorkflowNodeExecutionRepository"
                ),
            )
            api_repository = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
                sqlite_session_factory
            )
            model = api_repository.get_execution_by_id(execution.id, "tenant")
        else:
            restored = sql.get_by_workflow_execution("root-run")[0]
            with sqlite_session_factory() as session:
                model = session.get(WorkflowNodeExecutionModel, execution.id)

        assert model is not None
        assert isinstance(restored, DifyWorkflowNodeExecution)
        for record in (restored, model):
            assert record.triggered_from_workflow_id == execution.triggered_from_workflow_id
            assert record.triggered_from_node_execution_id == execution.triggered_from_node_execution_id
            assert record.workflow_id == execution.workflow_id
        assert model.app_id == "source-app"
        assert model.workflow_run_id == "root-run"
        assert restored.process_data == execution.process_data

    @staticmethod
    def test_sql_offload_preserves_caller_locators(
        sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        apply_config_overrides(
            monkeypatch, WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE=32, WORKFLOW_VARIABLE_TRUNCATION_STRING_LENGTH=8
        )
        repository = SQLAlchemyWorkflowNodeExecutionRepository(
            sqlite_session_factory,
            "tenant",
            make_account(),
            "source-app",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            files=build_file_service(session_factory=sqlite_session_factory),
        )
        stored_content: dict[str, bytes] = {}

        def upload_file(*, content: bytes, **_kwargs: object) -> UploadFile:
            file = make_upload_file(file_id=str(uuid4()), key="process-data", tenant_id="tenant")
            with sqlite_session_factory.begin() as session:
                session.add(file)
            stored_content[file.key] = content
            return file

        monkeypatch.setattr(repository._files, "upload_file", upload_file)
        monkeypatch.setattr(
            "core.repositories.sqlalchemy_workflow_node_execution_repository.storage.load", stored_content.__getitem__
        )
        execution = DifyWorkflowNodeExecution(
            id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id="root-run",
            triggered_from_workflow_id=str(uuid4()),
            triggered_from_node_execution_id="immediate-tool-execution",
            index=1,
            node_id="node",
            node_type="code",
            title="Code",
            created_at=datetime(2026, 9, 23),
            process_data={"large": "x" * 1000},
        )
        repository.save_with_execution_data(execution)

        restored = repository.get_by_workflow_execution("root-run")[0]
        assert isinstance(restored, DifyWorkflowNodeExecution)
        assert restored.process_data_truncated
        assert restored.process_data == execution.process_data
        assert restored.triggered_from_workflow_id == execution.triggered_from_workflow_id
        assert restored.triggered_from_node_execution_id == "immediate-tool-execution"
