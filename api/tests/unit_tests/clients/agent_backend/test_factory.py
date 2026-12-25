from collections.abc import Callable
from types import ModuleType

import pytest
from dify_agent.client import Client

from clients.agent_backend import factory as agent_backend_factory
from configs import dify_config
from core.agent.workspace import AgentWorkspaceError
from services.agent import sandbox_file_gateway
from tests.helpers.unit.config_override import apply_config_overrides, config_overrides_context


@pytest.mark.parametrize(
    ("factory", "module", "extra_kwargs"),
    [
        (
            agent_backend_factory.create_home_snapshot_client,
            agent_backend_factory,
            {"timeout": dify_config.AGENT_BACKEND_HOME_SNAPSHOT_TIMEOUT_SECONDS},
        ),
        (
            agent_backend_factory.create_workspace_client,
            agent_backend_factory,
            {"timeout": dify_config.AGENT_BACKEND_HOME_SNAPSHOT_TIMEOUT_SECONDS},
        ),
        (
            sandbox_file_gateway.create_sandbox_client,
            sandbox_file_gateway,
            {"binding_file_download_timeout": 123.5},
        ),
    ],
)
def test_default_agent_backend_clients_forward_authentication(
    monkeypatch: pytest.MonkeyPatch,
    factory: Callable[[], Client],
    module: ModuleType,
    extra_kwargs: dict[str, float],
) -> None:
    apply_config_overrides(
        monkeypatch,
        AGENT_BACKEND_BASE_URL="http://agent-backend",
        AGENT_BACKEND_API_TOKEN="secret-token",
        AGENT_BACKEND_BINDING_FILE_DOWNLOAD_TIMEOUT_SECONDS=123.5,
    )
    client_calls: list[dict[str, object]] = []

    def record_client_call(**kwargs: object) -> None:
        client_calls.append(kwargs)

    monkeypatch.setattr(module, "create_agent_backend_client", record_client_call)

    factory()

    assert client_calls == [
        {
            "base_url": "http://agent-backend",
            "api_token": "secret-token",
            **extra_kwargs,
        }
    ]


@pytest.mark.parametrize(
    ("factory", "error", "message"),
    [
        (
            agent_backend_factory.create_home_snapshot_client,
            agent_backend_factory.AgentHomeSnapshotUnavailableError,
            "Dify Agent backend is required for Home Snapshot operations",
        ),
        (
            agent_backend_factory.create_workspace_client,
            AgentWorkspaceError,
            "Dify Agent backend is required for Workspace operations",
        ),
    ],
)
def test_resource_clients_report_missing_agent_backend(
    factory: Callable[[], Client], error: type[RuntimeError], message: str
) -> None:
    """Preserve the configured backends' operation-specific errors without creating a client."""
    with config_overrides_context(AGENT_BACKEND_BASE_URL=""), pytest.raises(error, match=message):
        factory()


def test_missing_base_url_raises_helpful_error() -> None:
    """When AGENT_BACKEND_BASE_URL is not set, the error should mention the
    environment variable and suggest alternatives (issue #39161)."""
    with pytest.raises(ValueError, match="AGENT_BACKEND_BASE_URL") as exc_info:
        create_agent_backend_run_client(base_url=None)

    message = str(exc_info.value)
    # The error must mention the env var name so users know what to set.
    assert "AGENT_BACKEND_BASE_URL" in message
    # The error should hint at the classic Agent app as an alternative.
    assert "agent-chat" in message


def test_use_fake_does_not_require_base_url() -> None:
    """The fake client path should not raise even when base_url is None."""
    client = create_agent_backend_run_client(use_fake=True, base_url=None)
    assert client is not None
