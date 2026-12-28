"""Repository and orchestration tests for SQLAlchemyConversationLogDeleter and conversation preview."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from core.human_input_v2.resolved_form import ResolvedForm
from core.workflow.file_reference import build_file_reference
from core.workflow.human_input_adapter import DeliveryMethodType
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from domain.log_deletion import (
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
)
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import FileTransferMethod, FileType
from models import (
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
    UploadFile,
)
from models.agent import (
    AgentDebugConversation,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceOwnerType,
)
from models.enums import (
    ConversationFromSource,
    ConversationStatus,
    EndUserType,
    FeedbackFromSource,
    FeedbackRating,
    InvokeFrom,
    MessageChainType,
    MessageFileBelongsTo,
    MessageStatus,
    WorkflowRunTriggeredFrom,
)
from models.evaluation import EvaluationRunItem, EvaluationRunItemStatus
from models.execution_extra_content import ExecutionExtraContent, HumanInputContent
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentContextSlot,
    ExternalAgentFileLease,
    ExternalAgentInvocation,
)
from models.external_agent_trace import ExternalAgentDataTombstone
from models.human_input import (
    HumanInputDelivery,
    HumanInputForm,
    HumanInputFormRecipient,
    HumanInputFormUploadFile,
    HumanInputFormUploadToken,
    RecipientType,
)
from models.human_input_v2 import HumanInputForm as HitlV2Form
from models.installed_app_connection import InstalledAppConnectionConfiguration
from models.skill import (
    SkillDraftFile,
    SkillFileKind,
    SkillFileStorage,
    SkillVersion,
    SkillVersionManifest,
)
from models.tools import ToolConversationVariables, ToolFile
from models.web import PinnedConversation, SavedMessage
from models.workflow import (
    ConversationVariable,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowRun,
    WorkflowType,
)
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from repositories.log_deletion import (
    SQLAlchemyConversationLogDeleter,
    SQLAlchemyLogDeletionTaskRepository,
    delete_conversations_batch_in_session,
    workflow_run_cleanup,
)
from services.file_adapters import build_log_deletion_file_cleanup
from services.log_deletion import (
    CreateLogDeletionTaskCommand,
    LogDeletionTaskService,
)

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_OTHER_TENANT_ID = "99999999-9999-9999-9999-999999999999"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_OTHER_APP_ID = "33333333-3333-3333-3333-333333333333"
_WORKFLOW_ID = "44444444-4444-4444-4444-444444444444"
_ACCOUNT_ID = "55555555-5555-5555-5555-555555555555"
_OTHER_ACCOUNT_ID = "66666666-6666-6666-6666-666666666666"


@dataclass
class _SteppingClock:
    current: datetime

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> datetime:
        self.current += timedelta(seconds=seconds)
        return self.current


@dataclass
class _InMemoryWorkspaceQueue:
    queues: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    dispatched: dict[str, tuple[str, str]] = field(default_factory=dict)

    def enqueue(self, *, tenant_id: str, app_id: str, task_id: str) -> bool:
        items = self.queues.setdefault(tenant_id, [])
        entry = (app_id, task_id)
        if entry not in items:
            items.append(entry)
        return items[0] == entry

    def reserve_head(self, *, tenant_id: str) -> tuple[str, str] | None:
        items = self.queues.get(tenant_id)
        if not items or tenant_id in self.dispatched:
            return None
        self.dispatched[tenant_id] = items[0]
        return items[0]

    def release_and_peek_next(self, *, tenant_id: str, app_id: str, task_id: str) -> tuple[str, str] | None:
        entry = (app_id, task_id)
        items = self.queues.get(tenant_id, [])
        self.queues[tenant_id] = [item for item in items if item != entry]
        if self.dispatched.get(tenant_id) == entry:
            del self.dispatched[tenant_id]
        remaining = self.queues[tenant_id]
        if not remaining:
            self.queues.pop(tenant_id, None)
            return None
        return remaining[0]

    def release_dispatch_lease(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        if self.dispatched.get(tenant_id) == (app_id, task_id):
            self.dispatched.pop(tenant_id, None)


@dataclass
class _RecordingDispatcher:
    dispatched: list[tuple[str, str, str]] = field(default_factory=list)

    def dispatch(self, *, tenant_id: str, app_id: str, task_id: str, countdown: int = 0) -> None:
        del countdown
        self.dispatched.append((tenant_id, app_id, task_id))


@dataclass
class _InMemoryBlobStore:
    blobs: set[str] = field(default_factory=set)
    deleted: list[str] = field(default_factory=list)
    fail_once_keys: set[str] = field(default_factory=set)

    def delete(self, key: str) -> None:
        if key in self.fail_once_keys:
            self.fail_once_keys.remove(key)
            raise RuntimeError(f"transient s3 timeout for {key}")
        if key not in self.blobs:
            raise FileNotFoundError(key)
        self.blobs.remove(key)
        self.deleted.append(key)


@dataclass
class _RecordingWorkspaceCollector:
    collected: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    def __call__(self, *, tenant_id: str, workspace_ids: Sequence[str]) -> None:
        self.collected.append((tenant_id, tuple(workspace_ids)))


def _seed_app(
    session: Session,
    *,
    app_id: str = _APP_ID,
    tenant_id: str = _TENANT_ID,
    mode: AppMode = AppMode.ADVANCED_CHAT,
) -> App:
    app = App(
        tenant_id=tenant_id,
        name=f"App {mode.value}",
        mode=mode,
        enable_site=True,
        enable_api=True,
    )
    app.id = app_id
    session.add(app)
    session.flush()
    return app


def _seed_end_user(
    session: Session,
    *,
    session_id: str,
    tenant_id: str = _TENANT_ID,
    app_id: str = _APP_ID,
) -> EndUser:
    eu = EndUser(
        tenant_id=tenant_id,
        app_id=app_id,
        type=EndUserType.SERVICE_API,
        session_id=session_id,
    )
    session.add(eu)
    session.flush()
    return eu


def _seed_upload_file(
    session: Session,
    blob_store: _InMemoryBlobStore,
    *,
    key: str,
    tenant_id: str = _TENANT_ID,
) -> UploadFile:
    upload = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key=key,
        name=key.rsplit("/", 1)[-1],
        size=64,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT_ID,
        created_at=datetime(2026, 5, 1, 0, 0, 0),
        used=True,
    )
    session.add(upload)
    session.flush()
    blob_store.blobs.add(key)
    return upload


def _seed_conversation(
    session: Session,
    *,
    created_at: datetime,
    app_id: str = _APP_ID,
    mode: AppMode = AppMode.ADVANCED_CHAT,
    from_source: ConversationFromSource = ConversationFromSource.API,
    from_end_user_id: str | None = None,
    from_account_id: str | None = None,
    invoke_from: InvokeFrom | None = InvokeFrom.SERVICE_API,
    inputs: dict[str, object] | None = None,
    is_deleted: bool = False,
) -> Conversation:
    conv = Conversation(
        app_id=app_id,
        mode=mode,
        name="Conv",
        from_source=from_source,
        from_end_user_id=from_end_user_id,
        from_account_id=from_account_id,
        invoke_from=invoke_from,
        status=ConversationStatus.NORMAL,
        is_deleted=is_deleted,
    )
    if inputs is not None:
        conv._inputs = dict(inputs)
    conv.created_at = created_at
    conv.updated_at = created_at
    session.add(conv)
    session.flush()
    return conv


def _seed_message(
    session: Session,
    *,
    conversation_id: str,
    created_at: datetime,
    app_id: str = _APP_ID,
    from_source: ConversationFromSource = ConversationFromSource.API,
    from_end_user_id: str | None = None,
    from_account_id: str | None = None,
    workflow_run_id: str | None = None,
    query: str = "hello",
    answer: str = "world",
) -> Message:
    msg = Message(
        app_id=app_id,
        conversation_id=conversation_id,
        query=query,
        message=[{"text": query}],
        answer=answer,
        from_source=from_source,
        from_end_user_id=from_end_user_id,
        from_account_id=from_account_id,
        workflow_run_id=workflow_run_id,
    )
    msg.created_at = created_at
    msg.updated_at = created_at
    session.add(msg)
    session.flush()
    return msg


def _seed_workflow_run(
    session: Session,
    *,
    created_at: datetime,
    tenant_id: str = _TENANT_ID,
    app_id: str = _APP_ID,
    status: WorkflowExecutionStatus = WorkflowExecutionStatus.SUCCEEDED,
    inputs: str = "{}",
) -> WorkflowRun:
    run = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=_WORKFLOW_ID,
        type=WorkflowType.CHAT,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="2026-01-01",
        status=status,
        inputs=inputs,
        outputs="{}",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT_ID,
    )
    run.created_at = created_at
    session.add(run)
    session.flush()
    return run


# spec: app-log-deletion/delete-a-chatflow-conversation-with-an-exclusive-run
# spec: app-log-deletion/keep-reusable-annotations
# spec: app-log-deletion/keep-a-file-used-elsewhere
# spec: app-log-deletion/save-a-model-reply-as-an-annotation
def test_chatflow_conversation_hard_delete_cascades_all_tables_detaches_annotations_and_preserves_shared_assets(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    t0 = datetime(2026, 5, 10, 12, 0, 0)
    blob_store = _InMemoryBlobStore()
    collector = _RecordingWorkspaceCollector()

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.ADVANCED_CHAT)
        _seed_app(session, app_id=_OTHER_APP_ID, tenant_id=_OTHER_TENANT_ID, mode=AppMode.ADVANCED_CHAT)
        eu_target = _seed_end_user(session, session_id="user-target")
        eu_other = _seed_end_user(session, session_id="user-survivor")

        # Uploads: exclusive (via MessageFile, Conversation._inputs, legacy HITL) vs shared (surviving conv).
        upload_msg_exclusive = _seed_upload_file(session, blob_store, key="upload_files/msg-exclusive.txt")
        upload_conv_input = _seed_upload_file(session, blob_store, key="upload_files/conv-input.txt")
        upload_hitl_exclusive = _seed_upload_file(session, blob_store, key="upload_files/hitl-exclusive.txt")
        upload_shared = _seed_upload_file(session, blob_store, key="upload_files/shared-file.txt")
        annotated_image = _seed_upload_file(session, blob_store, key="upload_files/annotated.png")
        annotated_image.mime_type = "image/png"
        annotated_image.extension = "png"
        copied_image = _seed_upload_file(session, blob_store, key="upload_files/copied.png")

        # Linked workflow runs:
        # 1) exclusive_run -> must be hard-deleted with its node execution, pause blob, and workspace.
        # 2) eval_shared_run -> referenced by EvaluationRunItem -> must be preserved.
        # 3) app_log_shared_run -> referenced by WorkflowAppLog -> must be preserved.
        # 4) conv_shared_run -> also referenced by survivor conversation's message -> must be preserved.
        exclusive_run = _seed_workflow_run(session, created_at=t0)
        eval_shared_run = _seed_workflow_run(session, created_at=t0)
        app_log_shared_run = _seed_workflow_run(session, created_at=t0)
        conv_shared_run = _seed_workflow_run(session, created_at=t0)

        target_conv = _seed_conversation(
            session,
            created_at=t0,
            from_end_user_id=eu_target.id,
            inputs={"doc": {"transfer_method": "local_file", "upload_file_id": upload_conv_input.id}},
        )
        annotated_report = ToolFile(
            user_id=eu_target.id,
            tenant_id=_TENANT_ID,
            conversation_id=target_conv.id,
            file_key="tools/annotated.pdf",
            mimetype="application/pdf",
        )
        session.add(annotated_report)
        session.flush()
        blob_store.blobs.add(annotated_report.file_key)
        annotated_answer = (
            f"![chart](/files/{annotated_image.id}/image-preview) [Report](/files/tools/{annotated_report.id}.pdf)"
        )
        msg_1 = _seed_message(
            session,
            conversation_id=target_conv.id,
            created_at=t0 + timedelta(seconds=1),
            from_end_user_id=eu_target.id,
            workflow_run_id=exclusive_run.id,
            answer=annotated_answer,
        )
        msg_2 = _seed_message(
            session,
            conversation_id=target_conv.id,
            created_at=t0 + timedelta(seconds=2),
            from_end_user_id=eu_target.id,
            workflow_run_id=eval_shared_run.id,
            answer=f"![copied](/files/{copied_image.id}/image-preview)",
        )
        _seed_message(
            session,
            conversation_id=target_conv.id,
            created_at=t0 + timedelta(seconds=3),
            from_end_user_id=eu_target.id,
            workflow_run_id=app_log_shared_run.id,
        )
        _seed_message(
            session,
            conversation_id=target_conv.id,
            created_at=t0 + timedelta(seconds=4),
            from_end_user_id=eu_target.id,
            workflow_run_id=conv_shared_run.id,
        )

        # Surviving conversation outside filter window holding shared upload, shared tool file, and shared run.
        survivor_conv = _seed_conversation(
            session,
            created_at=t0 + timedelta(days=5),
            from_end_user_id=eu_other.id,
        )
        survivor_msg = _seed_message(
            session,
            conversation_id=survivor_conv.id,
            created_at=t0 + timedelta(days=5, seconds=1),
            from_end_user_id=eu_other.id,
            workflow_run_id=conv_shared_run.id,
        )

        # Debugger preview conversation inside filter window -> excluded on ADVANCED_CHAT.
        debug_conv = _seed_conversation(
            session,
            created_at=t0 + timedelta(seconds=5),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.DEBUGGER,
        )
        _seed_message(
            session,
            conversation_id=debug_conv.id,
            created_at=t0 + timedelta(seconds=6),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # Other tenant/app conversation -> never touched.
        other_app_conv = _seed_conversation(
            session,
            app_id=_OTHER_APP_ID,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # Shared run guards: EvaluationRunItem + WorkflowAppLog.
        session.add(
            EvaluationRunItem(
                evaluation_run_id=str(uuid4()),
                workflow_run_id=eval_shared_run.id,
                item_index=0,
                status=EvaluationRunItemStatus.COMPLETED,
            )
        )
        session.add(
            WorkflowAppLog(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=app_log_shared_run.id,
                created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=_ACCOUNT_ID,
            )
        )

        # Exclusive run artifacts: node execution + pause blob + WORKFLOW_RUN workspace.
        pause_blob = "workflow_pauses/chatflow-exclusive.bin"
        blob_store.blobs.add(pause_blob)
        session.add(
            WorkflowPause(
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=exclusive_run.id,
                state_object_key=pause_blob,
                resumed_at=t0 + timedelta(seconds=5),
            )
        )
        session.add(
            WorkflowNodeExecutionModel(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                workflow_id=_WORKFLOW_ID,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                workflow_run_id=exclusive_run.id,
                index=1,
                node_id="node-1",
                node_type="llm",
                title="LLM",
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=_ACCOUNT_ID,
            )
        )
        run_ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=exclusive_run.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-run-ws",
        )
        conv_ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=target_conv.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-conv-ws",
        )
        session.add_all([run_ws, conv_ws])

        # MessageAnnotation (MUST be preserved & detached) + AppAnnotationHitHistory (MUST be hard-deleted).
        annotation = MessageAnnotation(
            app_id=_APP_ID,
            question="what is dify?",
            content=annotated_answer,
            account_id=_ACCOUNT_ID,
            conversation_id=target_conv.id,
            message_id=msg_1.id,
        )
        session.add(annotation)
        session.flush()
        session.add(
            AppAnnotationHitHistory(
                app_id=_APP_ID,
                annotation_id=annotation.id,
                source="app",
                question="what is dify?",
                account_id=_ACCOUNT_ID,
                score=0.98,
                message_id=msg_1.id,
                annotation_question=annotation.question,
                annotation_content=annotation.content,
            )
        )

        # ToolFiles: 1 exclusive + 3 shared (other MessageFile, SkillDraftFile, SkillVersion).
        tool_exclusive = ToolFile(
            user_id=eu_target.id,
            tenant_id=_TENANT_ID,
            conversation_id=target_conv.id,
            file_key="tools/exclusive.png",
            mimetype="image/png",
            name="exclusive.png",
            size=10,
        )
        tool_shared_msg = ToolFile(
            user_id=eu_target.id,
            tenant_id=_TENANT_ID,
            conversation_id=target_conv.id,
            file_key="tools/shared-msg.png",
            mimetype="image/png",
            name="shared-msg.png",
            size=10,
        )
        tool_shared_skill_draft = ToolFile(
            user_id=eu_target.id,
            tenant_id=_TENANT_ID,
            conversation_id=target_conv.id,
            file_key="tools/shared-skill-draft.txt",
            mimetype="text/plain",
            name="draft.txt",
            size=10,
        )
        tool_shared_skill_ver = ToolFile(
            user_id=eu_target.id,
            tenant_id=_TENANT_ID,
            conversation_id=target_conv.id,
            file_key="tools/shared-skill-archive.zip",
            mimetype="application/zip",
            name="archive.zip",
            size=10,
        )
        session.add_all([tool_exclusive, tool_shared_msg, tool_shared_skill_draft, tool_shared_skill_ver])
        session.flush()
        blob_store.blobs.update(
            {
                tool_exclusive.file_key,
                tool_shared_msg.file_key,
                tool_shared_skill_draft.file_key,
                tool_shared_skill_ver.file_key,
            }
        )
        session.add(
            SkillDraftFile(
                skill_id=str(uuid4()),
                path="README.md",
                kind=SkillFileKind.FILE,
                storage=SkillFileStorage.TOOL_FILE,
                tool_file_id=tool_shared_skill_draft.id,
            )
        )
        session.add(
            SkillVersion(
                skill_id=str(uuid4()),
                version_number=1,
                manifest=SkillVersionManifest(files=[]),
                archive_tool_file_id=tool_shared_skill_ver.id,
                hash_code="sha256:abc",
                archive_size=10,
            )
        )

        # The detached annotation keeps the Markdown links even when cleanup reclaims the image and report.
        session.add_all(
            [
                MessageFile(
                    message_id=msg_1.id,
                    type=FileType.IMAGE,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_target.id,
                    belongs_to=MessageFileBelongsTo.USER,
                    upload_file_id=annotated_image.id,
                ),
                MessageFile(
                    message_id=msg_1.id,
                    type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_target.id,
                    belongs_to=MessageFileBelongsTo.USER,
                    upload_file_id=upload_msg_exclusive.id,
                ),
                MessageFile(
                    message_id=msg_1.id,
                    type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_target.id,
                    belongs_to=MessageFileBelongsTo.USER,
                    upload_file_id=upload_shared.id,
                ),
                MessageFile(
                    message_id=msg_1.id,
                    type=FileType.IMAGE,
                    transfer_method=FileTransferMethod.TOOL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_target.id,
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    upload_file_id=tool_exclusive.id,
                ),
                MessageFile(
                    message_id=survivor_msg.id,
                    type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_other.id,
                    belongs_to=MessageFileBelongsTo.USER,
                    upload_file_id=upload_shared.id,
                ),
                MessageFile(
                    message_id=survivor_msg.id,
                    type=FileType.IMAGE,
                    transfer_method=FileTransferMethod.TOOL_FILE,
                    created_by_role=CreatorUserRole.END_USER,
                    created_by=eu_other.id,
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    upload_file_id=tool_shared_msg.id,
                ),
            ]
        )

        # Remaining conversation & message dependent rows.
        session.add(
            DatasetRetrieverResource(
                message_id=msg_1.id,
                position=1,
                dataset_id=str(uuid4()),
                dataset_name="KB",
                document_id=str(uuid4()),
                document_name="doc.md",
                data_source_type="upload_file",
                segment_id=str(uuid4()),
                score=0.9,
                content="snippet",
                hit_count=1,
                word_count=10,
                segment_position=1,
                index_node_hash="hash-1",
                retriever_from="app",
                created_by=_ACCOUNT_ID,
            )
        )
        session.add(
            MessageAgentThought(
                message_id=msg_1.id,
                position=1,
                created_by_role=CreatorUserRole.END_USER,
                created_by=eu_target.id,
                thought="thinking",
            )
        )
        session.add(
            MessageChain(
                message_id=msg_1.id,
                type=MessageChainType.SYSTEM,
                input="in",
                output="out",
            )
        )
        session.add(
            SavedMessage(
                app_id=_APP_ID,
                message_id=msg_1.id,
                created_by_role=CreatorUserRole.END_USER,
                created_by=eu_target.id,
            )
        )
        session.add(
            MessageFeedback(
                app_id=_APP_ID,
                conversation_id=target_conv.id,
                message_id=msg_1.id,
                rating=FeedbackRating.LIKE,
                from_source=FeedbackFromSource.USER,
                from_end_user_id=eu_target.id,
            )
        )
        session.add(
            ToolConversationVariables(
                user_id=eu_target.id,
                tenant_id=_TENANT_ID,
                conversation_id=target_conv.id,
                variables_str="[]",
            )
        )
        session.add(
            ConversationVariable(
                id=str(uuid4()),
                conversation_id=target_conv.id,
                app_id=_APP_ID,
                data='{"value": "secret"}',
            )
        )
        session.add(
            PinnedConversation(
                app_id=_APP_ID,
                conversation_id=target_conv.id,
                created_by_role=CreatorUserRole.END_USER,
                created_by=eu_target.id,
            )
        )
        session.add(
            AgentDebugConversation(
                tenant_id=_TENANT_ID,
                agent_id=str(uuid4()),
                app_id=_APP_ID,
                account_id=_ACCOUNT_ID,
                conversation_id=target_conv.id,
            )
        )

        # Legacy HITL form on conversation (exclusive -> deleted) + one on eval_shared_run (preserved).
        conv_hitl = HumanInputForm(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=None,
            conversation_id=target_conv.id,
            node_id="hitl-node",
            form_definition="{}",
            rendered_content="approve?",
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=t0 + timedelta(hours=1),
        )
        shared_run_hitl = HumanInputForm(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=eval_shared_run.id,
            conversation_id=target_conv.id,
            node_id="hitl-shared",
            form_definition="{}",
            rendered_content="keep me",
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=t0 + timedelta(hours=1),
        )
        session.add_all([conv_hitl, shared_run_hitl])
        session.flush()
        delivery = HumanInputDelivery(
            form_id=conv_hitl.id,
            delivery_method_type=DeliveryMethodType.WEBAPP,
            delivery_config_id=None,
            channel_payload="{}",
        )
        session.add(delivery)
        session.flush()
        recipient = HumanInputFormRecipient(
            form_id=conv_hitl.id,
            delivery_id=delivery.id,
            recipient_type=RecipientType.STANDALONE_WEB_APP,
            recipient_payload="{}",
            access_token=f"tok-{uuid4().hex}",
        )
        session.add(recipient)
        session.flush()
        upload_token = HumanInputFormUploadToken(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            form_id=conv_hitl.id,
            recipient_id=recipient.id,
            token=f"tok-{uuid4().hex}",
        )
        session.add(upload_token)
        session.flush()
        session.add(
            HumanInputFormUploadFile(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                form_id=conv_hitl.id,
                upload_file_id=upload_hitl_exclusive.id,
                upload_token_id=upload_token.id,
            )
        )
        session.add(HumanInputContent.new(workflow_run_id=exclusive_run.id, form_id=conv_hitl.id, message_id=msg_1.id))
        shared_extra = HumanInputContent.new(
            workflow_run_id=eval_shared_run.id, form_id=shared_run_hitl.id, message_id=msg_2.id
        )
        session.add(shared_extra)

        # The A2A message ID is generated independently of the native chat message.
        temp_copy_key = "external_agent/msg-temp-copy.bin"
        blob_store.blobs.add(temp_copy_key)
        msg_inv = ExternalAgentInvocation(
            id=str(uuid4()),
            tenant_id=_TENANT_ID,
            agent_id=str(uuid4()),
            request_key=f"req-{uuid4().hex}",
            execution_key=f"exec-{uuid4().hex}",
            origin="chatflow",
            app_id=_APP_ID,
            workflow_run_id=exclusive_run.id,
            message_id=str(uuid4()),
        )
        unrelated_invocation = ExternalAgentInvocation(
            id=str(uuid4()),
            tenant_id=_TENANT_ID,
            agent_id=str(uuid4()),
            request_key=f"req-{uuid4().hex}",
            execution_key=f"exec-{uuid4().hex}",
            origin="chatflow",
            app_id=_APP_ID,
            workflow_run_id=str(uuid4()),
            message_id=msg_1.id,
        )
        # An older invocation may only be reachable through the conversation's slot.
        slot_key = f"slot-{uuid4().hex[:16]}"
        slot_call = ExternalAgentInvocation(
            id=str(uuid4()),
            tenant_id=_TENANT_ID,
            agent_id=msg_inv.agent_id,
            request_key=f"req-{uuid4().hex}",
            execution_key=f"exec-{uuid4().hex}",
            origin="chatflow",
            app_id=_APP_ID,
            context_slot_key=slot_key,
        )
        session.add_all([msg_inv, slot_call, unrelated_invocation])
        session.flush()
        session.add(
            ExternalAgentCommand(
                id=str(uuid4()),
                tenant_id=_TENANT_ID,
                invocation_id=msg_inv.id,
                command_key=f"cmd-{uuid4().hex}",
                kind="poll",
                next_run_at=t0,
            )
        )
        session.add(
            ExternalAgentFileLease(
                id=str(uuid4()),
                tenant_id=_TENANT_ID,
                invocation_id=msg_inv.id,
                file_id=upload_msg_exclusive.id,
                owner_id=_ACCOUNT_ID,
                purpose="input",
                temporary_copy=True,
                storage_key=temp_copy_key,
                expires_at=t0 + timedelta(hours=1),
            )
        )
        session.add(
            ExternalAgentContextSlot(
                key=slot_key,
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                conversation_id=target_conv.id,
                node_id="ext-node",
                agent_id=msg_inv.agent_id,
                connection_revision_id=str(uuid4()),
                binding_epoch="1",
                reserved_invocation_id=msg_inv.id,
            )
        )

        session.flush()
        ids = {
            "target_conv": target_conv.id,
            "survivor_conv": survivor_conv.id,
            "debug_conv": debug_conv.id,
            "other_app_conv": other_app_conv.id,
            "exclusive_run": exclusive_run.id,
            "eval_shared_run": eval_shared_run.id,
            "app_log_shared_run": app_log_shared_run.id,
            "conv_shared_run": conv_shared_run.id,
            "annotation": annotation.id,
            "conv_hitl": conv_hitl.id,
            "shared_run_hitl": shared_run_hitl.id,
            "shared_extra": shared_extra.id,
            "msg_inv": msg_inv.id,
            "slot_call": slot_call.id,
            "unrelated_invocation": unrelated_invocation.id,
            "run_ws": run_ws.id,
            "conv_ws": conv_ws.id,
            "upload_msg_exclusive": upload_msg_exclusive.id,
            "upload_conv_input": upload_conv_input.id,
            "upload_hitl_exclusive": upload_hitl_exclusive.id,
            "upload_shared": upload_shared.id,
            "annotated_image": annotated_image.id,
            "annotated_report": annotated_report.id,
            "copied_image": copied_image.id,
            "tool_exclusive": tool_exclusive.id,
            "tool_shared_msg": tool_shared_msg.id,
            "tool_shared_skill_draft": tool_shared_skill_draft.id,
            "tool_shared_skill_ver": tool_shared_skill_ver.id,
        }

    clock = _SteppingClock(t0 + timedelta(hours=2))
    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        enqueue_agent_resource_collection=collector,
        batch_size=10,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        previewers={LogDeletionKind.CONVERSATION: deleter},
        reclaim_files=build_log_deletion_file_cleanup(
            session_factory=sqlite_session_factory, delete_blob=blob_store.delete
        ),
        clock=clock,
    )
    filters = ConversationLogDeletionFilters(
        start=t0 - timedelta(hours=1),
        end=t0 + timedelta(hours=1),
        annotation_status=ConversationAnnotationFilter.ALL,
    )

    # Preview matches ONLY target_conv (4 messages); debugger conv, survivor conv, and other app are excluded.
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="advanced-chat",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=filters,
    )
    assert (preview.log_count, preview.row_count) == (1, 4)

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="advanced-chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters,
            estimated_count=preview.log_count,
        )
    )
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert (result.deleted_log_count, result.deleted_row_count, result.skipped_count) == (1, 4, 0)

    # Verify DB state thoroughly.
    with sqlite_session_factory() as session:
        assert session.get(Conversation, ids["target_conv"]) is None
        assert session.scalar(select(Message.id).where(Message.conversation_id == ids["target_conv"])) is None
        assert session.get(Conversation, ids["survivor_conv"]) is not None
        assert session.get(Conversation, ids["debug_conv"]) is not None
        assert session.get(Conversation, ids["other_app_conv"]) is not None

        # Application-level annotation survived with detached conversation_id & message_id.
        detached_ann = session.get(MessageAnnotation, ids["annotation"])
        assert detached_ann is not None
        assert detached_ann.conversation_id is None
        assert detached_ann.message_id is None
        assert detached_ann.question == "what is dify?"
        assert detached_ann.content == annotated_answer
        assert session.get(UploadFile, ids["annotated_image"]) is None
        assert session.get(ToolFile, ids["annotated_report"]) is None
        assert session.get(UploadFile, ids["copied_image"]) is not None

        # All conversation/message-owned dependent tables are empty for target_conv.
        assert session.scalars(select(AppAnnotationHitHistory)).all() == []
        assert session.scalars(select(DatasetRetrieverResource)).all() == []
        assert session.scalars(select(MessageAgentThought)).all() == []
        assert session.scalars(select(MessageChain)).all() == []
        assert session.scalars(select(SavedMessage)).all() == []
        assert session.scalars(select(MessageFeedback)).all() == []
        assert session.scalars(select(ToolConversationVariables)).all() == []
        assert session.scalars(select(ConversationVariable)).all() == []
        assert session.scalars(select(PinnedConversation)).all() == []
        assert session.scalars(select(AgentDebugConversation)).all() == []
        slot = session.scalars(select(ExternalAgentContextSlot)).one()
        assert slot.deleted_at is not None
        assert slot.reserved_invocation_id is None
        assert set(
            session.execute(select(ExternalAgentDataTombstone.owner_kind, ExternalAgentDataTombstone.owner_id))
        ) == {
            ("conversation", ids["target_conv"]),
            ("workflow_run", ids["exclusive_run"]),
        }
        invocation = session.get(ExternalAgentInvocation, ids["msg_inv"])
        assert invocation is not None
        assert invocation.deleted_at is not None
        unrelated = session.get(ExternalAgentInvocation, ids["unrelated_invocation"])
        assert unrelated is not None
        assert unrelated.deleted_at is None
        assert session.scalars(select(ExternalAgentCommand.state)).one() == "stopped"
        assert session.scalars(select(ExternalAgentFileLease.released_at)).one() is not None
        assert session.get(HumanInputForm, ids["conv_hitl"]) is None

        # Exclusive workflow run deleted; all 3 shared runs (eval, app_log, other conv) + shared HITL/extra preserved.
        assert session.get(WorkflowRun, ids["exclusive_run"]) is None
        assert (
            session.scalar(
                select(WorkflowNodeExecutionModel.id).where(
                    WorkflowNodeExecutionModel.workflow_run_id == ids["exclusive_run"]
                )
            )
            is None
        )
        assert session.get(WorkflowRun, ids["eval_shared_run"]) is not None
        assert session.get(WorkflowRun, ids["app_log_shared_run"]) is not None
        assert session.get(WorkflowRun, ids["conv_shared_run"]) is not None
        assert session.get(HumanInputForm, ids["shared_run_hitl"]) is not None
        assert session.get(ExecutionExtraContent, ids["shared_extra"]) is not None

        # Exclusive uploads reclaimed; shared upload preserved.
        assert session.get(UploadFile, ids["upload_msg_exclusive"]) is None
        assert session.get(UploadFile, ids["upload_conv_input"]) is None
        assert session.get(UploadFile, ids["upload_hitl_exclusive"]) is None
        assert session.get(UploadFile, ids["upload_shared"]) is not None

        # Exclusive tool file deleted, shared tool files preserved.
        assert session.get(ToolFile, ids["tool_exclusive"]) is None
        assert session.get(ToolFile, ids["tool_shared_msg"]) is not None
        assert session.get(ToolFile, ids["tool_shared_skill_draft"]) is not None
        assert session.get(ToolFile, ids["tool_shared_skill_ver"]) is not None

        # Both CONVERSATION and exclusive WORKFLOW_RUN AgentWorkspaces retired.
        conv_ws_row = session.get(AgentWorkspace, ids["conv_ws"])
        run_ws_row = session.get(AgentWorkspace, ids["run_ws"])
        assert conv_ws_row is not None
        assert conv_ws_row.status is AgentWorkingResourceStatus.RETIRED
        assert run_ws_row is not None
        assert run_ws_row.status is AgentWorkingResourceStatus.RETIRED

    # Verify external blobs & workspace collection enqueue.
    for key in (
        pause_blob,
        "tools/exclusive.png",
        "upload_files/msg-exclusive.txt",
        "upload_files/conv-input.txt",
        "upload_files/hitl-exclusive.txt",
        "upload_files/annotated.png",
        "tools/annotated.pdf",
    ):
        assert key in blob_store.deleted
    for preserved_key in (
        temp_copy_key,
        "upload_files/shared-file.txt",
        "upload_files/copied.png",
        "tools/shared-msg.png",
        "tools/shared-skill-draft.txt",
        "tools/shared-skill-archive.zip",
    ):
        assert preserved_key in blob_store.blobs
    assert len(collector.collected) == 1
    assert collector.collected[0][0] == _TENANT_ID
    assert set(collector.collected[0][1]) == {ids["conv_ws"], ids["run_ws"]}


# spec: app-log-deletion/a-conversation-started-long-ago-but-has-newer-messages
def test_chatflow_batch_streams_uploads_and_keeps_runs_shared_with_skipped_chats(sqlite_session: Session) -> None:
    cutoff = datetime(2026, 5, 10)
    _seed_app(sqlite_session)
    target = _seed_conversation(sqlite_session, created_at=cutoff)
    skipped = _seed_conversation(sqlite_session, created_at=cutoff)
    shared = _seed_workflow_run(sqlite_session, created_at=cutoff)

    # Every row has a distinct upload so a missed page is detectable regardless of query order.
    uploads = [str(uuid4()) for _ in range(65)]
    message_ids: set[str] = set()
    for index, file_id in enumerate(uploads):
        message = _seed_message(
            sqlite_session,
            conversation_id=target.id,
            created_at=cutoff,
            workflow_run_id=shared.id if index == 0 else None,
        )
        message_ids.add(message.id)
        message._inputs = {"doc": {"transfer_method": "local_file", "upload_file_id": file_id}}
    newer = _seed_message(
        sqlite_session,
        conversation_id=skipped.id,
        created_at=cutoff + timedelta(seconds=1),
        workflow_run_id=shared.id,
    )
    newer._inputs = {"doc": {"transfer_method": "local_file", "upload_file_id": str(uuid4())}}
    sqlite_session.flush()

    @event.listens_for(sqlite_session.connection(), "before_cursor_execute")
    def check_message_parameters(
        _conn: object, _cursor: object, _sql: str, parameters: Mapping[str, object] | Sequence[object], *_args: object
    ) -> None:
        """Keep message IDs in subqueries even when a conversation spans multiple fetches."""
        values = parameters.values() if isinstance(parameters, Mapping) else parameters
        assert message_ids.isdisjoint(values)

    result = delete_conversations_batch_in_session(
        sqlite_session,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        conversation_ids=[target.id, skipped.id],
        upper_bound=cutoff,
        now=cutoff + timedelta(days=1),
    )

    assert (result.deleted_conversations, result.deleted_messages, result.skipped_conversations) == (1, len(uploads), 1)
    assert set(result.candidate_upload_file_ids) == set(uploads)
    assert sqlite_session.scalars(select(Conversation.id)).all() == [skipped.id]
    assert sqlite_session.scalars(select(Message.id)).all() == [newer.id]
    assert sqlite_session.scalars(select(WorkflowRun.id)).all() == [shared.id]


def _track_single_id_batches(session: Session, monkeypatch: pytest.MonkeyPatch, ids: set[str]) -> set[str]:
    """Force one derived ID per batch and record which IDs actually reach the database."""
    monkeypatch.setattr(workflow_run_cleanup, "_ID_BATCH_SIZE", 1)
    seen: set[str] = set()

    @event.listens_for(session.connection(), "before_cursor_execute")
    def check_batch(
        _conn: object, _cursor: object, _sql: str, parameters: Mapping[str, object] | Sequence[object], *_args: object
    ) -> None:
        """Repeated uses of one ID in a statement are fine, but a second distinct ID exceeds the limit."""
        values = parameters.values() if isinstance(parameters, Mapping) else parameters
        bound = ids.intersection(values)
        assert len(bound) <= 1
        seen.update(bound)

    return seen


# spec: app-log-deletion/delete-a-chatflow-conversation-with-an-exclusive-run
def test_chatflow_keeps_content_shared_with_a_conversation_active_in_the_last_run_batch(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An active run in the last batch protects its conversation and both runs shared with the target."""
    now = datetime(2026, 5, 10)
    _seed_app(sqlite_session)
    target = _seed_conversation(sqlite_session, created_at=now)
    kept = _seed_conversation(sqlite_session, created_at=now)
    runs = sorted((_seed_workflow_run(sqlite_session, created_at=now) for _ in range(5)), key=lambda run: run.id)
    runs[-1].status = WorkflowExecutionStatus.RUNNING
    run_ids = {run.id for run in runs}
    for run in runs[:-1]:
        message = _seed_message(sqlite_session, conversation_id=target.id, created_at=now, workflow_run_id=run.id)
        sqlite_session.add(HumanInputContent.new(workflow_run_id=run.id, form_id=str(uuid4()), message_id=message.id))
    for run in runs[2:]:
        _seed_message(sqlite_session, conversation_id=kept.id, created_at=now, workflow_run_id=run.id)

    seen = _track_single_id_batches(sqlite_session, monkeypatch, run_ids)
    result = delete_conversations_batch_in_session(
        sqlite_session,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        conversation_ids=[target.id, kept.id],
        upper_bound=now,
        now=now,
    )

    assert seen == run_ids
    assert (result.deleted_conversations, result.deleted_messages, result.skipped_conversations) == (1, 4, 1)
    assert sqlite_session.scalars(select(Conversation.id)).all() == [kept.id]
    assert set(sqlite_session.scalars(select(WorkflowRun.id))) == {run.id for run in runs[2:]}
    assert set(sqlite_session.scalars(select(ExecutionExtraContent.workflow_run_id))) == {runs[2].id, runs[3].id}


