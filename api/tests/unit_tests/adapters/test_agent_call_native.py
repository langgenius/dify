"""Native request transport and durable context isolation, without claiming model execution."""

import json
from collections.abc import Callable, Generator
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import override
from uuid import UUID, uuid4

import httpx
import pytest
from dify_agent.client import Client
from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.layers.history import State as HistoryState
from dify_agent.protocol import (
    AgentRunUsage,
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    CreateRunRequest,
    DestroyExecutionBindingRequest,
    RunCancelledEvent,
    RunCancelledEventData,
    RunComposition,
    RunEventsResponse,
    RunFailedEvent,
    RunFailedEventData,
    RunLayerSpec,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import JsonValue
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy import Engine, func, literal, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from adapters.agent_call_launch import AgentCallLaunchGateway
from adapters.agent_call_material_access import RuntimeCallMaterialAccess
from adapters.agent_call_native import NativeAgentCallAdapter
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from clients.agent_backend.client import DifyAgentBackendRunClient
from core.app.apps.agent_app.runtime_request_builder import (
    AgentAppRuntimeBuildContext,
    AgentAppRuntimeRequest,
    AgentAppRuntimeRequestBuilder,
)
from core.app.file_access.scope import get_current_file_access_scope
from extensions.application_services import native_agent_calls
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
)
from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource, CreatorUserRole
from models.model import App, AppMode, AppModelConfig, Conversation, Message
from repositories.agent.agent_observability_repository import AgentLogQueryParams, AgentObservabilityQueries
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent.prompt_mentions import expand_prompt_mentions
from services.agent_call_targets.contracts import RuntimeTargetAccess
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchInput,
    ParentCallConfig,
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
from services.agent_calls.log_privacy import call_task_title
from services.agent_calls.native_execution import NativeChildUnavailableError, NativeObservationUnavailableError
from services.agent_calls.ports import AgentCallPolicy
from services.agent_calls.runtime_policy import RuntimeAgentCallPolicy
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.model_factories import make_upload_file


def _id() -> str:
    return str(uuid4())


def _soul(label: str, *, child: str | None = None) -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "model": {"plugin_id": "child-model-provider", "model_provider": "own-provider", "model": label},
            "prompt": {
                "system_prompt": "Own policy"
                + (f" [§agent:{child}:Old child label§] [§skill:own:Own skill§]" if child else "")
            },
            "call_agents": [{"agent_id": child, "kind": "dify"}] if child else [],
        }
    )


class _Policy(AgentCallPolicy, RuntimeTargetAccess):
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions
        self.denied: str | None = None

    @override
    def can_use(self, scope: ParentScope, target: Target) -> bool:
        return bool(scope.principal_id)

    def can_run_parent(self, scope: ParentScope) -> bool:
        return bool(scope.principal_id)

    @override
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        return self.check_dispatch(
            scope, QueuedCall("fixture", request.target, request.material_ids, pinned_snapshot_id)
        )

    @override
    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        if self.denied is not None:
            return PolicyDecision(False, reason=self.denied)
        with self.sessions() as session:
            agent = session.get(Agent, queued.target.id)
            if agent is None or agent.tenant_id != scope.tenant_id or agent.status != AgentStatus.ACTIVE:
                return PolicyDecision(False, reason="deleted")
            return PolicyDecision(True, queued.pinned_snapshot_id or agent.active_config_snapshot_id)


class _CaptureBuilder(AgentAppRuntimeRequestBuilder):
    """Replace model/provider setup only; adapter and public SDK transports remain real."""

    def __init__(self) -> None:
        super().__init__()
        self.contexts: list[AgentAppRuntimeBuildContext] = []
        self.prepared: list[AgentAppRuntimeRequest] = []
        self.before_build: Callable[[], None] | None = None

    @override
    def build(self, context: AgentAppRuntimeBuildContext) -> AgentAppRuntimeRequest:
        self.contexts.append(context)
        scope = get_current_file_access_scope()
        assert scope is not None
        assert scope.tenant_id == context.dify_context.tenant_id
        assert scope.user_id == context.dify_context.user_id
        if self.before_build is not None:
            self.before_build()
        launch = context.prepare_child_delegation(None) if context.prepare_child_delegation is not None else None
        prefix = context.agent_soul.prompt.system_prompt
        if launch is not None:
            prefix = expand_prompt_mentions(prefix, launch.mention_resolver(lambda _mention: None))
        request = CreateRunRequest(
            composition=RunComposition(
                layers=[
                    RunLayerSpec(
                        name="llm", config={"plugin_id": "fixture", "model_provider": "fixture", "model": "fixture"}
                    ),
                    RunLayerSpec(name="history"),
                    RunLayerSpec(name="agent_soul_prompt", config={"prefix": prefix}),
                    RunLayerSpec(name="agent_app_user_prompt", config={"user": context.user_query}),
                ]
            ),
            session_snapshot=context.session_snapshot,
            metadata={"fixture": "no-model-execution"},
        )
        prepared = AgentAppRuntimeRequest(
            request=request,
            metadata={},
            binding_id=context.binding_id,
            delegation=launch,
        )
        if launch is not None:
            request.composition.layers.append(launch.layer)
        self.prepared.append(prepared)
        return prepared


