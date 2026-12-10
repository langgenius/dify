"""SQLAlchemy chunked hard-deletion executor and bounded previewer for Workflow app logs."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Final, Protocol, override

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from domain.log_deletion import LogDeletionFilters, WorkflowLogDeletionFilters, ensure_naive_utc_datetime
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.enums import WorkflowRunTriggeredFrom
from models.evaluation import EvaluationRunItem
from models.human_input import HumanInputForm
from models.human_input_v2 import HumanInputForm as HitlV2Form
from models.model import EndUser, Message
from models.workflow import WorkflowAppLog, WorkflowPause, WorkflowRun
from repositories.log_deletion.task_repository import (
    is_active_log_deletion_task_owner,
    lock_active_log_deletion_task_in_session,
    record_log_deletion_batch_progress_in_session,
)
from repositories.log_deletion.workflow_run_cleanup import (
    TERMINAL_WORKFLOW_RUN_STATUSES,
    collect_workflow_run_cleanup_artifacts,
    decode_keyset_cursor,
    delete_storage_blobs,
    delete_workflow_runs_in_session,
    encode_keyset_cursor,
    find_active_workflow_run_ids,
    find_shared_workflow_run_ids,
)
from repositories.log_export_queries import execute_log_export_count
from services.log_deletion.contracts import LogDeletionBatchResult, LogDeletionPreviewResult
from services.log_deletion.errors import LogDeletionInvalidFilterAppError
from services.log_deletion.ports import LogDeletionBatchDeleter, LogDeletionPreviewer

logger = logging.getLogger(__name__)

DEFAULT_WORKFLOW_LOG_DELETION_BATCH_SIZE: Final[int] = 100

_NON_LIVE_WORKFLOW_TRIGGER_SOURCES: Final[tuple[WorkflowRunTriggeredFrom, ...]] = (
    WorkflowRunTriggeredFrom.DEBUGGING,
    WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
    WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING,
)


class _UploadFileReclaimer(Protocol):
    def delete_unreferenced_files(
        self,
        *,
        tenant_id: str,
        file_ids: Sequence[str],
        delete_blob: Callable[[str], None],
        retry_on_contention: bool = True,
    ) -> tuple[str, ...]: ...


class _AgentResourceCollector(Protocol):
    def __call__(self, *, tenant_id: str, workspace_ids: Sequence[str]) -> object: ...


def _matching_workflow_app_logs_subquery(
    *,
    tenant_id: str,
    app_id: str,
    filters: WorkflowLogDeletionFilters,
    upper_bound: datetime,
) -> Select[tuple[int]]:
    """Correlated EXISTS subquery matching published live ``WorkflowAppLog`` rows for a run."""
    stmt = (
        select(1)
        .select_from(WorkflowAppLog)
        .where(
            WorkflowAppLog.tenant_id == tenant_id,
            WorkflowAppLog.app_id == app_id,
            WorkflowAppLog.workflow_run_id == WorkflowRun.id,
            WorkflowAppLog.created_at >= filters.created_at_after,
            WorkflowAppLog.created_at <= upper_bound,
        )
        .correlate(WorkflowRun)
    )

    identity_predicates: list[ColumnElement[bool]] = []
    if filters.end_user_ids:
        identity_predicates.append(
            and_(
                WorkflowAppLog.created_by_role == CreatorUserRole.END_USER,
                WorkflowAppLog.created_by.in_(filters.end_user_ids),
            )
        )
    if filters.end_user_session_ids:
        identity_predicates.append(
            and_(
                WorkflowAppLog.created_by_role == CreatorUserRole.END_USER,
                select(1)
                .select_from(EndUser)
                .where(
                    EndUser.id == WorkflowAppLog.created_by,
                    EndUser.tenant_id == tenant_id,
                    or_(EndUser.app_id == app_id, EndUser.app_id.is_(None)),
                    EndUser.session_id.in_(filters.end_user_session_ids),
                )
                .correlate(WorkflowAppLog)
                .exists(),
            )
        )
    if filters.account_ids:
        identity_predicates.append(
            and_(
                WorkflowAppLog.created_by_role == CreatorUserRole.ACCOUNT,
                WorkflowAppLog.created_by.in_(filters.account_ids),
            )
        )
    if identity_predicates:
        stmt = stmt.where(or_(*identity_predicates))

    return stmt


def _build_workflow_run_predicates(
    *,
    tenant_id: str,
    app_id: str,
    filters: WorkflowLogDeletionFilters,
    cutoff_at: datetime | None,
) -> list[ColumnElement[bool]]:
    effective_before = (
        min(filters.created_at_before, ensure_naive_utc_datetime(cutoff_at))
        if cutoff_at is not None
        else filters.created_at_before
    )
    predicates: list[ColumnElement[bool]] = [
        WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.app_id == app_id,
        WorkflowRun.triggered_from.notin_(_NON_LIVE_WORKFLOW_TRIGGER_SOURCES),
        _matching_workflow_app_logs_subquery(
            tenant_id=tenant_id,
            app_id=app_id,
            filters=filters,
            upper_bound=effective_before,
        ).exists(),
    ]
    if cutoff_at is not None:
        predicates.append(WorkflowRun.created_at <= ensure_naive_utc_datetime(cutoff_at))
    if filters.status is not None:
        predicates.append(WorkflowRun.status == WorkflowExecutionStatus(filters.status.value))
    return predicates


class SQLAlchemyWorkflowLogDeleter(LogDeletionBatchDeleter, LogDeletionPreviewer):
    """Chunked hard-deletion executor and bounded previewer for live Workflow application logs."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        delete_blob: Callable[[str], None],
        upload_file_reclaimer: _UploadFileReclaimer | None = None,
        enqueue_agent_resource_collection: _AgentResourceCollector | None = None,
        batch_size: int = DEFAULT_WORKFLOW_LOG_DELETION_BATCH_SIZE,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive.")
        self._session_factory = session_factory
        self._delete_blob = delete_blob
        self._upload_file_reclaimer = upload_file_reclaimer
        self._enqueue_agent_resource_collection = enqueue_agent_resource_collection
        self._batch_size = batch_size

    @override
    def preview(
        self,
        *,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
    ) -> LogDeletionPreviewResult:
        if not isinstance(filters, WorkflowLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Workflow log deletion preview requires WorkflowLogDeletionFilters.")

        predicates = _build_workflow_run_predicates(
            tenant_id=tenant_id,
            app_id=app_id,
            filters=filters,
            cutoff_at=None,
        )
        # Exclude currently active runs (status, open pause, or waiting HITL form) and externally referenced runs.
        predicates.append(WorkflowRun.status.in_(TERMINAL_WORKFLOW_RUN_STATUSES))
        predicates.append(
            ~exists(
                select(1)
                .select_from(WorkflowPause)
                .where(WorkflowPause.workflow_run_id == WorkflowRun.id, WorkflowPause.resumed_at.is_(None))
            )
        )
        predicates.append(
            ~exists(
                select(1)
                .select_from(HumanInputForm)
                .where(
                    HumanInputForm.tenant_id == tenant_id,
                    HumanInputForm.workflow_run_id == WorkflowRun.id,
                    HumanInputForm.status == HumanInputFormStatus.WAITING,
                )
            )
        )
        predicates.append(
            ~exists(
                select(1)
                .select_from(HitlV2Form)
                .where(
                    HitlV2Form.tenant_id == tenant_id,
                    HitlV2Form.workflow_run_id == WorkflowRun.id,
                    HitlV2Form.status == HumanInputFormStatus.WAITING,
                )
            )
        )
        predicates.append(
            ~exists(select(1).select_from(EvaluationRunItem).where(EvaluationRunItem.workflow_run_id == WorkflowRun.id))
        )
        predicates.append(~exists(select(1).select_from(Message).where(Message.workflow_run_id == WorkflowRun.id)))

        stmt = select(func.count(WorkflowRun.id)).select_from(WorkflowRun).where(*predicates)
        with self._session_factory() as session:
            result = execute_log_export_count(session, stmt)
        if result is None:
            return LogDeletionPreviewResult(log_count=None, row_count=None)
        count = int(result[0] or 0)
        return LogDeletionPreviewResult(log_count=count, row_count=count)

    @override
    def delete_next_batch(
        self,
        *,
        task_id: str,
        claim_token: str,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        cutoff_at: datetime,
        after_cursor: str | None,
        now: datetime,
        lease_duration: timedelta,
    ) -> LogDeletionBatchResult:
        if not isinstance(filters, WorkflowLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Workflow log deletion requires WorkflowLogDeletionFilters.")

        normalized_cutoff = ensure_naive_utc_datetime(cutoff_at)

        # 1. Read next bounded page of matching workflow runs and collect storage/file artifacts outside DB write locks.
        with self._session_factory() as session:
            if not is_active_log_deletion_task_owner(session, task_id=task_id, claim_token=claim_token):
                return LogDeletionBatchResult(task=None, has_more=False)

            predicates = _build_workflow_run_predicates(
                tenant_id=tenant_id,
                app_id=app_id,
                filters=filters,
                cutoff_at=normalized_cutoff,
            )
            if after_cursor is not None:
                cursor_at, cursor_id = decode_keyset_cursor(after_cursor)
                predicates.append(WorkflowRun.created_at >= cursor_at)
                predicates.append(
                    or_(
                        WorkflowRun.created_at > cursor_at,
                        and_(WorkflowRun.created_at == cursor_at, WorkflowRun.id > cursor_id),
                    )
                )

            rows = session.execute(
                select(WorkflowRun.id, WorkflowRun.created_at)
                .where(*predicates)
                .order_by(WorkflowRun.created_at.asc(), WorkflowRun.id.asc())
                .limit(self._batch_size + 1)
            ).all()

            has_more = len(rows) > self._batch_size
            page_rows = rows[: self._batch_size]
            page_run_ids = [row[0] for row in page_rows]
            next_cursor = encode_keyset_cursor(page_rows[-1][1], page_rows[-1][0]) if page_rows else None

            if page_run_ids:
                active_ids = find_active_workflow_run_ids(session, tenant_id=tenant_id, run_ids=page_run_ids)
                shared_ids = find_shared_workflow_run_ids(session, tenant_id=tenant_id, run_ids=page_run_ids)
                candidate_delete_ids = [
                    run_id for run_id in page_run_ids if run_id not in active_ids and run_id not in shared_ids
                ]
                artifacts = collect_workflow_run_cleanup_artifacts(
                    session, tenant_id=tenant_id, run_ids=candidate_delete_ids
                )
            else:
                artifacts = collect_workflow_run_cleanup_artifacts(session, tenant_id=tenant_id, run_ids=())

        # 2. Delete exclusively owned storage blobs outside DB transactions before removing DB rows.
        if artifacts.exclusive_blob_keys:
            delete_storage_blobs(artifacts.exclusive_blob_keys, delete_blob=self._delete_blob)

        # 3. Execute cascade DB deletions + task audit counts + cursor checkpoint atomically in ONE DB transaction.
        retired_workspace_ids: tuple[str, ...] = ()
        with self._session_factory.begin() as session:
            locked_task = lock_active_log_deletion_task_in_session(session, task_id=task_id, claim_token=claim_token)
            if locked_task is None:
                return LogDeletionBatchResult(task=None, has_more=False)

            if page_run_ids:
                existing_run_ids = list(
                    session.scalars(
                        select(WorkflowRun.id)
                        .where(
                            WorkflowRun.tenant_id == tenant_id,
                            WorkflowRun.app_id == app_id,
                            WorkflowRun.id.in_(page_run_ids),
                        )
                        .order_by(WorkflowRun.id.asc())
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                )
                active_ids_in_tx = find_active_workflow_run_ids(session, tenant_id=tenant_id, run_ids=existing_run_ids)
                shared_ids_in_tx = find_shared_workflow_run_ids(session, tenant_id=tenant_id, run_ids=existing_run_ids)
                protected_ids = active_ids_in_tx | shared_ids_in_tx
                deletable_run_ids = [run_id for run_id in existing_run_ids if run_id not in protected_ids]
                skipped_count = len(protected_ids)
                cascade = delete_workflow_runs_in_session(
                    session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    run_ids=deletable_run_ids,
                )
                deleted_runs = cascade.deleted_runs
                retired_workspace_ids = cascade.retired_workspace_ids
            else:
                deleted_runs = 0
                skipped_count = 0

            updated_task = record_log_deletion_batch_progress_in_session(
                session,
                task_id=task_id,
                claim_token=claim_token,
                deleted_logs=deleted_runs,
                deleted_rows=deleted_runs,
                skipped=skipped_count,
                next_cursor=next_cursor,
                now=now,
                lease_duration=lease_duration,
            )
            if updated_task is None:
                session.rollback()
                return LogDeletionBatchResult(task=None, has_more=False)

        # 4. Post-commit best-effort cleanup outside DB transactions.
        if retired_workspace_ids and self._enqueue_agent_resource_collection is not None:
            try:
                self._enqueue_agent_resource_collection(tenant_id=tenant_id, workspace_ids=retired_workspace_ids)
            except Exception:
                logger.warning(
                    "Failed to enqueue Agent Workspace collection after workflow log deletion: tenant=%s app=%s",
                    tenant_id,
                    app_id,
                    exc_info=True,
                )

        if deleted_runs > 0 and artifacts.candidate_upload_file_ids and self._upload_file_reclaimer is not None:
            try:
                self._upload_file_reclaimer.delete_unreferenced_files(
                    tenant_id=tenant_id,
                    file_ids=artifacts.candidate_upload_file_ids,
                    delete_blob=self._delete_blob,
                    retry_on_contention=False,
                )
            except Exception:
                logger.warning(
                    "Post-commit UploadFile reclamation deferred after workflow log deletion: tenant=%s app=%s",
                    tenant_id,
                    app_id,
                    exc_info=True,
                )

        return LogDeletionBatchResult(task=updated_task, has_more=has_more)
