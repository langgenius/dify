from __future__ import annotations

import json
import logging
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import psycopg2.errors
import pytest
from sqlalchemy import Connection, Engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.repositories.celery_workflow_node_execution_repository import CeleryWorkflowNodeExecutionRepository
from core.repositories.sqlalchemy_workflow_node_execution_repository import (
    SQLAlchemyWorkflowNodeExecutionRepository,
    _deterministic_json_dump,
    _filter_by_offload_type,
    _find_first,
    _InputsOutputsTruncationResult,
    _replace_or_append_offload,
)
from core.workflow.file_reference import build_file_reference
from core.workflow.node_execution_process_data import WORKFLOW_TOOL_ROOT_APP_ID_KEY
from enums.creator import CreatorUserRole
from graphon.entities import WorkflowNodeExecution
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from models import Account, EndUser
from models.enums import ExecutionOffLoadType
from models.model import UploadFile
from models.tools import ToolFile
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionOffload, WorkflowNodeExecutionTriggeredFrom
from services.errors.file import UploadFileReferenceNotFoundError
from services.file_adapters import build_file_service
from tests.helpers.unit.model_factories import make_account, make_tenant, make_upload_file

"""SQLite-backed tests for the workflow node execution repository."""

REPOSITORY_LOGGER = "core.repositories.sqlalchemy_workflow_node_execution_repository"


def _account(*, tenant_id: str = "tenant-1", user_id: str = "user-1") -> Account:
    return make_account(
        account_id=user_id,
        name="Test Account",
        email="test@example.com",
        tenant=make_tenant(tenant_id=tenant_id, name="Test Tenant"),
    )


def _end_user(*, tenant_id: str = "tenant-1", user_id: str = "end-user-1") -> EndUser:
    return EndUser(id=user_id, tenant_id=tenant_id)


def _upload_file(*, key: str = "storage-key") -> UploadFile:
    return make_upload_file(
        key=key,
        name="offload.json",
        size=1,
        extension="json",
        mime_type="application/json",
        created_by="user-1",
        created_at=datetime.now(UTC),
    )


def _offload(type_: ExecutionOffLoadType, *, file_id: str = "file-1") -> WorkflowNodeExecutionOffload:
    return WorkflowNodeExecutionOffload(
        tenant_id="tenant-1",
        app_id="app-1",
        node_execution_id="execution-1",
        type_=type_,
        file_id=file_id,
    )


def _execution(
    *,
    execution_id: str = "execution-1",
    node_execution_id: str = "node-execution-1",
    run_id: str = "run-1",
    index: int = 1,
    status: WorkflowNodeExecutionStatus = WorkflowNodeExecutionStatus.SUCCEEDED,
    inputs: Mapping[str, Any] | None = None,
    outputs: Mapping[str, Any] | None = None,
    process_data: Mapping[str, Any] | None = None,
) -> WorkflowNodeExecution:
    return WorkflowNodeExecution(
        id=execution_id,
        node_execution_id=node_execution_id,
        workflow_id="workflow-1",
        workflow_execution_id=run_id,
        index=index,
        predecessor_node_id=None,
        node_id=f"node-{index}",
        node_type=BuiltinNodeTypes.LLM,
        title=f"Node {index}",
        inputs=inputs,
        outputs=outputs,
        process_data=process_data,
        status=status,
        error=None,
        elapsed_time=1.0,
        metadata={WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: index},
        created_at=datetime.now(UTC),
        finished_at=None,
    )


def _stored_columns(
    row: WorkflowNodeExecutionModel,
) -> tuple[object, ...]:
    """Columns execution persistence writes, excluding the id and creation time that differ between rows."""
    return (
        row.inputs,
        row.process_data,
        row.outputs,
        row.status,
        row.error,
        row.elapsed_time,
        row.execution_metadata,
        row.finished_at,
        row.index,
        row.node_id,
        row.node_type,
        row.title,
        row.predecessor_node_id,
        row.workflow_run_id,
    )


def _repository(
    _monkeypatch: pytest.MonkeyPatch,
    factory: sessionmaker[Session] | Engine,
    *,
    tenant_id: str = "tenant-1",
    app_id: str | None = "app-1",
    user: Account | EndUser | None = None,
    triggered_from: WorkflowNodeExecutionTriggeredFrom | None = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
) -> SQLAlchemyWorkflowNodeExecutionRepository:
    return SQLAlchemyWorkflowNodeExecutionRepository(
        session_factory=factory,
        tenant_id=tenant_id,
        user=user or _account(tenant_id=tenant_id),
        app_id=app_id,
        triggered_from=triggered_from,
        files=build_file_service(
            session_factory=factory
            if isinstance(factory, sessionmaker)
            else sessionmaker(bind=factory, expire_on_commit=False)
        ),
    )


@contextmanager
def _raise_on_execution_insert(engine: Engine) -> Generator[None]:
    def raise_error(
        _conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: Any,
    ) -> None:
        if statement.lstrip().upper().startswith("INSERT") and "workflow_node_executions" in statement:
            raise RuntimeError("forced execution INSERT")

    event.listen(engine, "before_cursor_execute", raise_error)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", raise_error)


@contextmanager
def _before_next_execution_insert(engine: Engine, write: Callable[[], None]) -> Generator[None]:
    """Run the other writer after the lookup misses and before SQLite receives the INSERT."""
    inserted = False

    def insert_first(_conn: Connection, _cursor: object, statement: str, *_args: object) -> None:
        nonlocal inserted
        if not inserted and statement.startswith("INSERT INTO workflow_node_executions "):
            inserted = True
            write()

    event.listen(engine, "before_cursor_execute", insert_first)
    try:
        yield
        assert inserted
    finally:
        event.remove(engine, "before_cursor_execute", insert_first)


@contextmanager
def _record_execution_statements(engine: Engine) -> Generator[list[str]]:
    """Collect the statements issued against the node execution table, as the driver receives them."""
    statements: list[str] = []

    def record(
        _conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: Any,
    ) -> None:
        if "workflow_node_executions" in statement:
            statements.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


