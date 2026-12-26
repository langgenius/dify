import json
from datetime import datetime
from functools import partial
from time import monotonic

import pytest
from psycopg2.errors import LockNotAvailable, QueryCanceled
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.agent import AgentWorkingResourceStatus, AgentWorkspace, AgentWorkspaceOwnerType
from models.enums import ConversationFromSource, ExecutionOffLoadType, WorkflowRunTriggeredFrom
from models.external_agent import ExternalAgentFileLease, ExternalAgentInvocation
from models.model import MessageFile, UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.log_deletion import workflow_run_cleanup
from repositories.log_deletion.workflow_run_cleanup import (
    collect_workflow_run_cleanup_artifacts,
    delete_workflow_runs_in_session,
)
from services.file_adapters import build_log_deletion_file_cleanup
from tests.helpers.unit.model_factories import make_app, make_conversation, make_upload_file


@pytest.mark.parametrize(
    ("cause", "expected"),
    [
        (QueryCanceled(), TimeoutError),
        (PyMySQLOperationalError(3024, "statement timeout"), TimeoutError),
        (LockNotAvailable(), OperationalError),
    ],
)
def test_recheck_failed_file_group_uses_current_owners(
    sqlite_session_factory: sessionmaker[Session], cause: Exception, expected: type[Exception]
) -> None:
    """Failed ownership checks keep metadata and blobs. Rechecking must protect a newly attached input."""
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_upload_file(file_id="shared", key="uploads/shared"),
                make_upload_file(file_id="exclusive", key="uploads/exclusive"),
                make_upload_file(file_id="foreign", tenant_id="tenant-2", key="uploads/foreign"),
            ]
        )
    deleted: list[str] = []
    candidates = ("shared", "exclusive", "foreign")
    reclaim = partial(
        build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=deleted.append),
        tenant_id="tenant-1",
        task_id="task-1",
        upload_file_ids=candidates,
        tool_file_ids=(),
    )

    def fail_owner_check(state: ORMExecuteState) -> None:
        """Interrupt the attachment query after locking the candidates."""
        if state.bind_mapper is not None and state.bind_mapper.class_ is MessageFile:
            raise OperationalError(None, None, cause)

    event.listen(sqlite_session_factory, "do_orm_execute", fail_owner_check)
    try:
        with pytest.raises(expected):
            reclaim(deadline=monotonic() + 45)
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", fail_owner_check)
    assert deleted == []
    with sqlite_session_factory.begin() as session:
        assert all(session.get(UploadFile, file_id) is not None for file_id in candidates)
        session.add(make_app())
        session.add(
            make_conversation(
                from_source=ConversationFromSource.API,
                inputs={"doc": {"transfer_method": "local_file", "upload_file_id": "shared"}},
            )
        )

    assert reclaim(deadline=monotonic() + 45) == ("exclusive",)
    assert reclaim(deadline=monotonic() + 45) == ()
    assert deleted == ["uploads/exclusive"]


def test_reclamation_deadline_rolls_back_flushed_metadata(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expiry during metadata removal must roll back deletes and discard pending storage callbacks."""
    with sqlite_session_factory.begin() as session:
        session.add(make_upload_file(file_id="exclusive", key="uploads/exclusive"))
    deleted: list[str] = []
    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=deleted.append)
    deadline = monotonic() + 45

    @event.listens_for(sqlite_session_factory, "after_flush")
    def expire_after_delete(session: Session, _context: object) -> None:
        """Expire the shared deadline once an upload DELETE has reached the database."""
        if session.deleted:
            monkeypatch.setattr("repositories.file.reference_queries.monotonic", lambda: deadline)

    with pytest.raises(TimeoutError):
        reclaim(
            tenant_id="tenant-1", task_id="task-1", upload_file_ids=("exclusive",), tool_file_ids=(), deadline=deadline
        )
    assert deleted == []
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, "exclusive") is not None


def test_reclamation_deadline_skips_only_remaining_blobs_after_commit(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A skipped blob keeps its committed deletion and can be traced by the originating tenant and task."""
    candidates = ("first", "second")
    with sqlite_session_factory.begin() as session:
        session.add_all(make_upload_file(file_id=value, key=f"uploads/{value}") for value in candidates)
    deleted: list[str] = []
    deadline = monotonic() + 45

    def delete_blob(key: str) -> None:
        """Consume the remaining budget on the first storage request."""
        deleted.append(key)
        monkeypatch.setattr("repositories.file.upload_file_reclamation.monotonic", lambda: deadline)

    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=delete_blob)
    released = reclaim(
        tenant_id="tenant-1", task_id="task-42", upload_file_ids=candidates, tool_file_ids=(), deadline=deadline
    )
    assert set(released) == set(candidates)
    assert len(deleted) == 1
    skipped = next(value for value in candidates if f"uploads/{value}" not in deleted)
    [warning] = [record for record in caplog.records if "Skipped blob deletion" in record.getMessage()]
    assert f"tenant=tenant-1 task=task-42 file_id={skipped} key=uploads/{skipped}" in warning.getMessage()
    assert vars(warning)["tenant_id"] == "tenant-1"
    assert vars(warning)["task_id"] == "task-42"
    with sqlite_session_factory() as session:
        assert all(session.get(UploadFile, value) is None for value in candidates)


