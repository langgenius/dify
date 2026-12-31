import json
from datetime import datetime
from functools import partial
from time import monotonic
from uuid import uuid4

import pytest
from psycopg2.errors import LockNotAvailable, QueryCanceled
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import event, insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.agent import AgentWorkingResourceStatus, AgentWorkspace, AgentWorkspaceOwnerType
from models.enums import ConversationFromSource, ExecutionOffLoadType, WorkflowRunTriggeredFrom
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentContextSlot,
    ExternalAgentFileLease,
    ExternalAgentInvocation,
)
from models.external_agent_trace import (
    ExternalAgentDataTombstone,
    ExternalAgentTraceDelivery,
    ExternalAgentTraceReceipt,
    ExternalAgentTraceRecord,
    ExternalAgentTraceStep,
    ExternalAgentTraceTarget,
    ExternalAgentTraceUsageSummary,
)
from models.model import MessageFile, UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.log_deletion.workflow_run_cleanup import (
    collect_workflow_run_cleanup_artifacts,
    delete_workflow_runs_in_session,
    extract_upload_ids_from_payloads,
)
from services.file_adapters import build_log_deletion_file_cleanup
from tests.helpers.unit.model_factories import make_app, make_conversation, make_upload_file


def test_upload_candidates_exclude_invalid_ids_from_mixed_log_payloads() -> None:
    """One malformed historical ID would abort the whole PostgreSQL UUID lookup."""
    uploaded, compact = uuid4(), uuid4()
    payloads = [
        {"file_kind": "upload_file", "file_id": str(uploaded).upper()},
        {"transfer_method": "local_file", "upload_file_id": compact.hex},
        json.dumps({"icon_type": "image", "icon": "custom"}),
        {"file_kind": "upload_file", "file_id": "not-a-uuid"},
        {"transfer_method": "local_file", "upload_file_id": "invalid"},
        {"transfer_method": "remote_url", "real_file_id": uuid4().urn},
        f"![preview](/files/{uuid4()}/image-preview)",
    ]

    assert extract_upload_ids_from_payloads(payloads) == {str(uploaded), str(compact)}


def test_upload_candidates_preserve_nested_files_in_paragraph_json() -> None:
    upload_id = str(uuid4())
    details = {
        "transfer_method": ["bank", "wire"],
        "receipt": {"transfer_method": "local_file", "upload_file_id": upload_id},
    }

    assert extract_upload_ids_from_payloads([{"details": json.dumps(details)}]) == {upload_id}


@pytest.mark.parametrize(
    ("cause", "expected"),
    [
        (QueryCanceled(), TimeoutError),
        (PyMySQLOperationalError(3024, "statement timeout"), TimeoutError),
        (LockNotAvailable(), OperationalError),
    ],
)
def test_recheck_failed_file_group_uses_current_owners(
    sqlite_session_factory: sessionmaker[Session], cause: Exception, expected: type[Exception]
) -> None:
    """Failed ownership checks keep metadata and blobs. Rechecking must protect a newly attached input."""
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_upload_file(file_id="shared", key="uploads/shared"),
                make_upload_file(file_id="exclusive", key="uploads/exclusive"),
                make_upload_file(file_id="foreign", tenant_id="tenant-2", key="uploads/foreign"),
            ]
        )
    deleted: list[str] = []
    candidates = ("shared", "exclusive", "foreign")
    reclaim = partial(
        build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=deleted.append),
        tenant_id="tenant-1",
        task_id="task-1",
        upload_file_ids=candidates,
        tool_file_ids=(),
    )

    def fail_owner_check(state: ORMExecuteState) -> None:
        """Interrupt the attachment query after locking the candidates."""
        if state.bind_mapper is not None and state.bind_mapper.class_ is MessageFile:
            raise OperationalError(None, None, cause)

    event.listen(sqlite_session_factory, "do_orm_execute", fail_owner_check)
    try:
        with pytest.raises(expected):
            reclaim(deadline=monotonic() + 45)
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", fail_owner_check)
    assert deleted == []
    with sqlite_session_factory.begin() as session:
        assert all(session.get(UploadFile, file_id) is not None for file_id in candidates)
        session.add(make_app())
        session.add(
            make_conversation(
                from_source=ConversationFromSource.API,
                inputs={"doc": {"transfer_method": "local_file", "upload_file_id": "shared"}},
            )
        )

    assert reclaim(deadline=monotonic() + 45) == ("exclusive",)
    assert reclaim(deadline=monotonic() + 45) == ()
    assert deleted == ["uploads/exclusive"]


