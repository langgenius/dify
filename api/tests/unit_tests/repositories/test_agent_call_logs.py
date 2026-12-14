"""Read and project durable Call exchanges without exposing their private execution inputs."""

from dataclasses import dataclass, replace
from datetime import timedelta
from uuid import uuid4

import pytest
from dify_agent.protocol import RunFailedEvent, RunFailedEventData, RunFailureType
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import build_file_reference
from libs.datetime_utils import naive_utc_now
from models.agent_call import AgentCall, AgentCallFile, AgentCallMessage
from models.external_agent import ExternalAgentInvocation
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    InvalidAgentCallError,
    MessageKind,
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
from services.agent_calls.log_privacy import partial_log_output, sanitize_log_payload
from services.agent_calls.logs import (
    AgentCallLogs,
    AgentCallThinking,
    CallLogMessageType,
    CallLogStatus,
    CallReplyState,
    call_error_message,
)
from services.agent_calls.native_execution import _terminal
from services.agent_calls.service import AgentCallService


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Policy:
    revision: str

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.tenant_id
        assert request.target.id
        return PolicyDecision(True, pinned_snapshot_id or self.revision)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.tenant_id
        return PolicyDecision(True, queued.pinned_snapshot_id or self.revision)


@dataclass(frozen=True)
class _Logs:
    writer: AgentCallService
    reader: AgentCallLogs
    sessions: sessionmaker[Session]
    scope: ParentScope

    def start(self, *, target: Target | None = None, request: AdmissionRequest | None = None) -> str:
        selected = target or Target(TargetKind.DIFY, _id())
        return self.writer.admit(self.scope, request or AdmissionRequest(_id(), selected, None)).call_id


@pytest.fixture
def logs(sqlite_session_factory: sessionmaker[Session]) -> _Logs:
    writer = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), _Policy(_id()))
    scope = ParentScope(
        _id(), _id(), _id(), _id(), _id(), PrincipalKind.ACCOUNT, _id(), ParentSurface.AGENT_APP, conversation_id=_id()
    )
    writer.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=3)))
    return _Logs(writer, AgentCallLogs(SQLAlchemyAgentCallLogs(sqlite_session_factory)), sqlite_session_factory, scope)


@pytest.mark.parametrize(
    ("reason", "expected", "phrase"),
    [
        ("InvokeTimeoutError", "native_model_provider_timeout", "timed out"),
        ("InvokeRateLimitError", "native_model_rate_limited", "rate limit"),
        ("AgentLLMQuotaExceededError", "native_model_quota_exceeded", "quota"),
        ("InvokeAuthorizationError", "native_model_authorization_failed", "not authorized"),
        ("InvokeServerUnavailableError", "native_model_unavailable", "unavailable"),
        ("AgentLLMModelNotFoundError", "native_model_not_found", "not be found"),
        ("InvokeConnectionError", "native_model_connection_failed", "connect"),
        ("InvokeBadRequestError", "native_model_request_invalid", "invalid"),
        ("binding_lost", "native_binding_lost", "workspace"),
        ("InvokeTimeoutError: private-marker", "native_execution_failed", None),
        ("external_task_failed", "native_execution_failed", None),
        (None, "native_execution_failed", None),
    ],
)
def test_readable_failure_uses_only_known_native_codes(
    logs: _Logs, reason: str | None, expected: str, phrase: str | None
) -> None:
    """A diagnostic that looks like a timeout cannot supply a public reason or error message."""
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    run_id = _id()
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, run_id)
    event = RunFailedEvent(
        id="1-0",
        run_id=run_id,
        data=RunFailedEventData(error="TimeoutError: Bearer private-marker\nTraceback: /secret", reason=reason),
    )
    logs.writer.finish_call(logs.scope, call_id, permit.dispatch_token, _terminal(event))
    detail = logs.reader.detail(logs.scope, call_id)
    assert detail.status_details.reason == expected
    assert "private-marker" not in detail.model_dump_json()
    message = call_error_message(detail)
    if phrase is None:
        assert message is None
    else:
        assert message
        assert phrase in message
        assert "private-marker" not in message
        assert "Traceback" not in message


