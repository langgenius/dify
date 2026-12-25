"""Exercise the exact Agent Call Invocation fence with real SQL and the A2A gateway."""

import base64
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import override
from urllib.parse import quote
from uuid import uuid4

import httpx
import pytest
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.external_agents.agent_call import ExternalAgentCallAdapter
from adapters.external_agents.gateway import A2AGateway
from adapters.external_agents.transport import BoundedTransport
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.agent_call import AgentCallParentRun
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentConnectionRevision,
    ExternalAgentHead,
    ExternalAgentInvocation,
)
from models.external_agent_trace import (
    ExternalAgentTraceRecord,
    ExternalAgentTraceStep,
    ExternalAgentTraceUsageSummary,
)
from models.model import App, AppMode
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.external_agents.observability_repository import (
    DatabaseExternalObservationAccess,
    ExternalObservabilityRepository,
)
from repositories.external_agents.runtime_repository import ExternalRuntimeRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchInput,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.external_contracts import ExternalCallState, ExternalCallUnavailableError
from services.agent_calls.files import CallFile, CallFileError, CallFileSlot, CallFileVariableType
from services.agent_calls.service import AgentCallService
from services.external_agents.agent_call_trace import (
    CALL_TRACE_CONTENT_KEY,
    ExternalCallInternalTrace,
    InternalTraceCapabilityState,
)
from services.external_agents.file_profile import FileLimits
from services.external_agents.observability import (
    ExternalObservabilityService,
    ObservationAccessDeniedError,
    ObservationConflictError,
    ObservationExpiredError,
    ObservationNotFoundError,
    TraceQuery,
)
from services.external_agents.protocol import TRACEABILITY_URI
from services.external_agents.runtime_contracts import RuntimeSettings, SubmissionState
from services.external_agents.traceability import TraceabilityNormalizer, TraceLimits, TraceState
from services.rbac.contracts import MyPermissionsResponse, ResourcePermissionSnapshot
from tests.unit_tests.adapters.external_agents.test_gateway import RecordingRequester, response, task

_OLD = "https://old.example"
_NEW = "https://new.example"
_TOKEN = "old/v1+credential="
_CONTEXT = "ctx-1"
_TASK = "task-1"


def _id() -> str:
    return str(uuid4())


@dataclass
class _Policy:
    revision: str
    allow_native: bool = False

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.tenant_id
        assert request.target.kind == TargetKind.EXTERNAL or self.allow_native
        return PolicyDecision(True, snapshot_id=pinned_snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.tenant_id
        assert queued.target.kind == TargetKind.EXTERNAL or self.allow_native
        return PolicyDecision(True, snapshot_id=self.revision)


class _Cipher:
    def decrypt(self, tenant_id: str, ciphertext: str) -> str:
        assert tenant_id
        assert ciphertext == "opaque persisted reference"
        return _TOKEN


@dataclass(frozen=True)
class _Harness:
    sessions: sessionmaker[Session]
    adapter: ExternalAgentCallAdapter
    calls: AgentCallService
    scope: ParentScope
    target: Target
    policy: _Policy
    requester: RecordingRequester

    def prepare(self, *, previous: str | None = None) -> DispatchInput:
        receipt = self.calls.admit(
            self.scope,
            AdmissionRequest(_id(), self.target, {"task": "one business request"}, previous_call_id=previous),
        )
        permit = self.calls.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        return self.calls.get_dispatch(self.scope, permit.call_id, permit.dispatch_token)

    def rotate(self, *, streaming: bool = False) -> str:
        revision = _id()
        with self.sessions.begin() as session:
            session.add(_revision(self.scope, self.target.id, revision, _NEW, bearer=False, streaming=streaming))
            session.get_one(ExternalAgentHead, self.target.id).active_connection_revision_id = revision
        self.policy.revision = revision
        return revision


def _revision(
    scope: ParentScope, agent_id: str, revision_id: str, endpoint: str, *, bearer: bool, streaming: bool
) -> ExternalAgentConnectionRevision:
    return ExternalAgentConnectionRevision(
        id=revision_id,
        tenant_id=scope.tenant_id,
        agent_id=agent_id,
        endpoint=endpoint,
        interface_url=endpoint + "/a2a",
        auth_type="bearer" if bearer else "none",
        credential_ciphertext="opaque persisted reference" if bearer else None,
        agent_card={"capabilities": {"streaming": streaming}},
        capabilities={},
        fingerprint="verified",
        auth_check="passed_for_read_endpoint",
        created_by=scope.principal_id,
        verified_at=naive_utc_now(),
    )


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session]) -> _Harness:
    run_id, tenant = _id(), _id()
    scope = ParentScope(
        tenant,
        _id(),
        run_id,
        run_id,
        _id(),
        PrincipalKind.END_USER,
        _id(),
        ParentSurface.AGENT_APP,
        conversation_id=_id(),
    )
    target = Target(TargetKind.EXTERNAL, _id())
    policy = _Policy(_id())
    with sqlite_session_factory.begin() as session:
        session.add(_revision(scope, target.id, policy.revision, _OLD, bearer=True, streaming=False))
        session.add(
            ExternalAgentHead(agent_id=target.id, tenant_id=tenant, active_connection_revision_id=policy.revision)
        )
    calls = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), policy)
    calls.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=5)))
    recorder = RecordingRequester([])
    adapter = ExternalAgentCallAdapter(
        repository=ExternalRuntimeRepository(sqlite_session_factory, RuntimeSettings()),
        gateway=A2AGateway(BoundedTransport(recorder), credential_decoder=_Cipher()),
        now=lambda: datetime.now(UTC),
        io_timeout_seconds=10,
        sse_window_seconds=20,
    )
    return _Harness(sqlite_session_factory, adapter, calls, scope, target, policy, recorder)


def _part_message(content: str, *, task_id: str | None = None, **metadata: str) -> dict[str, object]:
    return {
        "contextId": _CONTEXT,
        "messageId": _id(),
        "role": "ROLE_AGENT",
        "parts": [{"text": content}],
        **({"taskId": task_id} if task_id is not None else {}),
        **({"metadata": metadata} if metadata else {}),
    }


def _input_required() -> dict[str, object]:
    return task(
        status={
            "state": "TASK_STATE_INPUT_REQUIRED",
            "message": _part_message("Which implementation?", task_id=_TASK),
        },
        artifacts=[{"artifactId": "partial", "parts": [{"text": "safe partial"}]}],
    )


def test_direct_message_is_recovered_without_second_post_and_unowned_file_is_not_persisted(harness: _Harness) -> None:
    attempt = harness.prepare()
    receipt = _part_message(f"local context uses {_TOKEN}")
    receipt["parts"] = [*_part_list_for_test(receipt), {"url": "https://other.example/private-file"}]
    harness.requester.responses.append(response({"message": receipt}))

    result = harness.adapter.submit(attempt)
    assert result.state == ExternalCallState.SUCCEEDED
    assert result.task_id is None
    assert result.output == "local context uses [REDACTED]"
    assert result.reason == "unowned_file_output"
    assert harness.adapter.recover(harness.scope, attempt.permit.call_id) == result
    assert harness.adapter.submit(attempt) == result
    assert len(harness.requester.requests) == 1
    foreign = replace(harness.scope, principal_id=_id())
    assert harness.adapter.recover(foreign, attempt.permit.call_id) is None
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.connection_revision_id == attempt.permit.snapshot_id
        assert row.origin == "agent_call"
        assert row.remote_task_id is None
        assert _TOKEN not in json.dumps(row.runtime_snapshot)
        assert "other.example" not in json.dumps(row.response_payload)
        assert session.scalar(select(ExternalAgentCommand.id).limit(1)) is None


def _part_list_for_test(message: dict[str, object]) -> list[object]:
    parts = message["parts"]
    assert isinstance(parts, list)
    return parts


