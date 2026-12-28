"""Read and project durable Call exchanges without exposing their private execution inputs."""

import json
from dataclasses import dataclass, replace
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from dify_agent.protocol import (
    AgentCallInputGapReason,
    RunFailedEvent,
    RunFailedEventData,
    RunFailureType,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import JsonValue
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.task_entities import AgentCallStreamResponse
from core.workflow.file_reference import build_file_reference
from fields.message_fields import WebMessageInfiniteScrollPagination
from graphon.file import helpers as file_helpers
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_call import AgentCall, AgentCallFile, AgentCallMessage, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource
from models.external_agent import ExternalAgentInvocation
from models.model import AppMode
from repositories.agent.agent_observability_repository import AgentObservabilityQueries
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from repositories.message_repository import MessageRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    InvalidAgentCallError,
    MessageKind,
    OutputFormat,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.log_privacy import (
    native_log_progress,
    native_log_text,
    partial_log_output,
    sanitize_log_payload,
)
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
from services.entities.message_entities import MessageEndUser, MessagePage
from tests.helpers.unit.model_factories import (
    make_app,
    make_conversation,
    make_end_user,
    make_message,
    make_upload_file,
)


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


@pytest.fixture
def configured_target(logs: _Logs) -> Target:
    """Publish a Dify target with private metadata and a public display identity."""
    target = Target(TargetKind.DIFY, _id())
    tenant_id = logs.scope.tenant_id
    with logs.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=tenant_id, agent_id=target.id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.add(
            Agent(
                id=target.id,
                tenant_id=tenant_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                name="Delivery",
                icon_type=AgentIconType.EMOJI,
                icon="📦",
                icon_background="#FFEAD5",
                role="private-role",
                description="private-description",
                active_config_snapshot_id=snapshot.id,
                active_config_has_model=True,
            )
        )
        session.add(
            AgentConfigRevision(
                tenant_id=tenant_id,
                agent_id=target.id,
                current_snapshot_id=snapshot.id,
                revision=1,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            )
        )
    return target


# spec: agent-v2-conversation-runtime/show-the-configured-target-in-thinking
def test_configured_target_identity_follows_the_actual_call(logs: _Logs, configured_target: Target) -> None:
    """Expose the same display fields for every changed event and replay, without changing the result."""
    call_id = logs.start(target=configured_target)
    observer = AgentCallThinking(logs.reader, logs.scope)
    (queued,) = observer.changes(force=True)
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
    (running,) = observer.changes(force=True)
    logs.writer.finish_call(
        logs.scope, call_id, permit.dispatch_token, TerminalResult("ok", CallStatus.SUCCEEDED, "OK")
    )
    (finished,) = observer.changes(force=True)
    assert finished.output == "OK"
    for detail in (queued, running, finished, logs.reader.detail(logs.scope, call_id)):
        assert detail.target_name == "Delivery"
        assert detail.target_icon is not None
        assert detail.target_icon.model_dump(exclude_none=True) == {
            "icon_type": "emoji",
            "icon": "📦",
            "icon_background": "#FFEAD5",
        }
        assert "private-" not in detail.model_dump_json()
    with logs.sessions.begin() as session:
        session.get_one(Agent, configured_target.id).status = AgentStatus.ARCHIVED
    assert logs.reader.detail(logs.scope, call_id).target_name is None
    assert logs.reader.detail(logs.scope, call_id).target_icon is None


# spec: agent-v2-conversation-runtime/show-the-configured-target-in-thinking
def test_visible_target_image_is_signed_only_for_its_own_workspace(logs: _Logs, configured_target: Target) -> None:
    """An uploaded icon is a scoped preview URL, and a refreshed signature cannot trigger duplicate events."""
    with logs.sessions.begin() as session:
        image = make_upload_file(tenant_id=logs.scope.tenant_id, mime_type="image/png", extension="png")
        session.add(image)
        agent = session.get_one(Agent, configured_target.id)
        agent.icon_type, agent.icon = AgentIconType.IMAGE, image.id
        image_id = image.id
    call_id = logs.start(target=configured_target)
    observer = AgentCallThinking(logs.reader, logs.scope)
    (detail,) = observer.changes(force=True)
    assert detail.target_icon is not None
    assert detail.target_icon.icon is None
    assert detail.target_icon.icon_url
    url = urlsplit(detail.target_icon.icon_url)
    assert url.path == f"/files/{image_id}/file-preview"
    query = parse_qs(url.query)
    assert file_helpers.verify_file_signature(
        upload_file_id=image_id,
        timestamp=query["timestamp"][0],
        nonce=query["nonce"][0],
        sign=query["sign"][0],
    )
    assert observer.changes(force=True) == ()
    with logs.sessions.begin() as session:
        foreign = make_upload_file(tenant_id=_id(), mime_type="image/png", extension="png")
        session.add(foreign)
        session.get_one(Agent, configured_target.id).icon = foreign.id
    invalid = logs.reader.detail(logs.scope, call_id)
    assert invalid.target_name == "Delivery"
    assert invalid.target_icon is None


# spec: agent-v2-conversation-runtime/show-the-configured-target-in-thinking
def test_display_follows_published_visible_dependencies_only(logs: _Logs, configured_target: Target) -> None:
    """Neither a rejected Call nor an untrusted target reference may expose a name or icon."""
    call_id = logs.start(target=configured_target)
    with logs.sessions.begin() as session:
        agent = session.get_one(Agent, configured_target.id)
        agent.icon_type = AgentIconType.LINK
        agent.icon = "https://example.org/delivery.png"
    valid = logs.reader.detail(logs.scope, call_id)
    assert valid.target_icon
    assert valid.target_icon.icon == "https://example.org/delivery.png"
    with logs.sessions.begin() as session:
        session.get_one(Agent, configured_target.id).icon = "https://example.org/delivery.png?signature=private-key"
    assert logs.reader.detail(logs.scope, call_id).target_icon is None
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    logs.writer.reject_dispatch(logs.scope, call_id, permit.dispatch_token, "target_access_denied")
    rejected = logs.reader.detail(logs.scope, call_id)
    assert rejected.status == CallLogStatus.NOT_EXECUTED
    assert rejected.target_name is None
    assert rejected.target_icon is None
    with logs.sessions.begin() as session:
        session.delete(session.scalars(select(AgentConfigRevision)).one())
    hidden = logs.reader.detail(logs.scope, logs.start(target=configured_target))
    assert hidden.target_name is None
    assert hidden.target_icon is None
    external = logs.reader.detail(logs.scope, logs.start(target=Target(TargetKind.EXTERNAL, configured_target.id)))
    assert external.target_name is None
    assert external.target_icon is None


_NATIVE_FAILURE_LOG_CASES: list[tuple[RunFailureType | None, str, str | None]] = [
    (RunFailureType.MODEL_INVOKE_TIMEOUT_ERROR, "native_model_provider_timeout", "timed out"),
    (RunFailureType.MODEL_INVOKE_RATE_LIMIT_ERROR, "native_model_rate_limited", "rate limit"),
    (RunFailureType.MODEL_INVOKE_QUOTA_EXCEEDED_ERROR, "native_model_quota_exceeded", "quota"),
    (RunFailureType.MODEL_INVOKE_AUTHORIZATION_ERROR, "native_model_authorization_failed", "not authorized"),
    (RunFailureType.MODEL_INVOKE_SERVER_UNAVAILABLE_ERROR, "native_model_unavailable", "unavailable"),
    (RunFailureType.MODEL_INVOKE_MODEL_NOT_FOUND_ERROR, "native_model_not_found", "not be found"),
    (RunFailureType.MODEL_INVOKE_CONNECTION_ERROR, "native_model_connection_failed", "connect"),
    (RunFailureType.MODEL_INVOKE_BAD_REQUEST_ERROR, "native_model_request_invalid", "invalid"),
    (RunFailureType.AGENT_RUN_LIMIT_EXCEEDED, "native_agent_run_limit_exceeded", "execution limit"),
    (RunFailureType.BINDING_LOST, "native_binding_lost", "workspace"),
    (None, "native_execution_failed", None),
]


def test_readable_failure_cases_cover_all_run_failure_types() -> None:
    assert {error_type for error_type, _, _ in _NATIVE_FAILURE_LOG_CASES if error_type is not None} == set(
        RunFailureType
    )


@pytest.mark.parametrize(("error_type", "expected", "phrase"), _NATIVE_FAILURE_LOG_CASES)
def test_readable_failure_uses_only_known_native_codes(
    logs: _Logs, error_type: RunFailureType | None, expected: str, phrase: str | None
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
        data=RunFailedEventData(error="TimeoutError: Bearer private-marker\nTraceback: /secret", error_type=error_type),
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


def _native_logs(logs: _Logs, kind: TargetKind) -> _Logs:
    """Enable temporary delegation for tests exercising either native target kind."""
    if kind == TargetKind.TEMPORARY:
        scope = replace(logs.scope, parent_run_id=_id(), root_run_id=_id())
        writer = AgentCallService(SqlAlchemyAgentCallRepository(logs.sessions), _Policy(scope.parent_run_id))
        source = _id()
        config = ParentCallConfig(
            source,
            frozenset(),
            True,
            temporary_configuration=TemporaryCallConfiguration(source, "draft", {"model": "draft"}),
        )
        writer.register_parent(ParentRegistration(scope, naive_utc_now() + timedelta(minutes=3), config))
        logs = replace(logs, scope=scope, writer=writer)
    return logs


# spec: agent-v2-conversation-runtime/show-the-original-task-on-temporary-call-logs
def test_temporary_titles_use_only_the_original_log_projection_across_pages(logs: _Logs) -> None:
    """A page of follow-ups retrieves the first sanitized tasks once, independently of live Thinking."""
    logs = _native_logs(logs, TargetKind.TEMPORARY)
    target = Target(TargetKind.TEMPORARY, _id())
    expected = ["Review " + "文" * 320, "Check Bearer [redacted]"]
    initial = []
    for task in (expected[0], "Check Bearer secret-value"):
        request = AdmissionRequest(_id(), target, {"task": f"  {task}\r\nDetails", "other": "private-field"})
        call_id = logs.start(request=request)
        permit = logs.writer.dispatch(logs.scope, call_id)
        assert permit is not None
        logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
        logs.writer.finish_call(
            logs.scope, call_id, permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED, "OK")
        )
        initial.append(call_id)
    following = [
        logs.start(request=AdmissionRequest(_id(), target, "follow up", previous_call_id=call_id))
        for call_id in initial
    ]
    first = logs.reader.list_direct(logs.scope, limit=2, historical=False)
    assert [item.task_title for item in first.items] == expected
    assert first.next_call_id == initial[-1]
    with logs.sessions.begin() as session:
        # Never fall back to the raw, private execution input to construct a title.
        session.get_one(AgentCall, initial[0]).input_data = "unprojected"
        bind = session.get_bind()
    reads: list[str] = []

    def capture(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if "agent_call_contexts" in statement:
            reads.append(statement)

    event.listen(bind, "before_cursor_execute", capture)
    try:
        page = logs.reader.list_direct(logs.scope, after_call_id=first.next_call_id, historical=False)
    finally:
        event.remove(bind, "before_cursor_execute", capture)
    assert len(reads) == 1
    assert [item.call_id for item in page.items] == following
    assert [item.task_title for item in page.items] == expected
    assert "private-field" not in page.model_dump_json()
    assert "secret-value" not in page.model_dump_json()
    assert "task_name" not in page.model_dump_json()
    for call_id, title in zip(following, expected, strict=True):
        detail = logs.reader.detail(logs.scope, call_id)
        assert detail.task_title == title
        assert detail.input == "follow up"
    thinking = AgentCallThinking(logs.reader, logs.scope).changes(force=True)
    assert len(thinking) == 4
    assert all("task_title" not in change.model_dump() for change in thinking)
    with logs.sessions.begin() as session:
        session.get_one(AgentCall, initial[0]).log_input = None
    assert "task_title" not in logs.reader.detail(logs.scope, following[0]).model_dump()


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
@pytest.mark.parametrize("terminal", [CallStatus.SUCCEEDED, CallStatus.FAILED, CallStatus.STOPPED])
# spec: agent-v2-conversation-runtime/show-child-output-once-without-transfer-credentials
def test_native_ticket_is_never_visible_in_live_deltas_or_paged_logs(
    logs: _Logs, terminal: CallStatus, kind: TargetKind
) -> None:
    """Concatenating incremental native progress must produce the exact display text of a completed reply."""
    logs = _native_logs(logs, kind)
    call_id = logs.start(target=Target(kind, _id()))
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    token = permit.dispatch_token
    logs.writer.record_started(logs.scope, call_id, token, _id())
    observer = AgentCallThinking(logs.reader, logs.scope)
    fragments = (
        "CSV: /files/agent-call/download?ti",
        "cket",
        "=",
        "private-head.",
        "private-tail",
        "tail-secret",
        " ready",
    )
    expected = "CSV: /files/agent-call/download?ticket=[redacted] ready"
    streamed = []
    delivered: list[str] = []
    for sequence, chunk in enumerate(fragments, 1):
        logs.writer.append_native_progress(logs.scope, call_id, token, ((f"{sequence}-0", chunk),))
        (update,) = observer.changes(force=True)
        assert update.next_sequence == sequence
        wire = AgentCallStreamResponse(task_id="task", data=update).model_dump_json()
        assert "private-" not in wire
        assert "tail-secret" not in wire
        (message,) = update.messages
        assert isinstance(message.payload, dict)
        assert set(message.payload) == {"text"}
        assert isinstance(message.payload["text"], str)
        delivered.append(message.payload["text"])
        streamed.extend(update.messages)
        assert observer.changes(force=True) == ()

    original = "".join(fragments)
    logs.writer.finish_call(
        logs.scope,
        call_id,
        token,
        TerminalResult("done", terminal, original if terminal == CallStatus.SUCCEEDED else None),
    )
    (final,) = observer.changes(force=True)
    assert not final.messages
    assert "private-" not in final.model_dump_json()
    detail = logs.reader.detail(logs.scope, call_id)
    assert streamed == detail.messages
    assert "".join(delivered) == expected
    if terminal == CallStatus.SUCCEEDED:
        assert final.output == expected
        assert logs.writer.get_call(logs.scope, call_id).output_data == original
    if terminal == CallStatus.FAILED:
        assert final.output == {"text": expected}
    for offset in range(len(fragments)):
        item = logs.reader.detail(logs.scope, call_id, after_sequence=offset, limit=1)
        assert item.messages == [streamed[offset]]
        assert item.next_sequence == offset + 1
    with logs.sessions() as session:
        stored = list(
            session.scalars(
                select(AgentCallMessage).where(AgentCallMessage.call_id == call_id).order_by(AgentCallMessage.sequence)
            )
        )
        assert [m.payload for m in stored] == [{"text": text} for text in fragments]
        assert "private-" not in json.dumps([m.log_payload for m in stored])


def test_native_log_ticket_projection_is_independent_of_split_and_bounded() -> None:
    """Any split, including inside a key or a long value, produces one identical public reply."""
    link = "[csv](https://files.example/files/agent-call/download?ticket=.prefix-" + "ab_CD.7-" * 32 + "&format=csv)"
    original = link + " and " + link + " done"
    expected = sanitize_log_payload(original)
    assert isinstance(expected, str)
    assert expected.count("[redacted]") == 2
    for offset in range(len(original) + 1):
        first = native_log_progress(None, original[:offset])
        second = native_log_progress(first, original[offset:])
        assert (native_log_text(first) or "") + (native_log_text(second) or "") == expected
    boundary = native_log_progress(None, "x" * 16_384)
    overflow = native_log_progress(boundary, "?ticket=secret")
    assert native_log_text(overflow) == "[truncated]"
    assert native_log_text(native_log_progress(overflow, "unseen")) == ""


def test_native_ticket_context_is_per_call_and_survives_other_messages(logs: _Logs) -> None:
    """Separate sibling calls with identical event IDs must never share stream context."""
    first, other = logs.start(), logs.start()
    for call_id in (first, other):
        permit = logs.writer.dispatch(logs.scope, call_id)
        assert permit is not None
        logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
        text = "ticket=secret" if call_id == first else "Useful "
        logs.writer.append_native_progress(logs.scope, call_id, permit.dispatch_token, (("1-0", text),))
        logs.writer.append_supplement(logs.scope, call_id, "extra", "Keep going")
        logs.writer.append_native_progress(logs.scope, call_id, permit.dispatch_token, (("2-0", "suffix"),))

    resumed = AgentCallThinking(logs.reader, logs.scope)
    details = {call.call_id: call for call in resumed.changes(force=True)}
    assert details[first].messages[-1].payload == {"text": ""}
    assert details[first].messages[1].payload == "Keep going"
    assert details[other].messages[-1].payload == {"text": "suffix"}
    assert "secret" not in details[first].model_dump_json()


@pytest.mark.parametrize("damaged_cursor", [False, True])
def test_legacy_native_progress_replays_from_its_own_call_across_pages(logs: _Logs, damaged_cursor: bool) -> None:
    """Existing fragment-local redactions must not leak a suffix when a request skips the prefix page."""
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
    for index, fragment in enumerate(("Report ?ticket=private", "suffix"), 1):
        logs.writer.append_child_message(
            logs.scope,
            call_id,
            permit.dispatch_token,
            f"native-progress:{index}",
            MessageKind.PROGRESS,
            {"text": fragment},
        )
    if damaged_cursor:
        with logs.sessions.begin() as session:
            row = session.scalars(
                select(AgentCallMessage).where(AgentCallMessage.call_id == call_id, AgentCallMessage.sequence == 2)
            ).one()
            row.log_payload = {"text": "private suffix", "_native_log_tail": 42, "_native_log_remaining": 100}
    assert logs.reader.detail(logs.scope, call_id, after_sequence=1, limit=1).messages[0].payload == {"text": ""}
    logs.writer.append_native_progress(logs.scope, call_id, permit.dispatch_token, (("3-0", "-after-upgrade ready"),))
    logs.writer.finish_call(
        logs.scope,
        call_id,
        permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED, "Report ?ticket=privatesuffix-after-upgrade ready"),
    )
    detail = logs.reader.detail(logs.scope, call_id)
    assert detail.output == "Report ?ticket=[redacted] ready"
    assert [message.payload for message in detail.messages] == [
        {"text": "Report ?ticket=[redacted]"},
        {"text": ""},
        {"text": "" if damaged_cursor else " ready"},
    ]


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
            error="TimeoutError: private-marker", error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED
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


# spec: agent-v2-conversation-runtime/recognize-an-incomplete-answer-without-interpreting-business-output
@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
@pytest.mark.parametrize("fmt", [OutputFormat.TEXT, OutputFormat.JSON_OBJECT, OutputFormat.JSON_ARRAY])
@pytest.mark.parametrize("reason", ["parent_input_timeout", "parent_input_unavailable", "parent_input_unconfirmed"])
def test_input_gap_is_a_trusted_per_call_projection(
    logs: _Logs, kind: TargetKind, fmt: OutputFormat, reason: AgentCallInputGapReason
) -> None:
    """Keep normal replies intact even when identical to the previous call's incomplete result."""
    logs = _native_logs(logs, kind)
    target = Target(kind, _id())
    gap: dict[str, JsonValue] = {
        "completed_work": "Checked stock",
        "missing_input": "Which batch?",
        "artifacts": [{"result": "pending", "token": "private"}],
        "reason": reason,
    }
    raw = json.dumps([gap] if fmt == OutputFormat.JSON_ARRAY else gap)
    thinking = AgentCallThinking(logs.reader, logs.scope)
    previous = None
    for marker in (reason, None):
        request = AdmissionRequest(_id(), target, None, previous_call_id=previous, output_format=fmt)
        call_id = logs.start(request=request)
        permit = logs.writer.dispatch(logs.scope, call_id)
        assert permit is not None
        run_id = _id()
        logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, run_id)
        event = RunSucceededEvent(
            id="terminal",
            run_id=run_id,
            data=RunSucceededEventData(
                output=raw, session_snapshot=SessionSnapshot(layers={}), agent_call_input_gap_reason=marker
            ),
        )
        terminal = _terminal(event, expected_output_format=fmt)
        logs.writer.finish_call(logs.scope, call_id, permit.dispatch_token, terminal)
        logs.writer.finish_call(logs.scope, call_id, permit.dispatch_token, terminal)
        (detail,) = thinking.changes(force=True)
        assert detail == logs.reader.detail(logs.scope, call_id)
        assert detail.status == CallLogStatus.SUCCEEDED
        assert detail.output == sanitize_log_payload(terminal.output_data)
        wire = AgentCallStreamResponse(task_id="task", data=detail).model_dump(mode="json")["data"]
        assert "private" not in json.dumps(wire)
        if marker:
            assert wire["input_gap"] == {**gap, "artifacts": [{"result": "pending", "token": "[redacted]"}]}
        else:
            assert "input_gap" not in wire
            assert previous is not None
            assert logs.reader.detail(logs.scope, previous).input_gap is not None
        previous = call_id


