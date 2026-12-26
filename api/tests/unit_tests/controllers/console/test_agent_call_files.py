"""Read a Call file through real Console admission, SQL and local object storage."""

from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from http import HTTPStatus
from pathlib import Path
from typing import override
from urllib.parse import quote
from uuid import uuid4

import pytest
from sqlalchemy import select

from constants import HEADER_NAME_CSRF_TOKEN
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models.account import Account, AccountStatus, TenantAccountJoin, TenantAccountRole
from models.agent import Agent
from models.agent_call import AgentCall, AgentCallContext, AgentCallFile, AgentCallParentRun
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.model import AppMode, Conversation
from models.tools import ToolFile
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from services.agent_calls.contracts import CallStatus, ParentSurface, PrincipalKind, TargetKind
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message, make_workflow
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


class _RemovedObjectStorage(OpenDALStorage):
    @override
    def load_stream(self, filename: str) -> Generator[bytes]:
        self.delete(filename)
        yield from super().load_stream(filename)


@dataclass(frozen=True, slots=True)
class _LogPaths:
    root_run_id: str
    parent_run_id: str
    call_log: str
    download_prefix: str
    unrelated_download_prefix: str


def _agent_log(harness: Harness, *, source_id: str, other_source_id: str) -> _LogPaths:
    """Create two messages of the same Agent and conversation."""
    agent_id, app_id = harness.create_agent()
    conversation = make_conversation(
        conversation_id=str(uuid4()),
        app_id=app_id,
        mode=AppMode.AGENT,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=harness.account_id,
    )
    root_run_id = agent_app_call_root_id(app_id, source_id)
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).created_by = str(uuid4())
        session.add(conversation)
        for message_id in (source_id, other_source_id):
            session.add(
                make_message(
                    message_id=message_id,
                    app_id=app_id,
                    conversation_id=conversation.id,
                    query="Produce a file",
                    message={},
                    answer="Delivered",
                    from_source=ConversationFromSource.CONSOLE,
                    from_account_id=harness.account_id,
                )
            )
        session.add(
            AgentCallParentRun(
                id=root_run_id,
                tenant_id=harness.tenant_id,
                app_id=app_id,
                root_run_id=root_run_id,
                parent_agent_id=agent_id,
                principal_kind=PrincipalKind.ACCOUNT,
                principal_id=harness.account_id,
                surface=ParentSurface.AGENT_APP,
                deadline_at=naive_utc_now() + timedelta(minutes=1),
                conversation_id=conversation.id,
            )
        )
    messages = f"/console/api/agent/{agent_id}/logs/{conversation.id}/messages"
    call_log = f"{messages}/{source_id}/agent-calls"
    return _LogPaths(root_run_id, root_run_id, call_log, call_log, f"{messages}/{other_source_id}/agent-calls")


