import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from core.workflow.node_execution_process_data import (
    WORKFLOW_TOOL_ROOT_APP_ID_KEY,
)
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowNodeExecutionStatus
from models.model import UploadFile
from models.workflow import (
    ExecutionOffLoadType,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
)
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.workflow.factory import WorkflowRepositoryFactory
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.mark.parametrize("foreign_tenant", [False, True])
@pytest.mark.parametrize("payload_type", list(ExecutionOffLoadType))
@pytest.mark.parametrize("bulk", [False, True])
def test_full_payloads_load_owned_files_after_closing_the_database_session(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    payload_type: ExecutionOffLoadType,
    foreign_tenant: bool,
    bulk: bool,
) -> None:
    file = UploadFile(
        tenant_id="other-tenant" if foreign_tenant else "tenant",
        storage_type=StorageType.LOCAL,
        key="full-payload.json",
        name="payload.json",
        size=21,
        extension="json",
        mime_type="application/json",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account",
        created_at=datetime(2026, 1, 1),
        used=True,
    )
    file_id = file.id
    with sqlite_session_factory.begin() as session:
        session.add(file)
    execution = WorkflowNodeExecutionModel(
        id="execution",
        tenant_id="tenant",
        inputs='{"truncated":true}',
        outputs='{"truncated":true}',
        process_data='{"truncated":true}',
    )
    execution.offload_data = []
    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    load = {
        ExecutionOffLoadType.INPUTS: repository.load_full_inputs,
        ExecutionOffLoadType.OUTPUTS: repository.load_full_outputs,
        ExecutionOffLoadType.PROCESS_DATA: repository.load_full_process_data,
    }[payload_type]

    def read_payload() -> Mapping[str, object] | None:
        if bulk:
            full = repository.load_full_payloads([execution])[execution.id]
            return {
                ExecutionOffLoadType.INPUTS: full.inputs,
                ExecutionOffLoadType.OUTPUTS: full.outputs,
                ExecutionOffLoadType.PROCESS_DATA: full.process_data,
            }[payload_type]
        return load(execution)

    assert read_payload() == {"truncated": True}
    execution.offload_data.append(
        WorkflowNodeExecutionOffload(
            tenant_id="tenant", app_id="app", node_execution_id="execution", type_=payload_type, file_id=file_id
        )
    )
    readers: list[Session] = []

    def track_reader(session: Session, *_args: object) -> None:
        readers.append(session)

    def load_storage(key: str) -> bytes:
        assert key == "full-payload.json"
        assert readers
        assert all(not session.in_transaction() for session in readers)
        return b'{"complete":"payload"}'

    monkeypatch.setattr(storage, "load", load_storage)
    event.listen(sqlite_session_factory, "after_begin", track_reader)
    try:
        if foreign_tenant:
            with pytest.raises(AssertionError, match="execution's tenant"):
                read_payload()
        else:
            assert read_payload() == {"complete": "payload"}
    finally:
        event.remove(sqlite_session_factory, "after_begin", track_reader)


