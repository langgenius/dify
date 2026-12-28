"""
LogStore implementation of DifyAPIWorkflowNodeExecutionRepository.

This module provides the LogStore-based implementation for service-layer
WorkflowNodeExecutionModel operations using Aliyun SLS LogStore.
"""

import logging
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, override

from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from extensions.logstore.aliyun_logstore import AliyunLogStore
from extensions.logstore.repositories import safe_float, safe_int
from extensions.logstore.sql_escape import escape_identifier, escape_logstore_query_value
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from libs.datetime_utils import ensure_naive_utc, naive_utc_now
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
)
from repositories.api_workflow_node_execution_repository import (
    DifyAPIWorkflowNodeExecutionRepository,
    WorkflowNodeExecutionPayloads,
    WorkflowNodeExecutionSnapshot,
)
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.workflow_run_control import apply_workflow_stop_to_node, get_stopped_workflow_run

logger = logging.getLogger(__name__)


def _dict_to_workflow_node_execution_model(data: dict[str, Any]) -> WorkflowNodeExecutionModel:
    """
    Convert LogStore result dictionary to WorkflowNodeExecutionModel instance.

    Args:
        data: Dictionary from LogStore query result

    Returns:
        WorkflowNodeExecutionModel instance (detached from session)

    Note:
        The returned model is not attached to any SQLAlchemy session.
        Relationship fields (like offload_data) are not loaded from LogStore.
    """
    logger.debug("_dict_to_workflow_node_execution_model: data keys=%s", list(data.keys())[:5])
    # Create model instance without session
    model = WorkflowNodeExecutionModel()

    # Map all required fields with validation
    # Critical fields - must not be None
    model.id = data.get("id") or ""
    model.tenant_id = data.get("tenant_id") or ""
    model.app_id = data.get("app_id") or ""
    model.workflow_id = data.get("workflow_id") or ""
    model.triggered_from_workflow_id = data.get("triggered_from_workflow_id") or None
    model.triggered_from_node_execution_id = data.get("triggered_from_node_execution_id") or None
    triggered_from_val = data.get("triggered_from")
    try:
        model.triggered_from = (
            WorkflowNodeExecutionTriggeredFrom(str(triggered_from_val))
            if triggered_from_val
            else WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
        )
    except ValueError:
        logger.warning("Invalid triggered_from value: %s, falling back to WORKFLOW_RUN", triggered_from_val)
        model.triggered_from = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
    model.node_id = data.get("node_id") or ""
    model.node_type = data.get("node_type") or ""
    model.status = WorkflowNodeExecutionStatus(data.get("status") or "running")
    model.title = data.get("title") or ""
    created_by_role_val = data.get("created_by_role")
    try:
        model.created_by_role = (
            CreatorUserRole(str(created_by_role_val)) if created_by_role_val else CreatorUserRole.ACCOUNT
        )
    except ValueError:
        logger.warning("Invalid created_by_role value: %s, falling back to ACCOUNT", created_by_role_val)
        model.created_by_role = CreatorUserRole.ACCOUNT
    model.created_by = data.get("created_by") or ""

    model.index = safe_int(data.get("index", 0))
    model.elapsed_time = safe_float(data.get("elapsed_time", 0))

    # Optional fields
    model.workflow_run_id = data.get("workflow_run_id")
    model.predecessor_node_id = data.get("predecessor_node_id")
    model.node_execution_id = data.get("node_execution_id")
    model.inputs = data.get("inputs")
    model.process_data = data.get("process_data")
    model.outputs = data.get("outputs")
    model.error = data.get("error")
    model.execution_metadata = data.get("execution_metadata")

    # Handle datetime fields
    # Every branch must yield naive UTC, matching what the database path stores.
    created_at = data.get("created_at")
    match created_at:
        case None:
            # Provide default created_at if missing
            model.created_at = naive_utc_now()
        case str():
            model.created_at = ensure_naive_utc(datetime.fromisoformat(created_at))
        case int() | float():
            model.created_at = datetime.fromtimestamp(created_at, tz=UTC).replace(tzinfo=None)
        case _:
            model.created_at = ensure_naive_utc(created_at)

    finished_at = data.get("finished_at")
    match finished_at:
        case None | "":
            ...
        case str():
            model.finished_at = ensure_naive_utc(datetime.fromisoformat(finished_at))
        case int() | float():
            model.finished_at = datetime.fromtimestamp(finished_at, tz=UTC).replace(tzinfo=None)
        case _:
            model.finished_at = ensure_naive_utc(finished_at)

    return model