@dataclass
class _Native:
    sessions: sessionmaker[Session]
    calls: AgentCallService
    policy: _Policy
    adapter: NativeAgentCallAdapter
    builder: _CaptureBuilder
    scope: ParentScope
    target: Target
    snapshot_id: str
    app_id: str
    child_id: str
    wire_runs: list[CreateRunRequest]
    allocations: list[CreateExecutionBindingRequest]
    discarded: list[DestroyExecutionBindingRequest]
    before_allocation: list[Callable[[], None]]

    def attempt(
        self, *, previous: str | None = None, materials: tuple[str, ...] = (), task: str = "Explicit task"
    ) -> DispatchInput:
        receipt = self.calls.admit(
            self.scope, AdmissionRequest(_id(), self.target, {"task": task}, materials, previous)
        )
        permit = self.calls.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        return self.calls.get_dispatch(self.scope, receipt.call_id, permit.dispatch_token)

    def start(self, attempt: DispatchInput) -> tuple[str, DispatchInput]:
        run = self.adapter.start(attempt)
        self.calls.record_started(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token, run)
        return run, self.calls.get_dispatch(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token)


@pytest.fixture(params=list(PrincipalKind))
def native(sqlite_session_factory: sessionmaker[Session], request: pytest.FixtureRequest) -> Generator[_Native]:
    sessions, actor = sqlite_session_factory, _id()
    principal: PrincipalKind = request.param
    tenant, parent_app, parent_agent, child_app, target_id, grandchild = (_id() for _ in range(6))
    scope = ParentScope(
        tenant, parent_app, _id(), _id(), parent_agent, principal, actor, ParentSurface.AGENT_APP, conversation_id=_id()
    )
    with sessions.begin() as session:
        session.add_all(
            [
                App(
                    id=child_app,
                    tenant_id=tenant,
                    name="Own child App",
                    mode=AppMode.AGENT,
                    enable_api=False,
                    enable_site=False,
                ),
                Agent(
                    id=target_id,
                    tenant_id=tenant,
                    name="Child",
                    app_id=child_app,
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    active_config_has_model=True,
                ),
                Agent(
                    id=grandchild,
                    tenant_id=tenant,
                    name="Grandchild current Card",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    active_config_has_model=True,
                ),
                Conversation(
                    id=scope.conversation_id or _id(),
                    app_id=parent_app,
                    mode=AppMode.AGENT,
                    name="private-parent-history",
                    from_source=ConversationFromSource.API,
                    _inputs={"private": "parent-variable"},
                ),
            ]
        )
        session.flush()
        release = AgentConfigSnapshot(
            tenant_id=tenant, agent_id=target_id, version=7, config_snapshot=_soul("child-v7", child=grandchild)
        )
        grandchild_release = AgentConfigSnapshot(
            tenant_id=tenant, agent_id=grandchild, version=1, config_snapshot=_soul("grandchild")
        )
        session.add_all([release, grandchild_release])
        session.flush()
        session.get_one(Agent, target_id).active_config_snapshot_id = release.id
        session.get_one(Agent, grandchild).active_config_snapshot_id = grandchild_release.id
        snapshot_id = release.id
    repository, policy = SqlAlchemyAgentCallRepository(sessions), _Policy(sessions)
    calls = AgentCallService(repository, policy)
    calls.register_parent(
        ParentRegistration(
            scope,
            naive_utc_now() + timedelta(minutes=10),
            ParentCallConfig(_id(), frozenset({Target(TargetKind.DIFY, target_id)}), False),
        )
    )
    launches = AgentCallLaunchGateway(
        calls=calls,
        parents=AgentCallParentRuntime(calls),
        configurations=repository,
        registrations=AgentCallRuntimeRegistration(sessions),
        targets=RuntimeTargetResolver(store=SQLAlchemyAgentCallTargetStore(session_factory=sessions), access=policy),
        secret="fixture-private-launch-secret",
        app_timeout=120,
        workflow_timeout=120,
    )
    wire_runs: list[CreateRunRequest] = []
    allocations: list[CreateExecutionBindingRequest] = []
    discarded: list[DestroyExecutionBindingRequest] = []
    before_allocation: list[Callable[[], None]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer fixture-native-key"
        if request.url.path == "/execution-bindings":
            for check in before_allocation:
                check()
            allocation = CreateExecutionBindingRequest.model_validate_json(request.content)
            allocations.append(allocation)
            return httpx.Response(
                201,
                json=CreateExecutionBindingResponse(
                    binding_ref="binding-" + allocation.binding_id,
                    workspace_ref=allocation.existing_workspace_ref or "workspace-" + allocation.workspace_id,
                ).model_dump(mode="json"),
            )
        if request.url.path == "/execution-bindings/destroy":
            discarded.append(DestroyExecutionBindingRequest.model_validate_json(request.content))
            return httpx.Response(204)
        assert request.url.path == "/runs"
        wire_runs.append(CreateRunRequest.model_validate_json(request.content))
        return httpx.Response(201, json={"run_id": uuid4().hex, "status": "running"})

    with httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as http:
        sdk = Client(
            base_url="http://native-backend.test",
            headers={"Authorization": "Bearer fixture-native-key"},
            sync_http_client=http,
        )
        builder = _CaptureBuilder()
        adapter = NativeAgentCallAdapter(
            session_factory=sessions,
            client=DifyAgentBackendRunClient(sdk),
            allocate=sdk.create_execution_binding_sync,
            destroy=sdk.destroy_execution_binding_sync,
            launches=launches,
            policy=policy,
            calls=calls,
            request_builder=builder,
        )
        yield _Native(
            sessions,
            calls,
            policy,
            adapter,
            builder,
            scope,
            Target(TargetKind.DIFY, target_id),
            snapshot_id,
            child_app,
            grandchild,
            wire_runs,
            allocations,
            discarded,
            before_allocation,
        )


def _history(marker: str) -> SessionSnapshot:
    return SessionSnapshot(
        layers={
            "history": HistoryState(messages=[ModelRequest(parts=[UserPromptPart(content=marker)])]).model_dump(
                mode="json"
            )
        }
    )


def test_direct_roster_target_commits_hidden_app_before_allocation_and_keeps_original_actor(native: _Native) -> None:
    creator = _id()
    with native.sessions.begin() as session:
        agent = session.get_one(Agent, native.target.id)
        agent.app_id = agent.backing_app_id = None
        agent.created_by = creator
        app_count = session.scalar(select(func.count()).select_from(App))
        assert app_count is not None
    observed: list[str] = []

    def check_committed_app() -> None:
        # A separate connection must see the backing App before slow allocation.
        with native.sessions() as session:
            agent = session.get_one(Agent, native.target.id)
            assert agent.app_id is None
            assert agent.backing_app_id is not None
            app = session.get_one(App, agent.backing_app_id)
            assert app.tenant_id == native.scope.tenant_id
            assert app.mode == AppMode.AGENT
            assert not app.enable_api
            assert not app.enable_site
            assert app.created_by == app.maintainer == creator != native.scope.principal_id
            assert app.app_model_config_id is not None
            assert session.get_one(AppModelConfig, app.app_model_config_id).app_id == app.id
            assert agent.active_config_snapshot_id == native.snapshot_id
            observed.append(app.id)

    native.before_allocation.append(check_committed_app)
    native.adapter.start(native.attempt())
    native.adapter.start(native.attempt())
    first, second = native.builder.contexts
    assert first.dify_context.app_id == second.dify_context.app_id == observed[0] == observed[1]
    assert first.dify_context.user_id == second.dify_context.user_id == native.scope.principal_id
    assert first.agent_config_snapshot_id == second.agent_config_snapshot_id == native.snapshot_id
    assert first.conversation_id != second.conversation_id
    with native.sessions() as session:
        assert session.scalar(select(func.count()).select_from(App)) == app_count + 1


@pytest.mark.parametrize("unavailable", ["missing", "disabled"])
def test_existing_unavailable_runtime_app_is_never_replaced(native: _Native, unavailable: str) -> None:
    with native.sessions.begin() as session:
        agent = session.get_one(Agent, native.target.id)
        if unavailable == "missing":
            agent.app_id = _id()
        else:
            session.execute(update(App).where(App.id == native.app_id).values(status=literal("disabled")))
        existing_id = agent.app_id
        app_count = session.scalar(select(func.count()).select_from(App))
    with pytest.raises(NativeChildUnavailableError, match="native_app_unavailable"):
        native.adapter.start(native.attempt())
    assert not native.allocations
    assert not native.wire_runs
    with native.sessions() as session:
        agent = session.get_one(Agent, native.target.id)
        assert agent.app_id == existing_id
        assert agent.backing_app_id is None
        assert session.scalar(select(func.count()).select_from(App)) == app_count


def test_real_sdk_request_uses_own_pinned_resources_explicit_inputs_and_private_child_channel(native: _Native) -> None:
    with native.sessions.begin() as session:
        upload = make_upload_file(
            tenant_id=native.scope.tenant_id,
            created_by=native.scope.principal_id,
            created_by_role=CreatorUserRole.ACCOUNT
            if native.scope.principal_kind == PrincipalKind.ACCOUNT
            else CreatorUserRole.END_USER,
        )
        session.add(upload)
        session.flush()
        material_id = upload.id
        parent = session.get_one(AgentCallParentRun, native.scope.parent_run_id)
        assert isinstance(parent.config, dict)
        parent.config = {**parent.config, "granted_upload_ids": [material_id]}
    attempt = native.attempt(materials=(material_id,))
    run = native.adapter.start(attempt)
    assert len(run) == 32
    assert len(native.wire_runs) == 1
    assert len(native.allocations) == 1
    context = native.builder.contexts[0]
    assert context.agent_id == native.target.id
    assert context.agent_config_snapshot_id == native.snapshot_id
    assert context.agent_soul.model is not None
    assert context.agent_soul.model.model == "child-v7"
    assert context.dify_context.app_id == native.app_id != native.scope.app_id
    assert context.dify_context.user_id == native.scope.principal_id
    assert context.session_snapshot is None
    assert context.inputs == {"task": "Explicit task"}
    assert context.conversation_id == attempt.permit.context_id != native.scope.conversation_id
    assert len(context.files) == 1
    assert context.files[0].filename == "test.txt"
    assert "[§skill:own:Own skill§]" in context.agent_soul.prompt.system_prompt
    wire = native.wire_runs[0]
    prompt = next(layer for layer in wire.composition.layers if layer.name == "agent_soul_prompt")
    assert "call_agent selector=" + native.child_id in str(prompt.config["prefix"])
    assert wire.idempotency_key == f"agent-call-native:{attempt.permit.call_id}"
    assert "private-parent-history" not in wire.model_dump_json()
    assert "parent-variable" not in wire.model_dump_json()
    child = next(layer for layer in wire.composition.layers if layer.name == "agent_call_child")
    assert child.config == {"call_id": attempt.permit.call_id, "dispatch_token": attempt.permit.dispatch_token}
    assert attempt.permit.dispatch_token not in json.dumps(native.builder.prepared[0].redacted_request)
    with native.sessions() as session:
        conversation = session.get_one(Conversation, context.conversation_id)
        binding = session.get_one(AgentWorkspaceBinding, context.binding_id)
        assert conversation.agent_workspace_binding_id == binding.id
        assert binding.agent_id == native.target.id
        assert binding.agent_config_version_id == native.snapshot_id


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  Delivery check\r\nsecond line  ", "Delivery check"),
        ("\n \n 检查交期\u2028下一行", "检查交期"),
        ({"task": "检查附件", "customer": "do not show"}, "检查附件"),
        ('{"task":"检查附件","customer":"do not show"}', "检查附件"),
        ({"task": "API_KEY=example-secret\nDetails"}, "API_KEY=[redacted]"),
        ({"task": " \r\n\t"}, ""),
        ({"private": "no task"}, ""),
        ({"task": None}, ""),
        (None, ""),
        ([], ""),
    ],
)
def test_call_task_title_only_exposes_the_first_safe_task_line(value: JsonValue, expected: str) -> None:
    assert call_task_title(value) == expected


