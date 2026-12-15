from datetime import datetime

import pytest
from psycopg2.errors import LockNotAvailable, QueryCanceled
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.agent import AgentWorkingResourceStatus, AgentWorkspace, AgentWorkspaceOwnerType
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.model import MessageFile, UploadFile
from models.workflow import WorkflowRun, WorkflowType
from repositories.log_deletion.workflow_run_cleanup import delete_workflow_runs_in_session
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
    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=deleted.append)
    candidates = ("shared", "exclusive", "foreign")

    def fail_owner_check(state: ORMExecuteState) -> None:
        """Interrupt the attachment query after locking the candidates."""
        if state.bind_mapper is not None and state.bind_mapper.class_ is MessageFile:
            raise OperationalError(None, None, cause)

    event.listen(sqlite_session_factory, "do_orm_execute", fail_owner_check)
    try:
        with pytest.raises(expected):
            reclaim(tenant_id="tenant-1", upload_file_ids=candidates, tool_file_ids=())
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

    assert reclaim(tenant_id="tenant-1", upload_file_ids=candidates, tool_file_ids=()) == ("exclusive",)
    assert reclaim(tenant_id="tenant-1", upload_file_ids=candidates, tool_file_ids=()) == ()
    assert deleted == ["uploads/exclusive"]


def test_delete_workflow_runs_looks_up_workspaces_once_per_batch(sqlite_session: Session) -> None:
    runs = [
        WorkflowRun(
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
        for _ in range(3)
    ]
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