class LogstoreAPIWorkflowNodeExecutionRepository(DifyAPIWorkflowNodeExecutionRepository):
    """
    LogStore implementation of DifyAPIWorkflowNodeExecutionRepository.

    Provides service-layer database operations for WorkflowNodeExecutionModel
    using LogStore SQL queries with optimized deduplication strategies.

    Invariant: LogStore keeps the append-only execution history. SQL keeps the rows
    that must stay transactional (synchronous caller records, dual-write copies and
    their offloads) and the run stop state. History reads query LogStore and overlay
    the SQL stop state. Maintenance members (retention, deletion and offload lookup)
    act only on the SQL rows, through DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
    and never query or write LogStore, whose records expire through the logstore TTL.
    """

    def __init__(self, session_maker: sessionmaker | None = None):
        """
        Initialize the repository with LogStore client.

        Args:
            session_maker: SQLAlchemy sessionmaker for the SQL rows and stop state described on
                the class. ``None`` keeps LogStore history reads available without the stop-state
                overlay, and makes every maintenance member raise ``ValueError``.
        """
        logger.debug("LogstoreAPIWorkflowNodeExecutionRepository.__init__: initializing")
        self.logstore_client = AliyunLogStore()
        self._session_maker = session_maker

    def _sql_repository(self) -> DifyAPISQLAlchemyWorkflowNodeExecutionRepository:
        """Return the SQL repository for the rows this repository keeps in SQL.

        Precondition: the repository was built with a session maker.
        Postcondition: the returned repository opens its sessions from that session maker;
        nothing has been read or written yet.

        Raises:
            ValueError: ``session_maker`` is ``None``. No record is read or changed.
        """
        if self._session_maker is None:
            raise ValueError("session_maker is required to manage SQL workflow node execution records")
        return DifyAPISQLAlchemyWorkflowNodeExecutionRepository(self._session_maker)

    def _apply_stopped_run(
        self, executions: Sequence[WorkflowNodeExecutionModel], tenant_id: str, workflow_run_id: str
    ) -> None:
        if self._session_maker is None:
            return
        with self._session_maker() as session:
            stopped = get_stopped_workflow_run(session, tenant_id=tenant_id, workflow_run_id=workflow_run_id)
            for execution in executions:
                apply_workflow_stop_to_node(execution, stopped)

    @override
    def delete_executions_by_app(self, tenant_id: str, app_id: str, batch_size: int = 1000) -> int:
        """Delete SQL caller records; append-only Logstore traces retain their configured TTL.

        The SQL repository commits each batch and returns the total number of deleted rows.
        Raises ``ValueError`` without a session maker, before any record changes.
        """
        return self._sql_repository().delete_executions_by_app(
            tenant_id=tenant_id, app_id=app_id, batch_size=batch_size
        )

    @override
    def delete_expired_executions(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> int:
        """Delete the tenant's SQL node executions created before ``before_date``.

        The SQL repository commits each batch of at most ``batch_size`` rows and returns the
        total number deleted. LogStore traces are left to their TTL. Raises ``ValueError``
        without a session maker, before any record changes.
        """
        return self._sql_repository().delete_expired_executions(
            tenant_id=tenant_id, before_date=before_date, batch_size=batch_size
        )

    @override
    def get_expired_executions_batch(
        self,
        tenant_id: str,
        before_date: datetime,
        batch_size: int = 1000,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """Return up to ``batch_size`` of the tenant's SQL node executions created before ``before_date``.

        Read-only. The rows come from SQL, so they are the records that a later
        ``delete_executions_by_ids`` call removes; LogStore traces are not returned.
        Raises ``ValueError`` without a session maker.
        """
        return self._sql_repository().get_expired_executions_batch(
            tenant_id=tenant_id, before_date=before_date, batch_size=batch_size
        )

    @override
    def delete_executions_by_ids(self, execution_ids: Sequence[str]) -> int:
        """Delete the SQL node executions with ``execution_ids`` and return the number deleted.

        Like the SQL repository, this applies no tenant filter: callers pass IDs they have
        already scoped. LogStore is not touched. Raises ``ValueError`` without a session maker,
        before any record changes.
        """
        return self._sql_repository().delete_executions_by_ids(execution_ids)

    @override
    def count_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """Count the SQL node executions and offloads of ``run_ids`` in the caller's ``session``.

        Returns ``(node_executions, offloads)`` and changes nothing; LogStore traces are not
        counted. Raises ``ValueError`` without a session maker.
        """
        return self._sql_repository().count_by_runs(session, run_ids)

    @override
    def delete_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """Delete the SQL node executions and offloads of ``run_ids`` in the caller's ``session``.

        Returns ``(node_executions_deleted, offloads_deleted)``. The caller owns the transaction,
        and LogStore traces are left to their TTL. Raises ``ValueError`` without a session maker,
        before any statement runs.
        """
        return self._sql_repository().delete_by_runs(session, run_ids)

    @override
    def get_offloads_by_execution_ids(
        self,
        session: Session,
        node_execution_ids: Sequence[str],
    ) -> Sequence[WorkflowNodeExecutionOffload]:
        """Return the SQL offload records of ``node_execution_ids`` from the caller's ``session``.

        Read-only. Raises ``ValueError`` without a session maker.
        """
        return self._sql_repository().get_offloads_by_execution_ids(session, node_execution_ids)

    @override
    def load_full_inputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        return execution.inputs_dict

    @override
    def load_full_outputs(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        return execution.outputs_dict

    @override
    def load_full_process_data(self, execution: WorkflowNodeExecutionModel) -> Mapping[str, Any] | None:
        """Return complete Process Data already stored inline by LogStore."""
        return execution.process_data_dict

    @override
    def load_full_payloads(
        self, executions: Sequence[WorkflowNodeExecutionModel]
    ) -> Mapping[str, WorkflowNodeExecutionPayloads]:
        return {
            execution.id: WorkflowNodeExecutionPayloads(
                inputs=execution.inputs_dict,
                process_data=execution.process_data_dict,
                outputs=execution.outputs_dict,
            )
            for execution in executions
        }

    @override
    def get_node_last_execution(
        self,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        node_id: str,
    ) -> WorkflowNodeExecutionModel | None:
        """Return latest trace, including the SQL-owned live External Node Test caller.

        External standalone waits and terminal consumption are persisted in SQL
        before an eventually visible LogStore append. They must retain their
        caller identity throughout that interval; other paused traces remain
        excluded from the legacy LogStore query.
        """
        sql_external = None
        if self._session_maker is not None:
            candidate = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(self._session_maker).get_node_last_execution(
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                node_id=node_id,
            )
            if candidate is not None and candidate.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP:
                agent_log = candidate.execution_metadata_dict.get("agent_log")
                if isinstance(agent_log, Mapping) and isinstance(agent_log.get("invocation_id"), str):
                    sql_external = candidate
        filter_values = {"tenant_id": tenant_id, "app_id": app_id, "workflow_id": workflow_id, "node_id": node_id}
        sql_filters = " AND ".join(f"{key} = '{escape_identifier(value)}'" for key, value in filter_values.items())
        search_query = " and ".join(
            f"{key}: {escape_logstore_query_value(value)}" for key, value in filter_values.items()
        )
        results = self.logstore_client.execute_sql(
            sql=f"""
                SELECT * FROM (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY log_version DESC) AS rn
                    FROM "{AliyunLogStore.workflow_node_execution_logstore}"
                    WHERE {sql_filters} AND __time__ > 0
                ) AS executions WHERE rn = 1
                  AND (triggered_from IS NULL
                       OR triggered_from != '{WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL.value}')
                  AND (status IS NULL OR status != '{WorkflowNodeExecutionStatus.PAUSED.value}')
                ORDER BY created_at DESC LIMIT 1
            """,
            logstore=AliyunLogStore.workflow_node_execution_logstore,
            query=search_query,
        )
        logged = _dict_to_workflow_node_execution_model(results[0]) if results else None
        if sql_external is not None and (logged is None or sql_external.created_at >= logged.created_at):
            return sql_external
        return logged

    @override
    def get_executions_by_workflow_run(
        self, tenant_id: str, app_id: str, workflow_run_id: str
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """Return visible terminal trace records, newest index first."""
        executions = self._get_run_executions(tenant_id, app_id, workflow_run_id)
        return sorted(
            (execution for execution in executions if execution.status != WorkflowNodeExecutionStatus.PAUSED),
            key=lambda execution: execution.index,
            reverse=True,
        )

    @override
    def get_execution_snapshots_by_workflow_run(
        self, tenant_id: str, app_id: str, workflow_id: str, triggered_from: str, workflow_run_id: str
    ) -> Sequence[WorkflowNodeExecutionSnapshot]:
        return [
            WorkflowNodeExecutionSnapshot.from_execution(execution)
            for execution in self._get_run_executions(
                tenant_id, app_id, workflow_run_id, workflow_id=workflow_id, triggered_from=triggered_from
            )
        ]

    def _get_run_executions(
        self,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str,
        *,
        workflow_id: str | None = None,
        triggered_from: str | None = None,
    ) -> list[WorkflowNodeExecutionModel]:
        """Read latest versions through the shared SQL/SDK adapter; snapshots omit payloads."""
        filter_values = {"tenant_id": tenant_id, "app_id": app_id, "workflow_run_id": workflow_run_id}
        if workflow_id is not None:
            filter_values["workflow_id"] = workflow_id
        sql_filters = " AND ".join(f"{key} = '{escape_identifier(value)}'" for key, value in filter_values.items())
        search_query = " and ".join(
            f"{key}: {escape_logstore_query_value(value)}" for key, value in filter_values.items()
        )
        trigger_filter = (
            f"triggered_from = '{escape_identifier(triggered_from)}'"
            if triggered_from is not None
            else f"(triggered_from IS NULL OR triggered_from != '{WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL}')"
        )
        columns = (
            'id, node_execution_id, node_id, node_type, title, "index", status, elapsed_time, '
            "created_at, finished_at, execution_metadata"
            if workflow_id is not None
            else "*"
        )
        executions: list[WorkflowNodeExecutionModel] = []
        offset = 0
        to_time = int(time.time())
        while True:
            page = self.logstore_client.execute_sql(
                sql=f"""
                    SELECT {columns} FROM (
                        SELECT {columns}, ROW_NUMBER() OVER (PARTITION BY id ORDER BY log_version DESC) AS rn
                        FROM "{AliyunLogStore.workflow_node_execution_logstore}"
                        WHERE {sql_filters} AND {trigger_filter} AND __time__ > 0
                    ) AS executions WHERE rn = 1 ORDER BY created_at, "index", id LIMIT 1000 OFFSET {offset}
                """,
                logstore=AliyunLogStore.workflow_node_execution_logstore,
                query=search_query,
                to_time=to_time,
            )
            for row in page:
                execution = _dict_to_workflow_node_execution_model(row)
                if workflow_id is not None and row.get("elapsed_time") is None:
                    execution.elapsed_time = (
                        (execution.finished_at - execution.created_at).total_seconds() if execution.finished_at else 0.0
                    )
                executions.append(execution)
            if len(page) < 1000:
                self._apply_stopped_run(executions, tenant_id, workflow_run_id)
                return executions
            offset += len(page)

    @override
    def get_workflow_tool_executions(
        self,
        tenant_id: str,
        workflow_run_id: str,
        parent_node_execution_id: str,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        sql_filters = (
            f"tenant_id = '{escape_identifier(tenant_id)}' "
            f"AND workflow_run_id = '{escape_identifier(workflow_run_id)}' AND __time__ > 0"
        )
        search_query = (
            f"tenant_id: {escape_logstore_query_value(tenant_id)} "
            f"and workflow_run_id: {escape_logstore_query_value(workflow_run_id)}"
        )
        requested_id = escape_identifier(parent_node_execution_id)
        to_time = int(time.time())
        parents = self.logstore_client.execute_sql(
            sql=f"""
                SELECT id, node_execution_id, workflow_id FROM "{AliyunLogStore.workflow_node_execution_logstore}"
                WHERE {sql_filters} AND node_type = '{BuiltinNodeTypes.TOOL}'
                  AND (id = '{requested_id}' OR node_execution_id = '{requested_id}')
                ORDER BY log_version DESC LIMIT 1
            """,
            logstore=AliyunLogStore.workflow_node_execution_logstore,
            query=search_query,
            to_time=to_time,
        )
        if not parents:
            return []
        parent_execution_id = escape_identifier(parents[0].get("node_execution_id") or parents[0]["id"])
        parent_workflow_id = escape_identifier(parents[0]["workflow_id"])
        children: list[WorkflowNodeExecutionModel] = []
        offset = 0
        while True:
            page = self.logstore_client.execute_sql(
                sql=f"""
                    SELECT * FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY log_version DESC) AS rn
                        FROM "{AliyunLogStore.workflow_node_execution_logstore}"
                        WHERE {sql_filters}
                          AND triggered_from = '{WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL.value}'
                          AND triggered_from_node_execution_id = '{parent_execution_id}'
                          AND triggered_from_workflow_id = '{parent_workflow_id}'
                    ) AS executions WHERE rn = 1
                    ORDER BY created_at, "index", id LIMIT 1000 OFFSET {offset}
                """,
                logstore=AliyunLogStore.workflow_node_execution_logstore,
                query=search_query,
                to_time=to_time,
            )
            children.extend(_dict_to_workflow_node_execution_model(row) for row in page)
            if len(page) < 1000:
                self._apply_stopped_run(children, tenant_id, workflow_run_id)
                return children
            offset += len(page)

    @override
    def get_execution_by_id(
        self,
        execution_id: str,
        tenant_id: str | None = None,
    ) -> WorkflowNodeExecutionModel | None:
        """Return the latest version of an execution, optionally scoped to its tenant."""
        filter_values = {"id": execution_id}
        if tenant_id:
            filter_values["tenant_id"] = tenant_id
        sql_filters = " AND ".join(f"{key} = '{escape_identifier(value)}'" for key, value in filter_values.items())
        search_query = " and ".join(
            f"{key}: {escape_logstore_query_value(value)}" for key, value in filter_values.items()
        )
        results = self.logstore_client.execute_sql(
            sql=f"""
                SELECT * FROM "{AliyunLogStore.workflow_node_execution_logstore}"
                WHERE {sql_filters} AND __time__ > 0
                ORDER BY log_version DESC LIMIT 1
            """,
            logstore=AliyunLogStore.workflow_node_execution_logstore,
            query=search_query,
        )
        if not results:
            return None
        execution = _dict_to_workflow_node_execution_model(results[0])
        if execution.workflow_run_id:
            self._apply_stopped_run([execution], execution.tenant_id, execution.workflow_run_id)
        return execution
