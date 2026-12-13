from datetime import datetime

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.agent import AgentWorkingResourceStatus, AgentWorkspace, AgentWorkspaceOwnerType
from models.enums import WorkflowRunTriggeredFrom
from models.workflow import WorkflowRun, WorkflowType
from repositories.log_deletion.workflow_run_cleanup import delete_workflow_runs_in_session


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