# spec: agent-v2-conversation-runtime/keep-the-original-task-title-across-follow-ups
@pytest.mark.parametrize("workflow", [False, True])
def test_delegated_titles_preserve_long_lines_and_ignore_private_inputs(native: _Native, workflow: bool) -> None:
    if workflow:
        native = _workflow_parent(native)
    title = "交付日期 📦" * 60
    run, attempt = native.start(native.attempt(task=f"{title}\r\nprivate second line"))
    native.adapter.record_terminal(
        attempt,
        RunSucceededEvent(
            id="1-0", run_id=run, data=RunSucceededEventData(output="ok", session_snapshot=_history("ok"))
        ),
    )
    with native.sessions.begin() as session:
        stored = session.get_one(Conversation, attempt.permit.context_id)
        assert stored.name == title[:255]
        app = session.get_one(App, native.app_id)
        logs = AgentObservabilityQueries(session)
        (row,) = logs.list_logs(app=app, agent_id=native.target.id, params=AgentLogQueryParams())["data"]
        assert row["title"] == title
        # Older rows can recover a title from the verified terminal's public log input.
        stored.name = "Agent Call context"
        call = session.get_one(AgentCall, attempt.permit.call_id)
        call.log_input = {"task": "Public title\nother input"}
        session.flush()
        (legacy,) = logs.list_logs(app=app, agent_id=native.target.id, params=AgentLogQueryParams())["data"]
        assert legacy["title"] == "Public title"
        assert stored.name == "Agent Call context"