def test_rotated_connection_keeps_exact_task_query_supplement_and_cancel_pinned(harness: _Harness) -> None:
    first = harness.prepare()
    harness.requester.responses.append(response({"task": _input_required()}))
    waiting = harness.adapter.submit(first)
    assert waiting.state == ExternalCallState.INPUT_REQUIRED
    assert waiting.can_supplement
    assert waiting.output == "safe partial"
    assert waiting.action == {"question": "Which implementation?"}

    selected = harness.rotate()
    harness.requester.responses.extend(
        (
            response(_input_required()),
            response({"task": task()}),
            response(task()),
            response(task("TASK_STATE_CANCELED")),
        )
    )
    same = harness.adapter.query(first)
    assert same.version == waiting.version
    sent = harness.adapter.supplement(first, 1, "Use the existing service")
    assert sent.state == ExternalCallState.INPUT_REQUIRED
    assert sent.version == waiting.version
    assert harness.adapter.supplement(first, 1, "Do not send more than once") == sent
    working = harness.adapter.query(first)
    assert working.state == ExternalCallState.WORKING
    assert working.output == "safe partial"
    cancelled = harness.adapter.cancel(first)
    assert cancelled.accepted
    assert cancelled.observation is not None
    assert cancelled.observation.state == ExternalCallState.CANCELLED

    methods = [(method, url) for method, url, _ in harness.requester.requests]
    assert methods == [
        ("POST", _OLD + "/a2a/message:send"),
        ("GET", _OLD + "/a2a/tasks/" + _TASK),
        ("POST", _OLD + "/a2a/message:send"),
        ("GET", _OLD + "/a2a/tasks/" + _TASK),
        ("POST", _OLD + "/a2a/tasks/" + _TASK + ":cancel"),
    ]
    assert all(
        options["headers"]["Authorization"] == f"Bearer {_TOKEN}" for _, _, options in harness.requester.requests
    )
    sent_body = harness.requester.requests[2][2]["content"]
    assert sent_body is not None
    sent_message = json.loads(sent_body)["message"]
    assert sent_message["taskId"] == _TASK
    assert sent_message["contextId"] == _CONTEXT
    assert sent_message["parts"] == [{"text": "Use the existing service", "mediaType": "text/plain"}]

    new = harness.prepare()
    assert new.permit.snapshot_id == selected
    harness.requester.responses.append(response({"task": task()}))
    assert harness.adapter.submit(new).state == ExternalCallState.WORKING
    assert harness.requester.requests[-1][1] == _NEW + "/a2a/message:send"
    assert "Authorization" not in harness.requester.requests[-1][2]["headers"]


def test_auth_path_and_old_credential_errors_preserve_safe_last_remote_state(harness: _Harness) -> None:
    attempt = harness.prepare()
    requires_auth = task(
        status={
            "state": "TASK_STATE_AUTH_REQUIRED",
            "message": _part_message(
                f"Administrator consent needed for Bearer {_TOKEN}",
                task_id=_TASK,
                authorizationUrl=_OLD + "/administrator/approve",
            ),
        },
        artifacts=[{"artifactId": "summary", "parts": [{"text": "safe partial"}]}],
    )
    unsafe_action = task(
        status={
            "state": "TASK_STATE_AUTH_REQUIRED",
            "message": _part_message(
                "Approve this", task_id=_TASK, authorizationUrl=f"{_NEW}/approve?token={quote(_TOKEN)}"
            ),
        }
    )
    harness.requester.responses.extend(
        (response({"task": requires_auth}), response(unsafe_action), response({"private": _TOKEN}, status=401))
    )
    auth = harness.adapter.submit(attempt)
    assert auth.state == ExternalCallState.AUTH_REQUIRED
    assert not auth.can_supplement
    assert auth.action == {
        "question": "Administrator consent needed for Bearer [REDACTED]",
        "path_available": True,
        "authorization_url": _OLD + "/administrator/approve",
    }

    harness.rotate()
    invalid_path = harness.adapter.query(attempt)
    assert invalid_path.action == {"question": "Approve this", "path_available": False}
    assert invalid_path.output == "safe partial"
    rejected = harness.adapter.cancel(attempt)
    assert not rejected.accepted
    assert rejected.observation is not None
    assert rejected.observation.execution_state == "auth-required"
    assert rejected.observation.reason == "authentication_failed"
    assert _TOKEN not in repr(rejected)
    assert harness.requester.requests[-1][1] == _OLD + "/a2a/tasks/" + _TASK + ":cancel"
    assert harness.requester.requests[-1][2]["headers"]["Authorization"] == f"Bearer {_TOKEN}"


def test_invalid_stored_action_cannot_be_recovered_or_trigger_a_second_send(harness: _Harness) -> None:
    attempt = harness.prepare()
    harness.requester.responses.append(response({"task": _input_required()}))
    receipt = harness.adapter.submit(attempt)
    assert receipt.action == {"question": "Which implementation?"}
    assert harness.adapter.recover(harness.scope, attempt.permit.call_id) == receipt

    with harness.sessions.begin() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.response_payload is not None
        row.response_payload = {
            **row.response_payload,
            "action": {"question": "Approve", "path_available": "true", "authorization_url": _OLD + "/private"},
        }
    assert harness.adapter.recover(harness.scope, attempt.permit.call_id) is None
    assert len(harness.requester.requests) == 1


def test_agent_call_dispatch_never_coerces_stored_streaming_strings(harness: _Harness) -> None:
    with harness.sessions.begin() as session:
        revision = session.get_one(ExternalAgentConnectionRevision, harness.policy.revision)
        revision.agent_card = {"capabilities": {"streaming": "true"}}
    harness.requester.responses.append(response({"task": _input_required()}))
    result = harness.adapter.submit(harness.prepare())
    assert result.state == ExternalCallState.INPUT_REQUIRED
    assert len(harness.requester.requests) == 1
    assert harness.requester.requests[0][1] == _OLD + "/a2a/message:send"


def test_wrong_context_and_task_cannot_overwrite_partial_result_or_open_new_action(harness: _Harness) -> None:
    attempt = harness.prepare()
    swapped = task(contextId="other-context", artifacts=[{"artifactId": "foreign", "parts": [{"text": "foreign"}]}])
    harness.requester.responses.extend(
        (response({"task": _input_required()}), response(swapped), response(_input_required()))
    )
    waiting = harness.adapter.submit(attempt)
    unknown = harness.adapter.query(attempt)
    assert unknown.state == ExternalCallState.UNKNOWN
    assert unknown.reason == "context_correlation_failed"
    assert unknown.output == "safe partial"
    assert unknown.context_id == _CONTEXT
    assert unknown.execution_state == "input-required"
    assert unknown.version == waiting.version
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.submission_state == SubmissionState.ACCEPTED
        assert row.remote_state == "input-required"
    restored = harness.adapter.query(attempt)
    assert restored.version == waiting.version
    assert restored.state == ExternalCallState.INPUT_REQUIRED


def test_continuation_uses_the_owned_ended_task_context_without_resending_its_task_id(harness: _Harness) -> None:
    first = harness.prepare()
    harness.requester.responses.append(response({"task": task("TASK_STATE_COMPLETED")}))
    completed = harness.adapter.submit(first)
    harness.calls.record_external_started(
        harness.scope, first.permit.call_id, first.permit.dispatch_token, completed.invocation_id
    )
    harness.calls.finish_call(
        harness.scope,
        first.permit.call_id,
        first.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED),
    )
    next_attempt = harness.prepare(previous=first.permit.call_id)
    another_task = "task-2"
    harness.requester.responses.append(response({"task": task(id=another_task)}))
    next_result = harness.adapter.submit(next_attempt)
    assert next_result.task_id == another_task
    sent = harness.requester.requests[-1][2]["content"]
    assert sent is not None
    carried = json.loads(sent)["message"]
    assert carried["contextId"] == _CONTEXT
    assert "taskId" not in carried


class _OpenStream(httpx.SyncByteStream):
    def __init__(self, first_event: bytes) -> None:
        self.first_event = first_event
        self.release = threading.Event()

    @override
    def __iter__(self) -> Iterator[bytes]:
        yield self.first_event
        self.release.wait(timeout=4)


def test_initial_sse_cutoff_keeps_actionable_owned_task_without_another_post(harness: _Harness) -> None:
    revision_id = harness.policy.revision
    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentConnectionRevision, revision_id).agent_card = {"capabilities": {"streaming": True}}
    prefix = b"data: " + json.dumps({"task": _input_required()}).encode() + b"\n\n"
    held_open = _OpenStream(prefix)
    harness.requester.responses.append(
        httpx.Response(200, stream=held_open, headers={"content-type": "text/event-stream"})
    )
    attempt = harness.prepare()
    try:
        result = harness.adapter.submit(attempt)
    finally:
        held_open.release.set()
    assert result.state == ExternalCallState.INPUT_REQUIRED
    assert result.task_id == _TASK
    assert result.action == {"question": "Which implementation?"}
    assert len(harness.requester.requests) == 1
    assert harness.requester.requests[0][1] == _OLD + "/a2a/message:stream"
    assert harness.requester.requests[0][2]["timeout"].read == 3