def _workflow_log(harness: Harness, *, source_id: str, other_source_id: str, draft: bool = False) -> _LogPaths:
    """Create two runs of one Workflow app and a Call Parent in the first node execution."""
    app = make_app(app_id=str(uuid4()), tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW, created_by=str(uuid4()))
    workflow = make_workflow(
        workflow_id=str(uuid4()),
        tenant_id=harness.tenant_id,
        app_id=app.id,
        version=Workflow.VERSION_DRAFT if draft else "2026-12-06",
        created_by=harness.account_id,
    )
    parent_run_id = str(uuid4())
    node_id = "agent-node"
    source_execution_id, other_execution_id = str(uuid4()), str(uuid4())
    with harness.sessions.begin() as session:
        session.add_all([app, workflow])
        for run_id, execution_id in ((source_id, source_execution_id), (other_source_id, other_execution_id)):
            session.add(
                WorkflowRun(
                    id=run_id,
                    tenant_id=harness.tenant_id,
                    app_id=app.id,
                    workflow_id=workflow.id,
                    type=WorkflowType.WORKFLOW,
                    triggered_from=WorkflowRunTriggeredFrom.DEBUGGING if draft else WorkflowRunTriggeredFrom.APP_RUN,
                    version=workflow.version,
                    graph="{}",
                    inputs="{}",
                    status=WorkflowExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=harness.account_id,
                )
            )
            session.add(
                WorkflowNodeExecutionModel(
                    id=execution_id,
                    node_execution_id=str(uuid4()),
                    node_id=node_id,
                    node_type="agent",
                    title="Agent Node",
                    tenant_id=harness.tenant_id,
                    app_id=app.id,
                    workflow_id=workflow.id,
                    workflow_run_id=run_id,
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    index=1,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=harness.account_id,
                )
            )
            if not draft:
                session.add(
                    WorkflowAppLog(
                        tenant_id=harness.tenant_id,
                        app_id=app.id,
                        workflow_id=workflow.id,
                        workflow_run_id=run_id,
                        created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
                        created_by_role=CreatorUserRole.ACCOUNT,
                        created_by=harness.account_id,
                    )
                )
        session.add(
            AgentCallParentRun(
                id=parent_run_id,
                tenant_id=harness.tenant_id,
                app_id=app.id,
                root_run_id=source_id,
                parent_agent_id=str(uuid4()),
                principal_kind=PrincipalKind.ACCOUNT,
                principal_id=harness.account_id,
                surface=ParentSurface.WORKFLOW,
                deadline_at=naive_utc_now() + timedelta(minutes=1),
                workflow_run_id=source_id,
                parent_node_execution_id=source_execution_id,
            )
        )
    app_path = f"/console/api/apps/{app.id}"
    if draft:
        draft_path = f"{app_path}/workflows/draft/nodes/{node_id}/last-run"
        call_log = f"{draft_path}/{source_execution_id}/agent-calls"
        return _LogPaths(source_id, parent_run_id, call_log, call_log, f"{draft_path}/{other_execution_id}/agent-calls")
    logs = f"{app_path}/workflow-app-logs"
    return _LogPaths(
        source_id,
        parent_run_id,
        f"{logs}/{source_id}/node-executions/{source_execution_id}/agent-calls",
        f"{logs}/{source_id}/agent-calls",
        f"{logs}/{other_source_id}/agent-calls",
    )


def _record_call(harness: Harness, log_paths: _LogPaths) -> str:
    """Record a completed direct Call under an existing log and return its ID."""
    call_id, context_id, target_id = (str(uuid4()) for _ in range(3))
    with harness.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, log_paths.parent_run_id)
        session.add(
            AgentCallContext(
                id=context_id,
                tenant_id=parent.tenant_id,
                app_id=parent.app_id,
                parent_agent_id=parent.parent_agent_id,
                principal_kind=parent.principal_kind,
                principal_id=parent.principal_id,
                surface=parent.surface,
                target_kind=TargetKind.DIFY,
                target_id=target_id,
                conversation_id=parent.conversation_id,
                workflow_run_id=parent.workflow_run_id,
                parent_node_execution_id=parent.parent_node_execution_id,
            )
        )
        session.add(
            AgentCall(
                id=call_id,
                tenant_id=harness.tenant_id,
                parent_run_id=log_paths.parent_run_id,
                root_run_id=log_paths.root_run_id,
                target_kind=TargetKind.DIFY,
                target_id=target_id,
                context_id=context_id,
                idempotency_digest=call_id,
                request_fingerprint="fingerprint",
                status=CallStatus.SUCCEEDED,
            )
        )
    return call_id