# spec: agent-v2-conversation-runtime/display-a-localized-fallback-for-an-empty-task
def test_empty_title_leaves_localization_to_the_log_reader(native: _Native) -> None:
    attempt = native.attempt(task="  \n ")
    native.adapter.start(attempt)
    with native.sessions() as session:
        assert session.get_one(Conversation, attempt.permit.context_id).name == ""


def test_native_terminal_is_visible_in_agent_logs_without_expanding_explicit_sources(native: _Native) -> None:
    """Only the delegated terminal in a child conversation qualifies for logs with a missing source."""
    run, attempt = native.start(native.attempt())
    event = RunSucceededEvent(
        id="1-0", run_id=run, data=RunSucceededEventData(output="child result", session_snapshot=_history("child"))
    )
    native.adapter.record_terminal(attempt, event)
    call_id = attempt.permit.call_id
    with native.sessions.begin() as session:
        stored = session.get_one(Message, call_id)
        assert stored.invoke_from is None
        # The same conversation and copied metadata cannot establish another message's ownership.
        session.add(replace(stored, id=_id(), answer="Unrelated"))

    with native.sessions() as session:
        app = session.get_one(App, native.app_id)
        logs = AgentObservabilityQueries(session)
        conversation_id = attempt.permit.context_id
        assert conversation_id is not None
        for sources in ((), ("webapp",), (f"webapp:{app.id}",), ("api",), ("dev",)):
            params = AgentLogQueryParams(sources=sources)
            listing = logs.list_logs(app=app, agent_id=native.target.id, params=params)
            detail = logs.list_log_messages(
                app=app, agent_id=native.target.id, conversation_id=conversation_id, params=params
            )
            if sources in (("api",), ("dev",)):
                assert listing["data"] == []
                assert detail.data == ()
            else:
                (row,) = listing["data"]
                assert row["conversation_id"] == conversation_id
                assert row["is_sub_agent"] is True
                assert row["title"] == "Explicit task"
                assert row["message_count"] == 1
                (message,) = detail.data
                assert message.message_id == call_id
                assert message.answer == "child result"
                assert detail.webapp_sources == {"agent_call"}