def _make_run() -> WorkflowRun:
    return WorkflowRun(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        status=WorkflowExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )


def test_temporary_copy_ownership_spans_all_run_batches(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two selected runs can share an exclusive copy, but a surviving lease must protect its copy."""
    monkeypatch.setattr(workflow_run_cleanup, "_ID_BATCH_SIZE", 1)
    for run_id in ("first", "second", "survivor"):
        sqlite_session.add(
            ExternalAgentInvocation(
                id=f"inv-{run_id}",
                tenant_id="tenant-1",
                agent_id="agent-1",
                request_key=run_id,
                execution_key=run_id,
                origin="chatflow",
                workflow_run_id=run_id,
            )
        )
        for key in ("exclusive", "shared") if run_id != "survivor" else ("shared",):
            sqlite_session.add(
                ExternalAgentFileLease(
                    id=f"{run_id}-{key}",
                    tenant_id="tenant-1",
                    invocation_id=f"inv-{run_id}",
                    file_id=f"file-{run_id}",
                    owner_id="user",
                    purpose="input",
                    storage_key=key,
                    temporary_copy=True,
                    expires_at=datetime(2026, 5, 10),
                )
            )
    sqlite_session.flush()

    artifacts = collect_workflow_run_cleanup_artifacts(
        sqlite_session, tenant_id="tenant-1", run_ids=["first", "second"]
    )

    assert artifacts.exclusive_blob_keys == ("exclusive",)
    assert artifacts.candidate_upload_file_ids == ("file-first", "file-second")


def test_cleanup_streams_nested_nodes_and_scopes_offloads_to_selected_runs(sqlite_session: Session) -> None:
    target, other = _make_run(), _make_run()
    sqlite_session.add_all([target, other])

    def add_tool_node(index: int, tenant_id: str, run_id: str) -> None:
        node = WorkflowNodeExecutionModel(
            tenant_id=tenant_id,
            app_id="nested-app",
            workflow_id="nested-workflow",
            workflow_run_id=run_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            index=index,
            node_id=f"node-{index}",
            node_type="tool",
            title="Nested tool",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            outputs=json.dumps({"file_kind": "upload_file", "file_id": f"output-{index}"}),
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
        )
        sqlite_session.add(node)
        sqlite_session.add(
            WorkflowNodeExecutionOffload(
                tenant_id=tenant_id,
                app_id=node.app_id,
                node_execution_id=node.id,
                type_=ExecutionOffLoadType.INPUTS,
                file_id=f"offload-{index}",
            )
        )

    # Every selected row has a distinct file, so dropping a partial page cannot go unnoticed.
    for index in range(65):
        add_tool_node(index, target.tenant_id, target.id)
    add_tool_node(65, target.tenant_id, other.id)
    add_tool_node(66, "tenant-2", target.id)
    sqlite_session.flush()

    @event.listens_for(sqlite_session, "do_orm_execute")
    def check_node_stream(state: ORMExecuteState) -> None:
        if state.is_select and state.bind_mapper is not None and state.bind_mapper.class_ is WorkflowNodeExecutionModel:
            assert state.execution_options.get("yield_per")

    try:
        artifacts = collect_workflow_run_cleanup_artifacts(
            sqlite_session, tenant_id=target.tenant_id, run_ids=[target.id]
        )
    finally:
        event.remove(sqlite_session, "do_orm_execute", check_node_stream)
    assert set(artifacts.candidate_upload_file_ids) == {
        f"{kind}-{i}" for i in range(65) for kind in ("output", "offload")
    }

    delete_workflow_runs_in_session(
        sqlite_session, tenant_id=target.tenant_id, app_id=target.app_id, run_ids=[target.id]
    )
    assert set(sqlite_session.scalars(select(WorkflowNodeExecutionModel.index))) == {65, 66}
    assert set(sqlite_session.scalars(select(WorkflowNodeExecutionOffload.file_id))) == {"offload-65", "offload-66"}


def test_delete_workflow_runs_looks_up_workspaces_once_per_batch(sqlite_session: Session) -> None:
    runs = [_make_run() for _ in range(3)]
    # The first run has no workspace. The second needs collection retried. The third is outside the batch.
    workspaces = [
        AgentWorkspace(
            tenant_id=run.tenant_id,
            app_id=run.app_id,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=run.id,
            owner_scope_key="root",
            backend_workspace_ref=f"workspace-{run.id}",
            status=AgentWorkingResourceStatus.RETIRED,
            active_guard=None,
            retired_at=datetime(2026, 5, 10),
        )
        for run in runs[1:]
    ]
    sqlite_session.add_all([*runs, *workspaces])
    sqlite_session.flush()
    workspace_reads = 0

    @event.listens_for(sqlite_session, "do_orm_execute")
    def count_workspace_reads(state: ORMExecuteState) -> None:
        nonlocal workspace_reads
        if state.is_select and state.bind_mapper is not None and state.bind_mapper.class_ is AgentWorkspace:
            workspace_reads += 1

    result = delete_workflow_runs_in_session(
        sqlite_session, tenant_id="tenant-1", app_id="app-1", run_ids=[runs[0].id, runs[1].id]
    )

    assert result.deleted_runs == 2
    assert result.retired_workspace_ids == (workspaces[0].id,)
    assert workspace_reads == 1