class TestSqlalchemyWorkflowNodeExecutionRepositoryCases:
    @staticmethod
    def test_init_accepts_real_engine_and_sessionmaker_and_sets_role(
        monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        execution = _execution()
        _repository(monkeypatch, sqlite_engine).save(execution)
        with sqlite_session_factory() as session:
            assert session.get(WorkflowNodeExecutionModel, execution.id) is not None
        end_user_repo = _repository(monkeypatch, sqlite_session_factory, user=_end_user())
        assert end_user_repo._creator_user_role.value == "end_user"

    @staticmethod
    @pytest.mark.parametrize("source_app", ["app-1", "source-app"])
    def test_workflow_tool_scope_isolates_execution_history_with_same_tenant_and_creator(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session], source_app: str
    ) -> None:
        caller = _repository(monkeypatch, sqlite_session_factory, user=_end_user())
        source = caller.for_workflow_tool(source_app)
        caller.save_synchronously(_execution(execution_id="caller", node_execution_id="caller"))
        source.save_synchronously(_execution(execution_id="source", node_execution_id="source"))

        assert [node.id for node in caller.get_by_workflow_execution("run-1")] == ["caller"]
        assert [node.id for node in source.get_by_workflow_execution("run-1")] == ["source"]
        with sqlite_session_factory() as session:
            row = session.get(WorkflowNodeExecutionModel, "source")
            assert row is not None
            assert (row.tenant_id, row.app_id, row.created_by, row.created_by_role, row.triggered_from) == (
                "tenant-1",
                source_app,
                "end-user-1",
                CreatorUserRole.END_USER,
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            )

    @staticmethod
    def test_init_rejects_invalid_factory_and_missing_tenant() -> None:
        with pytest.raises(ValueError, match="Invalid session_factory type"):
            SQLAlchemyWorkflowNodeExecutionRepository(
                session_factory=object(),  # type: ignore[arg-type]
                tenant_id="tenant-1",
                user=_account(),
                app_id=None,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                files=Mock(),
            )
        user = _account()
        user._current_tenant = None
        with pytest.raises(ValueError, match="tenant_id"):
            SQLAlchemyWorkflowNodeExecutionRepository(
                session_factory=sessionmaker(),
                tenant_id="",
                user=user,
                app_id=None,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                files=Mock(),
            )

    @staticmethod
    def test_init_uses_resource_tenant_when_account_has_no_current_tenant(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        user = _account()
        user._current_tenant = None

        repo = _repository(
            monkeypatch,
            sqlite_session_factory,
            tenant_id="resource-tenant",
            user=user,
        )

        assert repo._tenant_id == "resource-tenant"
        assert repo._creator_user_id == user.id

    @staticmethod
    def test_helper_functions_and_truncator_configuration(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        assert _deterministic_json_dump({"b": 1, "a": 2}) == '{"a": 2, "b": 1}'
        assert _find_first([], lambda _value: True) is None
        assert _find_first([1, 2, 3], lambda value: value > 1) == 2
        inputs = _offload(ExecutionOffLoadType.INPUTS)
        outputs = _offload(ExecutionOffLoadType.OUTPUTS)
        assert _find_first([inputs, outputs], _filter_by_offload_type(ExecutionOffLoadType.OUTPUTS)) is outputs
        replaced = _replace_or_append_offload([inputs, outputs], _offload(ExecutionOffLoadType.INPUTS))
        assert [item.type_ for item in replaced] == [ExecutionOffLoadType.OUTPUTS, ExecutionOffLoadType.INPUTS]

        created: dict[str, int] = {}

        class Truncator:
            def __init__(self, *, max_size_bytes: int, array_element_limit: int, string_length_limit: int) -> None:
                created.update(
                    max_size_bytes=max_size_bytes,
                    array_element_limit=array_element_limit,
                    string_length_limit=string_length_limit,
                )

        monkeypatch.setattr(
            "core.repositories.sqlalchemy_workflow_node_execution_repository.VariableTruncator", Truncator
        )
        _repository(monkeypatch, sqlite_session_factory)._create_truncator()
        assert created["max_size_bytes"] == dify_config.WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE

    @staticmethod
    def test_to_db_model_uses_context_and_deterministic_json(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        db_model = repo._to_db_model(
            _execution(
                inputs={"b": 1, "a": 2},
                process_data={"agent_workspace_binding_id": "participant-1"},
            )
        )
        assert json.loads(db_model.inputs or "{}") == {"a": 2, "b": 1}
        assert db_model.tenant_id == "tenant-1"
        assert db_model.app_id == "app-1"
        assert db_model.created_by == "user-1"
        assert db_model.created_by_role == CreatorUserRole.ACCOUNT
        assert json.loads(db_model.execution_metadata or "{}") == {"total_tokens": 1}
        assert db_model.agent_workspace_binding_id is None
        assert _repository(monkeypatch, sqlite_session_factory, app_id=None)._to_db_model(_execution()).app_id is None
        repo._triggered_from = None
        with pytest.raises(ValueError, match="triggered_from is required"):
            repo._to_db_model(_execution())

    @staticmethod
    def test_to_db_model_requires_creator_context(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        execution = _execution()

        monkeypatch.setattr(repo, "_creator_user_id", None)
        with pytest.raises(ValueError, match="created_by is required"):
            repo._to_db_model(execution)

        monkeypatch.setattr(repo, "_creator_user_id", "user-1")
        monkeypatch.setattr(repo, "_creator_user_role", None)
        with pytest.raises(ValueError, match="created_by_role is required"):
            repo._to_db_model(execution)

    @staticmethod
    def test_json_encode_uses_runtime_converter(monkeypatch: pytest.MonkeyPatch) -> None:
        class Converter:
            def to_json_encodable(self, values: Mapping[str, Any]) -> Mapping[str, Any]:
                return {"wrapped": values["value"]}

        monkeypatch.setattr(
            "core.repositories.sqlalchemy_workflow_node_execution_repository.WorkflowRuntimeTypeConverter",
            Converter,
        )

        assert SQLAlchemyWorkflowNodeExecutionRepository._json_encode({"value": 1}) == '{"wrapped": 1}'

    @staticmethod
    def test_save_inserts_and_updates_persisted_execution(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        execution = _execution(inputs={"value": 1}, outputs={"result": "first"})
        repo.save(execution)
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert persisted.outputs_dict == {"result": "first"}
        execution.title = "Updated"
        execution.outputs = {"result": "second"}
        repo.save(execution)
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert persisted.title == "Updated"
            assert persisted.outputs_dict == {"result": "second"}
            assert session.scalars(select(WorkflowNodeExecutionModel.id)).all() == [execution.id]
        assert execution.node_execution_id is not None
        assert repo._node_execution_cache[execution.node_execution_id].id == execution.id

    @staticmethod
    def test_save_update_reads_only_the_stored_process_data(
        monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Updating a record needs one fact from the stored row: its process data and the ids in it.

        The update therefore selects that one column and writes with a single UPDATE. It does not
        load the row with its inputs and outputs, which only cost time to fetch and hydrate.
        """
        repo = _repository(monkeypatch, sqlite_session_factory)
        execution = _execution(
            status=WorkflowNodeExecutionStatus.RUNNING,
            inputs={"value": 1},
            process_data={"workflow_agent_binding_id": "binding-1"},
        )
        repo.save(execution)
        execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
        execution.outputs = {"result": "done"}
        execution.process_data = {"step": 2}

        with _record_execution_statements(sqlite_engine) as statements:
            repo.save(execution)

        selects = [statement for statement in statements if statement.startswith("SELECT")]
        assert len(selects) == 1
        selected_columns = selects[0].split(" FROM ")[0]
        assert "process_data" in selected_columns
        assert "inputs" not in selected_columns
        assert "outputs" not in selected_columns
        assert [statement.split()[0] for statement in statements] == ["SELECT", "UPDATE"]
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert persisted.status == WorkflowNodeExecutionStatus.SUCCEEDED
            assert persisted.inputs_dict == {"value": 1}
            assert persisted.outputs_dict == {"result": "done"}
            assert persisted.process_data_dict == {"step": 2, "workflow_agent_binding_id": "binding-1"}

    @staticmethod
    def test_save_owned_session_rolls_back_failed_insert(
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        caplog.set_level(logging.ERROR)
        with _raise_on_execution_insert(sqlite_engine), pytest.raises(RuntimeError, match="forced execution INSERT"):
            repo.save(_execution())
        assert caplog.record_tuples == [
            (REPOSITORY_LOGGER, logging.ERROR, "Failed to save workflow node execution after all retries")
        ]
        with sqlite_session_factory() as session:
            assert session.scalar(select(WorkflowNodeExecutionModel)) is None

    @staticmethod
    def test_save_execution_data_updates_existing_and_creates_missing(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        existing = _execution(
            inputs={"initial": True},
            process_data={
                "workflow_agent_binding_id": "binding-1",
                "workflow_tool_invocation_id": "tool-call-1",
                "workflow_tool_root_app_id": "root-app",
            },
        )
        repo.save(existing)
        existing.inputs = {"updated": True}
        existing.outputs = {"result": 2}
        existing.process_data = {"step": 3}
        monkeypatch.setattr(repo, "_truncate_and_upload", lambda *_args, **_kwargs: None)
        repo._save_execution_data(existing)
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, existing.id)
            assert persisted is not None
            assert persisted.inputs_dict == {"updated": True}
            assert persisted.outputs_dict == {"result": 2}
            assert persisted.process_data_dict == {
                "step": 3,
                "workflow_agent_binding_id": "binding-1",
                "workflow_tool_invocation_id": "tool-call-1",
                "workflow_tool_root_app_id": "root-app",
            }

        missing = _execution(execution_id="missing", node_execution_id="missing-node", inputs={"new": True})
        repo._save_execution_data(missing)
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, missing.id)
            assert persisted is not None
            assert persisted.inputs_dict == {"new": True}

    @staticmethod
    @pytest.mark.parametrize(
        ("execution_factory", "offload_type", "read_persisted", "read_truncated"),
        [
            (
                lambda: _execution(inputs={"large": "value"}),
                ExecutionOffLoadType.INPUTS,
                lambda model: model.inputs_dict,
                lambda execution: execution.get_truncated_inputs(),
            ),
            (
                lambda: _execution(outputs={"large": "value"}),
                ExecutionOffLoadType.OUTPUTS,
                lambda model: model.outputs_dict,
                lambda execution: execution.get_truncated_outputs(),
            ),
            (
                lambda: _execution(process_data={"large": "value"}),
                ExecutionOffLoadType.PROCESS_DATA,
                lambda model: model.process_data_dict,
                lambda execution: execution.get_truncated_process_data(),
            ),
        ],
    )
    def test_save_execution_data_persists_each_truncation_offload(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session_factory: sessionmaker[Session],
        execution_factory: Callable[[], WorkflowNodeExecution],
        offload_type: ExecutionOffLoadType,
        read_persisted: Callable[[WorkflowNodeExecutionModel], Mapping[str, Any] | None],
        read_truncated: Callable[[WorkflowNodeExecution], Mapping[str, Any] | None],
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        execution = execution_factory()
        repo.save(execution)
        offload = WorkflowNodeExecutionOffload(
            tenant_id="tenant-1",
            app_id="app-1",
            node_execution_id=execution.id,
            type_=offload_type,
            file_id="file-1",
        )
        upload_file = make_upload_file(file_id="file-1", tenant_id="tenant-1")
        with sqlite_session_factory.begin() as session:
            session.add(upload_file)
        result = SimpleNamespace(truncated_value={"large": "truncated"}, offload=offload)
        monkeypatch.setattr(repo, "_truncate_and_upload", lambda values, *_args: result if values else None)
        repo._save_execution_data(execution)
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert read_persisted(persisted) == {"large": "truncated"}
            offloads = session.scalars(
                select(WorkflowNodeExecutionOffload).where(
                    WorkflowNodeExecutionOffload.node_execution_id == execution.id
                )
            ).all()
            assert [item.type_ for item in offloads] == [offload_type]
        assert read_truncated(execution) == {"large": "truncated"}

    @staticmethod
    @pytest.mark.parametrize("start_row_exists", [True, False])
    @pytest.mark.parametrize(
        "status",
        [
            WorkflowNodeExecutionStatus.SUCCEEDED,
            WorkflowNodeExecutionStatus.FAILED,
            WorkflowNodeExecutionStatus.EXCEPTION,
            WorkflowNodeExecutionStatus.RETRY,
        ],
    )
    def test_save_with_execution_data_stores_what_save_then_save_execution_data_stores(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session_factory: sessionmaker[Session],
        start_row_exists: bool,
        status: WorkflowNodeExecutionStatus,
    ) -> None:
        """The combined save must leave exactly the row the two separate saves leave."""
        finished_at = datetime(2026, 8, 12, 1, 0, 5)

        def run_node(execution_id: str, *, combined: bool) -> None:
            repo = _repository(monkeypatch, sqlite_session_factory)
            node_execution_id = f"node-{execution_id}"
            if start_row_exists:
                repo.save(
                    _execution(
                        execution_id=execution_id,
                        node_execution_id=node_execution_id,
                        status=WorkflowNodeExecutionStatus.RUNNING,
                        process_data={"workflow_agent_binding_id": "binding-1"},
                    )
                )
            finished = _execution(
                execution_id=execution_id,
                node_execution_id=node_execution_id,
                status=status,
                inputs={"zeta": 1, "alpha": {"b": 2, "a": 1}},
                outputs={"text": "done", "answer": [3, 1]},
                process_data={"step": 3, "model": "m"},
            )
            finished.finished_at = finished_at
            if combined:
                repo.save_with_execution_data(finished)
            else:
                repo.save(finished)
                repo._save_execution_data(finished)

        run_node("two-step", combined=False)
        run_node("combined", combined=True)

        model = WorkflowNodeExecutionModel
        with sqlite_session_factory() as session:
            two_step = session.get(model, "two-step")
            combined = session.get(model, "combined")
            assert two_step is not None
            assert combined is not None
            assert _stored_columns(combined) == _stored_columns(two_step)
            # The payload keeps the key order it was produced in; it is not rewritten sorted.
            assert combined.inputs == '{"zeta": 1, "alpha": {"b": 2, "a": 1}}'
            assert combined.outputs == '{"text": "done", "answer": [3, 1]}'
            expected_process_data = {"step": 3, "model": "m"}
            if start_row_exists:
                expected_process_data["workflow_agent_binding_id"] = "binding-1"
            assert combined.process_data_dict == expected_process_data
            assert combined.finished_at == finished_at
            assert (
                session.scalars(
                    select(WorkflowNodeExecutionOffload).where(
                        WorkflowNodeExecutionOffload.node_execution_id.in_(["two-step", "combined"])
                    )
                ).all()
                == []
            )

    @staticmethod
    def test_save_with_execution_data_writes_a_finished_node_once(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """A finished node whose values need no truncation is one read and one write, in one transaction."""
        repo = _repository(monkeypatch, sqlite_session_factory)
        repo.save(_execution(status=WorkflowNodeExecutionStatus.RUNNING))
        finished = _execution(inputs={"question": "hello"}, outputs={"answer": "world"}, process_data={"step": 1})
        statements: list[str] = []

        def record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
            statements.append(statement.split(None, 1)[0].upper())

        event.listen(sqlite_engine, "before_cursor_execute", record)
        try:
            repo.save_with_execution_data(finished)
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", record)

        assert statements == ["SELECT", "UPDATE"]

    @staticmethod
    @pytest.mark.parametrize(
        "offload_type",
        [ExecutionOffLoadType.OUTPUTS, ExecutionOffLoadType.PROCESS_DATA],
    )
    def test_save_with_execution_data_offloads_values_that_need_truncation(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session_factory: sessionmaker[Session],
        offload_type: ExecutionOffLoadType,
    ) -> None:
        """A value over the truncation limit still goes through _save_execution_data and is offloaded."""
        monkeypatch.setattr(dify_config, "WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE", 200)
        monkeypatch.setattr(dify_config, "WORKFLOW_VARIABLE_TRUNCATION_STRING_LENGTH", 100)
        repo = _repository(monkeypatch, sqlite_session_factory)
        large = {"text": "x" * 5000}
        if offload_type == ExecutionOffLoadType.OUTPUTS:
            execution = _execution(outputs=large)
        else:
            execution = _execution(process_data=large)
        assert repo._needs_truncation(large)
        offload = WorkflowNodeExecutionOffload(
            tenant_id="tenant-1",
            app_id="app-1",
            node_execution_id=execution.id,
            type_=offload_type,
            file_id="file-1",
        )
        with sqlite_session_factory.begin() as session:
            session.add(make_upload_file(file_id="file-1", tenant_id="tenant-1"))
        uploads: list[ExecutionOffLoadType] = []

        def truncate_and_upload(
            values: Mapping[str, Any] | None, _execution_id: str, type_: ExecutionOffLoadType
        ) -> _InputsOutputsTruncationResult | None:
            if not values:
                return None
            uploads.append(type_)
            return _InputsOutputsTruncationResult(truncated_value={"text": "truncated"}, offload=offload)

        monkeypatch.setattr(repo, "_truncate_and_upload", truncate_and_upload)

        repo.save_with_execution_data(execution)

        assert uploads == [offload_type]
        with sqlite_session_factory() as session:
            persisted = session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert persisted.status == WorkflowNodeExecutionStatus.SUCCEEDED
            if offload_type == ExecutionOffLoadType.OUTPUTS:
                assert persisted.outputs_dict == {"text": "truncated"}
            else:
                assert persisted.process_data_dict == {"text": "truncated"}
            offloads = session.scalars(
                select(WorkflowNodeExecutionOffload).where(
                    WorkflowNodeExecutionOffload.node_execution_id == execution.id
                )
            ).all()
            assert [item.type_ for item in offloads] == [offload_type]
        if offload_type == ExecutionOffLoadType.OUTPUTS:
            assert execution.get_truncated_outputs() == {"text": "truncated"}
        else:
            assert execution.get_truncated_process_data() == {"text": "truncated"}

    @staticmethod
    def test_get_by_workflow_execution_maps_real_rows_to_domain(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        repo.save(_execution(inputs={"input": 1}, outputs={"output": 2}, process_data={"step": 3}))
        domains = repo.get_by_workflow_execution("run-1")
        assert len(domains) == 1
        assert domains[0].inputs == {"input": 1}
        assert domains[0].outputs == {"output": 2}
        assert domains[0].process_data == {"step": 3}
        assert domains[0].get_truncated_inputs() is None
        assert domains[0].get_truncated_outputs() is None

    @staticmethod
    @pytest.mark.parametrize(
        "repository_type", [SQLAlchemyWorkflowNodeExecutionRepository, CeleryWorkflowNodeExecutionRepository]
    )
    def test_resume_history_includes_paused_nodes_without_changing_default_reads(
        sqlite_session_factory: sessionmaker[Session],
        repository_type: type[SQLAlchemyWorkflowNodeExecutionRepository | CeleryWorkflowNodeExecutionRepository],
    ) -> None:
        user = _account()
        writer = SQLAlchemyWorkflowNodeExecutionRepository(
            sqlite_session_factory,
            tenant_id="tenant-1",
            user=user,
            app_id="app-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            files=build_file_service(session_factory=sqlite_session_factory),
        )
        writer.save_synchronously(_execution(execution_id="finished", node_execution_id="finished"))
        paused = _execution(
            execution_id="paused",
            node_execution_id="paused",
            status=WorkflowNodeExecutionStatus.PAUSED,
        )
        writer.save_synchronously(paused)
        writer.for_workflow_tool("app-1").save_synchronously(
            paused.model_copy(update={"id": "source-paused", "node_execution_id": "source-paused"})
        )
        reader = repository_type(
            sqlite_session_factory,
            tenant_id="tenant-1",
            user=user,
            app_id="app-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            files=build_file_service(session_factory=sqlite_session_factory),
        )
        source_reader = reader.for_workflow_tool("app-1")
        assert {node.id for node in reader.get_by_workflow_execution("run-1")} == {"finished"}
        assert source_reader.get_by_workflow_execution("run-1") == []
        assert {node.id for node in reader.get_by_workflow_execution("run-1", include_paused=True)} == {
            "finished",
            "paused",
        }
        assert {node.id for node in source_reader.get_by_workflow_execution("run-1", include_paused=True)} == {
            "source-paused"
        }
        assert {node.id for node in reader.get_by_workflow_execution("run-1")} == {"finished"}
        assert source_reader.get_by_workflow_execution("run-1") == []

    @staticmethod
    def test_run_reads_keep_workflow_tool_internals_in_their_source_scope(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        caller = _repository(monkeypatch, sqlite_session_factory)
        caller.save(_execution(execution_id="root", node_execution_id="root"))
        for execution_id, tenant_id, app_id, root_app_id, run_id, origin in (
            (
                "child",
                "tenant-1",
                "source-app",
                "app-1",
                "run-1",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            (
                "same-app",
                "tenant-1",
                "app-1",
                "app-1",
                "run-1",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            (
                "foreign-root",
                "tenant-1",
                "source-app",
                "app-2",
                "run-1",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            (
                "foreign-tenant",
                "tenant-2",
                "source-app",
                "app-1",
                "run-1",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            (
                "foreign-run",
                "tenant-1",
                "source-app",
                "app-1",
                "run-2",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            (
                "foreign-app",
                "tenant-1",
                "source-app",
                "app-1",
                "run-1",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            ),
        ):
            _repository(
                monkeypatch, sqlite_session_factory, tenant_id=tenant_id, app_id=app_id, triggered_from=origin
            ).save(
                _execution(
                    execution_id=execution_id,
                    node_execution_id=execution_id,
                    run_id=run_id,
                    process_data={WORKFLOW_TOOL_ROOT_APP_ID_KEY: root_app_id},
                )
            )
        assert [node.id for node in caller.get_by_workflow_execution("run-1")] == ["root"]
        source = caller.for_workflow_tool("source-app")
        assert {node.id for node in source.get_by_workflow_execution("run-1")} == {"child", "foreign-root"}

    @staticmethod
    def test_to_domain_model_loads_offloaded_storage(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        db_model = repo._to_db_model(
            _execution(
                inputs={"truncated": "inputs"},
                outputs={"truncated": "outputs"},
                process_data={"truncated": "process_data"},
            )
        )
        offloads = []
        for offload_type in ExecutionOffLoadType:
            offload = _offload(offload_type)
            offload.file = _upload_file(key=offload_type.value)
            offloads.append(offload)
        db_model.offload_data = offloads
        monkeypatch.setattr(
            "core.repositories.sqlalchemy_workflow_node_execution_repository.storage.load",
            lambda key: json.dumps({"full": key}).encode(),
        )
        domain = repo._to_domain_model(db_model)
        assert domain.inputs == {"full": "inputs"}
        assert domain.outputs == {"full": "outputs"}
        assert domain.process_data == {"full": "process_data"}
        assert domain.get_truncated_inputs() == {"truncated": "inputs"}
        assert domain.get_truncated_outputs() == {"truncated": "outputs"}
        assert domain.get_truncated_process_data() == {"truncated": "process_data"}

    @staticmethod
    def test_truncate_and_upload_keeps_file_boundary_mocked(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        uploaded = _upload_file(key="file-key")
        uploaded.id = "file-1"
        repo = _repository(monkeypatch, sqlite_session_factory)
        upload_file = Mock(return_value=uploaded)
        monkeypatch.setattr(repo._files, "upload_file", upload_file)

        class Truncator:
            def truncate_variable_mapping(self, _value: Any) -> tuple[dict[str, bool], bool]:
                return {"truncated": True}, True

        monkeypatch.setattr(repo, "_create_truncator", lambda: Truncator())
        result = repo._truncate_and_upload({"value": 1}, "execution-1", ExecutionOffLoadType.INPUTS)
        assert result is not None
        assert result.truncated_value == {"truncated": True}
        upload_file.assert_called_once_with(
            actor=repo._file_actor,
            tenant_id="tenant-1",
            filename="node_execution_execution-1_inputs.json",
            content=b'{"value": 1}',
            mimetype="application/json",
        )
        assert result.offload.file_id == "file-1"
        assert result.offload.type_ == ExecutionOffLoadType.INPUTS
        assert result.offload.tenant_id == "tenant-1"
        assert result.offload.app_id == "app-1"
        assert result.offload.node_execution_id == "execution-1"

    @staticmethod
    def test_truncate_and_upload_returns_none_for_missing_or_small_values(
        monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        assert repo._truncate_and_upload(None, "execution-1", ExecutionOffLoadType.INPUTS) is None

        class Truncator:
            def truncate_variable_mapping(self, value: Mapping[str, Any]) -> tuple[Mapping[str, Any], bool]:
                return value, False

        monkeypatch.setattr(repo, "_create_truncator", lambda: Truncator())
        assert repo._truncate_and_upload({"value": 1}, "execution-1", ExecutionOffLoadType.INPUTS) is None

    @staticmethod
    def test_postgres_conflict_requires_a_matching_primary_key_and_persisted_row(
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        repo = _repository(monkeypatch, sqlite_session_factory)
        violation = Mock(spec=psycopg2.errors.UniqueViolation)
        violation.diag.constraint_name = "workflow_node_execution_pkey"
        duplicate = IntegrityError("duplicate", params=None, orig=violation)
        assert repo._is_duplicate_key_error(duplicate)
        assert not repo._is_duplicate_key_error(IntegrityError("other", params=None, orig=Exception("other")))
        execution = _execution(execution_id="old")
        db_model = repo._to_db_model(execution)
        caplog.set_level(logging.WARNING)
        with pytest.raises(IntegrityError) as raised:
            repo._persist_to_database(db_model, insert_conflict=duplicate)
        assert raised.value is duplicate
        assert execution.id == db_model.id == "old"
        assert "Duplicate key conflict" in caplog.text


"""Unit tests for workflow node execution conflict handling."""


@dataclass(frozen=True)
class ConflictDatabase:
    engine: Engine
    session: Session
    session_factory: sessionmaker[Session]


@dataclass(frozen=True)
class ConflictEvents:
    insert_attempts: list[str]
    rollbacks: list[bool]


def _conflict_account() -> Account:
    return make_account(
        account_id="test-user-id",
        name="Conflict User",
        email="conflict@example.com",
        tenant=make_tenant(tenant_id="test-tenant-id", name="Conflict Tenant"),
    )


def _conflict_execution(
    *,
    execution_id: str,
    status: WorkflowNodeExecutionStatus = WorkflowNodeExecutionStatus.RUNNING,
) -> WorkflowNodeExecution:
    return WorkflowNodeExecution(
        id=execution_id,
        workflow_id="test-workflow-id",
        workflow_execution_id="test-workflow-execution-id",
        node_execution_id="test-node-execution-id",
        node_id="test-node-id",
        node_type=BuiltinNodeTypes.START,
        title="Test Node",
        index=1,
        status=status,
        created_at=naive_utc_now(),
    )


@contextmanager
def _fail_inserts(
    engine: Engine,
    *,
    failure_count: int,
    duplicate: bool,
) -> Generator[ConflictEvents]:
    insert_attempts: list[str] = []
    rollbacks: list[bool] = []

    def fail_insert(
        _connection: Any,
        _cursor: Any,
        statement: str,
        parameters: Any,
        _context: Any,
        _executemany: Any,
    ) -> None:
        if not statement.lstrip().upper().startswith("INSERT INTO WORKFLOW_NODE_EXECUTIONS"):
            return
        insert_attempts.append(statement)
        if len(insert_attempts) > failure_count:
            return
        if duplicate:
            original_error = Mock(spec=psycopg2.errors.UniqueViolation)
            original_error.diag.constraint_name = "other_unique_constraint"
        else:
            original_error = RuntimeError("forced non-duplicate constraint failure")
        raise IntegrityError(statement, parameters, original_error)

    def record_rollback(_connection) -> None:
        rollbacks.append(True)

    event.listen(engine, "before_cursor_execute", fail_insert)
    event.listen(engine, "rollback", record_rollback)
    try:
        yield ConflictEvents(insert_attempts=insert_attempts, rollbacks=rollbacks)
    finally:
        event.remove(engine, "before_cursor_execute", fail_insert)
        event.remove(engine, "rollback", record_rollback)


class TestWorkflowNodeExecutionConflictHandlingCases:
    @staticmethod
    @pytest.fixture
    def conflict_database(
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> ConflictDatabase:
        """Use the shared SQLite fixtures for repository-owned sessions and assertions."""
        engine = sqlite_session.get_bind()
        assert isinstance(engine, Engine)
        return ConflictDatabase(
            engine=engine,
            session=sqlite_session,
            session_factory=sqlite_session_factory,
        )

    @staticmethod
    @pytest.fixture
    def repository(conflict_database: ConflictDatabase) -> SQLAlchemyWorkflowNodeExecutionRepository:
        return SQLAlchemyWorkflowNodeExecutionRepository(
            session_factory=conflict_database.session_factory,
            tenant_id="test-tenant-id",
            user=_conflict_account(),
            app_id="test-app-id",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            files=build_file_service(session_factory=conflict_database.session_factory),
        )

    class TestWorkflowNodeExecutionConflictHandling:
        """Test cases for handling duplicate key conflicts in workflow node execution."""

        def test_concurrent_inserts_preserve_one_finished_execution(
            self,
            repository: SQLAlchemyWorkflowNodeExecutionRepository,
            conflict_database: ConflictDatabase,
        ) -> None:
            expected_ids: set[str] = set()
            for method, save in (("save", repository.save), ("with-data", repository.save_with_execution_data)):
                for first in ("start", "finish"):
                    execution_id = f"{method}-{first}"
                    expected_ids.add(execution_id)
                    started = _execution(
                        execution_id=execution_id,
                        node_execution_id=execution_id,
                        status=WorkflowNodeExecutionStatus.RUNNING,
                    )
                    finished = started.model_copy(
                        update={"status": WorkflowNodeExecutionStatus.SUCCEEDED, "outputs": {"result": "done"}}
                    )
                    winner, delayed = (started, finished) if first == "start" else (finished, started)
                    winner.process_data = {"workflow_agent_binding_id": "binding-id"}

                    with _before_next_execution_insert(conflict_database.engine, partial(repository.save, winner)):
                        save(delayed)

                    assert delayed.id == delayed.node_execution_id == execution_id
                    assert (
                        repository._node_execution_cache[execution_id].status == WorkflowNodeExecutionStatus.SUCCEEDED
                    )

            rows = conflict_database.session.scalars(select(WorkflowNodeExecutionModel)).all()
            assert {row.id for row in rows} == expected_ids
            for row in rows:
                assert row.id == row.node_execution_id
                assert row.status == WorkflowNodeExecutionStatus.SUCCEEDED
                assert row.outputs_dict == {"result": "done"}
                assert row.process_data_dict == {"workflow_agent_binding_id": "binding-id"}

        def test_duplicate_id_in_another_run_raises_without_inserting_a_new_row(
            self,
            repository: SQLAlchemyWorkflowNodeExecutionRepository,
            conflict_database: ConflictDatabase,
        ) -> None:
            original = _execution(execution_id="shared-id", status=WorkflowNodeExecutionStatus.RUNNING)
            repository.save(original)
            conflicting = original.model_copy(
                update={"workflow_execution_id": "different-run", "status": WorkflowNodeExecutionStatus.SUCCEEDED}
            )

            with _record_execution_statements(conflict_database.engine) as statements, pytest.raises(IntegrityError):
                repository.save(conflicting)

            assert sum(statement.startswith("INSERT") for statement in statements) == 1
            assert conflicting.id == "shared-id"
            persisted = conflict_database.session.scalars(select(WorkflowNodeExecutionModel)).one()
            assert persisted.workflow_run_id == original.workflow_execution_id
            assert persisted.status == original.status

        def test_missing_app_id_fails_on_first_insert(
            self,
            monkeypatch: pytest.MonkeyPatch,
            conflict_database: ConflictDatabase,
        ) -> None:
            repository = _repository(monkeypatch, conflict_database.session_factory, app_id=None)
            execution = _execution(execution_id="missing-app")

            with (
                _record_execution_statements(conflict_database.engine) as statements,
                pytest.raises(IntegrityError, match="NOT NULL constraint failed: workflow_node_executions.app_id"),
            ):
                repository.save(execution)

            assert [statement.split()[0] for statement in statements] == ["SELECT", "INSERT"]
            assert conflict_database.session.get(WorkflowNodeExecutionModel, execution.id) is None

        def test_failed_insert_leaves_the_node_available_for_a_new_execution(
            self,
            repository: SQLAlchemyWorkflowNodeExecutionRepository,
            conflict_database: ConflictDatabase,
        ) -> None:
            execution = _conflict_execution(execution_id="original-id")
            original_id = execution.id

            with _fail_inserts(conflict_database.engine, failure_count=1, duplicate=True) as conflicts:
                with pytest.raises(IntegrityError):
                    repository.save(execution)

            assert execution.id == original_id
            assert execution.node_execution_id not in repository._node_execution_cache
            assert len(conflicts.insert_attempts) == 1
            assert len(conflicts.rollbacks) == 1

            # A later attempt for the same node has its own ID supplied by the caller.
            execution = execution.model_copy(update={"id": "next-id"})
            repository.save(execution)
            assert execution.id != original_id
            assert conflict_database.session.get(WorkflowNodeExecutionModel, original_id) is None
            persisted = conflict_database.session.get(WorkflowNodeExecutionModel, execution.id)
            assert persisted is not None
            assert persisted.node_execution_id == execution.node_execution_id
            assert repository._node_execution_cache["test-node-execution-id"].id == execution.id

        def test_non_primary_unique_violation_does_not_retry_any_save_path(
            self,
            repository: SQLAlchemyWorkflowNodeExecutionRepository,
            conflict_database: ConflictDatabase,
        ) -> None:
            execution = _conflict_execution(execution_id="test-id")

            with _fail_inserts(conflict_database.engine, failure_count=3, duplicate=True) as conflicts:
                for save, status in (
                    (repository.save, WorkflowNodeExecutionStatus.RUNNING),
                    (repository.save_with_execution_data, WorkflowNodeExecutionStatus.RUNNING),
                    (repository.save_with_execution_data, WorkflowNodeExecutionStatus.SUCCEEDED),
                ):
                    execution.status = status
                    with pytest.raises(IntegrityError):
                        save(execution)
                    assert execution.id == "test-id"

            assert len(conflicts.insert_attempts) == 3
            assert len(conflicts.rollbacks) == 3
            assert conflict_database.session.query(WorkflowNodeExecutionModel).count() == 0

        def test_save_non_duplicate_integrity_error_raises_immediately(
            self,
            caplog: pytest.LogCaptureFixture,
            repository: SQLAlchemyWorkflowNodeExecutionRepository,
            conflict_database: ConflictDatabase,
        ) -> None:
            execution = _conflict_execution(execution_id="test-id")
            caplog.set_level(logging.ERROR)

            with _fail_inserts(conflict_database.engine, failure_count=1, duplicate=False) as conflicts:
                with pytest.raises(IntegrityError):
                    repository.save(execution)

            assert caplog.record_tuples == [
                (
                    REPOSITORY_LOGGER,
                    logging.ERROR,
                    "Non-duplicate key integrity error while saving workflow node execution",
                ),
                (REPOSITORY_LOGGER, logging.ERROR, "Failed to save workflow node execution after all retries"),
            ]
            assert len(conflicts.insert_attempts) == 1
            assert len(conflicts.rollbacks) == 1
            assert conflict_database.session.get(WorkflowNodeExecutionModel, execution.id) is None

            # The same repository still reports the next, different error.
            caplog.clear()
            with _raise_on_execution_insert(conflict_database.engine):
                with pytest.raises(RuntimeError, match="forced execution INSERT"):
                    repository.save(_conflict_execution(execution_id="unexpected"))
            assert caplog.record_tuples == [
                (REPOSITORY_LOGGER, logging.ERROR, "Failed to save workflow node execution after all retries")
            ]


@pytest.mark.parametrize(
    ("offload_types", "inputs_truncated", "process_data_truncated", "outputs_truncated"),
    [
        ([ExecutionOffLoadType.INPUTS], True, False, False),
        ([ExecutionOffLoadType.PROCESS_DATA], False, True, False),
        ([ExecutionOffLoadType.OUTPUTS], False, False, True),
        ([], False, False, False),
        # The relationship is never assigned.
        (None, False, False, False),
    ],
)
def test_model_reports_which_payloads_are_offloaded(
    offload_types: list[ExecutionOffLoadType] | None,
    inputs_truncated: bool,
    process_data_truncated: bool,
    outputs_truncated: bool,
) -> None:
    model = WorkflowNodeExecutionModel()
    if offload_types is not None:
        model.offload_data = [_offload(type_) for type_ in offload_types]

    assert model.inputs_truncated is inputs_truncated
    assert model.process_data_truncated is process_data_truncated
    assert model.outputs_truncated is outputs_truncated


def test_get_by_workflow_run_filters_tenant_app_trigger_and_paused(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    repo = _repository(monkeypatch, sqlite_session_factory)
    repo.save(_execution(execution_id="two", node_execution_id="node-two", index=2))
    repo.save(_execution(execution_id="one", node_execution_id="node-one", index=1))
    repo.save(
        _execution(
            execution_id="paused",
            node_execution_id="node-paused",
            index=3,
            status=WorkflowNodeExecutionStatus.PAUSED,
        )
    )
    _repository(monkeypatch, sqlite_session_factory, tenant_id="tenant-2").save(
        _execution(execution_id="foreign-tenant", node_execution_id="foreign-tenant")
    )
    _repository(monkeypatch, sqlite_session_factory, app_id="app-2").save(
        _execution(execution_id="foreign-app", node_execution_id="foreign-app")
    )
    _repository(
        monkeypatch,
        sqlite_session_factory,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
    ).save(_execution(execution_id="single-step", node_execution_id="single-step"))

    models = repo.get_db_models_by_workflow_run("run-1")
    assert {model.id for model in models} == {"two", "one"}
    assert set(repo._node_execution_cache) >= {"node-one", "node-two"}
    assert repo.get_db_models_by_workflow_run("missing-run") == []
    no_app_repo = _repository(monkeypatch, sqlite_session_factory, app_id=None)
    assert no_app_repo.get_db_models_by_workflow_run("missing-run") == []


def test_save_execution_data_locks_reference_hidden_by_truncation(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = _repository(monkeypatch, sqlite_session_factory)
    execution = _execution(inputs={"value": "before"})
    repo.save(execution)
    missing_file_id = "missing-upload"
    execution.inputs = {
        "large": "value",
        "file": {
            "transfer_method": "local_file",
            "reference": build_file_reference(record_id=missing_file_id),
        },
    }
    offload = WorkflowNodeExecutionOffload(
        tenant_id="tenant-1",
        app_id="app-1",
        node_execution_id=execution.id,
        type_=ExecutionOffLoadType.INPUTS,
        file_id="offload-file",
    )
    result = _InputsOutputsTruncationResult(truncated_value={"large": "truncated"}, offload=offload)
    monkeypatch.setattr(repo, "_truncate_and_upload", lambda values, *_args: result if values else None)
    with sqlite_session_factory.begin() as session:
        session.add(make_upload_file(file_id="offload-file", tenant_id="tenant-1"))

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        repo._save_execution_data(execution)

    assert error.value.missing_file_ids == (missing_file_id,)


@pytest.mark.parametrize("batch", [False, True], ids=["single-node", "batch"])
@pytest.mark.parametrize("as_text", [False, True], ids=["structured-file", "text-reference"])
def test_persists_agent_tool_file_output(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session], batch: bool, as_text: bool
) -> None:
    tool_file = ToolFile(
        user_id="user-1",
        tenant_id="tenant-1",
        conversation_id=None,
        file_key="tool-output/report.pdf",
        mimetype="application/pdf",
        name="report.pdf",
        size=42,
    )
    with sqlite_session_factory.begin() as session:
        session.add(tool_file)

    reference = build_file_reference(record_id=tool_file.id)
    output = (
        {"text": f"Generated report: {reference}"}
        if as_text
        else {"report": {"transfer_method": "tool_file", "reference": reference}}
    )
    process_data = {"observation": f"Tool generated media file: {reference}"} if as_text else None
    execution = _execution(outputs=output, process_data=process_data)

    repository = _repository(monkeypatch, sqlite_session_factory)
    if batch:
        repository.save_many([execution])
    else:
        repository.save_with_execution_data(execution)

    with sqlite_session_factory() as session:
        persisted = session.get(WorkflowNodeExecutionModel, execution.id)
        assert persisted is not None
        assert persisted.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert persisted.outputs_dict == output
        assert persisted.process_data_dict == process_data