def test_continuation_keeps_v7_history_while_independent_context_uses_new_v8(native: _Native) -> None:
    first = native.attempt()
    run, running = native.start(first)
    event = RunSucceededEvent(
        id="1-0",
        run_id=run,
        data=RunSucceededEventData(output={"answer": "v7"}, session_snapshot=_history("v7 child history")),
    )
    native.adapter.record_terminal(running, event)
    native.calls.finish_call(
        native.scope,
        first.permit.call_id,
        first.permit.dispatch_token,
        TerminalResult("native:1-0", CallStatus.SUCCEEDED, {"answer": "v7"}),
    )
    with native.sessions.begin() as session:
        v8 = AgentConfigSnapshot(
            tenant_id=native.scope.tenant_id, agent_id=native.target.id, version=8, config_snapshot=_soul("child-v8")
        )
        session.add(v8)
        session.flush()
        session.get_one(Agent, native.target.id).active_config_snapshot_id = v8.id
        v8_id = v8.id
    independent = native.attempt(task="Independent task")
    native.adapter.start(independent)
    continuation = native.attempt(previous=first.permit.call_id, task="A different follow-up")
    native.adapter.start(continuation)
    initial_context, fresh_context, continued_context = native.builder.contexts
    assert initial_context.conversation_id == continued_context.conversation_id != fresh_context.conversation_id
    assert initial_context.binding_id == continued_context.binding_id != fresh_context.binding_id
    assert fresh_context.agent_config_snapshot_id == v8_id
    assert fresh_context.session_snapshot is None
    assert continued_context.agent_config_snapshot_id == native.snapshot_id
    assert continued_context.session_snapshot == event.data.session_snapshot
    assert len(native.allocations) == 2
    with native.sessions() as session:
        assert session.get_one(Conversation, initial_context.conversation_id).name == "Explicit task"
        assert session.get_one(Conversation, fresh_context.conversation_id).name == "Independent task"
        message = session.get_one(Message, first.permit.call_id)
        assert message.app_id == native.app_id
        assert json.loads(message.answer) == {"answer": "v7"}
        assert json.loads(message.message_metadata or "{}")["agent_call"]["native_run_id"] == run


def test_stale_terminal_cannot_overwrite_successor_history_and_conflicting_terminal_is_refused(native: _Native) -> None:
    first = native.attempt()
    run, running = native.start(first)
    event = RunSucceededEvent(
        id="1-0", run_id=run, data=RunSucceededEventData(output="first", session_snapshot=_history("first"))
    )
    native.adapter.record_terminal(running, event)
    native.adapter.record_terminal(running, event)
    conflicting = RunSucceededEvent(
        id="2-0", run_id=run, data=RunSucceededEventData(output="changed", session_snapshot=_history("changed"))
    )
    with pytest.raises(NativeObservationUnavailableError):
        native.adapter.record_terminal(running, conflicting)
    native.calls.finish_call(
        native.scope,
        first.permit.call_id,
        first.permit.dispatch_token,
        TerminalResult("native:1-0", CallStatus.SUCCEEDED, "first"),
    )
    successor = native.attempt(previous=first.permit.call_id)
    next_run, next_running = native.start(successor)
    next_event = RunSucceededEvent(
        id="1-0",
        run_id=next_run,
        data=RunSucceededEventData(output="next", session_snapshot=_history("successor history")),
    )
    native.adapter.record_terminal(next_running, next_event)
    native.adapter.record_terminal(running, event)
    with native.sessions() as session:
        conversation = session.get_one(Conversation, first.permit.context_id)
        assert conversation.agent_workspace_binding_id is not None
        binding = session.get_one(AgentWorkspaceBinding, conversation.agent_workspace_binding_id)
        assert SessionSnapshot.model_validate_json(binding.session_snapshot or "{}") == next_event.data.session_snapshot
        assert session.get_one(Message, first.permit.call_id).answer == "first"


def test_allocation_holds_no_connection_and_reclaims_a_lost_generation(native: _Native, sqlite_engine: Engine) -> None:
    attempt = native.attempt()

    def lose_generation() -> None:
        pool = sqlite_engine.pool
        assert isinstance(pool, QueuePool)
        assert pool.checkedout() == 0
        with native.sessions.begin() as session:
            assert session.get(Conversation, attempt.permit.context_id) is None
            session.get_one(AgentCallContext, attempt.permit.context_id).generation += 1

    native.before_allocation.append(lose_generation)
    with pytest.raises(NativeChildUnavailableError, match="dispatch_not_active"):
        native.adapter.start(attempt)
    assert native.wire_runs == []
    (allocation,) = native.allocations
    (discarded,) = native.discarded
    assert discarded.binding_ref == f"binding-{allocation.binding_id}"
    assert discarded.destroy_workspace
    assert discarded.workspace_ref == f"workspace-{allocation.workspace_id}"
    with native.sessions() as session:
        assert session.get(Conversation, attempt.permit.context_id) is None
        assert session.get(AgentWorkspaceBinding, allocation.binding_id) is None


