"""
Celery-based implementation of the WorkflowNodeExecutionWriter.

This implementation uses Celery tasks for asynchronous storage operations,
providing improved performance by offloading database operations to background workers.
"""

import logging
from collections.abc import Sequence
from operator import attrgetter
from typing import Any, override

from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from enums.creator import CreatorUserRole
from graphon.entities import WorkflowNodeExecution
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models import Account, EndUser
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.workflow.node_execution_writer import (
    SQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.workflow.offload import WorkflowOffloadUploader
from services.workflow.persistence import OrderConfig, WorkflowNodeExecutionWriter
from tasks.workflow_node_execution_tasks import (
    save_workflow_node_execution_task,
    save_workflow_node_executions_task,
)

logger = logging.getLogger(__name__)


class CeleryWorkflowNodeExecutionRepository(WorkflowNodeExecutionWriter):
    """
    Celery-based implementation of the WorkflowNodeExecutionWriter interface.

    This implementation provides asynchronous storage capabilities by using Celery tasks
    to handle database operations in background workers. This improves performance by
    reducing the blocking time for workflow node execution storage operations.

    Key features:
    - Asynchronous save operations using Celery tasks
    - In-memory cache for immediate reads with database backfill across Celery tasks
    - Support for multi-tenancy through tenant/app filtering
    - Automatic retry and error handling through Celery
    """

    _session_factory: sessionmaker
    _tenant_id: str
    _app_id: str | None
    _triggered_from: WorkflowNodeExecutionTriggeredFrom | None
    _creator_user_id: str
    _creator_user_role: CreatorUserRole
    _execution_cache: dict[str, WorkflowNodeExecution]
    _workflow_execution_mapping: dict[str, list[str]]
    _database_loaded_workflow_executions: set[str]
    _sql_repository: SQLAlchemyWorkflowNodeExecutionRepository

    def __init__(
        self,
        session_factory: sessionmaker | Engine,
        tenant_id: str,
        user: Account | EndUser,
        app_id: str | None,
        triggered_from: WorkflowNodeExecutionTriggeredFrom | None,
        *,
        upload_file: WorkflowOffloadUploader,
    ):
        """
        Initialize the repository with Celery task configuration and context information.

        Args:
            session_factory: SQLAlchemy sessionmaker or engine for fallback operations
            tenant_id: Tenant that owns the workflow node execution
            user: Account or EndUser used for creator attribution
            app_id: App ID for filtering by application (can be None)
            triggered_from: Source of the execution trigger (SINGLE_STEP or WORKFLOW_RUN)
        """
        # Store session factory for fallback operations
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
        self._user = user
        self._upload_file = upload_file

        # Determine user role based on user type
        self._creator_user_role = CreatorUserRole.ACCOUNT if isinstance(user, Account) else CreatorUserRole.END_USER

        # In-memory cache for workflow node executions
        self._execution_cache = {}

        # Cache for mapping workflow_execution_ids to execution IDs for efficient retrieval
        self._workflow_execution_mapping = {}
        self._database_loaded_workflow_executions = set()
        self._sql_repository = SQLAlchemyWorkflowNodeExecutionRepository(
            session_factory=self._session_factory,
            tenant_id=tenant_id,
            user=user,
            app_id=app_id,
            triggered_from=triggered_from,
            upload_file=upload_file,
        )

        logger.info(
            "Initialized CeleryWorkflowNodeExecutionRepository for tenant %s, app %s, triggered_from %s",
            self._tenant_id,
            self._app_id,
            self._triggered_from,
        )

    @override
    def for_workflow_tool(self, app_id: str) -> "CeleryWorkflowNodeExecutionRepository":
        return CeleryWorkflowNodeExecutionRepository(
            session_factory=self._session_factory,
            tenant_id=self._tenant_id,
            user=self._user,
            app_id=app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            upload_file=self._upload_file,
        )

    @override
    def save(self, execution: WorkflowNodeExecution):
        """
        Save or update a WorkflowNodeExecution instance to cache and asynchronously to database.

        This method stores the execution in cache immediately for fast reads and queues
        the save operation as a Celery task without tracking the task status.

        Args:
            execution: The WorkflowNodeExecution instance to save or update
        """
        try:
            # Serialize execution for Celery task
            execution_data = self._serialize_execution(execution)

            # Queue the save operation as a Celery task (fire and forget)
            save_workflow_node_execution_task.delay(
                execution_data=execution_data,
                tenant_id=self._tenant_id,
                app_id=self._app_id or "",
                triggered_from=self._triggered_from.value if self._triggered_from else "",
                creator_user_id=self._creator_user_id,
                creator_user_role=self._creator_user_role.value,
            )

            # Expose only accepted writes through the immediate-read cache.
            self._execution_cache[execution.id] = execution
            if execution.workflow_execution_id:
                execution_ids = self._workflow_execution_mapping.setdefault(execution.workflow_execution_id, [])
                if execution.id not in execution_ids:
                    execution_ids.append(execution.id)

            logger.debug("Cached and queued async save for workflow node execution: %s", execution.id)

        except Exception:
            logger.exception("Failed to cache or queue save operation for node execution %s", execution.id)
            # In case of Celery failure, we could implement a fallback to synchronous save
            # For now, we'll re-raise the exception
            raise

    @override
    def save_many(self, executions: Sequence[WorkflowNodeExecution]) -> None:
        """Cache exact records and queue one storage task for the whole batch."""
        if not executions:
            return
        for execution in executions:
            self._execution_cache[execution.id] = execution
            if execution.workflow_execution_id:
                execution_ids = self._workflow_execution_mapping.setdefault(execution.workflow_execution_id, [])
                if execution.id not in execution_ids:
                    execution_ids.append(execution.id)
        save_workflow_node_executions_task.delay(
            executions_data=[self._serialize_execution(execution) for execution in executions],
            tenant_id=self._tenant_id,
            app_id=self._app_id or "",
            triggered_from=self._triggered_from.value if self._triggered_from else "",
            creator_user_id=self._creator_user_id,
            creator_user_role=self._creator_user_role.value,
        )

    @staticmethod
    def _serialize_execution(execution: WorkflowNodeExecution) -> dict[str, Any]:
        """Project runtime values before model serialization erases their segment types."""
        converter = WorkflowRuntimeTypeConverter()
        return {
            **execution.model_dump(exclude={"inputs", "process_data", "outputs"}),
            "inputs": converter.to_json_encodable(execution.inputs),
            "process_data": converter.to_json_encodable(execution.process_data),
            "outputs": converter.to_json_encodable(execution.outputs),
        }

    @override
    def save_with_execution_data(self, execution: WorkflowNodeExecution) -> None:
        """Persist the complete payload, including any required offloads."""
        self.save_execution_data(execution)

    @override
    def save_synchronously(self, execution: WorkflowNodeExecution) -> None:
        """Create the Agent v2 caller row before runtime participant allocation."""

        self._sql_repository.save_synchronously(execution)
        self._execution_cache[execution.id] = execution
        if execution.workflow_execution_id:
            execution_ids = self._workflow_execution_mapping.setdefault(execution.workflow_execution_id, [])
            if execution.id not in execution_ids:
                execution_ids.append(execution.id)

    @override
    def save_execution_data(self, execution: WorkflowNodeExecution) -> None:
        """Persist offloaded execution data using the same database owner as queued writes."""
        # Publish the lifecycle state before offloading. The worker ignores
        # repeated or earlier lifecycle snapshots, so delayed delivery cannot
        # restore the full payload after it has been truncated here.
        self._sql_repository.save_synchronously(execution)
        self._sql_repository.save_execution_data(execution)
        self._execution_cache[execution.id] = execution

    @override
    def get_by_workflow_execution(
        self,
        workflow_execution_id: str,
        order_config: OrderConfig | None = None,
        *,
        include_paused: bool = False,
    ) -> Sequence[WorkflowNodeExecution]:
        """
        Retrieve workflow node executions from cache after loading persisted history once.

        Args:
            workflow_execution_id: The workflow execution identifier
            order_config: Optional configuration for ordering results

        Returns:
            A sequence of WorkflowNodeExecution instances
        """
        try:
            if include_paused:
                return self._sql_repository.get_by_workflow_execution(
                    workflow_execution_id,
                    order_config,
                    include_paused=True,
                )
            if workflow_execution_id not in self._database_loaded_workflow_executions:
                try:
                    persisted_executions = self._sql_repository.get_by_workflow_execution(
                        workflow_execution_id,
                        order_config,
                    )
                except Exception:
                    logger.exception(
                        "Failed to load persisted workflow node executions for execution %s",
                        workflow_execution_id,
                    )
                else:
                    execution_ids = self._workflow_execution_mapping.setdefault(workflow_execution_id, [])
                    for execution in persisted_executions:
                        self._execution_cache.setdefault(execution.id, execution)
                        if execution.id not in execution_ids:
                            execution_ids.append(execution.id)
                    self._database_loaded_workflow_executions.add(workflow_execution_id)

            # Get execution IDs for this workflow execution from cache
            execution_ids = self._workflow_execution_mapping.get(workflow_execution_id, [])

            # Retrieve executions from cache
            result = []
            for execution_id in execution_ids:
                if execution_id in self._execution_cache:
                    execution = self._execution_cache[execution_id]
                    if execution.status != WorkflowNodeExecutionStatus.PAUSED:
                        result.append(execution)

            # Apply ordering if specified
            if order_config and result:
                # Sort based on the order configuration
                reverse = order_config.order_direction == "desc"

                # Sort by multiple fields if specified
                for field_name in reversed(order_config.order_by):
                    if field_name in WorkflowNodeExecution.model_fields:
                        result.sort(key=attrgetter(field_name), reverse=reverse)

            logger.debug(
                "Retrieved %d workflow node executions for execution %s from cache",
                len(result),
                workflow_execution_id,
            )
            return result

        except Exception:
            logger.exception(
                "Failed to get workflow node executions for execution %s from cache",
                workflow_execution_id,
            )
            return []