@pytest.mark.parametrize("execution_count", [2, 1001])
def test_full_payloads_batch_metadata_and_load_shared_files_once(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, execution_count: int
) -> None:
    files = [
        UploadFile(
            tenant_id="tenant",
            storage_type=StorageType.LOCAL,
            key=f"payload-{index}.json",
            name="payload.json",
            size=21,
            extension="json",
            mime_type="application/json",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account",
            created_at=datetime(2026, 1, 1),
            used=True,
        )
        for index in range(execution_count + 1)
    ]
    with sqlite_session_factory.begin() as session:
        session.add_all(files)
    executions = [
        WorkflowNodeExecutionModel(id=str(index), tenant_id="tenant", outputs=json.dumps({"index": index}))
        for index in range(execution_count)
    ]
    for index, execution in enumerate(executions):
        execution.offload_data = [
            WorkflowNodeExecutionOffload(
                tenant_id="tenant",
                app_id="app",
                node_execution_id=execution.id,
                type_=type_,
                file_id=file.id,
            )
            for type_, file in (
                (ExecutionOffLoadType.INPUTS, files[index]),
                (ExecutionOffLoadType.PROCESS_DATA, files[-1]),
            )
        ]
    readers: list[Session] = []
    reads: list[str] = []
    query_count = 0

    def track_reader(session: Session, *_args: object) -> None:
        readers.append(session)

    def count_query(state: ORMExecuteState) -> None:
        nonlocal query_count
        assert state.is_select
        query_count += 1

    def load_storage(key: str) -> bytes:
        assert readers
        assert all(not session.in_transaction() for session in readers)
        reads.append(key)
        return json.dumps({"file": key}).encode()

    monkeypatch.setattr(storage, "load", load_storage)
    event.listen(sqlite_session_factory, "after_begin", track_reader)
    event.listen(sqlite_session_factory, "do_orm_execute", count_query)
    try:
        repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
        assert repository.load_full_payloads([]) == {}
        inline = WorkflowNodeExecutionModel(id="inline", tenant_id="tenant", inputs='{"inline":true}')
        inline.offload_data = []
        full_inline = repository.load_full_payloads([inline])[inline.id]
        assert full_inline.inputs == {"inline": True}
        assert full_inline.outputs is None
        assert full_inline.process_data is None
        assert query_count == 0

        full = repository.load_full_payloads(executions)
    finally:
        event.remove(sqlite_session_factory, "after_begin", track_reader)
        event.remove(sqlite_session_factory, "do_orm_execute", count_query)

    assert query_count == (execution_count + 1000) // 1000
    assert len(reads) == len(set(reads)) == execution_count + 1
    for index, execution in enumerate(executions):
        payloads = full[execution.id]
        assert payloads.inputs == {"file": files[index].key}
        assert payloads.process_data == {"file": files[-1].key}
        assert payloads.outputs == {"index": index}


@pytest.mark.parametrize("logstore", [False, True])
def test_app_deletion_removes_nested_caller_records_and_offloads(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, logstore: bool
) -> None:
    with sqlite_session_factory.begin() as session:
        for execution_id, app_id, tenant_id, root_app_id, origin in (
            ("direct", "root-app", "tenant", None, WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN),
            ("child", "source-app", "tenant", "root-app", WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL),
            ("other-app", "source-app", "tenant", "other-app", WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL),
            (
                "other-tenant",
                "source-app",
                "other-tenant",
                "root-app",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            ),
            ("wrong-origin", "source-app", "tenant", "root-app", WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN),
        ):
            session.add(
                WorkflowNodeExecutionModel(
                    id=execution_id,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id="workflow",
                    workflow_run_id="run",
                    node_id="node",
                    node_type="agent",
                    title="Agent",
                    index=1,
                    triggered_from=origin,
                    status=WorkflowNodeExecutionStatus.PAUSED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account",
                    process_data=json.dumps({WORKFLOW_TOOL_ROOT_APP_ID_KEY: root_app_id}) if root_app_id else None,
                )
            )
        session.add(
            WorkflowNodeExecutionOffload(
                tenant_id="tenant",
                app_id="source-app",
                node_execution_id="child",
                type_=ExecutionOffLoadType.PROCESS_DATA,
                file_id=str(uuid4()),
            )
        )
    repository: DifyAPIWorkflowNodeExecutionRepository
    if logstore:
        apply_config_overrides(
            monkeypatch,
            API_WORKFLOW_NODE_EXECUTION_REPOSITORY=(
                "extensions.logstore.repositories.logstore_api_workflow_node_execution_repository."
                "LogstoreAPIWorkflowNodeExecutionRepository"
            ),
        )
        with patch("extensions.logstore.repositories.logstore_api_workflow_node_execution_repository.AliyunLogStore"):
            repository = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sqlite_session_factory)
    else:
        repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)

    assert repository.delete_executions_by_app("tenant", "root-app", batch_size=1) == 2
    with sqlite_session_factory() as session:
        assert session.get(WorkflowNodeExecutionModel, "direct") is None
        assert session.get(WorkflowNodeExecutionModel, "child") is None
        for execution_id in ("other-app", "other-tenant", "wrong-origin"):
            assert session.get(WorkflowNodeExecutionModel, execution_id) is not None
        assert session.scalar(select(func.count()).select_from(WorkflowNodeExecutionOffload)) == 0