@pytest.mark.parametrize(
    ("make_log", "rbac_scene", "unrelated_status"),
    [
        (_agent_log, "agent_log_manage", HTTPStatus.FORBIDDEN),
        (_workflow_log, "app_log_and_annotation", HTTPStatus.FORBIDDEN),
        (partial(_workflow_log, draft=True), "app_view_layout", HTTPStatus.NOT_FOUND),
    ],
)
def test_console_download_checks_current_log_permission_and_exact_call_file(
    harness: Harness,
    rbac_domain: RBACDomain,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_log: Callable[..., _LogPaths],
    rbac_scene: str,
    unrelated_status: HTTPStatus,
) -> None:
    source_id, other_source_id = str(uuid4()), str(uuid4())
    log_paths = make_log(harness, source_id=source_id, other_source_id=other_source_id)
    call_id, file_id = _record_call(harness, log_paths), str(uuid4())
    key, name, content = "protected/file", "报告.txt", b"Delivered proof"
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    storage.save(key, content)
    with harness.sessions.begin() as session:
        file = ToolFile(
            tenant_id=harness.tenant_id,
            user_id=harness.account_id,
            conversation_id=None,
            file_key=key,
            name=name,
            mimetype="text/plain",
            size=len(content),
        )
        file.id = file_id
        session.add(file)
        session.add(
            AgentCallFile(
                id=str(uuid4()),
                tenant_id=harness.tenant_id,
                call_id=call_id,
                file_id=file_id,
                name=name,
                mime_type="text/plain",
                size=len(content),
            )
        )

    detail = harness.client.get(log_paths.call_log, headers=harness.headers, query_string={"call_id": call_id})
    assert detail.status_code == HTTPStatus.OK
    [delivered] = detail.get_json()["detail"]["files"]
    assert delivered["reference"].startswith("dify-file-ref:")
    assert delivered["availability"] == "available"
    path = delivered["download_url"]
    assert path == f"{log_paths.download_prefix}/{call_id}/files/{file_id}"
    response = harness.client.get(path, headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    assert response.data == content
    assert response.headers["Content-Disposition"] == f"attachment; filename*=UTF-8''{quote(name)}"
    assert response.headers["Cache-Control"] == "private, no-store"
    wrong_source = harness.client.get(
        f"{log_paths.unrelated_download_prefix}/{call_id}/files/{file_id}", headers=harness.headers
    )
    assert wrong_source.status_code == unrelated_status
    wrong_file = harness.client.get(path.replace(file_id, str(uuid4())), headers=harness.headers)
    assert wrong_file.status_code == HTTPStatus.FORBIDDEN

    rbac_domain.transport.response = {"allowed": False}
    with config_overrides_context(RBAC_ENABLED=True):
        assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    check = rbac_domain.transport.only_request.json
    assert check is not None
    assert check["scene"] == rbac_scene

    with harness.sessions.begin() as session:
        reviewer = Account(
            email="reviewer@example.test",
            name="Reviewer",
            status=AccountStatus.ACTIVE,
            initialized_at=naive_utc_now(),
        )
        session.add(reviewer)
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=harness.tenant_id, account_id=reviewer.id, role=TenantAccountRole.ADMIN, current=True
            )
        )
    rbac_domain.transport.requests.clear()
    rbac_domain.transport.response = {"allowed": True}
    reviewer_client = harness.client.application.test_client()
    csrf = generate_csrf_token(reviewer.id)
    reviewer_client.set_cookie(_real_cookie_name("csrf_token"), csrf)
    reviewer_headers = {
        "Authorization": f"Bearer {PassportService().issue({'user_id': reviewer.id})}",
        HEADER_NAME_CSRF_TOKEN: csrf,
    }
    with config_overrides_context(RBAC_ENABLED=True):
        denied = reviewer_client.get(path, headers=reviewer_headers)
    assert denied.status_code == HTTPStatus.FORBIDDEN
    assert rbac_domain.transport.only_request.account_id == reviewer.id
    with config_overrides_context(RBAC_ENABLED=True):
        reviewer_detail = reviewer_client.get(
            log_paths.call_log, headers=reviewer_headers, query_string={"call_id": call_id}
        )
    assert reviewer_detail.status_code == HTTPStatus.OK
    [restricted] = reviewer_detail.get_json()["detail"]["files"]
    assert restricted["availability"] == "permission_denied"
    assert restricted["reference"] == delivered["reference"]
    assert "download_url" not in restricted
    assert "source_url" not in restricted

    with harness.sessions.begin() as session:
        session.get_one(ToolFile, file_id).user_id = reviewer.id
    assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    with harness.sessions.begin() as session:
        session.get_one(ToolFile, file_id).user_id = harness.account_id

    with monkeypatch.context() as deletion:
        deletion.setattr(storage, "storage_runner", _RemovedObjectStorage(scheme="fs", root=str(tmp_path)))
        gone = harness.client.get(path, headers=harness.headers)
        assert gone.status_code == HTTPStatus.NOT_FOUND
        assert b"file_deleted" in gone.data

    # The backing object may disappear independently from its metadata.
    assert not storage.exists(key)
    gone = harness.client.get(path, headers=harness.headers)
    assert gone.status_code == HTTPStatus.NOT_FOUND
    assert b"file_deleted" in gone.data

    # An orphaned blob must stay undiscoverable after file metadata is deleted.
    storage.save(key, content)
    with harness.sessions.begin() as session:
        session.delete(session.get_one(ToolFile, file_id))
    gone = harness.client.get(path, headers=harness.headers)
    assert gone.status_code == HTTPStatus.NOT_FOUND
    assert b"file_deleted" in gone.data

    for client, headers, expected in (
        (harness.client, harness.headers, "deleted"),
        (reviewer_client, reviewer_headers, "permission_denied"),
    ):
        with config_overrides_context(RBAC_ENABLED=True):
            refreshed = client.get(log_paths.call_log, headers=headers, query_string={"call_id": call_id})
        assert refreshed.status_code == HTTPStatus.OK
        [unavailable] = refreshed.get_json()["detail"]["files"]
        assert unavailable["availability"] == expected
        assert "download_url" not in unavailable
        assert "source_url" not in unavailable

    # Existing deliveries remain tied to their actual retained Console log source.
    with harness.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, log_paths.parent_run_id)
        if parent.conversation_id:
            session.get_one(Conversation, parent.conversation_id).is_deleted = True
            owner_id = parent.parent_agent_id
        else:
            owner_id = parent.app_id
            if rbac_scene == "app_view_layout":
                workflow = session.get_one(Workflow, session.get_one(WorkflowRun, source_id).workflow_id)
                workflow.version = "2026-12-07"
            else:
                log = session.scalars(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == source_id)).one()
                session.delete(log)
    removed_log = harness.client.get(path, headers=harness.headers)
    assert removed_log.status_code == unrelated_status
    unknown_app = harness.client.get(path.replace(owner_id, str(uuid4())), headers=harness.headers)
    assert unknown_app.status_code == unrelated_status


