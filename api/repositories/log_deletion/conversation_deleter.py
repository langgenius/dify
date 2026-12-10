"""SQLAlchemy chunked hard-deletion executor and bounded previewer for Conversation app logs.

Covers ``completion``, ``chat``, ``agent-chat``, and ``advanced-chat`` apps, and
exposes reusable conversation-batch hard-deletion helpers shared by ``AgentLogDeleter``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, override

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from core.app.entities.app_invoke_entities import InvokeFrom
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from domain.log_deletion import (
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionFilters,
    ensure_naive_utc_datetime,
)
from models.agent import AgentDebugConversation
from models.enums import ConversationFromSource, MessageStatus
from models.execution_extra_content import ExecutionExtraContent
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentContextSlot,
    ExternalAgentFileLease,
    ExternalAgentInvocation,
)
from models.human_input import (
    HumanInputDelivery,
    HumanInputForm,
    HumanInputFormRecipient,
    HumanInputFormUploadFile,
    HumanInputFormUploadToken,
)
from models.human_input_v2 import HumanInputForm as HitlV2Form
from models.model import (
    App,
    AppAnnotationHitHistory,
    AppMode,
    Conversation,
    DatasetRetrieverResource,
    EndUser,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
)
from models.skill import SkillDraftFile, SkillVersion
from models.tools import ToolConversationVariables, ToolFile
from models.web import PinnedConversation, SavedMessage
from models.workflow import ConversationVariable, WorkflowPause, WorkflowRun
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.log_deletion.task_repository import (
    lock_active_log_deletion_task_in_session,
    record_log_deletion_batch_progress_in_session,
    row_to_log_deletion_task_agg,
)
from repositories.log_deletion.workflow_run_cleanup import (
    ACTIVE_WORKFLOW_RUN_STATUSES,
    AgentResourceCollectorPort,
    UploadFileReclaimerPort,
    collect_workflow_run_cleanup_artifacts,
    decode_keyset_cursor,
    delete_workflow_runs_in_session,
    deleted_rowcount,
    effective_log_deletion_upper_bound,
    encode_keyset_cursor,
    extract_upload_ids_from_payloads,
    find_active_workflow_run_ids,
    find_shared_workflow_run_ids,
    run_post_commit_log_deletion_cleanup,
)
from repositories.log_export_queries import execute_log_export_count
from services.log_deletion.contracts import LogDeletionBatchResult, LogDeletionPreviewResult
from services.log_deletion.errors import LogDeletionInvalidFilterAppError
from services.log_deletion.ports import LogDeletionBatchDeleter, LogDeletionPreviewer

DEFAULT_CONVERSATION_LOG_DELETION_BATCH_SIZE: Final[int] = 100


@dataclass(frozen=True, slots=True)
class ConversationBatchCleanupResult:
    """Exact DB deletion counts and post-commit cleanup candidates produced by one batch."""

    deleted_conversations: int
    deleted_messages: int
    skipped_conversations: int
    exclusive_blob_keys: tuple[str, ...]
    candidate_upload_file_ids: tuple[str, ...]
    retired_workspace_ids: tuple[str, ...]


def build_conversation_identity_predicate(
    *,
    tenant_id: str,
    app_id: str,
    end_user_ids: Sequence[str],
    end_user_session_ids: Sequence[str],
    account_ids: Sequence[str],
) -> ColumnElement[bool] | None:
    """Build the OR-combined identity filter predicate for ``Conversation`` queries."""
    identity_clauses: list[ColumnElement[bool]] = []
    if end_user_ids:
        identity_clauses.append(
            and_(
                Conversation.from_source == ConversationFromSource.API,
                Conversation.from_end_user_id.in_(end_user_ids),
            )
        )
    if end_user_session_ids:
        matched_end_users = select(EndUser.id).where(
            EndUser.tenant_id == tenant_id,
            EndUser.app_id == app_id,
            EndUser.session_id.in_(end_user_session_ids),
        )
        identity_clauses.append(
            and_(
                Conversation.from_source == ConversationFromSource.API,
                Conversation.from_end_user_id.in_(matched_end_users),
            )
        )
    if account_ids:
        identity_clauses.append(
            and_(
                Conversation.from_source == ConversationFromSource.CONSOLE,
                Conversation.from_account_id.in_(account_ids),
            )
        )
    if not identity_clauses:
        return None
    return or_(*identity_clauses)


def build_active_conversation_exclusion_predicates(
    *,
    tenant_id: str,
    upper_bound: datetime,
) -> list[ColumnElement[bool]]:
    """Return ``~exists(...)`` predicates excluding active or post-cutoff-message conversations."""
    return [
        ~exists(
            select(1)
            .select_from(Message)
            .where(
                Message.conversation_id == Conversation.id,
                or_(
                    Message.created_at > upper_bound,
                    Message.status == MessageStatus.PAUSED,
                ),
            )
        ),
        ~exists(
            select(1)
            .select_from(Message)
            .join(WorkflowRun, WorkflowRun.id == Message.workflow_run_id)
            .where(
                Message.conversation_id == Conversation.id,
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.status.in_(ACTIVE_WORKFLOW_RUN_STATUSES),
            )
        ),
        ~exists(
            select(1)
            .select_from(Message)
            .join(WorkflowPause, WorkflowPause.workflow_run_id == Message.workflow_run_id)
            .where(
                Message.conversation_id == Conversation.id,
                WorkflowPause.resumed_at.is_(None),
            )
        ),
        ~exists(
            select(1)
            .select_from(HumanInputForm)
            .where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.conversation_id == Conversation.id,
                HumanInputForm.status == HumanInputFormStatus.WAITING,
            )
        ),
        ~exists(
            select(1)
            .select_from(Message)
            .join(HumanInputForm, HumanInputForm.workflow_run_id == Message.workflow_run_id)
            .where(
                Message.conversation_id == Conversation.id,
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.status == HumanInputFormStatus.WAITING,
            )
        ),
        ~exists(
            select(1)
            .select_from(Message)
            .join(HitlV2Form, HitlV2Form.workflow_run_id == Message.workflow_run_id)
            .where(
                Message.conversation_id == Conversation.id,
                HitlV2Form.tenant_id == tenant_id,
                HitlV2Form.status == HumanInputFormStatus.WAITING,
            )
        ),
    ]


def _build_conversation_predicates(
    *,
    tenant_id: str,
    app_id: str,
    app_mode: AppMode,
    filters: ConversationLogDeletionFilters,
    upper_bound: datetime,
) -> list[ColumnElement[bool]]:
    predicates: list[ColumnElement[bool]] = [
        Conversation.app_id == app_id,
        Conversation.is_deleted.is_(False),
        Conversation.created_at >= filters.start,
        Conversation.created_at <= upper_bound,
    ]
    if app_mode == AppMode.COMPLETION:
        predicates.append(Conversation.mode == AppMode.COMPLETION)
    elif app_mode == AppMode.ADVANCED_CHAT:
        # Match Console log visibility: exclude debugger preview conversations.
        predicates.append(Conversation.invoke_from != InvokeFrom.DEBUGGER)

    identity_predicate = build_conversation_identity_predicate(
        tenant_id=tenant_id,
        app_id=app_id,
        end_user_ids=filters.end_user_ids,
        end_user_session_ids=filters.end_user_session_ids,
        account_ids=filters.account_ids,
    )
    if identity_predicate is not None:
        predicates.append(identity_predicate)

    if filters.annotation_status is ConversationAnnotationFilter.ANNOTATED:
        predicates.append(
            exists(select(1).select_from(MessageAnnotation).where(MessageAnnotation.conversation_id == Conversation.id))
        )
    elif filters.annotation_status is ConversationAnnotationFilter.NOT_ANNOTATED:
        predicates.append(
            ~exists(
                select(1).select_from(MessageAnnotation).where(MessageAnnotation.conversation_id == Conversation.id)
            )
        )
    return predicates


def _find_unreferenced_tool_files(
    session: Session,
    *,
    tenant_id: str,
    conversation_ids: Sequence[str],
    deletable_message_ids: Sequence[str],
) -> tuple[list[str], list[str]]:
    """Return ``(tool_file_ids, file_keys)`` owned by the conversations with zero outside references."""
    if not conversation_ids:
        return [], []

    candidate_rows = session.execute(
        select(ToolFile.id, ToolFile.file_key)
        .where(
            ToolFile.tenant_id == tenant_id,
            ToolFile.conversation_id.in_(conversation_ids),
        )
        .order_by(ToolFile.id.asc())
        .with_for_update()
    ).all()
    if not candidate_rows:
        return [], []

    candidate_ids = [row[0] for row in candidate_rows]
    shared_ids: set[str] = set()

    # 1. Preserve tool files still referenced by MessageFile rows outside the deleted messages.
    msg_file_stmt = select(MessageFile.upload_file_id).where(MessageFile.upload_file_id.in_(candidate_ids))
    if deletable_message_ids:
        msg_file_stmt = msg_file_stmt.where(MessageFile.message_id.notin_(deletable_message_ids))
    shared_ids.update(file_id for file_id in session.scalars(msg_file_stmt) if file_id is not None)

    # 2. Preserve tool files referenced by Skill draft files or published Skill version archives.
    shared_ids.update(
        file_id
        for file_id in session.scalars(
            select(SkillDraftFile.tool_file_id).where(SkillDraftFile.tool_file_id.in_(candidate_ids))
        )
        if file_id is not None
    )
    shared_ids.update(
        session.scalars(
            select(SkillVersion.archive_tool_file_id).where(SkillVersion.archive_tool_file_id.in_(candidate_ids))
        )
    )

    deletable_ids: list[str] = []
    deletable_keys: list[str] = []
    for tool_file_id, file_key in candidate_rows:
        if tool_file_id in shared_ids:
            continue
        deletable_ids.append(tool_file_id)
        if file_key:
            deletable_keys.append(file_key)
    return deletable_ids, deletable_keys


def delete_conversations_batch_in_session(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    conversation_ids: Sequence[str],
    upper_bound: datetime,
) -> ConversationBatchCleanupResult:
    """Hard-delete one bounded batch of conversations, skipping active executions and preserving shared assets.

    Caller owns the enclosing transaction and must have verified task lease
    ownership beforehand. External storage and UploadFile reclamation artifacts
    are returned for post-commit cleanup outside DB locks.
    """
    if not conversation_ids:
        return ConversationBatchCleanupResult(
            deleted_conversations=0,
            deleted_messages=0,
            skipped_conversations=0,
            exclusive_blob_keys=(),
            candidate_upload_file_ids=(),
            retired_workspace_ids=(),
        )

    # 1. Lock target live conversations in deterministic ID order.
    existing_conversation_ids = list(
        session.scalars(
            select(Conversation.id)
            .where(
                Conversation.app_id == app_id,
                Conversation.is_deleted.is_(False),
                Conversation.id.in_(conversation_ids),
            )
            .order_by(Conversation.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if not existing_conversation_ids:
        return ConversationBatchCleanupResult(
            deleted_conversations=0,
            deleted_messages=0,
            skipped_conversations=0,
            exclusive_blob_keys=(),
            candidate_upload_file_ids=(),
            retired_workspace_ids=(),
        )

    # 2. Load messages and lock linked workflow runs before evaluating active/post-cutoff state.
    msg_rows = session.execute(
        select(
            Message.id,
            Message.conversation_id,
            Message.workflow_run_id,
            Message.created_at,
            Message.status,
        ).where(Message.conversation_id.in_(existing_conversation_ids))
    ).all()
    message_ids_by_conv: dict[str, list[str]] = {cid: [] for cid in existing_conversation_ids}
    run_ids_by_conv: dict[str, set[str]] = {cid: set() for cid in existing_conversation_ids}
    skipped_by_message_guard: set[str] = set()
    all_linked_run_ids_set: set[str] = set()
    for msg_id, conv_id, run_id, msg_created_at, msg_status in msg_rows:
        message_ids_by_conv[conv_id].append(msg_id)
        if ensure_naive_utc_datetime(msg_created_at) > upper_bound or msg_status == MessageStatus.PAUSED:
            skipped_by_message_guard.add(conv_id)
        if run_id is not None:
            run_ids_by_conv[conv_id].add(run_id)
            all_linked_run_ids_set.add(run_id)

    locked_linked_run_ids: list[str] = []
    if all_linked_run_ids_set:
        locked_linked_run_ids = list(
            session.scalars(
                select(WorkflowRun.id)
                .where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.id.in_(sorted(all_linked_run_ids_set)),
                )
                .order_by(WorkflowRun.id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    # 3. Skip any conversation with post-cutoff/paused messages, an active workflow run, open pause, or WAITING HITL.
    active_run_ids = find_active_workflow_run_ids(session, tenant_id=tenant_id, run_ids=sorted(all_linked_run_ids_set))
    active_conversation_ids: set[str] = set(skipped_by_message_guard)
    active_conversation_ids.update(
        conv_id for conv_id, rids in run_ids_by_conv.items() if rids.intersection(active_run_ids)
    )
    active_conversation_ids.update(
        conv_id
        for conv_id in session.scalars(
            select(HumanInputForm.conversation_id).where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.conversation_id.in_(existing_conversation_ids),
                HumanInputForm.status == HumanInputFormStatus.WAITING,
            )
        )
        if conv_id is not None
    )

    deletable_conversation_ids = [cid for cid in existing_conversation_ids if cid not in active_conversation_ids]
    skipped_conversations = len(active_conversation_ids)
    if not deletable_conversation_ids:
        return ConversationBatchCleanupResult(
            deleted_conversations=0,
            deleted_messages=0,
            skipped_conversations=skipped_conversations,
            exclusive_blob_keys=(),
            candidate_upload_file_ids=(),
            retired_workspace_ids=(),
        )

    deletable_message_ids = [msg_id for cid in deletable_conversation_ids for msg_id in message_ids_by_conv[cid]]
    locked_linked_run_set = set(locked_linked_run_ids)
    candidate_linked_run_ids = sorted(
        {
            run_id
            for cid in deletable_conversation_ids
            for run_id in run_ids_by_conv[cid]
            if run_id in locked_linked_run_set
        }
    )

    # 4. Partition linked workflow runs into exclusive (hard-delete) vs shared (preserve).
    shared_run_ids = find_shared_workflow_run_ids(
        session,
        tenant_id=tenant_id,
        run_ids=candidate_linked_run_ids,
        ignored_message_ids=deletable_message_ids,
        check_workflow_app_logs=True,
    )
    exclusive_run_ids = [run_id for run_id in candidate_linked_run_ids if run_id not in shared_run_ids]

    # 5. Collect post-commit cleanup artifacts strictly for deletable conversations, messages, and exclusive runs.
    blob_keys: set[str] = set()
    candidate_upload_ids: set[str] = set()

    run_artifacts = collect_workflow_run_cleanup_artifacts(session, tenant_id=tenant_id, run_ids=exclusive_run_ids)
    blob_keys.update(run_artifacts.exclusive_blob_keys)
    candidate_upload_ids.update(run_artifacts.candidate_upload_file_ids)

    conv_payload_rows = session.execute(
        select(Conversation._inputs, Conversation.introduction, Conversation.system_instruction).where(
            Conversation.id.in_(deletable_conversation_ids)
        )
    ).all()
    candidate_upload_ids.update(extract_upload_ids_from_payloads([value for row in conv_payload_rows for value in row]))

    conv_var_payloads = list(
        session.scalars(
            select(ConversationVariable.data).where(
                ConversationVariable.app_id == app_id,
                ConversationVariable.conversation_id.in_(deletable_conversation_ids),
            )
        )
    )
    tool_var_payloads = list(
        session.scalars(
            select(ToolConversationVariables.variables_str).where(
                ToolConversationVariables.tenant_id == tenant_id,
                ToolConversationVariables.conversation_id.in_(deletable_conversation_ids),
            )
        )
    )
    candidate_upload_ids.update(extract_upload_ids_from_payloads([*conv_var_payloads, *tool_var_payloads]))

    if deletable_message_ids:
        msg_payload_rows = session.execute(
            select(Message._inputs, Message.message, Message.answer).where(Message.id.in_(deletable_message_ids))
        ).all()
        candidate_upload_ids.update(
            extract_upload_ids_from_payloads([value for row in msg_payload_rows for value in row])
        )
        candidate_upload_ids.update(
            file_id
            for file_id in session.scalars(
                select(MessageFile.upload_file_id).where(
                    MessageFile.message_id.in_(deletable_message_ids),
                    MessageFile.upload_file_id.is_not(None),
                )
            )
            if file_id is not None
        )
        thought_payload_rows = session.execute(
            select(
                MessageAgentThought.tool_input,
                MessageAgentThought.observation,
                MessageAgentThought.message_files,
            ).where(MessageAgentThought.message_id.in_(deletable_message_ids))
        ).all()
        candidate_upload_ids.update(
            extract_upload_ids_from_payloads([value for row in thought_payload_rows for value in row])
        )

    # Conversation-linked legacy HITL forms (excluding any belonging to a preserved shared workflow run).
    conv_hitl_stmt = (
        select(
            HumanInputForm.id,
            HumanInputForm.form_definition,
            HumanInputForm.rendered_content,
            HumanInputForm.submitted_data,
        )
        .where(
            HumanInputForm.tenant_id == tenant_id,
            HumanInputForm.conversation_id.in_(deletable_conversation_ids),
        )
        .order_by(HumanInputForm.id.asc())
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if shared_run_ids:
        conv_hitl_stmt = conv_hitl_stmt.where(
            or_(HumanInputForm.workflow_run_id.is_(None), HumanInputForm.workflow_run_id.notin_(shared_run_ids))
        )
    conv_hitl_rows = session.execute(conv_hitl_stmt).all()
    conv_hitl_form_ids = [row[0] for row in conv_hitl_rows]
    candidate_upload_ids.update(
        extract_upload_ids_from_payloads([value for row in conv_hitl_rows for value in row[1:]])
    )
    if conv_hitl_form_ids:
        candidate_upload_ids.update(
            session.scalars(
                select(HumanInputFormUploadFile.upload_file_id).where(
                    HumanInputFormUploadFile.tenant_id == tenant_id,
                    HumanInputFormUploadFile.form_id.in_(conv_hitl_form_ids),
                )
            )
        )

    # Message-linked external agent invocations (excluding preserved shared workflow runs).
    msg_invocation_ids: list[str] = []
    if deletable_message_ids:
        inv_stmt = select(ExternalAgentInvocation.id).where(
            ExternalAgentInvocation.tenant_id == tenant_id,
            ExternalAgentInvocation.message_id.in_(deletable_message_ids),
        )
        if shared_run_ids:
            inv_stmt = inv_stmt.where(
                or_(
                    ExternalAgentInvocation.workflow_run_id.is_(None),
                    ExternalAgentInvocation.workflow_run_id.notin_(shared_run_ids),
                )
            )
        msg_invocation_ids = list(session.scalars(inv_stmt))
    if msg_invocation_ids:
        lease_rows = session.execute(
            select(
                ExternalAgentFileLease.id,
                ExternalAgentFileLease.file_id,
                ExternalAgentFileLease.temporary_copy,
                ExternalAgentFileLease.storage_key,
            ).where(
                ExternalAgentFileLease.tenant_id == tenant_id,
                ExternalAgentFileLease.invocation_id.in_(msg_invocation_ids),
            )
        ).all()
        lease_ids = [row[0] for row in lease_rows]
        candidate_temp_keys: set[str] = set()
        for _lease_id, file_id, temporary_copy, storage_key in lease_rows:
            if file_id:
                candidate_upload_ids.add(file_id)
            if temporary_copy and storage_key:
                candidate_temp_keys.add(storage_key)
        if candidate_temp_keys:
            shared_temp_keys = set(
                session.scalars(
                    select(ExternalAgentFileLease.storage_key).where(
                        ExternalAgentFileLease.tenant_id == tenant_id,
                        ExternalAgentFileLease.storage_key.in_(candidate_temp_keys),
                        ExternalAgentFileLease.id.notin_(lease_ids),
                    )
                )
            )
            blob_keys.update(key for key in candidate_temp_keys if key not in shared_temp_keys)

    # Unreferenced ToolFile rows owned by these conversations.
    deletable_tool_file_ids, deletable_tool_file_keys = _find_unreferenced_tool_files(
        session,
        tenant_id=tenant_id,
        conversation_ids=deletable_conversation_ids,
        deletable_message_ids=deletable_message_ids,
    )
    blob_keys.update(deletable_tool_file_keys)

    # 6. Detach application-level annotations (preserve rows, clear conversation/message FKs).
    annotation_filter: ColumnElement[bool] = MessageAnnotation.conversation_id.in_(deletable_conversation_ids)
    if deletable_message_ids:
        annotation_filter = or_(annotation_filter, MessageAnnotation.message_id.in_(deletable_message_ids))
    session.execute(
        update(MessageAnnotation)
        .where(MessageAnnotation.app_id == app_id, annotation_filter)
        .values(conversation_id=None, message_id=None)
    )

    # 7. Retire CONVERSATION-owned Agent Workspaces before removing conversations.
    retired_workspace_ids: list[str] = AgentWorkspaceRepository(session=session).retire_all_for_conversations(
        tenant_id=tenant_id,
        app_id=app_id,
        conversation_ids=deletable_conversation_ids,
    )

    # 8. Hard-delete message-dependent records.
    if deletable_message_ids:
        session.execute(
            delete(AppAnnotationHitHistory).where(
                AppAnnotationHitHistory.app_id == app_id,
                AppAnnotationHitHistory.message_id.in_(deletable_message_ids),
            )
        )
        session.execute(
            delete(DatasetRetrieverResource).where(DatasetRetrieverResource.message_id.in_(deletable_message_ids))
        )
        extra_content_stmt = delete(ExecutionExtraContent).where(
            ExecutionExtraContent.message_id.in_(deletable_message_ids)
        )
        if shared_run_ids:
            extra_content_stmt = extra_content_stmt.where(ExecutionExtraContent.workflow_run_id.notin_(shared_run_ids))
        session.execute(extra_content_stmt)

        if msg_invocation_ids:
            session.execute(
                update(ExternalAgentContextSlot)
                .where(
                    ExternalAgentContextSlot.tenant_id == tenant_id,
                    ExternalAgentContextSlot.reserved_invocation_id.in_(msg_invocation_ids),
                )
                .values(reserved_invocation_id=None)
            )
            session.execute(
                delete(ExternalAgentCommand).where(
                    ExternalAgentCommand.tenant_id == tenant_id,
                    ExternalAgentCommand.invocation_id.in_(msg_invocation_ids),
                )
            )
            session.execute(
                delete(ExternalAgentFileLease).where(
                    ExternalAgentFileLease.tenant_id == tenant_id,
                    ExternalAgentFileLease.invocation_id.in_(msg_invocation_ids),
                )
            )
            session.execute(
                delete(ExternalAgentInvocation).where(
                    ExternalAgentInvocation.tenant_id == tenant_id,
                    ExternalAgentInvocation.id.in_(msg_invocation_ids),
                )
            )

        session.execute(delete(MessageAgentThought).where(MessageAgentThought.message_id.in_(deletable_message_ids)))
        session.execute(delete(MessageChain).where(MessageChain.message_id.in_(deletable_message_ids)))
        session.execute(delete(MessageFile).where(MessageFile.message_id.in_(deletable_message_ids)))
        session.execute(
            delete(SavedMessage).where(
                SavedMessage.app_id == app_id,
                SavedMessage.message_id.in_(deletable_message_ids),
            )
        )

    # 9. Hard-delete conversation-dependent records.
    session.execute(
        delete(ExternalAgentContextSlot).where(
            ExternalAgentContextSlot.tenant_id == tenant_id,
            ExternalAgentContextSlot.app_id == app_id,
            ExternalAgentContextSlot.conversation_id.in_(deletable_conversation_ids),
        )
    )
    feedback_filter: ColumnElement[bool] = MessageFeedback.conversation_id.in_(deletable_conversation_ids)
    if deletable_message_ids:
        feedback_filter = or_(feedback_filter, MessageFeedback.message_id.in_(deletable_message_ids))
    session.execute(delete(MessageFeedback).where(MessageFeedback.app_id == app_id, feedback_filter))
    session.execute(
        delete(ToolConversationVariables).where(
            ToolConversationVariables.tenant_id == tenant_id,
            ToolConversationVariables.conversation_id.in_(deletable_conversation_ids),
        )
    )
    session.execute(
        delete(ConversationVariable).where(
            ConversationVariable.app_id == app_id,
            ConversationVariable.conversation_id.in_(deletable_conversation_ids),
        )
    )
    if deletable_tool_file_ids:
        session.execute(
            delete(ToolFile).where(
                ToolFile.tenant_id == tenant_id,
                ToolFile.id.in_(deletable_tool_file_ids),
            )
        )
    if conv_hitl_form_ids:
        session.execute(
            delete(HumanInputFormUploadFile).where(
                HumanInputFormUploadFile.tenant_id == tenant_id,
                HumanInputFormUploadFile.form_id.in_(conv_hitl_form_ids),
            )
        )
        session.execute(
            delete(HumanInputFormUploadToken).where(
                HumanInputFormUploadToken.form_id.in_(conv_hitl_form_ids),
            )
        )
        session.execute(
            delete(HumanInputFormRecipient).where(
                HumanInputFormRecipient.form_id.in_(conv_hitl_form_ids),
            )
        )
        session.execute(
            delete(HumanInputDelivery).where(
                HumanInputDelivery.form_id.in_(conv_hitl_form_ids),
            )
        )
        session.execute(
            delete(HumanInputForm).where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.id.in_(conv_hitl_form_ids),
            )
        )
    session.execute(
        delete(PinnedConversation).where(
            PinnedConversation.app_id == app_id,
            PinnedConversation.conversation_id.in_(deletable_conversation_ids),
        )
    )
    session.execute(
        delete(AgentDebugConversation).where(
            AgentDebugConversation.tenant_id == tenant_id,
            AgentDebugConversation.app_id == app_id,
            AgentDebugConversation.conversation_id.in_(deletable_conversation_ids),
        )
    )

    # 10. Hard-delete messages before conversations to satisfy messages.conversation_id -> conversations.id FK.
    msg_result = session.execute(delete(Message).where(Message.conversation_id.in_(deletable_conversation_ids)))
    deleted_messages = deleted_rowcount(msg_result)
    conv_result = session.execute(
        delete(Conversation).where(
            Conversation.app_id == app_id,
            Conversation.id.in_(deletable_conversation_ids),
        )
    )
    deleted_conversations = deleted_rowcount(conv_result)

    # 11. Hard-delete exclusive linked Chatflow workflow runs and all their dependent rows.
    if exclusive_run_ids:
        run_cascade = delete_workflow_runs_in_session(
            session,
            tenant_id=tenant_id,
            app_id=app_id,
            run_ids=exclusive_run_ids,
        )
        retired_workspace_ids.extend(run_cascade.retired_workspace_ids)

    return ConversationBatchCleanupResult(
        deleted_conversations=deleted_conversations,
        deleted_messages=deleted_messages,
        skipped_conversations=skipped_conversations,
        exclusive_blob_keys=tuple(sorted(blob_keys)),
        candidate_upload_file_ids=tuple(sorted(candidate_upload_ids)),
        retired_workspace_ids=tuple(dict.fromkeys(retired_workspace_ids)),
    )


class SQLAlchemyConversationLogDeleter(LogDeletionBatchDeleter, LogDeletionPreviewer):
    """Chunked GDPR-compliant hard-deletion executor and bounded previewer for conversation app logs."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        delete_blob: Callable[[str], None],
        upload_file_reclaimer: UploadFileReclaimerPort | None = None,
        enqueue_agent_resource_collection: AgentResourceCollectorPort | None = None,
        batch_size: int = DEFAULT_CONVERSATION_LOG_DELETION_BATCH_SIZE,
    ) -> None:
        self._session_factory = session_factory
        self._delete_blob = delete_blob
        self._upload_file_reclaimer = upload_file_reclaimer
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
        if not isinstance(filters, ConversationLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError(
                "Conversation log deletion preview requires ConversationLogDeletionFilters."
            )

        normalized_now = ensure_naive_utc_datetime(now)
        with self._session_factory() as session:
            app_mode = session.scalar(select(App.mode).where(App.id == app_id, App.tenant_id == tenant_id).limit(1))
            if app_mode is None:
                return LogDeletionPreviewResult(log_count=0, row_count=0)

            upper_bound = effective_log_deletion_upper_bound(
                dialect_name=session.get_bind().dialect.name,
                filter_before=filters.end,
                cutoff_at=min(filters.end, normalized_now),
                submitted_at=normalized_now,
            )
            predicates = _build_conversation_predicates(
                tenant_id=tenant_id,
                app_id=app_id,
                app_mode=app_mode,
                filters=filters,
                upper_bound=upper_bound,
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
        now: datetime,
        lease_duration: timedelta,
    ) -> LogDeletionBatchResult:
        if not isinstance(filters, ConversationLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Conversation log deletion requires ConversationLogDeletionFilters.")

        # 1. Read the next bounded keyset page outside write locks (zero external storage I/O before commit).
        upper_bound = ensure_naive_utc_datetime(min(filters.end, cutoff_at))
        with self._session_factory() as session:
            app_mode = session.scalar(select(App.mode).where(App.id == app_id, App.tenant_id == tenant_id).limit(1))
            if app_mode is None:
                rows: list[tuple[str, datetime]] = []
            else:
                upper_bound = effective_log_deletion_upper_bound(
                    dialect_name=session.get_bind().dialect.name,
                    filter_before=filters.end,
                    cutoff_at=cutoff_at,
                    submitted_at=submitted_at,
                )
                predicates = _build_conversation_predicates(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    app_mode=app_mode,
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

        # 2. Single atomic DB transaction: verify lease & cancel state under FOR UPDATE + populate_existing,
        #    hard-delete eligible conversations + dependent records + exclusive workflow runs,
        #    and persist audit counters + cursor together on the locked task row.
        with self._session_factory.begin() as session:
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
                )

            updated_task = record_log_deletion_batch_progress_in_session(
                session,
                task_id=task_id,
                claim_token=claim_token,
                deleted_logs=cleanup.deleted_conversations,
                deleted_rows=cleanup.deleted_messages,
                skipped=cleanup.skipped_conversations,
                next_cursor=next_cursor,
                now=now,
                lease_duration=lease_duration,
                locked_row=locked_task,
            )
            if updated_task is None:
                session.rollback()
                return LogDeletionBatchResult(task=None, has_more=False)

        # 3. Post-commit external storage, workspace, and UploadFile reclamation outside DB locks.
        if cleanup.deleted_conversations > 0 and (
            cleanup.exclusive_blob_keys or cleanup.candidate_upload_file_ids or cleanup.retired_workspace_ids
        ):
            run_post_commit_log_deletion_cleanup(
                tenant_id=tenant_id,
                task_id=task_id,
                blob_keys=cleanup.exclusive_blob_keys,
                upload_file_ids=cleanup.candidate_upload_file_ids,
                workspace_ids=cleanup.retired_workspace_ids,
                delete_blob=self._delete_blob,
                upload_file_reclaimer=self._upload_file_reclaimer,
                enqueue_agent_resource_collection=self._enqueue_agent_resource_collection,
            )

        return LogDeletionBatchResult(task=updated_task, has_more=has_more)
