"""Exercise Console Call navigation under real SQL and resource permission checks."""

import json
from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from itertools import starmap
from pathlib import Path
from typing import Required, Unpack
from uuid import uuid4

import pytest
from typing_extensions import TypedDict

from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.agent import Agent
from models.agent_call import AgentCall, AgentCallContext, AgentCallFile, AgentCallParentRun
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.model import AppMode, Conversation, Message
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
from services.agent_calls.contracts import CallStatus, ParentSurface, PrincipalKind, TargetKind
from services.enterprise.base import EnterpriseRequest
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message, make_workflow
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


@pytest.fixture
def grant_log_permissions(rbac_domain: RBACDomain, monkeypatch: pytest.MonkeyPatch) -> Iterator[set[tuple[str, str]]]:
    """Keep the actual RBAC response parser and distinguish each requested resource."""
    grants: set[tuple[str, str]] = set()

    def authorize(
        method: str,
        endpoint: str,
        *,
        tenant_id: str,
        account_id: str | None,
        json: dict[str, object] | None,
        params: dict[str, object] | None,
        timeout: float,
    ) -> dict[str, bool]:
        rbac_domain.transport.send(
            method, endpoint, tenant_id=tenant_id, account_id=account_id, json=json, params=params, timeout=timeout
        )
        assert json is not None
        assert isinstance(json["scene"], str)
        assert isinstance(json["resource_id"], str)
        return {"allowed": (json["scene"], json["resource_id"]) in grants}

    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", authorize)
    with config_overrides_context(RBAC_ENABLED=True):
        yield grants


def _id() -> str:
    return str(uuid4())


class _ParentDetails(TypedDict, total=False, closed=True):
    surface: Required[ParentSurface]
    conversation_id: str | None
    source_message_id: str | None
    parent_call_id: str | None
    native_run_id: str | None
    workflow_run_id: str | None
    parent_node_execution_id: str | None


def _parent(
    harness: Harness, *, parent_id: str, app_id: str, agent_id: str, root_run_id: str, **details: Unpack[_ParentDetails]
) -> AgentCallParentRun:
    return AgentCallParentRun(
        id=parent_id,
        tenant_id=harness.tenant_id,
        app_id=app_id,
        root_run_id=root_run_id,
        parent_agent_id=agent_id,
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=harness.account_id,
        deadline_at=naive_utc_now() + timedelta(minutes=1),
        **details,
    )


def _call(parent: AgentCallParentRun, *, target_id: str, result: str, context_id: str | None = None) -> AgentCall:
    return AgentCall(
        id=_id(),
        tenant_id=parent.tenant_id,
        parent_run_id=parent.id,
        root_run_id=parent.root_run_id,
        target_kind=TargetKind.DIFY,
        target_id=target_id,
        context_id=context_id or _id(),
        idempotency_digest=_id(),
        request_fingerprint=_id(),
        status=CallStatus.SUCCEEDED,
        input_data="Ask the subagent",
        output_data=result,
        terminal_at=naive_utc_now(),
    )


def _context(parent: AgentCallParentRun, call: AgentCall) -> AgentCallContext:
    assert call.context_id is not None
    return AgentCallContext(
        id=call.context_id,
        tenant_id=parent.tenant_id,
        app_id=parent.app_id,
        parent_agent_id=parent.parent_agent_id,
        principal_kind=parent.principal_kind,
        principal_id=parent.principal_id,
        surface=parent.surface,
        target_kind=call.target_kind,
        target_id=call.target_id,
        conversation_id=parent.conversation_id,
        workflow_run_id=parent.workflow_run_id,
        parent_node_execution_id=parent.parent_node_execution_id,
    )


def _conversation(harness: Harness, app_id: str) -> Conversation:
    return make_conversation(
        conversation_id=_id(),
        app_id=app_id,
        mode=AppMode.AGENT,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=harness.account_id,
    )


def _message(harness: Harness, app_id: str, conversation_id: str, message_id: str) -> Message:
    return make_message(
        message_id=message_id,
        app_id=app_id,
        conversation_id=conversation_id,
        query="Delegate",
        message={},
        answer="Done",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=harness.account_id,
    )


