import asyncio
import hashlib
import itertools
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Never, cast, override
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from dify_agent.protocol import (
    DIFY_AGENT_OUTPUT_LAYER_ID,
    CancelRunRequest,
    CancelRunResponse,
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    CreateRunRequest,
    CreateRunResponse,
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunCancelledEventData,
    RunEvent,
    RunFailedEvent,
    RunFailedEventData,
    RunLayerSpec,
    RunStartedEvent,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot, tool_call_digest
from dify_agent.runtime_backend.e2b import E2BExecutionBindingBackend, E2BSDKControlPlane
from dify_agent.runtime_backend.protocols import ExecutionBindingCreateSpec
from pydantic import JsonValue
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
    ToolReturnPart,
)
from pytest_mock import MockerFixture
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunch
from clients.agent_backend import (
    AgentBackendInternalEventType,
    AgentBackendRunCancelledInternalEvent,
    AgentBackendRunEventAdapter,
    AgentBackendStreamError,
    AgentBackendStreamInternalEvent,
    AgentBackendValidationError,
    FakeAgentBackendRunClient,
    FakeAgentBackendScenario,
)
from configs import dify_config
from core.agent.workspace import AgentWorkspaceNotFoundError
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope, get_current_file_access_scope
from core.app.layers.execution_context_layer import ExecutionContextLayer
from core.app.llm.model_access import ModelRuntimeProfile
from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
from core.workflow.agent_log_events import AgentLogEvent, NodeRunAgentLogEvent
from core.workflow.file_reference import build_file_reference
from core.workflow.node_execution_process_data import AGENT_INPUT_TEXT_TRUNCATIONS_ON_FAILURE_KEY
from core.workflow.nodes.agent_v2 import DifyAgentNode, tool_activity
from core.workflow.nodes.agent_v2 import session_store as session_module
from core.workflow.nodes.agent_v2.binding_resolver import WorkflowAgentBindingBundle, WorkflowAgentBindingResolver
from core.workflow.nodes.agent_v2.entities import DifyAgentNodeData
from core.workflow.nodes.agent_v2.file_tenant_validator import AgentOutputFileTenantValidator
from core.workflow.nodes.agent_v2.output_adapter import STREAM_EXHAUSTED_ERROR, WorkflowAgentOutputAdapter
from core.workflow.nodes.agent_v2.output_file_access import WorkflowOutputFileAuthority
from core.workflow.nodes.agent_v2.output_file_rebacker import reback_tool_file_output
from core.workflow.nodes.agent_v2.output_type_checker import FileTenantValidator
from core.workflow.nodes.agent_v2.runtime_request_builder import (
    WorkflowAgentRuntimeBuildContext,
    WorkflowAgentRuntimeRequest,
    WorkflowAgentRuntimeRequestBuilder,
)
from core.workflow.nodes.agent_v2.session_store import (
    StoredWorkflowAgentSession,
    WorkflowAgentSessionScope,
    WorkflowAgentWorkspaceStore,
    resolve_workflow_agent_workspace_owner_scope,
)
from core.workflow.nodes.agent_v2.workspace_retirement_layer import WorkflowAgentWorkspaceRetirementLayer
from core.workflow.system_variables import build_system_variables
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from fields.agent_fields import AgentLogMessageItemResponse
from graphon.engine.command import InMemoryChannel
from graphon.engine_events import GraphRunPartialSucceededEvent, GraphRunPausedEvent
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorHandleMode,
    ErrorStrategy,
    NodeExecutionType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import NodeRunResult, StreamChunkEvent, StreamCompletedEvent
from graphon.runtime import InitParams, ReadOnlyRuntimeStateWrapper, RuntimeState
from graphon.runtime.container_state import (
    FrameRuntimeData,
    IterationFrameState,
    IterationRunState,
    LoopFrameState,
    LoopRunState,
)
from graphon.runtime.execution import GraphExecution, NodeExecution
from graphon.runtime.variable_pool import VariablePool
from graphon.variables.segments import ArrayFileSegment, FileSegment, StringSegment
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentHomeSnapshot,
    AgentScope,
    AgentSource,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallParentRun
from models.agent_config_entities import (
    AgentSoulConfig,
    AgentSoulModelConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
)
from models.tools import ToolFile
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom, WorkflowRun
from repositories.agent.agent_observability_repository import AgentObservabilityQueries
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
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
from services.agent_calls.files import RunFileOwner
from services.agent_calls.logs import AgentCallLogs, CallLogDetail
from services.agent_calls.service import AgentCallService
from tasks.collect_agent_resources_task import collect_agent_resources
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


@pytest.fixture(autouse=True)
def _stub_model_runtime_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(None, []),
    )


def _restored_file(*, transfer_method: FileTransferMethod, reference: str) -> File:
    return File(
        type=FileType.DOCUMENT,
        transfer_method=transfer_method,
        remote_url=None,
        reference=reference,
        filename="report.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size=12,
    )


class FakeVariablePool:
    def get(self, selector):
        values = {
            ("sys", "query"): "Summarize the report.",
            ("sys", "workflow_run_id"): "workflow-run-1",
            ("sys", "conversation_id"): "conversation-1",
            ("previous-node", "text"): "Previous result",
        }
        value = values.get(tuple(selector))
        if value is None:
            return None
        return StringSegment(value=value)

    def get_by_prefix(self, prefix):
        return {}


class FakeBindingResolver(WorkflowAgentBindingResolver):
    def __init__(self):
        self.calls: list[dict[str, object]] = []
        self.agent = Agent(
            scope=AgentScope.ROSTER, source=AgentSource.ROSTER, id="agent-1", tenant_id="tenant-1", name="Agent"
        )
        self.snapshot = AgentConfigSnapshot(
            id="snapshot-1",
            tenant_id="tenant-1",
            agent_id="agent-1",
            version=1,
            home_snapshot_id="home-1",
            config_snapshot=AgentSoulConfig(
                prompt={"system_prompt": "You are careful."},
                model=AgentSoulModelConfig(
                    plugin_id="langgenius/openai",
                    model_provider="openai",
                    model="gpt-test",
                ),
            ),
        )
        self.binding = WorkflowAgentNodeBinding(
            workflow_version="draft",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            node_id="agent-node",
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig.model_validate(
                {
                    "workflow_prompt": "Use the previous output.",
                    "previous_node_output_refs": [{"node_id": "previous-node", "output": "text"}],
                    "declared_outputs": [],
                }
            ),
        )

    def resolve(self, **kwargs):
        self.calls.append(kwargs)
        snapshot_id = kwargs.get("snapshot_id")
        if isinstance(snapshot_id, str):
            self.snapshot.id = snapshot_id
        return WorkflowAgentBindingBundle(binding=self.binding, agent=self.agent, snapshot=self.snapshot)


class FakeSessionStore:
    def __init__(
        self,
        snapshot: SessionSnapshot | None = None,
        *,
        binding_id: str = "binding-1",
        workspace_id: str = "workspace-1",
        backend_binding_ref: str = "backend-binding-1",
    ) -> None:
        self.loaded_snapshot = snapshot
        self.binding_id = binding_id
        self.workspace_id = workspace_id
        self.backend_binding_ref = backend_binding_ref
        self.resolved_scopes: list[WorkflowAgentSessionScope] = []
        self.existing_scope_lookups: list[dict[str, object]] = []
        self.loaded_session: StoredWorkflowAgentSession | None = None
        self.saved: list[tuple[WorkflowAgentSessionScope, str, SessionSnapshot | None]] = []

    def load_existing_node_execution_scope(self, **kwargs: object) -> WorkflowAgentSessionScope | None:
        self.existing_scope_lookups.append(kwargs)
        return self.loaded_session.scope if self.loaded_session is not None else None

    def load_or_create_node_execution_session(
        self,
        scope: WorkflowAgentSessionScope,
        *,
        home_snapshot_id: str,
    ) -> StoredWorkflowAgentSession:
        assert home_snapshot_id == "home-1"
        self.resolved_scopes.append(scope)
        if self.loaded_session is not None:
            return self.loaded_session
        return StoredWorkflowAgentSession(
            scope=scope,
            binding_id=self.binding_id,
            workspace_id=self.workspace_id,
            backend_binding_ref=self.backend_binding_ref,
            session_snapshot=self.loaded_snapshot,
        )

    def save_active_snapshot(
        self,
        *,
        scope: WorkflowAgentSessionScope,
        binding_id: str,
        snapshot: SessionSnapshot | None,
    ) -> None:
        self.saved.append((scope, binding_id, snapshot))


class ExplodingSessionStore(FakeSessionStore):
    def __init__(self, snapshot: SessionSnapshot | None = None) -> None:
        super().__init__(snapshot=snapshot)
        self.save_attempts: list[SessionSnapshot | None] = []

    def save_active_snapshot(
        self,
        *,
        scope: WorkflowAgentSessionScope,
        binding_id: str,
        snapshot: SessionSnapshot | None,
    ) -> None:
        del scope, binding_id
        self.save_attempts.append(snapshot)
        raise RuntimeError("simulated DB failure")


class FileOutputBackendClient(FakeAgentBackendRunClient):
    output_payload: dict[str, object]

    def __init__(self, *, output_payload: dict[str, object]) -> None:
        super().__init__(scenario=FakeAgentBackendScenario.SUCCESS)
        self.output_payload = output_payload

    def _events(self, run_id: str):
        from dify_agent.protocol.snapshot import SessionSnapshot

        from clients.agent_backend.fake_client import _FIXED_TIME

        return (
            RunStartedEvent(id="1-0", run_id=run_id, created_at=_FIXED_TIME),
            RunSucceededEvent(
                id="2-0",
                run_id=run_id,
                created_at=_FIXED_TIME,
                data=RunSucceededEventData(
                    output=self.output_payload,
                    session_snapshot=SessionSnapshot(layers={}),
                ),
            ),
        )


class PlainTextOutputBackendClient(FakeAgentBackendRunClient):
    def _events(self, run_id: str):
        from clients.agent_backend.fake_client import _FIXED_TIME

        return (
            RunStartedEvent(id="1-0", run_id=run_id, created_at=_FIXED_TIME),
            RunSucceededEvent(
                id="2-0",
                run_id=run_id,
                created_at=_FIXED_TIME,
                data=RunSucceededEventData(
                    output="hello agent",
                    session_snapshot=SessionSnapshot(layers={}),
                ),
            ),
        )


class AgentMessageDeltaBackendClient(FakeAgentBackendRunClient):
    def _events(self, run_id: str):
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        return (
            RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at),
            PydanticAIStreamRunEvent(
                id="2-0",
                run_id=run_id,
                created_at=created_at,
                data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello ")),
                agent_message_delta="hello ",
            ),
            RunSucceededEvent(
                id="3-0",
                run_id=run_id,
                created_at=created_at,
                data=RunSucceededEventData(
                    output={"text": "hello agent"},
                    session_snapshot=SessionSnapshot(layers={}),
                ),
            ),
        )


class ToolActivityBackendClient(FakeAgentBackendRunClient):
    def __init__(
        self,
        *,
        output: JsonValue = "hello agent",
        include_delta: bool = True,
        early_start: bool = False,
    ) -> None:
        super().__init__(scenario=FakeAgentBackendScenario.SUCCESS)
        self._output = output
        self._include_delta = include_delta
        self._early_start = early_start

    @override
    def _events(self, run_id: str):
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        call_args = {"script": "ls -la", "timeout": 30} if self._early_start else {"command": "ls"}
        events: list[RunEvent] = [
            RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at),
        ]
        if self._early_start:
            events.append(
                PydanticAIStreamRunEvent(
                    id="1-5",
                    run_id=run_id,
                    created_at=created_at,
                    data=PartStartEvent(
                        index=0,
                        part=ToolCallPart(
                            tool_name="shell_run",
                            args={"script": "ls"},
                            tool_call_id="call-1",
                        ),
                    ),
                )
            )
        events.extend(
            [
                PydanticAIStreamRunEvent(
                    id="2-0",
                    run_id=run_id,
                    created_at=created_at,
                    data=FunctionToolCallEvent(
                        part=ToolCallPart(
                            tool_name="shell_run",
                            args=call_args,
                            tool_call_id="call-1",
                        )
                    ),
                ),
                PydanticAIStreamRunEvent(
                    id="3-0",
                    run_id=run_id,
                    created_at=created_at,
                    data=FunctionToolResultEvent(
                        part=ToolReturnPart(
                            tool_name="shell_run",
                            content="a.txt",
                            tool_call_id="call-1",
                            outcome="success",
                        )
                    ),
                ),
            ]
        )
        if self._include_delta:
            events.append(
                PydanticAIStreamRunEvent(
                    id="4-0",
                    run_id=run_id,
                    created_at=created_at,
                    data=PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="hello agent")),
                    agent_message_delta="hello agent",
                )
            )
        events.append(
            RunSucceededEvent(
                id="5-0",
                run_id=run_id,
                created_at=created_at,
                data=RunSucceededEventData(
                    output=self._output,
                    session_snapshot=SessionSnapshot(layers={}),
                ),
            )
        )
        return tuple(events)


class ToolCallThenCancelledBackendClient(FakeAgentBackendRunClient):
    def __init__(self, *, call_limits: dict[str, ToolCallLimitSnapshot] | None = None) -> None:
        super().__init__()
        self._call_limits = call_limits or {}

    @override
    def _events(self, run_id: str):
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        return (
            RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at),
            PydanticAIStreamRunEvent(
                id="2-0",
                run_id=run_id,
                created_at=created_at,
                data=FunctionToolCallEvent(
                    part=ToolCallPart(
                        tool_name="shell_run",
                        args={"command": "ls"},
                        tool_call_id="call-1",
                    )
                ),
            ),
            RunCancelledEvent(
                id="3-0",
                run_id=run_id,
                created_at=created_at,
                data=RunCancelledEventData(reason="user_stop"),
                tool_call_limits=self._call_limits,
            ),
        )