def test_workflow_history_and_last_execution_exclude_recursive_tool_nodes(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    root_id, child_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        for execution_id, index, origin in (
            (root_id, 1, WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN),
            (child_id, 2, WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL),
        ):
            execution = WorkflowNodeExecutionModel(
                id=execution_id,
                tenant_id="tenant",
                app_id="app",
                workflow_id="workflow",
                workflow_run_id="run",
                node_id="same-node",
                node_type="code",
                title="Code",
                index=index,
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                triggered_from=origin,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account",
            )
            execution.created_at = datetime(2026, 1, 1) + timedelta(seconds=index)
            session.add(execution)
    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)

    history = repository.get_executions_by_workflow_run(tenant_id="tenant", app_id="app", workflow_run_id="run")
    latest = repository.get_node_last_execution(
        tenant_id="tenant", app_id="app", workflow_id="workflow", node_id="same-node"
    )

    assert [execution.id for execution in history] == [root_id]
    assert latest is not None
    assert latest.id == root_id


def test_last_run_keeps_durable_external_preview_identity_while_paused(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    ids = [str(uuid4()) for _ in range(4)]
    with sqlite_session_factory.begin() as session:
        for index, (record_id, origin, status, metadata) in enumerate(
            (
                (ids[0], "workflow-run", "succeeded", None),
                (ids[1], "single-step", "paused", {"agent_log": {"external_wait": True, "invocation_id": "inv"}}),
                (ids[2], "single-step", "paused", None),
                (ids[3], "workflow-tool", "paused", {"agent_log": {"external_wait": True, "invocation_id": "tool"}}),
            )
        ):
            row = WorkflowNodeExecutionModel(
                id=record_id,
                tenant_id="tenant",
                app_id="app",
                workflow_id="workflow",
                node_execution_id=f"logical-{index}",
                node_id="same-node",
                node_type="agent",
                title="External",
                index=index,
                status=WorkflowNodeExecutionStatus(status),
                triggered_from=WorkflowNodeExecutionTriggeredFrom(origin),
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account",
                execution_metadata=json.dumps(metadata) if metadata else None,
            )
            row.created_at = datetime(2026, 1, 1) + timedelta(seconds=index)
            session.add(row)
    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    latest = repository.get_node_last_execution("tenant", "app", "workflow", "same-node")
    assert latest is not None
    assert latest.id == ids[1]  # Return this exact pending caller, never the older successful full Run.
    assert latest.node_execution_id == "logical-1"
    with sqlite_session_factory.begin() as session:
        current = session.get(WorkflowNodeExecutionModel, ids[1])
        assert current is not None
        current.status = WorkflowNodeExecutionStatus.SUCCEEDED
    terminal = repository.get_node_last_execution("tenant", "app", "workflow", "same-node")
    assert terminal is not None
    assert terminal.id == ids[1]


def test_workflow_tool_children_are_scoped_to_exact_parent_and_run(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    parent_id = str(uuid4())
    records = [
        (parent_id, "tenant", "run", "caller-app", "tool", None, "parent-engine"),
        ("direct-child", "tenant", "run", "source-app", "tool", "parent-engine", "child-engine"),
        ("nested-child", "tenant", "run", "nested-app", "start", "child-engine", None),
        ("other-call", "tenant", "run", "source-app", "start", "other-engine", None),
        ("other-run", "tenant", "other-run", "source-app", "start", "parent-engine", None),
        ("other-tenant", "other-tenant", "run", "source-app", "start", "parent-engine", None),
        ("other-caller", "tenant", "run", "source-app", "start", "parent-engine", None),
        ("legacy-child", "tenant", "run", "source-app", "start", None, None),
    ]
    with sqlite_session_factory.begin() as session:
        for index, (execution_id, tenant, run, app, node_type, owner, engine_id) in enumerate(records):
            execution = WorkflowNodeExecutionModel(
                id=execution_id,
                tenant_id=tenant,
                app_id=app,
                workflow_id=f"{app}-workflow",
                workflow_run_id=run,
                node_execution_id=engine_id,
                node_id="same-node",
                node_type=node_type,
                title="Node",
                index=index,
                triggered_from_workflow_id=(
                    "source-app-workflow"
                    if execution_id in {"nested-child", "other-caller"}
                    else "caller-app-workflow"
                    if owner
                    else None
                ),
                triggered_from_node_execution_id=owner,
                process_data=None,
                outputs='{"answer":"approved"}',
                status=WorkflowNodeExecutionStatus.PAUSED
                if execution_id == "direct-child"
                else WorkflowNodeExecutionStatus.SUCCEEDED,
                triggered_from=(
                    WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
                    if execution_id == parent_id
                    else WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
                ),
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account",
            )
            execution.created_at = datetime(2026, 1, 1) + timedelta(seconds=index)
            session.add(execution)
        session.add(
            WorkflowNodeExecutionOffload(
                tenant_id="tenant",
                app_id="source-app",
                node_execution_id="direct-child",
                type_=ExecutionOffLoadType.PROCESS_DATA,
                file_id=str(uuid4()),
            )
        )
    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    loaded_execution_ids: list[str] = []

    def record_loaded_execution(execution: WorkflowNodeExecutionModel, _context: object) -> None:
        loaded_execution_ids.append(execution.id)

    for requested_id in (parent_id, "parent-engine"):
        loaded_execution_ids.clear()
        event.listen(WorkflowNodeExecutionModel, "load", record_loaded_execution)
        try:
            children = repository.get_workflow_tool_executions("tenant", "run", requested_id)
        finally:
            event.remove(WorkflowNodeExecutionModel, "load", record_loaded_execution)
        assert [child.id for child in children] == ["direct-child"]
        assert loaded_execution_ids == ["direct-child"]
        assert children[0].app_id == "source-app"
        assert children[0].outputs_dict == {"answer": "approved"}
        assert children[0].status == WorkflowNodeExecutionStatus.PAUSED
        assert children[0].process_data_truncated
    assert [child.id for child in repository.get_workflow_tool_executions("tenant", "run", "direct-child")] == [
        "nested-child"
    ]
    assert repository.get_workflow_tool_executions("tenant", "run", "unknown") == []


def test_resolve_visible_node_ids_walks_nested_workflow_tools_and_guards_cycles(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    root_direct_id = str(uuid4())
    root_legacy_id = str(uuid4())
    outer_tool_id = str(uuid4())
    inner_tool_id = str(uuid4())
    leaf_form_id = str(uuid4())
    recursive_tool_id = str(uuid4())
    recursive_leaf_id = str(uuid4())
    cycle_a_id = str(uuid4())
    cycle_b_id = str(uuid4())
    other_app_root_id = str(uuid4())
    non_tool_parent_id = str(uuid4())
    non_tool_child_id = str(uuid4())
    wrong_wf_child_id = str(uuid4())

    rows = (
        # Top-level node matched by logical node_execution_id
        (
            root_direct_id,
            "root-direct-exec",
            "root-app",
            "direct-approval",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        # Top-level legacy node where node_execution_id is None (fallback to id)
        (
            root_legacy_id,
            None,
            "root-app",
            "legacy-approval",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        # 2-level nested Workflow Tool: root(outer-tool) -> mid(inner-tool) -> leaf(child-approval)
        (
            outer_tool_id,
            "outer-tool-exec",
            "root-app",
            "outer-tool",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            inner_tool_id,
            "inner-tool-exec",
            "mid-app",
            "inner-tool",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "root-app-workflow",
            "outer-tool-exec",
        ),
        (
            leaf_form_id,
            "leaf-form-exec",
            "leaf-app",
            "child-approval",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "mid-app-workflow",
            "inner-tool-exec",
        ),
        # Recursive self-calling Workflow Tool: same app_id == root-app, triggered_from == WORKFLOW_TOOL
        (
            recursive_tool_id,
            "recursive-tool-exec",
            "root-app",
            "recursive-outer",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            recursive_leaf_id,
            "recursive-leaf-exec",
            "root-app",
            "recursive-inner",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "root-app-workflow",
            "recursive-tool-exec",
        ),
        # Cycle must terminate without returning a node_id
        (
            cycle_a_id,
            "cycle-a-exec",
            "mid-app",
            "cycle-a",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "mid-app-workflow",
            "cycle-b-exec",
        ),
        (
            cycle_b_id,
            "cycle-b-exec",
            "mid-app",
            "cycle-b",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "mid-app-workflow",
            "cycle-a-exec",
        ),
        # Different root app in same run must not resolve for root-app
        (
            other_app_root_id,
            "other-app-exec",
            "other-app",
            "foreign-node",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        # Non-Tool parent must not be accepted as a Workflow Tool caller
        (
            non_tool_parent_id,
            "non-tool-parent-exec",
            "root-app",
            "root-llm",
            "llm",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            non_tool_child_id,
            "non-tool-child-exec",
            "leaf-app",
            "child-under-llm",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "root-app-workflow",
            "non-tool-parent-exec",
        ),
        # Mismatched triggered_from_workflow_id must not project onto parent tool
        (
            wrong_wf_child_id,
            "wrong-wf-child-exec",
            "leaf-app",
            "child-wrong-wf",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "different-workflow",
            "outer-tool-exec",
        ),
    )

    with sqlite_session_factory.begin() as session:
        for index, (
            row_id,
            exec_id,
            app_id,
            node_id,
            node_type,
            origin,
            parent_wf_id,
            parent_exec_id,
        ) in enumerate(rows, start=1):
            execution = WorkflowNodeExecutionModel(
                id=row_id,
                tenant_id="tenant",
                app_id=app_id,
                workflow_id=f"{app_id}-workflow",
                workflow_run_id="run",
                node_execution_id=exec_id,
                node_id=node_id,
                node_type=node_type,
                title=node_id,
                index=index,
                triggered_from=origin,
                triggered_from_workflow_id=parent_wf_id,
                triggered_from_node_execution_id=parent_exec_id,
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account",
            )
            execution.created_at = datetime(2026, 1, 1) + timedelta(seconds=index)
            session.add(execution)

    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    resolved = repository.resolve_visible_node_ids(
        tenant_id="tenant",
        root_app_id="root-app",
        workflow_run_id="run",
        node_execution_ids=[
            "root-direct-exec",
            root_legacy_id,
            "leaf-form-exec",
            "recursive-leaf-exec",
            "cycle-a-exec",
            "other-app-exec",
            "non-tool-child-exec",
            "wrong-wf-child-exec",
            "missing-exec",
        ],
    )

    assert resolved == {
        "root-direct-exec": "direct-approval",
        root_legacy_id: "legacy-approval",
        "leaf-form-exec": "outer-tool",
        "recursive-leaf-exec": "recursive-outer",
    }
    assert (
        repository.resolve_visible_node_ids(
            tenant_id="other-tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=["leaf-form-exec"],
        )
        == {}
    )
    assert (
        repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[],
        )
        == {}
    )
    # Existing visibility filter on get_executions_by_workflow_run remains unchanged.
    visible_ids = {
        row.id
        for row in repository.get_executions_by_workflow_run(
            tenant_id="tenant", app_id="root-app", workflow_run_id="run"
        )
    }
    assert visible_ids == {root_direct_id, root_legacy_id, outer_tool_id, recursive_tool_id, non_tool_parent_id}
