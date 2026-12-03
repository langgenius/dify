"""
Service-layer repository protocol for WorkflowNodeExecutionModel operations.

This module provides a protocol interface for service-layer operations on WorkflowNodeExecutionModel
that abstracts database queries currently done directly in service classes. This repository is
specifically designed for service-layer needs and is separate from the core domain repository.

The service repository handles operations that require access to database-specific fields like
tenant_id, app_id, triggered_from, etc., which are not part of the core domain model.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy.orm import Session

from graphon.enums import WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionOffload


class WorkflowNodeExecutionSnapshotRow(Protocol):
    id: str
    node_execution_id: str | None
    node_id: str
    node_type: str
    title: str
    index: int
    status: WorkflowNodeExecutionStatus
    elapsed_time: float | None
    created_at: datetime
    finished_at: datetime | None
    execution_metadata: str | None


@dataclass(frozen=True)
class WorkflowNodeExecutionPayloads:
    """Full node payloads; ``None`` means the execution has no value for that field."""

    inputs: Mapping[str, Any] | None
    process_data: Mapping[str, Any] | None
    outputs: Mapping[str, Any] | None


@dataclass(frozen=True)
class WorkflowNodeExecutionSnapshot:
    """
    Minimal snapshot of workflow node execution for stream recovery.

    Only includes fields required by snapshot events.
    """

    execution_id: str  # Unique execution identifier (node_execution_id or row id).
    node_id: str  # Workflow graph node id.
    node_type: str  # Workflow graph node type (e.g. "human-input").
    title: str  # Human-friendly node title.
    index: int  # Execution order index within the workflow run.
    status: str  # Execution status (running/succeeded/failed/paused).
    elapsed_time: float  # Execution elapsed time in seconds.
    created_at: datetime  # Execution created timestamp.
    finished_at: datetime | None  # Execution finished timestamp.
    iteration_id: str | None = None  # Iteration id from execution metadata, if any.
    loop_id: str | None = None  # Loop id from execution metadata, if any.

    @classmethod
    def from_execution(
        cls, row: WorkflowNodeExecutionSnapshotRow | WorkflowNodeExecutionModel
    ) -> WorkflowNodeExecutionSnapshot:
        metadata: dict[str, object] = {}
        if row.execution_metadata:
            try:
                parsed_metadata = json.loads(row.execution_metadata)
                if isinstance(parsed_metadata, dict):
                    metadata = parsed_metadata
            except json.JSONDecodeError:
                metadata = {}
        iteration_id = metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_ID.value)
        loop_id = metadata.get(WorkflowNodeExecutionMetadataKey.LOOP_ID.value)
        elapsed_time = row.elapsed_time
        if elapsed_time is None:
            elapsed_time = (row.finished_at - row.created_at).total_seconds() if row.finished_at else 0.0
        return cls(
            execution_id=row.node_execution_id or row.id,
            node_id=row.node_id,
            node_type=row.node_type,
            title=row.title,
            index=row.index,
            status=row.status,
            elapsed_time=float(elapsed_time),
            created_at=row.created_at,
            finished_at=row.finished_at,
            iteration_id=str(iteration_id) if iteration_id else None,
            loop_id=str(loop_id) if loop_id else None,
        )


class DifyAPIWorkflowNodeExecutionRepository(Protocol):
    """
    Protocol for service-layer operations on WorkflowNodeExecutionModel.

    This repository provides database access patterns specifically needed by service classes,
    handling queries that involve database-specific fields and multi-tenancy concerns.

    Key responsibilities:
    - Manages database operations for workflow node executions
    - Handles multi-tenant data isolation
    - Provides batch processing capabilities
    - Supports execution lifecycle management

    Implementation notes:
    - Returns database models directly (WorkflowNodeExecutionModel)
    - Handles tenant/app filtering automatically
    - Provides service-specific query patterns
    - Focuses on database operations without domain logic
    - Supports cleanup and maintenance operations
    """

    def load_full_process_data(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        """Return full Process Data, loading offloaded content when necessary."""
        ...

    def get_node_last_execution(
        self,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        node_id: str,
        *,
        match_current_external_binding: bool = False,
    ) -> WorkflowNodeExecutionModel | None:
        """
        Get the most recent execution for a specific node.

        This method finds the latest execution of a specific node within a workflow,
        ordered by creation time. Used primarily for debugging and inspection purposes.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            workflow_id: The workflow identifier
            node_id: The node identifier
            match_current_external_binding: When true, select only executions
                belonging to this node's current persisted draft External binding.

        Returns:
            The most recent WorkflowNodeExecutionModel for the node, or None if not found
        """
        ...

    def get_executions_by_workflow_run(
        self,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Get visible node executions for a specific workflow run.

        This method retrieves visible node executions that belong to a specific workflow run,
        ordered by index in descending order for proper trace visualization.
        Internal Workflow Tool executions are excluded even when the source is the same app and workflow.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            workflow_run_id: The workflow run identifier

        Returns:
            A sequence of WorkflowNodeExecutionModel instances ordered by index (desc)
        """
        ...

    def get_execution_snapshots_by_workflow_run(
        self,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        triggered_from: str,
        workflow_run_id: str,
    ) -> Sequence[WorkflowNodeExecutionSnapshot]:
        """
        Get minimal snapshots for node executions in a workflow run.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            workflow_id: The workflow identifier
            triggered_from: The workflow trigger source
            workflow_run_id: The workflow run identifier

        Returns:
            A sequence of WorkflowNodeExecutionSnapshot ordered by creation time
        """
        ...

    def load_full_inputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        """Return complete inputs, resolving offloaded files within the admitted execution's tenant."""
        ...

    def load_full_outputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        """Return complete outputs, resolving offloaded files within the admitted execution's tenant."""
        ...

    def load_full_payloads(
        self, executions: Sequence[WorkflowNodeExecutionModel]
    ) -> Mapping[str, WorkflowNodeExecutionPayloads]:
        """Batch-load payloads by execution ID for already admitted executions.

        Resolve file references within each execution's tenant in bounded queries,
        then read storage after the database session closes. Shared files load once.
        """
        ...

    def get_workflow_tool_executions(
        self,
        tenant_id: str,
        workflow_run_id: str,
        parent_node_execution_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """Get one Tool execution's children after the service admits the owning app/run.

        The parent may belong to a nested source app. Both parent and children must
        belong to the admitted tenant and run; preserve each child's source app.
        """
        ...

    def get_execution_by_id(
        self,
        execution_id: str,
        tenant_id: str | None = None,
    ) -> WorkflowNodeExecutionModel | None:
        """
        Get a workflow node execution by its ID.

        This method retrieves a specific execution by its unique identifier.
        Tenant filtering is optional for cases where the execution ID is globally unique.

        When `tenant_id` is None, it's the caller's responsibility to ensure proper data isolation between tenants.
        If the `execution_id` comes from untrusted sources (e.g., retrieved from an API request), the caller should
        set `tenant_id` to prevent horizontal privilege escalation.

        Args:
            execution_id: The execution identifier
            tenant_id: Optional tenant identifier for additional filtering

        Returns:
            The WorkflowNodeExecutionModel if found, or None if not found
        """
        ...

    def delete_expired_executions(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> int:
        """
        Delete workflow node executions that are older than the specified date.

        This method is used for cleanup operations to remove expired executions
        in batches to avoid overwhelming the database.

        Args:
            tenant_id: The tenant identifier
            before_date: Delete executions created before this date
            batch_size: Maximum number of executions to delete in one batch

        Returns:
            The number of executions deleted
        """
        ...

    def count_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Count node executions and offloads for the given workflow run ids.
        """
        ...

    def delete_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Delete node executions and offloads for the given workflow run ids.
        """
        ...

    def delete_executions_by_app(
        self,
        tenant_id: str,
        app_id: str,
        batch_size: int = 1000,
    ) -> int:
        """
        Delete all workflow node executions for a specific app.

        This method is used when removing an app and all its related data.
        Executions are deleted in batches to avoid overwhelming the database.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            batch_size: Maximum number of executions to delete in one batch

        Returns:
            The total number of executions deleted
        """
        ...

    def get_expired_executions_batch(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Get a batch of expired workflow node executions for backup purposes.

        This method retrieves expired executions without deleting them,
        allowing the caller to backup the data before deletion.

        Args:
            tenant_id: The tenant identifier
            before_date: Get executions created before this date
            batch_size: Maximum number of executions to retrieve

        Returns:
            A sequence of WorkflowNodeExecutionModel instances
        """
        ...

    def delete_executions_by_ids(
        self,
        execution_ids: Sequence[str],
    ) -> int:
        """
        Delete workflow node executions by their IDs.

        This method deletes specific executions by their IDs,
        typically used after backing up the data.

        This method does not perform tenant isolation checks. The caller is responsible for ensuring proper
        data isolation between tenants. When execution IDs come from untrusted sources (e.g., API requests),
        additional tenant validation should be implemented to prevent unauthorized access.

        Args:
            execution_ids: List of execution IDs to delete

        Returns:
            The number of executions deleted
        """
        ...

    def get_offloads_by_execution_ids(
        self,
        session: Session,
        node_execution_ids: Sequence[str],
    ) -> Sequence[WorkflowNodeExecutionOffload]:
        """
        Get offload records by node execution IDs.

        This method retrieves workflow node execution offload records
        that belong to the given node execution IDs.

        Args:
            session: The database session to use
            node_execution_ids: List of node execution IDs to filter by

        Returns:
            A sequence of WorkflowNodeExecutionOffload instances
        """
        ...