def test_parent_handoff_and_native_child_logs_share_identity_and_reevaluate_independent_grants(
    harness: Harness,
    grant_log_permissions: set[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    agent_a, app_a = harness.create_agent(name="Parent A")
    agent_b, app_b = harness.create_agent(name="Delegate B")
    agent_c, _ = harness.create_agent(name="Delegate C")
    conversation_a, conversation_b = _conversation(harness, app_a), _conversation(harness, app_b)
    message_a, old_message_a, native_b = _id(), _id(), _id()
    root_a, old_root_a = (agent_app_call_root_id(app_a, message_id) for message_id in (message_a, old_message_a))
    parent_a, old_parent = (
        _parent(
            harness,
            parent_id=root,
            app_id=app_a,
            agent_id=agent_a,
            root_run_id=root,
            surface=ParentSurface.AGENT_APP,
            conversation_id=conversation_a.id,
            source_message_id=source_id,
        )
        for root, source_id in ((root_a, message_a), (old_root_a, old_message_a))
    )
    first_ab = _call(old_parent, target_id=agent_b, result="Older exchange", context_id=conversation_b.id)
    handoff_ab = _call(parent_a, target_id=agent_b, result="A and B exchanged this", context_id=conversation_b.id)
    handoff_ab.execution_ref = native_b
    handoff_ab.previous_call_id = first_ab.id
    parent_b = _parent(
        harness,
        parent_id=handoff_ab.id,
        app_id=app_b,
        agent_id=agent_b,
        root_run_id=root_a,
        surface=ParentSurface.AGENT_APP,
        parent_call_id=handoff_ab.id,
        conversation_id=conversation_b.id,
        native_run_id=native_b,
    )
    handoff_bc = _call(parent_b, target_id=agent_c, result="Private B to C exchange")
    log_b = _message(harness, app_b, conversation_b.id, handoff_ab.id)
    log_b.message_metadata = json.dumps(
        {
            "agent_call": {
                "call_id": handoff_ab.id,
                "context_id": conversation_b.id,
                "root_run_id": root_a,
                "parent_run_id": parent_a.id,
                "native_run_id": native_b,
                "snapshot_id": None,
            }
        }
    )
    file = ToolFile(
        tenant_id=harness.tenant_id,
        user_id=harness.account_id,
        conversation_id=conversation_b.id,
        file_key="proof/child.txt",
        name="child.txt",
        mimetype="text/plain",
        size=4,
        agent_run_id=_id(),
    )
    attachment = AgentCallFile(
        id=_id(),
        tenant_id=harness.tenant_id,
        call_id=handoff_bc.id,
        file_id=file.id,
        name=file.name,
        mime_type=file.mimetype,
        size=file.size,
    )
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    storage.save(file.file_key, b"only")
    with harness.sessions.begin() as session:
        for agent_id in (agent_a, agent_b, agent_c):
            session.get_one(Agent, agent_id).created_by = _id()
        session.add_all(
            [
                conversation_a,
                conversation_b,
                _message(harness, app_a, conversation_a.id, message_a),
                _message(harness, app_a, conversation_a.id, old_message_a),
                log_b,
                parent_a,
                old_parent,
                parent_b,
                handoff_ab,
                first_ab,
                handoff_bc,
                file,
                attachment,
                _context(parent_a, handoff_ab),
                _context(parent_b, handoff_bc),
            ]
        )

    grant_log_permissions.add(("agent_log_manage", agent_a))
    a_path = f"/console/api/agent/{agent_a}/logs/{conversation_a.id}/messages/{message_a}/agent-calls"
    b_path = f"/console/api/agent/{agent_b}/logs/agent-calls/{handoff_ab.id}"
    nested_file = f"{b_path}/children/{handoff_bc.id}/files/{file.id}"
    list_response = harness.client.get(a_path, headers=harness.headers)
    assert list_response.status_code == HTTPStatus.OK
    assert [item["call_id"] for item in list_response.get_json()["page"]["items"]] == [handoff_ab.id]
    detail_response = harness.client.get(a_path, query_string={"call_id": handoff_ab.id}, headers=harness.headers)
    assert detail_response.status_code == HTTPStatus.OK
    detail = detail_response.get_json()["detail"]
    assert detail["output"] == "A and B exchanged this"
    assert "target_execution" not in detail
    assert detail["previous_location"]["call_id"] == first_ab.id
    assert detail["previous_location"]["message_id"] == old_message_a
    assert (
        harness.client.get(a_path, query_string={"call_id": handoff_bc.id}, headers=harness.headers).status_code == 404
    )
    assert harness.client.get(b_path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(nested_file, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(f"{a_path}/{handoff_bc.id}/files/{file.id}", headers=harness.headers).status_code == 403

    grant_log_permissions.add(("agent_log_manage", agent_b))
    detail = harness.client.get(a_path, query_string={"call_id": handoff_ab.id}, headers=harness.headers).get_json()[
        "detail"
    ]
    assert detail["target_execution"]["message_id"] == handoff_ab.id
    assert detail["target_execution"]["execution_id"] == native_b
    target = harness.client.get(b_path, headers=harness.headers).get_json()
    assert target["target_execution"] == detail["target_execution"]
    assert [item["call_id"] for item in target["page"]["items"]] == [handoff_bc.id]
    descendant = harness.client.get(b_path, query_string={"call_id": handoff_bc.id}, headers=harness.headers).get_json()
    assert descendant["detail"]["output"] == "Private B to C exchange"
    assert harness.client.get(nested_file, headers=harness.headers).get_data() == b"only"

    grant_log_permissions.remove(("agent_log_manage", agent_b))
    assert harness.client.get(b_path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(nested_file, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN


def test_workflow_node_attempts_are_scoped_and_full_workflow_navigation_has_its_own_permission(
    harness: Harness, grant_log_permissions: set[tuple[str, str]]
) -> None:
    app = make_app(app_id=_id(), tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW, created_by=_id())
    workflow = make_workflow(workflow_id=_id(), tenant_id=harness.tenant_id, app_id=app.id, version="2026-12-06")
    draft = make_workflow(workflow_id=_id(), tenant_id=harness.tenant_id, app_id=app.id)

    def run(workflow_id: str, source: WorkflowRunTriggeredFrom) -> WorkflowRun:
        return WorkflowRun(
            id=_id(),
            tenant_id=harness.tenant_id,
            app_id=app.id,
            workflow_id=workflow_id,
            type=WorkflowType.WORKFLOW,
            triggered_from=source,
            version="2026-12-06",
            graph="{}",
            inputs="{}",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by=harness.account_id,
            created_by_role=CreatorUserRole.ACCOUNT,
        )

    published_run = run(workflow.id, WorkflowRunTriggeredFrom.APP_RUN)
    debug_run = run(draft.id, WorkflowRunTriggeredFrom.DEBUGGING)

    def execution(run: WorkflowRun) -> WorkflowNodeExecutionModel:
        return WorkflowNodeExecutionModel(
            id=_id(),
            node_execution_id=_id(),
            node_id="agent-node",
            tenant_id=harness.tenant_id,
            app_id=app.id,
            workflow_id=run.workflow_id,
            workflow_run_id=run.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            index=1,
            node_type="agent",
            title="Agent Node",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by=harness.account_id,
            created_by_role=CreatorUserRole.ACCOUNT,
        )

    published_node, other_node, debug_node = execution(published_run), execution(published_run), execution(debug_run)
    agent_id, target_id = _id(), _id()

    def parent(node: WorkflowNodeExecutionModel) -> AgentCallParentRun:
        assert node.workflow_run_id is not None
        return _parent(
            harness,
            parent_id=_id(),
            root_run_id=node.workflow_run_id,
            app_id=app.id,
            agent_id=agent_id,
            surface=ParentSurface.WORKFLOW,
            workflow_run_id=node.workflow_run_id,
            parent_node_execution_id=node.node_execution_id,
        )

    parents = [parent(node) for node in (published_node, published_node, other_node, debug_node)]
    calls = [_call(owner, target_id=target_id, result=f"Attempt {index}") for index, owner in enumerate(parents)]
    with harness.sessions.begin() as session:
        session.add_all(
            [app, workflow, draft, published_run, debug_run, published_node, other_node, debug_node, *parents, *calls]
        )
        session.add_all(starmap(_context, zip(parents, calls, strict=True)))
        session.add(
            WorkflowAppLog(
                tenant_id=harness.tenant_id,
                app_id=app.id,
                workflow_id=workflow.id,
                workflow_run_id=published_run.id,
                created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=harness.account_id,
            )
        )

    prefix = f"/console/api/apps/{app.id}"
    path = f"{prefix}/workflow-app-logs/{published_run.id}/node-executions/{published_node.id}/agent-calls"
    assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(("app_log_and_annotation", app.id))
    first = harness.client.get(path, query_string={"limit": 1}, headers=harness.headers).get_json()
    assert "workflow" not in first
    second = harness.client.get(
        path, query_string={"limit": 1, "after_call_id": first["page"]["next_call_id"]}, headers=harness.headers
    ).get_json()
    assert {page["page"]["items"][0]["call_id"] for page in (first, second)} == {calls[0].id, calls[1].id}
    assert harness.client.get(path, query_string={"call_id": calls[2].id}, headers=harness.headers).status_code == 404
    assert (
        harness.client.get(path.replace(published_node.id, debug_node.id), headers=harness.headers).status_code == 404
    )
    assert (
        harness.client.get(
            path.replace(published_run.id, debug_run.id).replace(published_node.id, debug_node.id),
            headers=harness.headers,
        ).status_code
        == 404
    )

    grant_log_permissions.add(("app_create_and_management", app.id))
    assert harness.client.get(path, headers=harness.headers).get_json()["workflow"] == {
        "app_id": app.id,
        "run_id": published_run.id,
    }
    last_run = f"{prefix}/workflows/draft/nodes/agent-node/last-run/{debug_node.id}/agent-calls"
    assert harness.client.get(last_run, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(("app_view_layout", app.id))
    result = harness.client.get(last_run, headers=harness.headers).get_json()
    assert [item["call_id"] for item in result["page"]["items"]] == [calls[3].id]
    assert harness.client.get(last_run.replace("agent-node", "other-node"), headers=harness.headers).status_code == 404
