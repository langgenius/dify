"""
Celery tasks for asynchronous workflow node execution storage operations.

These tasks provide asynchronous storage capabilities for workflow node execution data,
improving performance by offloading storage operations to background workers.
"""

import json
import logging
from typing import Any

from celery import shared_task
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError

from core.db.session_factory import session_factory
from core.workflow.node_execution import WorkflowNodeExecution as DifyWorkflowNodeExecution
from core.workflow.node_execution_process_data import keep_agent_and_tool_ids
from enums.creator import CreatorUserRole
from graphon.entities.workflow_node_execution import (
    WorkflowNodeExecution,
)
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models import WorkflowNodeExecutionModel
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from repositories.workflow_run_control import apply_workflow_stop_to_node, get_stopped_workflow_run

logger = logging.getLogger(__name__)

# Statuses of a node execution that has not finished. Deliveries carrying one of these
# can be overtaken by the delivery that finishes the same execution.
_LIVE_NODE_STATUSES = (
    WorkflowNodeExecutionStatus.RUNNING,
    WorkflowNodeExecutionStatus.PAUSED,
    WorkflowNodeExecutionStatus.RETRY,
)


@shared_task(queue="workflow_storage", bind=True, max_retries=3, default_retry_delay=60)
def save_workflow_node_executions_task(
    self,
    executions_data: list[dict[str, Any]],
    tenant_id: str,
    app_id: str,
    triggered_from: str,
    creator_user_id: str,
    creator_user_role: str,
) -> bool:
    """Upsert an owner-scoped cleanup batch atomically, including missing start rows."""
    try:
        executions = [DifyWorkflowNodeExecution.model_validate(data) for data in executions_data]
        if not executions:
            return True
        with session_factory.create_session() as session, session.begin():
            for execution in executions:
                if execution.status in _LIVE_NODE_STATUSES:
                    apply_workflow_stop_to_node(
                        execution,
                        get_stopped_workflow_run(
                            session, tenant_id=tenant_id, workflow_run_id=execution.workflow_execution_id, lock=True
                        ),
                    )
            query = WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel)).where(
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.app_id == app_id,
                WorkflowNodeExecutionModel.triggered_from == triggered_from,
                or_(
                    *(
                        and_(
                            WorkflowNodeExecutionModel.id == execution.id,
                            WorkflowNodeExecutionModel.workflow_id == execution.workflow_id,
                            WorkflowNodeExecutionModel.workflow_run_id == execution.workflow_execution_id,
                        )
                        for execution in executions
                    )
                ),
            )
            # Lock the rows being updated, in id order so overlapping batches wait instead of
            # deadlocking, for the reason given in ``_save_node_execution``.
            query = query.order_by(WorkflowNodeExecutionModel.id).with_for_update(of=WorkflowNodeExecutionModel)
            existing_models = {model.id: model for model in session.scalars(query)}
            for execution in executions:
                existing = existing_models.get(execution.id)
                if existing is None:
                    node_execution = _create_node_execution_from_domain(
                        execution,
                        tenant_id,
                        app_id,
                        WorkflowNodeExecutionTriggeredFrom(triggered_from),
                        creator_user_id,
                        CreatorUserRole(creator_user_role),
                    )
                    lock_new_workflow_upload_file_references(
                        session,
                        tenant_id=tenant_id,
                        current_payloads=(node_execution.inputs,),
                        current_result_payloads=(
                            node_execution.process_data,
                            node_execution.outputs,
                            node_execution.execution_metadata,
                        ),
                    )
                    session.add(node_execution)
                    continue
                inputs, process_data, outputs = existing.inputs, existing.process_data, existing.outputs
                execution_metadata = existing.execution_metadata
                _update_node_execution_from_domain(existing, execution)
                if existing.inputs_truncated:
                    existing.inputs = inputs
                if existing.process_data_truncated:
                    existing.process_data = process_data
                if existing.outputs_truncated:
                    existing.outputs = outputs
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=tenant_id,
                    previous_payloads=(inputs,),
                    current_payloads=(existing.inputs,),
                    previous_result_payloads=(process_data, outputs, execution_metadata),
                    current_result_payloads=(
                        existing.process_data,
                        existing.outputs,
                        existing.execution_metadata,
                    ),
                )
        return True
    except Exception as error:
        logger.exception(
            "Failed to save workflow node execution batch: %s", [data.get("id") for data in executions_data]
        )
        raise self.retry(exc=error, countdown=60 * (2**self.request.retries)) from error