def test_chatflow_deletion_only_removes_connection_choices_for_deleted_explore_owners(sqlite_session: Session) -> None:
    """Match each deleted Explore conversation to its member, preserving defaults and skipped scopes."""
    cutoff = datetime(2026, 5, 10)
    _seed_app(sqlite_session)

    def explore(account_id: str) -> str:
        return _seed_conversation(
            sqlite_session,
            created_at=cutoff,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=account_id,
            invoke_from=InvokeFrom.EXPLORE,
        ).id

    first, second, skipped = explore(_ACCOUNT_ID), explore(_OTHER_ACCOUNT_ID), explore(_ACCOUNT_ID)
    _seed_message(sqlite_session, conversation_id=skipped, created_at=cutoff + timedelta(seconds=1))

    def choices(
        scope_id: str, account_id: str, *, tenant_id: str = _TENANT_ID, app_id: str = _APP_ID
    ) -> InstalledAppConnectionConfiguration:
        return InstalledAppConnectionConfiguration(
            tenant_id=tenant_id,
            app_id=app_id,
            installed_app_id=str(uuid4()),
            scope_id=scope_id,
            account_id=account_id,
            connection_revision=str(uuid4()),
            connections="{}",
        )

    retained = [
        choices("", _ACCOUNT_ID),
        choices(skipped, _ACCOUNT_ID),
        choices(first, _OTHER_ACCOUNT_ID),
        choices(first, _ACCOUNT_ID, tenant_id=_OTHER_TENANT_ID),
        choices(first, _ACCOUNT_ID, app_id=_OTHER_APP_ID),
    ]
    sqlite_session.add_all([choices(first, _ACCOUNT_ID), choices(second, _OTHER_ACCOUNT_ID), *retained])
    sqlite_session.flush()
    result = delete_conversations_batch_in_session(
        sqlite_session,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        conversation_ids=[first, second, skipped],
        upper_bound=cutoff,
        now=cutoff + timedelta(days=1),
    )
    assert (result.deleted_conversations, result.skipped_conversations) == (2, 1)
    assert set(sqlite_session.scalars(select(InstalledAppConnectionConfiguration.id))) == {row.id for row in retained}


