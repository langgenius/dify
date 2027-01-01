"""Keep delayed execution history consistent with durable workflow termination."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from graphon.entities import WorkflowNodeExecution
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import ensure_naive_utc
from models.workflow import WorkflowNodeExecutionModel, WorkflowRun

_TERMINAL_CONTROLLED_RUN_STATUSES = (
    WorkflowExecutionStatus.STOPPED,
    WorkflowExecutionStatus.FAILED,
)
_LIVE_RUN_STATUSES = (
    WorkflowExecutionStatus.RUNNING,
    WorkflowExecutionStatus.PAUSED,
)
_LIVE_NODE_STATUSES = (
    WorkflowNodeExecutionStatus.RUNNING,
    WorkflowNodeExecutionStatus.PAUSED,
    WorkflowNodeExecutionStatus.RETRY,
)


def is_stopped_workflow_run(run: WorkflowRun | None) -> bool:
    return run is not None and run.stop_requested_at is not None and run.status in _TERMINAL_CONTROLLED_RUN_STATUSES


def should_preserve_workflow_run(existing_run: WorkflowRun, incoming_status: WorkflowExecutionStatus) -> bool:
    return is_stopped_workflow_run(existing_run) or (
        existing_run.status in _TERMINAL_CONTROLLED_RUN_STATUSES and incoming_status in _LIVE_RUN_STATUSES
    )


def get_stopped_workflow_run(
    session: Session,
    *,
    tenant_id: str,
    workflow_run_id: str | None,
    lock: bool = False,
    incoming_status: WorkflowExecutionStatus | None = None,
) -> WorkflowRun | None:
    if workflow_run_id is None:
        return None
    statement = select(WorkflowRun).where(WorkflowRun.tenant_id == tenant_id, WorkflowRun.id == workflow_run_id)
    if lock:
        statement = statement.with_for_update()
    run = session.scalar(statement)
    if run is None:
        return None
    if incoming_status is not None:
        return run if should_preserve_workflow_run(run, incoming_status) else None
    return run if is_stopped_workflow_run(run) else None


def apply_workflow_stop_to_node(
    execution: WorkflowNodeExecution | WorkflowNodeExecutionModel, stopped_run: WorkflowRun | None
) -> None:
    if stopped_run is None or execution.status not in _LIVE_NODE_STATUSES:
        return
    execution.status = WorkflowNodeExecutionStatus.FAILED
    execution.error = stopped_run.error or (
        "User requested stop" if stopped_run.status == WorkflowExecutionStatus.STOPPED else None
    )
    execution.finished_at = stopped_run.finished_at
    if stopped_run.finished_at is not None:
        execution.elapsed_time = max(
            (stopped_run.finished_at - ensure_naive_utc(execution.created_at)).total_seconds(), 0.0
        )