@shared_task(queue="workflow_storage", bind=True, max_retries=3, default_retry_delay=60)
def save_workflow_node_execution_task(
    self,
    execution_data: dict[str, Any],
    tenant_id: str,
    app_id: str,
    triggered_from: str,
    creator_user_id: str,
    creator_user_role: str,
) -> bool:
    """
    Asynchronously save or update a workflow node execution to the database.

    Deliveries for one execution are neither ordered nor serialized: the start and finish
    saves are separate tasks and can run at the same time or in reverse order.

    Postcondition: exactly one row exists for the execution. A delivery that loses the
    insert to a concurrent one is applied as an update in the same run instead of waiting
    for a Celery retry. Updates to an existing row hold its lock, so a row that already
    finished is never moved back to a live status, even by a delivery that overlaps the
    finishing one (see ``_update_node_execution_from_domain``).

    Args:
        execution_data: Serialized WorkflowNodeExecution data
        tenant_id: Tenant ID for multi-tenancy
        app_id: Application ID
        triggered_from: Source of the execution trigger
        creator_user_id: ID of the user who created the execution
        creator_user_role: Role of the user who created the execution

    Returns:
        True if successful. Any other failure is retried with exponential backoff.
    """
    try:
        execution = DifyWorkflowNodeExecution.model_validate(execution_data)
        try:
            _save_node_execution(
                execution,
                tenant_id=tenant_id,
                app_id=app_id,
                triggered_from=triggered_from,
                creator_user_id=creator_user_id,
                creator_user_role=creator_user_role,
            )
        except IntegrityError:
            # Another delivery inserted this execution between the existence check and the
            # insert. Its row is visible to a new transaction, so this pass updates it.
            logger.info(
                "Workflow node execution %s was inserted by a concurrent delivery; applying this one as an update",
                execution.id,
            )
            _save_node_execution(
                execution,
                tenant_id=tenant_id,
                app_id=app_id,
                triggered_from=triggered_from,
                creator_user_id=creator_user_id,
                creator_user_role=creator_user_role,
            )
        return True

    except Exception as e:
        logger.exception("Failed to save workflow node execution %s", execution_data.get("id", "unknown"))
        # Retry the task with exponential backoff
        raise self.retry(exc=e, countdown=60 * (2**self.request.retries)) from e


def _save_node_execution(
    execution: DifyWorkflowNodeExecution,
    *,
    tenant_id: str,
    app_id: str,
    triggered_from: str,
    creator_user_id: str,
    creator_user_role: str,
) -> None:
    """Insert the execution, or update its owner-scoped row, in one transaction.

    Precondition: ``execution`` is validated and the identifiers name its owner chain.
    Postcondition: on return the row is committed. ``IntegrityError`` is raised, with
    nothing written, when a concurrent transaction inserted the same execution after this
    one looked for it; calling again then takes the update branch.
    """
    with session_factory.create_session() as session:
        if execution.status in _LIVE_NODE_STATUSES:
            apply_workflow_stop_to_node(
                execution,
                get_stopped_workflow_run(
                    session, tenant_id=tenant_id, workflow_run_id=execution.workflow_execution_id, lock=True
                ),
            )

        # Lock the row until this transaction commits. The terminal-state guard in
        # ``_update_node_execution_from_domain`` compares against the status read here, so a
        # live delivery that read the row before a finishing delivery committed would
        # otherwise move the finished row back. With the lock, the second delivery waits and
        # then reads the committed status.
        existing_execution = session.scalar(
            select(WorkflowNodeExecutionModel)
            .where(
                WorkflowNodeExecutionModel.id == execution.id,
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.app_id == app_id,
                WorkflowNodeExecutionModel.workflow_id == execution.workflow_id,
            )
            .with_for_update()
        )

        if existing_execution:
            previous_payloads = (existing_execution.inputs,)
            previous_result_payloads = (
                existing_execution.process_data,
                existing_execution.outputs,
                existing_execution.execution_metadata,
            )
            # Update existing node execution
            _update_node_execution_from_domain(existing_execution, execution)
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=tenant_id,
                previous_payloads=previous_payloads,
                current_payloads=(existing_execution.inputs,),
                previous_result_payloads=previous_result_payloads,
                current_result_payloads=(
                    existing_execution.process_data,
                    existing_execution.outputs,
                    existing_execution.execution_metadata,
                ),
            )
            logger.debug("Updated existing workflow node execution: %s", execution.id)
        else:
            # Create new node execution
            node_execution = _create_node_execution_from_domain(
                execution=execution,
                tenant_id=tenant_id,
                app_id=app_id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom(triggered_from),
                creator_user_id=creator_user_id,
                creator_user_role=CreatorUserRole(creator_user_role),
            )
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=tenant_id,
                current_payloads=(node_execution.inputs,),
                current_result_payloads=(
                    node_execution.process_data,
                    node_execution.outputs,
                    node_execution.execution_metadata,
                ),
            )
            session.add(node_execution)
            logger.debug("Created new workflow node execution: %s", execution.id)

        session.commit()