def test_plain_chat_deletion_does_not_lock_human_input_forms(sqlite_session: Session) -> None:
    start = datetime(2026, 5, 10)
    _seed_app(sqlite_session, mode=AppMode.CHAT)
    target = _seed_conversation(sqlite_session, created_at=start, mode=AppMode.CHAT)
    _seed_message(sqlite_session, conversation_id=target.id, created_at=start)
    form_locks: list[str] = []

    def capture_form_locks(state: ORMExecuteState) -> None:
        if state.is_select:
            sql = str(state.statement)
            if "FROM human_input_forms" in sql and "FOR UPDATE" in sql:
                form_locks.append(sql)

    event.listen(sqlite_session, "do_orm_execute", capture_form_locks)
    try:
        result = delete_conversations_batch_in_session(
            sqlite_session,
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            conversation_ids=[target.id],
            upper_bound=start,
            now=start,
        )
    finally:
        event.remove(sqlite_session, "do_orm_execute", capture_form_locks)

    assert result.deleted_conversations == 1
    assert not form_locks


def test_legacy_agent_form_is_owned_by_the_conversation_and_message(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = datetime(2026, 5, 10)
    _seed_app(sqlite_session, mode=AppMode.AGENT)
    target = _seed_conversation(sqlite_session, created_at=start, mode=AppMode.AGENT)
    other = _seed_conversation(sqlite_session, created_at=start, mode=AppMode.AGENT)
    message = _seed_message(sqlite_session, conversation_id=target.id, created_at=start)
    next_turn = _seed_message(sqlite_session, conversation_id=target.id, created_at=start)

    def add_form(conversation_id: str, node_id: str) -> str:
        form = HumanInputForm(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=None,
            conversation_id=conversation_id,
            node_id=node_id,
            form_definition="{}",
            rendered_content="approve?",
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=start + timedelta(hours=1),
        )
        sqlite_session.add(form)
        sqlite_session.flush()
        return form.id

    owned = add_form(target.id, message.id)
    next_owned = add_form(target.id, next_turn.id)
    unrelated = add_form(other.id, message.id)
    missing_message = add_form(target.id, str(uuid4()))
    root_ids = {agent_app_call_root_id(_APP_ID, turn.id) for turn in (message, next_turn)}
    seen = _track_single_id_batches(sqlite_session, monkeypatch, root_ids)
    result = delete_conversations_batch_in_session(
        sqlite_session,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        conversation_ids=[target.id],
        upper_bound=start,
        now=start,
    )

    assert seen == root_ids
    assert result.deleted_conversations == 1
    assert sqlite_session.get(HumanInputForm, owned) is None
    assert sqlite_session.get(HumanInputForm, next_owned) is None
    assert sqlite_session.get(HumanInputForm, unrelated) is not None
    assert sqlite_session.get(HumanInputForm, missing_message) is not None


@pytest.mark.parametrize("shared", [False, True])
def test_conversation_deletion_checks_form_ownership_after_run_removal(
    sqlite_session_factory: sessionmaker[Session], shared: bool
) -> None:
    start = datetime(2026, 5, 10)
    run_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        _seed_app(session)
        target = _seed_conversation(session, created_at=start)
        _seed_message(session, conversation_id=target.id, created_at=start, workflow_run_id=run_id)
        if shared:
            survivor = _seed_conversation(session, created_at=start)
            _seed_message(session, conversation_id=survivor.id, created_at=start, workflow_run_id=run_id)
        form = HumanInputForm(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=run_id,
            conversation_id=target.id,
            node_id="hitl",
            form_definition="{}",
            rendered_content="approve?",
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=start + timedelta(hours=1),
        )
        session.add(form)
        session.flush()
        form_id = form.id
        # A stale token in another tenant must survive even if it points to this form.
        for tenant_id in (_TENANT_ID, _OTHER_TENANT_ID):
            session.add(
                HumanInputFormUploadToken(
                    tenant_id=tenant_id,
                    app_id=_APP_ID,
                    form_id=form_id,
                    recipient_id=str(uuid4()),
                    token=uuid4().hex,
                )
            )
        session.flush()
        result = delete_conversations_batch_in_session(
            session,
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            conversation_ids=[target.id],
            upper_bound=start + timedelta(days=1),
            now=start + timedelta(days=1),
        )
        assert result.deleted_conversations == 1
    with sqlite_session_factory() as session:
        assert (session.get(HumanInputForm, form_id) is not None) == shared
        token_tenants = session.scalars(
            select(HumanInputFormUploadToken.tenant_id).where(HumanInputFormUploadToken.form_id == form_id)
        )
        assert set(token_tenants) == ({_TENANT_ID, _OTHER_TENANT_ID} if shared else {_OTHER_TENANT_ID})


@pytest.mark.parametrize(
    ("mode", "model_output"),
    [
        (AppMode.CHAT, True),
        (AppMode.AGENT_CHAT, True),
        (AppMode.COMPLETION, True),
        (AppMode.ADVANCED_CHAT, False),
        (AppMode.AGENT, False),
    ],
)
# spec: app-log-deletion/reclaim-images-generated-in-a-model-reply
# spec: app-log-deletion/keep-a-file-used-elsewhere
def test_conversation_deletion_reclaims_only_exclusive_model_images(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, model_output: bool
) -> None:
    """Model images lack a conversation ID. Only owned outputs may reach the post-commit reference check."""
    start = datetime(2026, 5, 10)
    blobs = _InMemoryBlobStore()
    with sqlite_session_factory.begin() as session:
        _seed_app(session, mode=mode)
        user = _seed_end_user(session, session_id="visitor")
        origin = _seed_conversation(session, mode=mode, created_at=start, from_end_user_id=user.id)
        reply = _seed_message(session, conversation_id=origin.id, created_at=start, from_end_user_id=user.id)
        survivor = _seed_conversation(session, mode=mode, created_at=start, from_end_user_id=user.id)
        retained = _seed_message(session, conversation_id=survivor.id, created_at=start, from_end_user_id=user.id)

        def attach(message: Message, image: ToolFile, owner: MessageFileBelongsTo) -> MessageFile:
            """Stage an attachment in the format used by the multimodal model runner."""
            attachment = MessageFile(
                message_id=message.id,
                type=FileType.IMAGE,
                transfer_method=FileTransferMethod.TOOL_FILE,
                belongs_to=owner,
                upload_file_id=image.id,
                url=f"/files/tools/{image.id}",
                created_by_role=CreatorUserRole.END_USER,
                created_by=user.id,
            )
            session.add(attachment)
            return attachment

        images = [
            ToolFile(
                tenant_id=_TENANT_ID,
                user_id=user.id,
                conversation_id=None,
                file_key=f"tools/{name}.png",
                mimetype="image/png",
            )
            for name in ("exclusive", "shared", "input", "other-conversation", "other-user", "other-tenant", "tool")
        ]
        exclusive, shared, user_input, other_conversation, other_user, other_tenant, tool = images
        other_conversation.conversation_id = survivor.id
        other_user.user_id = str(uuid4())
        other_tenant.tenant_id = _OTHER_TENANT_ID
        session.add_all(images)
        blobs.blobs.update(image.file_key for image in images)
        for image in (exclusive, shared, other_conversation, other_user, other_tenant):
            attach(reply, image, MessageFileBelongsTo.ASSISTANT)
        attach(reply, user_input, MessageFileBelongsTo.USER)
        attach(reply, tool, MessageFileBelongsTo.ASSISTANT).url = f"/files/tools/{tool.id}.png"
        attach(retained, shared, MessageFileBelongsTo.USER)
        session.flush()

        result = delete_conversations_batch_in_session(
            session, tenant_id=_TENANT_ID, app_id=_APP_ID, conversation_ids=[origin.id], upper_bound=start, now=start
        )
        assert result.deleted_conversations == 1
        assert not result.candidate_upload_file_ids
        assert not blobs.deleted
        if not model_output:
            assert not result.candidate_tool_file_ids
            return
        assert set(result.candidate_tool_file_ids) == {exclusive.id, shared.id}

    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=blobs.delete)
    reclaim(
        tenant_id=_TENANT_ID,
        task_id=str(uuid4()),
        upload_file_ids=result.candidate_upload_file_ids,
        tool_file_ids=result.candidate_tool_file_ids,
        deadline=monotonic() + 45,
    )
    with sqlite_session_factory() as session:
        assert set(session.scalars(select(ToolFile.id))) == {image.id for image in images if image is not exclusive}
        assert session.scalars(select(MessageFile.upload_file_id)).all() == [shared.id]
    assert blobs.deleted == [exclusive.file_key]


