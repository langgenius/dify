"""Tests for runtime-backend TunnelDialConfig derivation and tunnel target forwarding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

import httpx2 as httpx
import pytest
from shellctl.shared import HealthResponse

from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol
from dify_agent.runtime_backend.e2b import E2BControlPlane, E2BExecutionBindingBackend
from dify_agent.runtime_backend.enterprise import EnterpriseExecutionBindingBackend, EnterpriseRuntimeLease
from dify_agent.runtime_backend.protocols import RuntimeLayout
from dify_agent.runtime_backend.shellctl import create_owned_shellctl_lease, create_shellctl_lease


@dataclass(slots=True)
class _FakeShellctlClient:
    async def health(self) -> HealthResponse:
        return HealthResponse(status="ok", capabilities=["tunnel_v1"])

    async def close(self) -> None:
        return None


def test_create_shellctl_lease_derives_ws_url_and_merges_headers() -> None:
    layout = RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace")
    client = cast(ShellctlClientProtocol, cast(object, _FakeShellctlClient()))

    lease = create_shellctl_lease(
        handle="local-1",
        entrypoint="https://sandbox.example.com/proxy/",
        token="shell-secret",
        layout=layout,
        client_factory=lambda: client,
        tunnel_headers={"X-Sandbox-Id": "sb-1", "X-Inner-Api-Key": "gw-key"},
        tunnel_use_env_proxy=False,
    )

    target = lease.agent_stub_tunnel_target
    assert target is not None
    assert target.client is client
    assert target.dial_config.ws_base_url == "wss://sandbox.example.com/proxy"
    assert target.dial_config.headers == {
        "Authorization": "Bearer shell-secret",
        "X-Sandbox-Id": "sb-1",
        "X-Inner-Api-Key": "gw-key",
    }
    assert target.dial_config.ssl_context is None
    assert target.dial_config.use_env_proxy is False

    # Empty token omits Authorization header.
    no_auth_lease = create_shellctl_lease(
        handle="local-2",
        entrypoint="http://127.0.0.1:5004",
        token=None,
        layout=layout,
        client_factory=lambda: client,
    )
    assert no_auth_lease.agent_stub_tunnel_target is not None
    assert no_auth_lease.agent_stub_tunnel_target.dial_config.ws_base_url == "ws://127.0.0.1:5004"
    assert no_auth_lease.agent_stub_tunnel_target.dial_config.headers == {}
    assert no_auth_lease.agent_stub_tunnel_target.dial_config.use_env_proxy is True


@pytest.mark.anyio
async def test_create_owned_shellctl_lease_preserves_tunnel_override_and_closes_transport() -> None:
    http_client = httpx.AsyncClient(base_url="http://127.0.0.1:18080", trust_env=False)
    fake_client = cast(ShellctlClientProtocol, cast(object, _FakeShellctlClient()))
    owned_lease = await create_owned_shellctl_lease(
        handle="os-sb-2",
        entrypoint="http://os-sb-2.openshell.localhost:18080/",
        token="os-token",
        layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
        client_factory=lambda: fake_client,
        owned_transport=http_client,
        tunnel_base_url="http://127.0.0.1:18080/",
        tunnel_headers={"Host": "os-sb-2.openshell.localhost:18080"},
        tunnel_use_env_proxy=False,
    )
    try:
        assert owned_lease.agent_stub_tunnel_target is not None
        assert owned_lease.agent_stub_tunnel_target.dial_config.ws_base_url == "ws://127.0.0.1:18080"
        assert owned_lease.agent_stub_tunnel_target.dial_config.headers == {
            "Authorization": "Bearer os-token",
            "Host": "os-sb-2.openshell.localhost:18080",
        }
        assert owned_lease.agent_stub_tunnel_target.dial_config.use_env_proxy is False
    finally:
        await owned_lease.close()
    assert http_client.is_closed


@pytest.mark.anyio
async def test_e2b_backend_builds_tunnel_target_with_traffic_token() -> None:
    @dataclass(slots=True)
    class _FakeSandbox:
        sandbox_id: str = "e2b-sb-1"
        traffic_access_token: str | None = "e2b-traffic-secret"

        def get_host(self, port: int) -> str:
            return f"{port}-e2b-sb-1.e2b.app"

    backend = E2BExecutionBindingBackend(
        control_plane=cast(E2BControlPlane, object()),
        template="dify-agent-test",
        active_timeout_seconds=60,
        shellctl_port=5004,
    )
    lease = await backend._lease(cast(object, _FakeSandbox()))  # pyright: ignore[reportArgumentType]
    try:
        target = lease.agent_stub_tunnel_target
        assert target is not None
        assert target.dial_config.ws_base_url == "wss://5004-e2b-sb-1.e2b.app"
        assert target.dial_config.headers == {"e2b-traffic-access-token": "e2b-traffic-secret"}
        assert target.dial_config.use_env_proxy is True
    finally:
        await lease.data_plane.close()


@pytest.mark.anyio
async def test_enterprise_backend_builds_tunnel_target_with_proxy_prefix_and_headers() -> None:
    backend = EnterpriseExecutionBindingBackend(
        gateway_endpoint="https://gw.enterprise.example/base/",
        auth_token="inner-gw-secret",
    )
    data_plane = await backend._create_data_plane("ent-sb-1")
    lease = EnterpriseRuntimeLease(data_plane=data_plane)
    try:
        target = lease.agent_stub_tunnel_target
        assert target is not None
        assert target.dial_config.ws_base_url == "wss://gw.enterprise.example/base/proxy"
        assert target.dial_config.headers == {
            "Authorization": "Bearer inner-gw-secret",
            "X-Sandbox-Id": "ent-sb-1",
            "X-Inner-Api-Key": "inner-gw-secret",
        }
        assert target.dial_config.use_env_proxy is True
    finally:
        await data_plane.close()