class ToolCallThenFailingStreamBackendClient(FakeAgentBackendRunClient):
    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, should_stop
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at)
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=created_at,
            data=FunctionToolCallEvent(
                part=ToolCallPart(
                    tool_name="shell_run",
                    args={"command": "ls"},
                    tool_call_id="call-1",
                )
            ),
        )
        raise AgentBackendStreamError("stream failed mid-tool")


class ToolCallThenUncancellableStreamEndBackendClient(FakeAgentBackendRunClient):
    @override
    def _events(self, run_id: str):
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        return (
            RunStartedEvent(id="1-0", run_id=run_id, created_at=created_at),
            PydanticAIStreamRunEvent(
                id="2-0",
                run_id=run_id,
                created_at=created_at,
                data=FunctionToolCallEvent(
                    part=ToolCallPart(
                        tool_name="shell_run",
                        args={"command": "ls"},
                        tool_call_id="call-1",
                    )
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
    ) -> RunCancelledEvent:
        del run_id, request, after
        raise RuntimeError("cancel request failed")


class FailingStreamBackendClient(FakeAgentBackendRunClient):
    def __init__(self) -> None:
        super().__init__()
        self.cancel_requests: list[CancelRunRequest | None] = []
        self.cancel_after: list[str | None] = []

    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del run_id, after, should_stop
        raise AgentBackendStreamError("stream reconnect attempts exhausted")
        yield

    def cancel_run(self, run_id: str, request: CancelRunRequest | None = None) -> CancelRunResponse:
        self.cancel_requests.append(request)
        return CancelRunResponse(run_id=run_id, status="cancelled")

    def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
    ) -> RunCancelledEvent:
        self.cancel_after.append(after)
        return super().cancel_run_and_wait(run_id, request=request, after=after)


class FailingAfterStartedStreamBackendClient(FailingStreamBackendClient):
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del after, should_stop
        yield RunStartedEvent(id="cursor-1", run_id=run_id)
        raise AgentBackendStreamError("stream failed after started")


class TerminalWithoutSnapshotBackendClient(FakeAgentBackendRunClient):
    def __init__(self, *, terminal_type: str) -> None:
        super().__init__()
        self.terminal_type = terminal_type

    def _events(self, run_id: str):
        if self.terminal_type == "failed":
            terminal: RunEvent = RunFailedEvent(
                id="2-0",
                run_id=run_id,
                data=RunFailedEventData(error="failed without snapshot"),
            )
        else:
            terminal = RunCancelledEvent(
                id="2-0",
                run_id=run_id,
                data=RunCancelledEventData(reason="cancelled without snapshot"),
            )
        return (RunStartedEvent(id="1-0", run_id=run_id), terminal)


class EmptyStreamBackendClient(FailingStreamBackendClient):
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del run_id, after, should_stop
        return
        yield


class GenericFailingStreamBackendClient(FailingStreamBackendClient):
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        del run_id, after, should_stop
        raise RuntimeError("unexpected stream failure")
        yield


class CancelFailingStreamBackendClient(FailingStreamBackendClient):
    def cancel_run(self, run_id: str, request: CancelRunRequest | None = None) -> CancelRunResponse:
        self.cancel_requests.append(request)
        raise RuntimeError(f"failed to cancel {run_id}")


def _drain_event_stream(node: DifyAgentNode, *, stream_text: bool):
    stream = node._consume_event_stream(
        "run-1",
        inputs={},
        process_data={"workflow_agent_binding_id": "binding-1"},
        metadata={"agent_backend": {}},
        stream_text=stream_text,
    )
    while True:
        try:
            next(stream)
        except StopIteration as stop:
            return stop.value


def _collect_event_stream(node: DifyAgentNode, *, stream_text: bool):
    stream = node._consume_event_stream(
        "run-1",
        inputs={},
        process_data={"workflow_agent_binding_id": "binding-1"},
        metadata={"agent_backend": {}},
        stream_text=stream_text,
    )
    events = []
    while True:
        try:
            events.append(next(stream))
        except StopIteration as stop:
            return events, stop.value


def _node(
    *,
    scenario: FakeAgentBackendScenario = FakeAgentBackendScenario.SUCCESS,
    session_store: FakeSessionStore | None = None,
    declared_outputs: list[dict[str, object]] | None = None,
    agent_backend_client: FakeAgentBackendRunClient | None = None,
    binding_resolver: FakeBindingResolver | None = None,
    runtime_request_builder: WorkflowAgentRuntimeRequestBuilder | None = None,
    workflow_tool_invocation_id: str | None = None,
    error_strategy: ErrorStrategy | None = None,
    capture_agent_evaluation_trace: bool = False,
    continue_agent_session: bool = True,
    agent_session_generation: str = "",
    tenant_id: str = "tenant-1",
    file_validator: FileTenantValidator | None = None,
    output_adapter: WorkflowAgentOutputAdapter | None = None,
    output_file_authority: WorkflowOutputFileAuthority | None = None,
    app_id: str = "app-1",
    user_id: str = "user-1",
    user_from: UserFrom = UserFrom.ACCOUNT,
    invoke_from: InvokeFrom = InvokeFrom.DEBUGGER,
    execution_id: str | None = None,
) -> DifyAgentNode:
    graph_init_params = InitParams(
        workflow_id="workflow-1",
        graph_config={"nodes": [], "edges": []},
        run_context={
            DIFY_RUN_CONTEXT_KEY: DifyRunContext(
                tenant_id=tenant_id,
                app_id=app_id,
                user_id=user_id,
                user_from=user_from,
                invoke_from=invoke_from,
                workflow_tool_invocation_id=workflow_tool_invocation_id,
                capture_agent_evaluation_trace=capture_agent_evaluation_trace,
            )
        },
        call_depth=0,
    )
    from core.workflow.nodes.agent_v2.output_failure_orchestrator import OutputFailureOrchestrator
    from core.workflow.nodes.agent_v2.output_type_checker import PerOutputTypeChecker

    class _AlwaysAllowFileValidator:
        def is_accessible_file_mapping(self, *, file_id: str, tenant_id: str, transfer_method) -> bool:
            return True

    client = agent_backend_client or FakeAgentBackendRunClient(scenario=scenario)
    binding_resolver = binding_resolver or FakeBindingResolver()
    if declared_outputs is not None:
        binding_resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
            {
                "workflow_prompt": "Use the previous output.",
                "previous_node_output_refs": [{"node_id": "previous-node", "output": "text"}],
                "declared_outputs": declared_outputs,
            }
        )

    node = DifyAgentNode(
        node_id="agent-node",
        data=DifyAgentNodeData.model_validate(
            {
                "type": BuiltinNodeTypes.AGENT,
                "version": "2",
                "agent_node_kind": "dify_agent",
                "continue_agent_session": continue_agent_session,
                "agent_session_generation": agent_session_generation,
                "agent_output_routes": binding_resolver.binding.node_job_config.output_routes.model_dump(),
                "error_strategy": error_strategy,
                "default_value": [{"key": "text", "type": "string", "value": "fallback"}]
                if error_strategy == ErrorStrategy.DEFAULT_VALUE
                else [],
            }
        ),
        init_params=graph_init_params,
        runtime_state=cast(
            RuntimeState,
            SimpleNamespace(
                variable_pool=FakeVariablePool(),
                graph_execution=SimpleNamespace(aborted=False),
            ),
        ),
        binding_resolver=binding_resolver,
        runtime_request_builder=runtime_request_builder or WorkflowAgentRuntimeRequestBuilder(),
        agent_backend_client=client,
        event_adapter=AgentBackendRunEventAdapter(),
        output_adapter=output_adapter or WorkflowAgentOutputAdapter(),
        type_checker=PerOutputTypeChecker(file_validator=file_validator or _AlwaysAllowFileValidator()),
        output_file_authority=output_file_authority,
        legacy_output_grants=(
            file_validator.legacy_output_grants
            if isinstance(file_validator, AgentOutputFileTenantValidator)
            else lambda _tenant, _files: frozenset()
        ),
        failure_orchestrator=OutputFailureOrchestrator(),
        session_store=cast(WorkflowAgentWorkspaceStore, session_store or FakeSessionStore()),
    )
    node.bind_execution_id(execution_id or str(uuid4()))
    return node


def test_extract_variable_selector_to_variable_mapping_uses_frontend_agent_task_markers():
    mapping = DifyAgentNode._extract_variable_selector_to_variable_mapping(
        graph_config={},
        node_id="agent-node",
        node_data={
            "agent_task": (
                "Review {{#previous-node.report#}}, ignore {{#sys.query#}}, "
                "ignore {{#env.token#}} {{#conversation.state#}} {{#rag.result#}} {{#current.value#}} "
                "{{#last_run.value#}} {{#error_message.text#}} {{#$output.text#}} "
                "ignore [§node_output:legacy-node.output:LEGACY§], then use {{#previous-node.report#}} again "
                "and {{#other-node.report#}}."
            )
        },
    )

    assert mapping == {
        "agent-node.#previous-node.report#": ["previous-node", "report"],
        "agent-node.#other-node.report#": ["other-node", "report"],
    }


def test_agent_node_run_maps_successful_agent_backend_run_to_node_result():
    events = list(_node(agent_backend_client=PlainTextOutputBackendClient())._run())

    assert len(events) == 1
    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent"}
    agent_log = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    assert agent_log["agent_backend"]["run_id"] == "fake-run-1"
    assert agent_log["agent_backend"]["status"] == "succeeded"
    assert result.process_data["agent_id"] == "agent-1"
    layers = {layer["name"]: layer for layer in result.inputs["agent_backend_request"]["composition"]["layers"]}
    assert "credentials" not in layers["llm"]["config"]
    assert DIFY_AGENT_OUTPUT_LAYER_ID not in layers
    assert "output_type_check" not in agent_log
    assert "evaluation_trace" not in agent_log
    assert "action_logs" not in agent_log


def test_agent_node_captures_trace_only_for_evaluation_execution() -> None:
    events = list(
        _node(
            agent_backend_client=AgentMessageDeltaBackendClient(),
            capture_agent_evaluation_trace=True,
        )._run()
    )

    result = next(event for event in events if isinstance(event, StreamCompletedEvent)).node_run_result
    trace = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["evaluation_trace"]
    assert trace["schema_version"] == "1.0"
    assert trace["trajectory"]["source"] == "agent_v2"
    assert [step["step_type"] for step in trace["trajectory"]["steps"]] == [
        "agent_message",
        "final_output",
    ]
    assert trace["trajectory"]["steps"][0]["content"] == "hello "
    assert trace["trajectory"]["steps"][-1]["content"] == "hello agent"


def test_agent_node_structured_success_preserves_text_and_checks_only_custom_outputs():
    events = list(
        _node(
            declared_outputs=[{"name": "summary", "type": DeclaredOutputType.STRING}],
            agent_backend_client=FileOutputBackendClient(
                output_payload={"text": "hello agent", "summary": "Short summary"}
            ),
        )._run()
    )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent", "summary": "Short summary"}
    agent_log = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    assert agent_log["output_type_check"] == {
        "passed": True,
        "results": [
            {
                "name": "summary",
                "type": "string",
                "status": "ready",
                "reason": None,
            }
        ],
    }


def test_agent_node_structured_output_type_failure_stops_the_node():
    events = list(
        _node(
            declared_outputs=[{"name": "summary", "type": DeclaredOutputType.STRING}],
            agent_backend_client=FileOutputBackendClient(output_payload={"summary": 42}),
        )._run()
    )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error_type == "output_type_check_failed"
    agent_log = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    assert agent_log["output_failure_decision"] == "fail_node"