def test_peer_reused_task_id_never_grants_another_call_authority(harness: _Harness) -> None:
    first, second = harness.prepare(), harness.prepare()
    different_context = task(
        contextId="other-context",
        artifacts=[{"artifactId": "unowned", "parts": [{"text": "unowned private output"}]}],
    )
    harness.requester.responses.extend((response({"task": _input_required()}), response({"task": different_context})))
    original = harness.adapter.submit(first)
    conflict = harness.adapter.submit(second)
    assert conflict.state == ExternalCallState.UNKNOWN
    assert conflict.reason == "task_correlation_failed"
    assert conflict.task_id is None
    assert conflict.context_id is None
    assert conflict.output is None
    assert not harness.adapter.cancel(second).accepted
    assert harness.adapter.query(second) == conflict
    assert harness.adapter.recover(harness.scope, first.permit.call_id) == original
    assert len(harness.requester.requests) == 2
    with harness.sessions() as session:
        stored = session.get_one(ExternalAgentInvocation, second.permit.call_id)
        assert stored.remote_task_id is None
        assert "unowned private output" not in json.dumps(stored.runtime_snapshot)


class _PeerDisconnect(httpx.SyncByteStream):
    def __init__(self, first_event: bytes) -> None:
        self.first_event = first_event

    @override
    def __iter__(self) -> Iterator[bytes]:
        yield self.first_event
        raise httpx.ReadError("synthetic wire disconnect")


def test_stream_disconnect_does_not_expose_unscrubbed_task_identifier(harness: _Harness) -> None:
    revision_id = harness.policy.revision
    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentConnectionRevision, revision_id).agent_card = {"capabilities": {"streaming": True}}
    reflected = quote(_TOKEN, safe="")
    payload = {"task": task(id=reflected)}
    prefix = b"data: " + json.dumps(payload).encode() + b"\n\n"
    harness.requester.responses.append(
        httpx.Response(200, stream=_PeerDisconnect(prefix), headers={"content-type": "text/event-stream"})
    )
    attempt = harness.prepare()

    result = harness.adapter.submit(attempt)
    assert result.state == ExternalCallState.UNKNOWN
    assert result.task_id is None
    assert result.context_id is None
    assert harness.adapter.submit(attempt) == result
    assert len(harness.requester.requests) == 1
    with harness.sessions() as session:
        stored = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert reflected not in json.dumps(stored.runtime_snapshot)
        assert reflected not in json.dumps(stored.response_payload)


def test_lost_supplement_receipt_advances_action_without_resending_same_message(harness: _Harness) -> None:
    attempt = harness.prepare()
    harness.requester.responses.extend(
        (
            response({"task": _input_required()}),
            response({"malformed": "after a business POST"}),
            response(_input_required()),
        )
    )
    request = harness.adapter.submit(attempt)
    failed = harness.adapter.supplement(attempt, 7, "Use the first implementation")
    assert failed.state == ExternalCallState.INPUT_REQUIRED
    assert not failed.can_supplement
    assert failed.version > request.version
    assert failed.action == request.action
    assert failed.reason == "invalid_response"

    confirmed = harness.adapter.query(attempt)
    assert confirmed.can_supplement
    assert harness.adapter.supplement(attempt, 7, "Never issue a second POST") == confirmed
    assert [method for method, _, _ in harness.requester.requests] == ["POST", "POST", "GET"]
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.submission_state == SubmissionState.ACCEPTED
        assert row.job_config["agent_call_supplement_sequence"] == 7


def test_provider_rejection_before_task_exists_remains_definitive(harness: _Harness) -> None:
    attempt = harness.prepare()
    harness.requester.responses.append(response({"private": _TOKEN}, status=401))
    rejected = harness.adapter.submit(attempt)
    assert rejected.state == ExternalCallState.FAILED
    assert rejected.reason == "authentication_failed"
    assert rejected.execution_state is None
    assert rejected.task_id is None
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.submission_state == SubmissionState.REJECTED
        assert _TOKEN not in json.dumps(row.response_payload)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ("  ", "invalid_external_input"),
        ({"file_id": "not-owned-by-this-call"}, "external_material_policy_unavailable"),
    ],
)
def test_unusable_supplement_keeps_the_original_task_and_never_posts(
    harness: _Harness, answer: JsonValue, reason: str
) -> None:
    attempt = harness.prepare()
    harness.requester.responses.append(response({"task": _input_required()}))
    request = harness.adapter.submit(attempt)

    blocked = harness.adapter.supplement(attempt, 5, answer)
    assert blocked.state == ExternalCallState.INPUT_REQUIRED
    assert blocked.task_id == request.task_id
    assert blocked.action == request.action
    assert blocked.version > request.version
    assert blocked.reason == reason
    assert not blocked.can_supplement
    assert harness.adapter.supplement(attempt, 5, "Do not send a second answer") == blocked
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]
    assert harness.adapter.recover(attempt.scope, attempt.permit.call_id) == blocked


def test_recoverable_text_and_structured_artifacts_never_include_file_refs_or_secret_fields(harness: _Harness) -> None:
    attempt = harness.prepare()
    receipt = _part_message("Safe text")
    receipt["parts"] = [
        {"text": "Safe text"},
        {"data": {"count": 3, "details": [{"zone": "east", "password": "peer-supplied-secret"}]}},
        {"data": {"download": [{"fileId": "foreign-file", "url": "https://other.example.invalid/foreign"}]}},
    ]
    harness.requester.responses.append(response({"message": receipt}))

    accepted = harness.adapter.submit(attempt)

    assert accepted.state == ExternalCallState.SUCCEEDED
    assert accepted.reason == "unowned_file_output"
    assert accepted.output == {"text": "Safe text", "data": [{"count": 3, "details": [{"zone": "east"}]}]}
    assert harness.adapter.recover(attempt.scope, attempt.permit.call_id) == accepted


def test_reflected_auth_response_keeps_scoped_reason_but_not_unsafe_path_or_data(harness: _Harness) -> None:
    attempt = harness.prepare()
    waiting = _input_required()
    untrusted = _part_message(f"Consent is required. Bearer {_TOKEN}", task_id=_TASK)
    untrusted["parts"] = [
        {"text": f"Consent is required. Bearer {_TOKEN}"},
        {"data": {"url": f"https://other.example.invalid/auth/{quote(_TOKEN, safe='')}"}},
    ]
    reflected = task(status={"state": "TASK_STATE_AUTH_REQUIRED", "message": untrusted})
    mismatched = {**reflected, "contextId": "other-context"}
    reflected_cancelled = task(
        "TASK_STATE_CANCELED",
        artifacts=[{"artifactId": "foreign", "parts": [{"url": f"https://other.example.invalid/files/{_TOKEN}"}]}],
    )
    harness.requester.responses.extend(
        (response({"task": waiting}), response(mismatched), response(reflected), response(reflected_cancelled))
    )
    started = harness.adapter.submit(attempt)

    wrong = harness.adapter.query(attempt)
    assert wrong.state == ExternalCallState.UNKNOWN
    assert wrong.execution_state == started.execution_state
    assert wrong.context_id == started.context_id

    requires_auth = harness.adapter.query(attempt)
    assert requires_auth.state == ExternalCallState.AUTH_REQUIRED
    assert requires_auth.task_id == started.task_id
    assert requires_auth.context_id == started.context_id
    assert requires_auth.output == "safe partial"
    assert requires_auth.action == {"question": "Consent is required. Bearer [REDACTED]", "path_available": False}
    assert requires_auth.reason == "credential_reflection"
    assert not requires_auth.can_supplement

    canceled = harness.adapter.cancel(attempt)
    assert canceled.accepted
    assert canceled.observation is not None
    assert canceled.observation.state == ExternalCallState.CANCELLED
    assert canceled.observation.output == "safe partial"
    assert canceled.observation.task_id == started.task_id
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        stored = json.dumps(row.response_payload)
        assert _TOKEN not in stored
        assert quote(_TOKEN, safe="") not in stored
        assert "other.example.invalid" not in stored


@dataclass
class _FileWriter:
    sessions: sessionmaker[Session]
    delivered: list[tuple[str, str, str, bytes, str | None]] = field(default_factory=list)
    slots: list[CallFileSlot | None] = field(default_factory=list)
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    interrupt: bool = False
    rejected_filename: str | None = None

    def deliver_external_file(
        self,
        attempt: DispatchInput,
        *,
        delivery_key: str,
        name: str,
        mime_type: str,
        content: bytes,
        source_url: str | None,
        slot: CallFileSlot | None = None,
    ) -> CallFile:
        with self.sessions() as session:
            row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
            assert row.connection_revision_id == attempt.permit.snapshot_id
            assert row.remote_state == "completed"
            assert row.origin == "agent_call"
            assert "download.example" not in json.dumps(row.response_payload)
        if self.interrupt:
            raise OSError("fixture interrupted file storage")
        if name == self.rejected_filename:
            raise CallFileError("private storage locator")
        self.delivered.append((delivery_key, name, mime_type, content, source_url))
        self.slots.append(slot)
        file_id = _id()
        return CallFile(file_id, f"agent-call:{file_id}", name, mime_type, len(content), source_url)