# spec: agent-v2-conversation-runtime/recognize-an-incomplete-answer-without-interpreting-business-output
def test_gap_display_survives_log_truncation_and_rejects_inconsistent_data(logs: _Logs) -> None:
    """Validate the trusted envelope before truncation, redact artifacts and preserve format errors."""
    reason = "parent_input_timeout"
    gap: dict[str, JsonValue] = {
        "completed_work": "Checked stock",
        "missing_input": "Which batch?",
        "artifacts": ["x" * 17000],
        "reason": reason,
    }
    outputs: list[JsonValue] = [
        json.dumps(gap),
        "malformed",
        [gap, gap],
        {**gap, "reason": "parent_input_unavailable"},
        {},
    ]
    for output in outputs:
        call_id = logs.start()
        permit = logs.writer.dispatch(logs.scope, call_id)
        assert permit is not None
        logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
        terminal = TerminalResult("ok", CallStatus.SUCCEEDED, output, reason=reason)
        logs.writer.finish_call(logs.scope, call_id, permit.dispatch_token, terminal)
        detail = logs.reader.detail(logs.scope, call_id)
        if output == json.dumps(gap):
            assert isinstance(detail.output, str)
            assert detail.output.endswith("[truncated]")
            assert detail.input_gap is not None
            assert detail.input_gap.missing_input == "Which batch?"
            assert detail.input_gap.artifacts == ["x" * 16384 + "[truncated]"]
        else:
            assert detail.input_gap is None


