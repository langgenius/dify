"""Authorize the actual inner transport and its one-run Call capability."""

from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from dify_agent.protocol.snapshot import SessionSnapshot
from flask import Flask
from flask.testing import FlaskClient
from itsdangerous import TimestampSigner
from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from adapters.agent_call_files import AgentCallFiles
from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from controllers.console import wraps as console_wraps
from controllers.files import agent_call_files as file_transfers
from controllers.files import bp as files_bp
from controllers.inner_api import bp
from controllers.inner_api.agent import calls as calls_module
from controllers.inner_api.agent import child_calls as child_calls_module
from controllers.inner_api.agent import files as file_requests
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.workflow.file_reference import build_file_reference
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from models.agent_call import AgentCall
from models.agent_config_entities import AgentSoulConfig
from models.external_agent import ExternalAgentInvocation
from models.tools import ToolFile
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.files import AgentCallFileRepository
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    MessageKind,
    OutputFormat,
    ParentScope,
    PolicyDecision,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.files import CallFile, CallFileError, FileAuthority, RunFileOwner
from services.agent_calls.logs import AgentCallLogs, AgentCallThinking
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_upload_file

_URL = "/inner/api/agent-call/runtime"
_HEADERS = {"X-Inner-Api-Key": "runtime-transport-key"}


def _id() -> str:
    return str(uuid4())


class _Policy:
    allow_native = False

    def __init__(self) -> None:
        self.denied_parents: set[str] = set()

    def can_run_parent(self, scope: ParentScope) -> bool:
        return bool(scope.parent_run_id) and scope.parent_run_id not in self.denied_parents

    def can_use(self, scope: ParentScope, target: Target) -> bool:
        return bool(scope.principal_id and target.id)

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.parent_run_id
        assert request.idempotency_key
        if request.target.kind != TargetKind.TEMPORARY and not self.allow_native:
            return PolicyDecision(False, reason="target_not_configured")
        return PolicyDecision(
            True,
            pinned_snapshot_id
            or (scope.parent_run_id if request.target.kind == TargetKind.TEMPORARY else "test-snapshot"),
        )

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.parent_run_id
        return PolicyDecision(True, queued.pinned_snapshot_id or "test-snapshot")


@dataclass(frozen=True)
class _Services:
    agent_calls: AgentCallService
    agent_call_launch: AgentCallLaunchGateway
    native_call_work: AgentCallRuntimeRegistration
    agent_call_files: AgentCallFiles


@dataclass(frozen=True)
class _Transport:
    client: FlaskClient
    services: _Services
    policy: _Policy

    def launch(
        self,
        *,
        tenant_id: str | None = None,
        prior: AgentCallLaunch | None = None,
        allow_temporary: bool = True,
        trusted_capture: bool = True,
        granted_upload_ids: frozenset[str] = frozenset(),
    ) -> AgentCallLaunch:
        previous = prior.scope if prior is not None else None
        configuration_id = _id()
        context = AgentAppRuntimeBuildContext(
            dify_context=DifyRunContext(
                tenant_id=tenant_id or (previous.tenant_id if previous else _id()),
                app_id=previous.app_id if previous else _id(),
                user_id=previous.principal_id if previous else _id(),
                user_from=UserFrom.ACCOUNT,
                invoke_from=InvokeFrom.DEBUGGER,
            ),
            agent_id=previous.parent_agent_id if previous else _id(),
            agent_config_snapshot_id=configuration_id,
            agent_soul=AgentSoulConfig(
                allow_temporary_agents=allow_temporary,
                call_agents=[] if allow_temporary else [{"kind": "dify", "agent_id": _id()}],
            ),
            conversation_id=previous.conversation_id if previous and previous.conversation_id is not None else _id(),
            user_query="Parent",
            idempotency_key=_id(),
            binding_id=_id(),
            backend_binding_ref="runtime-fixture",
        )
        launch = self.services.agent_call_launch.agent_app(
            context,
            granted_upload_ids=granted_upload_ids,
            temporary_configuration=TemporaryCallConfiguration(configuration_id, "snapshot", {"fixture": "transport"})
            if trusted_capture
            else None,
        )
        assert launch is not None
        return launch

    def post(self, launch: AgentCallLaunch, run_id: str, action: str, **fields: object) -> TestResponse:
        return self.client.post(
            _URL,
            headers=_HEADERS,
            json={"capability": launch.layer.config["capability"], "run_id": run_id, "action": action, **fields},
        )


