"""SQLAlchemy inner query repository for workflows, runs, app logs, and tool workflow providers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.model import App, Message
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowAppLog, WorkflowRun
from repositories.inner_query_helpers import chunked_in, icontains, order_by
from services.inner_query_types import PageResult, SortOrder
from services.workflow.inner_query_service import (
    InnerWorkflowAppLogRecord,
    InnerWorkflowAppLogSearchParams,
    InnerWorkflowRecord,
    InnerWorkflowRunRecord,
    InnerWorkflowRunSearchParams,
    InnerWorkflowSearchParams,
    InnerWorkflowToolProviderRecord,
    KeysetResult,
    WorkflowSortField,
    WorkflowSourceMatchMode,
)


def _to_workflow(
    row: Workflow, *, include_graph: bool = False, include_environment_variables: bool = False
) -> InnerWorkflowRecord:
    return InnerWorkflowRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        type=str(row.type),
        version=row.version,
        version_number=row.version_number,
        marked_name=row.marked_name,
        marked_comment=row.marked_comment,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        graph=row.graph if include_graph else None,
        environment_variables=(
            (None if row._environment_variables is None else str(row._environment_variables))
            if include_environment_variables
            else None
        ),
    )


def _to_tool_workflow_provider(row: WorkflowToolProvider) -> InnerWorkflowToolProviderRecord:
    return InnerWorkflowToolProviderRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        app_id=row.app_id,
        name=row.name,
        label=row.label,
        version=row.version,
        description=row.description,
        parameter_configuration=row.parameter_configuration,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_workflow_run(row: WorkflowRun, *, include_payload: bool = False) -> InnerWorkflowRunRecord:
    return InnerWorkflowRunRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        workflow_id=row.workflow_id,
        type=str(row.type),
        triggered_from=str(row.triggered_from),
        version=row.version,
        status=str(row.status),
        error=row.error,
        elapsed_time=row.elapsed_time,
        total_tokens=row.total_tokens,
        total_steps=row.total_steps,
        created_by_role=str(row.created_by_role),
        created_by=row.created_by,
        created_at=row.created_at,
        finished_at=row.finished_at,
        inputs=row.inputs if include_payload else None,
        outputs=row.outputs if include_payload else None,
    )


def _to_workflow_app_log(row: WorkflowAppLog) -> InnerWorkflowAppLogRecord:
    return InnerWorkflowAppLogRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        workflow_id=row.workflow_id,
        workflow_run_id=row.workflow_run_id,
        created_from=str(row.created_from),
        created_by_role=str(row.created_by_role),
        created_by=row.created_by,
        created_at=row.created_at,
    )


class SQLAlchemyInnerWorkflowQueryRepository:
    """SQLAlchemy implementation of ``InnerWorkflowQueryRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search_workflows(self, params: InnerWorkflowSearchParams) -> PageResult[InnerWorkflowRecord]:
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Workflow.id, params.id_in))
        if params.tenant_id is not None:
            conditions.append(Workflow.tenant_id == params.tenant_id)
        if params.app_id_in is not None:
            conditions.append(chunked_in(Workflow.app_id, params.app_id_in))
        if params.version is not None:
            conditions.append(Workflow.version == params.version)
        if params.version_neq is not None:
            conditions.append(Workflow.version != params.version_neq)
        if params.version_gt is not None:
            conditions.append(Workflow.version > params.version_gt)
        if params.graph_contains is not None:
            conditions.append(icontains(Workflow.graph, params.graph_contains))
        if params.graph_contains_any:
            conditions.append(or_(*(icontains(Workflow.graph, term) for term in params.graph_contains_any)))

        sort_columns: dict[WorkflowSortField, Any] = {
            WorkflowSortField.VERSION: Workflow.version,
            WorkflowSortField.CREATED_AT: Workflow.created_at,
            WorkflowSortField.ID: Workflow.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], Workflow.id, params.sort_order)

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(Workflow.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(Workflow).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(
                _to_workflow(
                    row,
                    include_graph=params.include_graph,
                    include_environment_variables=params.include_environment_variables,
                )
                for row in rows
            )
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get_workflows(
        self,
        ids: Sequence[str],
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> tuple[InnerWorkflowRecord, ...]:
        with self._session_factory() as session:
            rows = session.scalars(select(Workflow).where(chunked_in(Workflow.id, ids))).all()
            return tuple(
                _to_workflow(
                    row,
                    include_graph=include_graph,
                    include_environment_variables=include_environment_variables,
                )
                for row in rows
            )

    def get_workflow(
        self,
        workflow_id: str,
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> InnerWorkflowRecord | None:
        with self._session_factory() as session:
            row = session.get(Workflow, workflow_id)
            if row is None:
                return None
            return _to_workflow(
                row,
                include_graph=include_graph,
                include_environment_variables=include_environment_variables,
            )

    def get_tool_workflow_provider(
        self, provider_id: str, *, tenant_id: str | None = None
    ) -> InnerWorkflowToolProviderRecord | None:
        with self._session_factory() as session:
            row = session.get(WorkflowToolProvider, provider_id)
            if row is None or (tenant_id is not None and row.tenant_id != tenant_id):
                return None
            return _to_tool_workflow_provider(row)

    def search_workflow_runs(self, params: InnerWorkflowRunSearchParams) -> KeysetResult[InnerWorkflowRunRecord]:
        base_conditions: list[ColumnElement[bool]] = []
        if params.tenant_id_in is not None:
            base_conditions.append(chunked_in(WorkflowRun.tenant_id, params.tenant_id_in))
        if params.app_id_in is not None:
            base_conditions.append(chunked_in(WorkflowRun.app_id, params.app_id_in))
        if params.app_name_icontains is not None:
            base_conditions.append(
                exists(
                    select(App.id).where(
                        App.id == WorkflowRun.app_id,
                        icontains(App.name, params.app_name_icontains),
                    )
                )
            )
        if params.type_in is not None:
            base_conditions.append(chunked_in(WorkflowRun.type, params.type_in))
        triggered_pred = (
            chunked_in(WorkflowRun.triggered_from, params.triggered_from_in)
            if params.triggered_from_in is not None
            else None
        )
        invocation_pred = (
            or_(
                exists(
                    select(WorkflowAppLog.id).where(
                        WorkflowAppLog.workflow_run_id == WorkflowRun.id,
                        chunked_in(WorkflowAppLog.created_from, params.invocation_source_in),
                    )
                ),
                exists(
                    select(Message.id).where(
                        Message.app_id == WorkflowRun.app_id,
                        Message.workflow_run_id == WorkflowRun.id,
                        chunked_in(Message.invoke_from, params.invocation_source_in),
                    )
                ),
            )
            if params.invocation_source_in is not None
            else None
        )
        if triggered_pred is not None and invocation_pred is not None:
            if params.source_match_mode == WorkflowSourceMatchMode.OR:
                base_conditions.append(or_(triggered_pred, invocation_pred))
            else:
                base_conditions.extend((triggered_pred, invocation_pred))
        elif triggered_pred is not None:
            base_conditions.append(triggered_pred)
        elif invocation_pred is not None:
            base_conditions.append(invocation_pred)
        if params.status_in is not None:
            base_conditions.append(chunked_in(WorkflowRun.status, params.status_in))
        if params.created_by_in is not None:
            base_conditions.append(chunked_in(WorkflowRun.created_by, params.created_by_in))
        if params.created_at_gte is not None:
            base_conditions.append(WorkflowRun.created_at >= params.created_at_gte)
        if params.created_at_lt is not None:
            base_conditions.append(WorkflowRun.created_at < params.created_at_lt)

        page_conditions = list(base_conditions)
        if params.cursor_created_at is not None and params.cursor_id is not None:
            if params.sort_order == SortOrder.ASC:
                page_conditions.append(
                    or_(
                        WorkflowRun.created_at > params.cursor_created_at,
                        and_(WorkflowRun.created_at == params.cursor_created_at, WorkflowRun.id > params.cursor_id),
                    )
                )
            else:
                page_conditions.append(
                    or_(
                        WorkflowRun.created_at < params.cursor_created_at,
                        and_(WorkflowRun.created_at == params.cursor_created_at, WorkflowRun.id < params.cursor_id),
                    )
                )

        order_exprs = (
            (WorkflowRun.created_at.asc(), WorkflowRun.id.asc())
            if params.sort_order == SortOrder.ASC
            else (WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        )

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(WorkflowRun.id)).where(*base_conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(WorkflowRun).where(*page_conditions).order_by(*order_exprs).limit(params.limit)
            ).all()
            items = tuple(_to_workflow_run(row, include_payload=params.include_payload) for row in rows)
        return KeysetResult(items=items, total=total, limit=params.limit)

    def search_workflow_app_logs(
        self, params: InnerWorkflowAppLogSearchParams
    ) -> tuple[InnerWorkflowAppLogRecord, ...]:
        conditions: list[ColumnElement[bool]] = []
        if params.workflow_run_id_in is not None:
            conditions.append(chunked_in(WorkflowAppLog.workflow_run_id, params.workflow_run_id_in))
        if params.created_from_in is not None:
            conditions.append(chunked_in(WorkflowAppLog.created_from, params.created_from_in))

        with self._session_factory() as session:
            rows = session.scalars(
                select(WorkflowAppLog)
                .where(*conditions)
                .order_by(WorkflowAppLog.created_at.desc(), WorkflowAppLog.id.asc())
                .limit(params.limit)
            ).all()
            return tuple(_to_workflow_app_log(row) for row in rows)
