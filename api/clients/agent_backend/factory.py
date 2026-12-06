"""Construct configured Agent backend clients and scope allocation calls."""

from __future__ import annotations

from dify_agent.client import Client
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse

from clients.agent_backend.client import AgentBackendRunClient, DifyAgentBackendRunClient
from clients.agent_backend.fake_client import FakeAgentBackendRunClient, FakeAgentBackendScenario
from configs import dify_config
from core.agent.workspace import AgentWorkspaceError


class AgentHomeSnapshotUnavailableError(RuntimeError):
    """The Agent backend is unavailable for Home Snapshot operations."""


def create_agent_backend_client(
    *,
    base_url: str,
    api_token: str | None = None,
    stream_timeout: float = 30,
    timeout: float = 30.0,
    binding_file_download_timeout: float = 240,
) -> Client:
    api_token = api_token.strip() if api_token else None
    headers = {"Authorization": f"Bearer {api_token}"} if api_token else None
    return Client(
        base_url=base_url,
        stream_timeout=stream_timeout,
        timeout=timeout,
        binding_file_download_timeout=binding_file_download_timeout,
        headers=headers,
    )


def create_home_snapshot_client() -> Client:
    """Use the configured Agent backend and its dedicated Home Snapshot timeout."""
    base_url = dify_config.AGENT_BACKEND_BASE_URL
    if not base_url:
        raise AgentHomeSnapshotUnavailableError("Dify Agent backend is required for Home Snapshot operations")
    return create_agent_backend_client(
        base_url=base_url,
        api_token=dify_config.AGENT_BACKEND_API_TOKEN,
        timeout=dify_config.AGENT_BACKEND_HOME_SNAPSHOT_TIMEOUT_SECONDS,
    )


def create_workspace_client() -> Client:
    """Use the configured backend and allow enough time to restore a Home Snapshot."""
    base_url = dify_config.AGENT_BACKEND_BASE_URL
    if not base_url:
        raise AgentWorkspaceError("Dify Agent backend is required for Workspace operations")
    return create_agent_backend_client(
        base_url=base_url,
        api_token=dify_config.AGENT_BACKEND_API_TOKEN,
        timeout=dify_config.AGENT_BACKEND_HOME_SNAPSHOT_TIMEOUT_SECONDS,
    )


def allocate_execution_binding(request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
    """Send one validated allocation request and close the client after the response."""
    with create_workspace_client() as client:
        return client.create_execution_binding_sync(request)


def create_agent_backend_run_client(
    *,
    base_url: str | None = None,
    api_token: str | None = None,
    use_fake: bool = False,
    fake_scenario: str | FakeAgentBackendScenario = FakeAgentBackendScenario.SUCCESS,
    stream_read_timeout_seconds: float = 30,
    stream_max_reconnects: int = 3,
) -> AgentBackendRunClient:
    """Create the API-side run client without hiding the ``dify-agent`` protocol."""
    if use_fake:
        return FakeAgentBackendRunClient(scenario=FakeAgentBackendScenario(fake_scenario))
    if base_url is None:
        raise ValueError(
            "AGENT_BACKEND_BASE_URL is not configured. The Chatflow/Workflow Agent node "
            "requires a separately deployed Agent backend service. Set the "
            "AGENT_BACKEND_BASE_URL environment variable to the service's URL, "
            "or use the classic Agent-type app (mode: agent-chat) which runs "
            "in-process and does not require this service."
        )
    return DifyAgentBackendRunClient(
        create_agent_backend_client(
            base_url=base_url,
            api_token=api_token,
            stream_timeout=stream_read_timeout_seconds,
        ),
        stream_max_reconnects=stream_max_reconnects,
    )
