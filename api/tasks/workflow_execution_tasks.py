"""
Celery tasks for asynchronous workflow execution storage operations.

These tasks provide asynchronous storage capabilities for workflow execution data,
improving performance by offloading storage operations to background workers.
"""

import json
import logging
from typing import Any

from celery import shared_task

from core.db.session_factory import session_factory
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models import WorkflowRun
from models.enums import WorkflowRunTriggeredFrom
from repositories.entities.workflow_execution import WorkflowExecution, serialize_connection_context
from repositories.workflow.execution_write_repository import (
    lock_execution_write,
    stale_execution_write,
    sync_debug_lease_status,
)
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references

logger = logging.getLogger(__name__)


@shared_task(queue="workflow_storage", bind=True, max_retries=3, default_retry_delay=60)
def save_workflow_execution_task(
    self,
    execution_data: dict[str, Any],
    tenant_id: str,
    app_id: str,
    triggered_from: str,
    creator_user_id: str,
    creator_user_role: str,
) -> bool:
    """
    Asynchronously save or update a workflow execution to the database.

    Args:
        execution_data: Serialized WorkflowExecution data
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
            execution = WorkflowExecution.model_validate(execution_data)

            # Check if workflow run already exists
            existing_run = lock_execution_write(
                session,
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=execution.workflow_id,
                execution_id=execution.id_,
            )

            if existing_run:
                previous_payloads = (existing_run.graph, existing_run.inputs)
                previous_outputs = existing_run.outputs
                if existing_run.tenant_id != tenant_id or existing_run.app_id != app_id:
                    raise ValueError("Unauthorized access to workflow run")
                if execution.connection_context is not None and (
                    existing_run.created_by != creator_user_id
                    or existing_run.created_by_role != CreatorUserRole(creator_user_role)
                ):
                    raise ValueError("Connection context does not match the workflow execution identity.")
                if stale_execution_write(existing_run, execution.status):
                    if execution.status == existing_run.status == WorkflowExecutionStatus.STOPPED:
                        existing_run.total_tokens = execution.total_tokens
                        existing_run.total_steps = execution.total_steps
                        existing_run.exceptions_count = execution.exceptions_count
                        session.commit()
                    return True
                # Update existing workflow run
                _update_workflow_run_from_execution(existing_run, execution)
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=tenant_id,
                    previous_payloads=previous_payloads,
                    current_payloads=(existing_run.graph, existing_run.inputs),
                    previous_result_payloads=(previous_outputs,),
                    current_result_payloads=(existing_run.outputs,),
                )
                sync_debug_lease_status(session, existing_run)
                logger.debug("Updated existing workflow run: %s", execution.id_)
            else:
                # Create new workflow run
                workflow_run = _create_workflow_run_from_execution(
                    execution=execution,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    triggered_from=WorkflowRunTriggeredFrom(triggered_from),
                    creator_user_id=creator_user_id,
                    creator_user_role=CreatorUserRole(creator_user_role),
                )
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=tenant_id,
                    current_payloads=(workflow_run.graph, workflow_run.inputs),
                    current_result_payloads=(workflow_run.outputs,),
                )
                session.add(workflow_run)
                logger.debug("Created new workflow run: %s", execution.id_)

            session.commit()
            return True

    except Exception as e:
        logger.exception("Failed to save workflow execution %s", execution_data.get("id_", "unknown"))
        # Retry the task with exponential backoff
        raise self.retry(exc=e, countdown=60 * (2**self.request.retries)) from e


def _create_workflow_run_from_execution(
    execution: WorkflowExecution,
    tenant_id: str,
    app_id: str,
    triggered_from: WorkflowRunTriggeredFrom,
    creator_user_id: str,
    creator_user_role: CreatorUserRole,
) -> WorkflowRun:
    """
    Create a WorkflowRun database model from a WorkflowExecution domain entity.
    """
    workflow_run = WorkflowRun()
    workflow_run.id = execution.id_
    workflow_run.tenant_id = tenant_id
    workflow_run.app_id = app_id
    workflow_run.workflow_id = execution.workflow_id
    workflow_run.connection_context = serialize_connection_context(
        execution.connection_context,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=execution.workflow_id,
        end_user_id=creator_user_id if creator_user_role == CreatorUserRole.END_USER else None,
        account_id=creator_user_id if creator_user_role == CreatorUserRole.ACCOUNT else None,
    )
    from models.workflow import WorkflowType as ModelWorkflowType

    workflow_run.type = ModelWorkflowType(execution.workflow_type.value)
    workflow_run.triggered_from = triggered_from
    workflow_run.version = execution.workflow_version
    json_converter = WorkflowRuntimeTypeConverter()
    workflow_run.graph = json.dumps(json_converter.to_json_encodable(execution.graph), ensure_ascii=False)
    workflow_run.inputs = json.dumps(json_converter.to_json_encodable(execution.inputs), ensure_ascii=False)
    workflow_run.status = execution.status
    workflow_run.outputs = (
        json.dumps(json_converter.to_json_encodable(execution.outputs), ensure_ascii=False)
        if execution.outputs
        else "{}"
    )
    workflow_run.error = execution.error_message
    workflow_run.elapsed_time = execution.elapsed_time
    workflow_run.total_tokens = execution.total_tokens
    workflow_run.total_steps = execution.total_steps
    workflow_run.exceptions_count = execution.exceptions_count
    workflow_run.created_by_role = creator_user_role
    workflow_run.created_by = creator_user_id
    workflow_run.created_at = execution.started_at
    workflow_run.finished_at = execution.finished_at

    return workflow_run


def _update_workflow_run_from_execution(workflow_run: WorkflowRun, execution: WorkflowExecution):
    """
    Update a WorkflowRun database model from a WorkflowExecution domain entity.
    """
    if workflow_run.stop_requested_at is not None and workflow_run.status == WorkflowExecutionStatus.STOPPED:
        return
    if execution.connection_context is not None and execution.workflow_id != workflow_run.workflow_id:
        raise ValueError("Connection context does not match the workflow execution identity.")
    context = serialize_connection_context(
        execution.connection_context,
        tenant_id=workflow_run.tenant_id,
        app_id=workflow_run.app_id,
        workflow_id=workflow_run.workflow_id,
        end_user_id=workflow_run.created_by if workflow_run.created_by_role == CreatorUserRole.END_USER else None,
        account_id=workflow_run.created_by if workflow_run.created_by_role == CreatorUserRole.ACCOUNT else None,
    )
    if context is not None:
        if workflow_run.connection_context is not None and context != workflow_run.connection_context:
            raise ValueError("Workflow execution connection choices are immutable.")
        workflow_run.connection_context = context
    json_converter = WorkflowRuntimeTypeConverter()
    workflow_run.status = execution.status
    workflow_run.outputs = (
        json.dumps(json_converter.to_json_encodable(execution.outputs)) if execution.outputs else "{}"
    )
    workflow_run.error = execution.error_message
    workflow_run.elapsed_time = execution.elapsed_time
    workflow_run.total_tokens = execution.total_tokens
    workflow_run.total_steps = execution.total_steps
    workflow_run.exceptions_count = execution.exceptions_count
    workflow_run.finished_at = execution.finished_at
