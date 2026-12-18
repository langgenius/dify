import json
from collections.abc import Mapping, Sequence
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


def test_resolve_visible_node_ids_uses_targeted_hop_lookups_without_full_run_scan(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    direct_id = str(uuid4())
    outer_tool_id = str(uuid4())
    inner_tool_id = str(uuid4())
    child_approval_1_id = str(uuid4())
    child_approval_2_id = str(uuid4())
    regen_pk_id = str(uuid4())
    regen_exec_id = str(uuid4())
    non_canonical_urn_pk_id = str(uuid4())
    non_canonical_urn_exec_id = f"urn:uuid:{uuid4()}"
    non_canonical_hyphen_pk_id = str(uuid4())
    non_canonical_hyphen_exec_id = "ab-cdef0112345678abcd1234567890ab"
    non_canonical_upper_pk_id = str(uuid4())
    non_canonical_upper_exec_id = str(uuid4()).upper()
    other_run_id = str(uuid4())
    self_cycle_id = str(uuid4())
    unrelated_ids = [str(uuid4()) for _ in range(15)]

    with sqlite_session_factory.begin() as session:
        for index, row_id in enumerate(unrelated_ids, start=1):
            session.add(
                WorkflowNodeExecutionModel(
                    id=row_id,
                    tenant_id="tenant",
                    app_id="root-app",
                    workflow_id="root-app-workflow",
                    workflow_run_id="run",
                    node_execution_id=row_id,
                    node_id=f"llm-{index}",
                    node_type="llm",
                    title=f"llm-{index}",
                    index=index,
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account",
                )
            )

        targeted_rows = (
            (
                direct_id,
                direct_id,
                "run",
                "root-app",
                "root-app-workflow",
                "direct-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            (
                outer_tool_id,
                outer_tool_id,
                "run",
                "root-app",
                "root-app-workflow",
                "outer-tool",
                "tool",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            (
                inner_tool_id,
                inner_tool_id,
                "run",
                "mid-app",
                "mid-app-workflow",
                "inner-tool",
                "tool",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                "root-app-workflow",
                outer_tool_id,
            ),
            (
                child_approval_1_id,
                child_approval_1_id,
                "run",
                "leaf-app",
                "leaf-app-workflow",
                "child-approval-1",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                "mid-app-workflow",
                inner_tool_id,
            ),
            (
                child_approval_2_id,
                child_approval_2_id,
                "run",
                "leaf-app",
                "leaf-app-workflow",
                "child-approval-2",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                "mid-app-workflow",
                inner_tool_id,
            ),
            # Production duplicate-key regeneration: PK id and logical node_execution_id are distinct canonical UUIDs.
            (
                regen_pk_id,
                regen_exec_id,
                "run",
                "leaf-app",
                "leaf-app-workflow",
                "regen-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                "root-app-workflow",
                outer_tool_id,
            ),
            # Non-canonical UUID spellings accepted by Python uuid.UUID but rejected/normalized by PostgreSQL UUID.
            (
                non_canonical_urn_pk_id,
                non_canonical_urn_exec_id,
                "run",
                "root-app",
                "root-app-workflow",
                "urn-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            (
                non_canonical_hyphen_pk_id,
                non_canonical_hyphen_exec_id,
                "run",
                "root-app",
                "root-app-workflow",
                "hyphen-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            (
                non_canonical_upper_pk_id,
                non_canonical_upper_exec_id,
                "run",
                "root-app",
                "root-app-workflow",
                "upper-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            # Same tenant & app in a different workflow_run_id must stay isolated.
            (
                other_run_id,
                other_run_id,
                "other-run",
                "root-app",
                "root-app-workflow",
                "other-run-approval",
                "human-input",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                None,
                None,
            ),
            (
                self_cycle_id,
                self_cycle_id,
                "run",
                "mid-app",
                "mid-app-workflow",
                "self-cycle",
                "tool",
                WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                "mid-app-workflow",
                self_cycle_id,
            ),
        )
        for offset, (
            row_id,
            exec_id,
            run_id,
            app_id,
            workflow_id,
            node_id,
            node_type,
            origin,
            parent_wf_id,
            parent_exec_id,
        ) in enumerate(targeted_rows, start=100):
            session.add(
                WorkflowNodeExecutionModel(
                    id=row_id,
                    tenant_id="tenant",
                    app_id=app_id,
                    workflow_id=workflow_id,
                    workflow_run_id=run_id,
                    node_execution_id=exec_id,
                    node_id=node_id,
                    node_type=node_type,
                    title=node_id,
                    index=offset,
                    triggered_from=origin,
                    triggered_from_workflow_id=parent_wf_id,
                    triggered_from_node_execution_id=parent_exec_id,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account",
                )
            )

    with sqlite_session_factory() as session:
        engine = session.get_bind()

    executed_queries: list[tuple[str, set[object]]] = []

    def record_sql(
        _conn,
        _cursor,
        statement: str,
        parameters: Mapping[str, object] | Sequence[object] | None,
        _context,
        _executemany,
    ) -> None:
        param_values = set(parameters.values()) if isinstance(parameters, Mapping) else set(parameters or ())
        executed_queries.append((statement, param_values))

    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        # Top-level direct approval finishes in a single PK point lookup with exact bound IDs.
        assert repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[direct_id],
        ) == {direct_id: "direct-approval"}
        assert len(executed_queries) == 1
        assert "workflow_node_executions.id IN" in executed_queries[0][0]
        assert "workflow_node_executions.node_execution_id IN" not in executed_queries[0][0]
        assert executed_queries[0][1] == {direct_id, "tenant", "run"}

        # Two sibling forms sharing a 2-level nested Workflow Tool merge parent lookups (3 PK queries total).
        executed_queries.clear()
        assert repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[child_approval_1_id, child_approval_2_id],
        ) == {
            child_approval_1_id: "outer-tool",
            child_approval_2_id: "outer-tool",
        }
        assert len(executed_queries) == 3
        assert all("workflow_node_executions.id IN" in sql for sql, _ in executed_queries)
        assert all("workflow_node_executions.node_execution_id IN" not in sql for sql, _ in executed_queries)
        assert [params for _, params in executed_queries] == [
            {child_approval_1_id, child_approval_2_id, "tenant", "run"},
            {inner_tool_id, "tenant", "run"},
            {outer_tool_id, "tenant", "run"},
        ]

        # Canonical UUID whose PK was regenerated misses PK lookup once, then resolves via node_execution_id fallback.
        executed_queries.clear()
        assert repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[regen_exec_id],
        ) == {regen_exec_id: "outer-tool"}
        assert len(executed_queries) == 3
        assert "workflow_node_executions.id IN" in executed_queries[0][0]
        assert executed_queries[0][1] == {regen_exec_id, "tenant", "run"}
        assert "workflow_node_executions.node_execution_id IN" in executed_queries[1][0]
        assert executed_queries[1][1] == {regen_exec_id, "tenant", "run"}
        assert "workflow_node_executions.id IN" in executed_queries[2][0]
        assert executed_queries[2][1] == {outer_tool_id, "tenant", "run"}

        # Non-canonical UUID spellings never bind to the PostgreSQL UUID primary-key column.
        executed_queries.clear()
        assert repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[
                non_canonical_urn_exec_id,
                non_canonical_hyphen_exec_id,
                non_canonical_upper_exec_id,
            ],
        ) == {
            non_canonical_urn_exec_id: "urn-approval",
            non_canonical_hyphen_exec_id: "hyphen-approval",
            non_canonical_upper_exec_id: "upper-approval",
        }
        assert len(executed_queries) == 1
        assert "workflow_node_executions.id IN" not in executed_queries[0][0]
        assert "workflow_node_executions.node_execution_id IN" in executed_queries[0][0]
        assert executed_queries[0][1] == {
            non_canonical_urn_exec_id,
            non_canonical_hyphen_exec_id,
            non_canonical_upper_exec_id,
            "tenant",
            "run",
        }

        # Execution rows from another workflow_run_id are excluded.
        executed_queries.clear()
        assert (
            repository.resolve_visible_node_ids(
                tenant_id="tenant",
                root_app_id="root-app",
                workflow_run_id="run",
                node_execution_ids=[other_run_id],
            )
            == {}
        )

        # Self-cycle stops after a single PK lookup without re-querying.
        executed_queries.clear()
        assert (
            repository.resolve_visible_node_ids(
                tenant_id="tenant",
                root_app_id="root-app",
                workflow_run_id="run",
                node_execution_ids=[self_cycle_id],
            )
            == {}
        )
        assert len(executed_queries) == 1
        assert executed_queries[0][1] == {self_cycle_id, "tenant", "run"}
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)