@pytest.mark.parametrize(("first_used", "skip_middle"), [(2, False), (3, False), (2, True)])
@pytest.mark.parametrize("final_status", ["succeeded", "failed", "cancelled"])
def test_output_retry_continues_latest_snapshot_and_cumulative_limit(
    first_used: int, skip_middle: bool, final_status: str, mocker: MockerFixture
) -> None:
    """Retries reuse the last snapshot and quota, and only the first request is serialized for node inputs."""
    identity = '["builtin","search","search"]'
    digest = tool_call_digest(identity)

    def quota(used: int) -> dict[str, ToolCallLimitSnapshot]:
        return {
            digest: ToolCallLimitSnapshot(
                tool_identity=identity,
                limit=3,
                used=used,
                call_ids={tool_call_digest(f"call-{ordinal}"): ordinal for ordinal in range(1, used + 1)},
            )
        }

    retry_count = 2 if skip_middle else 1
    snapshots = [
        SessionSnapshot(layers={"history": {"messages": [{"attempt": attempt}]}}) for attempt in range(retry_count + 1)
    ]
    unsafe_value = "private-invalid-transfer-method"
    initial_snapshot = SessionSnapshot(layers={"history": {"messages": []}})
    store = FakeSessionStore(snapshot=initial_snapshot)

    class RetryingBackendClient(FakeAgentBackendRunClient):
        def __init__(self) -> None:
            super().__init__()
            self.requests: list[CreateRunRequest] = []

        @override
        def create_run(self, request: CreateRunRequest) -> CreateRunResponse:
            self.requests.append(request)
            return super().create_run(request)

        @override
        def _events(self, run_id: str) -> tuple[RunEvent, ...]:
            attempt = len(self.requests) - 1
            kwargs = {"id": "2-0", "run_id": run_id, "created_at": datetime(2026, 1, 1, tzinfo=UTC)}
            if attempt == retry_count and final_status != "succeeded":
                # An older/missing terminal summary must not erase initial usage.
                if final_status == "failed":
                    return (RunFailedEvent(**kwargs, data=RunFailedEventData(error="failed")),)
                return (RunCancelledEvent(**kwargs, data=RunCancelledEventData(reason="cancelled")),)
            if attempt < retry_count:
                output = {"report": {"transfer_method": unsafe_value, "reference": "private-reference"}}
                limits = quota(first_used) if attempt == 0 else {}
            else:
                output = {"report": {"transfer_method": "remote_url", "url": "https://example.com/report.pdf"}}
                limits = quota(3)
            return (
                RunSucceededEvent(
                    **kwargs,
                    tool_call_limits=limits,
                    data=RunSucceededEventData(output=output, session_snapshot=snapshots[attempt]),
                ),
            )

    client = RetryingBackendClient()
    node = _node(
        session_store=store,
        agent_backend_client=client,
        declared_outputs=[
            {
                "name": "report",
                "type": "file",
                "failure_strategy": {"retry": {"enabled": True, "max_retries": retry_count}},
            }
        ],
    )
    serialize = mocker.spy(CreateRunRequest, "model_dump")
    terminal = list(node._run())[-1]
    assert isinstance(terminal, StreamCompletedEvent)
    result = terminal.node_run_result
    assert len(client.requests) == retry_count + 1
    serialize.assert_called_once()
    assert serialize.call_args.args[0] is client.requests[0]
    assert client.requests[0].session_snapshot == initial_snapshot
    assert "initial_tool_call_limits" not in client.requests[0].model_dump(mode="json")
    for attempt, request in enumerate(client.requests[1:], start=1):
        assert request.session_snapshot == snapshots[attempt - 1]
        assert request.initial_tool_call_limits == quota(first_used)
        assert request.idempotency_key == f"{client.requests[0].idempotency_key}:retry-{attempt}"
        prompt = next(
            layer.config["user"] for layer in request.composition.layers if layer.name == "workflow_user_prompt"
        )
        assert isinstance(prompt, str)
        assert '"field": "report"' in prompt
        assert '"expected_type": "file"' in prompt
        assert "unsupported file transfer_method" in prompt
        assert "existing conversation context and tool results" in prompt
        assert "remaining limits" in prompt
        assert unsafe_value not in prompt
        assert "private-reference" not in prompt
    assert result.inputs["agent_backend_request"]["idempotency_key"] == client.requests[0].idempotency_key
    assert "initial_tool_call_limits" not in result.inputs["agent_backend_request"]
    agent_log = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    assert agent_log["attempt"] == retry_count
    assert agent_log["agent_backend"]["tool_call_limits"] == {
        digest: quota(3 if final_status == "succeeded" else first_used)[digest].model_dump(mode="json")
    }
    assert [saved for _, _, saved in store.saved] == snapshots[: retry_count + (final_status == "succeeded")]
    assert result.status == (
        WorkflowNodeExecutionStatus.SUCCEEDED if final_status == "succeeded" else WorkflowNodeExecutionStatus.FAILED
    )
    # A separate node execution may restore history, but not this node's quota.
    next_client = PlainTextOutputBackendClient()
    list(_node(session_store=FakeSessionStore(snapshot=snapshots[-1]), agent_backend_client=next_client)._run())
    assert next_client.request is not None
    assert "initial_tool_call_limits" not in next_client.request.model_dump(mode="json")


def test_agent_node_uses_resolved_backend_binding_before_backend_invocation() -> None:
    client = FakeAgentBackendRunClient()
    store = FakeSessionStore(binding_id="binding-2", backend_binding_ref="backend-binding-2")

    events = list(_node(agent_backend_client=client, session_store=store)._run())

    assert len(events) == 1
    assert client.request is not None
    layers = {layer["name"]: layer for layer in client.request.model_dump(mode="json")["composition"]["layers"]}
    assert layers["runtime"]["config"]["backend_binding_ref"] == "backend-binding-2"
    assert store.saved[0][1] == "binding-2"
    assert len(store.resolved_scopes) == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_agent_node_uses_graph_frozen_session_policy_instead_of_mutable_binding(enabled: bool) -> None:
    generation = str(uuid4())
    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig(continue_agent_session=not enabled)
    store = FakeSessionStore()
    node = _node(
        binding_resolver=resolver,
        session_store=store,
        continue_agent_session=enabled,
        agent_session_generation=generation,
    )

    events = list(node._run())

    result = next(event for event in events if isinstance(event, StreamCompletedEvent)).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert resolver.calls[0]["continue_agent_session"] is enabled
    assert resolver.calls[0]["session_generation"] == generation
    assert resolver.calls[0]["workflow_run_id"] == "workflow-run-1"
    assert store.resolved_scopes[0].continue_agent_session is enabled
    assert store.resolved_scopes[0].session_generation == generation
    assert result.process_data["continue_agent_session"] is enabled
    assert result.process_data["agent_session_generation"] == generation


def test_agent_node_resume_resolves_the_generation_from_the_persisted_execution() -> None:
    binding_resolver = FakeBindingResolver()
    store = FakeSessionStore()
    store.loaded_session = StoredWorkflowAgentSession(
        scope=WorkflowAgentSessionScope(
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_run_id="workflow-run-1",
            node_id="agent-node",
            node_execution_id="exec-1",
            workflow_agent_binding_id="binding-1",
            agent_id="agent-1",
            agent_config_snapshot_id="snapshot-pinned",
        ),
        binding_id="workspace-binding-1",
        workspace_id="workspace-1",
        backend_binding_ref="backend-binding-1",
        session_snapshot=None,
    )
    node = _node(binding_resolver=binding_resolver, session_store=store)

    events = list(node._run())

    assert len(events) == 1
    assert store.existing_scope_lookups[0]["node_execution_id"] == node.execution_id
    assert binding_resolver.calls[0]["binding_id"] == "binding-1"
    assert binding_resolver.calls[0]["snapshot_id"] == "snapshot-pinned"
    assert binding_resolver.calls[0]["conversation_id"] == "conversation-1"


def test_agent_node_resume_keeps_persisted_policy_after_graph_policy_changes() -> None:
    generation = str(uuid4())
    resolver = FakeBindingResolver()
    store = FakeSessionStore()
    scope = WorkflowAgentSessionScope(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_run_id="workflow-run-1",
        node_id="agent-node",
        node_execution_id="exec-1",
        workflow_agent_binding_id="binding-1",
        agent_id="agent-1",
        agent_config_snapshot_id="snapshot-pinned",
        conversation_id="conversation-1",
        continue_agent_session=False,
        session_generation=generation,
    )
    store.loaded_session = StoredWorkflowAgentSession(
        scope=scope,
        binding_id="workspace-binding-1",
        workspace_id="workspace-1",
        backend_binding_ref="backend-binding-1",
        session_snapshot=None,
    )
    node = _node(
        binding_resolver=resolver,
        session_store=store,
        continue_agent_session=True,
        agent_session_generation=str(uuid4()),
    )

    events = list(node._run())

    result = next(event for event in events if isinstance(event, StreamCompletedEvent)).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert resolver.calls[0]["continue_agent_session"] is False
    assert resolver.calls[0]["session_generation"] == generation
    assert store.resolved_scopes == [scope]
    assert result.process_data["continue_agent_session"] is False
    assert result.process_data["agent_session_generation"] == generation


def _node_with_container_lineage(
    ancestors: list[tuple[str, str, int, bool]], *, client: FakeAgentBackendRunClient | None = None
) -> DifyAgentNode:
    """Build real public engine ledgers for an outer-to-inner container path."""
    node = _node(agent_backend_client=client)
    execution = GraphExecution(workflow_id="workflow-1")
    root = RuntimeState(variable_pool=VariablePool(), start_at=0, graph_execution=execution)
    parent_frame = "root"
    graph_nodes: list[dict[str, object]] = []
    runtime_data = FrameRuntimeData(
        variable_pool="parent",
        outputs={},
        llm_usage=LLMUsage.empty_usage(),
        node_run_steps=0,
        graph_node_states={},
        graph_edge_states={},
    )
    for position, (kind, container_id, index, parallel) in enumerate(ancestors):
        invocation = str(uuid4())
        frame_id = f"opaque-child-{position}"
        graph_nodes.append({"id": container_id, "data": {"type": kind, "is_parallel": parallel}})
        if kind == "iteration":
            root.put_container_run(
                IterationRunState(
                    invocation_id=invocation,
                    frame_id=parent_frame,
                    node_id=container_id,
                    started_at=datetime(2026, 1, 1, tzinfo=UTC),
                    items=(),
                    root_node_id="start",
                    output_selector=("agent-node", "text"),
                    error_handle_mode=ErrorHandleMode.TERMINATED,
                    flatten_output=False,
                    parallel_nums=1,
                )
            )
            root.put_container_frame(
                IterationFrameState(
                    frame_id=frame_id,
                    parent_invocation_id=invocation,
                    root_node_id="start",
                    index=index,
                    started_at=datetime(2026, 1, 1, tzinfo=UTC),
                    runtime_data=runtime_data,
                )
            )
        else:
            root.put_container_run(
                LoopRunState(
                    invocation_id=invocation,
                    frame_id=parent_frame,
                    node_id=container_id,
                    started_at=datetime(2026, 1, 1, tzinfo=UTC),
                    inputs={},
                    outputs={},
                    loop_count=2,
                    root_node_id="start",
                    loop_variable_selectors={},
                    loop_node_ids=frozenset(),
                )
            )
            root.put_container_frame(
                LoopFrameState(
                    frame_id=frame_id,
                    parent_invocation_id=invocation,
                    root_node_id="start",
                    index=index,
                    started_at=datetime(2026, 1, 1, tzinfo=UTC),
                    runtime_data=runtime_data,
                )
            )
        parent_frame = frame_id
    execution.node_executions[(parent_frame, "agent-node")] = NodeExecution(execution_id=node.execution_id)
    pool = VariablePool.from_bootstrap(system_variables=build_system_variables(workflow_run_id="workflow-run-1"))
    node.runtime_state = RuntimeState(variable_pool=pool, start_at=0, graph_execution=execution)
    node._root_runtime_state = root
    node._root_graph_config = {"nodes": graph_nodes, "edges": []}
    return node


def test_agent_parallel_scope_uses_public_lineage_even_at_parallel_capacity_one() -> None:
    left = _node_with_container_lineage([("iteration", "parallel", 0, True)])
    right = _node_with_container_lineage([("iteration", "parallel", 1, True)])
    next_message = _node_with_container_lineage([("iteration", "parallel", 0, True)])
    assert len(left._session_branch_id()) == 64
    assert left._session_branch_id() != right._session_branch_id()
    assert left._session_branch_id() == next_message._session_branch_id()
    assert left.init_params.graph_config["nodes"] == []
    assert left._session_branch_id() == next_message._session_branch_id()


def test_agent_parallel_scope_keeps_nested_sequential_loop_session() -> None:
    first = _node_with_container_lineage([("iteration", "parallel", 0, True), ("loop", "repeat", 0, False)])
    second = _node_with_container_lineage([("iteration", "parallel", 0, True), ("loop", "repeat", 1, False)])
    assert first._session_branch_id() == second._session_branch_id()
    sequential = _node_with_container_lineage([("iteration", "serial", 0, False), ("loop", "repeat", 0, False)])
    assert sequential._session_branch_id() == ""


def test_agent_nested_parallel_scope_includes_every_ancestor_index() -> None:
    first = _node_with_container_lineage([("iteration", "outer", 0, True), ("iteration", "inner", 0, True)])
    sibling = _node_with_container_lineage([("iteration", "outer", 1, True), ("iteration", "inner", 0, True)])
    inner_sibling = _node_with_container_lineage([("iteration", "outer", 0, True), ("iteration", "inner", 1, True)])
    assert len({first._session_branch_id(), sibling._session_branch_id(), inner_sibling._session_branch_id()}) == 3


def test_agent_parallel_scope_rejects_missing_lineage() -> None:
    node = _node_with_container_lineage([("iteration", "parallel", 0, True)])
    node._root_runtime_state.pop_container_frame("opaque-child-0")
    with pytest.raises(ValueError, match="container lineage is unavailable"):
        node._session_branch_id()


