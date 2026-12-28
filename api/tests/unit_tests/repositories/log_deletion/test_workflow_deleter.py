"""Repository and orchestration tests for SQLAlchemyWorkflowLogDeleter and workflow preview."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from psycopg2.errors import LockNotAvailable, QueryCanceled
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from core.human_input_v2.resolved_form import ResolvedForm
from core.workflow.human_input_adapter import DeliveryMethodType
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from domain.log_deletion import (
    LogDeletionKind,
    LogDeletionStatus,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from enums.creator import CreatorUserRole
from extensions.ext_application_services import ApplicationServices
from extensions.ext_storage import storage
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file.helpers import get_signed_file_url
from models import AppMode, Conversation, Message, UploadFile
from models.agent import (
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceOwnerType,
)
from models.enums import (
    AppTriggerType,
    ConversationFromSource,
    ConversationStatus,
    ExecutionOffLoadType,
    WorkflowRunTriggeredFrom,
    WorkflowTriggerStatus,
)
from models.evaluation import EvaluationRunItem, EvaluationRunItemStatus
from models.execution_extra_content import ExecutionExtraContent, HumanInputContent
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentContextSlot,
    ExternalAgentFileLease,
    ExternalAgentInvocation,
    ExternalWorkflowBudget,
)
from models.human_input import (
    HumanInputDelivery,
    HumanInputForm,
    HumanInputFormRecipient,
    HumanInputFormUploadFile,
    HumanInputFormUploadToken,
    RecipientType,
)
from models.human_input_v2 import (
    DeliveryResponse,
    FormViewEvent,
    RecipientSnapshot,
    RecipientSources,
    RecipientSubjectType,
)
from models.human_input_v2 import (
    HumanInputAuditEvent as HitlV2AuditEvent,
)
from models.human_input_v2 import (
    HumanInputDelivery as HitlV2Delivery,
)
from models.human_input_v2 import (
    HumanInputDeliveryAttempt as HitlV2DeliveryAttempt,
)
from models.human_input_v2 import (
    HumanInputForm as HitlV2Form,
)
from models.human_input_v2 import (
    HumanInputRecipient as HitlV2Recipient,
)
from models.log_deletion import AppLogDeletionTask
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    PauseReasonType,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowArchiveLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
    WorkflowType,
)
from repositories.human_input_v2.delivery_attempt_repository import DeliveryStatus
from repositories.human_input_v2.delivery_repository import (
    DeliveryTargetType,
    InitiatorSnapshot,
    SubmissionAuthType,
)
from repositories.log_deletion import (
    SQLAlchemyLogDeletionTaskRepository,
    SQLAlchemyWorkflowLogDeleter,
    effective_log_deletion_upper_bound,
    encode_keyset_cursor,
)
from services.file_adapters import build_log_deletion_file_cleanup
from services.log_deletion import (
    CreateLogDeletionTaskCommand,
    LogDeletionTaskService,
)
from services.upload_file_delivery_service import UploadFileDeliveryNotFoundError
from tests.helpers.unit.model_factories import make_app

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


def _seed_workflow_run(
    session: Session,
    *,
    tenant_id: str = _TENANT_ID,
    app_id: str = _APP_ID,
    status: WorkflowExecutionStatus = WorkflowExecutionStatus.SUCCEEDED,
    triggered_from: WorkflowRunTriggeredFrom = WorkflowRunTriggeredFrom.APP_RUN,
    created_at: datetime,
    created_by_role: CreatorUserRole = CreatorUserRole.ACCOUNT,
    created_by: str = _ACCOUNT_ID,
    with_app_log: bool = True,
    inputs: str | None = "{}",
    outputs: str | None = "{}",
) -> WorkflowRun:
    run = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=_WORKFLOW_ID,
        type=WorkflowType.WORKFLOW,
        triggered_from=triggered_from,
        version="2026-01-01",
        status=status,
        created_by_role=created_by_role,
        created_by=created_by,
        inputs=inputs,
        outputs=outputs,
    )
    run.created_at = created_at
    session.add(run)
    session.flush()
    if with_app_log:
        app_log = WorkflowAppLog(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=_WORKFLOW_ID,
            workflow_run_id=run.id,
            created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
            created_by_role=created_by_role,
            created_by=created_by,
        )
        app_log.created_at = created_at
        session.add(app_log)
    return run


def _seed_upload_file(
    session: Session,
    blob_store: _InMemoryBlobStore,
    *,
    key: str,
    tenant_id: str = _TENANT_ID,
    created_by: str = _ACCOUNT_ID,
) -> UploadFile:
    upload = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.OPENDAL,
        key=key,
        name=key.rsplit("/", 1)[-1],
        size=128,
        extension=".txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=created_by,
        created_at=datetime(2026, 5, 1, 0, 0, 0),
        used=True,
    )
    session.add(upload)
    session.flush()
    blob_store.blobs.add(key)
    return upload


# spec: app-log-deletion/keep-overlapping-history-in-other-scopes
# spec: app-log-deletion/keep-a-file-used-elsewhere
# spec: app-log-deletion/reuse-an-upload-in-two-finished-runs
def test_workflow_hard_deletion_full_cascade_and_shared_upload_preservation(
    sqlite_session_factory: sessionmaker[Session],
    application_service_graph: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t0 = datetime(2026, 5, 10, 12, 0, 0)
    blob_store = _InMemoryBlobStore()
    collector = _RecordingWorkspaceCollector()

    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW))
        # Files used only by finished runs and one shared with an active run.
        exclusive_offload_file = _seed_upload_file(session, blob_store, key="upload_files/exclusive-offload.json")
        exclusive_hitl_file = _seed_upload_file(session, blob_store, key="upload_files/exclusive-hitl.txt")
        reused_file = _seed_upload_file(session, blob_store, key="upload_files/reused-input.pdf")
        reused_file.extension = "pdf"
        reused_file.mime_type = "application/pdf"
        exclusive_lease_file = _seed_upload_file(session, blob_store, key="upload_files/exclusive-lease.txt")
        shared_file = _seed_upload_file(session, blob_store, key="upload_files/shared-across-runs.txt")

        # Target terminal run with every dependent table populated.
        run_inputs = json.dumps(
            {
                "reused": {"transfer_method": "local_file", "upload_file_id": reused_file.id},
                "shared": {"transfer_method": "local_file", "upload_file_id": shared_file.id},
            }
        )
        target_run = _seed_workflow_run(session, created_at=t0, inputs=run_inputs)

        # A finished run outside the window reuses both files. Only the active run protects its input.
        surviving_run = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(days=20),
            inputs=run_inputs,
        )
        _seed_workflow_run(
            session,
            app_id=_OTHER_APP_ID,
            created_at=t0,
            status=WorkflowExecutionStatus.RUNNING,
            inputs=json.dumps({"shared": {"transfer_method": "local_file", "upload_file_id": shared_file.id}}),
        )

        # Archived workflow log covering the same time range must stay untouched.
        archive_log = WorkflowArchiveLog(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_id=_WORKFLOW_ID,
            workflow_run_id=str(uuid4()),
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
            log_id=str(uuid4()),
            log_created_at=t0,
            log_created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
            run_version="2026-01-01",
            run_status=WorkflowExecutionStatus.SUCCEEDED,
            run_triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            run_error=None,
            run_elapsed_time=1.0,
            run_total_tokens=10,
            run_total_steps=2,
            run_created_at=t0,
            run_finished_at=t0 + timedelta(seconds=1),
            run_exceptions_count=0,
            trigger_metadata=None,
        )
        session.add(archive_log)

        # Resumed historical pause + pause reason + exclusive state blob.
        pause_key = "workflow_pauses/target-run-state.bin"
        blob_store.blobs.add(pause_key)
        pause = WorkflowPause(
            workflow_id=_WORKFLOW_ID,
            workflow_run_id=target_run.id,
            state_object_key=pause_key,
            resumed_at=t0 + timedelta(seconds=10),
        )
        session.add(pause)
        session.flush()
        session.add(
            WorkflowPauseReason(
                pause_id=pause.id,
                type_=PauseReasonType.SCHEDULED_PAUSE,
                form_id="",
                message="resumed",
                node_id="node-1",
            )
        )

        # Main node execution + nested WORKFLOW_TOOL node execution (different app_id, same workflow_run_id) + offload.
        node_exec = WorkflowNodeExecutionModel(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_id=_WORKFLOW_ID,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            workflow_run_id=target_run.id,
            index=1,
            node_id="node-1",
            node_type="llm",
            title="LLM",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        nested_tool_exec = WorkflowNodeExecutionModel(
            tenant_id=_TENANT_ID,
            app_id=_OTHER_APP_ID,
            workflow_id=str(uuid4()),
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            workflow_run_id=target_run.id,
            index=2,
            node_id="tool-node-1",
            node_type="tool",
            title="Nested Workflow Tool",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        session.add_all([node_exec, nested_tool_exec])
        session.flush()
        session.add(
            WorkflowNodeExecutionOffload(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                node_execution_id=node_exec.id,
                type_=ExecutionOffLoadType.OUTPUTS,
                file_id=exclusive_offload_file.id,
            )
        )

        # Trigger log.
        session.add(
            WorkflowTriggerLog(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=target_run.id,
                root_node_id="start",
                trigger_metadata="{}",
                trigger_type=AppTriggerType.TRIGGER_WEBHOOK,
                trigger_data="{}",
                inputs="{}",
                outputs="{}",
                status=WorkflowTriggerStatus.SUCCEEDED,
                error=None,
                queue_name="default",
                celery_task_id="celery-1",
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=_ACCOUNT_ID,
            )
        )

        # Legacy Human Input form + delivery + recipient + upload token + upload file + execution extra content.
        legacy_form = HumanInputForm(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=target_run.id,
            form_kind=HumanInputFormKind.RUNTIME,
            node_id="hitl-1",
            form_definition="{}",
            rendered_content="Approve?",
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=t0 + timedelta(hours=1),
        )
        session.add(legacy_form)
        session.flush()
        legacy_delivery = HumanInputDelivery(
            form_id=legacy_form.id,
            delivery_method_type=DeliveryMethodType.WEBAPP,
            channel_payload="{}",
        )
        session.add(legacy_delivery)
        session.flush()
        legacy_recipient = HumanInputFormRecipient(
            form_id=legacy_form.id,
            delivery_id=legacy_delivery.id,
            recipient_type=RecipientType.CONSOLE,
            recipient_payload="{}",
        )
        session.add(legacy_recipient)
        session.flush()
        legacy_upload_token = HumanInputFormUploadToken(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            form_id=legacy_form.id,
            recipient_id=legacy_recipient.id,
            token=f"tok-{uuid4().hex}",
        )
        session.add(legacy_upload_token)
        session.flush()
        session.add(
            HumanInputFormUploadFile(
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                form_id=legacy_form.id,
                upload_file_id=exclusive_hitl_file.id,
                upload_token_id=legacy_upload_token.id,
            )
        )
        session.add(
            HumanInputContent.new(
                workflow_run_id=target_run.id,
                form_id=legacy_form.id,
                message_id=None,
            )
        )

        # HITL v2 form + recipient + delivery + attempt + audit event.
        v2_form = HitlV2Form(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            workflow_run_id=target_run.id,
            node_execution_id=node_exec.id,
            status=HumanInputFormStatus.SUBMITTED,
            expiration_time=t0 + timedelta(hours=1),
            global_timeout_deadline=t0 + timedelta(hours=2),
            resolved_form=ResolvedForm(title="Review", parts=(), actions=(), legacy_form_content=""),
            submitted_at=t0 + timedelta(seconds=5),
            submitted_by_recipient_id=None,
            selected_action_id="approve",
            raw_submission_inputs="{}",
            normalized_submission_data="{}",
        )
        session.add(v2_form)
        session.flush()
        v2_recipient = HitlV2Recipient(
            tenant_id=_TENANT_ID,
            form_id=v2_form.id,
            subject_type=RecipientSubjectType.EMAIL,
            subject_value="reviewer@example.com",
            sources=RecipientSources(()),
            snapshot=RecipientSnapshot(name="Reviewer"),
        )
        session.add(v2_recipient)
        session.flush()
        v2_delivery = HitlV2Delivery(
            tenant_id=_TENANT_ID,
            form_id=v2_form.id,
            token_hash="a" * 64,
            recipient_id=v2_recipient.id,
            auth_type=SubmissionAuthType.CONSOLE,
            target_type=DeliveryTargetType.INITIATOR,
            target_snapshot=InitiatorSnapshot(protected_form_token="enc-tok"),
        )
        session.add(v2_delivery)
        session.flush()
        session.add(
            HitlV2DeliveryAttempt(
                tenant_id=_TENANT_ID,
                form_id=v2_form.id,
                delivery_id=v2_delivery.id,
                status=DeliveryStatus.SUCCEEDED,
                error_message=None,
                response=DeliveryResponse({}),
            )
        )
        session.add(
            HitlV2AuditEvent(
                tenant_id=_TENANT_ID,
                form_id=v2_form.id,
                payload=FormViewEvent(viewer_ip_address="127.0.0.1"),
            )
        )

        # External Agent invocation + command + file lease (with temp blob) + context slot + workflow budget.
        invocation_id = str(uuid4())
        temp_lease_key = "external_agent_temp/lease-copy.bin"
        blob_store.blobs.add(temp_lease_key)
        session.add(
            ExternalAgentInvocation(
                id=invocation_id,
                tenant_id=_TENANT_ID,
                agent_id=str(uuid4()),
                request_key=f"req-{invocation_id}",
                execution_key=f"exec-{uuid4().hex[:12]}",
                origin="workflow",
                app_id=_APP_ID,
                workflow_run_id=target_run.id,
                node_execution_id=node_exec.id,
            )
        )
        session.add(
            ExternalAgentCommand(
                id=str(uuid4()),
                tenant_id=_TENANT_ID,
                invocation_id=invocation_id,
                command_key=f"cmd-{invocation_id}",
                kind="poll",
                next_run_at=t0 + timedelta(seconds=30),
            )
        )
        session.add(
            ExternalAgentFileLease(
                id=str(uuid4()),
                tenant_id=_TENANT_ID,
                file_id=exclusive_lease_file.id,
                owner_id=_ACCOUNT_ID,
                purpose="input",
                expires_at=t0 + timedelta(hours=1),
                invocation_id=invocation_id,
                storage_key=temp_lease_key,
                temporary_copy=True,
            )
        )
        slot_key = f"slot-{uuid4().hex[:12]}"
        session.add(
            ExternalAgentContextSlot(
                key=slot_key,
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                conversation_id=str(uuid4()),
                node_id="ext-1",
                agent_id=str(uuid4()),
                connection_revision_id=str(uuid4()),
                binding_epoch="v1",
                reserved_invocation_id=invocation_id,
            )
        )
        session.add(
            ExternalWorkflowBudget(
                workflow_run_id=target_run.id,
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                deadline=t0 + timedelta(hours=1),
            )
        )

        # AgentWorkspace owned by target_run must be retired and enqueued for collection.
        workspace = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=target_run.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-ws-1",
        )
        session.add(workspace)
        session.flush()
        workspace_id = workspace.id
        target_run_id = target_run.id
        surviving_run_id = surviving_run.id
        reclaimed_ids = {
            exclusive_offload_file.id,
            exclusive_hitl_file.id,
            reused_file.id,
        }
        leased_file_id = exclusive_lease_file.id
        shared_file_id = shared_file.id

    clock = _SteppingClock(t0 + timedelta(days=1))
    deleter = SQLAlchemyWorkflowLogDeleter(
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
        deleters={LogDeletionKind.WORKFLOW: deleter},
        previewers={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=build_log_deletion_file_cleanup(
            session_factory=sqlite_session_factory, delete_blob=blob_store.delete
        ),
        clock=clock,
    )

    filters = WorkflowLogDeletionFilters(
        created_at_after=t0 - timedelta(hours=1),
        created_at_before=t0 + timedelta(hours=1),
        status=WorkflowTerminalStatus.SUCCEEDED,
    )
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="workflow",
        log_kind=LogDeletionKind.WORKFLOW,
        filters=filters,
    )
    assert preview.log_count == 1
    assert preview.row_count == 1

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=filters,
            estimated_count=preview.log_count,
        )
    )
    form_operations: list[str] = []

    @event.listens_for(sqlite_session_factory, "do_orm_execute")
    def observe_form_locks(state: ORMExecuteState) -> None:
        """Inspect the lock request before SQLite strips FOR UPDATE during compilation."""
        if state.is_select and state.bind_mapper is not None and state.bind_mapper.class_ is HumanInputForm:
            if "ORDER BY human_input_forms.id FOR UPDATE" in str(state.statement):
                form_operations.append("lock form")
        if state.is_delete and state.bind_mapper is not None and state.bind_mapper.class_ is HumanInputFormUploadToken:
            form_operations.append("delete upload token")

    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert form_operations == ["lock form", "delete upload token"]
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (1, 1, 0)

    # Verify the log cascade and the separate retention rules for External Agent data.
    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, target_run_id) is None
        surviving = session.get(WorkflowRun, surviving_run_id)
        assert surviving is not None
        assert surviving.inputs == run_inputs
        assert session.scalar(select(WorkflowAppLog.id).where(WorkflowAppLog.workflow_run_id == surviving_run_id))
        surviving_inputs = json.loads(surviving.inputs)
        target_app_logs = session.scalar(
            select(func.count(WorkflowAppLog.id)).where(WorkflowAppLog.workflow_run_id == target_run_id)
        )
        assert target_app_logs == 0
        assert session.scalar(select(func.count(WorkflowNodeExecutionModel.id))) == 0
        assert session.scalar(select(func.count(WorkflowNodeExecutionOffload.id))) == 0
        assert session.scalar(select(func.count(WorkflowPause.id))) == 0
        assert session.scalar(select(func.count(WorkflowPauseReason.id))) == 0
        assert session.scalar(select(func.count(WorkflowTriggerLog.id))) == 0
        assert session.scalar(select(func.count(HumanInputForm.id))) == 0
        assert session.scalar(select(func.count(HumanInputDelivery.id))) == 0
        assert session.scalar(select(func.count(HumanInputFormRecipient.id))) == 0
        assert session.scalar(select(func.count(HumanInputFormUploadToken.id))) == 0
        assert session.scalar(select(func.count(HumanInputFormUploadFile.id))) == 0
        assert session.scalar(select(func.count(HitlV2Form.id))) == 0
        assert session.scalar(select(func.count(HitlV2Recipient.id))) == 0
        assert session.scalar(select(func.count(HitlV2Delivery.id))) == 0
        assert session.scalar(select(func.count(HitlV2DeliveryAttempt.id))) == 0
        assert session.scalar(select(func.count(HitlV2AuditEvent.id))) == 0
        assert session.scalar(select(func.count(ExecutionExtraContent.id))) == 0
        invocation = session.get(ExternalAgentInvocation, invocation_id)
        assert invocation is not None
        assert invocation.deleted_at is not None
        assert session.scalars(select(ExternalAgentCommand.state)).one() == "stopped"
        assert session.scalars(select(ExternalAgentFileLease.released_at)).one() is not None
        assert session.get(UploadFile, leased_file_id) is not None
        assert session.scalar(select(func.count(ExternalWorkflowBudget.workflow_run_id))) == 0
        assert session.scalar(select(func.count(WorkflowArchiveLog.id))) == 1

        # Deleting a run does not prove that its remote conversation context is free.
        slot_after = session.get(ExternalAgentContextSlot, slot_key)
        assert slot_after is not None
        assert slot_after.reserved_invocation_id == invocation_id

        # AgentWorkspace retired and scheduled for async collection.
        ws_after = session.get(AgentWorkspace, workspace_id)
        assert ws_after is not None
        assert ws_after.status == AgentWorkingResourceStatus.RETIRED
        assert collector.collected == [(_TENANT_ID, (workspace_id,))]

        for file_id in reclaimed_ids:
            assert session.get(UploadFile, file_id) is None
        assert session.get(UploadFile, shared_file_id) is not None

    assert pause_key in blob_store.deleted
    assert temp_lease_key in blob_store.blobs
    assert "upload_files/exclusive-offload.json" in blob_store.deleted
    assert "upload_files/exclusive-hitl.txt" in blob_store.deleted
    assert "upload_files/reused-input.pdf" in blob_store.deleted
    assert "upload_files/exclusive-lease.txt" in blob_store.blobs
    assert "upload_files/shared-across-runs.txt" in blob_store.blobs

    # Preview and attachment downloads share the same signed file delivery path.
    monkeypatch.setattr(storage, "load_stream", lambda key: iter([key.encode()]))

    def read_input(name: str) -> bytes:
        file_id = surviving_inputs[name]["upload_file_id"]
        query = parse_qs(urlsplit(get_signed_file_url(file_id)).query)
        delivery = application_service_graph.upload_file_delivery.get_signed_file_preview(
            file_id=file_id, timestamp=query["timestamp"][0], nonce=query["nonce"][0], sign=query["sign"][0]
        )
        assert not isinstance(delivery.content, bytes)
        return b"".join(delivery.content)

    assert read_input("shared") == b"upload_files/shared-across-runs.txt"
    with pytest.raises(UploadFileDeliveryNotFoundError):
        read_input("reused")


# spec: app-log-deletion/select-historical-workflow-runs
# spec: app-log-deletion/a-paused-workflow-is-skipped
# spec: app-log-deletion/preserve-a-workflow-run-used-by-an-evaluation
@pytest.mark.parametrize("message_app_id", [_APP_ID, _OTHER_APP_ID])
def test_workflow_filters_cutoff_active_skipping_shared_runs_and_user_ids(
    sqlite_session_factory: sessionmaker[Session],
    message_app_id: str,
) -> None:
    t0 = datetime(2026, 5, 10, 12, 0, 0)
    blob_store = _InMemoryBlobStore()

    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW))
        session.add(make_app(app_id=_OTHER_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.ADVANCED_CHAT))
        end_user_id = str(uuid4())
        # 1. All four live trigger sources are eligible for the selected user or account.
        r_app_run = _seed_workflow_run(
            session,
            created_at=t0,
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        r_webhook = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(seconds=1),
            triggered_from=WorkflowRunTriggeredFrom.WEBHOOK,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        r_schedule = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(seconds=2),
            triggered_from=WorkflowRunTriggeredFrom.SCHEDULE,
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        r_plugin = _seed_workflow_run(session, created_at=t0, triggered_from=WorkflowRunTriggeredFrom.PLUGIN)

        # 2. The other end user is outside the selected scope.
        r_other_user = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(seconds=3),
            created_by_role=CreatorUserRole.END_USER,
            created_by=str(uuid4()),
        )

        # 3. Active runs (running, paused, scheduled) must be skipped and counted in skipped_count.
        r_running = _seed_workflow_run(
            session,
            status=WorkflowExecutionStatus.RUNNING,
            created_at=t0 + timedelta(seconds=4),
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        r_paused = _seed_workflow_run(
            session,
            status=WorkflowExecutionStatus.PAUSED,
            created_at=t0 + timedelta(seconds=5),
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        paused_key = "workflow_pauses/active-paused.bin"
        blob_store.blobs.add(paused_key)
        session.add(
            WorkflowPause(
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=r_paused.id,
                state_object_key=paused_key,
                resumed_at=None,
            )
        )
        r_scheduled = _seed_workflow_run(
            session,
            status=WorkflowExecutionStatus.SCHEDULED,
            created_at=t0 + timedelta(seconds=6),
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )

        # 4. Shared runs (EvaluationRunItem and Message references) must be preserved and counted as skipped.
        r_eval_shared = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(seconds=7),
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        session.add(
            EvaluationRunItem(
                evaluation_run_id=str(uuid4()),
                workflow_run_id=r_eval_shared.id,
                item_index=0,
                status=EvaluationRunItemStatus.COMPLETED,
            )
        )
        r_msg_shared = _seed_workflow_run(
            session,
            created_at=t0 + timedelta(seconds=8),
            created_by_role=CreatorUserRole.END_USER,
            created_by=end_user_id,
        )
        conv = Conversation(
            app_id=message_app_id,
            app_model_config_id=None,
            model_provider=None,
            model_id="",
            mode=AppMode.ADVANCED_CHAT,
            name="chat",
            status=ConversationStatus.NORMAL,
            from_source=ConversationFromSource.API,
            from_end_user_id=end_user_id,
            from_account_id=None,
        )
        session.add(conv)
        session.flush()
        msg = Message(
            app_id=message_app_id,
            model_provider=None,
            model_id="",
            conversation_id=conv.id,
            query="hi",
            message=[],
            message_tokens=0,
            message_unit_price=Decimal(0),
            message_price_unit=Decimal(0),
            answer="ok",
            answer_tokens=0,
            answer_unit_price=Decimal(0),
            answer_price_unit=Decimal(0),
            provider_response_latency=0.0,
            total_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.API,
            from_end_user_id=end_user_id,
            from_account_id=None,
            workflow_run_id=r_msg_shared.id,
        )
        session.add(msg)

        # 5. An app log alone cannot make a debug or pipeline run eligible.
        non_live_ids = tuple(
            _seed_workflow_run(session, created_at=t0, triggered_from=source).id
            for source in (
                WorkflowRunTriggeredFrom.DEBUGGING,
                WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
                WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING,
            )
        )
        r_without_log = _seed_workflow_run(session, created_at=t0, with_app_log=False)
        r_other_app = _seed_workflow_run(session, app_id=_OTHER_APP_ID, created_at=t0 + timedelta(seconds=9))
        r_other_tenant = _seed_workflow_run(session, tenant_id=_OTHER_TENANT_ID, created_at=t0 + timedelta(seconds=9))

        ids = {
            "deleted": (r_app_run.id, r_webhook.id, r_schedule.id, r_plugin.id),
            "kept": (
                r_other_user.id,
                r_running.id,
                r_paused.id,
                r_scheduled.id,
                r_eval_shared.id,
                r_msg_shared.id,
                *non_live_ids,
                r_without_log.id,
                r_other_app.id,
                r_other_tenant.id,
            ),
        }

    # Task submitted at t0 + 30s with an end bound in the future -> cutoff freezes at t0 + 30s.
    submitted_at = t0 + timedelta(seconds=30)
    clock = _SteppingClock(submitted_at)
    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        batch_size=2,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        previewers={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
    )

    filters = WorkflowLogDeletionFilters(
        created_at_after=t0 - timedelta(seconds=10),
        created_at_before=t0 + timedelta(hours=1),
        status=None,
        end_user_ids=(end_user_id,),
        account_ids=(_ACCOUNT_ID,),
    )
    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="workflow",
        log_kind=LogDeletionKind.WORKFLOW,
        filters=filters,
    )
    assert preview.log_count == len(ids["deleted"])

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )

    # New run arrives AFTER task submission (cutoff_at) before the worker runs -> must stay untouched!
    with sqlite_session_factory.begin() as session:
        r_after_cutoff = _seed_workflow_run(
            session,
            created_at=submitted_at + timedelta(seconds=5),
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=_ACCOUNT_ID,
        )
        after_cutoff_id = r_after_cutoff.id

    clock.advance(10)
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert completed.deleted_log_count == preview.log_count
    assert completed.skipped_count == 5

    with sqlite_session_factory() as session:
        for run_id in ids["deleted"]:
            assert session.get(WorkflowRun, run_id) is None
        for run_id in (*ids["kept"], after_cutoff_id):
            assert session.get(WorkflowRun, run_id) is not None
    # Active paused run's blob was NOT deleted.
    assert paused_key in blob_store.blobs


def test_workflow_deletion_handles_post_commit_cleanup_errors_and_protects_blobs_on_lease_loss_or_cancel(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    t0 = datetime(2026, 5, 10, 12, 0, 0)
    blob_store = _InMemoryBlobStore()
    collector = _RecordingWorkspaceCollector()

    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW))
        upload = _seed_upload_file(session, blob_store, key="upload_files/post-commit-reclaim.txt")
        run_1 = _seed_workflow_run(
            session,
            created_at=t0,
            inputs=json.dumps({"doc": {"transfer_method": "local_file", "upload_file_id": upload.id}}),
        )
        run_2 = _seed_workflow_run(session, created_at=t0 + timedelta(seconds=1))
        pause_key_1 = "workflow_pauses/run-1.bin"
        pause_key_2 = "workflow_pauses/run-2.bin"
        blob_store.blobs.update({pause_key_1, pause_key_2})
        # Failing blob delete on batch 1 must not abort batch 1's upload reclamation or batch 2.
        blob_store.fail_once_keys.add(pause_key_1)
        session.add_all(
            [
                WorkflowPause(
                    workflow_id=_WORKFLOW_ID,
                    workflow_run_id=run_1.id,
                    state_object_key=pause_key_1,
                    resumed_at=t0 + timedelta(seconds=5),
                ),
                WorkflowPause(
                    workflow_id=_WORKFLOW_ID,
                    workflow_run_id=run_2.id,
                    state_object_key=pause_key_2,
                    resumed_at=t0 + timedelta(seconds=5),
                ),
            ]
        )
        ws = AgentWorkspace(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=run_1.id,
            owner_scope_key="root",
            backend_workspace_ref="sandbox-post-commit-ws",
        )
        session.add(ws)
        session.flush()
        upload_id, run_1_id, run_2_id, ws_id = upload.id, run_1.id, run_2.id, ws.id

    clock = _SteppingClock(t0 + timedelta(minutes=5))
    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        enqueue_agent_resource_collection=collector,
        batch_size=1,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        reclaim_files=build_log_deletion_file_cleanup(
            session_factory=sqlite_session_factory, delete_blob=blob_store.delete
        ),
        clock=clock,
        max_attempts=3,
    )
    filters = WorkflowLogDeletionFilters(
        created_at_after=t0 - timedelta(hours=1),
        created_at_before=t0 + timedelta(hours=1),
        status=WorkflowTerminalStatus.SUCCEEDED,
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )

    @event.listens_for(sqlite_session_factory, "do_orm_execute")
    def simulate_slow_batch(state: ORMExecuteState) -> None:
        """Spend most of the lease before each checkpoint, leaving cleanup dependent on renewal."""
        if state.is_delete and state.bind_mapper is not None and state.bind_mapper.class_ is WorkflowRun:
            clock.advance(110)

    # Best-effort post-commit blob failure on batch 1 logs warning, still reclaims upload + workspace,
    # and lets batch 2 proceed cleanly to COMPLETED with exact counts.
    started_at = clock()
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert completed.attempt == 1
    assert clock() - started_at == timedelta(seconds=220)
    assert (completed.deleted_log_count, completed.deleted_row_count, completed.skipped_count) == (2, 2, 0)
    [failure] = [
        record for record in caplog.records if "Failed to delete log-deletion storage object" in record.getMessage()
    ]
    assert f"tenant={_TENANT_ID} task={task.task_id} key={pause_key_1}" in failure.getMessage()
    assert vars(failure)["tenant_id"] == _TENANT_ID
    assert vars(failure)["task_id"] == task.task_id
    assert pause_key_2 in blob_store.deleted
    assert "upload_files/post-commit-reclaim.txt" in blob_store.deleted
    assert collector.collected == [(_TENANT_ID, (ws_id,))]
    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, run_1_id) is None
        assert session.get(WorkflowRun, run_2_id) is None
        assert session.get(UploadFile, upload_id) is None

    # Stale worker invoking delete_next_batch with wrong claim token deletes ZERO rows AND ZERO blobs.
    with sqlite_session_factory.begin() as session:
        run_3 = _seed_workflow_run(session, created_at=t0 + timedelta(seconds=2))
        run_3_id = run_3.id
        pause_key_3 = "workflow_pauses/run-3-must-survive.bin"
        blob_store.blobs.add(pause_key_3)
        session.add(
            WorkflowPause(
                workflow_id=_WORKFLOW_ID,
                workflow_run_id=run_3.id,
                state_object_key=pause_key_3,
                resumed_at=t0 + timedelta(seconds=5),
            )
        )
    task2 = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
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
    stale_result = deleter.delete_next_batch(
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
    assert stale_result.task is None
    assert pause_key_3 in blob_store.blobs
    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, run_3_id) is not None

    # If cancel_requested is set before delete_next_batch locks the row, ZERO rows AND ZERO blobs are deleted.
    store.request_cancel(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task2.task_id, now=clock())
    canceled_batch = deleter.delete_next_batch(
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
    assert canceled_batch.task is not None
    assert canceled_batch.task.cancel_requested is True
    assert pause_key_3 in blob_store.blobs
    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, run_3_id) is not None


# spec: app-log-deletion/a-timeout-is-distinguishable-from-an-empty-period
def test_workflow_preview_returns_null_counts_when_query_budget_times_out(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from repositories.log_deletion import workflow_deleter as workflow_deleter_module

    monkeypatch.setattr(workflow_deleter_module, "execute_log_export_count", lambda _session, _stmt: None)

    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=lambda _key: None,
    )
    result = deleter.preview(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        filters=WorkflowLogDeletionFilters(
            created_at_after=datetime(2026, 1, 1, 0, 0, 0),
            created_at_before=datetime(2026, 6, 1, 0, 0, 0),
            status=None,
        ),
        now=datetime(2026, 6, 1, 12, 0, 0),
    )
    assert result.log_count is None
    assert result.row_count is None


def test_mysql_upper_bound_conservatively_excludes_submission_second_in_preview_and_execution(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # PostgreSQL defaults may round to the submission second, but explicit timestamps retain microseconds.
    submitted = datetime(2026, 6, 1, 10, 0, 5, 300000)
    live_end = datetime(2026, 6, 1, 12, 0, 0)
    historical_end = datetime(2026, 5, 31, 23, 59, 59, 999999)

    assert effective_log_deletion_upper_bound(
        dialect_name="postgresql", filter_before=live_end, cutoff_at=submitted, submitted_at=submitted
    ) == datetime(2026, 6, 1, 10, 0, 4, 999999)
    assert (
        effective_log_deletion_upper_bound(
            dialect_name="postgresql", filter_before=historical_end, cutoff_at=historical_end, submitted_at=submitted
        )
        == historical_end
    )
    assert (
        effective_log_deletion_upper_bound(
            dialect_name="sqlite", filter_before=live_end, cutoff_at=submitted, submitted_at=submitted
        )
        == submitted
    )
    assert effective_log_deletion_upper_bound(
        dialect_name="mysql", filter_before=live_end, cutoff_at=submitted, submitted_at=submitted
    ) == datetime(2026, 6, 1, 10, 0, 4)
    assert effective_log_deletion_upper_bound(
        dialect_name="mysql", filter_before=historical_end, cutoff_at=historical_end, submitted_at=submitted
    ) == historical_end.replace(microsecond=0)

    # End-to-end check: simulate MySQL dialect in WorkflowLogDeleter so both preview and deletion
    # exclude a log whose whole-second created_at lands in the submission second (10:00:05).
    from repositories.log_deletion import workflow_deleter as workflow_deleter_module

    def _mysql_upper_bound(
        *,
        dialect_name: str,
        filter_before: datetime,
        cutoff_at: datetime,
        submitted_at: datetime,
    ) -> datetime:
        del dialect_name
        return effective_log_deletion_upper_bound(
            dialect_name="mysql",
            filter_before=filter_before,
            cutoff_at=cutoff_at,
            submitted_at=submitted_at,
        )

    monkeypatch.setattr(workflow_deleter_module, "effective_log_deletion_upper_bound", _mysql_upper_bound)

    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW))
        run_before = _seed_workflow_run(session, created_at=datetime(2026, 6, 1, 10, 0, 4))
        run_same_second = _seed_workflow_run(session, created_at=datetime(2026, 6, 1, 10, 0, 5))
        before_id, same_second_id = run_before.id, run_same_second.id

    clock = _SteppingClock(submitted)
    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=lambda _key: None,
    )
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        previewers={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
    )
    filters = WorkflowLogDeletionFilters(
        created_at_after=datetime(2026, 6, 1, 10, 0, 0),
        created_at_before=live_end,
        status=WorkflowTerminalStatus.SUCCEEDED,
    )

    preview = service.preview_logs(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        app_mode="workflow",
        log_kind=LogDeletionKind.WORKFLOW,
        filters=filters,
    )
    assert preview.log_count == 1

    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert completed.deleted_log_count == 1

    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, before_id) is None
        assert session.get(WorkflowRun, same_second_id) is not None


# spec: app-log-deletion/resume-after-interruption
# spec: app-log-deletion/log-deletion-fails-partway-through
@pytest.mark.parametrize("driver_error", [LockNotAvailable("lock timeout"), QueryCanceled("statement timeout")])
def test_workflow_timeout_rolls_back_only_the_failed_batch_and_retries_only_lock_waits(
    sqlite_session_factory: sessionmaker[Session], driver_error: LockNotAvailable | QueryCanceled
) -> None:
    """A timeout after the second DELETE preserves the first checkpoint. Only lock waits redispatch."""
    t0 = datetime(2026, 5, 10, 12)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW))
        first_id = _seed_workflow_run(session, created_at=t0).id
        second_id = _seed_workflow_run(session, created_at=t0 + timedelta(seconds=1)).id

    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    dispatcher = _RecordingDispatcher()
    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory, delete_blob=_InMemoryBlobStore().delete, batch_size=1
    )
    clock = _SteppingClock(t0 + timedelta(days=1))
    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=dispatcher,
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=WorkflowLogDeletionFilters(
                created_at_after=t0 - timedelta(hours=1),
                created_at_before=t0 + timedelta(hours=1),
                status=WorkflowTerminalStatus.SUCCEEDED,
            ),
        )
    )

    @event.listens_for(sqlite_session_factory, "before_commit")
    def fail_second_batch(session: Session) -> None:
        """Interrupt the first attempt after the second run is deleted but before its checkpoint commits."""
        for row in session.dirty:
            if isinstance(row, AppLogDeletionTask) and row.attempt == 1 and row.deleted_log_count == 2:
                raise OperationalError(None, None, driver_error)

    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    released = store.get(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert released is not None
    assert released.claim_token is None
    assert released.deleted_log_count == 1
    assert released.last_cursor == encode_keyset_cursor(t0, first_id)
    with sqlite_session_factory() as session:
        assert session.scalars(select(WorkflowRun.id)).all() == [second_id]

    if isinstance(driver_error, QueryCanceled):
        assert result is not None
        assert released.status is LogDeletionStatus.FAILED
        assert released.attempt == 1
        assert dispatcher.dispatched == [(_TENANT_ID, _APP_ID, task.task_id)]
        return

    assert result is None
    assert released.status is LogDeletionStatus.PROCESSING
    assert dispatcher.dispatched == [(_TENANT_ID, _APP_ID, task.task_id)] * 2
    clock.advance(5)
    completed = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert completed is not None
    assert completed.status is LogDeletionStatus.COMPLETED
    assert completed.attempt == 2
    assert completed.deleted_log_count == 2
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(WorkflowRun)) == 0


# spec: app-log-deletion/cancel-while-cleanup-is-in-progress
# spec: app-log-deletion/remove-a-workflow-application-during-log-deletion
@pytest.mark.parametrize("stop_reason", ["cancel", "delete_app", "change_mode"])
def test_workflow_deletion_preserves_committed_progress_when_stopped_between_batches(
    sqlite_session_factory: sessionmaker[Session],
    stop_reason: str,
) -> None:
    same_ts = datetime(2026, 5, 10, 12, 0, 0)
    blob_store = _InMemoryBlobStore()

    with sqlite_session_factory.begin() as session:
        app = make_app(app_id=_APP_ID, tenant_id=_TENANT_ID, mode=AppMode.WORKFLOW)
        session.add(app)
        runs = [_seed_workflow_run(session, created_at=same_ts) for _ in range(4)]
        run_ids = sorted(run.id for run in runs)

    clock = _SteppingClock(same_ts + timedelta(minutes=1))
    store = SQLAlchemyLogDeletionTaskRepository(session_factory=sqlite_session_factory)
    deleter = SQLAlchemyWorkflowLogDeleter(
        session_factory=sqlite_session_factory,
        delete_blob=blob_store.delete,
        batch_size=1,
    )
    batches_seen = 0

    def stop_after_second_batch() -> None:
        nonlocal batches_seen
        batches_seen += 1
        if batches_seen != 2:
            return
        if stop_reason == "cancel":
            service.cancel_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
            return
        with sqlite_session_factory.begin() as session:
            if stop_reason == "delete_app":
                session.delete(app)
            else:
                app.mode = AppMode.ADVANCED_CHAT
                session.add(app)

    service = LogDeletionTaskService(
        store=store,
        queue=_InMemoryWorkspaceQueue(),
        dispatcher=_RecordingDispatcher(),
        deleters={LogDeletionKind.WORKFLOW: deleter},
        clock=clock,
        pace_between_batches=stop_after_second_batch,
    )
    filters = WorkflowLogDeletionFilters(
        created_at_after=same_ts - timedelta(minutes=1),
        created_at_before=same_ts + timedelta(minutes=1),
        status=WorkflowTerminalStatus.SUCCEEDED,
    )
    task = service.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT_ID,
            app_id=_APP_ID,
            app_mode="workflow",
            log_kind=LogDeletionKind.WORKFLOW,
            requested_by=_ACCOUNT_ID,
            filters=filters,
        )
    )

    result = service.execute_task(tenant_id=_TENANT_ID, app_id=_APP_ID, task_id=task.task_id)
    assert result is not None
    assert result.status is (LogDeletionStatus.CANCELED if stop_reason == "cancel" else LogDeletionStatus.COMPLETED)
    assert result.deleted_log_count == 2

    with sqlite_session_factory() as session:
        # First two IDs in deterministic (created_at, id) order were deleted; last two remain intact.
        assert session.get(WorkflowRun, run_ids[0]) is None
        assert session.get(WorkflowRun, run_ids[1]) is None
        assert session.get(WorkflowRun, run_ids[2]) is not None
        assert session.get(WorkflowRun, run_ids[3]) is not None
