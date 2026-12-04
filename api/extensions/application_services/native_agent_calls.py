"""Compose the actual Native Agent runtime for durable Call work."""

from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunchGateway
from clients.agent_backend.client import DifyAgentBackendRunClient
from clients.agent_backend.factory import allocate_execution_binding, create_agent_backend_client
from clients.agent_backend.native_events import NativeAgentBackendEvents
from configs import dify_config
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent_calls.native_execution import NativeAgentCallWorker
from services.agent_calls.runtime_policy import RuntimeAgentCallPolicy
from services.agent_calls.service import AgentCallService


def build_native_agent_calls(
    *,
    database_client: sessionmaker[Session],
    calls: AgentCallService,
    registrations: AgentCallRuntimeRegistration,
    launches: AgentCallLaunchGateway,
    policy: RuntimeAgentCallPolicy,
    backend_url: str,
) -> NativeAgentCallWorker:
    """Use the same configured backend as Agent App and Workflow runtime requests."""
    from adapters.agent_call_native import NativeAgentCallAdapter

    sdk = create_agent_backend_client(
        base_url=backend_url,
        api_token=dify_config.AGENT_BACKEND_API_TOKEN,
        stream_timeout=dify_config.AGENT_BACKEND_STREAM_READ_TIMEOUT_SECONDS,
    )
    runtime = NativeAgentCallAdapter(
        session_factory=database_client,
        client=DifyAgentBackendRunClient(sdk),
        allocate=allocate_execution_binding,
        launches=launches,
        policy=policy,
        calls=calls,
    )
    return NativeAgentCallWorker(calls=calls, work=registrations, runtime=runtime, events=NativeAgentBackendEvents(sdk))
