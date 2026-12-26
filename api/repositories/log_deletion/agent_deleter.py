"""SQLAlchemy chunked hard-deletion executor and bounded previewer for New Agent logs.

Deletes the Agent's own live conversations across invocation sources, including
Web App, Service API, and Explore. Studio debug sessions and host workflow runs
and node executions remain intact.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final, override

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from core.app.entities.app_invoke_entities import InvokeFrom
from domain.log_deletion import (
    AgentLogDeletionFilters,
    LogDeletionFilters,
    ensure_naive_utc_datetime,
)
from models.agent import AgentDebugConversation
from models.model import App, AppMode, Conversation, Message
from repositories.log_deletion.conversation_deleter import (
    DEFAULT_CONVERSATION_LOG_DELETION_BATCH_SIZE,
    ConversationBatchCleanupResult,
    active_agent_conversation_ids,
    build_active_conversation_exclusion_predicates,
    build_conversation_identity_predicate,
    delete_conversations_batch_in_session,
)
from repositories.log_deletion.task_repository import (
    lock_active_log_deletion_task_in_session,
    record_log_deletion_batch_progress_in_session,
    row_to_log_deletion_task_agg,
    translate_log_deletion_db_errors,
)
from repositories.log_deletion.transaction import log_deletion_transaction
from repositories.log_deletion.workflow_run_cleanup import (
    AgentResourceCollectorPort,
    decode_keyset_cursor,
    effective_log_deletion_upper_bound,
    encode_keyset_cursor,
    run_post_commit_log_deletion_cleanup,
)
from repositories.log_export_queries import execute_log_export_count
from services.log_deletion.contracts import LogDeletionBatchResult, LogDeletionPreviewResult
from services.log_deletion.errors import LogDeletionInvalidFilterAppError
from services.log_deletion.ports import LogDeletionBatchDeleter, LogDeletionPreviewer

DEFAULT_AGENT_LOG_DELETION_BATCH_SIZE: Final[int] = DEFAULT_CONVERSATION_LOG_DELETION_BATCH_SIZE


def _build_agent_conversation_predicates(
    *,
    tenant_id: str,
    app_id: str,
    filters: AgentLogDeletionFilters,
    upper_bound: datetime,
) -> list[ColumnElement[bool]]:
    """Select direct conversations for the target Agent, excluding delegated and Studio debug sessions."""
    predicates: list[ColumnElement[bool]] = [
        Conversation.app_id == app_id,
        Conversation.is_deleted.is_(False),
        Conversation.created_at >= filters.start,
        Conversation.created_at <= upper_bound,
        # Native delegation creates child conversations without a direct invocation source.
        Conversation.invoke_from.is_not(None),
        Conversation.invoke_from != InvokeFrom.DEBUGGER,
        ~exists(
            select(1)
            .select_from(AgentDebugConversation)
            .where(
                AgentDebugConversation.tenant_id == tenant_id,
                AgentDebugConversation.app_id == app_id,
                AgentDebugConversation.conversation_id == Conversation.id,
            )
        ),
        ~exists(
            select(1)
            .select_from(Message)
            .where(
                Message.conversation_id == Conversation.id,
                Message.invoke_from == InvokeFrom.DEBUGGER,
            )
        ),
    ]
    identity_predicate = build_conversation_identity_predicate(
        end_user_ids=filters.end_user_ids,
        account_ids=filters.account_ids,
    )
    if identity_predicate is not None:
        predicates.append(identity_predicate)
    return predicates


class SQLAlchemyAgentLogDeleter(LogDeletionBatchDeleter, LogDeletionPreviewer):
    """Chunked hard-deletion executor and previewer for New Agent (``AppMode.AGENT``) conversation logs.

    Only conversations owned by the Agent's own runtime ``App`` (``app_id``) are
    eligible. External workflow runs and node executions owned by host Workflow
    Apps that invoked this Agent via a workflow node are never queried or deleted.
    """

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        delete_blob: Callable[[str], None],
        enqueue_agent_resource_collection: AgentResourceCollectorPort | None = None,
        batch_size: int = DEFAULT_AGENT_LOG_DELETION_BATCH_SIZE,
    ) -> None:
        self._session_factory = session_factory
        self._delete_blob = delete_blob
        self._enqueue_agent_resource_collection = enqueue_agent_resource_collection
        self._batch_size = max(1, batch_size)

    @override
    def preview(
        self,
        *,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        now: datetime,
    ) -> LogDeletionPreviewResult:
        """Count eligible direct Agent logs as of the given UTC time, excluding active turns."""
        if not isinstance(filters, AgentLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Agent log deletion preview requires AgentLogDeletionFilters.")

        normalized_now = ensure_naive_utc_datetime(now)
        with self._session_factory() as session:
            app_mode = session.scalar(select(App.mode).where(App.id == app_id, App.tenant_id == tenant_id).limit(1))
            if app_mode != AppMode.AGENT:
                return LogDeletionPreviewResult(log_count=0, row_count=0)

            upper_bound = effective_log_deletion_upper_bound(
                dialect_name=session.get_bind().dialect.name,
                filter_before=filters.end,
                cutoff_at=min(filters.end, normalized_now),
                submitted_at=normalized_now,
            )
            predicates = _build_agent_conversation_predicates(
                tenant_id=tenant_id,
                app_id=app_id,
                filters=filters,
                upper_bound=upper_bound,
            )
            predicates.append(
                Conversation.id.not_in(
                    active_agent_conversation_ids(tenant_id=tenant_id, app_id=app_id, now=normalized_now)
                )
            )
            predicates.extend(
                build_active_conversation_exclusion_predicates(tenant_id=tenant_id, upper_bound=upper_bound)
            )

            conversations = select(Conversation.id).where(*predicates).subquery()
            messages_per_conversation = (
                select(func.count()).where(Message.conversation_id == conversations.c.id).scalar_subquery()
            )
            result = execute_log_export_count(
                session,
                select(func.count(), func.coalesce(func.sum(messages_per_conversation), 0)).select_from(conversations),
            )

        if result is None:
            return LogDeletionPreviewResult(log_count=None, row_count=None)
        conversation_count, message_count = result
        return LogDeletionPreviewResult(log_count=int(conversation_count or 0), row_count=int(message_count or 0))

    @override
    @translate_log_deletion_db_errors()
    def delete_next_batch(
        self,
        *,
        task_id: str,
        claim_token: str,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        cutoff_at: datetime,
        submitted_at: datetime,
        after_cursor: str | None,
        clock: Callable[[], datetime],
        lease_duration: timedelta,
    ) -> LogDeletionBatchResult:
        """Apply the claimed Agent filters and commit progress before attempting file cleanup.

        A stale or canceled claim skips deletion. File cleanup errors leave committed counts intact.
        """
        if not isinstance(filters, AgentLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Agent log deletion requires AgentLogDeletionFilters.")

        # 1. Read the next bounded keyset page of Agent-owned conversations outside write locks.
        batch_started_at = clock()
        upper_bound = ensure_naive_utc_datetime(min(filters.end, cutoff_at))
        with log_deletion_transaction(self._session_factory) as session:
            app_mode = session.scalar(select(App.mode).where(App.id == app_id, App.tenant_id == tenant_id).limit(1))
            if app_mode != AppMode.AGENT:
                rows: list[tuple[str, datetime]] = []
            else:
                upper_bound = effective_log_deletion_upper_bound(
                    dialect_name=session.get_bind().dialect.name,
                    filter_before=filters.end,
                    cutoff_at=cutoff_at,
                    submitted_at=submitted_at,
                )
                predicates = _build_agent_conversation_predicates(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    filters=filters,
                    upper_bound=upper_bound,
                )
                if after_cursor is not None:
                    cursor_at, cursor_id = decode_keyset_cursor(after_cursor)
                    predicates.append(Conversation.created_at >= cursor_at)
                    predicates.append(
                        or_(
                            Conversation.created_at > cursor_at,
                            and_(Conversation.created_at == cursor_at, Conversation.id > cursor_id),
                        )
                    )
                rows = list(
                    session.execute(
                        select(Conversation.id, Conversation.created_at)
                        .where(*predicates)
                        .order_by(Conversation.created_at.asc(), Conversation.id.asc())
                        .limit(self._batch_size + 1)
                    )
                    .tuples()
                    .all()
                )

        has_more = len(rows) > self._batch_size
        page_rows = rows[: self._batch_size]
        page_conversation_ids = [row[0] for row in page_rows]
        next_cursor = encode_keyset_cursor(page_rows[-1][1], page_rows[-1][0]) if page_rows else None

        cleanup = ConversationBatchCleanupResult(
            deleted_conversations=0,
            deleted_messages=0,
            skipped_conversations=0,
            exclusive_blob_keys=(),
            candidate_upload_file_ids=(),
            retired_workspace_ids=(),
        )

        # 2. Single atomic DB transaction reusing the conversation hard-deletion cascade strictly scoped to app_id.
        with log_deletion_transaction(self._session_factory) as session:
            locked_task = lock_active_log_deletion_task_in_session(session, task_id=task_id, claim_token=claim_token)
            if locked_task is None:
                return LogDeletionBatchResult(task=None, has_more=False)
            if locked_task.cancel_requested:
                return LogDeletionBatchResult(task=row_to_log_deletion_task_agg(locked_task), has_more=True)

            if page_conversation_ids:
                cleanup = delete_conversations_batch_in_session(
                    session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    conversation_ids=page_conversation_ids,
                    upper_bound=upper_bound,
                    now=batch_started_at,
                )

            updated_task = record_log_deletion_batch_progress_in_session(
                session,
                task_id=task_id,
                claim_token=claim_token,
                deleted_logs=cleanup.deleted_conversations,
                deleted_rows=cleanup.deleted_messages,
                skipped=cleanup.skipped_conversations,
                next_cursor=next_cursor,
                now=clock(),
                lease_duration=lease_duration,
                locked_row=locked_task,
            )
            if updated_task is None:
                session.rollback()
                return LogDeletionBatchResult(task=None, has_more=False)

        # Shared file IDs go to the worker only after the log checkpoint commits.
        if not cleanup.deleted_conversations:
            return LogDeletionBatchResult(task=updated_task, has_more=has_more)
        run_post_commit_log_deletion_cleanup(
            tenant_id=tenant_id,
            task_id=task_id,
            blob_keys=cleanup.exclusive_blob_keys,
            workspace_ids=cleanup.retired_workspace_ids,
            delete_blob=self._delete_blob,
            enqueue_agent_resource_collection=self._enqueue_agent_resource_collection,
        )

        return LogDeletionBatchResult(
            task=updated_task,
            has_more=has_more,
            upload_file_ids=cleanup.candidate_upload_file_ids,
            tool_file_ids=cleanup.candidate_tool_file_ids,
        )