def test_terminal_replay_rejects_invalid_or_foreign_ownership_metadata(native: _Native) -> None:
    run, attempt = native.start(native.attempt())
    event = RunSucceededEvent(
        id="1-0", run_id=run, data=RunSucceededEventData(output="first", session_snapshot=_history("first"))
    )
    native.adapter.record_terminal(attempt, event)
    with native.sessions() as session:
        stored = json.loads(session.get_one(Message, attempt.permit.call_id).message_metadata or "{}")
    stored["agent_call"]["context_id"] = _id()
    for bad in ("[]", "invalid", json.dumps(stored)):
        with native.sessions.begin() as session:
            session.get_one(Message, attempt.permit.call_id).message_metadata = bad
        with pytest.raises(NativeObservationUnavailableError):
            native.adapter.record_terminal(attempt, event)
        with native.sessions() as session:
            assert session.get_one(Message, attempt.permit.call_id).message_metadata == bad


def test_stop_during_slow_preparation_is_confirmed_before_native_create(native: _Native) -> None:
    attempt = native.attempt()

    def stop() -> None:
        native.calls.request_stop(native.scope, attempt.permit.call_id)

    native.builder.before_build = stop
    with pytest.raises(NativeChildUnavailableError):
        native.adapter.start(attempt)
    assert len(native.allocations) == 1
    assert native.wire_runs == []


def test_target_revoke_or_material_transfer_needing_new_grants_never_submits(native: _Native) -> None:
    attempt = native.attempt()
    native.policy.denied = "forbidden"
    with pytest.raises(NativeChildUnavailableError, match="forbidden"):
        native.adapter.start(attempt)
    assert not native.allocations
    assert not native.wire_runs
    native.policy.denied = None
    with native.sessions.begin() as session:
        shared = make_upload_file(tenant_id=native.scope.tenant_id, created_by=_id())
        session.add(shared)
        session.flush()
        identifier = shared.id
    requires_grant = native.attempt(materials=(identifier,))
    with pytest.raises(NativeChildUnavailableError, match="material_handoff_unavailable"):
        native.adapter.start(requires_grant)
    assert native.wire_runs == []


def test_malformed_material_id_rolls_back_child_workspace_without_submitting(native: _Native) -> None:
    attempt = native.attempt(materials=("not-an-upload-uuid",))
    with pytest.raises(NativeChildUnavailableError, match="material_handoff_unavailable"):
        native.adapter.start(attempt)
    assert native.wire_runs == []
    assert native.builder.contexts == []
    with native.sessions() as session:
        assert session.get(Conversation, attempt.permit.context_id) is None
        assert session.scalar(select(func.count()).select_from(AgentWorkspaceBinding)) == 0
    assert native.calls.get_call(native.scope, attempt.permit.call_id).execution_ref is None


@pytest.mark.parametrize("usage_reported", [False, True])
def test_terminal_from_different_native_run_cannot_write_history_or_close_child(
    native: _Native, monkeypatch: pytest.MonkeyPatch, usage_reported: bool
) -> None:
    facts: list[tuple[str, str, AgentRunUsage | None]] = []

    def record(attempt: DispatchInput, run_id: str, usage: AgentRunUsage | None) -> None:
        with native.sessions() as session:
            assert session.get_one(Message, attempt.permit.call_id).answer == "correct"
        facts.append((attempt.permit.call_id, run_id, usage))

    monkeypatch.setattr(native.adapter, "_record_native_usage", record)
    run, attempt = native.start(native.attempt())
    unrelated = RunSucceededEvent(
        id="1-0", run_id=uuid4().hex, data=RunSucceededEventData(output="wrong", session_snapshot=_history("wrong"))
    )
    with pytest.raises(NativeObservationUnavailableError):
        native.adapter.record_terminal(attempt, unrelated)
    assert facts == []
    with native.sessions() as session:
        assert session.get(Message, attempt.permit.call_id) is None
        conversation = session.get_one(Conversation, attempt.permit.context_id)
        assert conversation.agent_workspace_binding_id is not None
        assert session.get_one(AgentWorkspaceBinding, conversation.agent_workspace_binding_id).session_snapshot is None
    assert native.calls.get_call(native.scope, attempt.permit.call_id).status == CallStatus.RUNNING
    usage = (
        AgentRunUsage(prompt_tokens=4, completion_tokens=2, total_price=Decimal("0.015")) if usage_reported else None
    )
    correct = RunSucceededEvent(
        id="1-0",
        run_id=run,
        data=RunSucceededEventData(output="correct", session_snapshot=_history("correct"), usage=usage),
    )
    native.adapter.record_terminal(attempt, correct)
    native.adapter.record_terminal(attempt, correct)
    assert facts == [(attempt.permit.call_id, str(UUID(run)), usage)] * 2
    with native.sessions() as session:
        assert session.get_one(Message, attempt.permit.call_id).answer == "correct"