# spec: agent-v2-conversation-runtime/check-each-output-file-for-the-current-viewer
def test_log_checks_each_delivery_without_disclosing_other_files(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An admitted viewer sees every slot, but only authorized deliveries are checked and linked."""
    paths = _agent_log(harness, source_id=str(uuid4()), other_source_id=str(uuid4()))
    call_id = _record_call(harness, paths)
    sibling_id = _record_call(harness, paths)
    source = "https://files.example"
    expected = {
        "report": "available",
        "other-owner": "permission_denied",
        "missing-object": "deleted",
        "missing-record": "deleted",
        "storage-error": "permission_denied",
    }
    with harness.sessions.begin() as session:
        ids: dict[str, str] = {}
        for name in (*expected, "sibling"):
            file = ToolFile(
                tenant_id=harness.tenant_id,
                user_id=str(uuid4()) if name == "other-owner" else harness.account_id,
                conversation_id=None,
                file_key=f"private/{name}",
                name=name,
                mimetype="text/plain",
                size=7,
            )
            if name != "missing-record":
                session.add(file)
            ids[name] = file.id
            session.add(
                AgentCallFile(
                    id=str(uuid4()),
                    tenant_id=harness.tenant_id,
                    call_id=sibling_id if name == "sibling" else call_id,
                    file_id=file.id,
                    name=name,
                    mime_type=file.mimetype,
                    size=file.size,
                    source_url=f"{source}/private/{name}",
                )
            )
        session.get_one(AgentCall, call_id).output_file_slots = [
            {"variable_name": "main", "variable_type": "file", "file_id": ids["report"]},
            {"variable_name": "outputs", "variable_type": "array[file]", "variable_index": 1, "file_id": ids["report"]},
            {
                "variable_name": "outputs",
                "variable_type": "array[file]",
                "variable_index": 0,
                "file_id": ids["other-owner"],
            },
        ]

    checked: list[str] = []

    def exists(key: str) -> bool:
        """Track the storage checks and simulate an isolated transient error."""
        checked.append(key)
        if key == "private/storage-error":
            raise TimeoutError(key)
        return key == "private/report"

    monkeypatch.setattr(storage, "exists_for_read", exists)
    result = harness.client.get(paths.call_log, headers=harness.headers, query_string={"call_id": call_id})
    assert result.status_code == HTTPStatus.OK
    assert b"private/" not in result.data
    files = result.get_json()["detail"]["files"]
    assert {item["name"]: item["availability"] for item in files} == expected
    assert [(item["variable_name"], item["variable_type"], item["name"]) for item in files[:3]] == [
        ("main", "file", "report"),
        ("outputs", "array[file]", "other-owner"),
        ("outputs", "array[file]", "report"),
    ]
    assert files[0]["download_url"] == files[2]["download_url"]
    assert all("variable_name" not in item and "variable_type" not in item for item in files[3:])
    assert sorted(checked) == ["private/missing-object", "private/report", "private/storage-error"]
    for item in files:
        if item["name"] == "report":
            assert item["download_url"].startswith(f"{paths.download_prefix}/{call_id}/files/")
            assert item["source_url"] == source
        else:
            assert "download_url" not in item
            assert "source_url" not in item
