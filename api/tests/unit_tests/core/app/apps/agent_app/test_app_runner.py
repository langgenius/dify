"""Verify chat event publication and persistence using the deterministic backend.

Ephemeral finalization exercises the real workspace store and preserves chat
records and binding history across successful and unsuccessful backend turns.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import nullcontext
from datetime import UTC, datetime
from decimal import Decimal
from math import nextafter
from typing import Any, override
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from dify_agent.client import Client
from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.layers.user_prompt import DifyUserPromptLayerConfig
from dify_agent.protocol import (
    AgentRunUsage,
    CancelRunRequest,
    CancelRunResponse,
    CreateRunRequest,
    CreateRunResponse,
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunCancelledEventData,
    RunEvent,
    RunFailedEvent,
    RunFailedEventData,
    RunFailureType,
    RunStartedEvent,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import (
    TOOL_CALL_LIMIT_METADATA_KEY,
    TOOL_EXECUTION_FAILED_METADATA_KEY,
    TOOL_VALIDATION_FAILED_METADATA_KEY,
    AgentToolActivity,
    ToolCallLimitMetadata,
    ToolCallLimitSnapshot,
    agent_tool_activity_from_metadata,
)
from flask import Flask
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPartDelta,
    ThinkingPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
    ToolReturnPart,
)
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, sessionmaker

from clients.agent_backend import (
    AgentBackendError,
    AgentBackendInternalEvent,
    AgentBackendRunCancelledInternalEvent,
    AgentBackendRunClient,
    AgentBackendRunEventAdapter,
    AgentBackendRunFailedError,
    AgentBackendRunFailedInternalEvent,
    AgentBackendRunSucceededInternalEvent,
    AgentBackendStreamInternalEvent,
    AgentBackendTimeoutError,
    AgentBackendTransportError,
    DifyAgentBackendRunClient,
    FakeAgentBackendRunClient,
    FakeAgentBackendScenario,
)
from core.app.apps.agent_app import app_runner as app_runner_module
from core.app.apps.agent_app.app_runner import AgentAppRunner
from core.app.apps.agent_app.runtime_request_builder import (
    AgentAppRuntimeBuildContext,
    AgentAppRuntimeRequest,
    AgentAppRuntimeRequestBuilder,
)
from core.app.apps.agent_app.session_store import (
    AgentAppSessionScope,
    AgentAppWorkspaceStore,
    StoredAgentAppSession,
)
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueAgentMessageEvent,
    QueueAgentThoughtEvent,
    QueueLLMChunkEvent,
    QueueMessageEndEvent,
    QueueRetrieverResourcesEvent,
)
from core.app.llm.model_access import ModelRuntimeProfile
from core.tools.entities.common_entities import I18nObject, I18nObjectDict
from core.workflow.nodes.agent_v2.dify_tools_builder import WorkflowAgentToolLayers
from extensions.tracing import bind_tracing
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeRateLimitError
from models.agent import (
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigVersionKind,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_config_entities import (
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulToolsConfig,
)
from models.enums import ConversationFromSource
from models.enums import InvokeFrom as ModelInvokeFrom
from models.model import AppMode, Conversation, Message, MessageAgentThought
from repositories.agent.agent_debug_conversations import count_agent_debug_conversation_messages
from repositories.message_repository import MessageRepository
from services.tracing.adapters import StoredPolicyTraceScopes
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation
from tests.helpers.unit.services.tracing_ports import RecordingTracingHooks, untraced_scopes


@pytest.fixture(autouse=True)
def bind_agent_dependencies(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    """Bind local runner dependencies without reaching external services."""
    monkeypatch.setattr(app_runner_module.db, "session", sqlite_session)
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(None, []),
    )


def _thought_rows(session: Session) -> list[MessageAgentThought]:
    session.expire_all()
    return list(session.scalars(select(MessageAgentThought).order_by(MessageAgentThought.position)).all())


class _NoToolsBuilder:
    def __init__(self, tool_labels: Mapping[str, I18nObjectDict] | None = None) -> None:
        self.tool_labels = tool_labels or {}

    def build_layers(
        self,
        *,
        tenant_id: str,
        app_id: str,
        user_id: str | None,
        tools: AgentSoulToolsConfig,
        invoke_from: InvokeFrom,
        knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...] = (),
    ) -> WorkflowAgentToolLayers:
        del tenant_id, app_id, user_id, tools, invoke_from, knowledge_fs_spaces
        return WorkflowAgentToolLayers(tool_labels=self.tool_labels)


class _FakeQueueManager(AppQueueManager):
    def __init__(self, *, reject_when_stopped: bool = False) -> None:
        super().__init__(task_id="task-1", user_id="user-1", invoke_from=InvokeFrom.WEB_APP)
        self.events: list[Any] = []
        self._stop_requested = False
        self._reject_when_stopped = reject_when_stopped

    @override
    def publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        del pub_from
        if self._reject_when_stopped and self.is_stopped():
            raise GenerateTaskStoppedError()
        self.events.append(event)

    @override
    def is_stopped(self) -> bool:
        return self._stop_requested

    @override
    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        del event, pub_from

    def request_stop(self) -> None:
        self._stop_requested = True


class _StoppedQueueManager(_FakeQueueManager):
    @override
    def is_stopped(self) -> bool:
        return True


class _RecordingFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.cancelled_run_ids: list[str] = []
        self.cancel_after: list[str | None] = []
        self.cancel_timeouts: list[float | None] = []

    @override
    def cancel_run(self, run_id: str, request: CancelRunRequest | None = None) -> CancelRunResponse:
        self.cancelled_run_ids.append(run_id)
        return super().cancel_run(run_id, request=request)

    @override
    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        self.cancel_after.append(after)
        self.cancel_timeouts.append(timeout_seconds)
        return super().cancel_run_and_wait(run_id, request=request, after=after, timeout_seconds=timeout_seconds)


class _CancelAndWaitFailingClient(_RecordingFakeAgentBackendRunClient):
    @override
    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        del request, timeout_seconds
        self.cancel_after.append(after)
        raise RuntimeError(f"failed to finish cancelling {run_id}")


class _UsageCancellationClient(_RecordingFakeAgentBackendRunClient):
    @override
    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        event = super().cancel_run_and_wait(run_id, request=request, after=after, timeout_seconds=timeout_seconds)
        return event.model_copy(
            update={
                "data": event.data.model_copy(
                    update={"usage": AgentRunUsage(prompt_tokens=13, completion_tokens=8, total_price=Decimal("0.21"))}
                )
            }
        )


class _UsageFailedClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        yield RunStartedEvent(id="1-0", run_id=run_id)
        yield RunFailedEvent(
            id="2-0",
            run_id=run_id,
            data=RunFailedEventData(
                error="failed after model calls",
                usage=AgentRunUsage(
                    prompt_tokens=7,
                    completion_tokens=5,
                    total_price=Decimal("0.12"),
                    latency=0.4,
                ),
            ),
        )


class _RunLimitBindingLostFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield RunFailedEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=RunFailedEventData(
                error="run limit reached",
                error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED,
                reason="binding_lost",
            ),
        )


class _TerminalWithoutSnapshotFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    def __init__(self, *, terminal_type: str) -> None:
        super().__init__()
        self.terminal_type = terminal_type

    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        if self.terminal_type == "failed":
            yield RunFailedEvent(
                id="2-0",
                run_id=run_id,
                created_at=created_at,
                data=RunFailedEventData(error="failed without snapshot"),
            )
        else:
            yield RunCancelledEvent(
                id="2-0",
                run_id=run_id,
                created_at=created_at,
                data=RunCancelledEventData(reason="cancelled without snapshot"),
            )


class _StreamingFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello ")),
            agent_message_delta="hello ",
        )
        yield PydanticAIStreamRunEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="agent")),
            agent_message_delta="agent",
        )
        yield RunSucceededEvent(
            id="4-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output={"text": "hello agent"},
                session_snapshot=SessionSnapshot(layers={}),
                usage=AgentRunUsage(
                    prompt_tokens=3,
                    prompt_unit_price=Decimal(5),
                    prompt_price_unit=Decimal("0.000001"),
                    prompt_price=Decimal("0.000015"),
                    completion_tokens=5,
                    completion_unit_price=Decimal(30),
                    completion_price_unit=Decimal("0.000001"),
                    completion_price=Decimal("0.000150"),
                    total_price=Decimal("0.000165"),
                    currency="USD",
                    latency=0.5,
                ),
            ),
        )


class _StreamingStopAfterFirstDeltaFakeAgentBackendRunClient(_RecordingFakeAgentBackendRunClient):
    def __init__(self, *, queue_manager: _FakeQueueManager, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._queue_manager = queue_manager

    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello ")),
            agent_message_delta="hello ",
        )
        self._queue_manager.request_stop()
        yield PydanticAIStreamRunEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="agent")),
            agent_message_delta="agent",
        )


class _StreamingSingleAgentMessageDeltaFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello")),
            agent_message_delta="hello",
        )
        yield RunSucceededEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output={"text": "hello agent"},
                session_snapshot=SessionSnapshot(layers={}),
            ),
        )


class _NullOutputFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield RunSucceededEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output=None,
                session_snapshot=SessionSnapshot(layers={}),
            ),
        )


class _StreamingTextNullOutputFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="streamed answer")),
            agent_message_delta="streamed answer",
        )
        yield RunSucceededEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output=None,
                session_snapshot=SessionSnapshot(layers={}),
            ),
        )


class _AgentAnswerStreamingFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello ")),
            agent_message_delta="hello ",
        )
        yield PydanticAIStreamRunEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="agent")),
            agent_message_delta="agent",
        )
        yield RunSucceededEvent(
            id="4-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output={"text": "final answer"},
                session_snapshot=SessionSnapshot(layers={}),
            ),
        )


class _ProcessStreamingFakeAgentBackendRunClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=0, delta=ThinkingPartDelta(content_delta="I need to inspect the file.")),
        )
        yield PydanticAIStreamRunEvent(
            id="3-0",
            run_id=run_id,
            created_at=created_at,
            data=FunctionToolCallEvent(part=ToolCallPart(tool_name="bash", args={"cmd": "ls"}, tool_call_id="tool-1")),
        )
        yield PydanticAIStreamRunEvent(
            id="4-0",
            run_id=run_id,
            created_at=created_at,
            data=FunctionToolResultEvent(part=ToolReturnPart(tool_name="bash", content="ok", tool_call_id="tool-1")),
        )
        yield PydanticAIStreamRunEvent(
            id="5-0",
            run_id=run_id,
            created_at=created_at,
            data=PartDeltaEvent(index=1, delta=TextPartDelta(content_delta="final answer")),
            agent_message_delta="final answer",
        )
        yield RunSucceededEvent(
            id="6-0",
            run_id=run_id,
            created_at=created_at,
            data=RunSucceededEventData(
                output={"text": "final answer"},
                session_snapshot=SessionSnapshot(layers={}),
            ),
        )


class _FakeSessionStore(AgentAppWorkspaceStore):
    def __init__(
        self,
        loaded: SessionSnapshot | None = None,
        loaded_session: StoredAgentAppSession | None = None,
        binding_id: str = "binding-1",
        workspace_id: str = "workspace-1",
        backend_binding_ref: str = "backend-binding-1",
    ) -> None:
        self.loaded = loaded
        self._loaded_session = loaded_session
        self.binding_id = binding_id
        self.workspace_id = workspace_id
        self.backend_binding_ref = backend_binding_ref
        self.resolved_scopes: list[AgentAppSessionScope] = []
        self.saved: list[tuple[AgentAppSessionScope, str, SessionSnapshot | None]] = []

    @override
    def load_or_create(self, scope: AgentAppSessionScope) -> StoredAgentAppSession:
        self.resolved_scopes.append(scope)
        if self._loaded_session is not None:
            return self._loaded_session
        return StoredAgentAppSession(
            scope=scope,
            binding_id=self.binding_id,
            workspace_id=self.workspace_id,
            backend_binding_ref=self.backend_binding_ref,
            session_snapshot=self.loaded,
        )

    @override
    def save_active_snapshot(
        self,
        *,
        scope: AgentAppSessionScope,
        binding_id: str,
        snapshot: SessionSnapshot | None,
    ) -> None:
        self.saved.append((scope, binding_id, snapshot))


class _ExplodingSessionStore(_FakeSessionStore):
    def __init__(self, loaded: SessionSnapshot | None = None) -> None:
        super().__init__(loaded=loaded)
        self.save_attempts: list[SessionSnapshot | None] = []

    @override
    def save_active_snapshot(
        self,
        *,
        scope: AgentAppSessionScope,
        binding_id: str,
        snapshot: SessionSnapshot | None,
    ) -> None:
        del scope, binding_id
        self.save_attempts.append(snapshot)
        raise RuntimeError("session save failed")


class _MonotonicClock:
    def __init__(self, *values: float) -> None:
        self._values = list(values)
        self._index = 0

    def __call__(self) -> float:
        if self._index >= len(self._values):
            return self._values[-1]
        value = self._values[self._index]
        self._index += 1
        return value


def _soul() -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "gpt-4o-mini",
            },
            "prompt": {"system_prompt": "You are Iris."},
        }
    )


def _dify_ctx() -> DifyRunContext:
    return DifyRunContext(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )


def _compatible_session_snapshot() -> SessionSnapshot:
    request = (
        AgentAppRuntimeRequestBuilder(
            dify_tools_builder=_NoToolsBuilder(),
        )
        .build(
            AgentAppRuntimeBuildContext(
                dify_context=_dify_ctx(),
                agent_id="agent-1",
                agent_config_snapshot_id="snap-1",
                agent_soul=_soul(),
                conversation_id="conv-1",
                user_query="hello",
                idempotency_key="msg-1",
                binding_id="binding-1",
                backend_binding_ref="backend-binding-1",
            )
        )
        .request
    )
    return SessionSnapshot(layers={layer.name: {} for layer in request.composition.layers})


def _runner(
    client: AgentBackendRunClient,
    store: AgentAppWorkspaceStore,
    *,
    text_delta_debounce_seconds: float = 0,
    tool_labels: Mapping[str, I18nObjectDict] | None = None,
) -> AgentAppRunner:
    return AgentAppRunner(
        request_builder=AgentAppRuntimeRequestBuilder(
            dify_tools_builder=_NoToolsBuilder(tool_labels),
        ),
        agent_backend_client=client,
        event_adapter=AgentBackendRunEventAdapter(),
        session_store=store,
        text_delta_debounce_seconds=text_delta_debounce_seconds,
    )


def _run(runner: AgentAppRunner, qm: _FakeQueueManager) -> None:
    runner.run(
        dify_context=_dify_ctx(),
        agent_id="agent-1",
        agent_config_snapshot_id="snap-1",
        agent_soul=_soul(),
        home_snapshot_id="home-1",
        conversation_id="conv-1",
        query="hello",
        message_id="msg-1",
        model_name="gpt-4o-mini",
        queue_manager=qm,
    )


def _run_finalization(runner: AgentAppRunner) -> None:
    runner.run_finalization(
        dify_context=_dify_ctx(),
        agent_id="agent-1",
        build_draft_id="build-1",
        agent_soul=_soul(),
        home_snapshot_id="home-1",
        conversation_id="conv-1",
    )


def _message_record() -> Message:
    message = Message(
        app_id="app-1",
        conversation_id="conv-1",
        _inputs={},
        query="hello",
        message={},
        message_tokens=0,
        message_unit_price=Decimal(0),
        message_price_unit=Decimal(0),
        answer="",
        answer_tokens=0,
        answer_unit_price=Decimal(0),
        answer_price_unit=Decimal(0),
        provider_response_latency=0,
        total_price=Decimal(0),
        currency="USD",
        invoke_from=ModelInvokeFrom.WEB_APP,
        from_source=ConversationFromSource.API,
        from_end_user_id="user-1",
        from_account_id=None,
        app_mode=AppMode.AGENT,
    )
    message.id = "msg-1"
    return message


def _message_end(qm: _FakeQueueManager) -> QueueMessageEndEvent:
    return next(e for e in qm.events if isinstance(e, QueueMessageEndEvent))


def _llm_result(qm: _FakeQueueManager) -> LLMResult:
    llm_result = _message_end(qm).llm_result
    assert llm_result is not None
    return llm_result


def _saved_user_query(qm: _FakeQueueManager) -> str:
    llm_result = _llm_result(qm)
    prompt_messages = llm_result.prompt_messages
    assert len(prompt_messages) == 1
    content = prompt_messages[0].content
    assert isinstance(content, str)
    return content


def test_successful_turn_publishes_chunk_and_message_end_and_saves_session() -> None:
    client = FakeAgentBackendRunClient()  # SUCCESS: output {"text": "hello agent"}
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    assert client.request is not None
    # One LLM chunk + one message-end, carrying the backend's answer text.
    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert len(chunk_events) == 1
    assert len(end_events) == 1
    assert chunk_events[0].chunk.delta.message.content == "hello agent"
    assert _llm_result(qm).message.content == "hello agent"
    assert _llm_result(qm).model == "gpt-4o-mini"
    assert _saved_user_query(qm) == "hello"
    # The conversation session snapshot is persisted for multi-turn continuity.
    assert store.saved
    saved_scope, saved_binding_id, saved_snapshot = store.saved[0]
    assert saved_scope.conversation_id == "conv-1"
    assert saved_scope.agent_config_snapshot_id == "snap-1"
    assert saved_binding_id == "binding-1"
    assert saved_snapshot is not None


def test_turn_uses_resolved_backend_binding_before_backend_invocation() -> None:
    client = FakeAgentBackendRunClient()
    store = _FakeSessionStore(binding_id="binding-2", backend_binding_ref="backend-binding-2")

    _run(_runner(client, store), _FakeQueueManager())

    assert client.request is not None
    layers = {layer["name"]: layer for layer in client.request.model_dump(mode="json")["composition"]["layers"]}
    assert layers["runtime"]["config"]["backend_binding_ref"] == "backend-binding-2"
    assert store.saved[0][1] == "binding-2"
    assert len(store.resolved_scopes) == 1


def test_successful_turn_routes_stream_text_to_agent_message_and_uses_terminal_output(
    sqlite_session: Session,
) -> None:
    client = _StreamingFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert [event.chunk.delta.message.content for event in chunk_events] == ["hello agent"]
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["hello ", "agent"]
    assert len(end_events) == 1
    llm_result = _llm_result(qm)
    assert llm_result.message.content == "hello agent"
    assert llm_result.usage.prompt_tokens == 3
    assert llm_result.usage.completion_tokens == 5
    assert llm_result.usage.total_tokens == 8
    assert llm_result.usage.prompt_price == Decimal("0.000015")
    assert llm_result.usage.completion_price == Decimal("0.000150")
    assert llm_result.usage.total_price == Decimal("0.000165")
    assert llm_result.usage.currency == "USD"
    rows = _thought_rows(sqlite_session)
    assert rows == []
    assert store.saved


def test_successful_turn_persists_usage_without_a_queue_consumer(sqlite_session: Session) -> None:
    """A persisted chat message registers a trace and records usage without a queue consumer."""
    sqlite_session.add(_message_record())
    sqlite_session.flush()
    hooks = RecordingTracingHooks(
        ApplicationTracingContext(
            run_id=uuid4(),
            invocation_id=uuid4(),
            trace_id="1" * 32,
            parent_span_id="2" * 16,
            session_id="conv-1",
            capture_content=False,
        )
    )
    trace_app = Flask(__name__)
    bind_tracing(trace_app, scopes=StoredPolicyTraceScopes(untraced_scopes()), hooks=hooks)

    with trace_app.app_context():
        _run(
            _runner(_StreamingFakeAgentBackendRunClient(), _FakeSessionStore()),
            _FakeQueueManager(),
        )

    sqlite_session.expire_all()
    message = sqlite_session.get(Message, "msg-1")
    assert message is not None
    assert [context.idempotency_key for context in hooks.agent_apps] == [message.id]
    assert hooks.terminals == [("app-1", message.id, "succeeded")]
    assert message.message_tokens == 3
    assert message.answer_tokens == 5
    assert message.total_price == Decimal("0.000165")
    assert message.message_metadata is not None
    assert json.loads(message.message_metadata)["usage"]["total_tokens"] == 8


def test_successful_turn_routes_single_agent_message_delta(sqlite_session: Session) -> None:
    client = _StreamingSingleAgentMessageDeltaFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert [event.chunk.delta.message.content for event in chunk_events] == ["hello agent"]
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["hello"]
    assert len(end_events) == 1
    assert _llm_result(qm).message.content == "hello agent"
    rows = _thought_rows(sqlite_session)
    assert rows == []


def test_thought_commit_failure_rolls_back_and_turn_continues(sqlite_session: Session) -> None:
    rollback_events: list[Session] = []
    should_fail = True

    def fail_first_commit(_session: Session) -> None:
        nonlocal should_fail
        if should_fail:
            should_fail = False
            raise RuntimeError("forced thought commit failure")

    def record_rollback(session: Session) -> None:
        rollback_events.append(session)

    event.listen(sqlite_session, "before_commit", fail_first_commit)
    event.listen(sqlite_session, "after_rollback", record_rollback)
    try:
        client = _StreamingSingleAgentMessageDeltaFakeAgentBackendRunClient()
        store = _FakeSessionStore()
        qm = _FakeQueueManager()

        _run(_runner(client, store), qm)
    finally:
        event.remove(sqlite_session, "before_commit", fail_first_commit)
        event.remove(sqlite_session, "after_rollback", record_rollback)

    assert rollback_events == [sqlite_session]
    assert _thought_rows(sqlite_session) == []
    assert _llm_result(qm).message.content == "hello agent"


def test_successful_turn_with_null_terminal_output_publishes_empty_answer_not_literal_null() -> None:
    client = _NullOutputFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert chunk_events == []
    assert agent_message_events == []
    assert len(end_events) == 1
    assert _llm_result(qm).message.content == ""


def test_successful_turn_with_stream_text_and_null_terminal_output_keeps_empty_message(
    sqlite_session: Session,
) -> None:
    client = _StreamingTextNullOutputFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert chunk_events == []
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["streamed answer"]
    assert len(end_events) == 1
    assert _llm_result(qm).message.content == ""
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].answer == "streamed answer"


def test_successful_turn_routes_agent_answer_to_agent_message(sqlite_session: Session) -> None:
    client = _AgentAnswerStreamingFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    assert [event.chunk.delta.message.content for event in chunk_events] == ["final answer"]
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["hello ", "agent"]
    end_events = [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert len(end_events) == 1
    assert _llm_result(qm).message.content == "final answer"
    thought_events = [e for e in qm.events if isinstance(e, QueueAgentThoughtEvent)]
    assert len(thought_events) == 2

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].answer == "hello agent"
    assert rows[0].thought == ""
    assert rows[0].tool == ""


def test_agent_message_deltas_are_debounced_to_agent_message(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    monkeypatch.setattr(app_runner_module.time, "monotonic", _MonotonicClock(0.0, 0.2))
    client = _StreamingFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(_runner(client, store, text_delta_debounce_seconds=0.5), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    assert [event.chunk.delta.message.content for event in chunk_events] == ["hello agent"]
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["hello agent"]
    rows = _thought_rows(sqlite_session)
    assert rows == []


def test_successful_turn_persists_thinking_and_tool_process_events(
    sqlite_session: Session,
) -> None:
    client = _ProcessStreamingFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    _run(
        _runner(client, store, tool_labels={"bash": I18nObject(en_US="Run Command", zh_Hans="运行命令").to_dict()}),
        qm,
    )

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    assert [event.chunk.delta.message.content for event in chunk_events] == ["final answer"]
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["final answer"]
    thought_events = [e for e in qm.events if isinstance(e, QueueAgentThoughtEvent)]
    assert len(thought_events) >= 3

    rows = _thought_rows(sqlite_session)
    assert rows[0].thought == "I need to inspect the file."
    assert rows[0].tool == ""
    assert rows[1].tool == "bash"
    assert rows[1].tool_input == '{"cmd": "ls"}'
    assert rows[1].observation == "ok"
    assert rows[1].tool_labels["bash"]["en_US"] == "Run Command"
    assert rows[1].tool_labels["bash"]["zh_Hans"] == "运行命令"
    assert len(rows) == 2


def test_streaming_turn_cancels_after_persisting_seen_agent_answer(
    sqlite_session: Session,
) -> None:
    store = _FakeSessionStore()
    qm = _FakeQueueManager()
    client = _StreamingStopAfterFirstDeltaFakeAgentBackendRunClient(queue_manager=qm)

    with pytest.raises(GenerateTaskStoppedError):
        _run(_runner(client, store), qm)

    chunk_events = [e for e in qm.events if isinstance(e, QueueLLMChunkEvent)]
    agent_message_events = [e for e in qm.events if isinstance(e, QueueAgentMessageEvent)]
    assert chunk_events == []
    assert [event.chunk.delta.message.content for event in agent_message_events] == ["hello "]
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].answer == "hello "
    assert client.cancelled_run_ids == ["fake-run-1"]
    assert client.cancel_after == ["3-0"]


def test_tool_result_without_identity_does_not_attach_to_previous_tool(
    sqlite_session: Session,
) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_call",
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "shell_run",
                    "args": {"script": "npx skills find browser"},
                    "tool_call_id": "shell-call-1",
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_result",
                "content": "Knowledge base search results: browser skill",
            },
        )
    )

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    assert rows[0].tool == "shell_run"
    assert rows[0].tool_labels == {"shell_run": {"en_US": "shell_run", "zh_Hans": "shell_run"}}
    assert rows[0].tool_input == '{"script": "npx skills find browser"}'
    assert rows[0].observation == ""
    assert rows[1].tool == ""
    assert rows[1].tool_input == ""
    assert rows[1].observation == "Knowledge base search results: browser skill"


def test_trusted_knowledge_receipts_reach_chat_sources_once(sqlite_session: Session) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )
    receipt = {
        "id": "kfs_" + "a" * 32,
        "control_space_id": "00000000-0000-4000-8000-000000000001",
        "space_name": "Docs",
        "node_id": "node",
        "document_asset_id": "doc",
        "artifact_hash": "hash",
        "document_title": "manual.pdf",
        "document_version": 2,
    }
    part = ToolReturnPart(
        tool_name="shell_run",
        tool_call_id="shell-call-1",
        content={"knowledge_results": [{"data": {"receipt_id": receipt["id"], "text": "evidence"}}]},
        metadata={"knowledge_fs_citations": [receipt]},
    )
    event = PydanticAIStreamRunEvent(run_id="run-1", data=FunctionToolResultEvent(part=part))
    internal = AgentBackendStreamInternalEvent(run_id="run-1", data=event.model_dump(mode="json")["data"])
    recorder.handle_stream_event(internal)
    recorder.handle_stream_event(internal)
    sources = [event for event in qm.events if isinstance(event, QueueRetrieverResourcesEvent)]
    assert len(sources) == 1
    assert sources[0].retriever_resources[0].document_name == "manual.pdf"
    citation = sources[0].retriever_resources[0].knowledge_fs_citation
    assert citation is not None
    assert citation.id == receipt["id"]
    assert sources[0].retriever_resources[0].content == "evidence"
    assert _thought_rows(sqlite_session)[0].tool == "shell_run"


def test_answer_suffix_trim_keeps_non_terminal_prefix(sqlite_session: Session) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.append_answer_text("intermediate final answer")
    recorder.trim_answer_suffix("final answer")

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].answer == "intermediate "


def test_tool_call_part_binds_late_call_id_to_delta_row(sqlite_session: Session) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "part_delta",
                "index": 0,
                "delta": {
                    "part_delta_kind": "tool_call",
                    "tool_name_delta": "knowledge_base_search",
                    "args_delta": {"query": "browser"},
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "part_start",
                "index": 0,
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "knowledge_base_search",
                    "args": {"query": "browser"},
                    "tool_call_id": "tool-call-1",
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_result",
                "part": {
                    "part_kind": "tool-return",
                    "tool_name": "knowledge_base_search",
                    "content": "Knowledge base search results: browser skill",
                    "tool_call_id": "tool-call-1",
                },
            },
        )
    )

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].tool == "knowledge_base_search"
    assert rows[0].tool_input == '{"query": "browser"}'
    assert rows[0].observation == "Knowledge base search results: browser skill"


def test_thinking_after_tool_starts_new_snapshot_row(sqlite_session: Session) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "part_delta",
                "index": 0,
                "delta": {
                    "part_delta_kind": "thinking",
                    "content_delta": "The first thought.",
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_call",
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "shell_run",
                    "args": {"cmd": "date"},
                    "tool_call_id": "tool-call-1",
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "part_delta",
                "index": 0,
                "delta": {
                    "part_delta_kind": "thinking",
                    "content_delta": "The next thought.",
                },
            },
        )
    )

    rows = _thought_rows(sqlite_session)
    assert [row.thought for row in rows] == ["The first thought.", "", "The next thought."]
    assert rows[0].id != rows[2].id
    assert rows[1].tool == "shell_run"
    assert rows[1].tool_input == '{"cmd": "date"}'


def test_tool_result_without_call_id_matches_unique_open_tool_name(
    sqlite_session: Session,
) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_call",
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "knowledge_base_search",
                    "args": {"query": "browser"},
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_result",
                "part": {
                    "part_kind": "tool-return",
                    "tool_name": "knowledge_base_search",
                    "content": "Knowledge base search results: browser skill",
                },
            },
        )
    )

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    assert rows[0].tool == "knowledge_base_search"
    assert rows[0].tool_input == '{"query": "browser"}'
    assert rows[0].observation == "Knowledge base search results: browser skill"


def test_repeated_tool_calls_without_call_id_or_index_create_distinct_rows(
    sqlite_session: Session,
) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_call",
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "shell_run",
                    "args": {"script": "lookup find"},
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_result",
                "part": {
                    "part_kind": "tool-return",
                    "tool_name": "shell_run",
                    "content": "find output",
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_call",
                "part": {
                    "part_kind": "tool-call",
                    "tool_name": "shell_run",
                    "args": {"script": "lookup out"},
                },
            },
        )
    )
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            data={
                "event_kind": "function_tool_result",
                "part": {
                    "part_kind": "tool-return",
                    "tool_name": "shell_run",
                    "content": "out output",
                },
            },
        )
    )

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    assert rows[0].tool == "shell_run"
    assert rows[0].tool_input == '{"script": "lookup find"}'
    assert rows[0].observation == "find output"
    assert rows[1].tool == "shell_run"
    assert rows[1].tool_input == '{"script": "lookup out"}'
    assert rows[1].observation == "out output"


def test_repeated_tool_calls_with_placeholder_call_id_and_reused_index_create_distinct_rows(
    sqlite_session: Session,
) -> None:
    qm = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(),
        message_id="msg-1",
        queue_manager=qm,
    )

    for script, output in (("lookup find", "find output"), ("lookup out", "out output")):
        recorder.handle_stream_event(
            AgentBackendStreamInternalEvent(
                run_id="run-1",
                data={
                    "event_kind": "function_tool_call",
                    "index": 0,
                    "part": {
                        "part_kind": "tool-call",
                        "tool_name": "shell_run",
                        "tool_call_id": "None",
                        "args": {"script": script},
                    },
                },
            )
        )
        recorder.handle_stream_event(
            AgentBackendStreamInternalEvent(
                run_id="run-1",
                data={
                    "event_kind": "function_tool_result",
                    "part": {
                        "part_kind": "tool-return",
                        "tool_name": "shell_run",
                        "tool_call_id": "None",
                        "content": output,
                    },
                },
            )
        )

    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    assert rows[0].tool == "shell_run"
    assert rows[0].tool_input == '{"script": "lookup find"}'
    assert rows[0].observation == "find output"
    assert rows[1].tool == "shell_run"
    assert rows[1].tool_input == '{"script": "lookup out"}'
    assert rows[1].observation == "out output"


def test_prior_session_snapshot_is_threaded_into_request() -> None:
    prior = _compatible_session_snapshot()
    client = FakeAgentBackendRunClient()
    store = _FakeSessionStore(loaded=prior)
    qm = _FakeQueueManager()

    _run(_runner(client, store), qm)

    assert client.request is not None
    assert client.request.session_snapshot is prior


def test_snapshot_with_removed_optional_prompt_is_forwarded_to_runtime() -> None:
    compatible = _compatible_session_snapshot()
    snapshot = SessionSnapshot(
        layers={name: state for name, state in compatible.layers.items() if name != "agent_soul_prompt"}
    )
    client = FakeAgentBackendRunClient()
    store = _FakeSessionStore(loaded=snapshot)
    _run(_runner(client, store), _FakeQueueManager())
    assert client.request is not None
    assert client.request.session_snapshot is snapshot
    assert len(store.saved) == 1


def test_debug_session_scope_can_reuse_conversation_across_config_snapshots() -> None:
    prior = _compatible_session_snapshot()
    client = FakeAgentBackendRunClient()
    store = _FakeSessionStore(loaded=prior)
    qm = _FakeQueueManager()

    _runner(client, store).run(
        dify_context=_dify_ctx(),
        agent_id="agent-1",
        agent_config_snapshot_id="snap-new",
        agent_soul=_soul(),
        home_snapshot_id="home-1",
        conversation_id="conv-1",
        query="hello",
        message_id="msg-1",
        model_name="gpt-4o-mini",
        queue_manager=qm,
        session_scope_snapshot_id=None,
    )

    assert client.request is not None
    assert client.request.session_snapshot is prior
    assert store.resolved_scopes[0].agent_config_snapshot_id == "snap-new"
    assert store.saved[0][0].agent_config_snapshot_id == "snap-new"


def test_failed_run_raises_agent_backend_error() -> None:
    client = FakeAgentBackendRunClient(scenario=FakeAgentBackendScenario.FAILED)
    store = _FakeSessionStore()
    qm = _FakeQueueManager()

    with pytest.raises(AgentBackendRunFailedError, match="fake failure .*agent_run_id=fake-run-1"):
        _run(_runner(client, store), qm)
    # No message-end on failure; post-exit session state is still saved.
    assert not [e for e in qm.events if isinstance(e, QueueMessageEndEvent)]
    assert store.saved[0][2] == SessionSnapshot(layers={})


def test_failed_run_persists_partial_usage(sqlite_session: Session) -> None:
    sqlite_session.add(_message_record())
    sqlite_session.flush()

    with pytest.raises(AgentBackendRunFailedError, match="failed after model calls"):
        _run(_runner(_UsageFailedClient(), _FakeSessionStore()), _FakeQueueManager())

    sqlite_session.expire_all()
    message = sqlite_session.get(Message, "msg-1")
    assert message is not None
    assert message.message_tokens == 7
    assert message.answer_tokens == 5
    assert message.total_price == Decimal("0.12")
    assert message.provider_response_latency == 0.4
    assert message.message_metadata is not None
    assert json.loads(message.message_metadata)["usage"]["total_tokens"] == 12


def test_partial_usage_persistence_ignores_missing_message() -> None:
    AgentAppRunner._persist_message_usage(
        message_id="missing",
        usage=LLMUsage.from_metadata({"prompt_tokens": 2, "completion_tokens": 1}),
    )


@pytest.mark.parametrize("metadata", ["{", "[]"])
def test_partial_usage_persistence_recovers_invalid_metadata(metadata: str, sqlite_session: Session) -> None:
    message = _message_record()
    message.message_metadata = metadata
    sqlite_session.add(message)
    sqlite_session.flush()

    AgentAppRunner._persist_message_usage(
        message_id=message.id,
        usage=LLMUsage.from_metadata({"prompt_tokens": 2, "completion_tokens": 1}),
    )

    sqlite_session.expire_all()
    persisted = sqlite_session.get(Message, message.id)
    assert persisted is not None
    assert persisted.message_metadata is not None
    assert json.loads(persisted.message_metadata)["usage"]["total_tokens"] == 3


def test_partial_usage_persistence_rolls_back_database_error(monkeypatch: pytest.MonkeyPatch) -> None:
    session = MagicMock()
    session.get.side_effect = RuntimeError("database unavailable")
    monkeypatch.setattr(app_runner_module.db, "session", session)

    AgentAppRunner._persist_message_usage(
        message_id="msg-1",
        usage=LLMUsage.from_metadata({"prompt_tokens": 2, "completion_tokens": 1}),
    )

    session.rollback.assert_called_once()


@pytest.mark.parametrize("outcome", ["failed", "stopped"])
def test_snapshot_save_failure_preserves_original_app_outcome(outcome: str) -> None:
    store = _ExplodingSessionStore()
    queue_manager: _FakeQueueManager = _FakeQueueManager() if outcome == "failed" else _StoppedQueueManager()
    client = FakeAgentBackendRunClient(
        scenario=FakeAgentBackendScenario.FAILED if outcome == "failed" else FakeAgentBackendScenario.SUCCESS
    )
    expected_error = AgentBackendRunFailedError if outcome == "failed" else GenerateTaskStoppedError

    with pytest.raises(expected_error, match="fake failure" if outcome == "failed" else None):
        _run(_runner(client, store), queue_manager)

    assert store.save_attempts == [SessionSnapshot(layers={})]


@pytest.mark.parametrize(
    ("terminal_type", "expected_error"),
    [("failed", AgentBackendRunFailedError), ("cancelled", AgentBackendError)],
)
def test_terminal_without_snapshot_preserves_prior_app_session_without_write(
    terminal_type: str,
    expected_error: type[Exception],
) -> None:
    store = _FakeSessionStore()
    client = _TerminalWithoutSnapshotFakeAgentBackendRunClient(terminal_type=terminal_type)

    with pytest.raises(expected_error):
        _run(_runner(client, store), _FakeQueueManager())

    assert store.saved == []


def test_failed_run_prefers_run_failure_type_over_binding_lost_reason() -> None:
    client = _RunLimitBindingLostFakeAgentBackendRunClient()
    store = _FakeSessionStore()

    with pytest.raises(AgentBackendRunFailedError) as raised:
        _run(_runner(client, store), _FakeQueueManager())

    assert raised.value.error_type is RunFailureType.AGENT_RUN_LIMIT_EXCEEDED
    assert raised.value.reason == "binding_lost"


def test_agent_backend_failure_to_exception_maps_rate_limit_reason() -> None:
    err = app_runner_module._agent_backend_failure_to_exception(
        AgentBackendRunFailedInternalEvent(
            run_id="run-1",
            error="quota exceeded",
            reason="InvokeRateLimitError",
        )
    )

    assert isinstance(err, InvokeRateLimitError)
    assert str(err) == "quota exceeded"


def test_agent_backend_failure_to_exception_preserves_unknown_reason_context() -> None:
    err = app_runner_module._agent_backend_failure_to_exception(
        AgentBackendRunFailedInternalEvent(
            run_id="run-1",
            source_event_id="event-1",
            error="Knowledge retrieval failed",
            reason="knowledge_retrieve_failed",
        )
    )

    assert isinstance(err, AgentBackendRunFailedError)
    assert err.run_id == "run-1"
    assert err.reason == "knowledge_retrieve_failed"
    assert err.source_event_id == "event-1"
    assert err.detail == {
        "error": "Knowledge retrieval failed",
        "reason": "knowledge_retrieve_failed",
        "source_event_id": "event-1",
    }
    assert str(err) == "Knowledge retrieval failed (agent_run_id=run-1)"


def test_agent_backend_failure_to_exception_prefers_run_failure_type_over_known_reason() -> None:
    err = app_runner_module._agent_backend_failure_to_exception(
        AgentBackendRunFailedInternalEvent(
            run_id="run-1",
            error="run limit reached",
            error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED,
            reason="InvokeRateLimitError",
        )
    )

    assert isinstance(err, AgentBackendRunFailedError)
    assert err.error_type is RunFailureType.AGENT_RUN_LIMIT_EXCEEDED
    assert err.reason == "InvokeRateLimitError"
    assert err.detail == {
        "error": "run limit reached",
        "reason": "InvokeRateLimitError",
        "source_event_id": None,
    }


def test_stopped_task_waits_for_cancelled_snapshot_and_saves_session() -> None:
    client = _RecordingFakeAgentBackendRunClient()
    store = _FakeSessionStore()
    qm = _StoppedQueueManager()

    with pytest.raises(GenerateTaskStoppedError):
        _run(_runner(client, store), qm)

    assert client.cancelled_run_ids == ["fake-run-1"]
    assert len(store.saved) == 1
    assert store.saved[0][2] == SessionSnapshot(layers={})


def test_stopped_task_persists_partial_usage(sqlite_session: Session) -> None:
    sqlite_session.add(_message_record())
    sqlite_session.flush()
    client = _UsageCancellationClient()

    with pytest.raises(GenerateTaskStoppedError):
        _run(_runner(client, _FakeSessionStore()), _StoppedQueueManager())

    sqlite_session.expire_all()
    message = sqlite_session.get(Message, "msg-1")
    assert message is not None
    assert message.message_tokens == 13
    assert message.answer_tokens == 8
    assert message.total_price == Decimal("0.21")
    assert message.message_metadata is not None
    assert json.loads(message.message_metadata)["usage"]["total_tokens"] == 21


def test_stop_during_terminal_response_close_persists_snapshot_and_usage(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Keep the succeeded backend result when Stop becomes visible during SSE cleanup."""
    with sqlite_session_factory.begin() as session:
        app = make_app(app_id="app-1", tenant_id="tenant-1", mode=AppMode.AGENT)
        workspace = AgentWorkspace(
            tenant_id=app.tenant_id,
            app_id=app.id,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id="conv-1",
            owner_scope_key="root",
            backend_workspace_ref="backend-workspace-1",
        )
        binding = AgentWorkspaceBinding(
            tenant_id=app.tenant_id,
            app_id=app.id,
            workspace_id=workspace.id,
            agent_id="agent-1",
            agent_config_version_id="snap-1",
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            base_home_snapshot_id="home-1",
            backend_binding_ref="backend-binding-1",
        )
        conversation = make_conversation(
            conversation_id="conv-1",
            app_id=app.id,
            mode=AppMode.AGENT,
            from_source=ConversationFromSource.API,
            from_end_user_id="user-1",
            invoke_from=ModelInvokeFrom.WEB_APP,
            agent_workspace_binding_id=binding.id,
        )
        session.add_all([app, conversation, workspace, binding, _message_record()])
        binding_id = binding.id

    queue = _FakeQueueManager()
    snapshot = SessionSnapshot(layers={"history": {"messages": []}})
    terminal = RunSucceededEvent(
        run_id="run-1",
        id="1-0",
        data=RunSucceededEventData(
            output="answer",
            session_snapshot=snapshot,
            usage=AgentRunUsage(prompt_tokens=7, completion_tokens=5, total_price=Decimal("0.12")),
        ),
    )

    class StopOnCloseStream(httpx.SyncByteStream):
        @override
        def __iter__(self) -> Iterator[bytes]:
            yield f"data: {terminal.model_dump_json()}\n\n".encode()

        @override
        def close(self) -> None:
            queue.request_stop()

    requests: list[tuple[str, str]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path == "/runs":
            return httpx.Response(201, json={"run_id": "run-1", "status": "running"})
        if request.url.path == "/runs/run-1/events/sse":
            return httpx.Response(200, stream=StopOnCloseStream())
        return httpx.Response(409, json={"detail": "Run already succeeded"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
        client = DifyAgentBackendRunClient(Client(base_url="http://agent-backend", sync_http_client=http_client))
        with pytest.raises(GenerateTaskStoppedError):
            _run(_runner(client, AgentAppWorkspaceStore()), queue)

    assert requests == [("POST", "/runs"), ("GET", "/runs/run-1/events/sse")]
    with sqlite_session_factory() as observer:
        message = observer.get_one(Message, "msg-1")
        assert (message.message_tokens, message.answer_tokens, message.total_price) == (7, 5, Decimal("0.12"))
        assert observer.get_one(AgentWorkspaceBinding, binding_id).session_snapshot == snapshot.model_dump_json()


def test_cancel_and_wait_failure_preserves_stopped_app_outcome() -> None:
    client = _CancelAndWaitFailingClient()
    store = _FakeSessionStore()

    with pytest.raises(GenerateTaskStoppedError):
        _run(_runner(client, store), _StoppedQueueManager())

    assert client.cancel_after == [None]
    assert store.saved == []


def test_terminal_output_to_answer_handles_plain_string_and_dict() -> None:
    assert AgentAppRunner._terminal_output_to_answer(None) == ""
    assert AgentAppRunner._terminal_output_to_answer("plain text") == "plain text"
    assert AgentAppRunner._terminal_output_to_answer({"text": "hi"}) == "hi"
    assert AgentAppRunner._terminal_output_to_answer({"a": 1}) == '{"a": 1}'


def test_run_forwards_inputs_to_runtime_context(monkeypatch: pytest.MonkeyPatch) -> None:
    contexts: list[AgentAppRuntimeBuildContext] = []
    build = AgentAppRuntimeRequestBuilder.build

    def record_build(
        self: AgentAppRuntimeRequestBuilder,
        context: AgentAppRuntimeBuildContext,
    ) -> AgentAppRuntimeRequest:
        contexts.append(context)
        return build(self, context)

    monkeypatch.setattr(AgentAppRuntimeRequestBuilder, "build", record_build)
    runner = _runner(FakeAgentBackendRunClient(), _FakeSessionStore())
    inputs = {"name": "世界", "count": 0}
    runner.run(
        dify_context=_dify_ctx(),
        agent_id="agent-1",
        agent_config_snapshot_id="snap-1",
        agent_soul=_soul(),
        home_snapshot_id="home-1",
        conversation_id="conv-1",
        query="hello",
        inputs=inputs,
        message_id="msg-1",
        model_name="gpt-4o-mini",
        queue_manager=_FakeQueueManager(),
    )
    assert len(contexts) == 1
    assert contexts[0].inputs == inputs
    assert contexts[0].user_query == "hello"


class _FinalizationClient(_RecordingFakeAgentBackendRunClient):
    def __init__(
        self,
        outcome: str,
        *,
        scoped_session: Session,
        check_chat_history: Callable[[], None],
        cancel_fails: bool = False,
    ) -> None:
        super().__init__(run_id="run-1")
        self.outcome = outcome
        self.scoped_session = scoped_session
        self.check_chat_history = check_chat_history
        self.cancel_fails = cancel_fails

    @override
    def create_run(self, request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        """Accept the runtime request only after its preparation transaction has closed."""
        assert not self.scoped_session.in_transaction()
        return super().create_run(request, timeout_seconds=timeout_seconds)

    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        assert not self.scoped_session.in_transaction()
        # These real process events would create thoughts on the normal chat path.
        process_events = iter(_ProcessStreamingFakeAgentBackendRunClient().stream_events(run_id))
        yield from (event for event in process_events if not isinstance(event, RunSucceededEvent))
        self.check_chat_history()
        snapshot = SessionSnapshot(layers={"history": {"finalization": "FINISHED"}})
        usage = AgentRunUsage(prompt_tokens=13, completion_tokens=8)
        if self.outcome == "stream_error":
            raise RuntimeError("finalization stream interrupted")
        if self.outcome == "success":
            yield RunSucceededEvent(
                id="7-0",
                run_id=run_id,
                data=RunSucceededEventData(output="FINISHED", session_snapshot=snapshot, usage=usage),
            )
        elif self.outcome == "cancelled":
            yield RunCancelledEvent(
                id="7-0", run_id=run_id, data=RunCancelledEventData(session_snapshot=snapshot, usage=usage)
            )
        elif self.outcome != "eof":
            yield RunFailedEvent(
                id="7-0",
                run_id=run_id,
                data=RunFailedEventData(
                    error="finalization failed",
                    session_snapshot=snapshot,
                    usage=usage,
                    reason={"binding_lost": "binding_lost", "provider_auth": "InvokeAuthorizationError"}.get(
                        self.outcome
                    ),
                ),
            )

    @override
    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        result = super().cancel_run_and_wait(run_id, request, after=after, timeout_seconds=timeout_seconds)
        if self.cancel_fails:
            raise RuntimeError("cancellation failed")
        return result


@pytest.mark.parametrize(
    ("outcome", "cancel_fails", "expected_error", "expected_message"),
    [
        ("success", False, None, None),
        ("failed", False, AgentBackendRunFailedError, "finalization failed"),
        ("cancelled", False, AgentBackendError, "Agent backend run did not complete successfully."),
        (
            "binding_lost",
            False,
            AgentBackendError,
            "The retained agent working environment is no longer available.",
        ),
        ("provider_auth", False, InvokeAuthorizationError, "finalization failed"),
        ("eof", False, AgentBackendError, "Agent backend run did not complete successfully."),
        ("stream_error", False, RuntimeError, "finalization stream interrupted"),
        ("stream_error", True, RuntimeError, "finalization stream interrupted"),
    ],
)
def test_finalization_preserves_chat_records_and_binding_history(
    outcome: str,
    cancel_fails: bool,
    expected_error: type[Exception] | None,
    expected_message: str | None,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    config_overrides: Callable[..., None],
) -> None:
    """Retain only the existing chat history during and after each finalization outcome."""
    config_overrides(APP_MAX_EXECUTION_TIME=60)
    history = _compatible_session_snapshot()
    workspace = AgentWorkspace(
        id="workspace-1",
        tenant_id="tenant-1",
        app_id="app-1",
        owner_type=AgentWorkspaceOwnerType.BUILD_DRAFT,
        owner_id="build-1",
        owner_scope_key="root",
        backend_workspace_ref="backend-workspace-1",
    )
    binding = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workspace_id=workspace.id,
        agent_id="agent-1",
        agent_config_version_id="build-1",
        agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT,
        base_home_snapshot_id="home-1",
        backend_binding_ref="backend-binding-1",
        session_snapshot=history.model_dump_json(),
    )
    draft = AgentConfigDraft(
        id="build-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        account_id="user-1",
        config_snapshot=_soul(),
        home_snapshot_id="home-1",
        agent_workspace_binding_id=binding.id,
    )
    existing_message = _message_record()
    existing_message.from_source = ConversationFromSource.CONSOLE
    existing_message.from_account_id = "user-1"
    existing_message.from_end_user_id = None
    existing_message.invoke_from = ModelInvokeFrom.DEBUGGER
    sqlite_session.add_all(
        [
            make_account(account_id="user-1"),
            make_app(mode=AppMode.AGENT),
            make_conversation(
                conversation_id="conv-1",
                mode=AppMode.AGENT,
                dialogue_count=1,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id="user-1",
            ),
            existing_message,
            workspace,
            binding,
            draft,
        ]
    )
    sqlite_session.commit()
    before = [
        sqlite_session.execute(select(model.__table__)).all()
        for model in (Conversation, Message, MessageAgentThought, AgentWorkspaceBinding)
    ]
    sqlite_session.rollback()

    history_checked = False

    def check_chat_history() -> None:
        """Read committed history from a fresh session before the runtime emits its terminal event."""
        nonlocal history_checked
        page = MessageRepository(session_factory=sqlite_session_factory).get_console_message_page(
            app_id="app-1",
            app_owner_tenant_id="tenant-1",
            account_id="user-1",
            conversation_id="conv-1",
            first_id=None,
            limit=20,
        )
        assert [(item.record.id, item.record.query) for item in page.data] == [("msg-1", "hello")]
        with sqlite_session_factory() as observer:
            assert observer.scalar(select(func.count()).select_from(Message)) == 1
            assert observer.scalar(select(func.count()).select_from(MessageAgentThought)) == 0
        history_checked = True

    scoped_read_opened = False

    def resolve_model_profile(**_kwargs: object) -> ModelRuntimeProfile:
        """Open a scoped read during runtime assembly, as model and tool resolution may do."""
        nonlocal scoped_read_opened
        assert sqlite_session.scalar(select(Conversation.id)) == "conv-1"
        assert sqlite_session.in_transaction()
        scoped_read_opened = True
        return ModelRuntimeProfile(None, [])

    monkeypatch.setattr("core.app.llm.model_access.resolve_model_runtime_profile", resolve_model_profile)
    hooks = RecordingTracingHooks(None)
    trace_app = Flask(__name__)
    bind_tracing(trace_app, scopes=StoredPolicyTraceScopes(untraced_scopes()), hooks=hooks)
    client = _FinalizationClient(
        outcome, scoped_session=sqlite_session, check_chat_history=check_chat_history, cancel_fails=cancel_fails
    )
    runner = AgentAppRunner(
        request_builder=AgentAppRuntimeRequestBuilder(),
        agent_backend_client=client,
        event_adapter=AgentBackendRunEventAdapter(),
        session_store=AgentAppWorkspaceStore(),
        text_delta_debounce_seconds=0,
    )
    expectation = nullcontext() if expected_error is None else pytest.raises(expected_error, match=expected_message)
    with trace_app.app_context(), expectation as exc_info:
        _run_finalization(runner)
    assert scoped_read_opened
    assert history_checked
    if expected_error is not None:
        assert exc_info is not None
        assert type(exc_info.value) is expected_error
    assert client.request is not None
    assert client.request.session_snapshot == history
    assert UUID(client.request.idempotency_key).version == 4
    config_layer = next(layer for layer in client.request.composition.layers if layer.name == "config")
    assert config_layer.config["config_version"] == {"id": "build-1", "kind": "build_draft", "writable": True}
    prompt_layer = next(layer for layer in client.request.composition.layers if layer.name == "agent_app_user_prompt")
    prompt = DifyUserPromptLayerConfig.model_validate(prompt_layer.config).text
    assert "Build chat message history" in prompt
    assert "update the build-draft config note" in prompt
    assert "respond FINISHED" in prompt
    assert client.cancelled_run_ids == (["run-1"] if outcome == "stream_error" else [])
    assert client.cancel_after == (["5-0"] if outcome == "stream_error" else [])
    assert client.cancel_timeouts == ([5.0] if outcome == "stream_error" else [])
    if cancel_fails:
        assert "Failed to cancel Agent App finalization run: run_id=run-1" in caplog.text
    assert hooks.agent_apps == []
    assert hooks.terminals == []
    assert count_agent_debug_conversation_messages(sqlite_session, conversation_id="conv-1") == 1
    after = [
        sqlite_session.execute(select(model.__table__)).all()
        for model in (Conversation, Message, MessageAgentThought, AgentWorkspaceBinding)
    ]
    assert after == before


@pytest.mark.parametrize("close_fails", [False, True])
def test_finalization_closes_event_stream_before_cancelling_after_adapter_error(
    close_fails: bool,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancel from the offending event after releasing the stream and retain the adapter error."""
    config_overrides(APP_MAX_EXECUTION_TIME=60)
    adapter_error = RuntimeError("event adaptation failed")
    original_adapt = AgentBackendRunEventAdapter.adapt
    stream_closed = False

    def adapt(self: AgentBackendRunEventAdapter, event: RunEvent) -> list[AgentBackendInternalEvent]:
        if isinstance(event, PydanticAIStreamRunEvent):
            raise adapter_error
        return original_adapt(self, event)

    class ObservedStreamClient(_RecordingFakeAgentBackendRunClient):
        @override
        def stream_events(
            self,
            run_id: str,
            *,
            after: str | None = None,
            timeout_seconds: float | None = None,
            should_stop: Callable[[], bool] | None = None,
        ) -> Iterator[RunEvent]:
            nonlocal stream_closed
            try:
                yield from _ProcessStreamingFakeAgentBackendRunClient().stream_events(
                    run_id, after=after, timeout_seconds=timeout_seconds, should_stop=should_stop
                )
            finally:
                stream_closed = True
                if close_fails:
                    raise AgentBackendTransportError("response close failed")

        @override
        def cancel_run_and_wait(
            self,
            run_id: str,
            request: CancelRunRequest | None = None,
            *,
            after: str | None = None,
            timeout_seconds: float | None = None,
        ) -> RunCancelledEvent:
            assert stream_closed
            return super().cancel_run_and_wait(run_id, request, after=after, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(AgentBackendRunEventAdapter, "adapt", adapt)
    client = ObservedStreamClient(run_id="run-1")
    with pytest.raises(RuntimeError, match="event adaptation failed") as caught:
        _run_finalization(_runner(client, _FakeSessionStore()))

    assert caught.value is adapter_error
    assert client.cancelled_run_ids == ["run-1"]
    assert client.cancel_after == ["2-0"]
    assert client.cancel_timeouts == [5.0]


@pytest.mark.parametrize(
    ("execution_timeout", "stream_error", "stream_end"),
    [
        (1, None, 101.0),
        (1, AgentBackendTimeoutError("SSE stream exceeded its timeout"), nextafter(101.0, 100.0)),
        (0, AgentBackendTimeoutError("SSE transport timed out"), 100.5),
    ],
)
def test_finalization_cancels_the_created_run_on_stream_timeout(
    execution_timeout: int,
    stream_error: Exception | None,
    stream_end: float,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the remaining budget if configured and cancel on deadline or transport timeout."""
    config_overrides(APP_MAX_EXECUTION_TIME=execution_timeout)
    client = _RecordingFakeAgentBackendRunClient(run_id="run-1")
    now = 100.0
    monkeypatch.setattr(app_runner_module.time, "monotonic", lambda: now)
    create = client.create_run

    def create_run(request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        nonlocal now
        assert timeout_seconds == (1.0 if execution_timeout else None)
        now = 100.25
        return create(request, timeout_seconds=timeout_seconds)

    def stream_events(
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        """Report EOF at the execution deadline or an SDK timeout."""
        nonlocal now
        assert after is None
        assert timeout_seconds == (0.75 if execution_timeout else None)
        assert should_stop is None
        yield RunStartedEvent(id="3-0", run_id=run_id)
        now = stream_end
        if stream_error is not None:
            raise stream_error

    monkeypatch.setattr(client, "create_run", create_run)
    monkeypatch.setattr(client, "stream_events", stream_events)
    store = _FakeSessionStore()
    with pytest.raises(AgentBackendError, match=r"^Build chat finalization timed out\.$") as caught:
        _run_finalization(_runner(client, store))
    assert caught.value.__cause__ is stream_error
    assert client.cancelled_run_ids == ["run-1"]
    assert client.cancel_after == ["3-0"]
    assert client.cancel_timeouts == ([1.0] if execution_timeout else [5.0])
    assert store.saved == []


def test_finalization_cancels_and_maps_exhausted_sse_read_timeouts(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep the timeout classification across the SDK and API wrapper before the app deadline."""
    config_overrides(APP_MAX_EXECUTION_TIME=60)
    monkeypatch.setattr("dify_agent.client._client._sleep_sync", lambda _seconds: None)

    class StalledEventStream(httpx.SyncByteStream):
        @override
        def __iter__(self) -> Iterator[bytes]:
            yield b": heartbeat\n\n"
            raise httpx.ReadTimeout("stream stalled")

    cancelled = RunCancelledEvent(id="1-0", run_id="run-1")
    responses = iter(
        [
            httpx.Response(201, json={"run_id": "run-1", "status": "running"}),
            httpx.Response(200, stream=StalledEventStream()),
            httpx.Response(200, stream=StalledEventStream()),
            httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"}),
            httpx.Response(200, text=f"data: {cancelled.model_dump_json()}\n\n"),
        ]
    )
    requests: list[tuple[str, str]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
        sdk = Client(base_url="http://agent-backend", sync_http_client=http_client)
        client = DifyAgentBackendRunClient(sdk, stream_max_reconnects=1)
        with pytest.raises(AgentBackendError, match=r"^Build chat finalization timed out\.$") as caught:
            _run_finalization(_runner(client, _FakeSessionStore()))

    cause = caught.value.__cause__
    assert isinstance(cause, AgentBackendTimeoutError)
    assert str(cause) == "SSE stream reconnect attempts exhausted"
    assert requests == [
        ("POST", "/runs"),
        ("GET", "/runs/run-1/events/sse"),
        ("GET", "/runs/run-1/events/sse"),
        ("POST", "/runs/run-1/cancel"),
        ("GET", "/runs/run-1/events/sse"),
    ]
    assert "Failed to cancel Agent App finalization run" not in caplog.text


def test_finalization_skips_event_stream_after_run_creation_exhausts_budget(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The accepted run is cancelled without subscribing if creation used the budget."""
    config_overrides(APP_MAX_EXECUTION_TIME=10)
    client = _RecordingFakeAgentBackendRunClient(run_id="run-1")
    now = 100.0
    create = client.create_run

    def create_run(request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        nonlocal now
        assert timeout_seconds == 10.0
        now = 110.0
        return create(request, timeout_seconds=timeout_seconds)

    def unexpected_stream(*_args: object, **_kwargs: object) -> Iterator[RunEvent]:
        pytest.fail("An expired run must be cancelled without opening its event stream")

    monkeypatch.setattr(app_runner_module.time, "monotonic", lambda: now)
    monkeypatch.setattr(client, "create_run", create_run)
    monkeypatch.setattr(client, "stream_events", unexpected_stream)

    with pytest.raises(AgentBackendError, match=r"^Build chat finalization timed out\.$"):
        _run_finalization(_runner(client, _FakeSessionStore()))

    assert client.cancelled_run_ids == ["run-1"]
    assert client.cancel_after == [None]
    assert client.cancel_timeouts == [5.0]


@pytest.mark.parametrize(
    ("error_type", "finished_at", "maps_to_timeout"),
    [
        pytest.param(AgentBackendTimeoutError, 100.5, True, id="backend-timeout"),
        pytest.param(AgentBackendTransportError, 101.0, True, id="deadline-reached"),
        pytest.param(AgentBackendTransportError, 100.5, False, id="transport-error-before-deadline"),
    ],
)
def test_finalization_reports_create_run_failure_without_streaming_or_cancelling(
    error_type: type[AgentBackendError],
    finished_at: float,
    maps_to_timeout: bool,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no run ID, map timeout failures and preserve other errors raised before the deadline."""
    config_overrides(APP_MAX_EXECUTION_TIME=1)
    client = _RecordingFakeAgentBackendRunClient()
    now = 100.0
    error = error_type("create run request failed")

    def create_run(_request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        nonlocal now
        assert timeout_seconds == 1.0
        now = finished_at
        raise error

    def unexpected_stream(*_args: object, **_kwargs: object) -> Iterator[RunEvent]:
        pytest.fail("Failed creation leaves no run to stream")

    monkeypatch.setattr(app_runner_module.time, "monotonic", lambda: now)
    monkeypatch.setattr(client, "create_run", create_run)
    monkeypatch.setattr(client, "stream_events", unexpected_stream)

    with pytest.raises(AgentBackendError) as caught:
        _run_finalization(_runner(client, _FakeSessionStore()))

    if maps_to_timeout:
        assert str(caught.value) == "Build chat finalization timed out."
        assert caught.value.__cause__ is error
    else:
        assert caught.value is error
    assert client.cancelled_run_ids == []
    assert client.cancel_timeouts == []


def test_run_forwards_difyctl_pat_encrypted_to_runtime_context(monkeypatch: pytest.MonkeyPatch) -> None:
    contexts: list[AgentAppRuntimeBuildContext] = []
    build = AgentAppRuntimeRequestBuilder.build

    def record_build(
        self: AgentAppRuntimeRequestBuilder,
        context: AgentAppRuntimeBuildContext,
    ) -> AgentAppRuntimeRequest:
        contexts.append(context)
        return build(self, context)

    monkeypatch.setattr(AgentAppRuntimeRequestBuilder, "build", record_build)
    monkeypatch.setattr(
        "core.workflow.nodes.agent_v2.runtime_request_builder.decrypt_token",
        lambda tenant_id, ciphertext: f"decrypted:{tenant_id}:{ciphertext}",
    )
    runner = _runner(FakeAgentBackendRunClient(), _FakeSessionStore())
    runner.run(
        dify_context=_dify_ctx(),
        agent_id="agent-1",
        agent_config_snapshot_id="snap-1",
        agent_soul=_soul(),
        home_snapshot_id="home-1",
        conversation_id="conv-1",
        query="hello",
        inputs={},
        message_id="msg-1",
        model_name="gpt-4o-mini",
        queue_manager=_FakeQueueManager(),
        difyctl_pat_encrypted="enc:runner-pat",
    )
    assert len(contexts) == 1
    assert contexts[0].difyctl_pat_encrypted == "enc:runner-pat"


@pytest.fixture
def activity_message(sqlite_session: Session) -> None:
    """Persist the real owning message before recording or replaying its tool calls."""
    sqlite_session.add(_message_record())
    sqlite_session.commit()


_ACTIVITY_RUN_ID = "activity-run"
_ACTIVITY_TOOL_IDENTITY = '["plugin","langgenius/github/github","search"]'


def _activity_call(call_id: str, *, index: int | None = None) -> PydanticAIStreamRunEvent:
    part = ToolCallPart(tool_name="search", args={"query": call_id}, tool_call_id=call_id)
    data = FunctionToolCallEvent(part=part) if index is None else PartStartEvent(index=index, part=part)
    return PydanticAIStreamRunEvent(run_id=_ACTIVITY_RUN_ID, data=data)


def _activity_result(
    call_id: str,
    *,
    call_limit: ToolCallLimitMetadata | None = None,
    execution_failed: bool = False,
    validation_failed: bool = False,
    observation: str = "found repositories",
) -> PydanticAIStreamRunEvent:
    metadata: dict[str, object] = {}
    if call_limit is not None:
        metadata[TOOL_CALL_LIMIT_METADATA_KEY] = call_limit.model_dump(mode="json")
    if execution_failed:
        metadata[TOOL_EXECUTION_FAILED_METADATA_KEY] = True
    if validation_failed:
        metadata[TOOL_VALIDATION_FAILED_METADATA_KEY] = True
    return PydanticAIStreamRunEvent(
        run_id=_ACTIVITY_RUN_ID,
        data=FunctionToolResultEvent(
            part=ToolReturnPart(tool_name="search", tool_call_id=call_id, content=observation, metadata=metadata)
        ),
    )


def _deliver_activity_event(recorder: app_runner_module._AgentProcessRecorder, event: RunEvent) -> None:
    internal = [
        item for item in AgentBackendRunEventAdapter().adapt(event) if isinstance(item, AgentBackendStreamInternalEvent)
    ]
    assert len(internal) == 1
    recorder.handle_stream_event(internal[0])


def _activity_terminal(status: str, *reserved_ids: str) -> RunSucceededEvent | RunFailedEvent | RunCancelledEvent:
    summaries: dict[str, ToolCallLimitSnapshot] = {}
    if reserved_ids:
        summaries[hashlib.sha256(_ACTIVITY_TOOL_IDENTITY.encode()).hexdigest()] = ToolCallLimitSnapshot(
            tool_identity=_ACTIVITY_TOOL_IDENTITY,
            limit=3,
            used=len(reserved_ids),
            call_ids={
                hashlib.sha256(call_id.encode()).hexdigest(): index for index, call_id in enumerate(reserved_ids, 1)
            },
        )
    if status == "succeeded":
        return RunSucceededEvent(
            run_id=_ACTIVITY_RUN_ID,
            data=RunSucceededEventData(output={"text": "done"}, session_snapshot=SessionSnapshot()),
            tool_call_limits=summaries,
        )
    if status == "failed":
        return RunFailedEvent(
            run_id=_ACTIVITY_RUN_ID,
            data=RunFailedEventData(error="run failed", session_snapshot=SessionSnapshot()),
            tool_call_limits=summaries,
        )
    assert status == "cancelled"
    return RunCancelledEvent(
        run_id=_ACTIVITY_RUN_ID,
        data=RunCancelledEventData(reason="stopped", session_snapshot=SessionSnapshot()),
        tool_call_limits=summaries,
    )


def _finish_activity(recorder: app_runner_module._AgentProcessRecorder, event: RunEvent) -> None:
    terminals = [
        item
        for item in AgentBackendRunEventAdapter().adapt(event)
        if isinstance(
            item,
            AgentBackendRunSucceededInternalEvent
            | AgentBackendRunFailedInternalEvent
            | AgentBackendRunCancelledInternalEvent,
        )
    ]
    assert len(terminals) == 1
    recorder.finish(terminals[0])


def _stored_activity(row: MessageAgentThought) -> AgentToolActivity:
    activity = agent_tool_activity_from_metadata(row.tool_meta)
    assert activity is not None
    return activity


@pytest.mark.usefixtures("activity_message")
def test_tool_activity_persists_parallel_same_name_calls_without_reusing_an_active_index(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    # Native part indexes can be reused across calls; stable ids remain distinct.
    _deliver_activity_event(recorder, _activity_call("first", index=0))
    _deliver_activity_event(recorder, _activity_call("second", index=0))
    _deliver_activity_event(recorder, _activity_call("first"))
    _deliver_activity_event(recorder, _activity_call("second"))
    successful = ToolCallLimitMetadata(
        tool_identity=_ACTIVITY_TOOL_IDENTITY, limit=3, used=1, execution_status="executed"
    )
    failed = ToolCallLimitMetadata(tool_identity=_ACTIVITY_TOOL_IDENTITY, limit=3, used=2, execution_status="executed")
    _deliver_activity_event(
        recorder, _activity_result("second", call_limit=failed, execution_failed=True, observation="timeout")
    )
    _deliver_activity_event(recorder, _activity_result("first", call_limit=successful))
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    by_call = {_stored_activity(row).tool_call_id: row for row in rows}
    assert by_call["first"].tool_input == '{"query": "first"}'
    assert by_call["second"].tool_input == '{"query": "second"}'
    assert _stored_activity(by_call["first"]).status == "succeeded"
    assert _stored_activity(by_call["second"]).status == "failed"
    assert _stored_activity(by_call["second"]).call_limit == failed
    assert by_call["second"].observation == "timeout"


@pytest.mark.usefixtures("activity_message")
def test_tool_activity_replay_is_idempotent_in_one_recorder_and_after_reconstruction(sqlite_session: Session) -> None:
    queue = _FakeQueueManager()
    labels = {"search": I18nObject(en_US="Search", zh_Hans="搜索").to_dict()}
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue, tool_labels=labels
    )
    labels["search"]["en_US"] = "Renamed"
    call = _activity_call("first")
    result = _activity_result("first")
    _deliver_activity_event(recorder, call)
    _deliver_activity_event(recorder, result)
    original = _thought_rows(sqlite_session)[0]
    assert original.tool_labels["search"]["en_US"] == "Search"
    assert original.tool_labels["search"]["zh_Hans"] == "搜索"
    event_count = len(queue.events)
    for replay_event in (call, result):
        _deliver_activity_event(recorder, replay_event)
    assert len(_thought_rows(sqlite_session)) == 1
    assert len(queue.events) == event_count
    reconstructed = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue, tool_labels=labels
    )
    for replay_event in (call, result):
        _deliver_activity_event(reconstructed, replay_event)
    assert len(_thought_rows(sqlite_session)) == 1
    assert len(queue.events) == event_count
    _deliver_activity_event(reconstructed, _activity_call("new-call"))
    _deliver_activity_event(reconstructed, _activity_result("new-call"))
    rows = _thought_rows(sqlite_session)
    assert [row.position for row in rows] == [1, 2]
    assert rows[0].id == original.id
    assert rows[0].tool_labels["search"]["en_US"] == "Search"
    assert rows[1].tool_labels["search"]["en_US"] == "Renamed"
    assert [_stored_activity(row).tool_call_id for row in rows] == ["first", "new-call"]


@pytest.mark.parametrize("failure", ["denied", "execution", "validation"])
@pytest.mark.usefixtures("activity_message")
def test_tool_activity_records_runtime_failure_dispositions_independently_of_observation_text(
    sqlite_session: Session, failure: str
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    _deliver_activity_event(recorder, _activity_call("call"))
    if failure == "denied":
        metadata = ToolCallLimitMetadata(
            tool_identity=_ACTIVITY_TOOL_IDENTITY,
            limit=3,
            used=3,
            execution_status="not_executed",
            reason="call_limit_reached",
        )
        observation = "untrusted success-looking text"
        result = _activity_result("call", call_limit=metadata, observation=observation)
        expected_status = "not_executed"
    elif failure == "execution":
        metadata = ToolCallLimitMetadata(
            tool_identity=_ACTIVITY_TOOL_IDENTITY, limit=3, used=1, execution_status="executed"
        )
        observation = "provider unavailable"
        result = _activity_result("call", call_limit=metadata, execution_failed=True, observation=observation)
        expected_status = "failed"
    else:
        metadata = None
        observation = "invalid tool input"
        result = _activity_result("call", validation_failed=True, observation=observation)
        expected_status = "failed"
    _deliver_activity_event(recorder, result)
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    activity = _stored_activity(rows[0])
    assert activity.id == f"{_ACTIVITY_RUN_ID}:call"
    assert activity.status == expected_status
    assert activity.call_limit == metadata
    assert rows[0].observation == observation


@pytest.mark.parametrize("terminal_status", ["succeeded", "failed", "cancelled"])
@pytest.mark.usefixtures("activity_message")
def test_tool_activity_terminal_summary_marks_pending_reservations_without_regressing_completed_calls(
    sqlite_session: Session, terminal_status: str
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    for call_id in ("complete", "pending", "not-reserved"):
        _deliver_activity_event(recorder, _activity_call(call_id))
    confirmed = ToolCallLimitMetadata(
        tool_identity=_ACTIVITY_TOOL_IDENTITY, limit=3, used=1, execution_status="executed"
    )
    _deliver_activity_event(recorder, _activity_result("complete", call_limit=confirmed))
    terminal = _activity_terminal(terminal_status, "complete", "pending")
    _finish_activity(recorder, terminal)
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 3
    activities = {_stored_activity(row).tool_call_id: _stored_activity(row) for row in rows}
    assert activities["complete"].status == "succeeded"
    assert activities["complete"].call_limit == confirmed
    pending = activities["pending"]
    assert pending.status == ("cancelled" if terminal_status == "cancelled" else "failed")
    assert pending.call_limit is not None
    assert pending.call_limit.execution_status == "unconfirmed"
    assert pending.call_limit.limit == 3
    assert pending.call_limit.used == 2
    assert activities["not-reserved"].call_limit is None
    event_count = len(queue.events)
    _finish_activity(recorder, terminal)
    assert len(queue.events) == event_count
    assert len(_thought_rows(sqlite_session)) == 3


@pytest.mark.usefixtures("activity_message")
def test_stopped_queue_does_not_prevent_all_pending_tool_summaries_from_being_committed(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    for call_id in ("first", "second"):
        _deliver_activity_event(recorder, _activity_call(call_id))
    before_stop_events = len(queue.events)
    queue.request_stop()
    _finish_activity(recorder, _activity_terminal("cancelled", "first", "second"))
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    activities = [_stored_activity(row) for row in rows]
    assert all(activity.status == "cancelled" and activity.call_limit is not None for activity in activities)
    assert [activity.call_limit.used for activity in activities if activity.call_limit is not None] == [1, 2]
    assert len(queue.events) == before_stop_events


class _ActivityEventClient(_RecordingFakeAgentBackendRunClient):
    """In-memory Agent run port using the real public event and cancellation DTOs."""

    def __init__(
        self,
        *,
        terminal_status: str,
        stop_queue: _FakeQueueManager | None = None,
        cleanup_only: bool = False,
        pending_text: bool = False,
    ) -> None:
        super().__init__(run_id=_ACTIVITY_RUN_ID)
        self._terminal_status = terminal_status
        self._stop_queue = stop_queue
        self._cleanup_only = cleanup_only
        self._pending_text = pending_text

    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, timeout_seconds, should_stop
        assert run_id == _ACTIVITY_RUN_ID
        yield _activity_call("pending")
        if self._pending_text:
            yield PydanticAIStreamRunEvent(
                run_id=run_id,
                data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="pending answer")),
                agent_message_delta="pending answer",
            )
        if self._stop_queue is not None:
            self._stop_queue.request_stop()
        if self._cleanup_only:
            yield PydanticAIStreamRunEvent(
                run_id=run_id, data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="late delta"))
            )
        else:
            yield _activity_terminal(self._terminal_status, "pending")

    @override
    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        self.cancel_after.append(after)
        self.cancel_timeouts.append(timeout_seconds)
        self.cancel_run(run_id, request)
        terminal = _activity_terminal("cancelled", "pending")
        assert isinstance(terminal, RunCancelledEvent)
        return terminal


@pytest.mark.parametrize("terminal_status", ["succeeded", "failed", "cancelled"])
@pytest.mark.usefixtures("activity_message")
def test_agent_app_consume_stream_persists_terminal_tool_summary_before_finishing_or_raising(
    sqlite_session: Session, terminal_status: str
) -> None:
    queue = _FakeQueueManager()
    client = _ActivityEventClient(terminal_status=terminal_status)
    runner = _runner(client, _FakeSessionStore())
    if terminal_status == "succeeded":
        _run(runner, queue)
    else:
        with pytest.raises(AgentBackendError):
            _run(runner, queue)
    rows = [row for row in _thought_rows(sqlite_session) if row.tool]
    assert len(rows) == 1
    activity = _stored_activity(rows[0])
    assert activity.status == ("cancelled" if terminal_status == "cancelled" else "failed")
    assert activity.call_limit is not None
    assert activity.call_limit.execution_status == "unconfirmed"
    assert activity.call_limit.used == 1
    assert activity.call_limit.limit == 3


@pytest.mark.parametrize("cleanup_only", [False, True])
@pytest.mark.usefixtures("activity_message")
def test_agent_app_cancel_paths_persist_tool_summary_when_stop_arrives_after_call(
    sqlite_session: Session, cleanup_only: bool
) -> None:
    queue = _FakeQueueManager()
    client = _ActivityEventClient(terminal_status="cancelled", stop_queue=queue, cleanup_only=cleanup_only)
    with pytest.raises(GenerateTaskStoppedError):
        _run(_runner(client, _FakeSessionStore()), queue)
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    activity = _stored_activity(rows[0])
    assert activity.status == "cancelled"
    assert activity.call_limit is not None
    assert activity.call_limit.execution_status == "unconfirmed"

    assert client.cancelled_run_ids == ([_ACTIVITY_RUN_ID] if cleanup_only else [])


@pytest.mark.usefixtures("activity_message")
def test_stopped_debounced_message_flush_cannot_bypass_cancel_or_drop_reserved_tool_summary(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager(reject_when_stopped=True)
    client = _ActivityEventClient(terminal_status="cancelled", stop_queue=queue, cleanup_only=True, pending_text=True)
    store = _FakeSessionStore()
    runner = _runner(client, store, text_delta_debounce_seconds=60)
    with pytest.raises(GenerateTaskStoppedError):
        _run(runner, queue)
    assert client.cancelled_run_ids == [_ACTIVITY_RUN_ID]
    assert len(client.cancel_after) == 1
    rows = _thought_rows(sqlite_session)
    tool_rows = [row for row in rows if row.tool]
    assert len(tool_rows) == 1
    activity = _stored_activity(tool_rows[0])
    assert activity.status == "cancelled"
    assert activity.call_limit is not None
    assert activity.call_limit.execution_status == "unconfirmed"
    assert activity.call_limit.used == 1
    assert activity.call_limit.limit == 3
    assert [row.answer for row in rows if row.answer] == ["pending answer"]
    assert len(store.saved) == 1


@pytest.mark.parametrize("opaque_id", [" call ", "call:null", "工具调用-🔎"])
@pytest.mark.usefixtures("activity_message")
def test_native_opaque_call_ids_remain_distinct_and_match_raw_terminal_reservation_hashes(
    sqlite_session: Session, opaque_id: str
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    for call_id in (opaque_id, "call"):
        _deliver_activity_event(recorder, _activity_call(call_id))
    _finish_activity(recorder, _activity_terminal("cancelled", opaque_id, "call"))
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    by_call = {_stored_activity(row).tool_call_id: _stored_activity(row) for row in rows}
    assert set(by_call) == {opaque_id, "call"}
    for ordinal, call_id in enumerate((opaque_id, "call"), 1):
        activity = by_call[call_id]
        assert activity.id == f"{_ACTIVITY_RUN_ID}:{call_id}"
        assert activity.status == "cancelled"
        assert activity.call_limit is not None
        assert activity.call_limit.execution_status == "unconfirmed"
        assert activity.call_limit.used == ordinal
        assert activity.call_limit.limit == 3


@pytest.mark.usefixtures("activity_message")
def test_orphan_rejected_tool_result_persists_authoritative_metadata_and_ignores_late_replay(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    quota = ToolCallLimitMetadata(
        tool_identity=_ACTIVITY_TOOL_IDENTITY,
        limit=3,
        used=3,
        execution_status="not_executed",
        reason="call_limit_reached",
    )
    result = _activity_result("orphan", call_limit=quota, observation="success-looking provider response")
    _deliver_activity_event(recorder, result)
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    row = rows[0]
    activity = _stored_activity(row)
    assert activity.id == f"{_ACTIVITY_RUN_ID}:orphan"
    assert activity.tool_name == "search"
    assert activity.status == "not_executed"
    assert activity.call_limit == quota
    assert row.tool_input == ""
    assert row.observation == "success-looking provider response"
    event_count = len(queue.events)
    _deliver_activity_event(recorder, result)
    _deliver_activity_event(recorder, _activity_call("orphan"))
    replayed = _thought_rows(sqlite_session)
    assert len(replayed) == 1
    assert replayed[0].id == row.id
    assert _stored_activity(replayed[0]) == activity
    assert replayed[0].tool_input == ""
    assert len(queue.events) == event_count


@pytest.mark.usefixtures("activity_message")
@pytest.mark.parametrize(
    "retry_fields",
    [
        pytest.param({"part_kind": "retry-prompt"}, id="legacy-without-tool-name"),
        pytest.param({"part_kind": "tool-return", "tool_name": "search", "outcome": "retried"}, id="retried-return"),
    ],
)
def test_tool_retry_uses_stable_call_identity_and_records_failure_without_quota(
    sqlite_session: Session,
    retry_fields: dict[str, str],
) -> None:
    """A retry for a recorded call must update its original row with the error."""
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    _deliver_activity_event(recorder, _activity_call("retry"))
    recorder.handle_stream_event(
        AgentBackendStreamInternalEvent(
            run_id=_ACTIVITY_RUN_ID,
            data={
                "event_kind": "function_tool_result",
                "part": {**retry_fields, "content": "query must not be empty", "tool_call_id": "retry"},
            },
        )
    )
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    activity = _stored_activity(rows[0])
    assert activity.id == f"{_ACTIVITY_RUN_ID}:retry"
    assert activity.tool_name == "search"
    assert activity.status == "failed"
    assert activity.error == "query must not be empty"
    assert activity.call_limit is None
    assert rows[0].tool == "search"
    assert rows[0].observation == "query must not be empty"


@pytest.mark.usefixtures("activity_message")
def test_recorder_restores_a_running_identity_and_continues_positions_past_legacy_thoughts(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    original_recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    _deliver_activity_event(original_recorder, _activity_call("pending"))
    original = _thought_rows(sqlite_session)[0]
    legacy = MessageAgentThought(
        message_id="msg-1",
        position=7,
        created_by_role=original.created_by_role,
        created_by=original.created_by,
        tool="legacy_search",
        observation="old response",
        tool_meta_str='{"provider":{"status":"succeeded"}}',
    )
    sqlite_session.add(legacy)
    sqlite_session.commit()
    restored = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    quota = ToolCallLimitMetadata(tool_identity=_ACTIVITY_TOOL_IDENTITY, limit=3, used=1, execution_status="executed")
    _deliver_activity_event(restored, _activity_result("pending", call_limit=quota))
    _deliver_activity_event(restored, _activity_call("next"))
    rows = _thought_rows(sqlite_session)
    assert [row.position for row in rows] == [1, 7, 8]
    assert rows[0].id == original.id
    assert _stored_activity(rows[0]).status == "succeeded"
    assert _stored_activity(rows[0]).call_limit == quota
    assert rows[1].id == legacy.id
    assert rows[1].observation == "old response"
    assert agent_tool_activity_from_metadata(rows[1].tool_meta) is None
    assert _stored_activity(rows[2]).tool_call_id == "next"
    assert _stored_activity(rows[2]).status == "running"


@pytest.mark.usefixtures("activity_message")
def test_completed_part_start_and_idless_delta_replay_do_not_reopen_a_call_or_block_a_new_id(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    _deliver_activity_event(recorder, _activity_call("complete"))
    _deliver_activity_event(recorder, _activity_result("complete"))
    original = _thought_rows(sqlite_session)[0]
    before = (original.id, original.position, original.tool_input, original.observation, original.tool_meta_str)
    event_count = len(queue.events)
    _deliver_activity_event(recorder, _activity_call("complete", index=0))
    _deliver_activity_event(
        recorder,
        PydanticAIStreamRunEvent(
            run_id=_ACTIVITY_RUN_ID,
            data=PartDeltaEvent(index=0, delta=ToolCallPartDelta(args_delta='{"query":"replayed fragment"}')),
        ),
    )
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    actual = rows[0]
    assert (actual.id, actual.position, actual.tool_input, actual.observation, actual.tool_meta_str) == before
    assert len(queue.events) == event_count
    _deliver_activity_event(recorder, _activity_call("new-call", index=0))
    _deliver_activity_event(recorder, _activity_result("new-call"))
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    assert [row.position for row in rows] == [1, 2]
    assert rows[0].id == original.id
    assert rows[1].id != original.id
    assert [_stored_activity(row).tool_call_id for row in rows] == ["complete", "new-call"]


@pytest.mark.usefixtures("activity_message")
def test_recorder_rejects_a_different_native_run_before_sql_or_queue_changes(sqlite_session: Session) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    _deliver_activity_event(recorder, _activity_call("known"))
    original = _thought_rows(sqlite_session)[0]
    before = (original.id, original.tool_input, original.observation, original.tool_meta_str)
    event_count = len(queue.events)
    statements: list[str] = []

    def record_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        statements.append(statement)

    foreign = PydanticAIStreamRunEvent(
        run_id="foreign-run",
        data=FunctionToolCallEvent(
            part=ToolCallPart(tool_name="search", args={"query": "foreign"}, tool_call_id="known")
        ),
    )
    engine = sqlite_session.get_bind()
    event.listen(engine, "before_cursor_execute", record_statement)
    try:
        with pytest.raises(ValueError, match="different native runs"):
            _deliver_activity_event(recorder, foreign)
    finally:
        event.remove(engine, "before_cursor_execute", record_statement)
    assert statements == []
    assert len(queue.events) == event_count
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 1
    actual = rows[0]
    assert (actual.id, actual.tool_input, actual.observation, actual.tool_meta_str) == before


@pytest.mark.usefixtures("activity_message")
def test_preview_merges_thinking_and_replaces_fragmented_tool_input_on_the_same_thought(
    sqlite_session: Session,
) -> None:
    queue = _FakeQueueManager()
    recorder = app_runner_module._AgentProcessRecorder(
        dify_context=_dify_ctx(), message_id="msg-1", queue_manager=queue
    )
    for delta in ("I will ", "search."):
        _deliver_activity_event(
            recorder,
            PydanticAIStreamRunEvent(
                run_id=_ACTIVITY_RUN_ID,
                data=PartDeltaEvent(index=0, delta=ThinkingPartDelta(content_delta=delta)),
            ),
        )
    for name_delta, args_delta in (("sea", '{"que'), ("rch", 'ry":"rag"}')):
        _deliver_activity_event(
            recorder,
            PydanticAIStreamRunEvent(
                run_id=_ACTIVITY_RUN_ID,
                data=PartDeltaEvent(
                    index=1,
                    delta=ToolCallPartDelta(
                        tool_name_delta=name_delta, args_delta=args_delta, tool_call_id="fragmented"
                    ),
                ),
            ),
        )
    tool_thought_id = _thought_rows(sqlite_session)[1].id
    _deliver_activity_event(
        recorder,
        PydanticAIStreamRunEvent(
            run_id=_ACTIVITY_RUN_ID,
            data=FunctionToolCallEvent(
                part=ToolCallPart(tool_name="search", args={"query": "rag"}, tool_call_id="fragmented")
            ),
        ),
    )
    _deliver_activity_event(recorder, _activity_result("fragmented"))
    rows = _thought_rows(sqlite_session)
    assert len(rows) == 2
    assert rows[0].thought == "I will search."
    assert rows[0].tool == ""
    assert rows[1].id == tool_thought_id
    assert rows[1].tool == "search"
    assert json.loads(rows[1].tool_input or "{}") == {"query": "rag"}
    assert rows[1].observation == "found repositories"
    activity = _stored_activity(rows[1])
    assert activity.id == f"{_ACTIVITY_RUN_ID}:fragmented"
    assert activity.tool_name == "search"
    assert activity.status == "succeeded"
    assert activity.call_limit is None