@pytest.fixture
def workflow_allocations(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> list[CreateExecutionBindingRequest]:
    """Run real owner resolution, persistence and E2B allocation up to the external SDK."""
    rows = FakeBindingResolver()
    rows.agent.active_config_snapshot_id = rows.snapshot.id
    rows.binding.node_job_config = WorkflowNodeJobConfig(workflow_prompt="Summarize the report.")
    home = AgentHomeSnapshot(id="home-1", tenant_id="tenant-1", agent_id=rows.agent.id, snapshot_ref="home-ref")
    sqlite_session.add_all([rows.agent, rows.snapshot, rows.binding, home])
    sqlite_session.commit()

    @dataclass
    class Sandbox:
        sandbox_id: str

        @property
        def files(self) -> "Sandbox":
            return self

        async def make_dir(self, path: str) -> bool:
            return True

        async def list(self, path: str) -> list[object]:
            return []

        async def pause(self, *, mode: str) -> bool:
            return True

    async def create(
        _plane: E2BSDKControlPlane, template: str, *, metadata: dict[str, str], **kwargs: object
    ) -> Sandbox:
        return Sandbox(sandbox_id=metadata["dify.binding_id"])

    monkeypatch.setattr(E2BSDKControlPlane, "create", create)
    backend = E2BExecutionBindingBackend(
        E2BSDKControlPlane(api_key="unused"), template="test", active_timeout_seconds=60
    )
    requests: list[CreateExecutionBindingRequest] = []

    def allocate(request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        requests.append(request)
        allocation = asyncio.run(backend.create_binding(ExecutionBindingCreateSpec(**request.model_dump())))
        return CreateExecutionBindingResponse(
            binding_ref=allocation.binding_ref, workspace_ref=allocation.workspace_ref
        )

    monkeypatch.setattr(session_module, "allocate_execution_binding", allocate)
    return requests


def _workflow_node(
    session: Session, ancestors: list[tuple[str, str, int, bool]], client: FakeAgentBackendRunClient
) -> DifyAgentNode:
    """Persist a fresh node-start caller in the same Workflow run for each visit."""
    node = _node_with_container_lineage(ancestors, client=client)
    node._binding_resolver = WorkflowAgentBindingResolver()
    node._session_store = WorkflowAgentWorkspaceStore()
    session.add(
        WorkflowNodeExecutionModel(
            id=node.execution_id,
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            workflow_run_id="workflow-run-1",
            index=1,
            node_execution_id=node.execution_id,
            node_id=node.id,
            node_type="agent",
            title="Agent",
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user-1",
        )
    )
    session.commit()
    return node


def _workflow_result(node: DifyAgentNode) -> NodeRunResult:
    events = list(node._run())
    return next(event.node_run_result for event in events if isinstance(event, StreamCompletedEvent))


def _retirement_layer(node: DifyAgentNode) -> WorkflowAgentWorkspaceRetirementLayer:
    layer = WorkflowAgentWorkspaceRetirementLayer(
        dify_run_context=DifyRunContext.model_validate(node.require_run_context_value(DIFY_RUN_CONTEXT_KEY))
    )
    layer.initialize(ReadOnlyRuntimeStateWrapper(node.runtime_state), InMemoryChannel())
    return layer


def _publish_new_roster_version(session: Session) -> str:
    """Replace the active snapshot with a version that no longer uses the original Home."""
    agent = session.get_one(Agent, "agent-1")
    original = session.get_one(AgentConfigSnapshot, "snapshot-1")
    published = AgentConfigSnapshot(
        tenant_id=agent.tenant_id, agent_id=agent.id, version=2, config_snapshot=original.config_snapshot
    )
    session.add(published)
    agent.active_config_snapshot_id = published.id
    session.commit()
    return published.id


# spec: agent-v2-workflow-execution/reenter-a-workflow-agent-after-human-input
def test_workflow_loop_keeps_participant_across_human_input_and_roster_publish(
    sqlite_session: Session, workflow_allocations: list[CreateExecutionBindingRequest]
) -> None:
    first = _workflow_node(sqlite_session, [("loop", "repeat", 0, False)], FakeAgentBackendRunClient())
    assert _workflow_result(first).status == WorkflowNodeExecutionStatus.SUCCEEDED
    wait = ExternalWait(
        wait_type="dify.human_input",
        wait_id="form",
        node_id="human",
        node_title="Human Input",
        node_execution_id="human-execution",
        frame_id="opaque-child-0",
    )
    _retirement_layer(first).on_event(GraphRunPausedEvent(reasons=[wait]))
    _publish_new_roster_version(sqlite_session)

    client = FakeAgentBackendRunClient(run_id="after-human-input")
    second = _workflow_node(sqlite_session, [("loop", "repeat", 1, False)], client)
    result = _workflow_result(second)
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.process_data["agent_config_snapshot_id"] == "snapshot-1"
    assert client.request is not None
    assert client.request.session_snapshot == SessionSnapshot()
    assert len(workflow_allocations) == 1
    participant = sqlite_session.get_one(AgentWorkspaceBinding, workflow_allocations[0].binding_id)
    assert participant.base_home_snapshot_id == "home-1"
    for node in (first, second):
        assert (
            sqlite_session.get_one(WorkflowNodeExecutionModel, node.execution_id).agent_workspace_binding_id
            == participant.id
        )


# spec: agent-v2-workflow-execution/reenter-a-workflow-agent-without-saved-history
def test_workflow_loop_starts_another_run_after_allocation_without_a_snapshot(
    sqlite_session: Session, workflow_allocations: list[CreateExecutionBindingRequest], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable_model(**kwargs: object) -> Never:
        raise ValueError("model provider unavailable")

    first_client = FakeAgentBackendRunClient()
    first = _workflow_node(sqlite_session, [("loop", "repeat", 0, False)], first_client)
    with monkeypatch.context() as patcher:
        patcher.setattr("core.app.llm.model_access.resolve_model_runtime_profile", unavailable_model)
        result = _workflow_result(first)
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "model provider unavailable"
    assert first_client.request is None
    assert sqlite_session.get_one(AgentWorkspaceBinding, workflow_allocations[0].binding_id).session_snapshot is None

    client = FakeAgentBackendRunClient(run_id="second-run")
    second = _workflow_node(sqlite_session, [("loop", "repeat", 1, False)], client)
    assert _workflow_result(second).status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert client.request is not None
    assert client.request.session_snapshot is None
    assert len(workflow_allocations) == 1
    participant = sqlite_session.get_one(AgentWorkspaceBinding, workflow_allocations[0].binding_id)
    assert participant.session_snapshot is not None


# spec: agent-v2-workflow-execution/isolate-workflow-iteration-items
def test_workflow_iteration_isolates_new_items_after_failure_and_success(
    sqlite_session: Session, workflow_allocations: list[CreateExecutionBindingRequest]
) -> None:
    for index in range(3):
        client = (
            TerminalWithoutSnapshotBackendClient(terminal_type="failed") if index == 0 else FakeAgentBackendRunClient()
        )
        node = _workflow_node(sqlite_session, [("iteration", "items", index, False)], client)
        result = _workflow_result(node)
        expected = WorkflowNodeExecutionStatus.FAILED if index == 0 else WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.status == expected
        assert client.request is not None
        assert client.request.session_snapshot is None
    keys = sqlite_session.scalars(select(AgentWorkspace.owner_scope_key)).all()
    assert len(set(keys)) == len(workflow_allocations) == 3
    assert all(len(key) <= 255 for key in keys)
    assert all(request.existing_workspace_ref is None for request in workflow_allocations)


# spec: agent-v2-workflow-execution/isolate-workflow-iteration-items
def test_workflow_nested_iteration_path_ignores_inner_and_outer_loop_steps(
    sqlite_session: Session, workflow_allocations: list[CreateExecutionBindingRequest]
) -> None:
    current = "snapshot-1"
    for outer, inner, step in [(0, 0, 0), (0, 1, 0), (1, 0, 0), (0, 0, 1)]:
        client = FakeAgentBackendRunClient()
        node = _workflow_node(
            sqlite_session,
            [
                ("loop", "outer-loop", step, False),
                ("iteration", "outer", outer, False),
                ("iteration", "inner", inner, True),
                ("loop", "inner-loop", step, False),
            ],
            client,
        )
        result = _workflow_result(node)
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.process_data["agent_config_snapshot_id"] == ("snapshot-1" if step else current)
        assert client.request is not None
        assert client.request.session_snapshot == (SessionSnapshot() if step else None)
        if (outer, inner, step) == (0, 0, 0):
            current = _publish_new_roster_version(sqlite_session)
        if step:
            caller = sqlite_session.get_one(WorkflowNodeExecutionModel, node.execution_id)
            assert caller.agent_workspace_binding_id == workflow_allocations[0].binding_id
    assert len({request.workspace_id for request in workflow_allocations}) == len(workflow_allocations) == 3
    assert all(request.existing_workspace_ref is None for request in workflow_allocations)


def test_deep_workflow_iteration_bounds_the_key_and_keeps_outer_indexes() -> None:
    def key(outer_index: int) -> str:
        path = [("iteration", "outer", outer_index, False)]
        path.extend(("iteration", f"nested-{i}", i, i % 2 == 0) for i in range(32))
        node = _node_with_container_lineage(path)
        return resolve_workflow_agent_workspace_owner_scope(
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_run_id="workflow-run-1",
            conversation_id=None,
            node_id="n" * 255,
            workflow_agent_binding_id="binding-1",
            session_branch=node._session_branch_id(include_serial_iterations=True),
        ).owner_scope_key

    assert len(key(0)) <= 255
    assert key(0) != key(1)


# spec: agent-v2-workflow-execution/release-all-workflow-iteration-workspaces
def test_workflow_iteration_retires_and_enqueues_every_item_only_at_termination(
    sqlite_session: Session, workflow_allocations: list[CreateExecutionBindingRequest], monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[str] = []

    def enqueue(*, tenant_id: str, workspace_ids: list[str], **kwargs: object) -> None:
        assert tenant_id == "tenant-1"
        queued.extend(workspace_ids)

    monkeypatch.setattr(collect_agent_resources, "delay", enqueue)
    nodes = [
        _workflow_node(sqlite_session, [("iteration", "items", i, True)], FakeAgentBackendRunClient()) for i in range(3)
    ]
    for node in nodes:
        assert _workflow_result(node).status == WorkflowNodeExecutionStatus.SUCCEEDED
    layer = _retirement_layer(nodes[0])
    layer.on_event(GraphRunPausedEvent())
    assert not queued
    assert sqlite_session.scalars(select(AgentWorkspace.status)).all() == [AgentWorkingResourceStatus.ACTIVE] * 3

    layer.on_event(GraphRunPartialSucceededEvent(exceptions_count=1))
    sqlite_session.expire_all()
    assert sorted(queued) == sorted(request.workspace_id for request in workflow_allocations)
    assert sqlite_session.scalars(select(AgentWorkspace.status)).all() == [AgentWorkingResourceStatus.RETIRED] * 3
    assert (
        sqlite_session.scalars(select(AgentWorkspaceBinding.status)).all() == [AgentWorkingResourceStatus.RETIRED] * 3
    )


def test_agent_node_workflow_tool_does_not_resolve_outer_conversation_participant(sqlite_session: Session) -> None:
    binding_resolver = FakeBindingResolver()
    binding_resolver.agent.scope = AgentScope.WORKFLOW_ONLY
    binding_resolver.agent.source = AgentSource.WORKFLOW
    binding_resolver.binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    binding_resolver.binding.workflow_version = "draft"
    sqlite_session.add_all([binding_resolver.binding, binding_resolver.agent, binding_resolver.snapshot])
    sqlite_session.commit()
    store = FakeSessionStore()
    node = _node(
        binding_resolver=binding_resolver,
        session_store=store,
        workflow_tool_invocation_id="tool-call-1",
    )
    with (
        patch.object(binding_resolver, "resolve", wraps=WorkflowAgentBindingResolver().resolve),
        patch.object(
            WorkflowAgentWorkspaceStore,
            "load_active_participant",
            side_effect=AssertionError("Workflow Tool must not select an outer Chatflow participant"),
        ) as load_participant,
    ):
        events = list(node._run())

    assert cast(StreamCompletedEvent, events[0]).node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    load_participant.assert_not_called()
    assert store.existing_scope_lookups[0]["conversation_id"] == "conversation-1"
    assert store.existing_scope_lookups[0]["workflow_tool_invocation_id"] == "tool-call-1"
    scope = store.resolved_scopes[0]
    assert scope.agent_config_snapshot_id == "snapshot-1"
    assert scope.conversation_id == "conversation-1"
    assert scope.workflow_tool_invocation_id == "tool-call-1"
    assert scope.workspace_owner.owner_type == AgentWorkspaceOwnerType.WORKFLOW_RUN
    assert scope.workspace_owner.owner_id == "workflow-run-1"


def test_agent_node_maps_persisted_participant_lookup_error_to_node_failure() -> None:
    class _UnavailableParticipantStore(FakeSessionStore):
        def load_existing_node_execution_scope(self, **kwargs: object) -> WorkflowAgentSessionScope | None:
            del kwargs
            raise AgentWorkspaceNotFoundError("Workflow node participant Binding is unavailable")

    events = list(_node(session_store=_UnavailableParticipantStore())._run())

    assert len(events) == 1
    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "Workflow node participant Binding is unavailable"
    assert result.error_type == "agent_workflow_node_runtime_error"


def test_agent_node_passes_execution_id_to_session_store_and_runtime_request_builder() -> None:
    store = FakeSessionStore()
    request_builder = WorkflowAgentRuntimeRequestBuilder()
    node = _node(session_store=store, runtime_request_builder=request_builder)
    execution_id = node.execution_id

    with patch.object(request_builder, "build", wraps=request_builder.build) as build:
        list(node._run())

    assert str(UUID(execution_id)) == execution_id
    assert execution_id != node.id
    scope = store.resolved_scopes[0]
    build.assert_called_once()
    context = cast(WorkflowAgentRuntimeBuildContext, build.call_args.args[0])
    assert scope.node_id == node.id
    assert scope.node_execution_id == execution_id
    assert context.node_id == node.id
    assert context.node_execution_id == execution_id


def test_agent_node_run_streams_agent_message_delta_as_text_chunks():
    events = list(_node(agent_backend_client=AgentMessageDeltaBackendClient())._run())

    assert events[:2] == [
        StreamChunkEvent(selector=["agent-node", "text"], chunk="hello ", is_final=False),
        StreamChunkEvent(selector=["agent-node", "text"], chunk="", is_final=True),
    ]
    assert len(events) == 3
    result = cast(StreamCompletedEvent, events[2]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent"}
    agent_backend = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["agent_backend"]
    assert agent_backend["status"] == "succeeded"
    assert agent_backend["agent_message_delta_count"] == 1
    assert agent_backend["agent_message_delta_length"] == len("hello ")


def test_agent_node_run_normalizes_declared_datasource_file_output_with_canonical_mapping():
    datasource_reference = build_file_reference(record_id="datasource-file-1")
    with patch(
        "core.workflow.nodes.agent_v2.output_adapter.build_from_mapping",
        return_value=_restored_file(
            transfer_method=FileTransferMethod.DATASOURCE_FILE,
            reference=datasource_reference,
        ),
    ):
        events = list(
            _node(
                declared_outputs=[{"name": "report", "type": DeclaredOutputType.FILE}],
                agent_backend_client=FileOutputBackendClient(
                    output_payload={"report": {"transfer_method": "datasource_file", "reference": datasource_reference}}
                ),
            )._run()
        )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    report = result.outputs["report"]
    assert isinstance(report, FileSegment)
    assert report.value.transfer_method == FileTransferMethod.DATASOURCE_FILE
    assert report.value.reference == datasource_reference


def test_agent_node_run_normalizes_declared_remote_url_file_output_with_canonical_mapping():
    remote_url = "https://example.com/report.pdf"

    events = list(
        _node(
            declared_outputs=[{"name": "report", "type": DeclaredOutputType.FILE}],
            agent_backend_client=FileOutputBackendClient(
                output_payload={"report": {"transfer_method": "remote_url", "url": remote_url}}
            ),
        )._run()
    )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    report = result.outputs["report"]
    assert isinstance(report, FileSegment)
    assert report.value.transfer_method == FileTransferMethod.REMOTE_URL
    assert report.value.remote_url == remote_url


def test_agent_node_run_normalizes_declared_array_file_output_with_canonical_mappings():
    first_reference = build_file_reference(record_id="tool-file-1")
    second_reference = build_file_reference(record_id="tool-file-2")
    with patch(
        "core.workflow.nodes.agent_v2.output_adapter.build_from_mapping",
        side_effect=[
            _restored_file(transfer_method=FileTransferMethod.TOOL_FILE, reference=first_reference),
            _restored_file(transfer_method=FileTransferMethod.TOOL_FILE, reference=second_reference),
        ],
    ):
        events = list(
            _node(
                declared_outputs=[
                    {
                        "name": "attachments",
                        "type": DeclaredOutputType.ARRAY,
                        "array_item": {"type": DeclaredOutputType.FILE},
                    }
                ],
                agent_backend_client=FileOutputBackendClient(
                    output_payload={
                        "attachments": [
                            {"transfer_method": "tool_file", "reference": first_reference},
                            {"transfer_method": "tool_file", "reference": second_reference},
                        ]
                    }
                ),
            )._run()
        )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    attachments = result.outputs["attachments"]
    assert isinstance(attachments, ArrayFileSegment)
    assert [item.reference for item in attachments.value] == [first_reference, second_reference]


def test_agent_node_run_maps_failed_agent_backend_run_to_node_result():
    store = FakeSessionStore()
    events = list(_node(scenario=FakeAgentBackendScenario.FAILED, session_store=store)._run())

    assert len(events) == 1
    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "fake failure"
    assert result.error_type == "unit_test"
    assert store.saved[0][2] == SessionSnapshot(layers={})


@pytest.mark.parametrize(
    ("invoke_from", "accepted", "expect_diagnostic", "error_strategy"),
    [
        (InvokeFrom.DEBUGGER, True, True, None),
        (InvokeFrom.DEBUGGER, True, True, ErrorStrategy.FAIL_BRANCH),
        (InvokeFrom.DEBUGGER, False, False, ErrorStrategy.FAIL_BRANCH),
        (InvokeFrom.WEB_APP, True, False, None),
    ],
)
# spec: agent-v2-workflow-execution/record-truncation-after-request-acceptance
def test_agent_node_records_truncations_only_for_accepted_debugger_requests(
    monkeypatch: pytest.MonkeyPatch,
    invoke_from: InvokeFrom,
    accepted: bool,
    expect_diagnostic: bool,
    error_strategy: ErrorStrategy | None,
):
    original_get = FakeVariablePool.get

    def get(pool, selector):
        if tuple(selector) == ("previous-node", "text"):
            return StringSegment(value="x" * 4_500)
        return original_get(pool, selector)

    monkeypatch.setattr(FakeVariablePool, "get", get)
    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {"workflow_prompt": "Read {{#previous-node.text#}}."}
    )
    client = FakeAgentBackendRunClient(scenario=FakeAgentBackendScenario.FAILED)
    if not accepted:

        def reject(_request):
            raise AgentBackendValidationError("request rejected", detail={})

        monkeypatch.setattr(client, "create_run", reject)

    events = list(
        _node(
            agent_backend_client=client,
            binding_resolver=resolver,
            invoke_from=invoke_from,
            error_strategy=error_strategy,
        )._run()
    )

    terminal = events[-1]
    assert isinstance(terminal, StreamCompletedEvent)
    result = terminal.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    agent_log = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    if expect_diagnostic:
        assert agent_log["input_text_truncations"] == (
            {
                "selector": ("previous-node", "text"),
                "original_characters": 4_500,
                "limit": 4_000,
                "sent_characters": 4_000,
            },
        )
    else:
        assert "input_text_truncations" not in agent_log
    expected_carried_diagnostics = agent_log.get("input_text_truncations") if error_strategy else None
    assert result.process_data.get(AGENT_INPUT_TEXT_TRUNCATIONS_ON_FAILURE_KEY) == expected_carried_diagnostics


def test_agent_node_saves_success_snapshot_and_reuses_existing_snapshot():
    existing_snapshot = SessionSnapshot(layers={})
    store = FakeSessionStore(snapshot=existing_snapshot)
    client = FakeAgentBackendRunClient()
    node = _node(agent_backend_client=client, session_store=store)

    events = list(node._run())

    assert len(events) == 1
    assert store.saved
    scope, binding_id, saved_snapshot = store.saved[0]
    assert scope.workflow_run_id == "workflow-run-1"
    assert binding_id == "binding-1"
    assert saved_snapshot is not None
    assert client.request is not None
    assert client.request.session_snapshot is existing_snapshot


def test_agent_node_run_when_session_store_save_raises_records_persist_error_in_metadata():
    """A DB-side write failure must not crash the node; it should set
    ``session_snapshot_persist_error`` in the agent_backend metadata so the
    incident is observable from the workflow_node_executions record."""

    store = ExplodingSessionStore()
    events = list(_node(session_store=store)._run())

    assert len(events) == 1
    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    agent_backend = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["agent_backend"]
    assert agent_backend["session_snapshot_persisted"] is False
    assert agent_backend["session_snapshot_persist_error"] == "workflow_agent_workspace_store_error"


@pytest.mark.parametrize("failure_kind", ["backend", "transport"])
def test_agent_node_snapshot_save_failure_preserves_original_failure(failure_kind: str) -> None:
    store = ExplodingSessionStore()
    client = (
        FakeAgentBackendRunClient(scenario=FakeAgentBackendScenario.FAILED)
        if failure_kind == "backend"
        else FailingStreamBackendClient()
    )

    events = list(_node(agent_backend_client=client, session_store=store)._run())

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    if failure_kind == "backend":
        assert (result.error, result.error_type) == ("fake failure", "unit_test")
    else:
        assert result.error == "stream reconnect attempts exhausted"
        assert result.error_type == "agent_backend_stream_error"
    agent_backend = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["agent_backend"]
    assert agent_backend["session_snapshot_persisted"] is False
    assert agent_backend["session_snapshot_persist_error"] == "workflow_agent_workspace_store_error"
    assert store.save_attempts == [SessionSnapshot(layers={})]


@pytest.mark.parametrize("terminal_type", ["failed", "cancelled"])
def test_agent_node_terminal_without_snapshot_preserves_prior_session_without_write(terminal_type: str) -> None:
    store = FakeSessionStore()

    events = list(
        _node(
            agent_backend_client=TerminalWithoutSnapshotBackendClient(terminal_type=terminal_type),
            session_store=store,
        )._run()
    )

    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert store.saved == []


def test_agent_node_unexpected_post_resolution_failure_keeps_binding_identity():
    class _FailingSessionStore(FakeSessionStore):
        def load_or_create_node_execution_session(
            self,
            scope: WorkflowAgentSessionScope,
            *,
            home_snapshot_id: str,
        ) -> StoredWorkflowAgentSession:
            del scope, home_snapshot_id
            raise RuntimeError("session store failed")

    events = list(_node(session_store=_FailingSessionStore())._run())

    assert len(events) == 1
    result = cast(StreamCompletedEvent, events[0]).node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "session store failed"
    assert result.error_type == "agent_workflow_node_runtime_error"
    assert result.process_data == {
        "agent_id": "agent-1",
        "agent_config_snapshot_id": "snapshot-1",
        "workflow_agent_binding_id": "binding-1",
        "continue_agent_session": True,
        "agent_session_generation": "",
        "agent_session_branch": "",
    }


def test_agent_node_cancels_backend_run_when_stream_fails():
    client = FailingStreamBackendClient()
    node = _node(agent_backend_client=client)

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert isinstance(terminal, AgentBackendRunCancelledInternalEvent)
    assert failure is not None
    assert failure.node_run_result.process_data == {"workflow_agent_binding_id": "binding-1"}
    assert len(client.cancel_requests) == 1
    assert client.cancel_requests[0] is not None
    assert client.cancel_requests[0].reason == "event_stream_failed"


def test_agent_node_forwards_last_stream_cursor_when_cancelling_after_failure() -> None:
    client = FailingAfterStartedStreamBackendClient()
    node = _node(agent_backend_client=client)

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert isinstance(terminal, AgentBackendRunCancelledInternalEvent)
    assert failure is not None
    assert failure.node_run_result.error == "stream failed after started"
    assert client.cancel_after == ["cursor-1"]


def test_agent_node_cancels_backend_run_when_stream_ends_without_terminal_event():
    client = EmptyStreamBackendClient()
    node = _node(agent_backend_client=client)

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert isinstance(terminal, AgentBackendRunCancelledInternalEvent)
    assert failure is None
    assert client.cancel_requests[0] is not None
    assert client.cancel_requests[0].reason == "stream_ended_without_terminal_event"


def test_agent_node_cancels_backend_run_when_stream_raises_unexpected_error():
    client = GenericFailingStreamBackendClient()
    node = _node(agent_backend_client=client)

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert isinstance(terminal, AgentBackendRunCancelledInternalEvent)
    assert failure is not None
    assert failure.node_run_result.error == "unexpected stream failure"
    assert failure.node_run_result.process_data == {"workflow_agent_binding_id": "binding-1"}
    assert client.cancel_requests[0] is not None
    assert client.cancel_requests[0].reason == "event_stream_failed"


def test_agent_node_uses_graph_abort_reason_when_cancel_request_fails(caplog):
    client = CancelFailingStreamBackendClient()
    node = _node(agent_backend_client=client)
    node.runtime_state.graph_execution = SimpleNamespace(aborted=True)

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert terminal is None
    assert failure is not None
    assert failure.node_run_result.error == "stream reconnect attempts exhausted"
    assert failure.node_run_result.error_type == "agent_backend_stream_error"
    assert client.cancel_requests[0] is not None
    assert client.cancel_requests[0].reason == "workflow_graph_aborted"
    assert "Failed to finish cancelling Workflow Agent backend run" in caplog.text


def test_agent_node_cancels_backend_run_for_unexpected_internal_event():
    client = FakeAgentBackendRunClient()
    node = _node(agent_backend_client=client)
    node._agent_backend_client.cancel_run_and_wait = MagicMock(  # type: ignore[method-assign]
        return_value=RunCancelledEvent(run_id="run-1")
    )
    node._event_adapter.adapt = MagicMock(  # type: ignore[method-assign]
        return_value=[SimpleNamespace(type=AgentBackendInternalEventType.RUN_FAILED)]
    )

    terminal, failure = _drain_event_stream(node, stream_text=True)

    assert terminal is None
    assert failure is not None
    assert failure.node_run_result.error == (
        "Unexpected internal event type <AgentBackendInternalEventType.RUN_FAILED: 'run_failed'>"
    )
    assert failure.node_run_result.process_data == {"workflow_agent_binding_id": "binding-1"}
    node._agent_backend_client.cancel_run_and_wait.assert_called_once()


@pytest.mark.parametrize("chatflow", [False, True], ids=["workflow", "chatflow"])
@pytest.mark.parametrize("terminal", ["success", "failed", "cancelled", "transport_error"])
def test_agent_node_preserves_process_in_every_terminal_result(chatflow: bool, terminal: str) -> None:
    class ProcessClient(FakeAgentBackendRunClient):
        def _events(self, run_id: str):
            created_at = datetime(2026, 9, 28, tzinfo=UTC)
            yield RunStartedEvent(id="start", run_id=run_id, created_at=created_at)
            stream = [
                PartStartEvent(index=0, part=ThinkingPart(content="先检查")),
                PartDeltaEvent(index=0, delta=ThinkingPartDelta(content_delta="请求条件")),
                PartEndEvent(index=0, part=ThinkingPart(content="先检查请求条件")),
                PartStartEvent(index=1, part=TextPart(content="开始查询")),
                PartStartEvent(index=2, part=ToolCallPart("search", '{"query":', tool_call_id="call-1")),
                PartDeltaEvent(index=2, delta=ToolCallPartDelta(args_delta='"Dify"}')),
                FunctionToolCallEvent(ToolCallPart("search", {"query": "Dify"}, tool_call_id="call-1")),
                FunctionToolResultEvent(ToolReturnPart("search", {"result": "found"}, tool_call_id="call-1")),
                PartStartEvent(index=0, part=ThinkingPart(content="整理结果")),
                PartStartEvent(index=1, part=TextPart(content="最终")),
                PartDeltaEvent(index=1, delta=TextPartDelta(content_delta="回答")),
            ]
            for index, data in enumerate(stream):
                event = PydanticAIStreamRunEvent(id=f"process-{index}", run_id=run_id, created_at=created_at, data=data)
                yield PydanticAIStreamRunEvent.model_validate_json(event.model_dump_json())
            if terminal == "transport_error":
                raise AgentBackendStreamError("interrupted connection")
            if terminal == "cancelled":
                yield RunCancelledEvent(run_id=run_id, data=RunCancelledEventData(message="cancelled"))
            elif terminal == "success":
                yield RunSucceededEvent(
                    run_id=run_id,
                    data=RunSucceededEventData(output="最终回答", session_snapshot=SessionSnapshot(layers={})),
                )
            else:
                self.scenario = FakeAgentBackendScenario(terminal)
                yield super()._events(run_id)[-1]

    node = _node(agent_backend_client=ProcessClient())
    if not chatflow:
        original_get = node.runtime_state.variable_pool.get
        node.runtime_state.variable_pool.get = lambda selector: (
            None if tuple(selector) == ("sys", "conversation_id") else original_get(selector)
        )
    event = list(node._run())[-1]
    assert isinstance(event, StreamCompletedEvent)
    result = event.node_run_result
    steps = result.process_data["agent_thoughts"]
    assert [step["thought"] for step in steps if step["thought"]] == ["先检查请求条件", "整理结果"]
    assert steps[1]["answer"] == "开始查询"
    tool_steps = [step for step in steps if step["tool"]]
    assert len(tool_steps) == 1
    assert tool_steps[0]["tool"] == "search"
    assert json.loads(tool_steps[0]["tool_input"]) == {"query": "Dify"}
    assert json.loads(tool_steps[0]["observation"]) == {"result": "found"}
    assert [step["position"] for step in steps] == list(range(1, len(steps) + 1))
    assert len({step["id"] for step in steps}) == len(steps)
    assert all(step["created_at"] == int(datetime(2026, 9, 28, tzinfo=UTC).timestamp()) for step in steps)
    assert "先检查请求条件" not in json.dumps(result.metadata, ensure_ascii=False)
    stored = WorkflowNodeExecutionModel(
        id="persisted-execution-id",
        inputs=json.dumps(result.inputs),
        process_data=json.dumps(result.process_data),
        outputs=json.dumps(result.outputs),
        execution_metadata=json.dumps(result.metadata),
        status=result.status,
        error=result.error,
        elapsed_time=1,
        title="Agent node",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user-1",
    )
    stored.created_at = datetime(2026, 9, 28, tzinfo=UTC)
    response = AgentLogMessageItemResponse.model_validate(AgentObservabilityQueries._workflow_message(stored))
    assert [step.thought for step in response.agent_thoughts if step.thought] == ["先检查请求条件", "整理结果"]
    assert all(step.message_id == stored.id for step in response.agent_thoughts)
    assert [step.observation for step in response.agent_thoughts if step.tool] == [tool_steps[0]["observation"]]
    if terminal == "success":
        assert result.outputs == {"text": "最终回答"}
        assert not any(step["answer"] == "最终回答" for step in steps)
    else:
        assert steps[-1]["answer"] == "最终回答"
    assert result.status == (
        WorkflowNodeExecutionStatus.SUCCEEDED if terminal == "success" else WorkflowNodeExecutionStatus.FAILED
    )


def test_node_output_retry_keeps_process_from_both_attempts():
    class RetryingClient(FakeAgentBackendRunClient):
        def create_run(self, request):
            self.run_id = "run-0" if self.request is None else "run-1"
            return super().create_run(request)

        def _events(self, run_id):
            yield PydanticAIStreamRunEvent(
                run_id=run_id,
                data=PartStartEvent(index=0, part=ThinkingPart(content=f"thinking-{run_id}")),
            )
            yield RunSucceededEvent(
                run_id=run_id,
                data=RunSucceededEventData(
                    output={"summary": 42 if run_id == "run-0" else "valid"},
                    session_snapshot=SessionSnapshot(layers={}),
                ),
            )

    node = _node(
        agent_backend_client=RetryingClient(),
        declared_outputs=[
            {
                "name": "summary",
                "type": DeclaredOutputType.STRING,
                "failure_strategy": {"retry": {"enabled": True, "max_retries": 1}},
            }
        ],
    )
    completed = list(node._run())[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    steps = result.process_data["agent_thoughts"]
    assert [step["thought"] for step in steps] == ["thinking-run-0", "thinking-run-1"]
    assert [step["chain_id"] for step in steps] == ["run-0", "run-1"]
    assert [step["position"] for step in steps] == [1, 2]
    assert result.outputs == {"summary": "valid"}


def test_agent_node_records_stream_usage_metadata():
    metadata = {"agent_backend": {"run_id": "run-1"}}

    DifyAgentNode._record_stream_metadata(
        metadata,
        AgentBackendStreamInternalEvent(
            run_id="run-1",
            source_event_id="1-1",
            event_kind="model_response",
            data={"usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}},
        ),
    )

    agent_backend = metadata["agent_backend"]
    assert agent_backend["last_stream_event_id"] == "1-1"
    assert agent_backend["last_stream_event_kind"] == "model_response"
    assert agent_backend["usage"] == {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}


def test_agent_node_records_only_trusted_knowledge_sources_and_deduplicates():
    from dify_agent.protocol import PydanticAIStreamRunEvent
    from pydantic_ai.messages import FunctionToolResultEvent, ToolReturnPart

    citation = {
        "id": "kfs_" + "a" * 32,
        "control_space_id": "00000000-0000-4000-8000-000000000001",
        "space_name": "Docs",
        "node_id": "node",
        "document_asset_id": "doc",
        "artifact_hash": "hash",
    }
    metadata = {}
    for trusted in (False, True, True):
        part = ToolReturnPart(
            tool_name="shell_run",
            tool_call_id="call-1",
            content={"knowledge_fs_citations": [citation]},
            metadata={"knowledge_fs_citations": [citation]} if trusted else {},
        )
        event = PydanticAIStreamRunEvent(run_id="run-1", data=FunctionToolResultEvent(part=part))
        DifyAgentNode._record_stream_metadata(
            metadata, AgentBackendStreamInternalEvent(run_id="run-1", data=event.model_dump(mode="json")["data"])
        )
        if not trusted:
            assert "knowledge_fs_sources" not in metadata
    sources = metadata["knowledge_fs_sources"]
    assert len(sources) == 1
    assert sources[0]["knowledge_fs_citation"]["id"] == citation["id"]


def test_agent_node_projects_tool_activity_into_agent_log_events(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tool_activity, "monotonic", itertools.count(10.0, 1.25).__next__)
    node = _node(agent_backend_client=ToolActivityBackendClient())
    events = list(node._run())

    agent_logs = [event for event in events if isinstance(event, AgentLogEvent)]
    assert [log.status for log in agent_logs] == ["running", "succeeded"]
    running, finished = agent_logs
    assert running.message_id == finished.message_id == "fake-run-1:call-1"
    assert running.node_id == "agent-node"
    assert running.node_execution_id == finished.node_execution_id == node.execution_id
    assert running.parent_id is None
    assert running.label == "shell_run"
    assert running.metadata == {"agent_node_version": "2", "kind": "tool"}
    assert running.data["tool_call_id"] == "call-1"
    assert running.data["tool_name"] == "shell_run"
    assert json.loads(running.data["tool_input"]) == {"command": "ls"}
    assert running.data["tool_output"] == ""
    assert isinstance(running.data["node_title"], str)
    assert finished.error is None
    assert finished.data["tool_output"] == "a.txt"
    assert finished.metadata == {"agent_node_version": "2", "kind": "tool", "elapsed_time": 1.25}

    chunks = [event for event in events if isinstance(event, StreamChunkEvent)]
    assert chunks == [
        StreamChunkEvent(selector=["agent-node", "text"], chunk="hello agent", is_final=False),
        StreamChunkEvent(selector=["agent-node", "text"], chunk="", is_final=True),
    ]
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent"}
    (action,) = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert action["message_id"] == "fake-run-1:call-1"
    assert action["label"] == "shell_run"
    assert action["status"] == "succeeded"
    assert action["error"] is None
    assert action["data"]["tool_output"] == "a.txt"
    assert action["metadata"] == {"agent_node_version": "2", "kind": "tool", "elapsed_time": 1.25, "attempt": 0}


def test_agent_node_projects_early_started_running_and_succeeded_tool_activity():
    events = list(_node(agent_backend_client=ToolActivityBackendClient(early_start=True))._run())

    agent_logs = [event for event in events if isinstance(event, AgentLogEvent)]
    assert [log.status for log in agent_logs] == ["started", "running", "succeeded"]
    previewed, running, finished = agent_logs
    assert previewed.message_id == running.message_id == finished.message_id == "fake-run-1:call-1"
    assert json.loads(previewed.data["tool_input"]) == {"script": "ls"}
    assert json.loads(running.data["tool_input"]) == {"script": "ls -la", "timeout": 30}
    assert finished.data["tool_output"] == "a.txt"

    final_chunk_index = next(
        index for index, event in enumerate(events) if isinstance(event, StreamChunkEvent) and event.is_final
    )
    assert all(events.index(log) < final_chunk_index for log in agent_logs)


def test_agent_node_dispatch_maps_agent_log_to_legacy_node_run_event():
    node = _node()
    payload = AgentLogEvent(
        message_id="fake-run-1:call-1",
        label="shell_run",
        node_execution_id=node.execution_id,
        parent_id=None,
        error=None,
        status="started",
        data={"tool_call_id": "call-1", "tool_name": "shell_run"},
        metadata={"agent_node_version": "2", "kind": "tool"},
        node_id="agent-node",
    )

    dispatched = node._dispatch(payload)

    assert type(dispatched) is NodeRunAgentLogEvent
    assert dispatched.message_id == "fake-run-1:call-1"
    assert dispatched.node_execution_id == node.execution_id
    assert dispatched.node_id == "agent-node"
    assert dispatched.status == "started"
    assert dispatched.data == {"tool_call_id": "call-1", "tool_name": "shell_run"}
    assert dispatched.metadata == {"agent_node_version": "2", "kind": "tool"}


def test_agent_node_structured_run_suppresses_tool_activity_and_stream_chunks(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tool_activity, "monotonic", iter([0.0, 0.5, 2.0]).__next__)
    events = list(
        _node(
            declared_outputs=[{"name": "summary", "type": DeclaredOutputType.STRING}],
            agent_backend_client=ToolActivityBackendClient(
                output={"text": "hello agent", "summary": "Short summary"},
                include_delta=True,
                early_start=True,
            ),
        )._run()
    )

    assert not any(isinstance(event, AgentLogEvent) for event in events)
    assert not any(isinstance(event, StreamChunkEvent) for event in events)
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent", "summary": "Short summary"}
    (action,) = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert json.loads(action["data"]["tool_input"]) == {"script": "ls -la", "timeout": 30}
    assert action["data"]["tool_output"] == "a.txt"
    # Timed from the early start preview, not from the later complete arguments.
    assert action["metadata"]["elapsed_time"] == 0.5

    agent_backend = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["agent_backend"]
    assert agent_backend["run_id"] == "fake-run-1"
    assert agent_backend["status"] == "succeeded"
    assert agent_backend["agent_message_delta_count"] == 1


def test_agent_node_default_value_strategy_suppresses_tool_activity_and_stream_chunks():
    events = list(
        _node(
            error_strategy=ErrorStrategy.DEFAULT_VALUE,
            agent_backend_client=ToolActivityBackendClient(early_start=True),
        )._run()
    )

    assert not any(isinstance(event, AgentLogEvent) for event in events)
    assert not any(isinstance(event, StreamChunkEvent) for event in events)
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "hello agent"}
    (action,) = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert json.loads(action["data"]["tool_input"]) == {"script": "ls -la", "timeout": 30}
    assert action["data"]["tool_output"] == "a.txt"


def test_agent_node_output_routes_suppress_tool_activity_and_stream_chunks():
    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": True,
                "routes": [{"id": "route-0", "name": "Zero"}, {"id": "route-1", "name": "One"}],
            }
        }
    )
    events = list(
        _node(
            binding_resolver=resolver,
            agent_backend_client=ToolActivityBackendClient(
                output={"text": "hello agent", "switch": "route-1"},
                early_start=True,
            ),
        )._run()
    )

    assert not any(isinstance(event, AgentLogEvent) for event in events)
    assert not any(isinstance(event, StreamChunkEvent) for event in events)
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.edge_source_handle == "route-1"
    assert result.outputs == {"text": "hello agent", "switch": "route-1"}
    (action,) = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert json.loads(action["data"]["tool_input"]) == {"script": "ls -la", "timeout": 30}
    assert action["data"]["tool_output"] == "a.txt"


@pytest.mark.parametrize("stream_text", [True, False])
def test_agent_node_transport_failure_closes_unfinished_tool_calls(stream_text: bool):
    events, (terminal, failure) = _collect_event_stream(
        _node(agent_backend_client=ToolCallThenFailingStreamBackendClient()),
        stream_text=stream_text,
    )

    agent_logs = [event for event in events if isinstance(event, AgentLogEvent)]
    if stream_text:
        assert [log.status for log in agent_logs] == ["running", "failed"]
        assert agent_logs[1].error == "stream failed mid-tool"
        assert agent_logs[1].data["tool_call_id"] == "call-1"
    else:
        assert agent_logs == []
    assert isinstance(terminal, AgentBackendRunCancelledInternalEvent)
    assert failure is not None
    assert failure.node_run_result.error == "stream failed mid-tool"
    (action,) = failure.node_run_result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert action["status"] == "failed"
    assert action["error"] == "stream failed mid-tool"


@pytest.mark.parametrize("stream_text", [True, False])
def test_agent_node_retains_terminal_reservations_and_marks_missing_results_unconfirmed(stream_text: bool) -> None:
    summary = ToolCallLimitSnapshot(
        tool_identity="operation",
        limit=3,
        used=1,
        call_ids={hashlib.sha256(b"call-1").hexdigest(): 1},
    )
    node = _node(agent_backend_client=ToolCallThenCancelledBackendClient(call_limits={"digest": summary}))
    metadata = {"agent_backend": {}}
    events = list(
        node._consume_event_stream(
            "run-1",
            inputs={},
            process_data={},
            metadata=metadata,
            stream_text=stream_text,
        )
    )
    logs = [event for event in events if isinstance(event, AgentLogEvent)]
    if stream_text:
        assert logs[-1].status == "cancelled"
        assert logs[-1].data["call_limit"]["execution_status"] == "unconfirmed"
        assert logs[-1].data["call_limit"]["used"] == 1
        assert logs[-1].data["call_limit"]["limit"] == 3
    else:
        assert logs == []
    assert metadata["agent_backend"]["tool_call_limits"]["digest"]["used"] == 1


def test_agent_node_stream_end_without_terminal_run_fails_with_stream_exhausted_error():
    events = list(_node(agent_backend_client=ToolCallThenUncancellableStreamEndBackendClient())._run())

    agent_logs = [event for event in events if isinstance(event, AgentLogEvent)]
    assert [log.status for log in agent_logs] == ["running", "failed"]
    assert agent_logs[-1].error == STREAM_EXHAUSTED_ERROR
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == STREAM_EXHAUSTED_ERROR
    assert result.error_type == "agent_backend_stream_error"


@pytest.mark.parametrize(
    ("enabled", "count", "output", "expected_handle"),
    [
        (False, 2, "hello", "source"),
        (True, 2, {"text": "hello", "switch": "route-1"}, "route-1"),
    ],
)
def test_agent_node_selects_the_configured_success_exit(enabled, count, output, expected_handle):
    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": enabled,
                "routes": [{"id": f"route-{i}", "name": "Condition"} for i in range(count)],
            }
        }
    )
    node = _node(binding_resolver=resolver, agent_backend_client=FileOutputBackendClient(output_payload=output))
    result = list(node._run())[-1].node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.edge_source_handle == expected_handle
    assert result.outputs == (output if isinstance(output, dict) else {"text": output})


