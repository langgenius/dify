"""Read a Call file through real Console admission, SQL and local object storage."""

from collections.abc import Callable, Generator
from datetime import timedelta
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
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models.account import Account, AccountStatus, TenantAccountJoin, TenantAccountRole
from models.agent import Agent
from models.agent_call import AgentCall, AgentCallFile, AgentCallParentRun
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.model import AppMode, Conversation
from models.tools import ToolFile
from models.workflow import WorkflowAppLog, WorkflowAppLogCreatedFrom, WorkflowRun, WorkflowType
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from services.agent_calls.contracts import CallStatus, ParentSurface, PrincipalKind, TargetKind
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


class _RemovedObjectStorage(OpenDALStorage):
    @override
    def load_stream(self, filename: str) -> Generator[bytes]:
        self.delete(filename)
        raise FileNotFoundError(filename)


def _agent_log(harness: Harness, *, source_id: str, other_source_id: str) -> tuple[str, str, str]:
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
    return root_run_id, root_run_id, f"/console/api/agent/{agent_id}/logs/{conversation.id}/messages"


def _workflow_log(harness: Harness, *, source_id: str, other_source_id: str) -> tuple[str, str, str]:
    """Create two logged runs of one Workflow app."""
    app = make_app(app_id=str(uuid4()), tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW, created_by=str(uuid4()))
    workflow_id = str(uuid4())
    parent_run_id = str(uuid4())
    with harness.sessions.begin() as session:
        session.add(app)
        for run_id in (source_id, other_source_id):
            session.add(
                WorkflowRun(
                    id=run_id,
                    tenant_id=harness.tenant_id,
                    app_id=app.id,
                    workflow_id=workflow_id,
                    type=WorkflowType.WORKFLOW,
                    triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                    version="2026-12-06",
                    graph="{}",
                    inputs="{}",
                    status=WorkflowExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=harness.account_id,
                )
            )
            session.add(
                WorkflowAppLog(
                    tenant_id=harness.tenant_id,
                    app_id=app.id,
                    workflow_id=workflow_id,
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
                parent_node_execution_id=str(uuid4()),
            )
        )
    return source_id, parent_run_id, f"/console/api/apps/{app.id}/workflow-app-logs"


@pytest.mark.parametrize(
    ("make_log", "rbac_scene"),
    [(_agent_log, "agent_log_manage"), (_workflow_log, "app_log_and_annotation")],
)
def test_console_download_checks_current_log_permission_and_exact_call_file(
    harness: Harness,
    rbac_domain: RBACDomain,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_log: Callable[..., tuple[str, str, str]],
    rbac_scene: str,
) -> None:
    source_id, other_source_id = str(uuid4()), str(uuid4())
    root_run_id, parent_run_id, prefix = make_log(harness, source_id=source_id, other_source_id=other_source_id)
    call_id, file_id = str(uuid4()), str(uuid4())
    key, name, content = "protected/file", "报告.txt", b"Delivered proof"
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    storage.save(key, content)
    with harness.sessions.begin() as session:
        session.add(
            AgentCall(
                id=call_id,
                tenant_id=harness.tenant_id,
                parent_run_id=parent_run_id,
                root_run_id=root_run_id,
                target_kind=TargetKind.DIFY,
                target_id=str(uuid4()),
                idempotency_digest="idempotency",
                request_fingerprint="fingerprint",
                status=CallStatus.SUCCEEDED,
            )
        )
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

    path = f"{prefix}/{source_id}/agent-calls/{call_id}/files/{file_id}"
    response = harness.client.get(path, headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    assert response.data == content
    assert response.headers["Content-Disposition"] == f"attachment; filename*=UTF-8''{quote(name)}"
    assert response.headers["Cache-Control"] == "private, no-store"
    wrong_source = harness.client.get(path.replace(source_id, other_source_id), headers=harness.headers)
    assert wrong_source.status_code == HTTPStatus.FORBIDDEN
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

    # Existing Call history cannot outlive the requesting user's log access.
    with harness.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, parent_run_id)
        if parent.conversation_id:
            session.get_one(Conversation, parent.conversation_id).is_deleted = True
            owner_id = parent.parent_agent_id
        else:
            log = session.scalars(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == source_id)).one()
            session.delete(log)
            owner_id = parent.app_id
    removed_log = harness.client.get(path, headers=harness.headers)
    assert removed_log.status_code == HTTPStatus.FORBIDDEN
    unknown_app = harness.client.get(path.replace(owner_id, str(uuid4())), headers=harness.headers)
    assert unknown_app.status_code == HTTPStatus.FORBIDDEN
