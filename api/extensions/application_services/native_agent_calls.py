"""Compose the actual Native Agent runtime for durable Call work."""

from dataclasses import dataclass
from datetime import timedelta
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunchGateway
from adapters.agent_call_native_observability import PrepareNativeTrace, RecordNativeUsage
from clients.agent_backend.client import DifyAgentBackendRunClient
from clients.agent_backend.factory import allocate_execution_binding, create_agent_backend_client
from clients.agent_backend.native_events import NativeAgentBackendEvents
from configs import dify_config
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from repositories.agent_calls.scheduling import SqlAlchemyNativeCallScheduling
from services.agent_calls.contracts import DispatchInput, TargetKind
from services.agent_calls.native_execution import NativeAgentCallWorker, NativeChildRuntime, NativeTerminal
from services.agent_calls.runtime_policy import RuntimeAgentCallPolicy
from services.agent_calls.service import AgentCallService


@dataclass(frozen=True)
class _ChildRuntimes:
    """Choose the runtime jointly for submission and checkpointing of the same permitted target."""

    existing: NativeChildRuntime
    temporary: NativeChildRuntime

    def start(self, attempt: DispatchInput) -> str:
        runtime = self.temporary if attempt.permit.target.kind == TargetKind.TEMPORARY else self.existing
        return runtime.start(attempt)

    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None:
        runtime = self.temporary if attempt.permit.target.kind == TargetKind.TEMPORARY else self.existing
        runtime.record_terminal(attempt, event)


def build_native_agent_calls(
    *,
    database_client: sessionmaker[Session],
    calls: AgentCallService,
    registrations: AgentCallRuntimeRegistration,
    launches: AgentCallLaunchGateway,
    policy: RuntimeAgentCallPolicy,
    backend_url: str,
    prepare_native_trace: PrepareNativeTrace | None = None,
    record_native_usage: RecordNativeUsage | None = None,
) -> NativeAgentCallWorker:
    """Use the same configured backend as Agent App and Workflow runtime requests."""
    from adapters.agent_call_native import NativeAgentCallAdapter
    from adapters.agent_call_temporary import TemporaryAgentCallAdapter
    from adapters.agent_call_temporary_runtime import prepare_temporary_run

    sdk = create_agent_backend_client(
        base_url=backend_url,
        api_token=dify_config.AGENT_BACKEND_API_TOKEN,
        stream_timeout=dify_config.AGENT_BACKEND_STREAM_READ_TIMEOUT_SECONDS,
    )
    client = DifyAgentBackendRunClient(sdk)
    existing = NativeAgentCallAdapter(
        session_factory=database_client,
        client=client,
        allocate=allocate_execution_binding,
        destroy=sdk.destroy_execution_binding_sync,
        launches=launches,
        policy=policy,
        calls=calls,
        prepare_native_trace=prepare_native_trace,
        record_native_usage=record_native_usage,
    )
    temporary = TemporaryAgentCallAdapter(
        session_factory=database_client,
        client=client,
        allocate=allocate_execution_binding,
        destroy=sdk.destroy_execution_binding_sync,
        prepare=partial(prepare_temporary_run, secret=dify_config.SECRET_KEY.encode()),
        policy=policy,
        calls=calls,
        prepare_native_trace=prepare_native_trace,
        record_native_usage=record_native_usage,
    )
    events = NativeAgentBackendEvents(sdk)
    scheduling = SqlAlchemyNativeCallScheduling(
        database_client,
        submission_lease=timedelta(seconds=dify_config.AGENT_CALL_DISPATCH_LEASE_SECONDS),
        retry_interval=timedelta(seconds=dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS),
    )
    return NativeAgentCallWorker(
        calls=calls,
        work=registrations,
        runtime=_ChildRuntimes(existing, temporary),
        events=events,
        scheduling=scheduling,
        find_execution=events.find_execution,
    )