# spec: agent-v2-conversation-runtime/keep-partial-results-visible-on-failure
def test_failed_native_partial_output_has_stable_cutoff_and_does_not_become_a_reply(logs: _Logs) -> None:
    """Select only the failed Call's own visible text, independently of message pagination."""
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    token = permit.dispatch_token
    logs.writer.record_started(logs.scope, call_id, token, _id())
    for index, text in enumerate(("Batch ", "B-120", " found.")):
        logs.writer.append_child_message(
            logs.scope, call_id, token, f"native-progress:{index}", MessageKind.PROGRESS, {"text": text}
        )
    logs.writer.append_child_message(logs.scope, call_id, token, "other", MessageKind.PROGRESS, {"text": "unrelated"})
    terminal = TerminalResult("failed", CallStatus.FAILED, reason="native_model_provider_timeout")
    logs.writer.finish_call(logs.scope, call_id, token, terminal)
    logs.writer.append_child_message(
        logs.scope, call_id, token, "native-progress:late", MessageKind.PROGRESS, {"text": "late"}
    )
    logs.writer.finish_call(logs.scope, call_id, token, terminal)
    for offset in (0, 2, 4):
        page = logs.reader.detail(logs.scope, call_id, after_sequence=offset, limit=1)
        assert page.messages[0].sequence == offset + 1
        assert page.output == {"text": "Batch B-120 found."}
        assert page.reply_state == CallReplyState.NO_REPLY
        assert call_error_message(page) == "Model provider request timed out. The Agent execution terminated."
    assert logs.writer.get_call(logs.scope, call_id).output_data is None
    output, _ = partial_log_output([(1, {"text": "a" * 16384}), (2, {"text": "b"})])
    assert output == {"text": "a" * 16384 + "[truncated]"}


@pytest.mark.parametrize("fragments", [("Bea", "rer private-marker"), ("Bearer private-", "marker")])
def test_failed_call_redacts_a_split_credential_on_separate_message_pages(
    logs: _Logs, fragments: tuple[str, str]
) -> None:
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    token = permit.dispatch_token
    logs.writer.record_started(logs.scope, call_id, token, _id())
    for index, text in enumerate(("Report ", *fragments, " complete")):
        logs.writer.append_child_message(
            logs.scope, call_id, token, f"native-progress:{index}", MessageKind.PROGRESS, {"text": text}
        )
    logs.writer.finish_call(logs.scope, call_id, token, TerminalResult("failed", CallStatus.FAILED))
    page = logs.reader.detail(logs.scope, call_id, after_sequence=2, limit=1)
    assert page.output == {"text": "Report Bearer [redacted] complete"}
    assert page.messages[0].payload == {"text": "[redacted]"}
    assert "marker" not in page.model_dump_json()
    assert logs.reader.detail(logs.scope, call_id).messages[-1].payload == {"text": " complete"}


# spec: agent-v2-conversation-runtime/distinguish-a-wait-ending-from-execution-failure
def test_wait_end_and_run_budget_are_not_model_timeouts(logs: _Logs) -> None:
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    run_id = _id()
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, run_id)
    logs.writer.request_stop(logs.scope, call_id, reason="deadline_exceeded")
    assert call_error_message(logs.reader.detail(logs.scope, call_id)) is None
    event = RunFailedEvent(
        id="1-0",
        run_id=run_id,
        data=RunFailedEventData(
            error="private-marker", error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED, reason="InvokeTimeoutError"
        ),
    )
    logs.writer.finish_call(logs.scope, call_id, permit.dispatch_token, _terminal(event))
    detail = logs.reader.detail(logs.scope, call_id)
    assert detail.status_details.reason == "native_agent_run_limit_exceeded"
    assert call_error_message(detail) == "The Agent reached its execution limit."