@pytest.mark.parametrize(
    ("enabled", "error_strategy", "expected_execution_type"),
    [
        (False, None, NodeExecutionType.EXECUTABLE),
        (True, None, NodeExecutionType.BRANCH),
        (False, ErrorStrategy.DEFAULT_VALUE, NodeExecutionType.EXECUTABLE),
        (True, ErrorStrategy.FAIL_BRANCH, NodeExecutionType.BRANCH),
        (True, ErrorStrategy.DEFAULT_VALUE, None),
    ],
)
def test_agent_routes_initialize_through_workflow_node_factory(
    enabled, error_strategy, expected_execution_type, config_overrides
):
    from core.workflow.node_factory import DifyNodeFactory
    from core.workflow.node_runtime import build_knowledge_index_files

    config_overrides(AGENT_BACKEND_USE_FAKE=True)
    template = _node()
    factory = DifyNodeFactory(
        template.init_params,
        template.runtime_state,
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_knowledge_index_files(),
    )
    node_data = template.node_data.model_dump(mode="python", by_alias=True)
    node_data.update(
        agent_output_routes={
            "enabled": enabled,
            "routes": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
        },
        error_strategy=error_strategy,
    )
    # Exercise the production factory's concrete node-data validation.
    node_config = {"id": "agent-node", "data": node_data}
    if expected_execution_type is None:
        with pytest.raises(ValueError, match="default-value"):
            factory.create_node(node_config)
        return

    node = factory.create_node(node_config)
    assert isinstance(node, DifyAgentNode)
    assert node.execution_type == expected_execution_type
    assert node.node_data.agent_output_routes.enabled is enabled


