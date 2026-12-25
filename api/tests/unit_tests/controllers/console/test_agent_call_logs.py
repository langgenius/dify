"""Exercise Console Call navigation under real SQL and resource permission checks."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus
from itertools import starmap
from pathlib import Path
from typing import Required, Unpack
from uuid import UUID, uuid4

import pytest
from pydantic import JsonValue
from typing_extensions import TypedDict
from werkzeug.test import TestResponse

from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.agent import Agent, AgentStatus, WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.agent_call import (
    AgentCall,
    AgentCallContext,
    AgentCallExecutionUsage,
    AgentCallFile,
    AgentCallMessage,
    AgentCallParentRun,
)
from models.agent_config_entities import WorkflowNodeJobConfig
from models.enums import ConversationFromSource, InvokeFrom, WorkflowRunTriggeredFrom
from models.external_agent import ExternalAgentHead, ExternalAgentInvocation
from models.external_agent_trace import ExternalAgentTraceRecord, ExternalAgentTraceStep
from models.model import App, AppMode, Conversation, EndUser, Message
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
from services.agent_calls.contracts import CallStatus, MessageKind, ParentSurface, PrincipalKind, TargetKind
from services.enterprise.base import EnterpriseRequest
from services.external_agents.agent_call_trace import CALL_TRACE_CONTENT_KEY
from services.external_agents.traceability import TraceState
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_end_user, make_message, make_workflow
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)

_TIMEOUT_MESSAGE = "Model provider request timed out. The Agent execution terminated."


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
    ) -> dict[str, JsonValue]:
        rbac_domain.transport.send(
            method, endpoint, tenant_id=tenant_id, account_id=account_id, json=json, params=params, timeout=timeout
        )
        if endpoint.endswith("/whitelist/resources"):
            return {"resource_ids": [resource for scene, resource in grants if scene == "directory"]}
        if endpoint.endswith("/my-permissions"):
            return {
                "agent": {
                    "overrides": [
                        {"resource_id": resource, "permission_keys": ["agent.acl.log_manage"]}
                        for scene, resource in grants
                        if scene == "agent_log_manage"
                    ]
                }
            }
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


def _record_provider_timeout(call: AgentCall) -> None:
    """Mark a terminal native Call as failed while retaining any delivered output."""
    call.status = CallStatus.FAILED
    call.terminal_reason = "native_model_provider_timeout"
    call.last_execution_state = "failed"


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


def _target_message(harness: Harness, app_id: str, call: AgentCall) -> Message:
    """Create the native terminal with the execution identity used by the real writer."""
    assert call.context_id
    assert call.execution_ref
    log = _message(harness, app_id, call.context_id, call.id)
    log.message_metadata = json.dumps(
        {
            "agent_call": {
                "call_id": call.id,
                "context_id": call.context_id,
                "root_run_id": call.root_run_id,
                "parent_run_id": call.parent_run_id,
                "native_run_id": call.execution_ref,
                "snapshot_id": call.snapshot_id,
            }
        }
    )
    return log


# spec: agent-v2-conversation-runtime/show-only-the-selected-call-failure
def test_agent_log_error_belongs_only_to_the_admitted_failed_call(
    harness: Harness, grant_log_permissions: set[tuple[str, str]]
) -> None:
    """Only a reader of the selected Call can see its failure, independently of message pagination."""
    agent_id, app_id = harness.create_agent(name="Parent")
    conversation = _conversation(harness, app_id)
    message_id = _id()
    root_id = agent_app_call_root_id(app_id, message_id)
    parent = _parent(
        harness,
        parent_id=root_id,
        app_id=app_id,
        agent_id=agent_id,
        root_run_id=root_id,
        surface=ParentSurface.AGENT_APP,
        conversation_id=conversation.id,
        source_message_id=message_id,
    )
    target_id = _id()
    failed = _call(parent, target_id=target_id, result="Partial reply")
    _record_provider_timeout(failed)
    failed.terminal_message_sequence = 1
    external = _call(parent, target_id=_id(), result="Retained artifact")
    external.target_kind = TargetKind.EXTERNAL
    external.status = CallStatus.FAILED
    external.last_execution_state = "failed"
    external.terminal_reason = "external_task_failed"
    succeeded = _call(parent, target_id=target_id, result="Recovered reply", context_id=failed.context_id)
    succeeded.previous_call_id = failed.id
    legacy = _call(parent, target_id=target_id, result="")
    legacy.status = CallStatus.FAILED
    legacy.output_data = None
    active = _call(parent, target_id=target_id, result="")
    active.status = CallStatus.RUNNING
    active.terminal_at = None
    active.output_data = None
    active.wait_ended_at = naive_utc_now()
    active.wait_ended_reason = "deadline_exceeded"
    stopped = _call(parent, target_id=target_id, result="Partial work before cancellation")
    stopped.status = CallStatus.STOPPED
    stopped.stop_requested_reason = "deadline_exceeded"
    calls = (failed, external, succeeded, legacy, active, stopped)
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).created_by = _id()
        session.add_all([conversation, _message(harness, app_id, conversation.id, message_id), parent, *calls])
        session.add_all(_context(parent, call) for call in calls if call is not succeeded)
        session.add(
            AgentCallMessage(
                id=_id(),
                tenant_id=parent.tenant_id,
                call_id=failed.id,
                sequence=1,
                message_key=_id(),
                message_key_digest=_id(),
                fingerprint=_id(),
                kind=MessageKind.PROGRESS,
                payload={"text": "Observed progress", "token": "private"},
            )
        )

    path = f"/console/api/agent/{agent_id}/logs/{conversation.id}/messages/{message_id}/agent-calls"

    def read(call: AgentCall, after: int = 0) -> TestResponse:
        """Fetch one actual detail through Console authorization."""
        return harness.client.get(
            path, headers=harness.headers, query_string={"call_id": call.id, "after_sequence": after}
        )

    grant_log_permissions.add(("agent_log_manage", agent_id))
    listing = harness.client.get(path, headers=harness.headers, query_string={"historical": "false"}).get_json()[
        "page"
    ]["items"]
    assert {item["call_id"] for item in listing} == {call.id for call in calls}
    assert all("error_message" not in item for item in listing)
    detail = read(failed).get_json()["detail"]
    assert detail["error_message"] == _TIMEOUT_MESSAGE
    assert detail["status_details"]["reason"] == "native_model_provider_timeout"
    assert detail["output"] == "Partial reply"
    assert detail["messages"][0]["payload"] == {"text": "Observed progress", "token": "[redacted]"}
    next_page = read(failed, after=1).get_json()["detail"]
    assert next_page["messages"] == []
    assert next_page["error_message"] == _TIMEOUT_MESSAGE
    external_detail = read(external).get_json()["detail"]
    assert external_detail["error_message"] == "The external Agent reported that the task failed."
    assert external_detail["output"] == "Retained artifact"
    continuation = read(succeeded).get_json()["detail"]
    assert continuation["previous_location"]["call_id"] == failed.id
    assert "error_message" not in continuation
    for other in (legacy, active, stopped):
        assert "error_message" not in read(other).get_json()["detail"]
    grant_log_permissions.clear()
    denied = read(failed)
    assert denied.status_code == HTTPStatus.FORBIDDEN
    assert _TIMEOUT_MESSAGE.encode() not in denied.data


@pytest.mark.parametrize("capture_content", [False, True])
def test_console_trace_checks_target_grant_and_frozen_content_capture_on_every_read(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], capture_content: bool
) -> None:
    agent_id, app_id = harness.create_agent(name="Parent")
    external_agent_id, revision_id = _id(), _id()
    conversation = _conversation(harness, app_id)
    message_id, other_message_id = _id(), _id()
    root_id = agent_app_call_root_id(app_id, message_id)
    parent = _parent(
        harness,
        parent_id=root_id,
        app_id=app_id,
        agent_id=agent_id,
        root_run_id=root_id,
        surface=ParentSurface.AGENT_APP,
        conversation_id=conversation.id,
        source_message_id=message_id,
    )
    call = _call(parent, target_id=external_agent_id, result="Actual business reply")
    call.target_kind = TargetKind.EXTERNAL
    call.snapshot_id = revision_id
    call.execution_ref = call.id
    step_key = _id()
    retained_raw = {"parameters": {"query": "captured step", "Authorization": "[redacted]"}}
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).created_by = _id()
        session.add_all(
            [
                conversation,
                _message(harness, app_id, conversation.id, message_id),
                _message(harness, app_id, conversation.id, other_message_id),
                parent,
                call,
                _context(parent, call),
                ExternalAgentHead(
                    agent_id=external_agent_id,
                    tenant_id=harness.tenant_id,
                    active_connection_revision_id=revision_id,
                ),
                ExternalAgentInvocation(
                    id=call.id,
                    tenant_id=harness.tenant_id,
                    agent_id=external_agent_id,
                    request_key=call.id,
                    execution_key=call.id,
                    origin="agent_call",
                    initiator_id=harness.account_id,
                    app_id=app_id,
                    binding_epoch=call.context_id,
                    connection_revision_id=revision_id,
                    local_state="succeeded",
                    remote_state="completed",
                    tracing_enabled=True,
                    runtime_snapshot={"scope": {"actor_role": "account"}},
                    job_config={CALL_TRACE_CONTENT_KEY: capture_content},
                ),
                ExternalAgentTraceRecord(
                    invocation_id=call.id,
                    tenant_id=harness.tenant_id,
                    agent_id=external_agent_id,
                    state=TraceState.RECEIVED,
                    revision=2,
                ),
                ExternalAgentTraceStep(
                    id=_id(),
                    tenant_id=harness.tenant_id,
                    invocation_id=call.id,
                    step_key=step_key,
                    payload_hash="f" * 64,
                    trace_path=["trace-1"],
                    remote_trace_id="trace-1",
                    remote_step_id="step-1",
                    parent_step_id=None,
                    resolved_parent_key=None,
                    kind="tool",
                    name="lookup",
                    started_at=None,
                    ended_at=None,
                    status="succeeded",
                    error="captured internal detail",
                    total_tokens=None,
                    raw_data=retained_raw,
                ),
            ]
        )

    path = f"/console/api/agent/{agent_id}/logs/{conversation.id}/messages/{message_id}/agent-calls"
    raw_view = "internal_trace_raw"
    trace_view = "internal_trace"

    def get(**query: str | int) -> TestResponse:
        return harness.client.get(path, headers=harness.headers, query_string={"call_id": call.id, **query})

    grant_log_permissions.add(("agent_log_manage", agent_id))
    detail = get().get_json()["detail"]
    assert detail["output"] == "Actual business reply"
    assert detail["internal_trace"]["state"] == "permission_denied"
    assert "error_message" not in detail
    assert get(view=trace_view).status_code == HTTPStatus.FORBIDDEN
    assert get(view=raw_view, step_key=step_key).status_code == HTTPStatus.FORBIDDEN

    grant_log_permissions.add(("agent_log_manage", external_agent_id))
    assert get().get_json()["detail"]["internal_trace"]["state"] == "available"
    trace = get(view=trace_view, revision=2).get_json()["trace"]
    assert "error_message" not in trace
    assert trace["invocation_id"] == call.id
    assert trace["steps"][0]["key"] == step_key
    assert "raw_data" not in trace["steps"][0]
    assert trace["steps"][0]["error"] == ("captured internal detail" if capture_content else None)
    assert get(view=trace_view, revision=1).status_code == HTTPStatus.CONFLICT
    assert get(view=raw_view).status_code == HTTPStatus.BAD_REQUEST
    assert get(view="wrong-view").status_code == HTTPStatus.BAD_REQUEST
    assert (
        harness.client.get(path, query_string={"view": trace_view}, headers=harness.headers).status_code
        == HTTPStatus.BAD_REQUEST
    )
    raw = get(view=raw_view, step_key=step_key)
    if capture_content:
        assert raw.status_code == HTTPStatus.OK
        assert raw.get_json()["raw"]["data"] == retained_raw
        assert get(view=raw_view, step_key="unknown-step").status_code == HTTPStatus.NOT_FOUND
    else:
        assert raw.status_code == HTTPStatus.FORBIDDEN
        assert b"captured step" not in raw.data

    wrong_source = harness.client.get(
        path.replace(message_id, other_message_id),
        headers=harness.headers,
        query_string={"view": trace_view, "call_id": call.id},
    )
    assert wrong_source.status_code == HTTPStatus.NOT_FOUND
    absent_source = harness.client.get(
        path.replace(message_id, _id()),
        headers=harness.headers,
        query_string={"view": trace_view, "call_id": call.id},
    )
    assert absent_source.status_code == HTTPStatus.NOT_FOUND
    grant_log_permissions.remove(("agent_log_manage", external_agent_id))
    assert get(view=raw_view, step_key=step_key).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(("agent_log_manage", external_agent_id))

    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentTraceRecord, call.id).state = TraceState.UNAVAILABLE
    assert get().get_json()["detail"]["internal_trace"]["reason"] == "trace_unavailable"

    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentTraceRecord, call.id).state = TraceState.COLLECTING
        session.get_one(ExternalAgentInvocation, call.id).ended_at = naive_utc_now()
    detail = get().get_json()["detail"]
    assert detail["internal_trace"]["reason"] == "trace_not_returned"
    assert detail["output"] == "Actual business reply"

    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentInvocation, call.id).retention_expires_at = naive_utc_now() - timedelta(seconds=1)
    assert get(view=trace_view).status_code == HTTPStatus.GONE
    assert get().get_json()["detail"]["internal_trace"]["reason"] == "trace_expired"

    with harness.sessions.begin() as session:
        invocation = session.get_one(ExternalAgentInvocation, call.id)
        invocation.retention_expires_at = None
        invocation.binding_epoch = _id()
    assert get(view=trace_view).status_code == HTTPStatus.NOT_FOUND
    detail = get().get_json()["detail"]
    assert detail["internal_trace"]["reason"] == "trace_invocation_unavailable"
    assert detail["output"] == "Actual business reply"


# spec: agent-v2-conversation-runtime/open-the-authorized-calling-record
def test_parent_handoff_and_native_child_logs_share_identity_and_reevaluate_independent_grants(
    harness: Harness,
    grant_log_permissions: set[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    agent_a, app_a = harness.create_agent(name="Parent A")
    agent_b, app_b = harness.create_agent(name="Delegate B")
    agent_c, app_c = harness.create_agent(name="Delegate C")
    conversation_a, conversation_b = _conversation(harness, app_a), _conversation(harness, app_b)
    message_a, old_message_a, native_b, native_c = _id(), _id(), _id(), _id()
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
    _record_provider_timeout(handoff_bc)
    handoff_bc.execution_ref = native_c
    log_b = _target_message(harness, app_b, handoff_ab)
    conversation_c = _conversation(harness, app_c)
    handoff_bc.context_id = conversation_c.id
    log_c = _target_message(harness, app_c, handoff_bc)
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
                conversation_c,
                log_c,
                parent_a,
                old_parent,
                parent_b,
                handoff_ab,
                first_ab,
                handoff_bc,
                file,
                attachment,
                AgentCallExecutionUsage(
                    tenant_id=harness.tenant_id,
                    execution_id=native_b,
                    call_id=handoff_ab.id,
                    prompt_tokens=20,
                    completion_tokens=3,
                    total_tokens=23,
                    cost=Decimal("0.25"),
                    currency="USD",
                ),
                AgentCallExecutionUsage(
                    tenant_id=harness.tenant_id,
                    execution_id=native_c,
                    call_id=handoff_bc.id,
                    prompt_tokens=25,
                    completion_tokens=6,
                    total_tokens=31,
                    cost=Decimal("0.125"),
                    currency="USD",
                ),
                _context(parent_a, handoff_ab),
                _context(parent_b, handoff_bc),
            ]
        )

    grant_log_permissions.add(("agent_log_manage", agent_a))
    a_path = f"/console/api/agent/{agent_a}/logs/{conversation_a.id}/messages/{message_a}/agent-calls"
    b_path = f"/console/api/agent/{agent_b}/logs/agent-calls/{handoff_ab.id}"
    nested_file = f"{b_path}/children/{handoff_bc.id}/files/{file.id}"

    def usage_summary() -> dict[str, JsonValue]:
        response = harness.client.get(a_path, query_string={"view": "usage_summary"}, headers=harness.headers)
        assert response.status_code == HTTPStatus.OK
        return response.get_json()["usage_summary"]

    list_response = harness.client.get(a_path, headers=harness.headers)
    assert list_response.status_code == HTTPStatus.OK
    assert [item["call_id"] for item in list_response.get_json()["page"]["items"]] == [handoff_ab.id]
    detail_response = harness.client.get(a_path, query_string={"call_id": handoff_ab.id}, headers=harness.headers)
    assert detail_response.status_code == HTTPStatus.OK
    detail = detail_response.get_json()["detail"]
    assert detail["output"] == "A and B exchanged this"
    assert "error_message" not in detail
    assert detail["usage"]["total_tokens"] == 23
    assert "target_execution" not in detail
    assert detail["previous_location"]["call_id"] == first_ab.id
    assert detail["previous_location"]["message_id"] == old_message_a
    assert (
        harness.client.get(a_path, query_string={"call_id": handoff_bc.id}, headers=harness.headers).status_code == 404
    )
    assert harness.client.get(b_path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(nested_file, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(f"{a_path}/{handoff_bc.id}/files/{file.id}", headers=harness.headers).status_code == 403
    parent_usage = usage_summary()
    assert parent_usage["reported_executions"] == 1
    assert parent_usage["native_tokens"] == 23

    grant_log_permissions.add(("agent_log_manage", agent_b))
    detail = harness.client.get(a_path, query_string={"call_id": handoff_ab.id}, headers=harness.headers).get_json()[
        "detail"
    ]
    assert detail["target_execution"]["message_id"] == handoff_ab.id
    assert detail["target_execution"]["execution_id"] == native_b
    target = harness.client.get(b_path, headers=harness.headers).get_json()
    assert "caller_location" not in target
    grant_log_permissions.add(("directory", agent_a))
    caller = harness.client.get(b_path, headers=harness.headers).get_json()["caller_location"]
    assert caller["surface"] == "agent_app"
    assert caller["agent_id"] == agent_a
    assert caller["conversation_id"] == conversation_a.id
    assert caller["message_id"] == message_a
    assert caller["call_id"] == handoff_ab.id
    grant_log_permissions.remove(("agent_log_manage", agent_a))
    restricted = harness.client.get(b_path, headers=harness.headers)
    assert restricted.status_code == HTTPStatus.OK
    assert "caller_location" not in restricted.get_json()
    for private_id in (agent_a, app_a, message_a, conversation_a.id):
        assert private_id not in restricted.get_data(as_text=True)
    grant_log_permissions.add(("agent_log_manage", agent_a))
    assert target["target_execution"] == detail["target_execution"]
    assert target["target_execution"]["usage"] == detail["usage"]
    assert [item["call_id"] for item in target["page"]["items"]] == [handoff_bc.id]
    assert "error_message" not in target["page"]["items"][0]
    descendant = harness.client.get(b_path, query_string={"call_id": handoff_bc.id}, headers=harness.headers).get_json()
    assert descendant["detail"]["output"] == "Private B to C exchange"
    assert descendant["detail"]["error_message"] == _TIMEOUT_MESSAGE
    [delivered] = descendant["detail"]["files"]
    assert delivered["availability"] == "available"
    assert delivered["download_url"] == nested_file
    assert harness.client.get(delivered["download_url"], headers=harness.headers).get_data() == b"only"
    branch_usage = usage_summary()
    assert branch_usage["reported_executions"] == 2
    assert branch_usage["native_tokens"] == 54
    assert branch_usage["external_reported_tokens"] is None
    costs = branch_usage["native_cost_by_currency"]
    assert isinstance(costs, dict)
    assert isinstance(costs["USD"], str)
    assert Decimal(costs["USD"]) == Decimal("0.375")

    grant_log_permissions.remove(("agent_log_manage", agent_b))
    assert harness.client.get(b_path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(nested_file, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert usage_summary() == parent_usage

    grant_log_permissions.update({("directory", agent_b), ("agent_log_manage", agent_c)})
    c_path = f"/console/api/agent/{agent_c}/logs/agent-calls/{handoff_bc.id}"
    assert "caller_location" not in harness.client.get(c_path, headers=harness.headers).get_json()
    grant_log_permissions.add(("agent_log_manage", agent_b))
    location = harness.client.get(c_path, headers=harness.headers).get_json()["caller_location"]
    assert location["surface"] == "native_agent"
    assert location["agent_id"] == agent_b
    assert location["conversation_id"] == conversation_b.id
    assert location["message_id"] == location["source_call_id"] == handoff_ab.id
    assert location["call_id"] == handoff_bc.id
    with harness.sessions.begin() as session:
        session.get_one(AgentCallParentRun, parent_a.id).source_message_id = old_message_a
    assert "caller_location" not in harness.client.get(b_path, headers=harness.headers).get_json()
    with harness.sessions.begin() as session:
        session.get_one(AgentCallParentRun, parent_a.id).source_message_id = message_a
        session.get_one(Agent, agent_a).status = AgentStatus.ARCHIVED
    assert "caller_location" not in harness.client.get(b_path, headers=harness.headers).get_json()
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_a).status = AgentStatus.ACTIVE
        session.get_one(Conversation, conversation_a.id).is_deleted = True
    assert "caller_location" not in harness.client.get(b_path, headers=harness.headers).get_json()


# spec: agent-v2-conversation-runtime/open-the-authorized-calling-record
def test_workflow_node_attempts_are_scoped_and_full_workflow_navigation_has_its_own_permission(
    harness: Harness, grant_log_permissions: set[tuple[str, str]]
) -> None:
    app = make_app(app_id=_id(), tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW, created_by=_id())
    other_app = make_app(app_id=_id(), tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW, created_by=_id())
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
    empty_run = run(workflow.id, WorkflowRunTriggeredFrom.APP_RUN)
    debug_run = run(draft.id, WorkflowRunTriggeredFrom.DEBUGGING)

    def execution(run: WorkflowRun, index: int = 1, node_type: str = "agent") -> WorkflowNodeExecutionModel:
        return WorkflowNodeExecutionModel(
            id=_id(),
            node_execution_id=_id(),
            node_id="agent-node",
            tenant_id=harness.tenant_id,
            app_id=app.id,
            workflow_id=run.workflow_id,
            workflow_run_id=run.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            index=index,
            node_type=node_type,
            title="Agent Node",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by=harness.account_id,
            created_by_role=CreatorUserRole.ACCOUNT,
        )

    published_node = execution(published_run, 1)
    assert published_node.node_execution_id is not None
    published_node.node_execution_id = UUID(published_node.node_execution_id).hex.upper()
    other_node = execution(published_run, 2)
    silent_node = execution(published_run, 3)
    non_agent_node = execution(published_run, 4, "llm")
    debug_node = execution(debug_run)
    agent_id, _ = harness.create_agent(name="Workflow caller")
    target_id, target_app = harness.create_agent(name="Workflow delegate")

    def parent(node: WorkflowNodeExecutionModel) -> AgentCallParentRun:
        assert node.workflow_run_id is not None
        assert node.node_execution_id is not None
        return _parent(
            harness,
            parent_id=_id(),
            root_run_id=node.workflow_run_id,
            app_id=app.id,
            agent_id=agent_id,
            surface=ParentSurface.WORKFLOW,
            workflow_run_id=node.workflow_run_id,
            parent_node_execution_id=str(UUID(node.node_execution_id)),
        )

    parents = [parent(node) for node in (published_node, published_node, other_node, debug_node, non_agent_node)]
    calls = [_call(owner, target_id=target_id, result=f"Attempt {index}") for index, owner in enumerate(parents)]
    _record_provider_timeout(calls[0])
    _record_provider_timeout(calls[3])
    with harness.sessions.begin() as session:
        session.add_all(
            [
                app,
                other_app,
                workflow,
                draft,
                published_run,
                empty_run,
                debug_run,
                published_node,
                other_node,
                silent_node,
                non_agent_node,
                debug_node,
                *parents,
                *calls,
            ]
        )
        session.add_all(starmap(_context, zip(parents, calls, strict=True)))
        session.add_all(
            WorkflowAppLog(
                tenant_id=harness.tenant_id,
                app_id=app.id,
                workflow_id=workflow.id,
                workflow_run_id=logged_run.id,
                created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=harness.account_id,
            )
            for logged_run in (published_run, published_run, empty_run)
        )

    prefix = f"/console/api/apps/{app.id}"
    path = f"{prefix}/workflow-app-logs/{published_run.id}/node-executions/{published_node.id}/agent-calls"
    discovery = f"{prefix}/workflow-app-logs/{published_run.id}/agent-call-node-executions"
    full_nodes = f"{prefix}/workflow-runs/{published_run.id}/node-executions"
    assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    assert harness.client.get(discovery, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(("app_log_and_annotation", app.id))
    assert harness.client.get(full_nodes, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    nodes = harness.client.get(discovery, headers=harness.headers)
    assert nodes.status_code == HTTPStatus.OK
    assert nodes.get_json() == {
        "data": [
            {"node_execution_id": published_node.id, "node_id": "agent-node", "title": "Agent Node"},
            {"node_execution_id": other_node.id, "node_id": "agent-node", "title": "Agent Node"},
        ]
    }
    empty = harness.client.get(discovery.replace(published_run.id, empty_run.id), headers=harness.headers)
    assert empty.status_code == HTTPStatus.OK
    assert empty.get_json() == {"data": []}
    assert (
        harness.client.get(discovery.replace(published_run.id, debug_run.id), headers=harness.headers).status_code
        == HTTPStatus.NOT_FOUND
    )
    grant_log_permissions.add(("app_log_and_annotation", other_app.id))
    assert (
        harness.client.get(discovery.replace(app.id, other_app.id), headers=harness.headers).status_code
        == HTTPStatus.NOT_FOUND
    )
    first = harness.client.get(path, query_string={"limit": 1}, headers=harness.headers).get_json()
    assert "workflow" not in first
    second = harness.client.get(
        path, query_string={"limit": 1, "after_call_id": first["page"]["next_call_id"]}, headers=harness.headers
    ).get_json()
    assert {page["page"]["items"][0]["call_id"] for page in (first, second)} == {calls[0].id, calls[1].id}
    failed = harness.client.get(path, query_string={"call_id": calls[0].id}, headers=harness.headers)
    assert failed.get_json()["detail"]["error_message"] == _TIMEOUT_MESSAGE
    other = harness.client.get(path, query_string={"call_id": calls[1].id}, headers=harness.headers)
    assert "error_message" not in other.get_json()["detail"]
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
    draft_detail = harness.client.get(last_run, query_string={"call_id": calls[3].id}, headers=harness.headers)
    assert draft_detail.get_json()["detail"]["error_message"] == _TIMEOUT_MESSAGE
    assert harness.client.get(last_run.replace("agent-node", "other-node"), headers=harness.headers).status_code == 404

    # Only a retained, exactly bound source can be opened from the child.
    target_conversation = _conversation(harness, target_app)
    target_conversation.id = str(calls[0].context_id)
    with harness.sessions.begin() as session:
        stored = session.get_one(AgentCall, calls[0].id)
        stored.execution_ref = _id()
        session.add_all([target_conversation, _target_message(harness, target_app, stored)])
    target_path = f"/console/api/agent/{target_id}/logs/agent-calls/{calls[0].id}"
    grant_log_permissions.update({("directory", agent_id), ("agent_log_manage", target_id)})
    assert "caller_location" not in harness.client.get(target_path, headers=harness.headers).get_json()
    with harness.sessions.begin() as session:
        session.add(
            WorkflowAgentNodeBinding(
                tenant_id=harness.tenant_id,
                app_id=app.id,
                workflow_id=workflow.id,
                workflow_version=published_run.version,
                node_id=published_node.node_id,
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                agent_id=agent_id,
                current_snapshot_id=_id(),
                node_job_config=WorkflowNodeJobConfig(),
                created_by=harness.account_id,
            )
        )
    location = harness.client.get(target_path, headers=harness.headers).get_json()["caller_location"]
    assert location["surface"] == "workflow"
    assert location["app_id"] == app.id
    assert location["workflow_run_id"] == published_run.id
    assert location["node_id"] == published_node.node_id
    assert location["node_execution_id"] == published_node.id
    assert location["call_id"] == calls[0].id
    grant_log_permissions.remove(("app_log_and_annotation", app.id))
    denied = harness.client.get(target_path, headers=harness.headers)
    assert denied.status_code == HTTPStatus.OK
    assert "caller_location" not in denied.get_json()
    assert published_run.id not in denied.get_data(as_text=True)


@dataclass(frozen=True)
class _ChatflowTurn:
    run: WorkflowRun
    node: WorkflowNodeExecutionModel
    message: Message
    parent: AgentCallParentRun

    @property
    def base(self) -> str:
        return f"/console/api/apps/{self.run.app_id}/workflow-app-logs/{self.run.id}"

    @property
    def discovery(self) -> str:
        return f"{self.base}/agent-call-node-executions"

    @property
    def calls(self) -> str:
        return f"{self.base}/node-executions/{self.node.id}/agent-calls"


@dataclass(frozen=True)
class _ChatflowLog:
    first: _ChatflowTurn
    second: _ChatflowTurn
    empty: _ChatflowTurn
    failed: AgentCall
    retry: AgentCall
    later: AgentCall
    file: ToolFile

    @property
    def download(self) -> str:
        return f"{self.first.base}/agent-calls/{self.failed.id}/files/{self.file.id}"


@pytest.fixture
def chatflow_entry() -> InvokeFrom:
    return InvokeFrom.EXPLORE


@pytest.fixture
def chatflow_log(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, chatflow_entry: InvokeFrom
) -> _ChatflowLog:
    """Every turn reuses the same published Chatflow and node, with no WorkflowAppLog."""
    app = make_app(app_id=_id(), tenant_id=harness.tenant_id, mode=AppMode.ADVANCED_CHAT, created_by=_id())
    workflow = make_workflow(
        workflow_id=_id(),
        tenant_id=harness.tenant_id,
        app_id=app.id,
        workflow_type=WorkflowType.CHAT,
        version="2026-12-06",
    )
    app.workflow_id = workflow.id
    end_user = (
        make_end_user(end_user_id=_id(), tenant_id=harness.tenant_id, app_id=app.id)
        if chatflow_entry in (InvokeFrom.WEB_APP, InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI)
        else None
    )
    actor = end_user.id if end_user else harness.account_id
    role = CreatorUserRole.END_USER if end_user else CreatorUserRole.ACCOUNT
    # The message writer uses the Console sender column for OpenAPI subjects.
    api_sender = chatflow_entry in (InvokeFrom.WEB_APP, InvokeFrom.SERVICE_API)
    conversation = make_conversation(
        conversation_id=_id(),
        app_id=app.id,
        mode=AppMode.ADVANCED_CHAT,
        from_source=ConversationFromSource.API if api_sender else ConversationFromSource.CONSOLE,
        from_account_id=None if api_sender else actor,
        from_end_user_id=actor if api_sender else None,
        invoke_from=chatflow_entry,
    )
    agent_id = _id()

    def turn(query: str) -> _ChatflowTurn:
        run = WorkflowRun(
            id=_id(),
            tenant_id=harness.tenant_id,
            app_id=app.id,
            workflow_id=workflow.id,
            type=WorkflowType.CHAT,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version=workflow.version,
            graph="{}",
            inputs="{}",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by=actor,
            created_by_role=role,
        )
        message = make_message(
            message_id=_id(),
            app_id=app.id,
            conversation_id=conversation.id,
            query=query,
            message={},
            answer="Done",
            from_source=conversation.from_source,
            from_account_id=conversation.from_account_id,
            from_end_user_id=conversation.from_end_user_id,
            invoke_from=chatflow_entry,
            workflow_run_id=run.id,
        )
        message.app_mode = AppMode.ADVANCED_CHAT
        node = WorkflowNodeExecutionModel(
            id=_id(),
            node_execution_id=_id(),
            node_id="agent-node",
            tenant_id=harness.tenant_id,
            app_id=app.id,
            workflow_id=workflow.id,
            workflow_run_id=run.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            index=1,
            node_type="agent",
            title="Agent Node",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by=actor,
            created_by_role=role,
        )
        parent = _parent(
            harness,
            parent_id=_id(),
            root_run_id=run.id,
            app_id=app.id,
            agent_id=agent_id,
            surface=ParentSurface.WORKFLOW,
            workflow_run_id=run.id,
            parent_node_execution_id=node.node_execution_id,
        )
        parent.principal_kind = PrincipalKind(role.value)
        parent.principal_id = actor
        return _ChatflowTurn(run, node, message, parent)

    first, second, empty = turn("First"), turn("Second"), turn("No delegation")
    target_id, target_app = harness.create_agent(name="Delegate")
    target = _conversation(harness, target_app)
    failed = _call(first.parent, target_id=target_id, result="Partial answer", context_id=target.id)
    _record_provider_timeout(failed)
    failed.terminal_message_sequence = 1
    failed.execution_ref = _id()
    progress = AgentCallMessage(
        id=_id(),
        tenant_id=harness.tenant_id,
        call_id=failed.id,
        sequence=1,
        message_key=_id(),
        message_key_digest=_id(),
        fingerprint=_id(),
        kind=MessageKind.PROGRESS,
        payload={"text": "Checking"},
    )
    child = _message(harness, target_app, target.id, failed.id)
    child.message_metadata = json.dumps(
        {
            "agent_call": {
                "call_id": failed.id,
                "context_id": target.id,
                "root_run_id": first.run.id,
                "parent_run_id": first.parent.id,
                "native_run_id": failed.execution_ref,
                "snapshot_id": None,
            }
        }
    )
    retry = _call(first.parent, target_id=target_id, result="Full answer")
    later = _call(second.parent, target_id=target_id, result="Second answer")
    file = ToolFile(
        tenant_id=harness.tenant_id,
        user_id=actor,
        conversation_id=None,
        file_key="proof/first.txt",
        name="first.txt",
        mimetype="text/plain",
        size=5,
        agent_run_id=_id(),
    )
    attachment = AgentCallFile(
        id=_id(),
        tenant_id=harness.tenant_id,
        call_id=failed.id,
        file_id=file.id,
        name=file.name,
        mime_type=file.mimetype,
        size=file.size,
    )
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    storage.save(file.file_key, b"first")
    with harness.sessions.begin() as session:
        if end_user:
            session.add(end_user)
        session.get_one(Agent, target_id).created_by = _id()
        session.add_all([app, workflow, conversation, target, child, progress, file, attachment])
        for item in (first, second, empty):
            session.add_all([item.run, item.node, item.message, item.parent])
        for parent, call in ((first.parent, failed), (first.parent, retry), (second.parent, later)):
            session.add_all([call, _context(parent, call)])
    return _ChatflowLog(first, second, empty, failed, retry, later, file)


@pytest.mark.parametrize(
    "chatflow_entry", [InvokeFrom.EXPLORE, InvokeFrom.WEB_APP, InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI]
)
# spec: agent-v2-conversation-runtime/read-calls-for-one-published-chatflow-turn
def test_chatflow_agent_calls_stay_in_the_selected_turn(
    harness: Harness,
    grant_log_permissions: set[tuple[str, str]],
    chatflow_log: _ChatflowLog,
    chatflow_entry: InvokeFrom,
) -> None:
    log = chatflow_log
    first, second = log.first, log.second
    grant_log_permissions.add(("app_log_and_annotation", first.run.app_id))
    for turn in (first, second):
        nodes = harness.client.get(turn.discovery, headers=harness.headers)
        assert nodes.status_code == HTTPStatus.OK
        assert nodes.get_json() == {
            "data": [{"node_execution_id": turn.node.id, "node_id": "agent-node", "title": "Agent Node"}]
        }
    assert harness.client.get(log.empty.discovery, headers=harness.headers).get_json() == {"data": []}
    page = harness.client.get(first.calls, query_string={"limit": 1}, headers=harness.headers).get_json()["page"]
    next_page = harness.client.get(
        first.calls, query_string={"limit": 1, "after_call_id": page["next_call_id"]}, headers=harness.headers
    ).get_json()["page"]
    assert {item["call_id"] for item in page["items"] + next_page["items"]} == {log.failed.id, log.retry.id}
    later = harness.client.get(second.calls, headers=harness.headers).get_json()["page"]
    assert [item["call_id"] for item in later["items"]] == [log.later.id]

    detail_path = f"{first.calls}?call_id={log.failed.id}"
    detail = harness.client.get(detail_path, headers=harness.headers).get_json()["detail"]
    assert detail["input"] == "Ask the subagent"
    assert detail["output"] == "Partial answer"
    assert detail["messages"][0]["payload"] == {"text": "Checking"}
    assert detail["error_message"] == _TIMEOUT_MESSAGE
    assert "target_execution" not in detail
    if chatflow_entry != InvokeFrom.EXPLORE:
        [file] = detail["files"]
        assert file["availability"] == "permission_denied"
        assert "download_url" not in file
        assert harness.client.get(log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(("agent_log_manage", log.failed.target_id))
    target = harness.client.get(detail_path, headers=harness.headers).get_json()["detail"]["target_execution"]
    assert target["message_id"] == log.failed.id
    assert target["execution_id"] == log.failed.execution_ref


# spec: agent-v2-conversation-runtime/recheck-chatflow-attachment-access
def test_chatflow_attachment_rechecks_permissions_and_availability(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], chatflow_log: _ChatflowLog
) -> None:
    log = chatflow_log
    detail_path = f"{log.first.calls}?call_id={log.failed.id}"
    grant = ("app_log_and_annotation", log.first.run.app_id)
    grant_log_permissions.add(grant)
    response = harness.client.get(detail_path, headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    [file] = response.get_json()["detail"]["files"]
    assert file["availability"] == "available"
    assert file["download_url"] == log.download
    assert harness.client.get(log.download, headers=harness.headers).get_data() == b"first"
    grant_log_permissions.remove(grant)
    for path in (log.first.discovery, log.first.calls, detail_path, log.download):
        assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    grant_log_permissions.add(grant)
    with harness.sessions.begin() as session:
        session.get_one(ToolFile, log.file.id).user_id = _id()
    [restricted] = harness.client.get(detail_path, headers=harness.headers).get_json()["detail"]["files"]
    assert restricted["availability"] == "permission_denied"
    assert "download_url" not in restricted
    assert harness.client.get(log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    with harness.sessions.begin() as session:
        session.get_one(ToolFile, log.file.id).user_id = harness.account_id
    storage.delete(log.file.file_key)
    [deleted] = harness.client.get(detail_path, headers=harness.headers).get_json()["detail"]["files"]
    assert deleted["availability"] == "deleted"
    assert "download_url" not in deleted
    assert harness.client.get(log.download, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND


# spec: agent-v2-conversation-runtime/reject-unrelated-chatflow-calls
def test_chatflow_rejects_other_turns_and_deleted_conversations(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], chatflow_log: _ChatflowLog
) -> None:
    log = chatflow_log
    first, second = log.first, log.second
    grant_log_permissions.add(("app_log_and_annotation", first.run.app_id))
    assert harness.client.get(log.download, headers=harness.headers).status_code == HTTPStatus.OK
    wrong_node = first.calls.replace(first.node.id, second.node.id)
    wrong_call = f"{second.calls}?call_id={log.failed.id}"
    wrong_run = log.download.replace(first.run.id, second.run.id)
    assert harness.client.get(wrong_node, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(wrong_call, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(wrong_run, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
    with harness.sessions.begin() as session:
        session.get_one(Conversation, first.message.conversation_id).is_deleted = True
    for path in (first.discovery, first.calls, f"{first.calls}?call_id={log.failed.id}", second.discovery):
        assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize(
    "broken_link",
    [
        "workspace",
        "application",
        "conversation",
        "debug_conversation",
        "unknown_source",
        "sender",
        "missing_message",
        "ambiguous_turn",
        "debug_run",
        "draft_run",
        "draft_definition",
        "wrong_mode",
    ],
)
# spec: agent-v2-conversation-runtime/reject-unrelated-chatflow-calls
def test_published_chatflow_requires_one_live_message_even_with_a_workflow_log(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], chatflow_log: _ChatflowLog, broken_link: str
) -> None:
    turn = chatflow_log.first
    grant_log_permissions.add(("app_log_and_annotation", turn.run.app_id))
    with harness.sessions.begin() as session:
        run = session.get_one(WorkflowRun, turn.run.id)
        message = session.get_one(Message, turn.message.id)
        conversation = session.get_one(Conversation, message.conversation_id)
        session.add(
            WorkflowAppLog(
                tenant_id=run.tenant_id,
                app_id=run.app_id,
                workflow_id=run.workflow_id,
                workflow_run_id=run.id,
                created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=harness.account_id,
            )
        )
        match broken_link:
            case "workspace":
                run.tenant_id = _id()
            case "application":
                message.app_id = _id()
            case "conversation":
                conversation.app_id = _id()
            case "debug_conversation":
                conversation.invoke_from = InvokeFrom.DEBUGGER
            case "unknown_source":
                conversation.invoke_from = None
            case "sender":
                message.from_account_id = _id()
            case "missing_message":
                message.workflow_run_id = None
            case "ambiguous_turn":
                session.get_one(Message, chatflow_log.second.message.id).workflow_run_id = run.id
            case "debug_run":
                run.triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
            case "draft_run":
                run.version = Workflow.VERSION_DRAFT
            case "draft_definition":
                session.get_one(Workflow, run.workflow_id).version = Workflow.VERSION_DRAFT
            case "wrong_mode":
                session.get_one(App, run.app_id).mode = AppMode.CHAT
    for path in (turn.discovery, turn.calls, f"{turn.calls}?call_id={chatflow_log.failed.id}"):
        assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(chatflow_log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("wrong_owner", ["node", "actor", "version", "tool", "principal", "nested", "attempt"])
# spec: agent-v2-conversation-runtime/reject-unrelated-chatflow-calls
def test_chatflow_download_requires_the_same_direct_agent_attempt_as_the_log(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], chatflow_log: _ChatflowLog, wrong_owner: str
) -> None:
    turn = chatflow_log.first
    grant_log_permissions.add(("app_log_and_annotation", turn.run.app_id))
    with harness.sessions.begin() as session:
        node = session.get_one(WorkflowNodeExecutionModel, turn.node.id)
        parent = session.get_one(AgentCallParentRun, turn.parent.id)
        match wrong_owner:
            case "node":
                node.node_type = "llm"
            case "actor":
                node.created_by = _id()
            case "version":
                node.workflow_id = _id()
            case "tool":
                node.triggered_from = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
            case "principal":
                parent.principal_id = _id()
            case "nested":
                parent.parent_call_id = chatflow_log.later.id
            case "attempt":
                parent.parent_node_execution_id = chatflow_log.second.node.node_execution_id
    assert harness.client.get(turn.discovery, headers=harness.headers).get_json() == {"data": []}
    detail = harness.client.get(turn.calls, query_string={"call_id": chatflow_log.failed.id}, headers=harness.headers)
    assert detail.status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(chatflow_log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN


# spec: agent-v2-conversation-runtime/read-calls-for-one-published-chatflow-turn
def test_chatflow_keeps_a_published_turn_when_the_obsolete_definition_is_removed(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], chatflow_log: _ChatflowLog
) -> None:
    turn = chatflow_log.first
    grant_log_permissions.add(("app_log_and_annotation", turn.run.app_id))
    with harness.sessions.begin() as session:
        session.get_one(App, turn.run.app_id).workflow_id = _id()
        session.delete(session.get_one(Workflow, turn.run.workflow_id))
        node = session.get_one(WorkflowNodeExecutionModel, turn.node.id)
        assert node.node_execution_id is not None
        node.node_execution_id = UUID(node.node_execution_id).hex.upper()
    assert (
        harness.client.get(turn.discovery, headers=harness.headers).get_json()["data"][0]["node_execution_id"]
        == turn.node.id
    )
    assert harness.client.get(chatflow_log.download, headers=harness.headers).get_data() == b"first"


@pytest.mark.parametrize("chatflow_entry", [InvokeFrom.SERVICE_API, InvokeFrom.WEB_APP])
# spec: agent-v2-conversation-runtime/reject-unrelated-chatflow-calls
def test_chatflow_end_user_change_requires_a_transferred_web_guest(
    harness: Harness,
    grant_log_permissions: set[tuple[str, str]],
    chatflow_log: _ChatflowLog,
    chatflow_entry: InvokeFrom,
) -> None:
    turn = chatflow_log.first
    grant_log_permissions.add(("app_log_and_annotation", turn.run.app_id))
    other = make_end_user(end_user_id=_id(), tenant_id=harness.tenant_id, app_id=turn.run.app_id, session_id=_id())
    with harness.sessions.begin() as session:
        session.add(other)
        session.get_one(Conversation, turn.message.conversation_id).from_end_user_id = other.id
    detail = f"{turn.calls}?call_id={chatflow_log.failed.id}"
    for path in (turn.discovery, turn.calls, detail):
        assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
    with harness.sessions.begin() as session:
        session.get_one(EndUser, other.id).account_id = harness.account_id
    response = harness.client.get(detail, headers=harness.headers)
    if chatflow_entry == InvokeFrom.WEB_APP:
        assert response.status_code == HTTPStatus.OK
        assert response.get_json()["detail"]["files"][0]["availability"] == "permission_denied"
    else:
        assert response.status_code == HTTPStatus.NOT_FOUND
    assert harness.client.get(chatflow_log.download, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN


@dataclass(frozen=True)
class _DebugCalls:
    app: App
    draft: Workflow
    run: WorkflowRun
    node: WorkflowNodeExecutionModel
    owner: AgentCallParentRun

    @property
    def path(self) -> str:
        return f"/console/api/apps/{self.app.id}/workflow-runs/{self.run.id}/agent-call-statuses"


def _debug_calls(harness: Harness, mode: AppMode) -> _DebugCalls:
    """Seed an ended test run with a failed Agent node, as persisted on user stop."""
    kind = WorkflowType.CHAT if mode == AppMode.ADVANCED_CHAT else WorkflowType.WORKFLOW
    app = make_app(app_id=_id(), tenant_id=harness.tenant_id, mode=mode, created_by=_id())
    draft = make_workflow(workflow_id=_id(), tenant_id=harness.tenant_id, app_id=app.id, workflow_type=kind)
    now = naive_utc_now()
    run = WorkflowRun(
        id=_id(),
        tenant_id=harness.tenant_id,
        app_id=app.id,
        workflow_id=draft.id,
        type=kind,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.STOPPED,
        created_by=harness.account_id,
        created_by_role=CreatorUserRole.ACCOUNT,
        finished_at=now,
        stop_requested_at=now,
    )
    attempt = uuid4()
    node = WorkflowNodeExecutionModel(
        id=_id(),
        node_execution_id=attempt.hex.upper(),
        node_id="agent-1",
        tenant_id=harness.tenant_id,
        app_id=app.id,
        workflow_id=draft.id,
        workflow_run_id=run.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        index=1,
        node_type="agent",
        title="Stopped agent",
        status=WorkflowNodeExecutionStatus.FAILED,
        created_by=harness.account_id,
        created_by_role=CreatorUserRole.ACCOUNT,
        finished_at=now,
    )
    owner = _parent(
        harness,
        parent_id=_id(),
        root_run_id=run.id,
        app_id=app.id,
        agent_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=run.id,
        parent_node_execution_id=str(attempt),
    )
    owner.closed_at = now
    return _DebugCalls(app, draft, run, node, owner)


# spec: agent-v2-workflow-execution/recheck-a-stopped-preview-with-mixed-child-results
@pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
def test_preview_statuses_follow_late_confirmation_after_parent_closes(
    harness: Harness, grant_log_permissions: set[tuple[str, str]], mode: AppMode
) -> None:
    seed = _debug_calls(harness, mode)
    grant_log_permissions.add(("app_test_and_run", seed.app.id))
    fast, slow, uncertain = [_call(seed.owner, target_id=_id(), result="private") for _ in range(3)]
    now = naive_utc_now()
    slow.target_kind = TargetKind.TEMPORARY
    uncertain.target_kind = TargetKind.EXTERNAL
    for child in (slow, uncertain):
        child.stop_requested_at = now
        child.cancel_dispatched_at = now
        child.terminal_at = None
    slow.status = CallStatus.RUNNING
    uncertain.status = CallStatus.STOP_UNCONFIRMED
    with harness.sessions.begin() as session:
        session.add_all([seed.app, seed.draft, seed.run, seed.node, seed.owner, fast, slow, uncertain])
    response = harness.client.get(seed.path, headers=harness.headers)
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.cache_control.no_store
    assert response.cache_control.private
    data = response.get_json()
    assert set(data) == {"workflow_run_id", "items", "next_call_id"}
    assert data["workflow_run_id"] == seed.run.id
    assert data["next_call_id"] is None
    before = {item["call_id"]: item for item in data["items"]}
    assert {k: v["status"] for k, v in before.items()} == {
        fast.id: "succeeded",
        slow.id: "running",
        uncertain.id: "stop_unconfirmed",
    }
    assert before[slow.id]["stop_requested_at"]
    assert before[slow.id]["stop_confirmed_at"] is None
    assert before[uncertain.id]["terminal_at"] is None
    for item in data["items"]:
        assert set(item) == {
            "call_id",
            "node_id",
            "node_execution_id",
            "graph_node_execution_id",
            "status",
            "stop_requested_at",
            "stop_confirmed_at",
            "terminal_at",
        }
        assert item["node_id"] == seed.node.node_id
        assert item["node_execution_id"] == seed.node.id
        assert item["graph_node_execution_id"] == seed.node.node_execution_id
    with harness.sessions.begin() as session:
        stored = session.get_one(AgentCall, slow.id)
        stored.status = CallStatus.STOPPED
        stored.stop_confirmed_at = stored.terminal_at = now + timedelta(seconds=4)
        stored.stop_confirmed_source = "native_run_event"
    after = {
        item["call_id"]: item for item in harness.client.get(seed.path, headers=harness.headers).get_json()["items"]
    }
    assert after[slow.id]["status"] == "stopped"
    assert after[slow.id]["stop_confirmed_at"] == after[slow.id]["terminal_at"] is not None
    assert after[fast.id] == before[fast.id]
    assert after[uncertain.id] == before[uncertain.id]


# spec: agent-v2-workflow-execution/restrict-preview-statuses-to-the-exact-draft-execution
def test_preview_statuses_check_run_ownership_and_permission_before_each_page(
    harness: Harness, grant_log_permissions: set[tuple[str, str]]
) -> None:
    seed = _debug_calls(harness, AppMode.ADVANCED_CHAT)
    other = _debug_calls(harness, AppMode.WORKFLOW)
    seed.owner.parent_node_execution_id = seed.node.id
    calls = [_call(seed.owner, target_id=_id(), result="private") for _ in range(2)]
    unrelated = _call(other.owner, target_id=_id(), result="another run")
    nested = _parent(
        harness,
        parent_id=_id(),
        root_run_id=seed.run.id,
        app_id=seed.app.id,
        agent_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=seed.run.id,
        parent_node_execution_id=seed.node.id,
        parent_call_id=calls[0].id,
    )
    with harness.sessions.begin() as session:
        session.add_all(
            [
                seed.app,
                seed.draft,
                seed.run,
                seed.node,
                seed.owner,
                *calls,
                other.app,
                other.draft,
                other.run,
                other.node,
                other.owner,
                unrelated,
                nested,
                _call(nested, target_id=_id(), result="nested"),
            ]
        )
    grant_log_permissions.add(("app_log_and_annotation", seed.app.id))
    assert harness.client.get(seed.path, headers=harness.headers).status_code == 403
    grant_log_permissions.add(("app_test_and_run", seed.app.id))
    assert harness.client.get(seed.path.replace(seed.run.id, other.run.id), headers=harness.headers).status_code == 404
    first = harness.client.get(seed.path, query_string={"limit": 1}, headers=harness.headers).get_json()
    cursor = first["next_call_id"]
    assert cursor == first["items"][0]["call_id"]
    second = harness.client.get(seed.path, query_string={"after_call_id": cursor}, headers=harness.headers).get_json()
    assert second["next_call_id"] is None
    assert len(second["items"]) == 1
    assert {cursor, second["items"][0]["call_id"]} == {c.id for c in calls}
    assert (
        harness.client.get(seed.path, query_string={"after_call_id": unrelated.id}, headers=harness.headers).status_code
        == 404
    )
    for query in ("limit=0", "limit=101", "after_call_id=bad", "view=internal_trace"):
        assert harness.client.get(seed.path, query_string=query, headers=harness.headers).status_code == 400
    grant_log_permissions.clear()
    assert (
        harness.client.get(seed.path, query_string={"after_call_id": cursor}, headers=harness.headers).status_code
        == 403
    )


@pytest.mark.parametrize(
    "case", ["workspace", "actor", "published", "not-debug", "run-type", "node", "parent", "root", "unconfirmed"]
)
def test_preview_read_fails_closed_for_mismatched_resources(harness: Harness, case: str) -> None:
    seed = _debug_calls(harness, AppMode.WORKFLOW)
    call = _call(seed.owner, target_id=_id(), result="private")
    if case == "workspace":
        seed.run.tenant_id = _id()
    elif case == "actor":
        seed.run.created_by = _id()
    elif case == "published":
        seed.run.version = seed.draft.version = "published"
    elif case == "not-debug":
        seed.run.triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    elif case == "run-type":
        seed.run.type = WorkflowType.CHAT
    elif case == "node":
        seed.node.workflow_run_id = _id()
    elif case == "parent":
        seed.owner.principal_id = _id()
    elif case == "root":
        call.root_run_id = _id()
    else:
        call.status = CallStatus.STOPPED
    with harness.sessions.begin() as session:
        session.add_all([seed.app, seed.draft, seed.run, seed.node, seed.owner, call])
    response = harness.client.get(seed.path, headers=harness.headers)
    if case == "unconfirmed":
        assert response.get_json()["items"][0]["status"] == "stop_unconfirmed"
    elif case in {"node", "parent", "root"}:
        assert response.get_json() == {"workflow_run_id": seed.run.id, "items": [], "next_call_id": None}
    else:
        assert response.status_code == 404