def test_live_updates_project_new_messages_and_keep_operational_values_separate(logs: _Logs) -> None:
    target = Target(TargetKind.DIFY, _id())
    secret_input: JsonValue = {
        "task": "check",
        "credentials": {"key": "private-input"},
        "APIKey": "private-camel",
        "headers": {"X-Api-Key": "private-header"},
    }
    call_id = logs.start(request=AdmissionRequest("first", target, secret_input))
    observer = AgentCallThinking(logs.reader, logs.scope)

    (queued,) = observer.changes(force=True)
    assert queued.status == CallLogStatus.QUEUED
    assert queued.reply_state == CallReplyState.PENDING
    assert queued.input == {
        "task": "check",
        "credentials": "[redacted]",
        "APIKey": "[redacted]",
        "headers": {"X-Api-Key": "[redacted]"},
    }
    assert logs.reader.list_direct(logs.scope).items == []
    assert observer.changes(force=True) == ()

    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    assert logs.writer.get_dispatch(logs.scope, call_id, permit.dispatch_token).input_data == secret_input
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
    (running,) = observer.changes(force=True)
    assert running.status == CallLogStatus.RUNNING
    logs.writer.append_supplement(logs.scope, call_id, "additional", {"cookie": "hidden-cookie", "text": "supplement"})
    logs.writer.append_child_message(
        logs.scope,
        call_id,
        permit.dispatch_token,
        "request",
        MessageKind.NEEDS_INPUT,
        {"kind": "authorization_required", "question": "Use Authorization: Bearer private-token"},
    )
    (update,) = observer.changes(force=True)
    assert update.status == CallLogStatus.RUNNING
    assert [message.type for message in update.messages] == [
        CallLogMessageType.SUPPLEMENT,
        CallLogMessageType.NEEDS_INPUT,
    ]
    assert [message.role.value for message in update.messages] == ["parent", "subagent"]
    assert "private-token" not in update.model_dump_json()
    assert "hidden-cookie" not in update.model_dump_json()

    logs.writer.finish_call(
        logs.scope,
        call_id,
        permit.dispatch_token,
        TerminalResult("finished", CallStatus.SUCCEEDED, {"text": "completed", "password": "private-output"}),
    )
    (terminal,) = observer.changes(force=True)
    assert terminal.status == CallLogStatus.SUCCEEDED
    assert terminal.reply_state == CallReplyState.RECEIVED
    assert terminal.output == {"text": "completed", "password": "[redacted]"}
    assert terminal.messages == []
    assert logs.reader.list_direct(logs.scope).items[0].last_sequence == 2
    with logs.sessions() as session:
        row = session.get_one(AgentCall, call_id)
        assert row.input_data == secret_input
        assert row.log_input == queued.input
        assert row.log_output == terminal.output
        first_message = session.scalars(
            select(AgentCallMessage).where(AgentCallMessage.call_id == call_id, AgentCallMessage.sequence == 1)
        ).one()
        assert first_message.log_payload == {"cookie": "[redacted]", "text": "supplement"}


def test_external_authorization_remains_after_unconfirmed_stop_and_is_separate_from_output(logs: _Logs) -> None:
    target = Target(TargetKind.EXTERNAL, _id())
    call_id = logs.start(target=target)
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    with logs.sessions.begin() as session:
        session.add(
            ExternalAgentInvocation(
                id=call_id,
                tenant_id=logs.scope.tenant_id,
                app_id=logs.scope.app_id,
                agent_id=target.id,
                initiator_id=logs.scope.principal_id,
                request_key=call_id,
                execution_key=call_id,
                origin="agent_call",
                connection_revision_id=permit.snapshot_id,
                binding_epoch=permit.context_id,
                runtime_snapshot={"scope": {"actor_role": logs.scope.principal_kind.value}},
                remote_state="auth-required",
                submission_state="accepted",
                response_payload={"state": "auth-required", "execution_state": "auth-required"},
            )
        )
    logs.writer.record_external_started(logs.scope, call_id, permit.dispatch_token, call_id)
    logs.writer.append_child_message(
        logs.scope,
        call_id,
        permit.dispatch_token,
        "external-action:1",
        MessageKind.NEEDS_INPUT,
        {
            "kind": "authorization_required",
            "question": "Confirm with the service administrator",
            "authorization_url": "https://provider.example/help",
            "path_available": True,
        },
    )
    live = logs.reader.detail(logs.scope, call_id)
    assert live.status == CallLogStatus.AUTHORIZATION_REQUIRED
    assert live.status_details.authorization is not None
    assert live.status_details.authorization.path == "https://provider.example/help"
    assert live.messages[0].type == CallLogMessageType.AUTHORIZATION_REQUIRED
    assert live.output is None

    logs.writer.request_stop(logs.scope, call_id, reason="external_auth_required")
    logs.writer.record_uncertain(logs.scope, call_id, permit.dispatch_token, "external_stop_unconfirmed")
    retained = logs.reader.detail(logs.scope, call_id)
    assert retained.status == CallLogStatus.STOP_UNCONFIRMED
    assert retained.reply_state == CallReplyState.NO_REPLY
    assert retained.status_details.last_execution_state == "auth-required"
    assert retained.status_details.authorization == live.status_details.authorization
    assert retained.messages == live.messages
    assert retained.output is None