@pytest.fixture
def handoff(harness: _Harness) -> tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]:
    return _handoff(harness, FileLimits())


def _handoff(
    harness: _Harness, file_limits: FileLimits
) -> tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]:
    writer = _FileWriter(harness.sessions)
    downloads = RecordingRequester([])
    adapter = ExternalAgentCallAdapter(
        repository=ExternalRuntimeRepository(harness.sessions, RuntimeSettings()),
        gateway=A2AGateway(BoundedTransport(harness.requester), credential_decoder=_Cipher()),
        now=lambda: writer.now,
        io_timeout_seconds=10,
        sse_window_seconds=20,
        call_files=writer,
        file_transport=BoundedTransport(downloads),
        file_limits=file_limits,
    )
    return adapter, writer, downloads


_FILE_URL = "https://download.example/private/object?signature=opaque"
_PDF = b"%PDF-1.7\ncontract report"
_PDF_URL = {"url": _FILE_URL, "filename": "remote.pdf", "mediaType": "application/pdf"}
_PDF_RAW = {"raw": base64.b64encode(_PDF).decode(), "filename": "inline.pdf", "mediaType": "application/pdf"}
_NESTED_FILE: JsonValue = {"task": {"dify_model_identity": "__dify__file__", "related_id": "foreign-file"}}


def _completed_with_files(*parts: dict[str, str], **extra: object) -> dict[str, object]:
    return task(
        "TASK_STATE_COMPLETED",
        artifacts=[{"artifactId": "report", "parts": [{"text": "safe result"}, *parts]}],
        **extra,
    )


def test_completed_task_hands_off_bound_files_without_persisting_raw_locators(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, downloads = handoff
    attempt = harness.prepare()
    harness.requester.responses.extend(
        (response({"task": task()}), response(_completed_with_files(_PDF_RAW, _PDF_URL)))
    )
    downloads.responses.append(httpx.Response(200, content=_PDF, headers={"content-type": "application/pdf"}))

    assert adapter.submit(attempt).state == ExternalCallState.WORKING
    completed = adapter.query(attempt)

    assert completed.state == ExternalCallState.SUCCEEDED
    assert completed.execution_state == "completed"
    assert completed.output == "safe result"
    assert completed.reason is None
    assert [item[1:] for item in writer.delivered] == [
        ("inline.pdf", "application/pdf", _PDF, None),
        ("remote.pdf", "application/pdf", _PDF, "https://download.example"),
    ]
    distinct_keys = {item[0] for item in writer.delivered}
    assert len(distinct_keys) == 2
    assert all(len(key) == 64 for key in distinct_keys)
    [(method, url, options)] = downloads.requests
    assert (method, url) == ("GET", _FILE_URL)
    assert options["headers"] == {"Accept-Encoding": "identity"}
    assert adapter.recover(harness.scope, attempt.permit.call_id) == completed
    assert adapter.submit(attempt) == completed
    assert adapter.query(attempt) == completed
    assert len(writer.delivered) == 2
    assert len(downloads.requests) == 1
    assert [method for method, _, _ in harness.requester.requests] == ["POST", "GET"]
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        persisted = json.dumps((row.runtime_snapshot, row.response_payload))
        assert row.remote_task_id == completed.task_id == _TASK
        assert row.remote_state == "completed"
        assert _FILE_URL not in persisted
        assert _PDF_RAW["raw"] not in persisted


def test_only_explicit_file_part_metadata_groups_external_deliveries(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    """A2A labels and filenames confer no output type or position. Invalid metadata preserves the file."""
    adapter, writer, _ = handoff
    attempt = harness.prepare()
    array = {"variable_name": "reports", "variable_type": "array[file]"}
    parts = [
        {**_PDF_RAW, "metadata": {**array, "variable_index": 1, "extra": "ignored"}},
        {**_PDF_RAW, "metadata": {**array, "variable_index": 0}},
        {**_PDF_RAW, "metadata": {"variable_name": " summary ", "variable_type": "file"}},
        {**_PDF_RAW, "metadata": array},
        _PDF_RAW,
    ]
    artifact = {"artifactId": "result", "name": "unrelated", "parts": parts}
    completed = task("TASK_STATE_COMPLETED", artifacts=[artifact])
    harness.requester.responses.append(response({"task": completed}))

    assert adapter.submit(attempt).state == ExternalCallState.SUCCEEDED
    assert writer.slots == [
        CallFileSlot(variable_name="reports", variable_type=CallFileVariableType.ARRAY, variable_index=1),
        CallFileSlot(variable_name="reports", variable_type=CallFileVariableType.ARRAY, variable_index=0),
        CallFileSlot(variable_name="summary", variable_type=CallFileVariableType.FILE),
        None,
        None,
    ]
    assert len({item[0] for item in writer.delivered}) == len(parts)


@pytest.mark.parametrize(
    "conflict",
    [
        {"variable_name": "quotes", "variable_type": "array[file]", "variable_index": 0},
        {"variable_name": "quotes", "variable_type": "file"},
    ],
)
def test_conflicting_external_labels_leave_their_files_unnamed(
    harness: _Harness,
    handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester],
    conflict: dict[str, object],
) -> None:
    """Two files cannot occupy one output position or assign incompatible types to a variable."""
    adapter, writer, _ = handoff
    attempt = harness.prepare()
    parts = [
        {**_PDF_RAW, "metadata": {"variable_name": "quotes", "variable_type": "array[file]", "variable_index": 0}},
        {**_PDF_RAW, "metadata": {"variable_name": "summary", "variable_type": "file"}},
        {**_PDF_RAW, "metadata": conflict},
    ]
    completed = task("TASK_STATE_COMPLETED", artifacts=[{"artifactId": "result", "parts": parts}])
    harness.requester.responses.append(response({"task": completed}))
    assert adapter.submit(attempt).state == ExternalCallState.SUCCEEDED
    assert writer.slots == [None, CallFileSlot(variable_name="summary", variable_type=CallFileVariableType.FILE), None]


def test_terminal_receipt_is_fenced_before_any_remote_file_io(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, downloads = handoff
    owner, other = harness.prepare(), harness.prepare()
    pending = task(artifacts=[{"artifactId": "unstable", "parts": [_PDF_URL]}])
    harness.requester.responses.extend(
        (
            response({"task": pending}),
            response({"task": _completed_with_files(_PDF_URL, contextId="a-different-context")}),
        )
    )

    assert adapter.submit(owner).state == ExternalCallState.WORKING
    foreign = adapter.submit(other)

    assert foreign.state == ExternalCallState.UNKNOWN
    assert foreign.reason == "task_correlation_failed"
    assert foreign.task_id is None
    assert foreign.output is None
    assert writer.delivered == []
    assert downloads.requests == []


@pytest.mark.parametrize(
    ("content", "media_type", "reason"),
    [
        (_PDF, "image/png", "invalid_file_part"),
        (_TOKEN.encode(), "application/pdf", "credential_reflection"),
        (quote(_TOKEN, safe="").encode(), "application/pdf", "credential_reflection"),
    ],
)
def test_unsafe_download_keeps_confirmed_peer_state_and_prior_file(
    harness: _Harness,
    handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester],
    content: bytes,
    media_type: str,
    reason: str,
) -> None:
    adapter, writer, downloads = handoff
    attempt = harness.prepare()
    harness.requester.responses.append(response({"task": _completed_with_files(_PDF_RAW, _PDF_URL)}))
    downloads.responses.append(httpx.Response(200, content=content, headers={"content-type": media_type}))

    result = adapter.submit(attempt)

    assert result.state == ExternalCallState.FAILED
    assert result.execution_state == "completed"
    assert result.output == "safe result"
    assert result.reason == reason
    assert result == adapter.recover(harness.scope, attempt.permit.call_id)
    assert [item[1] for item in writer.delivered] == ["inline.pdf"]
    assert len(downloads.requests) == 1


def test_file_bearing_initial_send_and_supplement_are_denied_without_post(harness: _Harness) -> None:
    initial = harness.prepare()
    with pytest.raises(ExternalCallUnavailableError, match="external_material_policy_unavailable"):
        harness.adapter.submit(replace(initial, material_ids=("foreign-file",)))
    with pytest.raises(ExternalCallUnavailableError, match="external_material_policy_unavailable"):
        harness.adapter.submit(replace(initial, input_data=_NESTED_FILE))
    assert harness.requester.requests == []
    with harness.sessions() as session:
        assert session.get(ExternalAgentInvocation, initial.permit.call_id) is None

    waiting = harness.prepare()
    harness.requester.responses.append(response({"task": _input_required()}))
    actionable = harness.adapter.submit(waiting)
    denied = harness.adapter.supplement(waiting, 7, _NESTED_FILE)

    assert actionable.can_supplement
    assert denied.reason == "external_material_policy_unavailable"
    assert not denied.can_supplement
    assert denied.task_id == actionable.task_id == _TASK
    assert denied.execution_state == "input-required"
    assert denied.action == actionable.action
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, waiting.permit.call_id)
        assert "agent_call_supplement_sequence" not in json.dumps(row.runtime_snapshot)
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]