def test_agent_routes_use_the_successful_retry_to_fan_out_and_skip_other_branches():
    from graphon.engine.scheduler import Scheduler
    from graphon.engine_events.traversal import GraphEdgeSkippedEvent, GraphEdgeTakenEvent
    from graphon.enums import NodeState
    from graphon.graph.edge import Edge
    from graphon.graph.graph import Graph
    from graphon.nodes.end.end_node import EndNode
    from graphon.nodes.end.entities import EndNodeData

    outputs = iter([{"score": "invalid", "switch": "a"}, {"score": 42, "switch": "b"}])

    class RetryingBackendClient(FileOutputBackendClient):
        def _events(self, run_id: str):
            self.output_payload = next(outputs)
            return super()._events(run_id)

    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [
                {
                    "name": "score",
                    "type": "number",
                    "failure_strategy": {"retry": {"enabled": True, "max_retries": 1}},
                }
            ],
            "output_routes": {
                "enabled": True,
                "routes": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
            },
        }
    )
    node = _node(binding_resolver=resolver, agent_backend_client=RetryingBackendClient(output_payload={}))
    result = list(node._run())[-1].node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs["score"] == 42

    edges = {
        target: Edge(id=target, tail="agent-node", head=target, source_handle=handle)
        for target, handle in [("a-end", "a"), ("b-end-1", "b"), ("b-end-2", "b")]
    }
    leaves = {
        target: EndNode(
            node_id=target,
            data=EndNodeData(title=target, outputs=[]),
            init_params=node.init_params,
            runtime_state=node.runtime_state,
        )
        for target in edges
    }
    graph = Graph(
        root_node=node,
        nodes={"agent-node": node, **leaves},
        edges=edges,
        out_edges={"agent-node": list(edges)},
        in_edges={target: [target] for target in edges},
    )
    ready, traversed = Scheduler(graph, node.runtime_state, "root").process_node_success(
        "agent-node", result.edge_source_handle
    )
    assert ready == ["b-end-1", "b-end-2"]
    assert [event.edge_id for event in traversed if isinstance(event, GraphEdgeTakenEvent)] == ["b-end-1", "b-end-2"]
    assert [event.edge_id for event in traversed if isinstance(event, GraphEdgeSkippedEvent)] == ["a-end"]
    assert leaves["a-end"].state == NodeState.SKIPPED