def test_workflow_attempts_share_one_exact_paginated_source_and_foreign_cursors_are_denied(logs: _Logs) -> None:
    workflow, node = _id(), _id()
    first = replace(
        logs.scope,
        surface=ParentSurface.WORKFLOW,
        parent_run_id=_id(),
        root_run_id=workflow,
        conversation_id=None,
        workflow_run_id=workflow,
        parent_node_execution_id=node,
    )
    retry = replace(first, parent_run_id=_id())
    other_node = replace(first, parent_run_id=_id(), parent_node_execution_id=_id())
    for scope in (first, retry, other_node):
        logs.writer.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=3)))
    target = Target(TargetKind.DIFY, _id())
    direct = logs.writer.admit(first, AdmissionRequest("node", target, None)).call_id
    repeated = logs.writer.admit(retry, AdmissionRequest("node-retry", target, None)).call_id
    foreign = logs.writer.admit(other_node, AdmissionRequest("other", target, None)).call_id

    first_page = logs.reader.list_direct_scopes((first, retry), limit=1, historical=False)
    assert first_page.items[0].call_id == direct
    assert first_page.next_call_id == direct
    next_page = logs.reader.list_direct_scopes((first, retry), limit=1, after_call_id=direct, historical=False)
    assert [item.call_id for item in next_page.items] == [repeated]
    assert next_page.next_call_id is None
    with pytest.raises(CallNotFoundError):
        logs.reader.list_direct_scopes((first, retry), after_call_id=foreign, historical=False)
    with pytest.raises(CallNotFoundError):
        logs.reader.list_direct_scopes((first, other_node), historical=False)
    with pytest.raises(CallNotFoundError):
        logs.reader.detail(first, repeated)


def test_legacy_log_values_are_redacted_and_removed_storage_keeps_its_metadata(logs: _Logs) -> None:
    target = Target(TargetKind.DIFY, _id())
    input_data = '{"clientSecret":"legacy-credential","question":"safe"}'
    call_id = logs.start(request=AdmissionRequest("previous-release", target, input_data))
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
    logs.writer.append_child_message(
        logs.scope,
        call_id,
        permit.dispatch_token,
        "working",
        MessageKind.PROGRESS,
        {"headers": {"x-inner-api-key": "legacy-handler"}, "evidence": "real"},
    )
    logs.writer.finish_call(
        logs.scope, call_id, permit.dispatch_token, TerminalResult("failed", CallStatus.FAILED, reason="native_failure")
    )

    remembered_id = _id()
    with logs.sessions.begin() as session:
        saved = session.get_one(AgentCall, call_id)
        saved.log_input = None
        saved.terminal_reason = "An unstructured private error from an older runtime"
        event = session.scalars(select(AgentCallMessage).where(AgentCallMessage.call_id == call_id)).one()
        event.log_payload = None
        session.add(
            AgentCallFile(
                id=_id(),
                tenant_id=logs.scope.tenant_id,
                call_id=call_id,
                file_id=remembered_id,
                name="retained.txt",
                mime_type="text/plain",
                size=12,
                source_url="https://provider.example/object?api-key=private-read-token",
            )
        )
    read = logs.reader.detail(logs.scope, call_id)
    assert isinstance(read.input, str)
    assert "legacy-credential" not in read.input
    assert "[redacted]" in read.input
    assert read.messages[0].payload == {"headers": {"x-inner-api-key": "[redacted]"}, "evidence": "real"}
    assert read.reply_state == CallReplyState.NO_REPLY
    assert read.status_details.reason == "execution_reason_unavailable"
    assert len(read.files) == 1
    assert read.files[0].reference == build_file_reference(record_id=remembered_id)
    assert read.files[0].source_url is None
    assert read.files[0].name == "retained.txt"