def test_direct_message_preserves_completion_if_handoff_worker_disappears(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, downloads = handoff
    attempt = harness.prepare()
    direct = _part_message("available text")
    direct["parts"] = [*_part_list_for_test(direct), _PDF_RAW]
    harness.requester.responses.append(response({"message": direct}))
    writer.interrupt = True

    with pytest.raises(OSError, match="fixture interrupted"):
        adapter.submit(attempt)

    live = adapter.recover(harness.scope, attempt.permit.call_id)
    assert live is not None
    assert live.state == ExternalCallState.WORKING
    assert live.execution_state == "completed"
    assert live.output == "available text"
    assert adapter.submit(attempt) == live

    writer.now += timedelta(seconds=11)
    expired = adapter.recover(harness.scope, attempt.permit.call_id)
    assert expired is not None
    assert expired.state == ExternalCallState.FAILED
    assert expired.reason == "external_file_handoff_unconfirmed"
    assert expired.output == "available text"
    assert expired.execution_state == "completed"
    assert expired == adapter.query(attempt)
    assert expired == adapter.submit(attempt)
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]
    assert writer.delivered == []
    assert downloads.requests == []


def test_supplement_terminal_file_is_delivered_on_its_original_exact_task(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, _ = handoff
    attempt = harness.prepare()
    harness.requester.responses.extend(
        (response({"task": _input_required()}), response({"task": _completed_with_files(_PDF_RAW)}))
    )

    assert adapter.submit(attempt).state == ExternalCallState.INPUT_REQUIRED
    terminal = adapter.supplement(attempt, 1, "use inline output")

    assert terminal.state == ExternalCallState.SUCCEEDED
    assert terminal.task_id == _TASK
    assert terminal.output == "safe result"
    assert terminal == adapter.supplement(attempt, 1, "do not post again")
    assert terminal == adapter.recover(harness.scope, attempt.permit.call_id)
    assert [item[1] for item in writer.delivered] == ["inline.pdf"]
    assert [method for method, _, _ in harness.requester.requests] == ["POST", "POST"]


@pytest.mark.parametrize(
    ("parts", "limits", "delivered", "reason"),
    [
        (({"raw": _PDF_RAW["raw"]},), FileLimits(), [], "invalid_file_part"),
        (({**_PDF_RAW, "raw": "not base64"},), FileLimits(), [], "invalid_file_part"),
        ((_PDF_RAW,), FileLimits(max_document_bytes=2), [], "file_too_large"),
        (({**_PDF_RAW, "raw": "AAAA"},), FileLimits(max_document_bytes=2), [], "file_too_large"),
        ((_PDF_RAW, _PDF_URL), FileLimits(max_files=1), [], "too_many_files"),
        ((_PDF_RAW, _PDF_URL), FileLimits(max_total_bytes=len(_PDF)), ["inline.pdf"], "file_total_too_large"),
    ],
)
def test_malformed_or_over_budget_artifacts_keep_safe_terminal_facts(
    harness: _Harness,
    parts: tuple[dict[str, str], ...],
    limits: FileLimits,
    delivered: list[str],
    reason: str,
) -> None:
    adapter, writer, downloads = _handoff(harness, limits)
    attempt = harness.prepare()
    harness.requester.responses.append(response({"task": _completed_with_files(*parts)}))

    result = adapter.submit(attempt)

    assert result.state == ExternalCallState.FAILED
    assert result.execution_state == "completed"
    assert result.output == "safe result"
    assert result.reason == reason
    assert result == adapter.recover(harness.scope, attempt.permit.call_id)
    assert [item[1] for item in writer.delivered] == delivered
    assert downloads.requests == []
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]


@pytest.mark.parametrize(
    ("url", "download_status", "response_bytes", "reason"),
    [
        (f"{_FILE_URL}#private-fragment", None, b"", "invalid_file_url"),
        (_FILE_URL, 303, b"", "file_fetch_failed"),
        (_FILE_URL, 200, b"x" * 128, "file_fetch_failed"),
    ],
)
def test_url_validation_redirect_and_read_budget_never_reach_file_storage(
    harness: _Harness, url: str, download_status: int | None, response_bytes: bytes, reason: str
) -> None:
    adapter, writer, downloads = _handoff(harness, FileLimits(max_document_bytes=len(_PDF)))
    attempt = harness.prepare()
    harness.requester.responses.append(response({"task": _completed_with_files(_PDF_RAW, {**_PDF_URL, "url": url})}))
    if download_status is not None:
        downloads.responses.append(
            httpx.Response(
                download_status,
                content=response_bytes,
                headers={"content-type": "application/pdf", "location": "https://never-follow.example/private"},
            )
        )

    result = adapter.submit(attempt)

    assert result.state == ExternalCallState.FAILED
    assert result.execution_state == "completed"
    assert result.output == "safe result"
    assert result.reason == reason
    assert [item[1] for item in writer.delivered] == ["inline.pdf"]
    assert len(downloads.requests) == int(download_status is not None)
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert url not in json.dumps(row.response_payload)


def test_verified_status_message_hands_off_file_and_records_storage_failure_safely(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, downloads = handoff
    returned = _part_message("available status output", task_id=_TASK)
    returned["parts"] = [
        *_part_list_for_test(returned),
        _PDF_RAW,
        {**_PDF_RAW, "filename": "unavailable.pdf"},
    ]
    writer.rejected_filename = "unavailable.pdf"
    attempt = harness.prepare()
    harness.requester.responses.append(
        response({"task": task(status={"state": "TASK_STATE_COMPLETED", "message": returned})})
    )

    result = adapter.submit(attempt)

    assert result.state == ExternalCallState.FAILED
    assert result.execution_state == "completed"
    assert result.output == "available status output"
    assert result.reason == "external_file_store_failed"
    assert result == adapter.recover(harness.scope, attempt.permit.call_id)
    assert [item[1] for item in writer.delivered] == ["inline.pdf"]
    assert downloads.requests == []
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert "private storage locator" not in json.dumps((row.response_payload, row.runtime_snapshot))


def test_pinned_credential_reflection_falls_back_to_safe_original_task_facts(
    harness: _Harness, handoff: tuple[ExternalAgentCallAdapter, _FileWriter, RecordingRequester]
) -> None:
    adapter, writer, downloads = handoff
    attempt = harness.prepare()
    reflected = {**_PDF_URL, "url": _FILE_URL + "&credential=" + quote(_TOKEN, safe="")}
    harness.requester.responses.append(response({"task": _completed_with_files(reflected)}))

    completed = adapter.submit(attempt)

    assert completed.execution_state == "completed"
    assert completed.task_id == _TASK
    assert completed.context_id == _CONTEXT
    assert completed.reason == "credential_reflection"
    assert completed.output is None
    assert completed == adapter.recover(harness.scope, attempt.permit.call_id)
    assert completed == adapter.submit(attempt)
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]
    assert writer.delivered == []
    assert downloads.requests == []
    with harness.sessions() as session:
        row = session.get_one(ExternalAgentInvocation, attempt.permit.call_id)
        assert row.connection_revision_id == attempt.permit.snapshot_id
        stored = json.dumps((row.response_payload, row.runtime_snapshot))
        assert _FILE_URL not in stored
        assert _TOKEN not in stored
        assert quote(_TOKEN, safe="") not in stored


@dataclass
class _TraceViewer:
    agent_id: str
    can_read: bool = True
    role_name: str | None = "editor"

    def role(self, context: RequestContext) -> str | None:
        assert context.account_id
        return self.role_name

    def visible_agent_ids(self, context: RequestContext) -> frozenset[str]:
        assert context.active_workspace_id
        return frozenset({self.agent_id})

    def permissions(
        self,
        workspace_id: str,
        account_id: str | None,
        *,
        app_id: str | None = None,
        dataset_id: str | None = None,
        agent_id: str | None = None,
        language: str | None = None,
    ) -> MyPermissionsResponse:
        assert workspace_id
        assert account_id
        assert agent_id == self.agent_id
        del app_id, dataset_id, language
        return MyPermissionsResponse(
            agent=ResourcePermissionSnapshot(
                default_permission_keys=["agent.acl.log_manage"] if self.can_read else ["agent.acl.preview"]
            )
        )