@pytest.mark.parametrize("output", ["plain text", {}, {"switch": None}, {"switch": 1}, {"switch": "unknown"}])
def test_agent_node_rejects_invalid_route_selection_without_custom_outputs(output):
    resolver = FakeBindingResolver()
    resolver.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": True,
                "routes": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
            }
        }
    )
    node = _node(binding_resolver=resolver, agent_backend_client=FileOutputBackendClient(output_payload=output))
    result = list(node._run())[-1].node_run_result
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error_type == "output_route_selection_failed"


@pytest.mark.parametrize(
    ("enabled", "count", "expected"),
    [
        (False, 2, {"agent-node.#previous.report#": ["previous", "report"]}),
        (
            True,
            2,
            {
                "agent-node.#previous.report#": ["previous", "report"],
                "agent-node.#env.threshold#": ["env", "threshold"],
                "agent-node.#sys.query#": ["sys", "query"],
            },
        ),
    ],
)
def test_agent_route_conditions_load_variables_only_when_routing_is_enabled(enabled, count, expected):
    mapping = DifyAgentNode._extract_variable_selector_to_variable_mapping(
        graph_config={},
        node_id="agent-node",
        node_data={
            "agent_task": "{{#previous.report#}}",
            "agent_output_routes": {
                "enabled": enabled,
                "routes": [
                    {"id": str(i), "name": "{{#previous.report#}} {{#env.threshold#}} {{#sys.query#}} {{# space.x #}}"}
                    for i in range(count)
                ],
            },
        },
    )
    assert mapping == expected


def test_disabled_routes_continue_through_graphon_default_values():
    from graphon.engine.event.node_failure import NodeFailureHandler
    from graphon.engine.scheduler import Scheduler
    from graphon.engine_events.node import NodeRunExceptionEvent, NodeRunFailedEvent
    from graphon.graph.edge import Edge
    from graphon.graph.graph import Graph
    from graphon.node_events import NodeRunResult
    from graphon.runtime.execution import GraphExecution

    node = _node(error_strategy=ErrorStrategy.DEFAULT_VALUE)
    edges = {target: Edge(id=target, tail="agent-node", head=target) for target in ["next-a", "next-b"]}
    graph = Graph(root_node=node, nodes={"agent-node": node}, edges=edges, out_edges={"agent-node": list(edges)})
    failure = NodeRunFailedEvent(
        id="execution",
        node_id="agent-node",
        node_type=BuiltinNodeTypes.AGENT,
        start_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        error="backend failed",
        node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.FAILED, error="backend failed"),
    )
    result = NodeFailureHandler(graph, GraphExecution(workflow_id="workflow-1")).handle(frame_id="root", event=failure)
    assert isinstance(result, NodeRunExceptionEvent)
    assert result.node_run_result.outputs["text"] == "fallback"
    ready, traversed = Scheduler(graph, node.runtime_state, "root").process_node_success(
        "agent-node", result.node_run_result.edge_source_handle
    )
    assert ready == ["next-a", "next-b"]
    assert [event.edge_id for event in traversed] == ["next-a", "next-b"]


class _WorkflowOutputOnlyPolicy:
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        raise AssertionError("An output-only scenario cannot admit another Call")

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        raise AssertionError("An output-only scenario cannot dispatch another Call")


class _WorkflowFileRunRequestBuilder(WorkflowAgentRuntimeRequestBuilder):
    def __init__(self, delegation: AgentCallLaunch) -> None:
        super().__init__()
        self._delegation = delegation

    @override
    def build(self, context: WorkflowAgentRuntimeBuildContext) -> WorkflowAgentRuntimeRequest:
        return replace(super().build(context), delegation=self._delegation)