def test_reclamation_deadline_rolls_back_flushed_metadata(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expiry during metadata removal must roll back deletes and discard pending storage callbacks."""
    with sqlite_session_factory.begin() as session:
        session.add(make_upload_file(file_id="exclusive", key="uploads/exclusive"))
    deleted: list[str] = []
    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=deleted.append)
    deadline = monotonic() + 45

    @event.listens_for(sqlite_session_factory, "after_flush")
    def expire_after_delete(session: Session, _context: object) -> None:
        """Expire the shared deadline once an upload DELETE has reached the database."""
        if session.deleted:
            monkeypatch.setattr("repositories.file.reference_queries.monotonic", lambda: deadline)

    with pytest.raises(TimeoutError):
        reclaim(
            tenant_id="tenant-1", task_id="task-1", upload_file_ids=("exclusive",), tool_file_ids=(), deadline=deadline
        )
    assert deleted == []
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, "exclusive") is not None


def test_reclamation_deadline_skips_only_remaining_blobs_after_commit(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A skipped blob keeps its committed deletion and can be traced by the originating tenant and task."""
    candidates = ("first", "second")
    with sqlite_session_factory.begin() as session:
        session.add_all(make_upload_file(file_id=value, key=f"uploads/{value}") for value in candidates)
    deleted: list[str] = []
    deadline = monotonic() + 45

    def delete_blob(key: str) -> None:
        """Consume the remaining budget on the first storage request."""
        deleted.append(key)
        monkeypatch.setattr("repositories.file.upload_file_reclamation.monotonic", lambda: deadline)

    reclaim = build_log_deletion_file_cleanup(session_factory=sqlite_session_factory, delete_blob=delete_blob)
    released = reclaim(
        tenant_id="tenant-1", task_id="task-42", upload_file_ids=candidates, tool_file_ids=(), deadline=deadline
    )
    assert set(released) == set(candidates)
    assert len(deleted) == 1
    skipped = next(value for value in candidates if f"uploads/{value}" not in deleted)
    [warning] = [record for record in caplog.records if "Skipped blob deletion" in record.getMessage()]
    assert f"tenant=tenant-1 task=task-42 file_id={skipped} key=uploads/{skipped}" in warning.getMessage()
    assert vars(warning)["tenant_id"] == "tenant-1"
    assert vars(warning)["task_id"] == "task-42"
    with sqlite_session_factory() as session:
        assert all(session.get(UploadFile, value) is None for value in candidates)


def _make_run() -> WorkflowRun:
    return WorkflowRun(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        status=WorkflowExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )


def _seed_external_call(session: Session, *, tenant_id: str, run_id: str, call_id: str) -> None:
    """Stage a workflow invocation with pending trace delivery and in-flight command and file writes."""
    now = datetime(2026, 5, 10)
    lease_until = datetime(2030, 5, 10)
    owner = {"tenant_id": tenant_id, "invocation_id": call_id}
    payload = {"body": "private"}
    session.add(
        ExternalAgentInvocation(
            id=call_id,
            tenant_id=tenant_id,
            agent_id="agent",
            request_key=call_id,
            execution_key=call_id,
            origin="production",
            app_id="nested-app",
            tracing_enabled=True,
            workflow_run_id=run_id,
            context_slot_key=call_id,
            request_payload=payload,
            response_payload=payload,
            job_config=payload,
            outputs=payload,
            error_message="private",
            runtime_snapshot={"parts": [payload]},
        )
    )
    session.add(
        ExternalAgentCommand(
            **owner,
            id=call_id,
            command_key=call_id,
            kind="poll",
            next_run_at=now,
            state="leased",
            lease_token="in-flight",
            lease_until=lease_until,
        )
    )
    session.add(
        ExternalAgentFileLease(
            **owner,
            id=call_id,
            file_id=f"file-{call_id}",
            owner_id="user",
            purpose="output",
            storage_key=f"copy/{call_id}",
            expires_at=lease_until,
            write_state="planned",
            write_lease_until=lease_until,
        )
    )
    session.add(ExternalAgentTraceRecord(**owner, agent_id="agent", state="received"))
    session.add(
        ExternalAgentTraceReceipt(
            **owner,
            id=call_id,
            receipt_key="receipt",
            payload_hash="hash",
            source_id="source",
            dialect="trace",
            received_at=now,
        )
    )
    session.execute(
        insert(ExternalAgentTraceStep).values(
            **owner,
            id=call_id,
            step_key="step",
            payload_hash="hash",
            trace_path=["step"],
            remote_trace_id="trace",
            remote_step_id="step",
            raw_data=payload,
        )
    )
    session.add(
        ExternalAgentTraceUsageSummary(
            **owner,
            total_tokens=10,
            source_path="usage",
            adapter="trace",
            revision=1,
            updated_at=now,
        )
    )
    destination = dict(
        **owner,
        id=call_id,
        target_kind="app",
        target_id="app-1",
        provider="provider",
        config_revision="1",
        encrypted_config={"secret": "encrypted"},
        capture_content=True,
    )
    session.add(ExternalAgentTraceTarget(**destination))
    session.add(
        ExternalAgentTraceDelivery(**destination, delivery_key=call_id, payload_revision=1, trace_payload=payload)
    )


def test_workflow_deletion_fences_external_calls_without_releasing_inflight_work(sqlite_session: Session) -> None:
    """A rolled-back run must keep its external data. A committed deletion revokes only that run's data."""
    target, other = _make_run(), _make_run()
    sqlite_session.add_all([target, other])
    _seed_external_call(sqlite_session, tenant_id=target.tenant_id, run_id=target.id, call_id="selected")
    _seed_external_call(sqlite_session, tenant_id=other.tenant_id, run_id=other.id, call_id="other")
    _seed_external_call(sqlite_session, tenant_id="tenant-2", run_id=target.id, call_id="foreign")
    sqlite_session.add(
        ExternalAgentContextSlot(
            key="selected",
            tenant_id=target.tenant_id,
            app_id=target.app_id,
            conversation_id="conversation",
            node_id="node",
            agent_id="agent",
            connection_revision_id="revision",
            binding_epoch="epoch",
            reserved_invocation_id="selected",
        )
    )
    tenant_id, app_id, run_id = target.tenant_id, target.app_id, target.id
    sqlite_session.commit()
    delete_run = partial(
        delete_workflow_runs_in_session, sqlite_session, tenant_id=tenant_id, app_id=app_id, run_ids=[run_id]
    )
    assert delete_run().deleted_runs == 1
    sqlite_session.rollback()
    assert sqlite_session.get(WorkflowRun, run_id) is not None
    assert sqlite_session.scalar(select(ExternalAgentDataTombstone.id)) is None
    assert sqlite_session.get(ExternalAgentTraceRecord, "selected") is not None

    artifacts = collect_workflow_run_cleanup_artifacts(sqlite_session, tenant_id=tenant_id, run_ids=[run_id])
    assert artifacts.exclusive_blob_keys == ()
    assert artifacts.candidate_upload_file_ids == ()
    assert delete_run().deleted_runs == 1
    sqlite_session.commit()
    sqlite_session.expire_all()

    assert sqlite_session.get(WorkflowRun, run_id) is None
    [fence] = sqlite_session.scalars(select(ExternalAgentDataTombstone))
    assert (fence.tenant_id, fence.owner_kind, fence.owner_id) == (tenant_id, "workflow_run", run_id)
    call = sqlite_session.get_one(ExternalAgentInvocation, "selected")
    assert call.deleted_at is not None
    assert call.request_payload == call.job_config == {}
    assert call.response_payload is None
    assert call.outputs is None
    assert call.error_message is None
    assert call.runtime_snapshot["deleted"]
    assert call.runtime_snapshot["parts"] == []
    for model in (
        ExternalAgentTraceReceipt,
        ExternalAgentTraceStep,
        ExternalAgentTraceRecord,
        ExternalAgentTraceUsageSummary,
        ExternalAgentTraceTarget,
    ):
        assert set(sqlite_session.scalars(select(model.invocation_id))) == {"other", "foreign"}
    delivery = sqlite_session.get_one(ExternalAgentTraceDelivery, "selected")
    assert delivery.state == "stopped"
    assert delivery.trace_payload == delivery.encrypted_config == {}
    command = sqlite_session.get_one(ExternalAgentCommand, "selected")
    assert (command.state, command.lease_token, command.lease_until) == ("stopped", "in-flight", datetime(2030, 5, 10))
    lease = sqlite_session.get_one(ExternalAgentFileLease, "selected")
    assert lease.released_at is not None
    assert lease.write_state == "planned"
    assert lease.storage_key == "copy/selected"
    assert lease.write_lease_until == datetime(2030, 5, 10)
    assert sqlite_session.get_one(ExternalAgentContextSlot, "selected").reserved_invocation_id == "selected"
    for survivor in ("other", "foreign"):
        assert sqlite_session.get_one(ExternalAgentInvocation, survivor).request_payload == {"body": "private"}
        assert sqlite_session.get_one(ExternalAgentTraceDelivery, survivor).state == "pending"
        assert sqlite_session.get_one(ExternalAgentCommand, survivor).state == "leased"
        assert sqlite_session.get_one(ExternalAgentFileLease, survivor).released_at is None


def test_cleanup_streams_nested_nodes_and_scopes_offloads_to_selected_runs(sqlite_session: Session) -> None:
    target, other = _make_run(), _make_run()
    sqlite_session.add_all([target, other])
    output_ids = [str(uuid4()) for _ in range(67)]

    def add_tool_node(index: int, tenant_id: str, run_id: str) -> None:
        node = WorkflowNodeExecutionModel(
            tenant_id=tenant_id,
            app_id="nested-app",
            workflow_id="nested-workflow",
            workflow_run_id=run_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            index=index,
            node_id=f"node-{index}",
            node_type="tool",
            title="Nested tool",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            outputs=json.dumps({"file_kind": "upload_file", "file_id": output_ids[index]}),
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
        )
        sqlite_session.add(node)
        sqlite_session.add(
            WorkflowNodeExecutionOffload(
                tenant_id=tenant_id,
                app_id=node.app_id,
                node_execution_id=node.id,
                type_=ExecutionOffLoadType.INPUTS,
                file_id=f"offload-{index}",
            )
        )

    # Every selected row has a distinct file, so dropping a partial page cannot go unnoticed.
    for index in range(65):
        add_tool_node(index, target.tenant_id, target.id)
    add_tool_node(65, target.tenant_id, other.id)
    add_tool_node(66, "tenant-2", target.id)
    sqlite_session.flush()

    @event.listens_for(sqlite_session, "do_orm_execute")
    def check_node_stream(state: ORMExecuteState) -> None:
        if state.is_select and state.bind_mapper is not None and state.bind_mapper.class_ is WorkflowNodeExecutionModel:
            assert state.execution_options.get("yield_per")

    try:
        artifacts = collect_workflow_run_cleanup_artifacts(
            sqlite_session, tenant_id=target.tenant_id, run_ids=[target.id]
        )
    finally:
        event.remove(sqlite_session, "do_orm_execute", check_node_stream)
    assert set(artifacts.candidate_upload_file_ids) == set(output_ids[:65]) | {f"offload-{i}" for i in range(65)}

    delete_workflow_runs_in_session(
        sqlite_session, tenant_id=target.tenant_id, app_id=target.app_id, run_ids=[target.id]
    )
    assert set(sqlite_session.scalars(select(WorkflowNodeExecutionModel.index))) == {65, 66}
    assert set(sqlite_session.scalars(select(WorkflowNodeExecutionOffload.file_id))) == {"offload-65", "offload-66"}


def test_delete_workflow_runs_looks_up_workspaces_once_per_batch(sqlite_session: Session) -> None:
    runs = [_make_run() for _ in range(3)]
    # The first run has no workspace. The second needs collection retried. The third is outside the batch.
    workspaces = [
        AgentWorkspace(
            tenant_id=run.tenant_id,
            app_id=run.app_id,
            owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
            owner_id=run.id,
            owner_scope_key="root",
            backend_workspace_ref=f"workspace-{run.id}",
            status=AgentWorkingResourceStatus.RETIRED,
            active_guard=None,
            retired_at=datetime(2026, 5, 10),
        )
        for run in runs[1:]
    ]
    sqlite_session.add_all([*runs, *workspaces])
    sqlite_session.flush()
    workspace_reads = 0

    @event.listens_for(sqlite_session, "do_orm_execute")
    def count_workspace_reads(state: ORMExecuteState) -> None:
        nonlocal workspace_reads
        if state.is_select and state.bind_mapper is not None and state.bind_mapper.class_ is AgentWorkspace:
            workspace_reads += 1

    result = delete_workflow_runs_in_session(
        sqlite_session, tenant_id="tenant-1", app_id="app-1", run_ids=[runs[0].id, runs[1].id]
    )

    assert result.deleted_runs == 2
    assert result.retired_workspace_ids == (workspaces[0].id,)
    assert workspace_reads == 1