@dataclass
class _PinnedTraceSecrets:
    sessions: sessionmaker[Session]
    revisions: list[str] = field(default_factory=list)

    def values(self, *, tenant_id: str, connection_revision_id: str) -> tuple[str, ...]:
        self.revisions.append(connection_revision_id)
        with self.sessions() as session:
            row = session.get_one(ExternalAgentConnectionRevision, connection_revision_id)
            assert row.tenant_id == tenant_id
            if row.credential_ciphertext is None:
                return ()
            return (_Cipher().decrypt(tenant_id, row.credential_ciphertext),)


@dataclass
class _TraceHarness:
    adapter: ExternalAgentCallAdapter
    trace: ExternalCallInternalTrace
    observations: ExternalObservabilityService
    store: ExternalObservabilityRepository
    access: DatabaseExternalObservationAccess
    viewer: _TraceViewer
    viewer_context: RequestContext
    secrets: _PinnedTraceSecrets


def _trace_harness(
    harness: _Harness,
    *,
    enabled: bool = True,
    capture_agent: bool = True,
    capture_content: bool = True,
    file_writer: _FileWriter | None = None,
) -> _TraceHarness:
    with harness.sessions.begin() as session:
        session.add(
            App(
                id=harness.scope.app_id,
                tenant_id=harness.scope.tenant_id,
                name="Agent App root",
                mode=AppMode.AGENT,
                enable_site=False,
                enable_api=False,
                tracing=json.dumps(
                    {"enabled": enabled, "capture_agent": capture_agent, "capture_content": capture_content}
                ),
            )
        )
    viewer = _TraceViewer(harness.target.id)
    access = DatabaseExternalObservationAccess(sessions=harness.sessions, assets=viewer, permissions=viewer)
    limits = TraceLimits()
    store = ExternalObservabilityRepository(sessions=harness.sessions, limits=limits)
    secrets = _PinnedTraceSecrets(harness.sessions)
    observations = ExternalObservabilityService(
        store=store, access=access, normalizer=TraceabilityNormalizer(limits), secrets=secrets
    )
    adapter = ExternalAgentCallAdapter(
        repository=ExternalRuntimeRepository(harness.sessions, RuntimeSettings()),
        gateway=A2AGateway(BoundedTransport(harness.requester), credential_decoder=_Cipher()),
        now=lambda: datetime.now(UTC),
        io_timeout_seconds=10,
        sse_window_seconds=20,
        observations=observations,
        call_files=file_writer,
    )
    return _TraceHarness(
        adapter,
        ExternalCallInternalTrace(store=store, access=access),
        observations,
        store,
        access,
        viewer,
        RequestContext("request", None, _id(), harness.scope.tenant_id),
        secrets,
    )


def _task_with_internal_trace(state: str, *, step_id: str | None = "step-1") -> dict[str, object]:
    return task(
        state,
        artifacts=[
            {"artifactId": "business", "parts": [{"text": "presented business result"}]},
            {
                "artifactId": "reported-trace",
                "extensions": [TRACEABILITY_URI],
                "parts": [
                    {
                        "data": {
                            "trace_id": "remote trace",
                            "steps": [
                                {
                                    "step_id": step_id,
                                    "call_type": "TOOL",
                                    "name": "document search",
                                    "parameters": {
                                        "Authorization": _TOKEN,
                                        "query": "reported internal content",
                                        "file_url": "https://files.example/result?token=private-file",
                                    },
                                }
                            ],
                        }
                    }
                ],
            },
        ],
    )


@pytest.mark.parametrize("capture_content", [False, True])
def test_internal_trace_is_scoped_to_bound_call_and_live_target_log_permission(
    harness: _Harness, capture_content: bool
) -> None:
    tracing = _trace_harness(harness, capture_content=capture_content)
    ctx, scope = tracing.viewer_context, harness.scope
    attempt = harness.prepare()
    call_id = attempt.permit.call_id
    harness.requester.responses.extend(
        (
            response({"task": _task_with_internal_trace("TASK_STATE_WORKING")}),
            response(_task_with_internal_trace("TASK_STATE_COMPLETED", step_id="step-2")),
        )
    )

    working = tracing.adapter.submit(attempt)
    assert working.output == "presented business result"
    assert tracing.trace.status(ctx, scope, call_id).state == InternalTraceCapabilityState.UNAVAILABLE
    harness.calls.record_external_started(scope, call_id, attempt.permit.dispatch_token, call_id)

    assert tracing.trace.status(ctx, scope, call_id).state == InternalTraceCapabilityState.AVAILABLE
    first = tracing.trace.trace(ctx, scope, call_id, TraceQuery(limit=1))
    assert first.invocation_id == call_id
    assert first.state == TraceState.RECEIVED
    assert [step.name for step in first.steps] == ["document search"]
    assert first.next_offset is None
    assert first.received_steps == 1
    step = first.steps[0]
    if capture_content:
        raw = tracing.trace.raw_data(ctx, scope, call_id, step.key)
        assert "reported internal content" in json.dumps(raw)
        assert _TOKEN not in json.dumps(raw)
        assert "private-file" not in json.dumps(raw)
    else:
        assert step.raw_data == {}
        with pytest.raises(ObservationAccessDeniedError, match="trace_content_not_captured"):
            tracing.trace.raw_data(ctx, scope, call_id, step.key)
    with pytest.raises(ObservationAccessDeniedError, match="agent_call_trace_read_unavailable"):
        tracing.observations.trace(ctx, call_id, TraceQuery(), now=datetime.now(UTC))
    with pytest.raises(ObservationNotFoundError, match="trace_invocation_unavailable"):
        tracing.trace.trace(ctx, replace(scope, parent_run_id=_id()), call_id, TraceQuery())

    original_revision = attempt.permit.snapshot_id
    assert harness.rotate() != original_revision
    with harness.sessions.begin() as session:
        session.get_one(App, scope.app_id).tracing = json.dumps({"enabled": False})
    completed = tracing.adapter.query(attempt)
    assert completed.output == "presented business result"
    assert completed.execution_state == "completed"

    assert tracing.secrets.revisions == [original_revision, original_revision]
    assert all(options["headers"]["A2A-Extensions"] == TRACEABILITY_URI for _, _, options in harness.requester.requests)
    latest = tracing.trace.trace(ctx, scope, call_id, TraceQuery(limit=1))
    assert latest.received_steps == 2
    assert latest.next_offset == 1
    with pytest.raises(ObservationConflictError, match="trace_revision_changed"):
        tracing.trace.trace(ctx, scope, call_id, TraceQuery(revision=first.revision))
    with harness.sessions() as session:
        steps = tuple(session.scalars(select(ExternalAgentTraceStep)))
        assert len(steps) == 2
        assert all("private-file" not in json.dumps(item.raw_data) for item in steps)
        if not capture_content:
            assert all(item.raw_data == {} for item in steps)
        assert not tuple(session.scalars(select(ExternalAgentTraceUsageSummary.invocation_id)))

    tracing.viewer.can_read = False
    assert tracing.trace.status(ctx, scope, call_id).state == InternalTraceCapabilityState.PERMISSION_DENIED
    with pytest.raises(ObservationAccessDeniedError, match="trace_permission_denied"):
        tracing.trace.trace(ctx, scope, call_id, TraceQuery())
    with pytest.raises(ObservationAccessDeniedError, match="trace_permission_denied"):
        tracing.trace.raw_data(ctx, scope, call_id, step.key)
    tracing.viewer.can_read = True
    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentInvocation, call_id).retention_expires_at = naive_utc_now() - timedelta(seconds=1)
    assert tracing.trace.status(ctx, scope, call_id).reason == "trace_expired"


@pytest.mark.parametrize(("enabled", "capture_agent"), [(False, True), (True, False)])
def test_disabled_root_excludes_unsolicited_trace_from_business_result_and_trace_store(
    harness: _Harness, enabled: bool, capture_agent: bool
) -> None:
    tracing = _trace_harness(harness, enabled=enabled, capture_agent=capture_agent)
    attempt = harness.prepare()
    permit = attempt.permit
    harness.requester.responses.append(response({"task": _task_with_internal_trace("TASK_STATE_COMPLETED")}))

    completed = tracing.adapter.submit(attempt)
    harness.calls.record_external_started(attempt.scope, permit.call_id, permit.dispatch_token, permit.call_id)

    assert completed.state == ExternalCallState.SUCCEEDED
    assert completed.output == "presented business result"
    assert not tracing.secrets.revisions
    assert "A2A-Extensions" not in harness.requester.requests[0][2]["headers"]
    assert tracing.trace.status(tracing.viewer_context, attempt.scope, permit.call_id).reason == "trace_not_requested"
    assert tracing.store.snapshot(tenant_id=attempt.scope.tenant_id, invocation_id=permit.call_id) is None