@pytest.mark.parametrize("sqlite_session", [(ToolFile, AgentCall, AgentCallParentRun, WorkflowRun)], indirect=True)
@pytest.mark.parametrize("foreign_is_declared", [False, True])
def test_agent_node_only_publishes_workflow_file_grants_from_original_run(
    sqlite_session: Session, foreign_is_declared: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id, user_id, root_run_id, parent_run_id = [str(uuid4()) for _ in range(4)]
    parent = ParentScope(
        tenant_id=tenant_id,
        app_id="app-1",
        root_run_id=root_run_id,
        parent_run_id=parent_run_id,
        parent_agent_id=str(uuid4()),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id="user-1",
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=root_run_id,
    )
    calls = SqlAlchemyAgentCallRepository(sessionmaker(bind=sqlite_session.get_bind()))
    calls.register_parent(ParentRegistration(parent, datetime.now(UTC) + timedelta(minutes=5)))
    delegation = AgentCallLaunch(
        scope=parent,
        calls=AgentCallService(calls, _WorkflowOutputOnlyPolicy()),
        layer=RunLayerSpec(name="agent_call", config={}),
        names={},
    )
    owned, delivered, foreign = (
        ToolFile(
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=None,
            file_key=f"private/{name}",
            mimetype="application/pdf",
            name=name,
            size=12,
            agent_run_id=str(uuid4()),
        )
        for name in ("owner.pdf", "delivered.pdf", "foreign.pdf")
    )
    sqlite_session.add_all((owned, delivered, foreign))
    sqlite_session.commit()

    def mapping(file: ToolFile) -> dict[str, str]:
        return {"transfer_method": "tool_file", "reference": build_file_reference(record_id=file.id)}

    outputs: dict[str, object] = {
        "owned": {"id": owned.id},
        "deliveries": [mapping(delivered)],
        "foreign": mapping(foreign) if foreign_is_declared else {"id": foreign.id},
    }
    client = FileOutputBackendClient(output_payload=outputs)
    client.run_id = str(uuid4())
    expected_candidates = frozenset({owned.id, delivered.id, foreign.id})
    recorded: list[frozenset[str]] = []

    def authorize(scope: ParentScope, native_run_id: str, candidates: frozenset[str]) -> frozenset[str]:
        assert scope == parent
        assert native_run_id == client.run_id
        recorded.append(candidates)
        return frozenset({owned.id, delivered.id})

    declarations: list[dict[str, object]] = [
        {"name": "deliveries", "type": "array", "array_item": {"type": "file"}, "required": True}
    ]
    if foreign_is_declared:
        declarations.append({"name": "foreign", "type": "file", "required": True})
    node = _node(
        tenant_id=tenant_id,
        declared_outputs=declarations,
        runtime_request_builder=_WorkflowFileRunRequestBuilder(delegation),
        agent_backend_client=client,
        output_adapter=WorkflowAgentOutputAdapter(tool_file_rebacker=reback_tool_file_output),
        file_validator=AgentOutputFileTenantValidator(sessionmaker(bind=sqlite_session.get_bind())),
        output_file_authority=authorize,
    )

    initial = FileAccessScope(
        tenant_id, "user-1", UserFrom.ACCOUNT, InvokeFrom.DEBUGGER, granted_tool_file_ids=frozenset({foreign.id})
    )
    with bind_file_access_scope(initial):
        execution = ExecutionContextLayer()
        with execution.enter_context():
            event = list(node._run())[-1]
            assert isinstance(event, StreamCompletedEvent)
            result = event.node_run_result
        with execution.enter_context():
            final_scope = get_current_file_access_scope()
            assert final_scope is not None
            newly_granted = final_scope.granted_tool_file_ids - initial.granted_tool_file_ids

    assert recorded == [expected_candidates]
    if foreign_is_declared:
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert result.error_type == "output_type_check_failed"
        assert not newly_granted
    else:
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert isinstance(result.outputs["owned"], FileSegment)
        assert result.outputs["owned"].value.filename == "owner.pdf"
        assert isinstance(result.outputs["deliveries"], ArrayFileSegment)
        assert [file.filename for file in result.outputs["deliveries"].value] == ["delivered.pdf"]
        assert result.outputs["foreign"] == {"id": foreign.id}
        assert newly_granted == {owned.id, delivered.id}

        def load_bytes(key: str, *, stream: bool) -> bytes:
            assert not stream
            assert key == delivered.file_key
            return b"authorized workflow attachment"

        def download_uri(owner: RunFileOwner, file_id: str) -> str:
            assert owner == RunFileOwner(parent, client.run_id)
            assert file_id == delivered.id
            return "/files/agent-call/download?ticket=scoped"

        monkeypatch.setattr(storage, "load", load_bytes)

        class FileDownloads:
            def workflow_output_download_uri(self, owner: RunFileOwner, file_id: str) -> str:
                return download_uri(owner, file_id)

        class FileApplicationServices:
            agent_call_files = FileDownloads()

        monkeypatch.setattr("extensions.ext_application_services.application_services", FileApplicationServices)

        runtime = create_dify_workflow_file_runtime()
        forwarded = result.outputs["deliveries"].value[0]
        with execution.enter_context():
            assert runtime.load_file_bytes(file=forwarded) == b"authorized workflow attachment"
            assert runtime.resolve_file_uri(file=forwarded) == "/files/agent-call/download?ticket=scoped"

        # A fresh workflow in the same tenant receives no publication grant.
        with bind_file_access_scope(FileAccessScope(tenant_id, "user-1", UserFrom.ACCOUNT, InvokeFrom.DEBUGGER)):
            with pytest.raises(ValueError, match="Tool file"):
                runtime.load_file_bytes(file=forwarded)


class _WorkflowStreamCallPolicy:
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        assert scope.surface == ParentSurface.WORKFLOW
        assert request.target.kind == TargetKind.DIFY
        return PolicyDecision(True, pinned_snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.surface == ParentSurface.WORKFLOW
        return PolicyDecision(True, queued.pinned_snapshot_id or str(uuid4()))


class _WorkflowCallStreamingClient(FakeAgentBackendRunClient):
    """Commit real ledger transitions between public backend SSE tool events."""

    def __init__(self, service: AgentCallService, scope: ParentScope, target: Target) -> None:
        super().__init__(run_id=str(uuid4()))
        self.service = service
        self.scope = scope
        self.target = target
        self.call_id: str | None = None

    @override
    def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[RunEvent]:
        assert after is None
        assert should_stop is not None
        assert not should_stop()
        now = datetime.now(UTC)
        yield RunStartedEvent(id="1-0", run_id=run_id, created_at=now)
        receipt = self.service.admit(
            self.scope, AdmissionRequest(str(uuid4()), self.target, {"task": "approved handoff"})
        )
        self.call_id = receipt.call_id
        yield PydanticAIStreamRunEvent(
            id="2-0",
            run_id=run_id,
            created_at=now,
            data=FunctionToolCallEvent(
                part=ToolCallPart(
                    tool_name="call_agent",
                    tool_call_id="legacy-handoff",
                    args={"input": "duplicate transport payload"},
                )
            ),
        )

        permit = self.service.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        self.service.record_started(self.scope, receipt.call_id, permit.dispatch_token, str(uuid4()))
        self.service.append_child_message(
            self.scope,
            receipt.call_id,
            permit.dispatch_token,
            "one-progress",
            MessageKind.PROGRESS,
            {"message": "actual child progress"},
        )
        yield PydanticAIStreamRunEvent(
            id="3-0",
            run_id=run_id,
            created_at=now,
            data=FunctionToolResultEvent(
                part=ToolReturnPart(
                    tool_name="call_agent",
                    tool_call_id="legacy-handoff",
                    content="duplicate transport result",
                    outcome="success",
                )
            ),
        )

        yield PydanticAIStreamRunEvent(
            id="4-0",
            run_id=run_id,
            created_at=now,
            data=FunctionToolCallEvent(
                part=ToolCallPart(tool_name="shell_run", tool_call_id="ordinary-tool", args={"command": "ls"})
            ),
        )
        yield PydanticAIStreamRunEvent(
            id="5-0",
            run_id=run_id,
            created_at=now,
            data=FunctionToolResultEvent(
                part=ToolReturnPart(
                    tool_name="shell_run", tool_call_id="ordinary-tool", content="file.txt", outcome="success"
                )
            ),
        )

        self.service.finish_call(
            self.scope,
            receipt.call_id,
            permit.dispatch_token,
            TerminalResult("actual-result", CallStatus.SUCCEEDED, {"response": "child reply"}),
        )
        yield RunSucceededEvent(
            id="6-0",
            run_id=run_id,
            created_at=now,
            data=RunSucceededEventData(output="workflow reply", session_snapshot=SessionSnapshot()),
        )


@pytest.mark.parametrize(
    ("invoke_from", "user_from", "can_show"),
    [
        (InvokeFrom.DEBUGGER, UserFrom.ACCOUNT, True),
        (InvokeFrom.SERVICE_API, UserFrom.END_USER, False),
        (InvokeFrom.SERVICE_API, UserFrom.ACCOUNT, False),
        (InvokeFrom.DEBUGGER, UserFrom.END_USER, False),
    ],
)
def test_workflow_stream_projects_direct_calls_only_for_the_authenticated_debugger(
    sqlite_session_factory: sessionmaker[Session],
    invoke_from: InvokeFrom,
    user_from: UserFrom,
    can_show: bool,
) -> None:
    tenant_id, app_id, user_id, root_run_id, parent_run_id, parent_agent_id, target_id = [
        str(uuid4()) for _ in range(7)
    ]
    node_execution_id = str(uuid4())
    scope = ParentScope(
        tenant_id=tenant_id,
        app_id=app_id,
        root_run_id=root_run_id,
        parent_run_id=parent_run_id,
        parent_agent_id=parent_agent_id,
        principal_kind=PrincipalKind.ACCOUNT if user_from == UserFrom.ACCOUNT else PrincipalKind.END_USER,
        principal_id=user_id,
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=root_run_id,
        parent_node_execution_id=node_execution_id,
    )
    service = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), _WorkflowStreamCallPolicy())
    service.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=5)))
    launch = AgentCallLaunch(
        scope=scope,
        calls=service,
        layer=RunLayerSpec(name="agent_call", config={}),
        names={target_id: "Child"},
        logs=AgentCallLogs(SQLAlchemyAgentCallLogs(sqlite_session_factory)),
    )
    client = _WorkflowCallStreamingClient(service, scope, Target(TargetKind.DIFY, target_id))
    node = _node(
        tenant_id=tenant_id,
        app_id=app_id,
        user_id=user_id,
        user_from=user_from,
        invoke_from=invoke_from,
        execution_id=node_execution_id,
        runtime_request_builder=_WorkflowFileRunRequestBuilder(launch),
        agent_backend_client=client,
    )

    payloads = list(node._run())

    completed = payloads[-1]
    assert isinstance(completed, StreamCompletedEvent)
    assert completed.node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert completed.node_run_result.outputs == {"text": "workflow reply"}
    assert client.call_id is not None
    wire_logs: list[NodeRunAgentLogEvent] = []
    for payload in payloads:
        if isinstance(payload, AgentLogEvent):
            dispatched = node._dispatch(payload)
            assert isinstance(dispatched, NodeRunAgentLogEvent)
            wire_logs.append(dispatched)
    handoffs = [event for event in wire_logs if event.metadata.get("type") == "agent_call"]
    tools = [event for event in wire_logs if event.metadata.get("kind") == "tool"]
    assert [event.data["tool_call_id"] for event in tools] == ["ordinary-tool", "ordinary-tool"]
    assert [event.status for event in tools] == ["running", "succeeded"]
    assert all("duplicate transport" not in json.dumps(event.data) for event in wire_logs)
    if not can_show:
        assert handoffs == []
        assert wire_logs == tools
        return

    assert [event.status for event in handoffs] == ["queued", "running", "succeeded"]
    assert all(event.message_id == client.call_id for event in handoffs)
    assert all(event.node_execution_id == node.execution_id for event in handoffs)
    assert all(event.data["target_id"] == target_id for event in handoffs)
    assert handoffs[0].data["input"] == {"task": "approved handoff"}
    assert handoffs[0].data["reply_state"] == "pending"
    running = CallLogDetail.model_validate(handoffs[1].data)
    assert [item.payload for item in running.messages] == [{"message": "actual child progress"}]
    assert handoffs[-1].data["output"] == {"response": "child reply"}
    assert handoffs[-1].data["reply_state"] == "received"


def test_agent_node_retains_tool_calls_from_failed_and_successful_output_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retry may reuse tool call IDs, but both backend runs must remain visible and timed separately."""
    monkeypatch.setattr(tool_activity, "monotonic", iter([1.0, 3.0, 100.0, 100.75]).__next__)

    class RetryingBackendClient(ToolActivityBackendClient):
        @override
        def _events(self, run_id: str) -> tuple[RunEvent, ...]:
            self._output = {"score": "invalid" if run_id == "fake-run-1" else 42}
            self.run_id = "fake-run-2"
            return super()._events(run_id)

    node = _node(
        declared_outputs=[
            {"name": "score", "type": "number", "failure_strategy": {"retry": {"enabled": True, "max_retries": 1}}}
        ],
        agent_backend_client=RetryingBackendClient(),
    )
    completed = list(node._run())[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    actions = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert [(a["message_id"], a["metadata"]["attempt"], a["metadata"]["elapsed_time"]) for a in actions] == [
        ("fake-run-1:call-1", 0, 2.0),
        ("fake-run-2:call-1", 1, 0.75),
    ]


def test_cancelled_run_retains_the_terminal_tool_status() -> None:
    """An unfinished call on cancellation must be closed in persisted history."""
    completed = list(_node(agent_backend_client=ToolCallThenCancelledBackendClient())._run())[-1]
    assert isinstance(completed, StreamCompletedEvent)
    result = completed.node_run_result
    (action,) = result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert action["status"] == "cancelled"
    assert action["error"] == "user_stop"


class IconRuntimeRequestBuilder(WorkflowAgentRuntimeRequestBuilder):
    @override
    def build(self, context: WorkflowAgentRuntimeBuildContext) -> WorkflowAgentRuntimeRequest:
        return replace(super().build(context), tool_icons={"shell_run": {"background": "#FFEAD5", "content": "🐚"}})


@pytest.mark.parametrize("structured", [False, True], ids=["streaming", "buffered"])
def test_agent_node_carries_prepared_tool_icons_into_live_events_and_history(structured: bool) -> None:
    events = list(
        _node(
            declared_outputs=[{"name": "summary", "type": DeclaredOutputType.STRING}] if structured else None,
            agent_backend_client=ToolActivityBackendClient(
                output={"text": "hello agent", "summary": "Short summary"} if structured else "hello agent"
            ),
            runtime_request_builder=IconRuntimeRequestBuilder(),
        )._run()
    )

    icon = {"background": "#FFEAD5", "content": "🐚"}
    agent_logs = [event for event in events if isinstance(event, AgentLogEvent)]
    assert [log.metadata["icon"] for log in agent_logs] == ([] if structured else [icon, icon])
    completed = events[-1]
    assert isinstance(completed, StreamCompletedEvent)
    (action,) = completed.node_run_result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert action["metadata"]["icon"] == icon


def test_buffered_run_history_marks_details_cut_by_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Structured runs emit no live activity, yet their saved calls still mark budget cuts without partial JSON."""

    def run_buffered() -> StreamCompletedEvent:
        monkeypatch.setattr(tool_activity, "monotonic", itertools.count(0.0, 0.5).__next__)
        events = list(
            _node(
                declared_outputs=[{"name": "summary", "type": DeclaredOutputType.STRING}],
                agent_backend_client=ToolActivityBackendClient(
                    output={"text": "hello agent", "summary": "Short"}, early_start=True
                ),
            )._run()
        )
        assert not any(isinstance(event, AgentLogEvent) for event in events)
        completed = events[-1]
        assert isinstance(completed, StreamCompletedEvent)
        return completed

    (full,) = run_buffered().node_run_result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]["action_logs"]
    assert "tool_input_truncated" not in full["data"]
    assert "tool_output_truncated" not in full["data"]
    limit = len(json.dumps([full])) - 1
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", limit)

    agent_log = run_buffered().node_run_result.metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG]
    (cut,) = agent_log["action_logs"]

    assert agent_log["action_logs_truncated"] is True
    assert len(json.dumps([cut])) <= limit
    for key in ("tool_input", "tool_output"):
        assert cut["data"][key] in ("", full["data"][key])
        assert cut["data"].get(f"{key}_truncated", False) is (cut["data"][key] == "")
    # The arguments are larger than their marker; the short output is kept whole.
    assert (cut["data"]["tool_input"], cut["data"]["tool_input_truncated"]) == ("", True)
    assert cut["data"]["tool_output"] == "a.txt"
