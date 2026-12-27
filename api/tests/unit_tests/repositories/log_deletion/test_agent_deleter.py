"""Repository and orchestration tests for SQLAlchemyAgentLogDeleter and New Agent preview."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import (
    AgentLogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
)
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import FileTransferMethod, FileType
from models import App, AppMode, Conversation, EndUser, Message, MessageFile, UploadFile
from models.agent import (
    Agent,
    AgentDebugConversation,
    AgentScope,
    AgentSource,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallParentRun
from models.agent_config_entities import WorkflowNodeJobConfig
from models.enums import (
    ConversationFromSource,
    ConversationStatus,
    EndUserType,
    InvokeFrom,
    MessageFileBelongsTo,
    MessageStatus,
    WorkflowRunTriggeredFrom,
)
from models.tools import ToolFile
from models.workflow import (
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from repositories.log_deletion import (
    SQLAlchemyAgentLogDeleter,
    SQLAlchemyLogDeletionTaskRepository,
)
from services.file_adapters import build_log_deletion_file_cleanup
from services.log_deletion import (
    CreateLogDeletionTaskCommand,
    LogDeletionTaskService,
)

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_AGENT_APP_ID = "22222222-2222-2222-2222-222222222222"
_HOST_WORKFLOW_APP_ID = "33333333-3333-3333-3333-333333333333"
_HOST_WORKFLOW_ID = "44444444-4444-4444-4444-444444444444"
_ACCOUNT_ID = "55555555-5555-5555-5555-555555555555"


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

    def delete(self, key: str) -> None:
        if key not in self.blobs:
            raise FileNotFoundError(key)
        self.blobs.remove(key)
        self.deleted.append(key)


@dataclass
class _RecordingWorkspaceCollector:
    collected: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    def __call__(self, *, tenant_id: str, workspace_ids: Sequence[str]) -> None:
        self.collected.append((tenant_id, tuple(workspace_ids)))


def _seed_app(session: Session, *, app_id: str, mode: AppMode, tenant_id: str = _TENANT_ID) -> App:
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


def _seed_end_user(session: Session, *, session_id: str, app_id: str = _AGENT_APP_ID) -> EndUser:
    eu = EndUser(
        tenant_id=_TENANT_ID,
        app_id=app_id,
        type=EndUserType.SERVICE_API,
        session_id=session_id,
    )
    session.add(eu)
    session.flush()
    return eu


def _seed_upload_file(session: Session, blob_store: _InMemoryBlobStore, *, key: str) -> UploadFile:
    upload = UploadFile(
        tenant_id=_TENANT_ID,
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
    app_id: str = _AGENT_APP_ID,
    from_source: ConversationFromSource = ConversationFromSource.API,
    from_end_user_id: str | None = None,
    from_account_id: str | None = None,
    invoke_from: InvokeFrom | None = InvokeFrom.WEB_APP,
) -> Conversation:
    conv = Conversation(
        app_id=app_id,
        mode=AppMode.AGENT,
        name="Agent Conv",
        from_source=from_source,
        from_end_user_id=from_end_user_id,
        from_account_id=from_account_id,
        invoke_from=invoke_from,
        status=ConversationStatus.NORMAL,
    )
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
    app_id: str = _AGENT_APP_ID,
    from_source: ConversationFromSource = ConversationFromSource.API,
    from_end_user_id: str | None = None,
    from_account_id: str | None = None,
    invoke_from: InvokeFrom | None = InvokeFrom.WEB_APP,
    status: MessageStatus = MessageStatus.NORMAL,
) -> Message:
    msg = Message(
        app_id=app_id,
        conversation_id=conversation_id,
        query="hi agent",
        message=[{"text": "hi agent"}],
        answer="hello user",
        from_source=from_source,
        from_end_user_id=from_end_user_id,
        from_account_id=from_account_id,
        invoke_from=invoke_from,
        status=status,
    )
    msg.created_at = created_at
    msg.updated_at = created_at
    session.add(msg)
    session.flush()
    return msg


# spec: app-log-deletion/keep-new-agent-cleanup-separate-from-host-workflows
def test_agent_log_deletion_covers_direct_conversations_and_preserves_host_workflow_runs_and_debug_sessions(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Delete only direct conversations and preserve delegated turns, debug sessions and host runs."""
    t0 = datetime(2026, 5, 15, 12, 0, 0)
    blob_store = _InMemoryBlobStore()
    collector = _RecordingWorkspaceCollector()

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_AGENT_APP_ID, mode=AppMode.AGENT)
        _seed_app(session, app_id=_HOST_WORKFLOW_APP_ID, mode=AppMode.WORKFLOW)

        agent = Agent(
            tenant_id=_TENANT_ID,
            name="Support Agent",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            app_id=_AGENT_APP_ID,
        )
        session.add(agent)
        session.flush()

        # Host workflow app invokes this Agent as a workflow node.
        binding = WorkflowAgentNodeBinding(
            tenant_id=_TENANT_ID,
            app_id=_HOST_WORKFLOW_APP_ID,
            workflow_id=_HOST_WORKFLOW_ID,
            workflow_version="2026-01-01",
            node_id="agent-node-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=agent.id,
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add(binding)

        host_upload = _seed_upload_file(session, blob_store, key="upload_files/host-workflow-file.txt")
        host_run = WorkflowRun(
            tenant_id=_TENANT_ID,
            app_id=_HOST_WORKFLOW_APP_ID,
            workflow_id=_HOST_WORKFLOW_ID,
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="2026-01-01",
            status=WorkflowExecutionStatus.SUCCEEDED,
            inputs=f'{{"file": {{"transfer_method": "local_file", "upload_file_id": "{host_upload.id}"}}}}',
            outputs="{}",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        host_run.created_at = t0
        session.add(host_run)
        session.flush()
        host_app_log = WorkflowAppLog(
            tenant_id=_TENANT_ID,
            app_id=_HOST_WORKFLOW_APP_ID,
            workflow_id=_HOST_WORKFLOW_ID,
            workflow_run_id=host_run.id,
            created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        host_app_log.created_at = t0
        host_node_exec = WorkflowNodeExecutionModel(
            tenant_id=_TENANT_ID,
            app_id=_HOST_WORKFLOW_APP_ID,
            workflow_id=_HOST_WORKFLOW_ID,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            workflow_run_id=host_run.id,
            index=1,
            node_id="agent-node-1",
            node_type="agent",
            title="Support Agent Node",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        host_ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_HOST_WORKFLOW_APP_ID,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=host_run.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-host-run-ws",
        )
        session.add_all([host_app_log, host_node_exec, host_ws])

        # Agent-owned live webapp conversation (2 messages, exclusive upload, exclusive tool file, workspace).
        eu = _seed_end_user(session, session_id="agent-user-1")
        webapp_upload = _seed_upload_file(session, blob_store, key="upload_files/agent-webapp-exclusive.txt")
        webapp_conv = _seed_conversation(session, created_at=t0, from_end_user_id=eu.id, invoke_from=InvokeFrom.WEB_APP)
        webapp_msg_1 = _seed_message(
            session,
            conversation_id=webapp_conv.id,
            created_at=t0 + timedelta(seconds=1),
            from_end_user_id=eu.id,
        )
        _seed_message(
            session,
            conversation_id=webapp_conv.id,
            created_at=t0 + timedelta(seconds=2),
            from_end_user_id=eu.id,
        )
        session.add(
            MessageFile(
                message_id=webapp_msg_1.id,
                type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                created_by_role=CreatorUserRole.END_USER,
                created_by=eu.id,
                belongs_to=MessageFileBelongsTo.USER,
                upload_file_id=webapp_upload.id,
            )
        )
        webapp_tool = ToolFile(
            user_id=eu.id,
            tenant_id=_TENANT_ID,
            conversation_id=webapp_conv.id,
            file_key="tools/agent-webapp-tool.txt",
            mimetype="text/plain",
            name="tool.txt",
            size=12,
        )
        blob_store.blobs.add(webapp_tool.file_key)
        webapp_ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_AGENT_APP_ID,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=webapp_conv.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-agent-webapp-ws",
        )
        session.add_all([webapp_tool, webapp_ws])

        # Direct conversations from the Service API and Explore are in scope alongside the Web App.
        api_user = _seed_end_user(session, session_id="api-user")
        direct_ids = []
        for origin, source, end_user_id, account_id in (
            (InvokeFrom.SERVICE_API, ConversationFromSource.API, api_user.id, None),
            (InvokeFrom.EXPLORE, ConversationFromSource.CONSOLE, None, _ACCOUNT_ID),
        ):
            conversation = _seed_conversation(
                session,
                created_at=t0,
                invoke_from=origin,
                from_source=source,
                from_end_user_id=end_user_id,
                from_account_id=account_id,
            )
            message = _seed_message(
                session,
                conversation_id=conversation.id,
                created_at=t0 + timedelta(seconds=1),
                invoke_from=origin,
                from_source=source,
                from_end_user_id=end_user_id,
                from_account_id=account_id,
            )
            direct_ids.append((conversation.id, message.id))

        # Native delegation writes a conversation and message without a direct invocation source.
        child = _seed_conversation(session, created_at=t0, invoke_from=None)
        child_message = _seed_message(session, conversation_id=child.id, created_at=t0, invoke_from=None)
        parent_id = str(uuid4())
        session.add(
            AgentCall(
                id=child_message.id,
                tenant_id=_TENANT_ID,
                parent_run_id=parent_id,
                root_run_id=parent_id,
                target_kind="dify",
                target_id=agent.id,
                context_id=child.id,
                idempotency_digest="digest",
                request_fingerprint="fingerprint",
                status="succeeded",
            )
        )

        # Studio debug conversation (DEBUGGER + AgentDebugConversation + active workspace) -> MUST stay intact.
        debug_conv = _seed_conversation(
            session,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.DEBUGGER,
        )
        _seed_message(
            session,
            conversation_id=debug_conv.id,
            created_at=t0 + timedelta(seconds=1),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.DEBUGGER,
        )
        debug_link = AgentDebugConversation(
            tenant_id=_TENANT_ID,
            agent_id=agent.id,
            app_id=_AGENT_APP_ID,
            account_id=_ACCOUNT_ID,
            conversation_id=debug_conv.id,
        )
        debug_ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_AGENT_APP_ID,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=debug_conv.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-agent-debug-ws",
        )
        session.add_all([debug_link, debug_ws])

        # Conversation carrying a debugger message even if conversation.invoke_from != DEBUGGER -> MUST stay intact.
        mixed_debug_conv = _seed_conversation(
            session,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
        )
        _seed_message(
            session,
            conversation_id=mixed_debug_conv.id,
            created_at=t0 + timedelta(seconds=1),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.DEBUGGER,
        )

        session.flush()
        ids = {
            "agent": agent.id,
            "binding": binding.id,
            "host_run": host_run.id,
            "host_app_log": host_app_log.id,
            "host_node_exec": host_node_exec.id,
            "host_ws": host_ws.id,
            "host_upload": host_upload.id,
            "webapp_conv": webapp_conv.id,
            "webapp_upload": webapp_upload.id,
            "webapp_tool": webapp_tool.id,
            "webapp_ws": webapp_ws.id,
            "debug_conv": debug_conv.id,
            "debug_link": debug_link.id,
            "debug_ws": debug_ws.id,
            "mixed_debug_conv": mixed_debug_conv.id,
        }

    clock = _SteppingClock(t0 + timedelta(hours=1))
    deleter = SQLAlchemyAgentLogDeleter(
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
        deleters={LogDeletionKind.AGENT: deleter},
        previewers={LogDeletionKind.AGENT: deleter},
        reclaim_files=build_log_deletion_file_cleanup(
            session_factory=sqlite_session_factory, delete_blob=blob_store.delete
        ),
        clock=clock,
    )
    filters = AgentLogDeletionFilters(
        start=t0 - timedelta(hours=1),
        end=t0 + timedelta(hours=1),
    )

    # The Web App has two messages. The Service API and Explore have one each.
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_AGENT_APP_ID,
        app_mode="agent",
        log_kind=LogDeletionKind.AGENT,
        filters=filters,
    )
    assert (preview.log_count, preview.row_count) == (3, 4)

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_AGENT_APP_ID,
            app_mode="agent",
            log_kind=LogDeletionKind.AGENT,
            requested_by=_ACCOUNT_ID,
            filters=filters,
            estimated_count=preview.log_count,
        )
    )
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_AGENT_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (3, 4, 0)

    with sqlite_session_factory() as session:
        for conversation_id, message_id in direct_ids:
            assert session.get(Conversation, conversation_id) is None
            assert session.get(Message, message_id) is None
        assert session.get(Conversation, ids["webapp_conv"]) is None
        assert session.get(UploadFile, ids["webapp_upload"]) is None
        assert session.get(ToolFile, ids["webapp_tool"]) is None
        webapp_ws_row = session.get(AgentWorkspace, ids["webapp_ws"])
        assert webapp_ws_row is not None
        assert webapp_ws_row.status is AgentWorkingResourceStatus.RETIRED

        # External host Workflow App records, workspace, upload, and Agent config/bindings stay untouched.
        assert session.get(Agent, ids["agent"]) is not None
        assert session.get(WorkflowAgentNodeBinding, ids["binding"]) is not None
        assert session.get(WorkflowRun, ids["host_run"]) is not None
        assert session.get(WorkflowAppLog, ids["host_app_log"]) is not None
        assert session.get(WorkflowNodeExecutionModel, ids["host_node_exec"]) is not None
        assert session.get(UploadFile, ids["host_upload"]) is not None
        host_ws_row = session.get(AgentWorkspace, ids["host_ws"])
        assert host_ws_row is not None
        assert host_ws_row.status is AgentWorkingResourceStatus.ACTIVE

        assert session.get(Conversation, child.id) is not None
        assert session.get(Message, child_message.id) is not None
        assert session.get(AgentCall, child_message.id) is not None

        # Studio debug sessions stay untouched.
        assert session.get(Conversation, ids["debug_conv"]) is not None
        assert session.get(AgentDebugConversation, ids["debug_link"]) is not None
        assert session.get(Conversation, ids["mixed_debug_conv"]) is not None
        debug_ws_row = session.get(AgentWorkspace, ids["debug_ws"])
        assert debug_ws_row is not None
        assert debug_ws_row.status is AgentWorkingResourceStatus.ACTIVE

    assert "upload_files/agent-webapp-exclusive.txt" in blob_store.deleted
    assert "tools/agent-webapp-tool.txt" in blob_store.deleted
    assert "upload_files/host-workflow-file.txt" in blob_store.blobs
    assert collector.collected == [(_TENANT_ID, (ids["webapp_ws"],))]