@pytest.fixture
def transport(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Iterator[_Transport]:
    repository = SqlAlchemyAgentCallRepository(sqlite_session_factory)
    policy = _Policy()
    service = AgentCallService(repository, policy)
    registrations = AgentCallRuntimeRegistration(sqlite_session_factory)
    gateway = AgentCallLaunchGateway(
        calls=service,
        parents=AgentCallParentRuntime(service),
        configurations=repository,
        registrations=registrations,
        targets=RuntimeTargetResolver(
            store=SQLAlchemyAgentCallTargetStore(session_factory=sqlite_session_factory), access=policy
        ),
        secret="runtime-signing-secret",
        app_timeout=120,
        workflow_timeout=120,
    )
    files = AgentCallFiles(
        repository=AgentCallFileRepository(sqlite_session_factory),
        registrations=registrations,
        launch=gateway,
        access=policy,
        secret="files-fixture-secret",
        link_seconds=60,
    )
    services = _Services(service, gateway, registrations, files)
    monkeypatch.setattr(calls_module, "application_services", lambda: services)
    monkeypatch.setattr(child_calls_module, "application_services", lambda: services)
    monkeypatch.setattr(file_requests, "application_services", lambda: services)
    monkeypatch.setattr(file_transfers, "application_services", lambda: services)
    monkeypatch.setattr(console_wraps, "_is_setup_completed", lambda: True)
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(bp)
    app.register_blueprint(files_bp)
    with config_overrides_context(PLUGIN_DAEMON_KEY="fixture", INNER_API_KEY_FOR_PLUGIN=_HEADERS["X-Inner-Api-Key"]):
        yield _Transport(app.test_client(), services, policy)


def test_runtime_transport_requires_private_key_and_rejects_run_substitution(transport: _Transport) -> None:
    launch = transport.launch()
    run = uuid4().hex
    body = {"capability": launch.layer.config["capability"], "run_id": run, "action": "pending"}
    assert transport.client.post(_URL, json=body).status_code == 404
    response = transport.client.post(_URL, headers=_HEADERS, json={**body, "principal_id": _id()})
    assert response.status_code == 400
    assert str(body["capability"]) not in response.get_data(as_text=True)
    assert transport.client.post(_URL, headers=_HEADERS, json={**body, "capability": "a" * 101}).status_code == 404
    assert transport.post(launch, run, "pending").get_json() == {"results": []}
    assert transport.post(launch, uuid4().hex, "pending").status_code == 404
    assert transport.post(transport.launch(), run, "pending").status_code == 404


@pytest.mark.parametrize(
    ("kind", "name", "expected"),
    [
        ("temporary", "  Quote comparison  ", "Quote comparison"),
        ("temporary", "  " + "报价" * 33, "报价" * 32),
        pytest.param("temporary", "🔎" * 65, "🔎" * 64, id="unicode-code-points"),
        ("temporary", "Review Bearer private-marker", "Review Bearer [redacted]"),
        ("temporary", "Review https://user:" + "p" * 80 + "@example.org", "Review https://user:[redacted]@example.org"),
        pytest.param("temporary", '{"storage_key":"' + "p" * 17000 + '"}', "[redacted]", id="oversized-json"),
        ("temporary", r'{"task":"\ud800"}', '{"task": "?"}'),
        ("temporary", " \t\x00\n", None),
        ("dify", "Ignored", None),
        ("external", "Ignored", None),
    ],
)
def test_task_name_is_optional_display_metadata_in_thinking_and_logs(
    transport: _Transport, sqlite_session_factory: sessionmaker[Session], kind: str, name: str, expected: str | None
) -> None:
    transport.policy.allow_native = True
    launch, run = transport.launch(), uuid4().hex
    fields = {"target_kind": kind, "target_id": _id(), "idempotency_key": "once", "input": "explicit input"}
    receipt = transport.post(launch, run, "start", task_name=name, **fields).get_json()
    call_id = receipt["call_id"]
    retry = {"task_name": expected} if expected else {}
    assert transport.post(launch, run, "start", **fields, **retry).get_json() == receipt
    if expected:
        changed = transport.post(launch, run, "start", task_name="Different", **fields).get_json()
        assert changed == {"kind": "error", "reason": "admission_changed"}

    logs = AgentCallLogs(SQLAlchemyAgentCallLogs(sqlite_session_factory))
    (event,) = AgentCallThinking(logs, launch.scope).changes(force=True)
    (item,) = logs.list_direct(launch.scope, historical=False).model_dump(mode="json")["items"]
    detail = logs.detail(launch.scope, call_id).model_dump(mode="json")
    assert event.input == detail["input"] == "explicit input"
    for payload in (event.model_dump(mode="json"), item, detail):
        assert payload["call_id"] == call_id
        assert ("task_name" in payload) == (expected is not None)
        assert payload.get("task_name") == expected
    with sqlite_session_factory() as session:
        assert session.get_one(AgentCall, call_id).task_name == expected


def test_inner_calls_share_and_acknowledge_the_same_terminal_after_matching_checkpoint(transport: _Transport) -> None:
    launch = transport.launch()
    run = uuid4().hex
    created = transport.post(
        launch, run, "start", target_id=_id(), target_kind="temporary", idempotency_key="once", input="original"
    ).get_json()
    call_id = created["call_id"]
    service = transport.services.agent_calls
    grant = service.dispatch(launch.scope, call_id)
    assert grant is not None
    service.record_started(launch.scope, call_id, grant.dispatch_token, _id())
    for index in range(100):
        service.append_child_message(
            launch.scope, call_id, grant.dispatch_token, f"progress-{index}", MessageKind.PROGRESS, "progress"
        )
    service.append_child_message(
        launch.scope, call_id, grant.dispatch_token, "question", MessageKind.NEEDS_INPUT, {"question": "Which one?"}
    )
    progress = transport.post(launch, run, "wait", call_id=call_id).get_json()
    assert progress == {"kind": "pending", "call_id": call_id, "sequence": 100}
    action = transport.post(launch, run, "wait", call_id=call_id, after_sequence=progress["sequence"]).get_json()
    assert action["kind"] == "actionable"
    assert action["payload"] == {"question": "Which one?"}
    assert (
        transport.post(
            launch, run, "supplement", call_id=call_id, input="one", idempotency_key="supplement"
        ).get_json()["kind"]
        == "accepted"
    )
    service.finish_call(launch.scope, call_id, grant.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED, "ok"))
    terminal = transport.post(launch, run, "wait", call_id=call_id).get_json()
    assert terminal == transport.post(launch, run, "pending").get_json()["results"][0]
    foreign = transport.launch()
    assert transport.post(foreign, uuid4().hex, "wait", call_id=call_id).get_json() == {
        "kind": "error",
        "reason": "call_unavailable",
    }
    query = transport.post(launch, run, "query", call_id=call_id).get_json()
    assert query["input"] == "original"
    assert "files" not in query
    assert "stop_requested_at" not in query.get("status_details", {})
    assert "stop_confirmed_at" not in query.get("status_details", {})
    assert not query["consumed"]
    assert "delivery_token" not in query
    snapshot = SessionSnapshot(
        layers={
            "agent_call": {
                "run_id": run,
                "receipts": [{"call_id": call_id, "delivery_token": terminal["delivery_token"]}],
            }
        }
    )
    launch.acknowledge(uuid4().hex, snapshot)
    assert not transport.post(launch, run, "query", call_id=call_id).get_json()["consumed"]
    launch.acknowledge(run, snapshot)
    assert transport.post(launch, run, "query", call_id=call_id).get_json()["consumed"]
    assert transport.post(launch, run, "wait", call_id=call_id).get_json()["kind"] == "already_in_context"
    assert transport.post(launch, run, "pending").get_json() == {"results": []}


def test_call_deadline_ends_the_wait_without_confirming_cancellation(transport: _Transport) -> None:
    launch = transport.launch()
    run = uuid4().hex
    accepted = transport.post(
        launch, run, "start", target_id=_id(), target_kind="temporary", idempotency_key="deadline"
    ).get_json()
    call_id = accepted["call_id"]
    service = transport.services.agent_calls
    permit = service.dispatch(launch.scope, call_id)
    assert permit is not None
    service.record_started(launch.scope, call_id, permit.dispatch_token, _id())
    service.append_child_message(
        launch.scope, call_id, permit.dispatch_token, "progress-1", MessageKind.PROGRESS, {"text": "Draft"}
    )

    assert service.request_stop(launch.scope, call_id, reason="deadline_exceeded") == (call_id,)
    ended = transport.post(launch, run, "wait", call_id=call_id).get_json()
    assert ended == {
        "kind": "ended",
        "call_id": call_id,
        "reason": "deadline_exceeded",
        "status": "running",
        "partial_events": [{"kind": "progress", "sequence": 1, "payload": {"text": "Draft"}}],
    }
    service.record_cancel_dispatched(launch.scope, call_id, permit.dispatch_token)
    query = transport.post(launch, run, "query", call_id=call_id).get_json()
    assert query["status"] == "running"
    details = query["status_details"]
    assert details["last_execution_state"] == "running"
    assert details["wait_ended_reason"] == details["stop_requested_reason"] == "deadline_exceeded"
    assert details["cancel_dispatched_at"]
    assert "stop_confirmed_at" not in details

    service.finish_call(
        launch.scope,
        call_id,
        permit.dispatch_token,
        TerminalResult(
            "cancelled-1", CallStatus.STOPPED, reason="native_cancelled", confirmation_source="native_run_event"
        ),
    )
    settled = transport.post(launch, run, "query", call_id=call_id).get_json()
    assert settled["status"] == "stopped"
    assert settled["status_details"]["stop_confirmed_source"] == "native_run_event"
    assert settled["status_details"]["wait_ended_at"] == details["wait_ended_at"]
    assert settled["status_details"]["cancel_dispatched_at"] == details["cancel_dispatched_at"]
    result = transport.post(launch, run, "wait", call_id=call_id).get_json()
    assert result["kind"] == "terminal"
    assert result["result"]["partial_events"] == ended["partial_events"]