# spec: agent-v2-conversation-runtime/restore-direct-calls-for-an-owned-message
def test_history_scopes_direct_calls_to_the_message_and_principal(logs: _Logs, configured_target: Target) -> None:
    """Reopening an owned message projects the admitted exchange without operational records."""
    scope = logs.scope
    conv_id, sender, message_id, other_id = _id(), _id(), _id(), _id()
    root = agent_app_call_root_id(scope.app_id, message_id)
    parent = replace(
        scope,
        conversation_id=conv_id,
        root_run_id=root,
        parent_run_id=root,
        principal_kind=PrincipalKind.END_USER,
        principal_id=sender,
    )
    with logs.sessions.begin() as session:
        session.add(make_app(app_id=scope.app_id, tenant_id=scope.tenant_id, mode=AppMode.AGENT))
        session.add(make_end_user(end_user_id=sender, app_id=scope.app_id, tenant_id=scope.tenant_id))
        session.add(
            make_conversation(
                app_id=scope.app_id,
                conversation_id=conv_id,
                mode=AppMode.AGENT,
                inputs={},
                from_source=ConversationFromSource.API,
                from_end_user_id=sender,
            )
        )
        for mid in (message_id, other_id):
            session.add(
                make_message(
                    message_id=mid,
                    app_id=scope.app_id,
                    conversation_id=conv_id,
                    inputs={},
                    message={},
                    query="hello",
                    answer="answer",
                    from_source=ConversationFromSource.API,
                    from_end_user_id=sender,
                )
            )
    logs.writer.register_parent(
        ParentRegistration(parent, naive_utc_now() + timedelta(minutes=2), source_message_id=message_id)
    )
    call = logs.writer.admit(
        parent, AdmissionRequest(_id(), configured_target, {"token": "secret-value", "task": "check"})
    )
    permit = logs.writer.dispatch(parent, call.call_id)
    assert permit is not None
    logs.writer.record_started(parent, call.call_id, permit.dispatch_token, _id())
    logs.writer.append_supplement(parent, call.call_id, "extra", "also check dates")
    for index, fragment in enumerate(("Output?ticket=private", "suffix", " done"), 1):
        logs.writer.append_native_progress(parent, call.call_id, permit.dispatch_token, ((f"{index}-0", fragment),))
    logs.writer.finish_call(
        parent,
        call.call_id,
        permit.dispatch_token,
        TerminalResult("ok", CallStatus.SUCCEEDED, "Output?ticket=privatesuffix done"),
    )

    def read(*, web: bool = True) -> dict[str, list[str]]:
        page = MessageRepository(session_factory=logs.sessions).get_message_page(
            app_id=scope.app_id,
            app_owner_tenant_id=scope.tenant_id,
            actor=MessageEndUser(sender, is_web_app=web),
            conversation_id=conv_id,
            first_id=None,
            limit=10,
            installed_app=None,
        )
        data = WebMessageInfiniteScrollPagination.model_validate(
            MessagePage(limit=page.limit, has_more=page.has_more, data=tuple(src.record for src in page.data)),
            from_attributes=True,
        )
        encoded = data.model_dump_json()
        assert "secret-value" not in encoded
        assert "suffix" not in encoded
        assert "_native_log" not in encoded
        for item in data.data:
            for entry in item.agent_calls:
                assert entry.output == "Output?ticket=[redacted] done"
                assert [m.payload for m in entry.messages[1:]] == [
                    {"text": "Output?ticket=[redacted]"},
                    {"text": ""},
                    {"text": " done"},
                ]
        assert permit.dispatch_token not in encoded
        assert "internal_trace" not in encoded
        return {item.id: [entry.call_id for entry in item.agent_calls] for item in data.data}

    assert read() == {message_id: [call.call_id], other_id: []}
    # Before rolling projection was introduced, the suffix survived in the next stored delta.
    with logs.sessions.begin() as session:
        for event in session.scalars(select(AgentCallMessage).where(AgentCallMessage.call_id == call.call_id)):
            event.log_payload = sanitize_log_payload(event.payload)
    assert read() == {message_id: [call.call_id], other_id: []}
    assert read(web=False) == {message_id: [], other_id: []}
    with logs.sessions.begin() as session:
        session.get_one(AgentCallParentRun, root).principal_id = _id()
    assert read() == {message_id: [], other_id: []}