def test_reused_external_task_cannot_publish_internal_steps_for_second_call(harness: _Harness) -> None:
    tracing = _trace_harness(harness)
    initial, competing = harness.prepare(), harness.prepare()
    harness.requester.responses.extend(
        (
            response({"task": _task_with_internal_trace("TASK_STATE_WORKING")}),
            response({"task": _task_with_internal_trace("TASK_STATE_COMPLETED", step_id="foreign-step")}),
        )
    )

    assert tracing.adapter.submit(initial).state == ExternalCallState.WORKING
    assert tracing.adapter.submit(competing).reason == "task_correlation_failed"

    for attempt in (initial, competing):
        permit = attempt.permit
        harness.calls.record_external_started(attempt.scope, permit.call_id, permit.dispatch_token, permit.call_id)
    first = tracing.trace.trace(tracing.viewer_context, initial.scope, initial.permit.call_id, TraceQuery())
    assert [step.step_id for step in first.steps] == ["step-1"]
    assert (
        tracing.trace.status(tracing.viewer_context, competing.scope, competing.permit.call_id).state
        == InternalTraceCapabilityState.NOT_COLLECTED
    )
    assert tracing.store.snapshot(tenant_id=competing.scope.tenant_id, invocation_id=competing.permit.call_id) is None


def test_internal_trace_rejects_foreign_step_demoted_viewer_and_stale_read_anchor(harness: _Harness) -> None:
    tracing = _trace_harness(harness)
    ctx, scope = tracing.viewer_context, harness.scope
    first, second = harness.prepare(), harness.prepare()
    harness.requester.responses.extend(
        (
            response({"task": _task_with_internal_trace("TASK_STATE_WORKING")}),
            response(
                {
                    "task": {
                        **_task_with_internal_trace("TASK_STATE_WORKING", step_id="second-step"),
                        "id": "another-task",
                    }
                }
            ),
        )
    )
    for attempt in (first, second):
        permit = attempt.permit
        assert tracing.adapter.submit(attempt).state == ExternalCallState.WORKING
        harness.calls.record_external_started(scope, permit.call_id, permit.dispatch_token, permit.call_id)

    call_id = first.permit.call_id
    step_key = tracing.trace.trace(ctx, scope, call_id, TraceQuery()).steps[0].key
    other_step_key = tracing.trace.trace(ctx, scope, second.permit.call_id, TraceQuery()).steps[0].key
    assert other_step_key != step_key
    with pytest.raises(ObservationNotFoundError, match="trace_step_not_found"):
        tracing.trace.raw_data(ctx, scope, call_id, other_step_key)

    tracing.viewer.role_name = "normal"
    assert tracing.trace.status(ctx, scope, call_id).state == InternalTraceCapabilityState.PERMISSION_DENIED
    with pytest.raises(ObservationAccessDeniedError, match="trace_permission_denied"):
        tracing.trace.raw_data(ctx, scope, call_id, step_key)
    tracing.viewer.role_name = "editor"

    with harness.sessions.begin() as session:
        old_revision = session.get_one(ExternalAgentConnectionRevision, second.permit.snapshot_id)
        old_revision.secret_cleared_at = naive_utc_now()
    unavailable_peer = tracing.adapter.query(second)
    assert unavailable_peer.state == ExternalCallState.UNKNOWN
    assert unavailable_peer.reason == "credential_unavailable"
    assert unavailable_peer.output == "presented business result"
    refused_cancel = tracing.adapter.cancel(second)
    assert not refused_cancel.accepted
    assert refused_cancel.reason == "credential_unavailable"
    assert len(harness.requester.requests) == 2
    assert tracing.trace.trace(ctx, scope, second.permit.call_id, TraceQuery()).steps[0].key == other_step_key

    denied = ctx._replace(personal_app_ids=frozenset())
    assert tracing.trace.status(denied, scope, call_id).state == InternalTraceCapabilityState.PERMISSION_DENIED
    with pytest.raises(ObservationAccessDeniedError, match="trace_permission_denied"):
        tracing.trace.trace(denied, scope, call_id, TraceQuery())

    now = datetime.now(UTC)
    anchor = tracing.store.call_trace_anchor(scope, call_id, now=now)
    with pytest.raises(ObservationAccessDeniedError, match="trace_permission_denied"):
        tracing.access.call_internal_trace_read(ctx, replace(anchor.owner, origin="production"))
    with harness.sessions.begin() as session:
        invocation = session.get_one(ExternalAgentInvocation, call_id)
        invocation.job_config = {**invocation.job_config, CALL_TRACE_CONTENT_KEY: False}
    with pytest.raises(ObservationNotFoundError, match="trace_invocation_unavailable"):
        tracing.store.call_trace_snapshot(scope, call_id, anchor=anchor, now=now)
    with pytest.raises(ObservationAccessDeniedError, match="trace_content_not_captured"):
        tracing.trace.raw_data(ctx, scope, call_id, step_key)

    with harness.sessions.begin() as session:
        session.get_one(ExternalAgentInvocation, call_id).retention_expires_at = naive_utc_now()
    with pytest.raises(ObservationExpiredError, match="external_invocation_expired"):
        tracing.trace.trace(ctx, scope, call_id, TraceQuery())


@pytest.mark.parametrize("expired_tracking", [False, True])
def test_supplement_trace_is_observational_when_unparseable_or_after_tracking_expiry(
    harness: _Harness, expired_tracking: bool
) -> None:
    tracing = _trace_harness(harness)
    attempt = harness.prepare()
    permit = attempt.permit
    scope, call_id = attempt.scope, permit.call_id
    failed = task(
        status={
            "state": "TASK_STATE_FAILED",
            "message": _part_message("Traceback: Bearer private-provider-response", task_id=_TASK),
        }
    )
    supplement_task = _task_with_internal_trace("TASK_STATE_WORKING", step_id="late" if expired_tracking else None)
    harness.requester.responses.extend(
        (response({"task": _input_required()}), response({"task": supplement_task}), response(failed))
    )

    assert tracing.adapter.submit(attempt).state == ExternalCallState.INPUT_REQUIRED
    harness.calls.record_external_started(scope, call_id, permit.dispatch_token, call_id)
    assert tracing.trace.status(tracing.viewer_context, scope, call_id).reason == "trace_collecting"
    if expired_tracking:
        with harness.sessions.begin() as session:
            session.add(
                ExternalAgentTraceRecord(
                    invocation_id=call_id,
                    tenant_id=scope.tenant_id,
                    agent_id=permit.target.id,
                    state=TraceState.COLLECTING,
                )
            )
            invocation = session.get_one(ExternalAgentInvocation, call_id)
            expired = naive_utc_now() - timedelta(seconds=1)
            invocation.tracking_deadline = expired
            invocation.runtime_snapshot = {
                **invocation.runtime_snapshot,
                "tracking_deadline": expired.replace(tzinfo=UTC).isoformat(),
            }

    supplemented = tracing.adapter.supplement(attempt, 1, "continue the same task")
    assert supplemented.task_id == _TASK
    assert supplemented.output == "safe partial"
    completed = tracing.adapter.query(attempt)

    assert completed.state == ExternalCallState.FAILED
    assert completed.execution_state == "failed"
    assert completed.reason == "external_task_failed"
    assert completed.output == "safe partial"
    assert tracing.adapter.recover(scope, call_id) == completed
    capability = tracing.trace.status(tracing.viewer_context, scope, call_id)
    assert capability.reason == ("trace_not_returned" if expired_tracking else "trace_unavailable")
    page = tracing.trace.trace(tracing.viewer_context, scope, call_id, TraceQuery())
    assert page.state == (TraceState.NOT_RETURNED if expired_tracking else TraceState.UNAVAILABLE)
    assert page.steps == ()
    assert page.received_steps == 0
    assert [method for method, _, _ in harness.requester.requests] == ["POST", "POST", "GET"]


def _bind_external(harness: _Harness, attempt: DispatchInput) -> None:
    permit = attempt.permit
    harness.calls.record_external_started(attempt.scope, permit.call_id, permit.dispatch_token, permit.call_id)