def test_pending_offer_pages_use_an_owned_stable_terminal_cursor(transport: _Transport) -> None:
    launch = transport.launch()
    run = uuid4().hex
    service = transport.services.agent_calls
    for number in range(2):
        receipt = transport.post(
            launch, run, "start", target_id=_id(), target_kind="temporary", idempotency_key=f"page-{number}"
        ).get_json()
        grant = service.dispatch(launch.scope, receipt["call_id"])
        assert grant is not None
        service.finish_call(
            launch.scope, grant.call_id, grant.dispatch_token, TerminalResult(f"done-{number}", CallStatus.SUCCEEDED)
        )

    (head,) = service.pending_result_offers(launch.scope, limit=1)
    (tail,) = service.pending_result_offers(launch.scope, limit=1, after_call_id=head.call_id)
    assert head.call_id != tail.call_id
    assert service.pending_result_offers(launch.scope, after_call_id=tail.call_id) == ()
    foreign = transport.launch()
    response = transport.post(foreign, uuid4().hex, "pending", after_call_id=head.call_id)
    assert response.get_json() == {"kind": "error", "reason": "call_unavailable"}


def test_same_tenant_tools_cannot_change_another_parents_running_call(transport: _Transport) -> None:
    owner = transport.launch()
    run_id = uuid4().hex
    parent = owner.scope
    other = transport.launch(tenant_id=parent.tenant_id)
    assert transport.post(owner, run_id, "start", idempotency_key="missing-target").get_json() == {
        "kind": "error",
        "reason": "invalid_operation",
    }
    assert transport.post(
        owner, run_id, "start", target_id=_id(), target_kind="dify", idempotency_key="unconfigured-target"
    ).get_json() == {"kind": "error", "reason": "target_not_configured"}
    receipt = transport.post(
        owner, run_id, "start", target_id=_id(), target_kind="temporary", idempotency_key="start"
    ).get_json()
    call_id = receipt["call_id"]
    service = transport.services.agent_calls
    permit = service.dispatch(parent, call_id)
    assert permit is not None
    service.record_started(parent, call_id, permit.dispatch_token, _id())

    other_run = uuid4().hex
    for operation in ("query", "wait", "supplement", "stop"):
        response = transport.post(other, other_run, operation, call_id=call_id, idempotency_key="foreign", input="x")
        assert response.get_json() == {"kind": "error", "reason": "call_unavailable"}
    assert service.list_messages(parent, call_id) == ()
    assert service.get_call(parent, call_id).stop_requested_at is None

    assert transport.post(owner, run_id, "stop", call_id=call_id).get_json() == {
        "kind": "stop_requested",
        "call_ids": [call_id],
    }
    assert service.get_call(parent, call_id).stop_requested_at is not None
    assert transport.post(owner, run_id, "close").get_json() == {"kind": "closed"}
    assert transport.post(owner, run_id, "wait", call_id=call_id).get_json() == {"kind": "closed", "call_id": call_id}


def test_legacy_parent_without_capture_cannot_start_temporary_call(
    transport: _Transport, sqlite_session_factory: sessionmaker[Session]
) -> None:
    launch = transport.launch(trusted_capture=False)

    response = transport.post(
        launch, uuid4().hex, "start", target_kind="temporary", target_id=_id(), idempotency_key="legacy"
    )

    assert response.get_json() == {"kind": "error", "reason": "temporary_configuration_unavailable"}
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AgentCall)) == 0


def test_current_parent_opt_out_refuses_temporary_continuation_without_changing_old_call(
    transport: _Transport, sqlite_session_factory: sessionmaker[Session]
) -> None:
    original = transport.launch()
    target_id = _id()
    receipt = transport.post(
        original, uuid4().hex, "start", target_kind="temporary", target_id=target_id, idempotency_key="first"
    ).get_json()
    calls = transport.services.agent_calls
    permit = calls.dispatch(original.scope, receipt["call_id"])
    assert permit is not None
    calls.record_started(original.scope, permit.call_id, permit.dispatch_token, _id())
    calls.finish_call(
        original.scope, permit.call_id, permit.dispatch_token, TerminalResult("partial", CallStatus.FAILED, "preserved")
    )
    current = transport.launch(prior=original, allow_temporary=False)

    response = transport.post(
        current,
        uuid4().hex,
        "continue",
        target_kind="temporary",
        target_id=target_id,
        previous_call_id=permit.call_id,
        idempotency_key="disabled-continuation",
    )

    assert response.get_json() == {"kind": "error", "reason": "temporary_configuration_unavailable"}
    saved = calls.get_call(original.scope, permit.call_id)
    assert saved.status == CallStatus.FAILED
    assert saved.output_data == "preserved"
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AgentCall)) == 1


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
# spec: agent-v2-conversation-runtime/review-supplements-before-finishing-a-child
def test_child_finalization_serializes_accepted_input_and_closes_late_writes(
    transport: _Transport, kind: TargetKind
) -> None:
    """Both native child kinds must review winning input or explicitly reject a new write after sealing."""
    transport.policy.allow_native = True
    launch = transport.launch()
    parent = launch.scope
    calls = transport.services.agent_calls
    call_id = calls.admit(parent, AdmissionRequest("child", Target(kind, _id()), "83 * 89")).call_id
    permit = calls.dispatch(parent, call_id)
    assert permit is not None
    run_id = _id()
    calls.record_started(parent, call_id, permit.dispatch_token, run_id)
    credentials = {"call_id": call_id, "dispatch_token": permit.dispatch_token, "run_id": run_id}

    def child(after: int, **fields: object) -> TestResponse:
        """Send a scoped seal or read over the real mailbox transport."""
        return transport.client.post(
            "/inner/api/agent-call/child-runtime",
            headers=_HEADERS,
            json={**credentials, "action": "try_finalize", "after_sequence": after, **fields},
        )

    first = calls.append_supplement(parent, call_id, "first", "add 5")
    assert child(0, action="read").get_json()["next_sequence"] == first.sequence
    second = calls.append_supplement(parent, call_id, "second", "multiply by 2")
    assert child(first.sequence).get_json() == {"kind": "review"}
    assert child(first.sequence, action="read").get_json()["messages"] == [
        {"sequence": second.sequence, "payload": "multiply by 2"}
    ]
    assert child(second.sequence, run_id=_id()).status_code == 404
    assert child(second.sequence, dispatch_token=_id()).status_code == 404
    assert child(second.sequence + 1).get_json() == {"kind": "closed"}
    assert not calls.read_events(parent, call_id).closed
    assert child(second.sequence).get_json() == {"kind": "sealed"}
    assert child(second.sequence).get_json() == {"kind": "sealed"}
    assert calls.read_events(parent, call_id).closed
    assert calls.append_supplement(parent, call_id, "second", "multiply by 2") == second
    late = transport.post(launch, uuid4().hex, "supplement", call_id=call_id, input="too late", idempotency_key="third")
    assert late.get_json() == {"kind": "error", "reason": "call_no_longer_active"}
    assert calls.list_messages(parent, call_id) == (first, second)
    calls.finish_call(parent, call_id, permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED, "14784"))
    assert child(second.sequence).get_json() == {"kind": "closed"}