def _create_node_execution_from_domain(
    execution: WorkflowNodeExecution,
    tenant_id: str,
    app_id: str,
    triggered_from: WorkflowNodeExecutionTriggeredFrom,
    creator_user_id: str,
    creator_user_role: CreatorUserRole,
) -> WorkflowNodeExecutionModel:
    """
    Create a WorkflowNodeExecutionModel database model from a WorkflowNodeExecution domain entity.
    """
    node_execution = WorkflowNodeExecutionModel()
    node_execution.id = execution.id
    node_execution.tenant_id = tenant_id
    node_execution.app_id = app_id
    node_execution.workflow_id = execution.workflow_id
    if isinstance(execution, DifyWorkflowNodeExecution):
        node_execution.triggered_from_workflow_id = execution.triggered_from_workflow_id
        node_execution.triggered_from_node_execution_id = execution.triggered_from_node_execution_id
    node_execution.triggered_from = triggered_from
    node_execution.workflow_run_id = execution.workflow_execution_id
    node_execution.index = execution.index
    node_execution.predecessor_node_id = execution.predecessor_node_id
    node_execution.node_id = execution.node_id
    node_execution.node_type = execution.node_type
    node_execution.title = execution.title
    node_execution.node_execution_id = execution.node_execution_id

    # Serialize complex data as JSON
    json_converter = WorkflowRuntimeTypeConverter()
    node_execution.inputs = json.dumps(json_converter.to_json_encodable(execution.inputs)) if execution.inputs else "{}"
    node_execution.process_data = (
        json.dumps(json_converter.to_json_encodable(execution.process_data)) if execution.process_data else "{}"
    )
    node_execution.outputs = (
        json.dumps(json_converter.to_json_encodable(execution.outputs)) if execution.outputs else "{}"
    )
    # Convert metadata enum keys to strings for JSON serialization
    if execution.metadata:
        metadata_for_json = {
            key.value if hasattr(key, "value") else str(key): value for key, value in execution.metadata.items()
        }
        node_execution.execution_metadata = json.dumps(json_converter.to_json_encodable(metadata_for_json))
    else:
        node_execution.execution_metadata = "{}"

    node_execution.status = execution.status
    node_execution.error = execution.error
    node_execution.elapsed_time = execution.elapsed_time
    node_execution.created_by_role = creator_user_role
    node_execution.created_by = creator_user_id
    node_execution.created_at = execution.created_at
    node_execution.finished_at = execution.finished_at

    return node_execution


def _update_node_execution_from_domain(node_execution: WorkflowNodeExecutionModel, execution: WorkflowNodeExecution):
    """
    Update a WorkflowNodeExecutionModel database model from a WorkflowNodeExecution domain entity.

    Invariant: a finished node execution is never moved back to a live status. Deliveries
    are not ordered, so a queued start, pause or retry save can arrive after cleanup or the
    finish save already stored the terminal row. Such a delivery leaves the row unchanged.
    """
    if (
        node_execution.finished_at is not None
        and node_execution.status not in _LIVE_NODE_STATUSES
        and execution.status in _LIVE_NODE_STATUSES
    ):
        return
    if isinstance(execution, DifyWorkflowNodeExecution):
        if execution.triggered_from_workflow_id is not None:
            node_execution.triggered_from_workflow_id = execution.triggered_from_workflow_id
        if execution.triggered_from_node_execution_id is not None:
            node_execution.triggered_from_node_execution_id = execution.triggered_from_node_execution_id

    # Update serialized data
    json_converter = WorkflowRuntimeTypeConverter()
    node_execution.inputs = json.dumps(json_converter.to_json_encodable(execution.inputs)) if execution.inputs else "{}"
    process_data = keep_agent_and_tool_ids(node_execution.process_data_dict, execution.process_data)
    node_execution.process_data = (
        json.dumps(json_converter.to_json_encodable(process_data)) if process_data is not None else "{}"
    )
    node_execution.outputs = (
        json.dumps(json_converter.to_json_encodable(execution.outputs)) if execution.outputs else "{}"
    )
    # Convert metadata enum keys to strings for JSON serialization
    if execution.metadata:
        metadata_for_json = {
            key.value if hasattr(key, "value") else str(key): value for key, value in execution.metadata.items()
        }
        node_execution.execution_metadata = json.dumps(json_converter.to_json_encodable(metadata_for_json))
    else:
        node_execution.execution_metadata = "{}"

    # Update other fields
    node_execution.status = execution.status
    node_execution.error = execution.error
    node_execution.elapsed_time = execution.elapsed_time
    node_execution.finished_at = execution.finished_at
