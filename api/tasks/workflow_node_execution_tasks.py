"""
Celery tasks for asynchronous workflow node execution storage operations.

These tasks provide asynchronous storage capabilities for workflow node execution data,
improving performance by offloading storage operations to background workers.
"""

import json
import logging
from datetime import timedelta
from typing import Any

from celery import shared_task
from sqlalchemy import and_, or_, select

from core.db.session_factory import session_factory
from core.workflow.node_execution import WorkflowNodeExecution as DifyWorkflowNodeExecution
from core.workflow.node_execution_process_data import keep_agent_and_tool_ids
from domain.workflow.retry_history import RETRY_HISTORY_PROCESS_DATA_KEY
from enums.creator import CreatorUserRole
from graphon.entities.workflow_node_execution import (
    WorkflowNodeExecution,
)
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from libs.datetime_utils import ensure_naive_utc
from models import WorkflowNodeExecutionModel
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from repositories.workflow_run_control import apply_workflow_stop_to_node, get_stopped_workflow_run

logger = logging.getLogger(__name__)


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
                if execution.status in (
                    WorkflowNodeExecutionStatus.RUNNING,
                    WorkflowNodeExecutionStatus.PAUSED,
                    WorkflowNodeExecutionStatus.RETRY,
                ):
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
            existing_models = {
                model.id: model
                for model in session.scalars(query.order_by(WorkflowNodeExecutionModel.id).with_for_update())
            }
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

    Args:
        execution_data: Serialized WorkflowNodeExecution data
        tenant_id: Tenant ID for multi-tenancy
        app_id: Application ID
        triggered_from: Source of the execution trigger
        creator_user_id: ID of the user who created the execution
        creator_user_role: Role of the user who created the execution

    Returns:
        True if successful, False otherwise
    """
    try:
        with session_factory.create_session() as session:
            # Deserialize execution data
            execution = DifyWorkflowNodeExecution.model_validate(execution_data)

            if execution.status in (
                WorkflowNodeExecutionStatus.RUNNING,
                WorkflowNodeExecutionStatus.PAUSED,
                WorkflowNodeExecutionStatus.RETRY,
            ):
                apply_workflow_stop_to_node(
                    execution,
                    get_stopped_workflow_run(
                        session, tenant_id=tenant_id, workflow_run_id=execution.workflow_execution_id, lock=True
                    ),
                )

            # Check if node execution already exists
            existing_execution = session.scalar(
                WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
                .where(WorkflowNodeExecutionModel.id == execution.id)
                .with_for_update()
            )

            if existing_execution:
                if (
                    existing_execution.tenant_id != tenant_id
                    or existing_execution.app_id != app_id
                    or existing_execution.workflow_id != execution.workflow_id
                    or existing_execution.workflow_run_id != execution.workflow_execution_id
                ):
                    raise ValueError("Unauthorized access to workflow node execution")
                if not _advances_execution(existing_execution, execution):
                    return True
                previous_payloads = (existing_execution.inputs,)
                previous_result_payloads = (
                    existing_execution.process_data,
                    existing_execution.outputs,
                    existing_execution.execution_metadata,
                )
                # Update existing node execution
                existing_execution.created_at = execution.created_at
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
            return True

    except Exception as e:
        logger.exception("Failed to save workflow node execution %s", execution_data.get("id", "unknown"))
        # Retry the task with exponential backoff
        raise self.retry(exc=e, countdown=60 * (2**self.request.retries)) from e


def _advances_execution(stored: WorkflowNodeExecutionModel, incoming: WorkflowNodeExecution) -> bool:
    """Apply lifecycle progress once, even when the broker reorders snapshots.

    Paused nodes retain their ID on resume, with a new attempt version. Completed
    attempts cannot be restarted by delayed messages. Data corrections and
    offloading are owned by the synchronous `save_execution_data` operation.
    The version is the engine's lossless start time stored in JSON metadata;
    database DATETIME columns can round or truncate fractional seconds.
    """
    pending = WorkflowNodeExecutionStatus.PENDING
    running = WorkflowNodeExecutionStatus.RUNNING
    retrying = WorkflowNodeExecutionStatus.RETRY
    paused = WorkflowNodeExecutionStatus.PAUSED
    if stored.status not in (pending, running, retrying, paused):
        return False
    incoming_start = ensure_naive_utc(incoming.created_at)
    incoming_version = incoming_start.isoformat(timespec="microseconds")
    stored_version = stored.execution_attempt_version
    if stored_version is not None and incoming_version != stored_version:
        # Resume can arrive before its preceding pause snapshot.
        return incoming_version > stored_version
    if stored_version is None:
        # Legacy rows have no lossless version. Within their one-second precision
        # window, only state progression is safe; do not mistake rounding for resume.
        stored_start = ensure_naive_utc(stored.created_at)
        if incoming_start <= stored_start - timedelta(seconds=1):
            return False
        if incoming_start >= stored_start + timedelta(seconds=1):
            return True
    if stored.status == pending:
        return incoming.status != pending
    if stored.status == running:
        return incoming.status not in (pending, running)
    if stored.status != retrying or incoming.status in (pending, running):
        return False
    if incoming.status != retrying:
        return True
    # An offloaded retry history is only a preview. Its synchronous writer owns
    # subsequent retry data; queued snapshots must not replace that preview.
    if stored.process_data_truncated:
        return False
    stored_history = (stored.process_data_dict or {}).get(RETRY_HISTORY_PROCESS_DATA_KEY, [])
    incoming_history = (incoming.process_data or {}).get(RETRY_HISTORY_PROCESS_DATA_KEY, [])
    return len(incoming_history) > len(stored_history)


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
    node_execution.set_execution_attempt(execution.created_at)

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
    Update mutable execution state, preserving each offloaded field on the preloaded row.
    """
    # Cleanup can insert the terminal row before its queued start is delivered.
    if (
        node_execution.status == WorkflowNodeExecutionStatus.FAILED
        and node_execution.finished_at is not None
        and execution.status
        in (
            WorkflowNodeExecutionStatus.RUNNING,
            WorkflowNodeExecutionStatus.PAUSED,
            WorkflowNodeExecutionStatus.RETRY,
        )
    ):
        return
    if isinstance(execution, DifyWorkflowNodeExecution):
        if execution.triggered_from_workflow_id is not None:
            node_execution.triggered_from_workflow_id = execution.triggered_from_workflow_id
        if execution.triggered_from_node_execution_id is not None:
            node_execution.triggered_from_node_execution_id = execution.triggered_from_node_execution_id

    # Update serialized data
    json_converter = WorkflowRuntimeTypeConverter()
    if not node_execution.inputs_truncated:
        node_execution.inputs = (
            json.dumps(json_converter.to_json_encodable(execution.inputs)) if execution.inputs else "{}"
        )
    if not node_execution.process_data_truncated:
        process_data = keep_agent_and_tool_ids(node_execution.process_data_dict, execution.process_data)
        node_execution.process_data = (
            json.dumps(json_converter.to_json_encodable(process_data)) if process_data is not None else "{}"
        )
    if not node_execution.outputs_truncated:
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
    node_execution.set_execution_attempt(execution.created_at)

    # Update other fields
    node_execution.status = execution.status
    node_execution.error = execution.error
    node_execution.elapsed_time = execution.elapsed_time
    node_execution.finished_at = execution.finished_at