# spec: app-log-deletion/a-conversation-started-long-ago-but-has-newer-messages
# spec: app-log-deletion/activity-after-preview-changes-the-result
# spec: app-log-deletion/a-timeout-is-distinguishable-from-an-empty-period
def test_agent_log_deletion_identity_filters_post_cutoff_skip_non_agent_guard_and_preview_timeout(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from repositories.log_deletion import agent_deleter as agent_deleter_module

    t0 = datetime(2026, 6, 3, 10, 0, 0)
    submitted_at = t0 + timedelta(minutes=10)

    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_AGENT_APP_ID, mode=AppMode.AGENT)
        _seed_app(session, app_id=_HOST_WORKFLOW_APP_ID, mode=AppMode.WORKFLOW)

        end_user_id = _seed_end_user(session, session_id="selected").id
        other_user_id = _seed_end_user(session, session_id="other").id

        # 1. Eligible webapp conversation for the selected user.
        conv_ok = _seed_conversation(session, created_at=t0, from_end_user_id=end_user_id)
        _seed_message(
            session, conversation_id=conv_ok.id, created_at=t0 + timedelta(seconds=1), from_end_user_id=end_user_id
        )

        # 2. The other user is outside the selected scope.
        conv_other_user = _seed_conversation(session, created_at=t0, from_end_user_id=other_user_id)
        _seed_message(
            session,
            conversation_id=conv_other_user.id,
            created_at=t0 + timedelta(seconds=1),
            from_end_user_id=other_user_id,
        )

        # 3. Explore conversation for _ACCOUNT_ID with a PAUSED message -> skipped.
        conv_paused = _seed_conversation(
            session,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
        )
        _seed_message(
            session,
            conversation_id=conv_paused.id,
            created_at=t0 + timedelta(seconds=1),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
            status=MessageStatus.PAUSED,
        )

        # 4. Explore conversation for _ACCOUNT_ID that receives a new message AFTER submission -> skipped.
        conv_continued = _seed_conversation(
            session,
            created_at=t0,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
        )
        _seed_message(
            session,
            conversation_id=conv_continued.id,
            created_at=t0 + timedelta(seconds=2),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
        )

        ok_id = conv_ok.id
        other_conversation_id = conv_other_user.id
        paused_id = conv_paused.id
        continued_id = conv_continued.id

    clock = _SteppingClock(submitted_at)
    deleter = SQLAlchemyAgentLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=lambda _key: None,
        batch_size=1,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.AGENT: deleter},
        previewers={LogDeletionKind.AGENT: deleter},
        clock=clock,
    )
    filters = AgentLogDeletionFilters(
        start=t0 - timedelta(minutes=5),
        end=submitted_at + timedelta(hours=1),
        end_user_ids=(end_user_id,),
        account_ids=(_ACCOUNT_ID,),
    )

    # Non-AGENT app mode returns (0, 0) on direct deleter preview.
    wrong_mode_preview = deleter.preview(
        tenant_id=_TENANT_ID,
        app_id=_HOST_WORKFLOW_APP_ID,
        filters=filters,
        now=submitted_at,
    )
    assert (wrong_mode_preview.log_count, wrong_mode_preview.row_count) == (0, 0)

    # Preview timeout returns (None, None).
    monkeypatch.setattr(agent_deleter_module, "execute_log_export_count", lambda _session, _stmt: None)
    timed_out = deleter.preview(tenant_id=_TENANT_ID, app_id=_AGENT_APP_ID, filters=filters, now=submitted_at)
    assert (timed_out.log_count, timed_out.row_count) == (None, None)
    monkeypatch.undo()

    # Real preview excludes conv_other_user (different user) and conv_paused -> sees conv_ok + conv_continued (2, 2).
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_AGENT_APP_ID,
        app_mode="agent",
        log_kind=LogDeletionKind.AGENT,
        filters=filters,
    )
    assert (preview.log_count, preview.row_count) == (2, 2)

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_AGENT_APP_ID,
            app_mode="agent",
            log_kind=LogDeletionKind.AGENT,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )

    # End user continues conv_continued after submission -> must be skipped without deleting the new message.
    with sqlite_session_factory.begin() as session:
        _seed_message(
            session,
            conversation_id=continued_id,
            created_at=submitted_at + timedelta(seconds=1),
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            invoke_from=InvokeFrom.EXPLORE,
        )

    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_AGENT_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (1, 1, 2)

    with sqlite_session_factory() as session:
        assert session.get(Conversation, ok_id) is None
        assert session.get(Conversation, other_conversation_id) is not None
        assert session.get(Conversation, paused_id) is not None
        assert session.get(Conversation, continued_id) is not None