# spec: app-log-deletion/keep-a-file-used-elsewhere
def test_conversation_deletion_preserves_tool_files_reused_without_a_direct_message_file_id(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Only the originating conversation is selected. The surviving references must keep their files usable."""
    start = datetime(2026, 5, 10)
    blobs = _InMemoryBlobStore()
    with sqlite_session_factory.begin() as session:
        _seed_app(session)
        user = _seed_end_user(session, session_id="visitor")
        origin = _seed_conversation(session, created_at=start, from_end_user_id=user.id)
        _seed_message(session, conversation_id=origin.id, created_at=start, from_end_user_id=user.id)
        tools = [
            ToolFile(
                user_id=user.id,
                tenant_id=_TENANT_ID,
                conversation_id=origin.id,
                file_key=f"tools/{name}.png",
                mimetype="image/png",
            )
            for name in ("legacy-url", "remote-url", "input", "canonical", "per-turn", "old-input", "exclusive")
        ]
        session.add_all(tools)
        blobs.blobs.update(tool.file_key for tool in tools)
        legacy, remote, structured, canonical, per_turn, old_input, exclusive = tools
        survivor = _seed_conversation(
            session,
            created_at=start + timedelta(days=2),
            from_end_user_id=user.id,
            inputs={
                "image": {"type": "image", "transfer_method": "tool_file", "tool_file_id": structured.id},
                "preview": {"transfer_method": "tool_file", "reference": build_file_reference(record_id=canonical.id)},
                "note": f"Copied ID: {exclusive.id}",
            },
        )
        message = _seed_message(
            session,
            conversation_id=survivor.id,
            created_at=survivor.created_at,
            from_end_user_id=user.id,
            answer=f"![copied](/files/tools/{exclusive.id}.png)",
        )
        message.inputs = {
            "images": [
                {"transfer_method": "tool_file", "tool_file_id": per_turn.id},
                {"transfer_method": "tool_file", "related_id": old_input.id, "filename": exclusive.file_key},
            ]
        }
        message.message = [{"text": f"Copied ID: {exclusive.id}"}]
        remote_upload = _seed_upload_file(session, blobs, key="upload_files/remote.png")
        session.add(
            MessageFile(
                message_id=message.id,
                type=FileType.IMAGE,
                transfer_method=FileTransferMethod.REMOTE_URL,
                created_by_role=CreatorUserRole.END_USER,
                created_by=user.id,
                upload_file_id=remote_upload.id,
                url=f"https://example.com/files/tools/{remote.id}.png",
            )
        )
        session.add(
            MessageFile(
                message_id=message.id,
                type=FileType.IMAGE,
                transfer_method=FileTransferMethod.TOOL_FILE,
                created_by_role=CreatorUserRole.END_USER,
                created_by=user.id,
                url=f"/files/tools/{legacy.id}.png",
            )
        )

    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blobs.delete,
    )
    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        reclaim_files=build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=blobs.delete),
        clock=_SteppingClock(start + timedelta(days=3)),
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="advanced-chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=ConversationLogDeletionFilters(
                start=start, end=start + timedelta(days=1), annotation_status=ConversationAnnotationFilter.ALL
            ),
        )
    )
    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert result is not None
    assert result.status is LogDeletionStatus.COMPLETED
    assert result.deleted_log_count == 1
    with sqlite_session_factory() as session:
        assert session.get(Conversation, origin.id) is None
        assert session.get(Conversation, survivor.id) is not None
        assert set(session.scalars(select(ToolFile.id))) == {
            legacy.id,
            remote.id,
            structured.id,
            canonical.id,
            per_turn.id,
            old_input.id,
        }
    assert blobs.deleted == [exclusive.file_key]


def test_conversation_deletion_skips_active_executions_and_filters_by_identity_annotation_and_mode(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    t0 = datetime(2026, 5, 11, 10, 0, 0)
    blob_store = _InMemoryBlobStore()

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.CHAT)
        _seed_app(session, app_id=_OTHER_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.COMPLETION)

        end_user_id = _seed_end_user(session, session_id="selected").id
        other_user_id = _seed_end_user(session, session_id="other").id

        # 1. Terminal annotated conversation for the selected end user (1 msg).
        conv_annotated = _seed_conversation(session, created_at=t0, mode=AppMode.CHAT, from_end_user_id=end_user_id)
        msg_ann = _seed_message(session, conversation_id=conv_annotated.id, created_at=t0, from_end_user_id=end_user_id)
        session.add(
            MessageAnnotation(
                app_id=_APP_ID,
                question="q",
                content="a",
                account_id=_ACCOUNT_ID,
                conversation_id=conv_annotated.id,
                message_id=msg_ann.id,
            )
        )

        # 2. Terminal unannotated conversation for another end user.
        conv_other_user = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=1), mode=AppMode.CHAT, from_end_user_id=other_user_id
        )
        _seed_message(session, conversation_id=conv_other_user.id, created_at=t0, from_end_user_id=other_user_id)

        # 3. Empty console conversation (0 messages) for _ACCOUNT_ID -> eligible when account_ids matches.
        conv_empty_console = _seed_conversation(
            session,
            created_at=t0 + timedelta(seconds=2),
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # 4–8. Five active conversations (RUNNING, SCHEDULED, open pause, WAITING legacy HITL, WAITING HITL v2).
        run_running = _seed_workflow_run(session, created_at=t0, status=WorkflowExecutionStatus.RUNNING)
        conv_running = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=3), mode=AppMode.CHAT, from_end_user_id=end_user_id
        )
        _seed_message(
            session,
            conversation_id=conv_running.id,
            created_at=t0,
            from_end_user_id=end_user_id,
            workflow_run_id=run_running.id,
        )

        run_scheduled = _seed_workflow_run(session, created_at=t0, status=WorkflowExecutionStatus.SCHEDULED)
        conv_scheduled = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=4), mode=AppMode.CHAT, from_end_user_id=end_user_id
        )
        _seed_message(
            session,
            conversation_id=conv_scheduled.id,
            created_at=t0,
            from_end_user_id=end_user_id,
            workflow_run_id=run_scheduled.id,
        )

        run_paused = _seed_workflow_run(session, created_at=t0, status=WorkflowExecutionStatus.SUCCEEDED)
        open_pause_blob = "workflow_pauses/open-conv-pause.bin"
        blob_store.blobs.add(open_pause_blob)
        session.add(
            WorkflowPause(
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=run_paused.id,
                state_object_key=open_pause_blob,
                resumed_at=None,
            )
        )
        conv_paused = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=5), mode=AppMode.CHAT, from_end_user_id=end_user_id
        )
        _seed_message(
            session,
            conversation_id=conv_paused.id,
            created_at=t0,
            from_end_user_id=end_user_id,
            workflow_run_id=run_paused.id,
        )

        conv_waiting_legacy = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=6), mode=AppMode.CHAT, from_end_user_id=end_user_id
        )
        session.add(
            HumanInputForm(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                workflow_run_id=None,
                conversation_id=conv_waiting_legacy.id,
                node_id="n1",
                form_definition="{}",
                rendered_content="wait",
                status=HumanInputFormStatus.WAITING,
                expiration_time=t0 + timedelta(hours=1),
            )
        )

        run_v2 = _seed_workflow_run(session, created_at=t0, status=WorkflowExecutionStatus.SUCCEEDED)
        session.add(
            HitlV2Form(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                workflow_run_id=run_v2.id,
                node_execution_id=str(uuid4()),
                form_kind=HumanInputFormKind.RUNTIME,
                status=HumanInputFormStatus.WAITING,
                expiration_time=t0 + timedelta(hours=1),
                global_timeout_deadline=t0 + timedelta(hours=2),
                resolved_form=ResolvedForm(title="Approve?", parts=(), actions=(), legacy_form_content=""),
                submitted_at=None,
                submitted_by_recipient_id=None,
                selected_action_id=None,
                raw_submission_inputs=None,
                normalized_submission_data=None,
            )
        )
        conv_waiting_v2 = _seed_conversation(
            session, created_at=t0 + timedelta(seconds=7), mode=AppMode.CHAT, from_end_user_id=end_user_id
        )
        _seed_message(
            session,
            conversation_id=conv_waiting_v2.id,
            created_at=t0,
            from_end_user_id=end_user_id,
            workflow_run_id=run_v2.id,
        )

        # Completion app: one COMPLETION conv (eligible) + one non-COMPLETION conv (ignored).
        conv_completion_ok = _seed_conversation(
            session,
            app_id=_OTHER_APP_ID,
            created_at=t0,
            mode=AppMode.COMPLETION,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_OTHER_ACCOUNT_ID,
        )
        _seed_message(
            session,
            app_id=_OTHER_APP_ID,
            conversation_id=conv_completion_ok.id,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_OTHER_ACCOUNT_ID,
        )
        conv_completion_wrong_mode = _seed_conversation(
            session,
            app_id=_OTHER_APP_ID,
            created_at=t0,
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_OTHER_ACCOUNT_ID,
        )

        ids = {
            "annotated": conv_annotated.id,
            "other_user": conv_other_user.id,
            "empty_console": conv_empty_console.id,
            "active": (
                conv_running.id,
                conv_scheduled.id,
                conv_paused.id,
                conv_waiting_legacy.id,
                conv_waiting_v2.id,
            ),
            "completion_ok": conv_completion_ok.id,
            "completion_wrong": conv_completion_wrong_mode.id,
        }

    clock = _SteppingClock(t0 + timedelta(hours=1))
    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        batch_size=10,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        previewers={LogDeletionKind.CONVERSATION: deleter},
        clock=clock,
    )

    # Filter: end_user_id OR _ACCOUNT_ID, annotation_status=ALL.
    # Preview excludes the 5 active conversations -> sees conv_annotated (1 msg) + conv_empty_console (0 msgs) = (2, 1).
    filters_all = ConversationLogDeletionFilters(
        start=t0 - timedelta(minutes=1),
        end=t0 + timedelta(minutes=10),
        annotation_status=ConversationAnnotationFilter.ALL,
        end_user_ids=(end_user_id,),
        account_ids=(_ACCOUNT_ID,),
    )
    preview_all = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="chat",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=filters_all,
    )
    assert (preview_all.log_count, preview_all.row_count) == (2, 1)

    # Filter: ANNOTATED only -> sees only conv_annotated (1, 1).
    preview_ann = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="chat",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=ConversationLogDeletionFilters(
            start=t0 - timedelta(minutes=1),
            end=t0 + timedelta(minutes=10),
            annotation_status=ConversationAnnotationFilter.ANNOTATED,
            end_user_ids=(end_user_id,),
            account_ids=(_ACCOUNT_ID,),
        ),
    )
    assert (preview_ann.log_count, preview_ann.row_count) == (1, 1)

    # Filter: NOT_ANNOTATED only -> sees only conv_empty_console (1, 0).
    preview_unann = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="chat",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=ConversationLogDeletionFilters(
            start=t0 - timedelta(minutes=1),
            end=t0 + timedelta(minutes=10),
            annotation_status=ConversationAnnotationFilter.NOT_ANNOTATED,
            end_user_ids=(end_user_id,),
            account_ids=(_ACCOUNT_ID,),
        ),
    )
    assert (preview_unann.log_count, preview_unann.row_count) == (1, 0)

    # Execute filters_all -> deletes 2 conversations (1 message) and skips all 5 active conversations.
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters_all,
        )
    )
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (2, 1, 5)
    assert open_pause_blob in blob_store.blobs

    with sqlite_session_factory() as session:
        assert session.get(Conversation, ids["annotated"]) is None
        assert session.get(Conversation, ids["empty_console"]) is None
        assert session.get(Conversation, ids["other_user"]) is not None
        for active_id in ids["active"]:
            assert session.get(Conversation, active_id) is not None

    # COMPLETION app deletes only Conversation.mode == COMPLETION rows.
    comp_filters = ConversationLogDeletionFilters(
        start=t0 - timedelta(minutes=1),
        end=t0 + timedelta(minutes=10),
        annotation_status=ConversationAnnotationFilter.ALL,
    )
    comp_preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_OTHER_APP_ID,
        app_mode="completion",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=comp_filters,
    )
    assert (comp_preview.log_count, comp_preview.row_count) == (1, 1)
    comp_task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_OTHER_APP_ID,
            app_mode="completion",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=comp_filters,
        )
    )
    comp_res = service.execute_task(tenant_id=_TENANT_ID, app_id=_OTHER_APP_ID, task_id=comp_task.task_id)
    assert comp_res is not None
    assert (comp_res.deleted_log_count, comp_res.deleted_row_count) == (1, 1)
    with sqlite_session_factory() as session:
        assert session.get(Conversation, ids["completion_ok"]) is None
        assert session.get(Conversation, ids["completion_wrong"]) is not None


# spec: app-log-deletion/a-future-end-time-does-not-extend-a-running-task
# spec: app-log-deletion/file-cleanup-fails-after-log-deletion
def test_conversation_deletion_tied_timestamps_cutoff_cancel_lease_loss_and_blob_error(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    t0 = datetime(2026, 5, 12, 12, 0, 0)
    blob_store = _InMemoryBlobStore()

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.AGENT_CHAT)
        tied_ids: list[str] = []
        for idx in range(5):
            conv = _seed_conversation(
                session,
                created_at=t0,
                mode=AppMode.AGENT_CHAT,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=_ACCOUNT_ID,
            )
            _seed_message(
                session,
                conversation_id=conv.id,
                created_at=t0,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=_ACCOUNT_ID,
            )
            tf = ToolFile(
                user_id=_ACCOUNT_ID,
                tenant_id=_TENANT_ID,
                conversation_id=conv.id,
                file_key=f"tools/tied-{idx}.txt",
                mimetype="text/plain",
                name=f"tied-{idx}.txt",
                size=5,
            )
            session.add(tf)
            blob_store.blobs.add(tf.file_key)
            if idx == 0:
                # Transient failure on one post-commit blob must not abort subsequent batches.
                blob_store.fail_once_keys.add(tf.file_key)
            tied_ids.append(conv.id)

        # Post-cutoff conversation created after task submission must survive.
        post_cutoff = _seed_conversation(
            session,
            created_at=t0 + timedelta(minutes=10),
            mode=AppMode.AGENT_CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        post_cutoff_id = post_cutoff.id

    clock = _SteppingClock(t0 + timedelta(minutes=5))
    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        batch_size=2,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        reclaim_files=build_log_deletion_file_cleanup(
            session_factory=sqlite_session_factory, delete_blob=blob_store.delete
        ),
        clock=clock,
    )
    filters = ConversationLogDeletionFilters(
        start=t0 - timedelta(hours=1),
        end=t0 + timedelta(hours=1),
        annotation_status=ConversationAnnotationFilter.ALL,
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="agent-chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (5, 5, 0)
    assert not blob_store.fail_once_keys
    assert blob_store.blobs == {"tools/tied-0.txt"}
    [failure] = [record for record in caplog.records if "left an orphaned blob" in record.getMessage()]
    assert f"tenant={_TENANT_ID} task={task.task_id}" in failure.getMessage()
    assert "file_id=" in failure.getMessage()
    assert "key=tools/tied-0.txt" in failure.getMessage()
    assert vars(failure)["tenant_id"] == _TENANT_ID
    assert vars(failure)["task_id"] == task.task_id
    with sqlite_session_factory() as session:
        for cid in tied_ids:
            assert session.get(Conversation, cid) is None
        assert session.get(Conversation, post_cutoff_id) is not None

    # Stale worker & pre-lock cancel delete ZERO rows and ZERO blobs.
    with sqlite_session_factory.begin() as session:
        guarded = _seed_conversation(
            session,
            created_at=t0 + timedelta(seconds=1),
            mode=AppMode.AGENT_CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        guarded_id = guarded.id
        guarded_key = "tools/must-survive.txt"
        session.add(
            ToolFile(
                user_id=_ACCOUNT_ID,
                tenant_id=_TENANT_ID,
                conversation_id=guarded.id,
                file_key=guarded_key,
                mimetype="text/plain",
                name="survive.txt",
                size=5,
            )
        )
        blob_store.blobs.add(guarded_key)

    task2 = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="agent-chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )
    claimed = store.claim_next_for_task(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        task_id=task2.task_id,
        claim_token="real-worker",
        now=clock(),
        lease_duration=timedelta(seconds=60),
        max_attempts=3,
    )
    assert claimed is not None

    stale = deleter.delete_next_batch(
        task_id=task2.task_id,
        claim_token="stale-worker",
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        filters=filters,
        cutoff_at=claimed.cutoff_at,
        submitted_at=claimed.created_at,
        after_cursor=None,
        clock=clock,
        lease_duration=timedelta(seconds=60),
    )
    assert stale.task is None
    assert guarded_key in blob_store.blobs
    with sqlite_session_factory() as session:
        assert session.get(Conversation, guarded_id) is not None

    store.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task2.task_id, now=clock())
    canceled = deleter.delete_next_batch(
        task_id=task2.task_id,
        claim_token="real-worker",
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        filters=filters,
        cutoff_at=claimed.cutoff_at,
        submitted_at=claimed.created_at,
        after_cursor=None,
        clock=clock,
        lease_duration=timedelta(seconds=60),
    )
    assert canceled.task is not None
    assert canceled.task.cancel_requested is True
    assert guarded_key in blob_store.blobs
    with sqlite_session_factory() as session:
        assert session.get(Conversation, guarded_id) is not None


# spec: app-log-deletion/a-timeout-is-distinguishable-from-an-empty-period
# spec: app-log-deletion/a-future-end-time-does-not-extend-a-running-task
# spec: app-log-deletion/a-conversation-started-long-ago-but-has-newer-messages
@pytest.mark.parametrize(("dialect", "last_microsecond"), [("mysql", 0), ("postgresql", 999999)])
def test_conversation_preview_timeout_unknown_app_and_same_second_cutoff(
    dialect: str,
    last_microsecond: int,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from repositories.log_deletion import conversation_deleter as conversation_deleter_module

    submitted_at = datetime(2026, 6, 1, 10, 0, 5, 250000)
    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.CHAT)
        conv_before = _seed_conversation(
            session,
            created_at=datetime(2026, 6, 1, 10, 0, 4),
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        _seed_message(
            session,
            conversation_id=conv_before.id,
            created_at=datetime(2026, 6, 1, 10, 0, 4),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        conv_same_sec = _seed_conversation(
            session,
            created_at=datetime(2026, 6, 1, 10, 0, 5),
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        before_id, same_sec_id = conv_before.id, conv_same_sec.id
        active_id = _seed_conversation(
            session, created_at=datetime(2026, 6, 1, 10, 0, 4, last_microsecond), mode=AppMode.CHAT
        ).id

    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=lambda _key: None,
    )
    filters = ConversationLogDeletionFilters(
        start=datetime(2026, 6, 1, 10, 0, 0),
        end=datetime(2026, 6, 1, 12, 0, 0),
        annotation_status=ConversationAnnotationFilter.ALL,
    )

    # Tenant/app mismatch returns (0, 0) without leaking data.
    wrong_tenant = deleter.preview(
        tenant_id=_OTHER_TENANT_ID,
        app_id=_APP_ID,
        filters=filters,
        now=submitted_at,
    )
    assert (wrong_tenant.log_count, wrong_tenant.row_count) == (0, 0)

    # Timeout from execute_log_export_count returns (None, None).
    monkeypatch.setattr(conversation_deleter_module, "execute_log_export_count", lambda _session, _stmt: None)
    timed_out = deleter.preview(tenant_id=_TENANT_ID, app_id=_APP_ID, filters=filters, now=submitted_at)
    assert (timed_out.log_count, timed_out.row_count) == (None, None)
    monkeypatch.undo()

    # Exercise both timestamp policies on the same SQLite fixture.
    real_upper_bound = conversation_deleter_module.effective_log_deletion_upper_bound

    def _source_upper_bound(
        *, dialect_name: str, filter_before: datetime, cutoff_at: datetime, submitted_at: datetime
    ) -> datetime:
        del dialect_name
        return real_upper_bound(
            dialect_name=dialect,
            filter_before=filter_before,
            cutoff_at=cutoff_at,
            submitted_at=submitted_at,
        )

    monkeypatch.setattr(conversation_deleter_module, "effective_log_deletion_upper_bound", _source_upper_bound)

    preview = deleter.preview(tenant_id=_TENANT_ID, app_id=_APP_ID, filters=filters, now=submitted_at)
    assert (preview.log_count, preview.row_count) == (2, 1)

    clock = _SteppingClock(submitted_at)
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        clock=clock,
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )
    with sqlite_session_factory.begin() as session:
        # A message inserted at 10:00:05.350 after submission can default to 10:00:05.000.
        message_id = _seed_message(
            session, conversation_id=active_id, created_at=submitted_at.replace(microsecond=0)
        ).id
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (1, 1, 1)
    with sqlite_session_factory() as session:
        assert session.get(Conversation, before_id) is None
        assert session.get(Conversation, same_sec_id) is not None
        assert session.get(Conversation, active_id) is not None
        assert session.get(Message, message_id) is not None


# spec: app-log-deletion/a-conversation-started-long-ago-but-has-newer-messages
# spec: app-log-deletion/activity-after-preview-changes-the-result
def test_conversation_deletion_skips_conversations_with_post_cutoff_or_paused_messages(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    t0 = datetime(2026, 6, 2, 10, 0, 0)
    submitted_at = t0 + timedelta(minutes=10)

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.CHAT)

        # 1. Clean historical conversation -> eligible.
        conv_ok = _seed_conversation(
            session,
            created_at=t0,
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        _seed_message(
            session,
            conversation_id=conv_ok.id,
            created_at=t0 + timedelta(seconds=5),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # 2. A message past the cutoff excludes the conversation from both preview and deletion.
        conv_after_end = _seed_conversation(
            session,
            created_at=t0,
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        after_end_message = _seed_message(
            session,
            conversation_id=conv_after_end.id,
            created_at=submitted_at + timedelta(seconds=5),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # 3. Old conversation that will receive a new message AFTER task submission -> skipped on execute.
        conv_continued_after_submit = _seed_conversation(
            session,
            created_at=t0,
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        original_message = _seed_message(
            session,
            conversation_id=conv_continued_after_submit.id,
            created_at=t0 + timedelta(seconds=10),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

        # 4. Old conversation with a PAUSED message status (even without workflow_run_id) -> excluded & skipped.
        conv_paused_msg = _seed_conversation(
            session,
            created_at=t0,
            mode=AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        paused_msg = _seed_message(
            session,
            conversation_id=conv_paused_msg.id,
            created_at=t0 + timedelta(seconds=15),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )
        paused_msg.status = MessageStatus.PAUSED
        session.flush()

        ok_id = conv_ok.id
        after_end_id = conv_after_end.id
        continued_id = conv_continued_after_submit.id
        paused_id = conv_paused_msg.id

    clock = _SteppingClock(submitted_at)
    deleter = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=lambda _key: None,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.CONVERSATION: deleter},
        previewers={LogDeletionKind.CONVERSATION: deleter},
        clock=clock,
    )
    filters = ConversationLogDeletionFilters(
        start=t0 - timedelta(minutes=5),
        end=submitted_at + timedelta(hours=1),
        annotation_status=ConversationAnnotationFilter.ALL,
    )

    # Preview at submitted_at excludes conv_after_end and conv_paused_msg -> sees conv_ok + conv_continued (2, 2).
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="chat",
        log_kind=LogDeletionKind.CONVERSATION,
        filters=filters,
    )
    assert (preview.log_count, preview.row_count) == (2, 2)

    # Create task at submitted_at (cutoff_at = submitted_at).
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="chat",
            log_kind=LogDeletionKind.CONVERSATION,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )

    # Before worker executes, end user sends a new message in conv_continued_after_submit at submitted_at + 1s.
    with sqlite_session_factory.begin() as session:
        new_message = _seed_message(
            session,
            conversation_id=continued_id,
            created_at=submitted_at + timedelta(seconds=1),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
        )

    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (1, 1, 3)

    with sqlite_session_factory() as session:
        assert session.get(Conversation, ok_id) is None
        assert session.get(Conversation, after_end_id) is not None
        assert session.get(Conversation, continued_id) is not None
        assert session.get(Conversation, paused_id) is not None
        assert set(session.scalars(select(Message.id))) == {
            after_end_message.id,
            original_message.id,
            new_message.id,
            paused_msg.id,
        }
