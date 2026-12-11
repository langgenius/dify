"""Regression unit tests for PR #47716 P0/P1 fixes and BYOA Monitoring inclusion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from dify_agent.protocol import PydanticAIStreamRunEvent, RunEventsResponse, RunSucceededEvent, RunSucceededEventData
from dify_agent.protocol.knowledge_fs import KnowledgeFsBinding
from dify_agent.protocol.snapshot import SessionSnapshot
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from clients.agent_backend import (
    AgentBackendAgentAppRunInput,
    AgentBackendModelConfig,
    AgentBackendRunRequestBuilder,
)
from core.app.entities.app_invoke_entities import InvokeFrom
from models.agent import (
    AgentConfigVersionKind,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from models.base import TypeBase
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.scheduling import acquire_dispatch_capacity
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchInput,
    InvalidAgentCallError,
    JsonValue,
    MessageKind,
    OutputFormat,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    coerce_structured_output,
    native_call_idempotency_key,
    output_format_instruction,
)
from services.agent_calls.log_privacy import log_reason, sanitize_log_payload
from services.agent_calls.native_execution import NativeAgentCallWorker, NativePoll, NativeTerminal, _terminal
from services.agent_calls.scheduling import CallWork, DispatchLimits, ObservationLease
from services.agent_calls.service import AgentCallService
from services.external_agents.contracts import ExternalOrigin
from services.external_agents.observability import InvocationMetric, aggregate_metrics


def _id() -> str:
    return str(uuid4())


def _sqlite_sessions() -> sessionmaker[Session]:
    engine = create_engine("sqlite:///:memory:")
    TypeBase.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# P0-4: Structured output coercion & instruction
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fmt", "raw", "expected"),
    [
        (OutputFormat.JSON_OBJECT, '{"ok": true, "score": 42}', {"ok": True, "score": 42}),
        (OutputFormat.JSON_OBJECT, '```json\n{"a": 1}\n```', {"a": 1}),
        (OutputFormat.JSON_ARRAY, "[1, 2, 3]", [1, 2, 3]),
        (OutputFormat.NUMBER, "42.5", 42.5),
        (OutputFormat.BOOLEAN, "true", True),
        # Invalid type / malformed / non-finite remain untouched so ledger marks output_format_invalid
        (OutputFormat.JSON_OBJECT, "[1, 2]", "[1, 2]"),
        (OutputFormat.JSON_OBJECT, "plain text", "plain text"),
        (OutputFormat.NUMBER, "true", "true"),
        (OutputFormat.NUMBER, "NaN", "NaN"),
        (OutputFormat.NUMBER, "Infinity", "Infinity"),
        (OutputFormat.TEXT, '{"ok": true}', '{"ok": true}'),
    ],
)
def test_coerce_structured_output_and_terminal_projection(fmt: OutputFormat, raw: str, expected: object) -> None:
    assert coerce_structured_output(raw, fmt) == expected
    event = RunSucceededEvent(
        id="evt-1",
        run_id=_id(),
        data=RunSucceededEventData(output=raw, session_snapshot=SessionSnapshot(layers={})),
    )
    result = _terminal(event, expected_output_format=fmt)
    assert result.output_data == expected


def test_output_format_instruction_only_for_non_text() -> None:
    assert output_format_instruction(None) is None
    assert output_format_instruction(OutputFormat.TEXT) is None
    for fmt in (OutputFormat.JSON_OBJECT, OutputFormat.JSON_ARRAY, OutputFormat.NUMBER, OutputFormat.BOOLEAN):
        instruction = output_format_instruction(fmt)
        assert instruction is not None
        assert "Output format requirement" in instruction


# ---------------------------------------------------------------------------
# P0-5: Temporary sub-agent with KnowledgeFS includes shell & temporary key
# ---------------------------------------------------------------------------
def test_temporary_request_with_knowledge_fs_includes_shell() -> None:
    req = AgentBackendRunRequestBuilder().build_for_agent_app(
        AgentBackendAgentAppRunInput(
            model=AgentBackendModelConfig(
                plugin_id="langgenius/openai",
                model_provider="langgenius/openai/openai",
                model="gpt-4o-mini",
                model_settings={},
                context_window_tokens=32000,
                supported_modalities=[],
            ),
            execution_context=DifyExecutionContextLayerConfig.model_validate(
                {
                    "tenant_id": _id(),
                    "app_id": _id(),
                    "user_id": _id(),
                    "user_from": "account",
                    "invoke_from": InvokeFrom.DEBUGGER.value,
                    "agent_id": _id(),
                    "conversation_id": _id(),
                    "agent_mode": "agent_app",
                }
            ),
            backend_binding_ref="binding-ref",
            agent_soul_prompt="Complete only the assigned task.",
            user_prompt="Analyze knowledge",
            knowledge_fs=DifyKnowledgeFsLayerConfig(
                spaces=[KnowledgeFsBinding(id="kb-1", control_space_id=_id(), name="KB")]
            ),
            include_shell=True,
            shell_config=DifyShellLayerConfig(output_directory=f"outputs/{_id()}"),
            idempotency_key=native_call_idempotency_key(TargetKind.TEMPORARY, "call-1"),
        )
    )
    layer_names = [layer.name for layer in req.composition.layers]
    assert "shell" in layer_names
    assert "knowledge_fs" in layer_names
    assert req.idempotency_key == "agent-call-temporary:call-1"


# ---------------------------------------------------------------------------
# P0-6: Native child & nested Temporary Workspace retirement
# ---------------------------------------------------------------------------
def test_retire_workflow_run_cascades_to_native_child_and_nested_temporary_workspaces() -> None:
    sessions = _sqlite_sessions()
    tenant_id = _id()
    root_app_id = _id()
    child_app_id = _id()
    wf_run_id = _id()
    parent_run_id = _id()
    native_ctx_id = _id()
    nested_temp_ctx_id = _id()
    unrelated_ctx_id = _id()

    with sessions.begin() as session:
        root_parent = AgentCallParentRun(
            id=parent_run_id,
            tenant_id=tenant_id,
            app_id=root_app_id,
            root_run_id=wf_run_id,
            parent_agent_id=_id(),
            principal_kind=PrincipalKind.ACCOUNT.value,
            principal_id=_id(),
            surface=ParentSurface.WORKFLOW.value,
            deadline_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10),
            workflow_run_id=wf_run_id,
            parent_node_execution_id=_id(),
            parent_call_id=None,
        )
        native_ctx = AgentCallContext(
            id=native_ctx_id,
            tenant_id=tenant_id,
            app_id=root_app_id,
            parent_agent_id=root_parent.parent_agent_id,
            principal_kind=PrincipalKind.ACCOUNT.value,
            principal_id=root_parent.principal_id,
            surface=ParentSurface.WORKFLOW.value,
            target_kind=TargetKind.DIFY.value,
            target_id=_id(),
            workflow_run_id=wf_run_id,
        )
        # Nested Temporary context created by Native child B (belongs to child_app_id, AGENT_APP surface!)
        nested_temp_ctx = AgentCallContext(
            id=nested_temp_ctx_id,
            tenant_id=tenant_id,
            app_id=child_app_id,
            parent_agent_id=native_ctx.target_id,
            principal_kind=PrincipalKind.ACCOUNT.value,
            principal_id=root_parent.principal_id,
            surface=ParentSurface.AGENT_APP.value,
            target_kind=TargetKind.TEMPORARY.value,
            target_id=_id(),
            conversation_id=native_ctx_id,
        )
        native_call = AgentCall(
            id=_id(),
            tenant_id=tenant_id,
            parent_run_id=parent_run_id,
            root_run_id=wf_run_id,
            target_kind=TargetKind.DIFY.value,
            target_id=native_ctx.target_id,
            idempotency_digest="a" * 64,
            request_fingerprint="b" * 64,
            status=CallStatus.SUCCEEDED.value,
            context_id=native_ctx_id,
        )
        nested_call = AgentCall(
            id=_id(),
            tenant_id=tenant_id,
            parent_run_id=native_call.id,
            root_run_id=wf_run_id,
            target_kind=TargetKind.TEMPORARY.value,
            target_id=nested_temp_ctx.target_id,
            idempotency_digest="c" * 64,
            request_fingerprint="d" * 64,
            status=CallStatus.SUCCEEDED.value,
            context_id=nested_temp_ctx_id,
        )

        def make_ws(ws_id: str, app_id: str, owner_type: AgentWorkspaceOwnerType, owner_id: str) -> AgentWorkspace:
            return AgentWorkspace(
                id=ws_id,
                tenant_id=tenant_id,
                app_id=app_id,
                owner_type=owner_type,
                owner_id=owner_id,
                owner_scope_key=f"{app_id}:{owner_type.value}:{owner_id}",
                backend_workspace_ref=f"ws-ref-{ws_id}",
                status=AgentWorkingResourceStatus.ACTIVE,
                active_guard=1,
            )

        ws_root = make_ws(_id(), root_app_id, AgentWorkspaceOwnerType.WORKFLOW_RUN, wf_run_id)
        ws_native = make_ws(_id(), child_app_id, AgentWorkspaceOwnerType.CONVERSATION, native_ctx_id)
        ws_nested_temp = make_ws(_id(), child_app_id, AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT, nested_temp_ctx_id)
        ws_unrelated = make_ws(_id(), child_app_id, AgentWorkspaceOwnerType.CONVERSATION, unrelated_ctx_id)

        session.add_all(
            [
                root_parent,
                native_ctx,
                nested_temp_ctx,
                native_call,
                nested_call,
                ws_root,
                ws_native,
                ws_nested_temp,
                ws_unrelated,
            ]
        )
        session.flush()
        for ws in (ws_root, ws_native, ws_nested_temp, ws_unrelated):
            session.add(
                AgentWorkspaceBinding(
                    id=_id(),
                    tenant_id=tenant_id,
                    app_id=ws.app_id,
                    workspace_id=ws.id,
                    agent_id=_id(),
                    agent_config_version_id=_id(),
                    agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
                    backend_binding_ref=f"ref-{ws.id}",
                    status=AgentWorkingResourceStatus.ACTIVE,
                )
            )

    with sessions.begin() as session:
        repo = AgentWorkspaceRepository(session=session)
        retired = set(repo.retire_workflow_run(tenant_id=tenant_id, app_id=root_app_id, workflow_run_id=wf_run_id))

    assert retired == {ws_root.id, ws_native.id, ws_nested_temp.id}
    with sessions() as session:
        assert session.get_one(AgentWorkspace, ws_native.id).status == AgentWorkingResourceStatus.RETIRED
        assert session.get_one(AgentWorkspace, ws_nested_temp.id).status == AgentWorkingResourceStatus.RETIRED
        assert session.get_one(AgentWorkspace, ws_unrelated.id).status == AgentWorkingResourceStatus.ACTIVE


# ---------------------------------------------------------------------------
# User Decision #2: BYOA Monitoring includes ExternalOrigin.AGENT_CALL
# ---------------------------------------------------------------------------
def test_byoa_monitoring_aggregate_includes_agent_call_and_excludes_test() -> None:
    t0 = datetime(2026, 12, 8, 10, 0, 0)
    rows = [
        InvocationMetric("inv-prod", "app-1", "production", t0, t0, t0 + timedelta(seconds=2), 100),
        InvocationMetric("inv-call", "app-1", ExternalOrigin.AGENT_CALL, t0, t0, t0 + timedelta(seconds=4), 200),
        InvocationMetric("inv-test", "app-1", "test", t0, t0, t0 + timedelta(seconds=10), 999),
    ]
    values = aggregate_metrics(rows)
    assert values.calls == 2
    assert values.reported_tokens == 300
    assert values.average_call_duration == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# P1-11: Log privacy redaction closes query token / secret_key / URL userinfo gaps
# ---------------------------------------------------------------------------
def test_log_privacy_redacts_query_tokens_secret_keys_and_url_userinfo() -> None:
    payload: dict[str, JsonValue] = {
        "note": (
            "fetch https://alice:topsecretpass@example.com/path?token=supersecret123 "
            "secret_key=mysecret123 x_api_key=sk-67890"
        )
    }
    redacted = sanitize_log_payload(payload)
    assert isinstance(redacted, dict)
    text = str(redacted["note"])
    assert "topsecretpass" not in text
    assert "supersecret123" not in text
    assert "mysecret123" not in text
    assert "sk-67890" not in text
    assert "[redacted]" in text


# ---------------------------------------------------------------------------
# P1-14: Parallel fan-out across free slots does not head-of-line block
# ---------------------------------------------------------------------------
def test_scheduling_grants_parallel_fanout_and_isolates_external_lane() -> None:
    sessions = _sqlite_sessions()
    repo = SqlAlchemyAgentCallRepository(sessions)
    now = datetime.now(UTC).replace(tzinfo=None)
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=_id(),
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=ParentSurface.AGENT_APP,
        conversation_id=_id(),
    )
    repo.register_parent(ParentRegistration(scope, now + timedelta(minutes=10)))
    decision = PolicyDecision(True, _id())
    ext_req = AdmissionRequest("k-ext", Target(TargetKind.EXTERNAL, _id()), "ext")
    ext_id = repo.admit(scope, ext_req, decision, now).call_id
    c1 = repo.admit(
        scope, AdmissionRequest("k-1", Target(TargetKind.DIFY, _id()), "one"), decision, now + timedelta(seconds=1)
    ).call_id
    c2 = repo.admit(
        scope, AdmissionRequest("k-2", Target(TargetKind.DIFY, _id()), "two"), decision, now + timedelta(seconds=2)
    ).call_id

    limits = DispatchLimits(
        concurrent_slots=2,
        runnable_kinds=frozenset({TargetKind.DIFY, TargetKind.TEMPORARY, TargetKind.EXTERNAL}),
    )
    with sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, scope.parent_run_id)
        call_2 = session.get_one(AgentCall, c2)
        # Even though ext_id (External) and c1 (DIFY) are earlier QUEUED, there are 2 free slots
        # and only 1 earlier queued DIFY call (c1), so c2 must be granted immediately without 5s stall!
        assert acquire_dispatch_capacity(
            session,
            parent,
            call_2,
            limits,
            now + timedelta(seconds=3),
            submission_lease=timedelta(seconds=120),
            retry_interval=timedelta(seconds=5),
        )
        assert ext_id != c1


# ---------------------------------------------------------------------------
# P1-15: Native observation releases lease on exception and coalesces deltas
# ---------------------------------------------------------------------------
class _AllowAllPolicy:
    def __init__(self) -> None:
        self._snapshot_id = _id()

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        del scope, request
        return PolicyDecision(allowed=True, snapshot_id=pinned_snapshot_id or self._snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        del scope
        return PolicyDecision(allowed=True, snapshot_id=queued.pinned_snapshot_id or self._snapshot_id)


class _FakeScheduling:
    def __init__(self, lease: ObservationLease) -> None:
        self._lease = lease
        self.finished: list[tuple[ObservationLease, str, bool]] = []

    def due(self, now: datetime) -> tuple[str, ...]:
        del now
        return ()

    def reserve_submission_lookup(self, call_id: str, now: datetime) -> bool:
        del call_id, now
        return False

    def claim_observation(self, call_id: str, now: datetime) -> ObservationLease | None:
        del call_id, now
        return self._lease

    def finish_observation(
        self, lease: ObservationLease, now: datetime, *, cursor: str, retry_immediately: bool
    ) -> None:
        del now
        self.finished.append((lease, cursor, retry_immediately))


class _FakeWork:
    def __init__(self, result: CallWork | Exception) -> None:
        self._result = result

    def get_native_work(self, call_id: str) -> CallWork | None:
        del call_id
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _FakeRuntime:
    def start(self, attempt: DispatchInput) -> str:
        del attempt
        raise AssertionError("not expected")

    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None:
        del attempt, event
        raise AssertionError("not expected")


class _FakeEvents:
    def __init__(self, response: RunEventsResponse | None = None) -> None:
        self._response = response

    def read(self, execution_ref: str, *, after: str) -> RunEventsResponse:
        del execution_ref
        assert after
        assert self._response is not None
        return self._response

    def request_stop(self, execution_ref: str) -> bool:
        del execution_ref
        return False


def test_native_observe_releases_lease_on_error_and_coalesces_progress_deltas() -> None:
    sessions = _sqlite_sessions()
    repo = SqlAlchemyAgentCallRepository(sessions)
    calls = AgentCallService(repository=repo, policy=_AllowAllPolicy())
    now = datetime.now(UTC).replace(tzinfo=None)
    scope = ParentScope(_id(), _id(), _id(), _id(), _id(), PrincipalKind.ACCOUNT, _id(), ParentSurface.AGENT_APP, _id())
    calls.register_parent(ParentRegistration(scope, now + timedelta(minutes=5)))
    admitted = calls.admit(scope, AdmissionRequest("k-obs", Target(TargetKind.DIFY, _id()), "task"))
    permit = calls.dispatch(scope, admitted.call_id)
    assert permit is not None
    run_id = _id()
    calls.record_started(scope, admitted.call_id, permit.dispatch_token, run_id)

    lease = ObservationLease(call_id=admitted.call_id, token="tok", cursor="0-0", stop_sent=False)
    scheduling = _FakeScheduling(lease)
    worker = NativeAgentCallWorker(
        calls=calls,
        work=_FakeWork(RuntimeError("transient db error")),
        runtime=_FakeRuntime(),
        events=_FakeEvents(),
        scheduling=scheduling,
    )
    with pytest.raises(RuntimeError, match="transient db error"):
        worker.observe(NativePoll(admitted.call_id))
    assert scheduling.finished == [(lease, "0-0", False)]

    # Coalescing multiple streaming deltas in one page into a single persisted PROGRESS message
    events = _FakeEvents(
        RunEventsResponse(
            run_id=run_id,
            events=[
                PydanticAIStreamRunEvent(
                    id="1-0",
                    run_id=run_id,
                    data={
                        "event_kind": "part_delta",
                        "index": 0,
                        "delta": {"part_delta_kind": "text", "content_delta": "Hello "},
                    },
                    agent_message_delta="Hello ",
                ),
                PydanticAIStreamRunEvent(
                    id="2-0",
                    run_id=run_id,
                    data={
                        "event_kind": "part_delta",
                        "index": 0,
                        "delta": {"part_delta_kind": "text", "content_delta": "world!"},
                    },
                    agent_message_delta="world!",
                ),
            ],
            next_cursor="2-0",
        )
    )
    worker2 = NativeAgentCallWorker(
        calls=calls,
        work=_FakeWork(
            CallWork(
                scope,
                CallStatus.RUNNING,
                permit.dispatch_token,
                run_id,
                TargetKind.DIFY,
                now + timedelta(minutes=5),
                None,
            )
        ),
        runtime=_FakeRuntime(),
        events=events,
    )
    worker2.observe(NativePoll(admitted.call_id))
    messages = calls.list_messages(scope, admitted.call_id)
    progress = [m for m in messages if m.kind == MessageKind.PROGRESS]
    assert len(progress) == 1
    assert progress[0].payload == {"text": "Hello world!"}


# ---------------------------------------------------------------------------
# P1-7: Single-step Workflow node debug (workflow_run_id=None) registers cleanly
# ---------------------------------------------------------------------------
def test_register_parent_allows_single_step_workflow_debug_without_workflow_run_id() -> None:
    sessions = _sqlite_sessions()
    repo = SqlAlchemyAgentCallRepository(sessions)
    calls = AgentCallService(repository=repo, policy=_AllowAllPolicy())
    now = datetime.now(UTC).replace(tzinfo=None)
    node_exec_id = _id()

    # Single-step debug: root_run_id == parent_node_execution_id and workflow_run_id is None
    debug_scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=node_exec_id,
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=None,
        parent_node_execution_id=node_exec_id,
    )
    calls.register_parent(ParentRegistration(debug_scope, now + timedelta(minutes=5)))
    admitted = calls.admit(debug_scope, AdmissionRequest("k-dbg", Target(TargetKind.DIFY, _id()), "debug"))
    permit = calls.dispatch(debug_scope, admitted.call_id)
    assert permit is not None

    # Mismatched root_run_id without workflow_run_id must still be rejected
    bad_scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=_id(),
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=None,
        parent_node_execution_id=_id(),
    )
    with pytest.raises(InvalidAgentCallError, match="invalid_parent_surface"):
        calls.register_parent(ParentRegistration(bad_scope, now + timedelta(minutes=5)))


def test_contracts_and_log_privacy_edge_branches() -> None:
    with pytest.raises(ValueError, match="External Calls do not use native admissions"):
        native_call_idempotency_key(TargetKind.EXTERNAL, _id())

    assert coerce_structured_output("   ", OutputFormat.JSON_OBJECT) == "   "
    assert coerce_structured_output("false", OutputFormat.BOOLEAN) is False
    assert coerce_structured_output("123", OutputFormat.BOOLEAN) == "123"
    assert coerce_structured_output('{"x": 1}', None) == '{"x": 1}'

    # log_privacy: nested JSON string, malformed JSON string, lists, depth truncation, non-finite float, reasons
    assert sanitize_log_payload('{"api_key": "secret-1", "ok": 1}') == '{"api_key": "[redacted]", "ok": 1}'
    assert sanitize_log_payload("{not json token=abc123}") == "{not json token=[redacted]}"
    assert sanitize_log_payload(["https://user:pass@example.com/a", float("nan"), 1]) == [
        "https://user:[redacted]@example.com/a",
        None,
        1,
    ]
    deep: JsonValue = "leaf"
    for _ in range(15):
        deep = {"n": deep}
    sanitized_deep = sanitize_log_payload(deep)
    assert "[truncated]" in str(sanitized_deep)
    assert log_reason(None) is None
    assert log_reason("native_execution_failed") == "native_execution_failed"
    assert log_reason("Unsafe provider text!") == "execution_reason_unavailable"