# spec: agent-v2-conversation-runtime/explain-stopped-executions-in-history
def test_stop_display_keeps_partial_work_and_distinguishes_an_unconfirmed_request(logs: _Logs) -> None:
    """An issued stop cannot overwrite the pending call or a partial business answer."""
    call_id = logs.start()
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    logs.writer.record_started(logs.scope, call_id, permit.dispatch_token, _id())
    logs.writer.close_parent(logs.scope)
    assert logs.reader.detail(logs.scope, call_id).status_message is None
    logs.writer.finish_call(
        logs.scope,
        call_id,
        permit.dispatch_token,
        TerminalResult("done", CallStatus.STOPPED, reason="native_cancelled", confirmation_source="native_run_event"),
    )
    detail = logs.reader.detail(logs.scope, call_id)
    assert detail.status_message == "Stopped because the parent run ended."
    assert detail.status == CallLogStatus.STOPPED
    message = make_message(query="task", answer="partial", inputs={}, message={})
    message.message_metadata = json.dumps({"agent_stop_requested": True})
    view = AgentObservabilityQueries._webapp_message(message, (), ())
    assert view.answer == "partial"
    assert view.status != "stopped"
    assert view.error is not None
    assert "requested" in view.error
    message.message_metadata = json.dumps({"agent_stop_confirmed": True})
    view = AgentObservabilityQueries._webapp_message(message, (), ())
    assert view.status == "stopped"
    assert view.answer == "partial"
    for code, expected in (("native_run_stopped", "stopped"), ("native_run_failed", "failed")):
        message.message_metadata = "{}"
        message.error = code
        message.answer = ""
        view = AgentObservabilityQueries._webapp_message(message, (), ())
        assert view.status == expected
        assert view.error is not None
        assert expected in view.error
        assert code not in view.error