@pytest.mark.parametrize("availability", ["collected", "disabled", "unavailable"])
def test_child_requests_use_only_frozen_root_trace_and_allow_collection_failure(
    native: _Native, monkeypatch: pytest.MonkeyPatch, availability: str, caplog: pytest.LogCaptureFixture
) -> None:
    started = native.attempt()
    frozen = ApplicationTracingContext(
        run_id=uuid4(),
        invocation_id=uuid4(),
        trace_id=uuid4().hex,
        parent_span_id=uuid4().hex[:16],
        session_id="root application session",
        capture_content=False,
    )

    def prepare(attempt: DispatchInput) -> ApplicationTracingContext | None:
        assert attempt == started
        if availability == "unavailable":
            raise RuntimeError("private tracing provider failure")
        return frozen if availability == "collected" else None

    monkeypatch.setattr(native.adapter, "_prepare_native_trace", prepare)
    native.start(started)
    (context,) = native.builder.contexts
    assert len(native.wire_runs) == 1
    expected = frozen if availability == "collected" else None
    assert context.child_tracing == expected
    assert context.dify_context.trace_session_id == (frozen.session_id if expected else None)
    assert "private tracing provider failure" not in caplog.text
    if availability == "unavailable":
        assert "Could not prepare child tracing" in caplog.text


@pytest.mark.parametrize("unavailable", ["snapshot_deleted", "model_removed"])
def test_live_pinned_snapshot_or_model_removal_prevents_workspace_allocation(native: _Native, unavailable: str) -> None:
    attempt = native.attempt()
    with native.sessions.begin() as session:
        snapshot = session.get_one(AgentConfigSnapshot, native.snapshot_id)
        if unavailable == "snapshot_deleted":
            session.delete(snapshot)
        else:
            snapshot.config_snapshot = AgentSoulConfig()
    reason = "snapshot_unavailable" if unavailable == "snapshot_deleted" else "agent_model_not_configured"
    with pytest.raises(NativeChildUnavailableError, match=reason):
        native.adapter.start(attempt)
    assert native.allocations == []
    assert native.wire_runs == []
    with native.sessions() as session:
        assert session.get(Conversation, attempt.permit.context_id) is None


@pytest.mark.parametrize("changed", ["previous_call", "snapshot"])
def test_worker_payload_drift_cannot_change_durable_native_dispatch(native: _Native, changed: str) -> None:
    attempt = native.attempt()
    stale = (
        replace(attempt, previous_call_id=_id())
        if changed == "previous_call"
        else replace(attempt, permit=replace(attempt.permit, snapshot_id=_id()))
    )
    with pytest.raises(NativeChildUnavailableError, match="native_dispatch_changed"):
        native.adapter.start(stale)
    assert native.allocations == []
    assert native.wire_runs == []
    assert native.calls.get_dispatch(native.scope, attempt.permit.call_id, attempt.permit.dispatch_token) == attempt


def test_permission_revoked_during_request_planning_prevents_backend_submission(native: _Native) -> None:
    attempt = native.attempt()

    def revoke() -> None:
        native.policy.denied = "forbidden"

    native.builder.before_build = revoke
    with pytest.raises(NativeChildUnavailableError, match="forbidden"):
        native.adapter.start(attempt)
    assert len(native.allocations) == 1
    assert native.wire_runs == []


@pytest.mark.parametrize("cancelled", [False, True])
def test_failed_and_cancelled_runs_preserve_typed_partial_history_before_call_settlement(
    native: _Native, cancelled: bool
) -> None:
    attempt = native.attempt()
    run, running = native.start(attempt)
    snapshot = _history("partial history")
    event = (
        RunCancelledEvent(id="1-0", run_id=run, data=RunCancelledEventData(session_snapshot=snapshot))
        if cancelled
        else RunFailedEvent(
            id="1-0", run_id=run, data=RunFailedEventData(error="backend failure", session_snapshot=snapshot)
        )
    )
    native.adapter.record_terminal(running, event)
    with native.sessions() as session:
        message = session.get_one(Message, attempt.permit.call_id)
        assert message.error == ("native_run_stopped" if cancelled else "native_run_failed")
        assert native.calls.get_call(native.scope, attempt.permit.call_id).status == CallStatus.RUNNING


def _workflow_parent(native: _Native) -> _Native:
    """Register a separate node-scoped Parent with a real Workflow run identity."""
    run_id = _id()
    scope = replace(
        native.scope,
        root_run_id=run_id,
        parent_run_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=run_id,
        parent_node_execution_id=_id(),
        conversation_id=None,
    )
    native.calls.register_parent(
        ParentRegistration(
            scope,
            naive_utc_now() + timedelta(minutes=10),
            ParentCallConfig(_id(), frozenset({native.target}), False),
        )
    )
    return replace(native, scope=scope)


