"""
SQLAlchemy implementation of the WorkflowExecutionRepository.
"""

import json
import logging
from collections.abc import Callable
from typing import TypeVar, override

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from context.connection_execution import ConnectionExecutionContext
from enums.creator import CreatorUserRole
from graphon.entities import WorkflowExecution
from graphon.enums import WorkflowExecutionStatus, WorkflowType
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models import (
    Account,
    EndUser,
    WorkflowRun,
)
from models.enums import WorkflowRunTriggeredFrom
from repositories.entities.workflow_execution import WorkflowExecution as TimedWorkflowExecution
from repositories.entities.workflow_execution import serialize_connection_context
from repositories.workflow.execution_write_repository import (
    lock_execution_write,
    stale_execution_write,
    sync_debug_lease_status,
)
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.workflow.persistence import WorkflowExecutionRepository

logger = logging.getLogger(__name__)
_SaveResult = TypeVar("_SaveResult")


class SQLAlchemyWorkflowExecutionRepository(WorkflowExecutionRepository):
    """
    SQLAlchemy implementation of the WorkflowExecutionRepository interface.

    This implementation supports multi-tenancy by filtering operations based on tenant_id.
    Each method creates its own session, handles the transaction, and commits changes
    to the database. This prevents long-running connections in the workflow core.

    This implementation also includes an in-memory cache for workflow executions to improve
    performance by reducing database queries.
    """

    def __init__(
        self,
        session_factory: sessionmaker | Engine,
        tenant_id: str,
        user: Account | EndUser,
        app_id: str | None,
        triggered_from: WorkflowRunTriggeredFrom | None,
    ):
        """
        Initialize the repository with a SQLAlchemy sessionmaker or engine and context information.

        Args:
            session_factory: SQLAlchemy sessionmaker or engine for creating sessions
            tenant_id: Tenant that owns the workflow execution
            user: Account or EndUser used for creator attribution
            app_id: App ID for filtering by application (can be None)
            triggered_from: Source of the execution trigger (DEBUGGING or APP_RUN)
        """
        # If an engine is provided, create a sessionmaker from it
        match session_factory:
            case Engine():
                self._session_factory = sessionmaker(bind=session_factory, expire_on_commit=False)
            case sessionmaker():
                self._session_factory = session_factory
            case _:
                raise ValueError(
                    f"Invalid session_factory type {type(session_factory).__name__}; expected sessionmaker or Engine"
                )

        if not tenant_id:
            raise ValueError("tenant_id is required")
        self._tenant_id = tenant_id

        # Store app context
        self._app_id = app_id

        # Extract user context
        self._triggered_from = triggered_from
        self._creator_user_id = user.id

        # Determine user role based on user type
        self._creator_user_role = CreatorUserRole.ACCOUNT if isinstance(user, Account) else CreatorUserRole.END_USER

        # Initialize in-memory cache for workflow executions
        # Key: execution_id, Value: WorkflowRun (DB model)
        self._execution_cache: dict[str, WorkflowRun] = {}

    def _to_domain_model(self, db_model: WorkflowRun) -> TimedWorkflowExecution:
        """
        Convert a database model to a domain model.

        Args:
            db_model: The database model to convert

        Returns:
            The domain model
        """
        # Parse JSON fields
        inputs = db_model.inputs_dict
        outputs = db_model.outputs_dict
        graph = db_model.graph_dict

        # Convert status to domain enum
        status = WorkflowExecutionStatus(db_model.status)

        return TimedWorkflowExecution(
            id_=db_model.id,
            workflow_id=db_model.workflow_id,
            workflow_type=WorkflowType(db_model.type),
            workflow_version=db_model.version,
            graph=graph,
            inputs=inputs,
            outputs=outputs,
            status=status,
            error_message=db_model.error or "",
            total_tokens=db_model.total_tokens,
            total_steps=db_model.total_steps,
            exceptions_count=db_model.exceptions_count,
            started_at=db_model.created_at,
            finished_at=db_model.finished_at,
            accumulated_elapsed_time=db_model.elapsed_time,
            connection_context=(
                ConnectionExecutionContext.model_validate_json(db_model.connection_context)
                if db_model.connection_context is not None
                else None
            ),
        )

    def _to_db_model(self, domain_model: WorkflowExecution) -> WorkflowRun:
        """
        Convert a domain model to a database model.

        Args:
            domain_model: The domain model to convert

        Returns:
            The database model
        """
        # Use values from constructor if provided
        if not self._triggered_from:
            raise ValueError("triggered_from is required in repository constructor")
        if not self._creator_user_id:
            raise ValueError("created_by is required in repository constructor")
        if not self._creator_user_role:
            raise ValueError("created_by_role is required in repository constructor")

        db_model = WorkflowRun()
        db_model.id = domain_model.id_
        db_model.tenant_id = self._tenant_id
        if self._app_id is not None:
            db_model.app_id = self._app_id
        db_model.workflow_id = domain_model.workflow_id
        if isinstance(domain_model, TimedWorkflowExecution) and domain_model.connection_context is not None:
            db_model.connection_context = serialize_connection_context(
                domain_model.connection_context,
                tenant_id=self._tenant_id,
                app_id=self._app_id,
                workflow_id=domain_model.workflow_id,
                end_user_id=self._creator_user_id if self._creator_user_role == CreatorUserRole.END_USER else None,
                account_id=self._creator_user_id if self._creator_user_role == CreatorUserRole.ACCOUNT else None,
            )
        db_model.triggered_from = self._triggered_from

        # No sequence number generation needed anymore

        from models.workflow import WorkflowType as ModelWorkflowType

        db_model.type = ModelWorkflowType(domain_model.workflow_type.value)
        db_model.version = domain_model.workflow_version
        db_model.graph = json.dumps(domain_model.graph) if domain_model.graph else None
        db_model.inputs = json.dumps(domain_model.inputs) if domain_model.inputs else None
        db_model.outputs = (
            json.dumps(WorkflowRuntimeTypeConverter().to_json_encodable(domain_model.outputs))
            if domain_model.outputs
            else None
        )
        db_model.status = domain_model.status
        db_model.error = domain_model.error_message or None
        db_model.total_tokens = domain_model.total_tokens
        db_model.total_steps = domain_model.total_steps
        db_model.exceptions_count = domain_model.exceptions_count
        db_model.created_by_role = self._creator_user_role
        db_model.created_by = self._creator_user_id
        db_model.created_at = domain_model.started_at
        db_model.finished_at = domain_model.finished_at

        if domain_model.finished_at or (
            isinstance(domain_model, TimedWorkflowExecution) and domain_model.accumulated_elapsed_time is not None
        ):
            db_model.elapsed_time = domain_model.elapsed_time
        else:
            db_model.elapsed_time = 0

        return db_model

    @override
    def save(self, execution: WorkflowExecution):
        """
        Save or update a WorkflowExecution domain entity to the database.

        This method serves as a domain-to-database adapter that:
        1. Converts the domain entity to its database representation
        2. Persists the database model using SQLAlchemy's merge operation
        3. Maintains proper multi-tenancy by including tenant context during conversion
        4. Updates the in-memory cache for faster subsequent lookups

        The method handles both creating new records and updating existing ones through
        SQLAlchemy's merge operation.

        Args:
            execution: The WorkflowExecution domain entity to persist
        """
        self._save(execution)

    def save_with_model_callback(
        self,
        execution: WorkflowExecution,
        callback: Callable[[Session, WorkflowRun], _SaveResult],
    ) -> _SaveResult:
        """Persist and invoke a thin hook on the exact model being committed."""
        result = self._save(execution, callback)
        if result is None:
            raise AssertionError("workflow execution save callback did not return a result")
        return result

    def _save(
        self,
        execution: WorkflowExecution,
        callback: Callable[[Session, WorkflowRun], _SaveResult] | None = None,
    ) -> _SaveResult | None:
        # Convert domain model to database model using tenant context and other attributes
        db_model = self._to_db_model(execution)

        # Create a new database session
        with self._session_factory() as session:
            existing_model = lock_execution_write(
                session,
                tenant_id=db_model.tenant_id,
                app_id=db_model.app_id,
                workflow_id=db_model.workflow_id,
                execution_id=db_model.id,
            )
            if existing_model:
                if existing_model.tenant_id != self._tenant_id or (
                    self._app_id is not None and existing_model.app_id != self._app_id
                ):
                    raise ValueError("Unauthorized access to workflow run")
                # A delayed persistence task must not resurrect a durably stopped run.
                if stale_execution_write(existing_model, db_model.status):
                    if db_model.status == existing_model.status == WorkflowExecutionStatus.STOPPED:
                        existing_model.total_tokens = db_model.total_tokens
                        existing_model.total_steps = db_model.total_steps
                        existing_model.exceptions_count = db_model.exceptions_count
                    result = callback(session, existing_model) if callback is not None else None
                    session.commit()
                    self._execution_cache[existing_model.id] = existing_model
                    return result
                if db_model.connection_context is not None:
                    if (
                        existing_model.workflow_id != db_model.workflow_id
                        or existing_model.created_by_role != db_model.created_by_role
                        or existing_model.created_by != db_model.created_by
                    ):
                        raise ValueError("Connection context does not match the workflow execution identity.")
                    # Runs predating the column can initialize it from their validated
                    # execution snapshot. The row lock serializes that first write.
                    if (
                        existing_model.connection_context is not None
                        and existing_model.connection_context != db_model.connection_context
                    ):
                        raise ValueError("Workflow execution connection choices are immutable.")
                else:
                    db_model.connection_context = existing_model.connection_context
                # Preserve the original start time for pause/resume flows.
                db_model.created_at = existing_model.created_at
                # The control repository owns these fields. Dataclass defaults must not clear them on merge.
                db_model.task_id = existing_model.task_id
                db_model.stop_requested_at = existing_model.stop_requested_at

            lock_new_workflow_upload_file_references(
                session,
                tenant_id=self._tenant_id,
                previous_payloads=(
                    existing_model.graph if existing_model is not None else None,
                    existing_model.inputs if existing_model is not None else None,
                ),
                current_payloads=(db_model.graph, db_model.inputs),
                previous_result_payloads=(existing_model.outputs if existing_model is not None else None,),
                current_result_payloads=(db_model.outputs,),
            )

            # SQLAlchemy merge intelligently handles both insert and update operations
            # based on the presence of the primary key
            persisted_model = session.merge(db_model)
            sync_debug_lease_status(session, persisted_model)
            result = callback(session, persisted_model) if callback is not None else None
            session.commit()

            # Update the in-memory cache for faster subsequent lookups
            self._execution_cache[persisted_model.id] = persisted_model
            return result

    @override
    def save_synchronously(self, execution: WorkflowExecution) -> None:
        self.save(execution)