# spec: app-log-deletion/protect-an-agent-conversation-during-delegation
def test_agent_deletion_rechecks_open_delegations_before_removing_messages(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A turn can register its parent after preview, even if its message predates the cutoff."""
    now = datetime(2026, 6, 3, 12)
    start = now - timedelta(minutes=5)
    with sqlite_session_factory.begin() as session:
        _seed_app(session, app_id=_AGENT_APP_ID, mode=AppMode.AGENT)
        user = _seed_end_user(session, session_id="delegation")
        agent_id = str(uuid4())

        def turn() -> AgentCallParentRun:
            conversation = _seed_conversation(session, created_at=start, from_end_user_id=user.id)
            message = _seed_message(
                session, conversation_id=conversation.id, created_at=start, from_end_user_id=user.id
            )
            root_id = agent_app_call_root_id(_AGENT_APP_ID, message.id)
            return AgentCallParentRun(
                id=root_id,
                root_run_id=root_id,
                tenant_id=_TENANT_ID,
                app_id=_AGENT_APP_ID,
                parent_agent_id=agent_id,
                principal_kind="end_user",
                principal_id=user.id,
                surface="agent_app",
                conversation_id=conversation.id,
                source_message_id=message.id,
                deadline_at=now + timedelta(minutes=10),
            )

        running, late, closed, expired = turn(), turn(), turn(), turn()
        closed.closed_at = now - timedelta(seconds=1)
        expired.deadline_at = now
        session.add_all([running, closed, expired])

    deleter = SQLAlchemyAgentLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _key: None)
    service = LogDeletionTaskService(
        store=SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory),
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.AGENT: deleter},
        previewers={LogDeletionKind.AGENT: deleter},
        clock=_SteppingClock(now),
    )
    filters = AgentLogDeletionFilters(start=start, end=now - timedelta(minutes=1))
    preview = deleter.preview(tenant_id=_TENANT_ID, app_id=_AGENT_APP_ID, filters=filters, now=now)
    assert (preview.log_count, preview.row_count) == (3, 3)

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_AGENT_APP_ID,
            app_mode="agent",
            log_kind=LogDeletionKind.AGENT,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )
    with sqlite_session_factory.begin() as session:
        session.add(late)

    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_AGENT_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (2, 2, 2)
    with sqlite_session_factory() as session:
        for parent in (running, late):
            assert session.get(Conversation, parent.conversation_id) is not None
            assert session.get(Message, parent.source_message_id) is not None
        for parent in (closed, expired):
            assert session.get(Conversation, parent.conversation_id) is None
            assert session.get(Message, parent.source_message_id) is None