# spec: agent-v2-conversation-runtime/keep-late-questions-in-history
def test_native_child_mailbox_is_fenced_and_reads_only_supplements(transport: _Transport) -> None:
    """Only the original dispatch can ask a question, including when it races with Parent closure."""
    transport.policy.allow_native = True
    parent = transport.launch().scope
    calls = transport.services.agent_calls
    receipt = calls.admit(parent, AdmissionRequest("child", Target(TargetKind.DIFY, _id()), "original"))
    permit = calls.dispatch(parent, receipt.call_id)
    assert permit is not None
    child_run = uuid4().hex
    credentials = {
        "call_id": receipt.call_id,
        "dispatch_token": permit.dispatch_token,
        "run_id": child_run,
        "action": "read",
    }
    path = "/inner/api/agent-call/child-runtime"
    assert transport.client.post(path, json=credentials).status_code == 404
    assert transport.client.post(path, headers=_HEADERS, json=credentials).get_json() == {"kind": "pending"}
    calls.record_uncertain(
        parent, receipt.call_id, permit.dispatch_token, "native_submission_unknown", submission_only=True
    )
    assert transport.client.post(path, headers=_HEADERS, json=credentials).get_json() == {"kind": "pending"}
    calls.record_started(parent, receipt.call_id, permit.dispatch_token, child_run)
    recovered = calls.get_call(parent, receipt.call_id)
    assert recovered.status == CallStatus.RUNNING
    assert recovered.wait_ended_reason == "native_submission_unknown"
    calls.record_uncertain(parent, receipt.call_id, permit.dispatch_token, "native_observation_unavailable")
    assert calls.get_call(parent, receipt.call_id).status == CallStatus.OUTCOME_UNKNOWN
    # Exact established execution can still read supplements after probe uncertainty.
    for field in ("dispatch_token", "run_id"):
        response = transport.client.post(path, headers=_HEADERS, json={**credentials, field: _id()})
        assert response.status_code == 404

    question = {
        **credentials,
        "action": "request_input",
        "message_key": "question",
        "question": "Which unit?",
        "artifacts": [{"name": "measurements"}],
    }
    accepted = transport.client.post(path, headers=_HEADERS, json=question).get_json()
    assert accepted == {"kind": "accepted", "sequence": 1}
    assert transport.client.post(path, headers=_HEADERS, json=question).get_json() == accepted
    calls.append_supplement(parent, receipt.call_id, "answer", {"unit": "kg"})
    delivered = transport.client.post(
        path, headers=_HEADERS, json={**credentials, "after_sequence": accepted["sequence"]}
    ).get_json()
    assert delivered == {
        "kind": "ready",
        "messages": [{"sequence": 2, "payload": {"unit": "kg"}, "question_sequence": 1}],
        "next_sequence": 2,
        "has_more": False,
    }
    assert calls.get_call(parent, receipt.call_id).input_data == "original"
    calls.close_parent(parent)
    assert transport.client.post(path, headers=_HEADERS, json=credentials).get_json() == {"kind": "closed"}
    late = {**question, "message_key": "late", "question": "Any other units?"}
    assert transport.client.post(path, headers=_HEADERS, json={**late, "run_id": _id()}).status_code == 404
    for _ in range(2):
        assert transport.client.post(path, headers=_HEADERS, json=late).get_json() == {"kind": "closed"}
    assert [message.message_key for message in calls.list_messages(parent, receipt.call_id)] == [
        "question",
        "answer",
        "late",
    ]


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
@pytest.mark.parametrize("outcome", ["timeout", "answered", "unavailable"])
# spec: agent-v2-conversation-runtime/finish-with-missing-information
def test_native_question_expiry_returns_the_winning_decision(
    transport: _Transport, kind: TargetKind, outcome: str
) -> None:
    """An authenticated expiry can only close the selected question or return the answer that won the race."""
    transport.policy.allow_native = True
    parent = transport.launch().scope
    calls = transport.services.agent_calls
    request = AdmissionRequest("child", Target(kind, _id()), "PO-2048", output_format=OutputFormat.JSON_ARRAY)
    call_id = calls.admit(parent, request).call_id
    permit = calls.dispatch(parent, call_id)
    assert permit is not None
    run_id = _id()
    calls.record_started(parent, call_id, permit.dispatch_token, run_id)
    credentials = {"call_id": call_id, "dispatch_token": permit.dispatch_token, "run_id": run_id}

    def child(action: str, **data: object) -> TestResponse:
        """Send a request on the established run, returning the actual inner API response."""
        return transport.client.post(
            "/inner/api/agent-call/child-runtime",
            headers=_HEADERS,
            json={**credentials, "action": action, **data},
        )

    question = {"message_key": "pick", "question": "Which batch?", "completed_work": "Found PO-2048"}
    assert child("request_input", **question).get_json() == {
        "kind": "accepted",
        "sequence": 1,
        "output_format": "json_array",
    }
    assert calls.list_messages(parent, call_id)[0].payload == {
        "question": "Which batch?",
        "completed_work": "Found PO-2048",
        "artifacts": [],
    }
    assert child("expire_input").status_code == 400
    assert child("expire_input", question_sequence=1, run_id=_id()).status_code == 404
    if outcome != "timeout":
        calls.append_supplement(
            parent,
            call_id,
            "answer",
            "A" if outcome == "answered" else "Unknown",
            question_sequence=1,
            unavailable=outcome == "unavailable",
        )
    result = child("expire_input", question_sequence=1, after_sequence=0).get_json()
    if outcome == "timeout":
        assert result == {"kind": "expired"}
        assert child("expire_input", question_sequence=1).get_json() == result
        assert calls.read_events(parent, call_id).closed
        assert calls.get_call(parent, call_id).status == CallStatus.RUNNING
    else:
        assert result["kind"] == "ready"
        [reply] = result["messages"]
        assert reply["sequence"] == 2
        assert reply["question_sequence"] == 1
        assert reply.get("unavailable", False) == (outcome == "unavailable")
        assert reply["payload"] == ("A" if outcome == "answered" else "Unknown")
    if outcome == "unavailable":
        # The original response may have raced ahead of the child's acceptance receipt.
        assert child("request_input", **question).get_json()["sequence"] == 1
    if outcome != "answered":
        for _ in range(2):
            late = child("request_input", message_key="late", question="Should I guess?")
            assert late.get_json() == {"kind": "closed"}
        history = calls.list_messages(parent, call_id)
        assert [item.message_key for item in history].count("late") == 1
        assert all(item.sequence == 1 for item in calls.parent_delivery(parent).questions)


