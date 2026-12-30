"""
SQLAlchemy implementation of WorkflowNodeExecutionServiceRepository.

This module provides a concrete implementation of the service repository protocol
using SQLAlchemy 2.0 style queries for WorkflowNodeExecutionModel operations.
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from typing import Any, cast, override

from sqlalchemy import JSON, Select, String, Text, asc, delete, desc, func, or_, select, tuple_
from sqlalchemy import cast as sql_cast
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.ext_storage import storage
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.model import UploadFile
from models.workflow import (
    ExecutionOffLoadType,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
)
from repositories.api_workflow_node_execution_repository import (
    DifyAPIWorkflowNodeExecutionRepository,
    WorkflowNodeExecutionPayloads,
    WorkflowNodeExecutionSnapshot,
    WorkflowNodeExecutionSnapshotRow,
)
from repositories.app_runtime.scope import run_owner
from services.app_runtime import MissingPublicationError, NodeResult, Run, RuntimePolicy

_VISIBILITY_LOOKUP_BATCH_SIZE = 1000
_MIN_VISIBILITY_WALK_DEPTH = 32


@dataclass(frozen=True, slots=True)
class _ExecutionVisibilityLink:
    id: str
    app_id: str
    workflow_id: str
    node_id: str
    node_type: str
    triggered_from: WorkflowNodeExecutionTriggeredFrom
    triggered_from_workflow_id: str | None
    triggered_from_node_execution_id: str | None


@dataclass(slots=True)
class _VisibilityCursor:
    requested_id: str
    current_id: str
    visited: set[str]
    expected_workflow_id: str | None = None


def _is_canonical_uuid(value: str) -> bool:
    """Return True only for canonical lowercase hyphenated UUID strings.

    Restricting primary-key ``IN`` predicates to canonical UUIDs prevents PostgreSQL
    ``::UUID`` parse errors on non-standard ``VARCHAR(255)`` execution IDs (such as
    ``urn:uuid:...`` or misplaced hyphens) and avoids cross-dialect casing mismatches.
    """
    if len(value) != 36:
        return False
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _visibility_link_select() -> Select[
    tuple[
        str,
        str,
        str,
        str,
        str,
        WorkflowNodeExecutionTriggeredFrom,
        str | None,
        str | None,
    ]
]:
    return select(
        WorkflowNodeExecutionModel.id,
        WorkflowNodeExecutionModel.app_id,
        WorkflowNodeExecutionModel.workflow_id,
        WorkflowNodeExecutionModel.node_id,
        WorkflowNodeExecutionModel.node_type,
        WorkflowNodeExecutionModel.triggered_from,
        WorkflowNodeExecutionModel.triggered_from_workflow_id,
        WorkflowNodeExecutionModel.triggered_from_node_execution_id,
    )


class DifyAPISQLAlchemyWorkflowNodeExecutionRepository(DifyAPIWorkflowNodeExecutionRepository):
    """
    SQLAlchemy implementation of DifyAPIWorkflowNodeExecutionRepository.

    This repository provides service-layer database operations for WorkflowNodeExecutionModel
    using SQLAlchemy 2.0 style queries. It implements the DifyAPIWorkflowNodeExecutionRepository
    protocol with the following features:

    - Multi-tenancy data isolation through tenant_id filtering
    - Direct database model operations without domain conversion
    - Batch processing for efficient large-scale operations
    - Optimized query patterns for common access patterns
    - Dependency injection for better testability and maintainability
    - Session management and transaction handling with proper cleanup
    - Maintenance operations for data lifecycle management
    - Thread-safe database operations using session-per-request pattern
    """

    _session_maker: sessionmaker[Session]

    def __init__(self, session_maker: sessionmaker[Session]):
        """
        Initialize the repository with a sessionmaker.

        Args:
            session_maker: SQLAlchemy sessionmaker for creating database sessions
        """
        self._session_maker = session_maker

    def save_nodes(self, run: Run, nodes: list[NodeResult], *, policy: RuntimePolicy) -> None:
        """Serialize batches against FinishRun. Repeated identical results are safe; conflicts roll back the batch."""
        from repositories.app_runtime.nodes import _NodeBatch
        from services.workflow.inspector_events import publish_nodes_changed

        changed = []
        with self._session_maker.begin() as session:
            record = session.scalar(select(WorkflowRun).where(*run_owner(run)).with_for_update())
            if not record or record.status != WorkflowExecutionStatus.RUNNING:
                raise MissingPublicationError("Active run unavailable")
            batch = _NodeBatch(session, record, nodes, policy)
            for item in sorted(nodes, key=lambda n: n.index):
                if batch.stage(session, item):
                    changed.append(item)

        publish_nodes_changed(
            workflow_run_id=run.run_id, changes=[(item.node_id, item.status.value) for item in changed]
        )

    def load_nodes(self, run: Run, after: int, limit: int) -> list[NodeResult]:
        """Read one page of standalone execution metadata after an exclusive start index."""
        from repositories.app_runtime.nodes import _node_result

        with self._session_maker() as session:
            if not session.scalar(select(WorkflowRun.id).where(*run_owner(run))):
                raise MissingPublicationError("Run unavailable")
            rows = session.scalars(
                select(WorkflowNodeExecutionModel)
                .where(
                    WorkflowNodeExecutionModel.workflow_run_id == run.run_id,
                    WorkflowNodeExecutionModel.tenant_id == run.revision.tenant_id,
                    WorkflowNodeExecutionModel.status != WorkflowNodeExecutionStatus.PAUSED,
                    or_(
                        (WorkflowNodeExecutionModel.app_id == run.revision.app_id)
                        & (WorkflowNodeExecutionModel.workflow_id == run.revision.revision_id),
                        WorkflowNodeExecutionModel.workflow_tool_owned_by_app(
                            tenant_id=run.revision.tenant_id, app_id=run.revision.app_id
                        ),
                    ),
                    WorkflowNodeExecutionModel.index > after,
                )
                .order_by(WorkflowNodeExecutionModel.index)
                .limit(limit)
            )
            return [_node_result(row) for row in rows]

    @override
    def load_full_inputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        return self._load_full_payload(execution, ExecutionOffLoadType.INPUTS, execution.inputs_dict)

    @override
    def load_full_outputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        return self._load_full_payload(execution, ExecutionOffLoadType.OUTPUTS, execution.outputs_dict)

    @override
    def load_full_process_data(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        """Load Process Data from external storage when the execution was offloaded."""
        return self._load_full_payload(execution, ExecutionOffLoadType.PROCESS_DATA, execution.process_data_dict)

    def _load_full_payload(
        self,
        execution: WorkflowNodeExecutionModel,
        type_: ExecutionOffLoadType,
        inline: Mapping[str, Any] | None,
    ) -> Mapping[str, Any] | None:
        offload = next((item for item in execution.offload_data if item.type_ == type_), None)
        if offload is None:
            return inline
        reference = (execution.tenant_id, offload.file_id)
        return self._load_offloaded_payloads({reference})[reference]

    def _load_offloaded_payloads(
        self, references: set[tuple[str, str]]
    ) -> dict[tuple[str, str], Mapping[str, Any] | None]:
        if not references:
            return {}
        keys: dict[tuple[str, str], str] = {}
        with self._session_maker() as session:
            for batch in batched(references, 1000, strict=False):
                rows = session.execute(
                    select(UploadFile.tenant_id, UploadFile.id, UploadFile.key).where(
                        tuple_(UploadFile.tenant_id, UploadFile.id).in_(batch)
                    )
                )
                keys.update(((tenant_id, file_id), key) for tenant_id, file_id, key in rows)
        for tenant_id, file_id in references:
            assert (tenant_id, file_id) in keys, f"UploadFile with id {file_id} should exist in the execution's tenant"
        return {reference: json.loads(storage.load(keys[reference])) for reference in references}

    @override
    def load_full_payloads(
        self, executions: Sequence[WorkflowNodeExecutionModel]
    ) -> Mapping[str, WorkflowNodeExecutionPayloads]:
        loaded = self._load_offloaded_payloads(
            {(execution.tenant_id, offload.file_id) for execution in executions for offload in execution.offload_data}
        )
        result: dict[str, WorkflowNodeExecutionPayloads] = {}
        for execution in executions:
            full = {offload.type_: loaded[execution.tenant_id, offload.file_id] for offload in execution.offload_data}
            result[execution.id] = WorkflowNodeExecutionPayloads(
                inputs=full.get(ExecutionOffLoadType.INPUTS, execution.inputs_dict),
                process_data=full.get(ExecutionOffLoadType.PROCESS_DATA, execution.process_data_dict),
                outputs=full.get(ExecutionOffLoadType.OUTPUTS, execution.outputs_dict),
            )
        return result

    @override
    def get_node_last_execution(
        self,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        node_id: str,
    ) -> WorkflowNodeExecutionModel | None:
        """
        Get the most recent execution for a specific node.

        This method replicates the query pattern from WorkflowService.get_node_last_run()
        using SQLAlchemy 2.0 style syntax.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            workflow_id: The workflow identifier
            node_id: The node identifier

        Returns:
            The most recent WorkflowNodeExecutionModel for the node, or None if not found.

            The returned WorkflowNodeExecutionModel will have `offload_data` preloaded.
        """
        metadata = sql_cast(
            func.nullif(WorkflowNodeExecutionModel.execution_metadata, ""), JSON().with_variant(Text(), "sqlite")
        )
        external_preview_wait = (
            WorkflowNodeExecutionModel.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
        ) & metadata["agent_log"]["external_wait"].as_boolean().is_(True)
        stmt = select(WorkflowNodeExecutionModel)
        stmt = WorkflowNodeExecutionModel.preload_offload_data(stmt)
        stmt = (
            stmt.where(
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.app_id == app_id,
                WorkflowNodeExecutionModel.workflow_id == workflow_id,
                WorkflowNodeExecutionModel.node_id == node_id,
                WorkflowNodeExecutionModel.triggered_from != WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                or_(WorkflowNodeExecutionModel.status != WorkflowNodeExecutionStatus.PAUSED, external_preview_wait),
            )
            .order_by(desc(WorkflowNodeExecutionModel.created_at))
            .limit(1)
        )

        with self._session_maker() as session:
            return session.scalar(stmt)

    @override
    def get_executions_by_workflow_run(
        self,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Get all node executions for a specific workflow run.

        This method replicates the query pattern from WorkflowRunService.get_workflow_run_node_executions()
        using SQLAlchemy 2.0 style syntax.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            workflow_run_id: The workflow run identifier

        Returns:
            A sequence of WorkflowNodeExecutionModel instances ordered by index (desc)
        """
        stmt = WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
        stmt = stmt.where(
            WorkflowNodeExecutionModel.tenant_id == tenant_id,
            WorkflowNodeExecutionModel.app_id == app_id,
            WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
            WorkflowNodeExecutionModel.triggered_from != WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
        ).order_by(asc(WorkflowNodeExecutionModel.created_at))

        with self._session_maker() as session:
            return session.execute(stmt).scalars().all()

    def resolve_visible_node_ids(
        self,
        *,
        tenant_id: str,
        root_app_id: str,
        workflow_run_id: str,
        node_execution_ids: Sequence[str],
    ) -> dict[str, str]:
        """Map run-owned node execution IDs onto the caller's outermost visible node IDs.

        Walks parent ``triggered_from_node_execution_id`` links in lockstep via targeted
        primary-key ``id IN (...)`` lookups (canonical lowercase UUIDs only), pruning invalid,
        mismatched, cyclic, or depth-exceeded chains immediately without scanning the run or
        loading offloaded payloads.
        """
        requested_ids = tuple(
            dict.fromkeys(execution_id for execution_id in node_execution_ids if _is_canonical_uuid(execution_id))
        )
        if not requested_ids:
            return {}

        links_by_id: dict[str, _ExecutionVisibilityLink] = {}
        queried_ids: set[str] = set()
        resolved: dict[str, str] = {}
        cursors = [_VisibilityCursor(requested_id=req_id, current_id=req_id, visited=set()) for req_id in requested_ids]
        max_hops = max(dify_config.WORKFLOW_CALL_MAX_DEPTH, _MIN_VISIBILITY_WALK_DEPTH)

        with self._session_maker() as session:
            for hop in range(max_hops + 1):
                to_query = tuple(
                    dict.fromkeys(cursor.current_id for cursor in cursors if cursor.current_id not in queried_ids)
                )
                if to_query:
                    queried_ids.update(to_query)
                    self._load_visibility_links_by_id(
                        session,
                        tenant_id=tenant_id,
                        workflow_run_id=workflow_run_id,
                        execution_ids=to_query,
                        links_by_id=links_by_id,
                    )

                next_cursors: list[_VisibilityCursor] = []
                for cursor in cursors:
                    link = links_by_id.get(cursor.current_id)
                    if link is None or link.id in cursor.visited:
                        continue
                    if hop > 0:
                        if link.node_type != BuiltinNodeTypes.TOOL:
                            continue
                        if cursor.expected_workflow_id and link.workflow_id != cursor.expected_workflow_id:
                            continue
                    cursor.visited.add(link.id)
                    if link.triggered_from != WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL:
                        if link.app_id == root_app_id:
                            resolved[cursor.requested_id] = link.node_id
                        continue
                    if hop == max_hops:
                        continue
                    parent_id = link.triggered_from_node_execution_id
                    if not parent_id or not _is_canonical_uuid(parent_id) or parent_id in cursor.visited:
                        continue
                    cursor.current_id = parent_id
                    cursor.expected_workflow_id = link.triggered_from_workflow_id
                    next_cursors.append(cursor)

                cursors = next_cursors
                if not cursors:
                    break

        return resolved

    @staticmethod
    def _load_visibility_links_by_id(
        session: Session,
        *,
        tenant_id: str,
        workflow_run_id: str,
        execution_ids: Sequence[str],
        links_by_id: dict[str, _ExecutionVisibilityLink],
    ) -> None:
        for batch in batched(execution_ids, _VISIBILITY_LOOKUP_BATCH_SIZE, strict=False):
            stmt = _visibility_link_select().where(
                WorkflowNodeExecutionModel.id.in_(batch),
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
            )
            for (
                row_id,
                app_id,
                workflow_id,
                node_id,
                node_type,
                triggered_from,
                triggered_from_workflow_id,
                triggered_from_node_execution_id,
            ) in session.execute(stmt).all():
                links_by_id[row_id] = _ExecutionVisibilityLink(
                    id=row_id,
                    app_id=app_id,
                    workflow_id=workflow_id,
                    node_id=node_id,
                    node_type=node_type,
                    triggered_from=triggered_from,
                    triggered_from_workflow_id=triggered_from_workflow_id,
                    triggered_from_node_execution_id=triggered_from_node_execution_id,
                )

    @override
    def get_workflow_tool_executions(
        self,
        tenant_id: str,
        workflow_run_id: str,
        parent_node_execution_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        with self._session_maker() as session:
            parent = session.execute(
                select(
                    func.coalesce(
                        func.nullif(WorkflowNodeExecutionModel.node_execution_id, ""),
                        WorkflowNodeExecutionModel.id.cast(String),
                    ),
                    WorkflowNodeExecutionModel.workflow_id,
                )
                .where(
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
                    WorkflowNodeExecutionModel.node_type == BuiltinNodeTypes.TOOL,
                    or_(
                        WorkflowNodeExecutionModel.id.cast(String) == parent_node_execution_id,
                        WorkflowNodeExecutionModel.node_execution_id == parent_node_execution_id,
                    ),
                )
                .limit(1)
            ).one_or_none()
            if parent is None:
                return []
            parent_execution_id, parent_workflow_id = parent
            stmt = (
                WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
                .where(
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
                    WorkflowNodeExecutionModel.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                    WorkflowNodeExecutionModel.triggered_from_node_execution_id == parent_execution_id,
                    WorkflowNodeExecutionModel.triggered_from_workflow_id == parent_workflow_id,
                )
                .order_by(WorkflowNodeExecutionModel.created_at, WorkflowNodeExecutionModel.index)
            )
            return session.scalars(stmt).all()

    @override
    def get_execution_snapshots_by_workflow_run(
        self,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        triggered_from: str,
        workflow_run_id: str,
    ) -> Sequence[WorkflowNodeExecutionSnapshot]:
        stmt = (
            select(
                WorkflowNodeExecutionModel.id,
                WorkflowNodeExecutionModel.node_execution_id,
                WorkflowNodeExecutionModel.node_id,
                WorkflowNodeExecutionModel.node_type,
                WorkflowNodeExecutionModel.title,
                WorkflowNodeExecutionModel.index,
                WorkflowNodeExecutionModel.status,
                WorkflowNodeExecutionModel.elapsed_time,
                WorkflowNodeExecutionModel.created_at,
                WorkflowNodeExecutionModel.finished_at,
                WorkflowNodeExecutionModel.execution_metadata,
            )
            .where(
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.app_id == app_id,
                WorkflowNodeExecutionModel.workflow_id == workflow_id,
                WorkflowNodeExecutionModel.triggered_from == triggered_from,
                WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
            )
            .order_by(
                asc(WorkflowNodeExecutionModel.created_at),
                asc(WorkflowNodeExecutionModel.index),
            )
        )

        with self._session_maker() as session:
            rows = cast(Sequence[WorkflowNodeExecutionSnapshotRow], session.execute(stmt).all())

        return [WorkflowNodeExecutionSnapshot.from_execution(row) for row in rows]

    @override
    def get_execution_by_id(
        self,
        execution_id: str,
        tenant_id: str | None = None,
    ) -> WorkflowNodeExecutionModel | None:
        """
        Get a workflow node execution by its ID.

        This method replicates the query pattern from WorkflowDraftVariableService
        and WorkflowService.single_step_run_workflow_node() using SQLAlchemy 2.0 style syntax.

        When `tenant_id` is None, it's the caller's responsibility to ensure proper data isolation between tenants.
        If the `execution_id` comes from untrusted sources (e.g., retrieved from an API request), the caller should
        set `tenant_id` to prevent horizontal privilege escalation.

        Args:
            execution_id: The execution identifier
            tenant_id: Optional tenant identifier for additional filtering

        Returns:
            The WorkflowNodeExecutionModel if found, or None if not found
        """
        stmt = WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
        stmt = stmt.where(WorkflowNodeExecutionModel.id == execution_id)

        # Add tenant filtering if provided
        if tenant_id is not None:
            stmt = stmt.where(WorkflowNodeExecutionModel.tenant_id == tenant_id)

        with self._session_maker() as session:
            return session.scalar(stmt)

    @override
    def delete_expired_executions(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> int:
        """
        Delete workflow node executions that are older than the specified date.

        Args:
            tenant_id: The tenant identifier
            before_date: Delete executions created before this date
            batch_size: Maximum number of executions to delete in one batch

        Returns:
            The number of executions deleted
        """
        total_deleted = 0

        while True:
            with self._session_maker() as session:
                # Find executions to delete in batches
                stmt = (
                    select(WorkflowNodeExecutionModel.id)
                    .where(
                        WorkflowNodeExecutionModel.tenant_id == tenant_id,
                        WorkflowNodeExecutionModel.created_at < before_date,
                    )
                    .limit(batch_size)
                )

                execution_ids = session.execute(stmt).scalars().all()
                if not execution_ids:
                    break

                # Delete the batch
                delete_stmt = delete(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.id.in_(execution_ids))
                result = cast(CursorResult, session.execute(delete_stmt))
                session.commit()
                total_deleted += result.rowcount

                # If we deleted fewer than the batch size, we're done
                if len(execution_ids) < batch_size:
                    break

        return total_deleted

    @override
    def delete_executions_by_app(
        self,
        tenant_id: str,
        app_id: str,
        batch_size: int = 1000,
    ) -> int:
        """
        Delete source-app executions and nested executions owned by the app's runs.

        Args:
            tenant_id: The tenant identifier
            app_id: The application identifier
            batch_size: Maximum number of executions to delete in one batch

        Returns:
            The total number of executions deleted
        """
        total_deleted = 0

        while True:
            with self._session_maker() as session:
                # Find executions to delete in batches
                stmt = (
                    select(WorkflowNodeExecutionModel.id)
                    .where(
                        WorkflowNodeExecutionModel.tenant_id == tenant_id,
                        or_(
                            WorkflowNodeExecutionModel.app_id == app_id,
                            WorkflowNodeExecutionModel.workflow_tool_owned_by_app(tenant_id=tenant_id, app_id=app_id),
                        ),
                    )
                    .limit(batch_size)
                )

                execution_ids = session.execute(stmt).scalars().all()
                if not execution_ids:
                    break

                # Delete the batch
                session.execute(
                    delete(WorkflowNodeExecutionOffload).where(
                        WorkflowNodeExecutionOffload.tenant_id == tenant_id,
                        WorkflowNodeExecutionOffload.node_execution_id.in_(execution_ids),
                    )
                )
                delete_stmt = delete(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.id.in_(execution_ids))
                result = cast(CursorResult, session.execute(delete_stmt))
                session.commit()
                total_deleted += result.rowcount

                # If we deleted fewer than the batch size, we're done
                if len(execution_ids) < batch_size:
                    break

        return total_deleted

    @override
    def get_expired_executions_batch(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Get a batch of expired workflow node executions for backup purposes.

        Args:
            tenant_id: The tenant identifier
            before_date: Get executions created before this date
            batch_size: Maximum number of executions to retrieve

        Returns:
            A sequence of WorkflowNodeExecutionModel instances
        """
        stmt = (
            select(WorkflowNodeExecutionModel)
            .where(
                WorkflowNodeExecutionModel.tenant_id == tenant_id,
                WorkflowNodeExecutionModel.created_at < before_date,
            )
            .limit(batch_size)
        )

        with self._session_maker() as session:
            return session.execute(stmt).scalars().all()

    @override
    def delete_executions_by_ids(
        self,
        execution_ids: Sequence[str],
    ) -> int:
        """
        Delete workflow node executions by their IDs.

        Args:
            execution_ids: List of execution IDs to delete

        Returns:
            The number of executions deleted
        """
        if not execution_ids:
            return 0

        with self._session_maker() as session:
            stmt = delete(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.id.in_(execution_ids))
            result = cast(CursorResult, session.execute(stmt))
            session.commit()
            return result.rowcount

    @override
    def delete_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Delete node executions (and offloads) for the given workflow runs using workflow_run_id.
        """
        if not run_ids:
            return 0, 0

        run_ids = list(run_ids)
        run_id_filter = WorkflowNodeExecutionModel.workflow_run_id.in_(run_ids)
        node_execution_ids = select(WorkflowNodeExecutionModel.id).where(run_id_filter)

        offloads_deleted = (
            cast(
                CursorResult,
                session.execute(
                    delete(WorkflowNodeExecutionOffload).where(
                        WorkflowNodeExecutionOffload.node_execution_id.in_(node_execution_ids)
                    )
                ),
            ).rowcount
            or 0
        )

        node_executions_deleted = (
            cast(
                CursorResult,
                session.execute(delete(WorkflowNodeExecutionModel).where(run_id_filter)),
            ).rowcount
            or 0
        )

        return node_executions_deleted, offloads_deleted

    @override
    def count_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Count node executions (and offloads) for the given workflow runs using workflow_run_id.
        """
        if not run_ids:
            return 0, 0

        run_ids = list(run_ids)
        run_id_filter = WorkflowNodeExecutionModel.workflow_run_id.in_(run_ids)

        node_executions_count = (
            session.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel).where(run_id_filter)) or 0
        )
        node_execution_ids = select(WorkflowNodeExecutionModel.id).where(run_id_filter)
        offloads_count = (
            session.scalar(
                select(func.count())
                .select_from(WorkflowNodeExecutionOffload)
                .where(WorkflowNodeExecutionOffload.node_execution_id.in_(node_execution_ids))
            )
            or 0
        )

        return int(node_executions_count), int(offloads_count)

    @staticmethod
    def get_by_run(
        session: Session,
        run_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Fetch node executions for a run using workflow_run_id.
        """
        stmt = select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.workflow_run_id == run_id)
        return list(session.scalars(stmt))

    @override
    def get_offloads_by_execution_ids(
        self,
        session: Session,
        node_execution_ids: Sequence[str],
    ) -> Sequence[WorkflowNodeExecutionOffload]:
        if not node_execution_ids:
            return []

        stmt = select(WorkflowNodeExecutionOffload).where(
            WorkflowNodeExecutionOffload.node_execution_id.in_(node_execution_ids)
        )
        return list(session.scalars(stmt))