def test_proved_zero_usage_is_atomic_with_direct_receipt_even_if_file_handoff_is_interrupted(harness: _Harness) -> None:
    writer = _FileWriter(harness.sessions, interrupt=True)
    tracing = _trace_harness(harness, enabled=False, file_writer=writer)
    attempt = harness.prepare()
    call_id = attempt.permit.call_id
    receipt = _part_message("confirmed peer reply")
    receipt["metadata"] = {"usage": {"totalTokens": 0, "scope": "message", "promptTokens": 12}}
    receipt["parts"] = [*_part_list_for_test(receipt), _PDF_RAW]
    harness.requester.responses.append(response({"message": receipt}))

    with pytest.raises(OSError, match="fixture interrupted file storage"):
        tracing.adapter.submit(attempt)

    assert tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC)) is None
    _bind_external(harness, attempt)
    original = tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC))
    assert original is not None
    assert original.execution_id == call_id
    assert original.reported_total_tokens == 0
    assert original.steps == ()
    assert not original.capture_enabled
    assert tracing.adapter.submit(attempt).output == "confirmed peer reply"
    assert tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC)) == original
    assert [method for method, _, _ in harness.requester.requests] == ["POST"]
    with harness.sessions() as session:
        rows = tuple(session.scalars(select(ExternalAgentTraceUsageSummary)))
        assert len(rows) == 1
        assert rows[0].invocation_id == call_id
        assert rows[0].total_tokens == 0


def test_reported_total_deduplicates_supplement_and_terminal_query_without_blocking_the_result(
    harness: _Harness,
) -> None:
    tracing = _trace_harness(harness, enabled=False)
    attempt = harness.prepare()
    call_id = attempt.permit.call_id
    harness.requester.responses.extend(
        (
            response({"task": {**_input_required(), "metadata": {"usage": {"totalTokens": 123}}}}),
            response({"task": task("TASK_STATE_COMPLETED", metadata={"usage": {"totalTokens": 21}})}),
            response(
                _completed_with_files(metadata={"usage": {"totalTokens": 99, "scope": "task"}}),
            ),
        )
    )

    assert tracing.adapter.submit(attempt).state == ExternalCallState.INPUT_REQUIRED
    _bind_external(harness, attempt)
    collecting = tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC))
    assert collecting is not None
    assert collecting.reported_total_tokens is None

    assert tracing.adapter.supplement(attempt, 1, "approved") == tracing.adapter.supplement(attempt, 1, "duplicate")
    first = tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC))
    assert first is not None
    assert first.reported_total_tokens == 21

    completed = tracing.adapter.query(attempt)
    assert completed.state == ExternalCallState.SUCCEEDED
    assert completed.output == "safe result"
    settled = tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC))
    assert settled is not None
    assert settled.ended_at is not None
    assert settled.reported_total_tokens == first.reported_total_tokens
    assert [method for method, _, _ in harness.requester.requests] == ["POST", "POST", "GET"]
    with harness.sessions() as session:
        stored = session.get_one(ExternalAgentTraceUsageSummary, call_id)
        assert stored.total_tokens == 21
        assert stored.revision == 1


def test_bound_external_execution_facts_keep_reported_steps_and_no_inferred_total_or_child_export(
    harness: _Harness,
) -> None:
    tracing = _trace_harness(harness, capture_content=False)
    first, unowned = harness.prepare(), harness.prepare()
    artifact = {
        "artifactId": "trace",
        "extensions": [TRACEABILITY_URI],
        "parts": [
            {
                "data": {
                    "trace_id": "remote",
                    "steps": [
                        {"step_id": "reported-root", "name": "root", "total_tokens": 40},
                        {
                            "step_id": "reported-child",
                            "parent_step_id": "reported-root",
                            "name": "known child",
                            "total_tokens": 60,
                        },
                        {
                            "step_id": "orphan",
                            "parent_step_id": "missing",
                            "name": "unresolved child",
                            "total_tokens": 300,
                        },
                    ],
                }
            }
        ],
    }
    harness.requester.responses.extend(
        (
            response({"task": task("TASK_STATE_COMPLETED", artifacts=[artifact])}),
            response({"task": task("TASK_STATE_COMPLETED", metadata={"usage": {"totalTokens": 900}})}),
        )
    )

    assert tracing.adapter.submit(first).state == ExternalCallState.SUCCEEDED
    assert tracing.adapter.submit(unowned).reason == "task_correlation_failed"
    _bind_external(harness, first)
    _bind_external(harness, unowned)

    now = datetime.now(UTC)
    facts = tracing.store.call_execution_facts(first.scope, first.permit.call_id, now=now)
    assert facts is not None
    assert facts.capture_enabled
    assert not facts.capture_content
    assert facts.reported_total_tokens is None
    steps = {step.step_id: step for step in facts.steps}
    assert steps["reported-child"].resolved_parent_key == steps["reported-root"].key
    assert steps["orphan"].parent_step_id == "missing"
    assert steps["orphan"].resolved_parent_key is None
    assert all(step.raw_data == {} for step in steps.values())
    denied = tracing.store.call_execution_facts(unowned.scope, unowned.permit.call_id, now=now)
    assert denied is not None
    assert denied.reported_total_tokens is None
    assert denied.steps == ()
    assert (
        tracing.store.call_execution_facts(replace(first.scope, parent_run_id=_id()), first.permit.call_id, now=now)
        is None
    )
    assert (
        tracing.store.freeze_targets(tenant_id=first.scope.tenant_id, invocation_id=first.permit.call_id, now=now) == ()
    )
    assert tracing.store.pending_export_sources(now=now, limit=100) == ()
    with pytest.raises(ObservationAccessDeniedError, match="agent_call_uses_root_trace"):
        tracing.store.export_source(tenant_id=first.scope.tenant_id, invocation_id=first.permit.call_id, now=now)


@pytest.mark.parametrize(
    ("capture_agent", "capture_content", "current_app_enabled"),
    [(False, True, True), (True, False, True), (True, True, False)],
)
def test_external_call_uses_frozen_parent_capture_flags_before_current_app_policy(
    harness: _Harness, capture_agent: bool, capture_content: bool, current_app_enabled: bool
) -> None:
    tracing = _trace_harness(harness, enabled=current_app_enabled)
    attempt = harness.prepare()
    call_id = attempt.permit.call_id
    with harness.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, attempt.scope.parent_run_id)
        parent.trace_capture_agent = capture_agent
        parent.trace_capture_content = capture_content
    harness.requester.responses.append(response({"task": _task_with_internal_trace("TASK_STATE_COMPLETED")}))

    assert tracing.adapter.submit(attempt).state == ExternalCallState.SUCCEEDED
    _bind_external(harness, attempt)

    facts = tracing.store.call_execution_facts(attempt.scope, call_id, now=datetime.now(UTC))
    assert facts is not None
    assert facts.capture_enabled is capture_agent
    assert facts.capture_content is (capture_agent and capture_content)
    assert bool(facts.steps) is capture_agent
    assert ("A2A-Extensions" in harness.requester.requests[0][2]["headers"]) is capture_agent
    if capture_agent:
        assert bool(facts.steps[0].raw_data) is capture_content


def test_nested_external_uses_the_verified_call_root_flags_across_apps(harness: _Harness) -> None:
    tracing = _trace_harness(harness, enabled=False)
    harness.policy.allow_native = True
    root = harness.scope
    native = Target(TargetKind.DIFY, _id())
    started = harness.calls.admit(root, AdmissionRequest(_id(), native, {"task": "nested delegate"}))
    native_permit = harness.calls.dispatch(root, started.call_id)
    assert native_permit is not None
    native_run_id = _id()
    harness.calls.record_started(root, started.call_id, native_permit.dispatch_token, native_run_id)
    nested_app = _id()
    with harness.sessions.begin() as session:
        root_row = session.get_one(AgentCallParentRun, root.parent_run_id)
        root_row.trace_capture_agent = True
        root_row.trace_capture_content = False
        session.add(
            App(
                id=nested_app,
                tenant_id=root.tenant_id,
                name="Called Agent App",
                mode=AppMode.AGENT,
                enable_site=False,
                enable_api=False,
                tracing=json.dumps({"enabled": False, "capture_content": True}),
            )
        )

    nested = replace(
        root,
        app_id=nested_app,
        parent_run_id=native_run_id,
        parent_call_id=started.call_id,
        parent_agent_id=native.id,
        conversation_id=_id(),
    )
    harness.calls.register_parent(ParentRegistration(nested, naive_utc_now() + timedelta(seconds=45)))
    attempt = replace(harness, scope=nested).prepare()
    harness.requester.responses.append(response({"task": _task_with_internal_trace("TASK_STATE_COMPLETED")}))
    assert tracing.adapter.submit(attempt).state == ExternalCallState.SUCCEEDED
    _bind_external(harness, attempt)

    facts = tracing.store.call_execution_facts(nested, attempt.permit.call_id, now=datetime.now(UTC))
    assert facts is not None
    assert facts.capture_enabled
    assert not facts.capture_content
    assert len(facts.steps) == 1
    assert facts.steps[0].raw_data == {}
    assert harness.requester.requests[0][2]["headers"]["A2A-Extensions"] == TRACEABILITY_URI