def test_malformed_external_actions_cannot_expose_authorization_data(logs: _Logs) -> None:
    call_id = logs.start(target=Target(TargetKind.EXTERNAL, _id()))
    permit = logs.writer.dispatch(logs.scope, call_id)
    assert permit is not None
    with logs.sessions.begin() as session:
        for sequence, kind in enumerate(("input_unavailable", "authorization_required"), 1):
            session.add(
                AgentCallMessage(
                    id=_id(),
                    tenant_id=logs.scope.tenant_id,
                    call_id=call_id,
                    sequence=sequence,
                    message_key=f"provider-action-{sequence}",
                    message_key_digest=_id(),
                    fingerprint=_id(),
                    kind=MessageKind.NEEDS_INPUT.value,
                    payload={
                        "kind": kind,
                        "question": "Please help",
                        "path_available": "true",
                        "authorization_url": "https://provider.example/private-metadata",
                    },
                )
            )
    read = logs.reader.detail(logs.scope, call_id)
    assert read.status_details.authorization is None
    assert read.messages[0].type == CallLogMessageType.INPUT_UNAVAILABLE
    assert read.messages[0].payload == {"kind": "input_unavailable", "question": "Please help"}
    assert read.messages[1].type == CallLogMessageType.NEEDS_INPUT
    assert "private-metadata" not in read.model_dump_json()
