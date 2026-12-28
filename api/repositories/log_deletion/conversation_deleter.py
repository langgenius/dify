"""SQLAlchemy chunked hard-deletion executor and bounded previewer for Conversation app logs.

Covers ``completion``, ``chat``, ``agent-chat``, and ``advanced-chat`` apps, and
exposes reusable conversation-batch hard-deletion helpers shared by ``AgentLogDeleter``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, override

from sqlalchemy import Select, String, and_, delete, exists, func, or_, select, tuple_, update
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
from graphon.file import FileTransferMethod, FileType
from models.agent import AgentDebugConversation
from models.agent_call import AgentCallParentRun
from models.enums import ConversationFromSource, MessageFileBelongsTo, MessageStatus
from models.execution_extra_content import ExecutionExtraContent, HumanInputContent
from models.human_input import (
    HumanInputDelivery,
    HumanInputForm,
    HumanInputFormRecipient,
    HumanInputFormUploadFile,
    HumanInputFormUploadToken,
)
from models.human_input_v2 import HumanInputForm as HitlV2Form
from models.installed_app_connection import InstalledAppConnectionConfiguration
from models.model import (
    App,
    AppAnnotationHitHistory,
    AppMode,
    Conversation,
    DatasetRetrieverResource,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
)
from models.tools import ToolConversationVariables, ToolFile
from models.web import PinnedConversation, SavedMessage
from models.workflow import ConversationVariable, WorkflowPause, WorkflowRun
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from repositories.log_deletion.task_repository import (
    lock_active_log_deletion_task_in_session,
    record_log_deletion_batch_progress_in_session,
    row_to_log_deletion_task_agg,
    translate_log_deletion_db_errors,
)
from repositories.log_deletion.transaction import log_deletion_transaction
from repositories.log_deletion.workflow_run_cleanup import (
    ACTIVE_WORKFLOW_RUN_STATUSES,
    AgentResourceCollectorPort,
    collect_payload_upload_ids,
    collect_workflow_run_cleanup_artifacts,
    decode_keyset_cursor,
    delete_workflow_runs_in_session,
    deleted_rowcount,
    effective_log_deletion_upper_bound,
    encode_keyset_cursor,
    find_active_workflow_run_ids,
    find_shared_workflow_run_ids,
    id_batches,
    run_post_commit_log_deletion_cleanup,
)
from repositories.log_export_queries import execute_log_export_count
from services.agent_calls.contracts import ParentSurface
from services.external_agents.retention import ExternalDeletionKind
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
    candidate_tool_file_ids: tuple[str, ...] = ()


def build_conversation_identity_predicate(
    *,
    end_user_ids: Sequence[str],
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


def active_agent_conversation_ids(*, tenant_id: str, app_id: str, now: datetime) -> Select[tuple[str | None]]:
    """Select non-null conversation IDs with open Agent App turns at the supplied UTC time."""
    parent = AgentCallParentRun
    return select(parent.conversation_id).where(
        parent.tenant_id == tenant_id,
        parent.app_id == app_id,
        parent.surface == ParentSurface.AGENT_APP,
        parent.parent_call_id.is_(None),
        parent.conversation_id.is_not(None),
        parent.closed_at.is_(None),
        parent.deadline_at > now,
    )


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
        end_user_ids=filters.end_user_ids,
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


def _lock_conversation_forms(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    conversation_ids: Sequence[str],
    unshared_run_ids: set[str],
    message_ids: Select[tuple[str]],
    agent_conversation_ids: Sequence[str],
) -> list[str]:
    """Lock forms for the caller's deletable batch and return their IDs for cleanup.

    Keep each lookup on the run/node index or the form primary key. A conversation
    ID alone cannot locate a runless form efficiently. Leave unlinked forms intact.
    The caller owns the transaction and rolls it back on query or lock failure.
    """
    if not unshared_run_ids and not agent_conversation_ids:
        return []

    forms = (
        select(HumanInputForm.id)
        .where(
            HumanInputForm.tenant_id == tenant_id,
            HumanInputForm.app_id == app_id,
            HumanInputForm.conversation_id.in_(conversation_ids),
        )
        .order_by(HumanInputForm.id)
        .with_for_update()
    )
    runless = forms.where(HumanInputForm.workflow_run_id.is_(None))
    form_ids: list[str] = []
    linked_ids: set[str] = set()
    for batch in id_batches(sorted(unshared_run_ids)):
        form_ids.extend(session.scalars(forms.where(HumanInputForm.workflow_run_id.in_(batch))))
        # A Chatflow message can still identify a form that has no run ID of its own.
        linked_ids.update(
            session.scalars(
                select(HumanInputContent.form_id).where(
                    HumanInputContent.workflow_run_id.in_(batch),
                    HumanInputContent.message_id.in_(message_ids),
                    HumanInputContent.form_id.is_not(None),
                )
            )
        )
    for batch in id_batches(sorted(linked_ids.difference(form_ids))):
        form_ids.extend(session.scalars(runless.where(HumanInputForm.id.in_(batch))))
    if agent_conversation_ids:
        # Legacy Agent ask_human stored the message UUID as a text node ID. Keep the indexed node_id uncast.
        agent_message_ids = select(Message.id.cast(String)).where(Message.conversation_id.in_(agent_conversation_ids))
        form_ids.extend(session.scalars(runless.where(HumanInputForm.node_id.in_(agent_message_ids))))
    return form_ids


def delete_conversations_batch_in_session(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    conversation_ids: Sequence[str],
    upper_bound: datetime,
    now: datetime,
) -> ConversationBatchCleanupResult:
    """Hard-delete one bounded batch of conversations, skipping active executions and preserving shared assets.

    Caller owns the transaction and must have verified task lease ownership.
    Use the UTC batch time for open Agent turns and the historical cutoff for messages.
    Remove only the owning member's connection choices for deleted Explore Chatflow conversations.
    Return counts and file candidates for post-commit checks against surviving owners.
    A rollback leaves files untouched.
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
    conversation_modes: dict[str, AppMode] = {}
    explore_accounts: dict[str, str] = {}
    for cid, mode, account_id, is_explore in session.execute(
        select(
            Conversation.id,
            Conversation.mode,
            Conversation.from_account_id,
            Conversation.invoke_from == InvokeFrom.EXPLORE,
        )
        .where(
            Conversation.app_id == app_id,
            Conversation.is_deleted.is_(False),
            Conversation.id.in_(conversation_ids),
        )
        .order_by(Conversation.id.asc())
        .with_for_update()
        .execution_options(populate_existing=True)
    ):
        conversation_modes[cid] = mode
        if mode == AppMode.ADVANCED_CHAT and is_explore and account_id is not None:
            explore_accounts[cid] = account_id

    existing_conversation_ids = list(conversation_modes)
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
    messages = select(
        Message.id,
        Message.conversation_id,
        Message.workflow_run_id,
        Message.created_at,
        Message.status,
    ).where(Message.conversation_id.in_(existing_conversation_ids))
    conversations_with_messages: set[str] = set()
    agent_message_ids: dict[str, list[str]] = {
        cid: [] for cid, mode in conversation_modes.items() if mode == AppMode.AGENT
    }
    run_ids_by_conv: dict[str, set[str]] = {cid: set() for cid in existing_conversation_ids}
    skipped_by_message_guard: set[str] = set()
    with session.execute(messages.execution_options(yield_per=64)) as msg_rows:
        for msg_id, conv_id, run_id, msg_created_at, msg_status in msg_rows:
            conversations_with_messages.add(conv_id)
            if conv_id in agent_message_ids:
                agent_message_ids[conv_id].append(msg_id)
            if ensure_naive_utc_datetime(msg_created_at) > upper_bound or msg_status == MessageStatus.PAUSED:
                skipped_by_message_guard.add(conv_id)
            if run_id is not None:
                run_ids_by_conv[conv_id].add(run_id)

    # Take every run lock in global ID order before checking any chunk for active work.
    all_run_ids = sorted({run_id for ids in run_ids_by_conv.values() for run_id in ids})
    locked_linked_run_ids: list[str] = []
    for batch in id_batches(all_run_ids):
        locked_linked_run_ids.extend(
            session.scalars(
                select(WorkflowRun.id)
                .where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.id.in_(batch),
                )
                .order_by(WorkflowRun.id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    # 3. Skip the entire conversation if a message, execution or pending form still needs it.
    active_run_ids: set[str] = set()
    for batch in id_batches(all_run_ids):
        active_run_ids.update(find_active_workflow_run_ids(session, tenant_id=tenant_id, run_ids=batch))
    active_conversation_ids: set[str] = set(skipped_by_message_guard)
    # Resolve only this batch's Agent turns by primary key, without rescanning the app's call history.
    root_ids = (
        agent_app_call_root_id(app_id, message_id)
        for cid, ids in agent_message_ids.items()
        if cid not in skipped_by_message_guard
        for message_id in ids
    )
    for batch in id_batches(root_ids):
        active_turns = active_agent_conversation_ids(tenant_id=tenant_id, app_id=app_id, now=now).where(
            AgentCallParentRun.id.in_(batch),
            AgentCallParentRun.conversation_id.in_(existing_conversation_ids),
        )
        active_conversation_ids.update(cid for cid in session.scalars(active_turns) if cid is not None)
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

    # All message-dependent queries run before the parent messages are deleted.
    has_messages = not conversations_with_messages.isdisjoint(deletable_conversation_ids)
    message_scope = Message.conversation_id.in_(deletable_conversation_ids)
    deletable_message_ids = select(Message.id).where(message_scope)

    # 4. Partition linked workflow runs into exclusive (hard-delete) vs shared (preserve).
    # Conversation forms can outlive their run row. Check all message links, but only cascade locked runs.
    linked_run_ids = {run_id for cid in deletable_conversation_ids for run_id in run_ids_by_conv[cid]}
    shared_run_ids: set[str] = set()
    for batch in id_batches(sorted(linked_run_ids)):
        shared_run_ids.update(
            find_shared_workflow_run_ids(
                session,
                tenant_id=tenant_id,
                run_ids=batch,
                ignored_conversation_ids=deletable_conversation_ids,
                check_workflow_app_logs=True,
            )
        )
    unshared_run_ids = linked_run_ids - shared_run_ids
    exclusive_run_ids = [run_id for run_id in locked_linked_run_ids if run_id in unshared_run_ids]

    # 5. Collect post-commit cleanup artifacts strictly for deletable conversations, messages, and exclusive runs.
    blob_keys: set[str] = set()
    candidate_upload_ids: set[str] = set()

    run_artifacts = collect_workflow_run_cleanup_artifacts(session, tenant_id=tenant_id, run_ids=exclusive_run_ids)
    blob_keys.update(run_artifacts.exclusive_blob_keys)
    candidate_upload_ids.update(run_artifacts.candidate_upload_file_ids)

    # A copied URL in chat text does not establish ownership of the linked file.
    candidate_upload_ids.update(
        collect_payload_upload_ids(
            session,
            select(Conversation._inputs).where(Conversation.id.in_(deletable_conversation_ids)),
            select(ConversationVariable.data).where(
                ConversationVariable.app_id == app_id,
                ConversationVariable.conversation_id.in_(deletable_conversation_ids),
            ),
            select(ToolConversationVariables.variables_str).where(
                ToolConversationVariables.tenant_id == tenant_id,
                ToolConversationVariables.conversation_id.in_(deletable_conversation_ids),
            ),
        )
    )
    if has_messages:
        candidate_upload_ids.update(
            collect_payload_upload_ids(
                session,
                select(Message._inputs).where(message_scope),
                select(
                    MessageAgentThought.tool_input,
                    MessageAgentThought.observation,
                    MessageAgentThought.message_files,
                ).where(MessageAgentThought.message_id.in_(deletable_message_ids)),
            )
        )
        candidate_upload_ids.update(
            file_id
            for file_id in session.scalars(
                select(MessageFile.upload_file_id).where(
                    MessageFile.message_id.in_(deletable_message_ids),
                    MessageFile.upload_file_id.is_not(None),
                    MessageFile.transfer_method != FileTransferMethod.TOOL_FILE,
                )
            )
            if file_id is not None
        )

    conv_hitl_form_ids = _lock_conversation_forms(
        session,
        tenant_id=tenant_id,
        app_id=app_id,
        conversation_ids=deletable_conversation_ids,
        unshared_run_ids=unshared_run_ids,
        message_ids=deletable_message_ids,
        agent_conversation_ids=[cid for cid in deletable_conversation_ids if agent_message_ids.get(cid)],
    )
    for form_ids in id_batches(conv_hitl_form_ids):
        candidate_upload_ids.update(
            collect_payload_upload_ids(
                session,
                select(
                    HumanInputForm.form_definition, HumanInputForm.rendered_content, HumanInputForm.submitted_data
                ).where(HumanInputForm.tenant_id == tenant_id, HumanInputForm.id.in_(form_ids)),
            )
        )
        candidate_upload_ids.update(
            session.scalars(
                select(HumanInputFormUploadFile.upload_file_id).where(
                    HumanInputFormUploadFile.tenant_id == tenant_id,
                    HumanInputFormUploadFile.form_id.in_(form_ids),
                )
            )
        )

    conversation_files = select(ToolFile.id).where(
        ToolFile.tenant_id == tenant_id,
        ToolFile.conversation_id.in_(deletable_conversation_ids),
    )
    # BaseAppRunner saves model images without a conversation ID. Match its exact attachment
    # format so that tool outputs linking to existing files do not establish ownership.
    model_conversation_ids = [
        cid
        for cid in deletable_conversation_ids
        if cid in conversations_with_messages
        and conversation_modes[cid] in (AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.COMPLETION)
    ]
    if model_conversation_ids:
        model_message_ids = select(Message.id).where(Message.conversation_id.in_(model_conversation_ids))
        model_images = (
            select(ToolFile.id)
            .join(MessageFile, MessageFile.upload_file_id == ToolFile.id)
            .where(
                MessageFile.message_id.in_(model_message_ids),
                MessageFile.belongs_to == MessageFileBelongsTo.ASSISTANT,
                MessageFile.transfer_method == FileTransferMethod.TOOL_FILE,
                MessageFile.type == FileType.IMAGE,
                MessageFile.url == "/files/tools/" + ToolFile.id.cast(String),
                ToolFile.tenant_id == tenant_id,
                ToolFile.user_id == MessageFile.created_by,
                ToolFile.conversation_id.is_(None),
            )
        )
        candidate_tool_file_ids = tuple(session.scalars(conversation_files.union(model_images)))
    else:
        candidate_tool_file_ids = tuple(session.scalars(conversation_files))

    # 6. Detach application-level annotations (preserve rows, clear conversation/message FKs).
    # Keep conversation and message lookups separate so both indexes remain usable.
    detach = (
        update(MessageAnnotation)
        .where(MessageAnnotation.app_id == app_id)
        .values(conversation_id=None, message_id=None)
    )
    session.execute(detach.where(MessageAnnotation.conversation_id.in_(deletable_conversation_ids)))
    if has_messages:
        session.execute(
            detach.where(MessageAnnotation.message_id.in_(deletable_message_ids)).execution_options(
                synchronize_session=False
            )
        )

    # 7. Retire CONVERSATION-owned Agent Workspaces before removing conversations.
    retired_workspace_ids: list[str] = AgentWorkspaceRepository(session=session).retire_all_for_conversations(
        tenant_id=tenant_id,
        app_id=app_id,
        conversation_ids=deletable_conversation_ids,
    )

    # 8. Hard-delete message-dependent records.
    if has_messages:
        message_content = ExecutionExtraContent.message_id.in_(deletable_message_ids)
        delete_content = (
            delete(ExecutionExtraContent).where(message_content).execution_options(synchronize_session=False)
        )
        if shared_run_ids:
            # Splitting NOT IN across deletes would remove runs protected by another chunk.
            content_runs = session.scalars(
                select(ExecutionExtraContent.workflow_run_id).where(message_content).distinct()
            )
            for batch in id_batches(sorted(set(content_runs) - shared_run_ids)):
                session.execute(delete_content.where(ExecutionExtraContent.workflow_run_id.in_(batch)))
        else:
            session.execute(delete_content)

        # ORM synchronization would fetch affected primary keys back into the worker for these subqueries.
        for statement in (
            delete(AppAnnotationHitHistory).where(
                AppAnnotationHitHistory.app_id == app_id,
                AppAnnotationHitHistory.message_id.in_(deletable_message_ids),
            ),
            delete(DatasetRetrieverResource).where(DatasetRetrieverResource.message_id.in_(deletable_message_ids)),
            delete(MessageAgentThought).where(MessageAgentThought.message_id.in_(deletable_message_ids)),
            delete(MessageChain).where(MessageChain.message_id.in_(deletable_message_ids)),
            delete(MessageFile).where(MessageFile.message_id.in_(deletable_message_ids)),
            delete(SavedMessage).where(
                SavedMessage.app_id == app_id,
                SavedMessage.message_id.in_(deletable_message_ids),
            ),
            delete(MessageFeedback).where(
                MessageFeedback.app_id == app_id,
                MessageFeedback.message_id.in_(deletable_message_ids),
            ),
        ):
            session.execute(statement.execution_options(synchronize_session=False))

    # 9. Hard-delete conversation-dependent records.
    connection_owners = [(cid, explore_accounts[cid]) for cid in deletable_conversation_ids if cid in explore_accounts]
    if connection_owners:
        config = InstalledAppConnectionConfiguration
        session.execute(
            delete(config).where(
                config.tenant_id == tenant_id,
                config.app_id == app_id,
                tuple_(config.scope_id, config.account_id).in_(connection_owners),
            )
        )
    ExternalObservabilityRepository.fence_log_parents_in_session(
        session,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=ExternalDeletionKind.CONVERSATION,
        owner_ids=deletable_conversation_ids,
    )
    session.execute(
        delete(MessageFeedback).where(
            MessageFeedback.app_id == app_id,
            MessageFeedback.conversation_id.in_(deletable_conversation_ids),
        )
    )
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
    for form_ids in id_batches(conv_hitl_form_ids):
        session.execute(
            delete(HumanInputFormUploadFile).where(
                HumanInputFormUploadFile.tenant_id == tenant_id,
                HumanInputFormUploadFile.form_id.in_(form_ids),
            )
        )
        session.execute(
            delete(HumanInputFormUploadToken).where(
                HumanInputFormUploadToken.tenant_id == tenant_id,
                HumanInputFormUploadToken.form_id.in_(form_ids),
            )
        )
        session.execute(
            delete(HumanInputFormRecipient).where(
                HumanInputFormRecipient.form_id.in_(form_ids),
            )
        )
        session.execute(
            delete(HumanInputDelivery).where(
                HumanInputDelivery.form_id.in_(form_ids),
            )
        )
        session.execute(
            delete(HumanInputForm).where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.id.in_(form_ids),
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
    msg_result = session.execute(delete(Message).where(message_scope))
    deleted_messages = deleted_rowcount(msg_result)
    conv_result = session.execute(
        delete(Conversation).where(
            Conversation.app_id == app_id,
            Conversation.id.in_(deletable_conversation_ids),
        )
    )
    deleted_conversations = deleted_rowcount(conv_result)

    # 11. Hard-delete exclusive linked Chatflow workflow runs and all their dependent rows.
    # External Agent calls belong to the run. Their A2A message IDs are independent of Dify message IDs.
    for batch in id_batches(exclusive_run_ids):
        run_cascade = delete_workflow_runs_in_session(
            session,
            tenant_id=tenant_id,
            app_id=app_id,
            run_ids=batch,
        )
        retired_workspace_ids.extend(run_cascade.retired_workspace_ids)

    return ConversationBatchCleanupResult(
        deleted_conversations=deleted_conversations,
        deleted_messages=deleted_messages,
        skipped_conversations=skipped_conversations,
        exclusive_blob_keys=tuple(sorted(blob_keys)),
        candidate_upload_file_ids=tuple(sorted(candidate_upload_ids)),
        candidate_tool_file_ids=candidate_tool_file_ids,
        retired_workspace_ids=tuple(dict.fromkeys(retired_workspace_ids)),
    )


class SQLAlchemyConversationLogDeleter(LogDeletionBatchDeleter, LogDeletionPreviewer):
    """Preview eligible historical conversations within a time limit and delete them in batches."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        delete_blob: Callable[[str], None],
        enqueue_agent_resource_collection: AgentResourceCollectorPort | None = None,
        batch_size: int = DEFAULT_CONVERSATION_LOG_DELETION_BATCH_SIZE,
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
        """Apply the claimed conversation filters and commit progress before attempting file cleanup.

        A stale or canceled claim skips deletion. File cleanup errors leave committed counts intact.
        """
        if not isinstance(filters, ConversationLogDeletionFilters):
            raise LogDeletionInvalidFilterAppError("Conversation log deletion requires ConversationLogDeletionFilters.")

        # 1. Read the next bounded keyset page outside write locks (zero external storage I/O before commit).
        batch_started_at = clock()
        upper_bound = ensure_naive_utc_datetime(min(filters.end, cutoff_at))
        with log_deletion_transaction(self._session_factory) as session:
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