def test_scoped_file_handoff_survives_retirement_and_borrowed_tickets_are_revoked(
    transport: _Transport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    launch = transport.launch()
    run = _id()
    same_actor = transport.launch(prior=launch)
    another_actor = transport.launch(tenant_id=launch.scope.tenant_id)

    files = transport.services.agent_call_files
    capability = launch.layer.config["capability"]
    same_cap = same_actor.layer.config["capability"]
    other_cap = another_actor.layer.config["capability"]
    assert isinstance(capability, str)
    assert isinstance(same_cap, str)
    assert isinstance(other_cap, str)
    owner = files.open(FileAuthority(run, capability))
    sibling = files.open(FileAuthority(_id(), same_cap))
    other = files.open(FileAuthority(_id(), other_cap))

    def ticket(uri: str) -> str:
        return parse_qs(urlsplit(uri).query)["ticket"][0]

    source_ticket = ticket(files.upload_uri(owner, "input.txt", "text/plain", 1024))
    material = files.upload(source_ticket, BytesIO(b"parent material"), name="input.txt", mime_type="text/plain")
    assert (
        files.upload(source_ticket, BytesIO(b"parent material"), name="input.txt", mime_type="text/plain") == material
    )
    for unauthorized in (sibling, other):
        with pytest.raises(CallFileError, match="permission_denied"):
            files.download_uri(unauthorized, material.reference, local_file=False)

    target = Target(TargetKind.TEMPORARY, _id())
    calls = transport.services.agent_calls
    call_id = calls.admit(launch.scope, AdmissionRequest("first", target, "use the attachment")).call_id
    permit = calls.dispatch(launch.scope, call_id)
    assert permit is not None
    native_run = _id()
    calls.record_started(launch.scope, call_id, permit.dispatch_token, native_run)
    child = files.open(FileAuthority(native_run, call_id=call_id, dispatch_token=permit.dispatch_token))
    with pytest.raises(CallFileError, match="permission_denied"):
        files.download_uri(child, material.reference, local_file=False)
    calls.append_supplement(launch.scope, call_id, "feed", None, material_ids=(material.id,))
    child_mailbox = transport.client.post(
        "/inner/api/agent-call/child-runtime",
        headers=_HEADERS,
        json={"call_id": call_id, "run_id": native_run, "dispatch_token": permit.dispatch_token, "action": "read"},
    )
    assert child_mailbox.status_code == 200
    mailbox_body = child_mailbox.get_json()
    assert isinstance(mailbox_body, dict)
    assert mailbox_body["messages"][0]["materials"] == [
        {"transfer_method": "tool_file", "reference": material.reference}
    ]
    _, material_link = files.download_uri(child, material.reference, local_file=False)
    assert b"".join(files.download(ticket(material_link))[1]) == b"parent material"

    withdrawn = files.upload(
        ticket(files.upload_uri(owner, "withdrawn.txt", "text/plain", 1024)),
        BytesIO(b"withdrawn after admission"),
        name="withdrawn.txt",
        mime_type="text/plain",
    )
    feed = calls.append_supplement(
        launch.scope, call_id, "more", "keep the remaining evidence", material_ids=(material.id, withdrawn.id)
    )
    with sqlite_session_factory() as session:
        storage.delete(session.get_one(ToolFile, withdrawn.id).file_key)
    mailbox = transport.client.post(
        "/inner/api/agent-call/child-runtime",
        headers=_HEADERS,
        json={
            "call_id": call_id,
            "run_id": native_run,
            "dispatch_token": permit.dispatch_token,
            "action": "read",
            "after_sequence": feed.sequence - 1,
        },
    ).get_json()
    assert isinstance(mailbox, dict)
    assert mailbox["messages"][0]["payload"] == "keep the remaining evidence"
    assert mailbox["messages"][0]["material_status"] == "material_unavailable"
    assert mailbox["messages"][0]["materials"] == [{"transfer_method": "tool_file", "reference": material.reference}]

    proof = files.upload(
        ticket(files.upload_uri(child, "proof.txt", "text/plain", 1024)),
        BytesIO(b"durable child output"),
        name="proof.txt",
        mime_type="text/plain",
    )
    staged = files.upload(
        ticket(files.upload_uri(child, "staged.txt", "text/plain", 1024)),
        BytesIO(b"undelivered"),
        name="staged.txt",
        mime_type="text/plain",
    )
    publish = {
        "call_id": call_id,
        "run_id": native_run,
        "dispatch_token": permit.dispatch_token,
        "action": "publish_artifact",
    }
    publish_url = "/inner/api/agent-call/child-runtime"
    assert transport.client.post(publish_url, headers=_HEADERS, json=publish).status_code == 400
    denied = transport.client.post(publish_url, headers=_HEADERS, json={**publish, "reference": material.reference})
    assert denied.get_json() == {"kind": "error", "reason": "permission_denied"}
    published = transport.client.post(publish_url, headers=_HEADERS, json={**publish, "reference": proof.reference})
    assert published.get_json() == {"kind": "published", "file": proof.visible_metadata()}
    assert files.publish_child(child, proof.reference) == proof
    # Named uses of one stored file retain their positions without changing the legacy receipt or file grants.
    report = {"variable_name": "  report ", "variable_type": "file"}
    appendix = {"variable_name": "appendices", "variable_type": "array[file]"}
    for fields in (appendix, {**report, "variable_index": 1}, {**appendix, "variable_index": False}):
        invalid = {**publish, "reference": proof.reference, **fields}
        assert transport.client.post(publish_url, headers=_HEADERS, json=invalid).status_code == 400
    for slot in (report, {**appendix, "variable_index": 1}, {**appendix, "variable_index": 0}, report):
        named = {**publish, "reference": proof.reference, **slot}
        assert transport.client.post(publish_url, headers=_HEADERS, json=named).get_json() == published.get_json()
    detail = AgentCallLogs(SQLAlchemyAgentCallLogs(sqlite_session_factory)).detail(launch.scope, call_id)
    assert [(item.variable_name, item.variable_type, item.reference) for item in detail.files] == [
        ("report", "file", proof.reference),
        ("appendices", "array[file]", proof.reference),
        ("appendices", "array[file]", proof.reference),
    ]
    query = transport.post(launch, run, "query", call_id=call_id).get_json()
    assert isinstance(query, dict)
    assert query["files"] == [proof.visible_metadata()]
    assert files.list_delivered(launch.scope, call_id) == (proof,)

    calls.request_stop(launch.scope, call_id)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.download(ticket(material_link))
    _, usable_material = files.download_uri(owner, material.reference, local_file=False)
    assert b"".join(files.download(ticket(usable_material))[1]) == b"parent material"

    calls.finish_call(launch.scope, call_id, permit.dispatch_token, TerminalResult("stopped", CallStatus.STOPPED))
    terminal = transport.post(launch, run, "wait", call_id=call_id).get_json()
    assert isinstance(terminal, dict)
    assert terminal["result"]["files"] == [proof.visible_metadata()]
    files.cleanup_retired_children()
    with sqlite_session_factory() as session:
        assert session.get(ToolFile, staged.id) is None
        assert session.get(ToolFile, material.id) is not None
        assert session.get(ToolFile, proof.id) is not None
    calls.close_parent(launch.scope)
    _, proof_link = files.download_uri(owner, proof.reference, local_file=False)
    assert b"".join(files.download(ticket(proof_link))[1]) == b"durable child output"
    for unauthorized in (sibling, other):
        with pytest.raises(CallFileError, match="permission_denied"):
            files.download_uri(unauthorized, proof.reference, local_file=False)


def test_scoped_file_http_uses_private_tickets_and_distinguishes_expiry_and_deletion(
    transport: _Transport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    launch = transport.launch()
    capability = launch.layer.config["capability"]
    assert isinstance(capability, str)
    run_id = _id()
    identity = {
        "tenant_id": launch.scope.tenant_id,
        "user_id": launch.scope.principal_id,
        "user_from": "account",
        "agent_call_authority": {"run_id": run_id, "capability": capability},
    }
    allocation = transport.client.post(
        "/inner/api/agent/files/upload-request",
        headers=_HEADERS,
        json={**identity, "filename": "report.txt", "mimetype": "text/plain", "max_size": 4},
    )
    assert allocation.status_code == 200
    allocation_body = allocation.get_json()
    assert isinstance(allocation_body, dict)
    uri = allocation_body["upload_uri"]
    altered = transport.client.post(uri, data={"file": (BytesIO(b"good"), "different.txt", "text/plain")})
    assert altered.status_code == 403
    oversized = transport.client.post(uri, data={"file": (BytesIO(b"large"), "report.txt", "text/plain")})
    assert oversized.status_code == 413
    uploaded = transport.client.post(uri, data={"file": (BytesIO(b"good"), "report.txt", "text/plain")})
    assert uploaded.status_code == 201
    uploaded_body = uploaded.get_json()
    assert isinstance(uploaded_body, dict)
    assert set(uploaded_body) == {"id", "reference", "name", "mime_type", "size", "source_url"}
    assert uploaded_body["name"] == "report.txt"
    assert uploaded_body["size"] == 4
    assert uploaded_body["source_url"] is None
    mapping = {"transfer_method": "tool_file", "reference": uploaded_body["reference"]}
    args = {**identity, "invoke_from": "debugger", "for_frontend": False, "file": mapping}
    action = "/inner/api/agent/files/download-request"
    allocated = transport.client.post(action, headers=_HEADERS, json=args)
    assert allocated.status_code == 200
    allocated_body = allocated.get_json()
    assert isinstance(allocated_body, dict)
    download_url = allocated_body["download_uri"]
    response = transport.client.get(download_url)
    assert response.get_data() == b"good"
    assert response.headers["Cache-Control"] == "private, no-store"
    for query in ("", "?ticket="):
        assert transport.client.get(f"/files/agent-call/download{query}").status_code == 403
        assert (
            transport.client.post(
                f"/files/agent-call/upload{query}", data={"file": (BytesIO(b"good"), "report.txt", "text/plain")}
            ).status_code
            == 400
        )
    assert transport.client.get("/files/agent-call/download?ticket=invalid").status_code == 403
    transport.policy.denied_parents.add(launch.scope.parent_run_id)
    assert transport.client.get(download_url).status_code == 403
    transport.policy.denied_parents.remove(launch.scope.parent_run_id)
    assert transport.client.get(download_url).status_code == 200

    signed_at = TimestampSigner("fixture").get_timestamp()
    with monkeypatch.context() as clock:
        clock.setattr(TimestampSigner, "get_timestamp", lambda _: signed_at + 120)
        assert transport.client.get(download_url).status_code == 410

    with sqlite_session_factory() as session:
        key = session.get_one(ToolFile, uploaded_body["id"]).file_key
    storage.delete(key)
    assert transport.client.get(download_url).status_code == 404
    assert transport.client.post(action, headers=_HEADERS, json=args).status_code == 404


def test_failed_or_revoked_file_upload_compensates_only_its_staged_bytes(
    transport: _Transport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    launch = transport.launch()
    capabilities = launch.layer.config["capability"]
    assert isinstance(capabilities, str)
    files = transport.services.agent_call_files
    parent = files.open(FileAuthority(_id(), capabilities))

    def upload_ticket(owner: RunFileOwner, name: str) -> str:
        return parse_qs(urlsplit(files.upload_uri(owner, name, "text/plain", 1024)).query)["ticket"][0]

    persistent = files.upload(
        upload_ticket(parent, "owner.txt"), BytesIO(b"keep me"), name="owner.txt", mime_type="text/plain"
    )
    calls = transport.services.agent_calls
    call_id = calls.admit(launch.scope, AdmissionRequest("child", Target(TargetKind.TEMPORARY, _id()), None)).call_id
    permit = calls.dispatch(launch.scope, call_id)
    assert permit is not None
    run_id = _id()
    calls.record_started(launch.scope, call_id, permit.dispatch_token, run_id)
    child = files.open(FileAuthority(run_id, call_id=call_id, dispatch_token=permit.dispatch_token))
    with pytest.raises(CallFileError, match="permission_denied"):
        files.open(FileAuthority(_id(), call_id=call_id, dispatch_token=permit.dispatch_token))
    staged = upload_ticket(child, "failure.txt")
    actual_save = storage.save
    written: list[str] = []

    def write_then_report_failure(key: str, content: bytes) -> None:
        actual_save(key, content)
        written.append(key)
        raise OSError("Fixture storage completed the object write but lost the response")

    with monkeypatch.context() as interrupted:
        interrupted.setattr(storage, "save", write_then_report_failure)
        with pytest.raises(CallFileError, match="file_storage_unavailable"):
            files.upload(staged, BytesIO(b"remove me"), name="failure.txt", mime_type="text/plain")
    assert len(written) == 1
    assert not storage.exists(written[0])

    def revoke_after_storage_write(key: str, content: bytes) -> None:
        actual_save(key, content)
        written.append(key)
        calls.request_stop(launch.scope, call_id)

    with monkeypatch.context() as revoked:
        revoked.setattr(storage, "save", revoke_after_storage_write)
        with pytest.raises(CallFileError, match="permission_denied"):
            files.upload(staged, BytesIO(b"remove me"), name="failure.txt", mime_type="text/plain")
    assert len(written) == 2
    assert not storage.exists(written[1])
    _, owner_url = files.download_uri(parent, persistent.reference, local_file=False)
    owner_ticket = parse_qs(urlsplit(owner_url).query)["ticket"][0]
    assert b"".join(files.download(owner_ticket)[1]) == b"keep me"


def test_external_file_storage_reuses_only_the_verified_invocations_durable_receipt(
    transport: _Transport,
    sqlite_session_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    transport.policy.allow_native = True
    launch = transport.launch()
    capability = launch.layer.config["capability"]
    assert isinstance(capability, str)
    files = transport.services.agent_call_files
    owner = files.open(FileAuthority(_id(), capability))
    calls = transport.services.agent_calls
    target = Target(TargetKind.EXTERNAL, _id())
    call_id = calls.admit(launch.scope, AdmissionRequest("external-file", target, "get the file")).call_id
    permit = calls.dispatch(launch.scope, call_id)
    assert permit is not None
    attempt = calls.get_dispatch(launch.scope, call_id, permit.dispatch_token)

    def attach(content: bytes) -> CallFile:
        return files.deliver_external_file(
            attempt,
            delivery_key="provider-file-coordinate",
            name="result.txt",
            mime_type="text/plain",
            content=content,
            source_url="https://provider.example",
        )

    with pytest.raises(CallFileError, match="permission_denied"):
        attach(b"unbound content")
    assert files.list_delivered(launch.scope, call_id) == ()

    with sqlite_session_factory.begin() as session:
        session.add(
            ExternalAgentInvocation(
                id=call_id,
                tenant_id=launch.scope.tenant_id,
                app_id=launch.scope.app_id,
                initiator_id=launch.scope.principal_id,
                agent_id=target.id,
                origin="agent_call",
                request_key=call_id,
                execution_key=call_id,
                binding_epoch=permit.context_id,
                connection_revision_id=permit.snapshot_id,
                runtime_snapshot={"scope": {"actor_role": launch.scope.principal_kind.value}},
                remote_state="completed",
                submission_state="accepted",
            )
        )
    denied = transport.post(
        launch,
        owner.run_id,
        "supplement",
        call_id=call_id,
        idempotency_key="outbound-file",
        material_ids=[_id()],
        input="read the file",
    )
    assert denied.get_json() == {"kind": "error", "reason": "external_material_policy_unavailable"}
    delivered = attach(b"verified content")
    assert attach(b"verified content") == delivered
    with pytest.raises(CallFileError, match="file_receipt_conflict"):
        attach(b"different content at the same coordinate")
    assert files.list_delivered(launch.scope, call_id) == (delivered,)
    assert delivered.source_url == "https://provider.example"
    _, location = files.download_uri(owner, delivered.reference, local_file=False)
    ticket = parse_qs(urlsplit(location).query)["ticket"][0]
    assert b"".join(files.download(ticket)[1]) == b"verified content"
    with sqlite_session_factory() as session:
        rows = list(session.scalars(select(ToolFile).where(ToolFile.agent_run_id == call_id)))
        assert len(rows) == 1
        assert storage.exists(rows[0].file_key)


def test_transferred_upload_requires_the_grant_even_under_the_same_original_actor(
    transport: _Transport,
    sqlite_session_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    ordinary = transport.launch()
    with sqlite_session_factory.begin() as session:
        upload = make_upload_file(
            tenant_id=ordinary.scope.tenant_id,
            name="agreement.txt",
            key="uploads/agreement.txt",
            created_by=ordinary.scope.principal_id,
            mime_type="text/plain",
        )
        session.add(upload)
        session.flush()
        upload_id = upload.id
        key = upload.key
    storage.save(key, b"authorized upload")
    selected = transport.launch(prior=ordinary, granted_upload_ids=frozenset({upload_id}))
    files = transport.services.agent_call_files

    def opened(launch: AgentCallLaunch) -> RunFileOwner:
        capability = launch.layer.config["capability"]
        assert isinstance(capability, str)
        return files.open(FileAuthority(_id(), capability))

    def read_uploaded(owner: RunFileOwner, reference: str) -> bytes:
        _, uri = files.download_uri(owner, reference, local_file=True)
        return b"".join(files.download(parse_qs(urlsplit(uri).query)["ticket"][0])[1])

    actual_owner = opened(selected)
    assert read_uploaded(actual_owner, upload_id) == b"authorized upload"
    with pytest.raises(CallFileError, match="permission_denied"):
        read_uploaded(opened(ordinary), upload_id)
    calls = transport.services.agent_calls
    target = Target(TargetKind.TEMPORARY, _id())
    call_id = calls.admit(selected.scope, AdmissionRequest("select-upload", target, "use this", (upload_id,))).call_id
    permit = calls.dispatch(selected.scope, call_id)
    assert permit is not None
    run_id = _id()
    calls.record_started(selected.scope, call_id, permit.dispatch_token, run_id)
    receiver = files.open(FileAuthority(run_id, call_id=call_id, dispatch_token=permit.dispatch_token))
    assert read_uploaded(receiver, upload_id) == b"authorized upload"
    calls.close_parent(selected.scope)
    assert read_uploaded(actual_owner, upload_id) == b"authorized upload"
    with pytest.raises(CallFileError, match="permission_denied"):
        read_uploaded(receiver, upload_id)


def test_datasource_file_cannot_bypass_agent_call_authority_and_parent_keeps_model_media(
    transport: _Transport,
    sqlite_session_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    launch = transport.launch()
    with sqlite_session_factory.begin() as session:
        secret_upload = make_upload_file(
            tenant_id=launch.scope.tenant_id,
            name="secret.txt",
            key="uploads/secret.txt",
            created_by=launch.scope.principal_id,
            mime_type="text/plain",
        )
        parent_upload = make_upload_file(
            tenant_id=launch.scope.tenant_id,
            name="chart.png",
            key="uploads/chart.png",
            created_by=launch.scope.principal_id,
            mime_type="image/png",
        )
        session.add_all([secret_upload, parent_upload])
        session.flush()
        secret_id, parent_upload_id = secret_upload.id, parent_upload.id
        storage.save(secret_upload.key, b"unselected-secret")
        storage.save(parent_upload.key, b"\x89PNG\r\n\x1a\n")

    selected = transport.launch(prior=launch, granted_upload_ids=frozenset({parent_upload_id}))
    capability = selected.layer.config["capability"]
    assert isinstance(capability, str)
    parent_run = _id()
    transport.services.agent_call_files.open(FileAuthority(parent_run, capability))

    # Top-level Parent reading its own granted local_file gets allow_model_media=True for read_media
    parent_resp = transport.client.post(
        "/inner/api/agent/files/download-request",
        headers=_HEADERS,
        json={
            "tenant_id": selected.scope.tenant_id,
            "user_id": selected.scope.principal_id,
            "user_from": "account",
            "invoke_from": "debugger",
            "for_frontend": False,
            "agent_call_authority": {"run_id": parent_run, "capability": capability},
            "file": {"transfer_method": "local_file", "reference": build_file_reference(record_id=parent_upload_id)},
        },
    )
    assert parent_resp.status_code == 200
    assert parent_resp.get_json()["allow_model_media"] is True

    # Start a child WITHOUT granting secret_id
    calls = transport.services.agent_calls
    req = AdmissionRequest("sec-child", Target(TargetKind.TEMPORARY, _id()), None)
    call_id = calls.admit(selected.scope, req).call_id
    permit = calls.dispatch(selected.scope, call_id)
    assert permit is not None
    child_run = _id()
    calls.record_started(selected.scope, call_id, permit.dispatch_token, child_run)
    child_auth = {"run_id": child_run, "call_id": call_id, "dispatch_token": permit.dispatch_token}

    # Neither local_file nor datasource_file nor remote_url may bypass agent_call_files for a child!
    for method, extra in (
        ("local_file", {"reference": build_file_reference(record_id=secret_id)}),
        ("datasource_file", {"reference": build_file_reference(record_id=secret_id)}),
        ("remote_url", {"url": "https://example.com/secret.txt"}),
    ):
        denied = transport.client.post(
            "/inner/api/agent/files/download-request",
            headers=_HEADERS,
            json={
                "tenant_id": selected.scope.tenant_id,
                "user_id": selected.scope.principal_id,
                "user_from": "account",
                "invoke_from": "debugger",
                "for_frontend": False,
                "agent_call_authority": child_auth,
                "file": {"transfer_method": method, **extra},
            },
        )
        assert denied.status_code == 403, (method, denied.get_json())


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
# spec: agent-v2-conversation-runtime/review-unseen-questions-before-submitting
def test_review_consumes_only_the_admitted_parents_observed_questions(transport: _Transport, kind: TargetKind) -> None:
    transport.policy.allow_native = True
    launch, run = transport.launch(), uuid4().hex
    calls, scope = transport.services.agent_calls, launch.scope
    cid = calls.admit(scope, AdmissionRequest("batch", Target(kind, _id()), "Find the delivery date")).call_id
    permit = calls.dispatch(scope, cid)
    assert permit is not None
    calls.record_started(scope, cid, permit.dispatch_token, _id())
    assert transport.post(launch, run, "pending").get_json() == {"has_calls": True, "results": []}
    question: dict[str, JsonValue] = {"question": "Which batch?", "completed_work": "Found two batches"}
    calls.append_child_message(scope, cid, permit.dispatch_token, "select", MessageKind.NEEDS_INPUT, question)
    assert transport.post(launch, run, "try_finalize").get_json() == {"kind": "review"}
    receipt = {"call_id": cid, "sequence": 1}
    pending = transport.post(launch, run, "pending").get_json()
    assert pending["results"] == [{"kind": "actionable", **receipt, "payload": question}]
    assert transport.post(launch, run, "wait", call_id=cid).get_json() == pending["results"][0]
    assert transport.post(launch, uuid4().hex, "try_finalize", seen_questions=[receipt]).status_code == 404
    foreign = transport.launch(tenant_id=scope.tenant_id)
    denied = transport.post(foreign, uuid4().hex, "pending", seen_questions=[receipt])
    assert denied.get_json() == {"kind": "error", "reason": "call_unavailable"}
    assert (
        transport.post(launch, run, "pending", after_call_id=cid, after_question_id=cid).get_json()["kind"] == "error"
    )
    assert transport.post(launch, run, "try_finalize", after_question_id=cid).get_json()["kind"] == "error"
    proactive = transport.post(
        launch, run, "supplement", call_id=cid, idempotency_key="other", proactive=True, input={"stock": 12}
    )
    assert proactive.get_json()["kind"] == "accepted"
    assert transport.post(launch, run, "try_finalize").get_json() == {"kind": "review"}
    # Waiting can occur before the next model hook confirms delivery. The
    # receipt is a read hint, not permission to consume the pending question.
    wait = {"call_id": cid, "after_sequence": 1, "seen_questions": [receipt]}
    unrelated = {**wait, "seen_questions": [{"call_id": _id(), "sequence": 1}]}
    assert transport.post(launch, run, "wait", **unrelated).get_json()["kind"] == "pending"
    assert transport.post(launch, run, "wait", **wait).get_json() == {"kind": "already_in_context", "call_id": cid}
    assert transport.post(launch, run, "try_finalize").get_json() == {"kind": "review"}
    assert transport.post(launch, run, "pending", seen_questions=[receipt]).get_json()["results"] == []
    assert transport.post(launch, run, "wait", **wait).get_json() == {"kind": "already_in_context", "call_id": cid}
    answer = transport.post(
        launch, run, "supplement", call_id=cid, idempotency_key="reply", question_sequence=1, input="B-120"
    )
    assert answer.get_json()["kind"] == "accepted"
    assert transport.post(launch, run, "wait", **wait).get_json()["kind"] == "pending"
    calls.append_child_message(
        scope, cid, permit.dispatch_token, "new", MessageKind.NEEDS_INPUT, {"question": "Which date?"}
    )
    assert transport.post(launch, run, "try_finalize", seen_questions=[receipt]).get_json() == {"kind": "review"}
    assert transport.post(launch, run, "wait", **wait).get_json()["sequence"] == 4
    [last] = transport.post(launch, run, "pending").get_json()["results"]
    assert last["sequence"] == 4
    assert transport.post(launch, run, "try_finalize", seen_questions=[{"call_id": cid, "sequence": 4}]).get_json() == {
        "kind": "sealed"
    }
    assert transport.post(launch, run, "try_finalize").get_json() == {"kind": "sealed"}
    assert transport.post(launch, run, "pending").get_json() == {"kind": "closed"}
    assert transport.post(launch, run, "close").get_json() == {"kind": "closed"}


# spec: agent-v2-conversation-runtime/review-unseen-questions-before-submitting
def test_missing_answer_requires_a_model_receipt_before_submission(transport: _Transport) -> None:
    launch, run = transport.launch(), uuid4().hex
    calls, scope = transport.services.agent_calls, launch.scope
    cid = calls.admit(scope, AdmissionRequest("batch", Target(TargetKind.TEMPORARY, _id()), "Check date")).call_id
    permit = calls.dispatch(scope, cid)
    assert permit is not None
    calls.record_started(scope, cid, permit.dispatch_token, _id())
    calls.append_child_message(
        scope, cid, permit.dispatch_token, "ask", MessageKind.NEEDS_INPUT, {"question": "Batch?"}
    )
    calls.expire_child_input(scope, cid, permit.dispatch_token, question_sequence=1, after_sequence=0)
    calls.finish_call(scope, cid, permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED, "Missing batch"))
    [lost] = transport.post(launch, run, "pending").get_json()["results"]
    assert transport.post(launch, run, "try_finalize").get_json() == {"kind": "review"}
    assert transport.post(launch, run, "wait", call_id=cid).get_json() == lost
    receipt = {"call_id": cid, "delivery_token": lost["delivery_token"]}
    assert transport.post(launch, run, "try_finalize", seen_results=[receipt]).get_json() == {"kind": "sealed"}
    assert calls.get_call(scope, cid).delivery_consumed_at is None


# spec: agent-v2-agent-stub/reject-an-invalid-configuration-file-download
def test_signed_upload_rejects_login_page_before_issuing_image_reference(
    transport: _Transport,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Old CLI uploads with a valid claim still need actual image bytes."""
    import base64

    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    launch = transport.launch()
    capability = launch.layer.config["capability"]
    assert isinstance(capability, str)
    files = transport.services.agent_call_files
    owner = files.open(FileAuthority(_id(), capability))
    uri = files.upload_uri(owner, "fixture.png", "image/png", 1024)
    for invalid in (b"<!doctype html><title>Sign in</title>private-marker", b"GIF89a", b"\x89PNG"):
        response = transport.client.post(uri, data={"file": (BytesIO(invalid), "fixture.png", "image/png")})
        assert response.status_code == 415
        assert b"private-marker" not in response.data
    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(ToolFile).where(ToolFile.agent_run_id == owner.run_id)) == 0
        )

    valid = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    response = transport.client.post(uri, data={"file": (BytesIO(valid), "fixture.png", "image/png")})
    assert response.status_code == 201
    uploaded = response.get_json()
    assert isinstance(uploaded, dict)
    _, location = files.download_uri(owner, uploaded["reference"], local_file=False)
    _, content = files.download(parse_qs(urlsplit(location).query)["ticket"][0])
    assert b"".join(content) == valid