def test_resolve_visible_node_ids_handles_id_and_node_execution_id_collision_deterministically(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    id_x = str(uuid4())
    id_y = str(uuid4())
    id_z = str(uuid4())
    form_1_id = str(uuid4())
    form_2_id = str(uuid4())

    rows = (
        # Tool A has PK=X, logical=Y; Tool B has PK=Z, logical=X.
        (
            id_x,
            id_y,
            "root-app",
            "root-wf",
            "tool-a",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            id_z,
            id_x,
            "root-app",
            "root-wf",
            "tool-b",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            form_1_id,
            form_1_id,
            "child-app",
            "child-wf",
            "approval-1",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "root-wf",
            id_x,
        ),
        (
            form_2_id,
            form_2_id,
            "child-app",
            "child-wf",
            "approval-2",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "root-wf",
            id_z,
        ),
    )
    with sqlite_session_factory.begin() as session:
        for index, (
            row_id,
            exec_id,
            app_id,
            workflow_id,
            node_id,
            node_type,
            origin,
            parent_wf_id,
            parent_exec_id,
        ) in enumerate(rows, start=1):
            session.add(
                WorkflowNodeExecutionModel(
                    id=row_id,
                    tenant_id="tenant",
                    app_id=app_id,
                    workflow_id=workflow_id,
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
            )

    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    # Logical node_execution_id precedence must stay identical whether F1 is queried alone or batched with F2.
    assert repository.resolve_visible_node_ids(
        tenant_id="tenant",
        root_app_id="root-app",
        workflow_run_id="run",
        node_execution_ids=[form_1_id],
    ) == {form_1_id: "tool-b"}
    assert repository.resolve_visible_node_ids(
        tenant_id="tenant",
        root_app_id="root-app",
        workflow_run_id="run",
        node_execution_ids=[form_1_id, form_2_id],
    ) == {form_1_id: "tool-b", form_2_id: "tool-b"}


def test_resolve_visible_node_ids_respects_max_walk_depth(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import repositories.sqlalchemy_api_workflow_node_execution_repository as repo_module

    monkeypatch.setattr(repo_module, "_MIN_VISIBILITY_WALK_DEPTH", 2)

    outer_id = str(uuid4())
    mid1_id = str(uuid4())
    mid2_id = str(uuid4())
    leaf_within_depth_id = str(uuid4())
    leaf_beyond_depth_id = str(uuid4())

    rows = (
        (
            outer_id,
            "root-app",
            "wf-0",
            "outer-tool",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            None,
            None,
        ),
        (
            mid1_id,
            "app-1",
            "wf-1",
            "mid-1",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "wf-0",
            outer_id,
        ),
        (
            mid2_id,
            "app-2",
            "wf-2",
            "mid-2",
            "tool",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "wf-1",
            mid1_id,
        ),
        (
            leaf_within_depth_id,
            "app-2",
            "wf-2",
            "leaf-ok",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "wf-1",
            mid1_id,
        ),
        (
            leaf_beyond_depth_id,
            "app-3",
            "wf-3",
            "leaf-too-deep",
            "human-input",
            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            "wf-2",
            mid2_id,
        ),
    )
    with sqlite_session_factory.begin() as session:
        for index, (
            row_id,
            app_id,
            workflow_id,
            node_id,
            node_type,
            origin,
            parent_wf_id,
            parent_exec_id,
        ) in enumerate(rows, start=1):
            session.add(
                WorkflowNodeExecutionModel(
                    id=row_id,
                    tenant_id="tenant",
                    app_id=app_id,
                    workflow_id=workflow_id,
                    workflow_run_id="run",
                    node_execution_id=row_id,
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
            )

    with sqlite_session_factory() as session:
        engine = session.get_bind()

    executed_queries: list[tuple[str, set[object]]] = []

    def record_sql(
        _conn,
        _cursor,
        statement: str,
        parameters: Mapping[str, object] | Sequence[object] | None,
        _context,
        _executemany,
    ) -> None:
        param_values = set(parameters.values()) if isinstance(parameters, Mapping) else set(parameters or ())
        executed_queries.append((statement, param_values))

    repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)

    # Asymmetric case 1: WORKFLOW_CALL_MAX_DEPTH (1) < _MIN_VISIBILITY_WALK_DEPTH (2) -> effective cap is 2.
    apply_config_overrides(monkeypatch, WORKFLOW_CALL_MAX_DEPTH=1)
    assert repository.resolve_visible_node_ids(
        tenant_id="tenant",
        root_app_id="root-app",
        workflow_run_id="run",
        node_execution_ids=[leaf_within_depth_id, leaf_beyond_depth_id],
    ) == {leaf_within_depth_id: "outer-tool"}

    # Standalone over-depth chain must stop database queries at hop == max_hops (3 queries: leaf -> mid2 -> mid1).
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        assert (
            repository.resolve_visible_node_ids(
                tenant_id="tenant",
                root_app_id="root-app",
                workflow_run_id="run",
                node_execution_ids=[leaf_beyond_depth_id],
            )
            == {}
        )
        assert [params for _, params in executed_queries] == [
            {leaf_beyond_depth_id, "tenant", "run"},
            {mid2_id, "tenant", "run"},
            {mid1_id, "tenant", "run"},
        ]

        # Asymmetric case 2: WORKFLOW_CALL_MAX_DEPTH (3) > _MIN_VISIBILITY_WALK_DEPTH (2) -> effective cap is 3.
        executed_queries.clear()
        apply_config_overrides(monkeypatch, WORKFLOW_CALL_MAX_DEPTH=3)
        assert repository.resolve_visible_node_ids(
            tenant_id="tenant",
            root_app_id="root-app",
            workflow_run_id="run",
            node_execution_ids=[leaf_beyond_depth_id],
        ) == {leaf_beyond_depth_id: "outer-tool"}
        assert [params for _, params in executed_queries] == [
            {leaf_beyond_depth_id, "tenant", "run"},
            {mid2_id, "tenant", "run"},
            {mid1_id, "tenant", "run"},
            {outer_id, "tenant", "run"},
        ]
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