@pytest.mark.parametrize(
    "bad_path", ["http://provider.example/auth", "https://[invalid", "https://owner:secret@provider.example/auth"]
)
def test_old_external_status_paths_require_a_safe_https_locator(logs: _Logs, bad_path: str) -> None:
    target = Target(TargetKind.EXTERNAL, _id())
    call_id = logs.start(target=target)
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    with logs.sessions.begin() as session:
        session.add(
            AgentCallMessage(
                id=_id(),
                tenant_id=logs.scope.tenant_id,
                call_id=call_id,
                sequence=1,
                message_key="provider-action",
                message_key_digest="digest",
                fingerprint="fingerprint",
                kind=MessageKind.NEEDS_INPUT.value,
                payload={
                    "kind": "authorization_required",
                    "question": "Ask the administrator",
                    "authorization_url": bad_path,
                    "path_available": True,
                },
            )
        )
    read = logs.reader.detail(logs.scope, call_id)
    assert read.status_details.authorization is not None
    assert read.status_details.authorization.reason == "Ask the administrator"
    assert read.status_details.authorization.path is None
    assert read.status_details.authorization.path_available is False
    assert read.messages[0].payload == {
        "kind": "authorization_required",
        "question": "Ask the administrator",
        "authorization_url": None,
        "path_available": False,
    }
    assert bad_path not in read.model_dump_json()


def test_thinking_reads_all_direct_calls_across_page_boundary_and_rejects_invalid_cursors(logs: _Logs) -> None:
    expected = [logs.start() for _ in range(101)]
    observer = AgentCallThinking(logs.reader, logs.scope)
    observed = observer.changes(force=True)
    assert [event.call_id for event in observed] == expected
    assert observer.changes(force=True) == ()
    with pytest.raises(InvalidAgentCallError, match="invalid_call_log_page"):
        logs.reader.list_direct(logs.scope, limit=101)
    with pytest.raises(InvalidAgentCallError, match="invalid_call_log_page"):
        logs.reader.detail(logs.scope, expected[0], after_sequence=-1)
    with pytest.raises(InvalidAgentCallError, match="invalid_call_log_id"):
        logs.reader.list_direct(logs.scope, after_call_id="not-a-call-id")
    assert logs.reader.list_direct_scopes(()).items == []


def test_log_redaction_bounds_partial_json_and_legacy_nested_values() -> None:
    # An incomplete provider payload still needs to mask recognizable credentials.
    partial = '{"Authorization": "Bearer legacy-token", "unterminated":'
    masked = sanitize_log_payload(partial)
    assert isinstance(masked, str)
    assert "legacy-token" not in masked
    assert "[redacted]" in masked
    text = sanitize_log_payload("safe-" * 4000)
    assert isinstance(text, str)
    assert text.endswith("[truncated]")
    assert len(text) < 20_000
    nested: JsonValue = "too deep"
    for _ in range(16):
        nested = [nested]
    safe = sanitize_log_payload(nested)
    assert "too deep" not in repr(safe)
    assert "[truncated]" in repr(safe)
    assert sanitize_log_payload([float("inf"), {"set-cookie": "sensitive", "kept": 0}]) == [
        None,
        {"set-cookie": "[redacted]", "kept": 0},
    ]