@pytest.mark.parametrize("case", ["app", "live_workflow", "other_owner"])
def test_retirement_only_allows_the_exact_closed_workflow_to_skip_a_snapshot(native: _Native, case: str) -> None:
    """A resumable App, live owner or unrelated retired workspace still requires a durable checkpoint."""
    if case != "app":
        native = _workflow_parent(native)
    run, attempt = native.start(native.attempt())
    if case != "live_workflow":
        native.calls.close_parent(native.scope)
    with native.sessions.begin() as session:
        binding = session.scalars(select(AgentWorkspaceBinding)).one()
        AgentWorkspaceRepository(session=session).retire_workspace(
            tenant_id=native.scope.tenant_id, workspace_id=binding.workspace_id
        )
        if case == "other_owner":
            session.get_one(AgentWorkspace, binding.workspace_id).owner_id = _id()
    event = RunCancelledEvent(id="1-0", run_id=run, data=RunCancelledEventData(session_snapshot=_history("late")))
    with pytest.raises(NativeObservationUnavailableError):
        native.adapter.record_terminal(attempt, event)
    with native.sessions() as session:
        assert session.get(Message, attempt.permit.call_id) is None


@pytest.mark.parametrize("retired_workflow", [False, True])
# spec: agent-v2-conversation-runtime/keep-late-questions-in-history
def test_composed_native_observer_settles_an_existing_execution_without_a_create(
    native: _Native, monkeypatch: pytest.MonkeyPatch, retired_workflow: bool
) -> None:
    """Rebuild the worker from real composition and resume a durable Native run."""
    original_scope = native.scope
    if retired_workflow:
        native = _workflow_parent(native)
    initial = native.attempt()
    execution_ref, _attempt = native.start(initial)
    queued = native.calls.admit(original_scope, AdmissionRequest("later", native.target, "later task"))
    repository = SqlAlchemyAgentCallRepository(native.sessions)
    registrations = AgentCallRuntimeRegistration(native.sessions)
    targets = RuntimeTargetResolver(
        store=SQLAlchemyAgentCallTargetStore(session_factory=native.sessions), access=native.policy
    )
    policy = RuntimeAgentCallPolicy(
        parents=repository,
        access=native.policy,
        targets=targets,
        materials=RuntimeCallMaterialAccess(session_factory=native.sessions),
    )
    launches = AgentCallLaunchGateway(
        calls=native.calls,
        parents=AgentCallParentRuntime(native.calls),
        configurations=repository,
        registrations=registrations,
        targets=targets,
        secret="test-launch-key",
        app_timeout=120,
        workflow_timeout=120,
    )
    if retired_workflow:
        native.calls.close_parent(native.scope)
        with native.sessions.begin() as session:
            retired = AgentWorkspaceRepository(session=session).retire_workflow_run(
                tenant_id=native.scope.tenant_id, app_id=native.scope.app_id, workflow_run_id=native.scope.root_run_id
            )
            assert len(retired) == 1
        terminal = RunCancelledEvent(
            id="1-0", run_id=execution_ref, data=RunCancelledEventData(session_snapshot=_history("late"))
        )
    else:
        terminal = RunSucceededEvent(
            id="1-0",
            run_id=execution_ref,
            data=RunSucceededEventData(output="original child result", session_snapshot=_history("original history")),
        )
    observed_paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == f"/runs/{execution_ref}/events"
        assert request.url.params["after"] == "0-0"
        observed_paths.append(request.url.path)
        return httpx.Response(
            200,
            json=RunEventsResponse(run_id=execution_ref, events=[terminal], next_cursor="1-0").model_dump(mode="json"),
        )

    with httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as http:

        def create_sdk(*, base_url: str, **_settings: object) -> Client:
            return Client(base_url=base_url, sync_http_client=http)

        monkeypatch.setattr(native_agent_calls, "create_agent_backend_client", create_sdk)
        worker = native_agent_calls.build_native_agent_calls(
            database_client=native.sessions,
            calls=native.calls,
            registrations=registrations,
            launches=launches,
            policy=policy,
            backend_url="http://native-backend.test",
        )
        assert set(worker.due_recovery()) == {initial.permit.call_id, queued.call_id}
        poll = worker.start(initial.permit.call_id)
        assert poll is not None
        assert worker.observe(poll) is None
        assert worker.due_recovery() == (queued.call_id,)

    result = native.calls.get_call(native.scope, initial.permit.call_id)
    assert observed_paths == [f"/runs/{execution_ref}/events"]
    if retired_workflow:
        assert result.status == CallStatus.STOPPED
        assert result.stop_confirmed_at is not None
        with native.sessions() as session:
            assert session.get_one(Message, initial.permit.call_id).error == "native_run_stopped"
            binding = session.scalars(select(AgentWorkspaceBinding)).one()
            assert binding.status == AgentWorkingResourceStatus.RETIRED
            assert binding.session_snapshot is None
            assert session.get_one(AgentWorkspace, binding.workspace_id).status == AgentWorkingResourceStatus.RETIRED
    else:
        assert result.status == CallStatus.SUCCEEDED
        assert result.output_data == "original child result"
    assert result.execution_ref == execution_ref
    assert len(native.wire_runs) == 1
