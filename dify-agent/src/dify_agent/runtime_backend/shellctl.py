"""Shared shellctl RuntimeLease used by every runtime backend."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import logging
import ssl
from typing import Protocol

from dify_agent.adapters.shell.protocols import CompleteShellCommandResult, ShellCommandProtocol
from dify_agent.adapters.shell.shellctl import (
    ShellctlClientFactory,
    ShellctlClientProtocol,
    ShellctlCommands,
    create_default_shellctl_client_factory,
)
from dify_agent.agent_stub.tunnel.types import (
    AgentStubTunnelTarget,
    TunnelDialConfig,
    derive_tunnel_ws_base_url,
)
from dify_agent.runtime_backend.errors import PortEntrypointUnsupportedError
from dify_agent.runtime_backend.protocols import PortEntrypoint, RuntimeLayout

_CONTROL_COMMAND_OUTPUT_LIMIT = 256 * 1024
logger = logging.getLogger(__name__)


class AsyncCloseable(Protocol):
    async def aclose(self) -> None: ...


@dataclass(slots=True)
class ShellctlRuntimeLease:
    """One invocation-local shellctl connection and its canonical layout."""

    handle: str
    layout: RuntimeLayout
    client: ShellctlClientProtocol
    commands: ShellCommandProtocol
    owned_transport: AsyncCloseable | None = None
    tunnel_dial_config: TunnelDialConfig | None = None
    port_entrypoint_factory: Callable[[int], PortEntrypoint] | None = None
    _closed: bool = field(default=False, init=False)

    @property
    def agent_stub_tunnel_target(self) -> AgentStubTunnelTarget | None:
        if self.tunnel_dial_config is None:
            return None
        return AgentStubTunnelTarget(client=self.client, dial_config=self.tunnel_dial_config)

    def port_entrypoint(self, port: int) -> PortEntrypoint:
        if self.port_entrypoint_factory is None:
            raise PortEntrypointUnsupportedError("This RuntimeLease cannot expose sandbox ports.")
        return self.port_entrypoint_factory(port)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        client_error: BaseException | None = None
        try:
            await self.client.close()
        except BaseException as exc:
            client_error = exc
        try:
            if self.owned_transport is not None:
                await self.owned_transport.aclose()
        except BaseException as exc:
            if client_error is None:
                raise
            logger.warning("Failed to close owned shellctl transport after client close failed: %s", exc)
        if client_error is not None:
            raise client_error


def build_tunnel_dial_config(
    *,
    entrypoint: str,
    token: str,
    tunnel_base_url: str | None = None,
    tunnel_headers: Mapping[str, str] | None = None,
    tunnel_ssl_context: ssl.SSLContext | None = None,
    tunnel_use_env_proxy: bool = True,
) -> TunnelDialConfig:
    """Derive a default WebSocket tunnel dial configuration from a shellctl endpoint."""
    ws_base_url = derive_tunnel_ws_base_url(tunnel_base_url or entrypoint)
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if tunnel_headers:
        headers.update(tunnel_headers)
    return TunnelDialConfig(
        ws_base_url=ws_base_url,
        headers=headers,
        ssl_context=tunnel_ssl_context,
        use_env_proxy=tunnel_use_env_proxy,
    )


def create_shellctl_lease(
    *,
    handle: str,
    layout: RuntimeLayout,
    entrypoint: str,
    token: str,
    client_factory: ShellctlClientFactory | None = None,
    owned_transport: AsyncCloseable | None = None,
    tunnel_base_url: str | None = None,
    tunnel_headers: Mapping[str, str] | None = None,
    tunnel_ssl_context: ssl.SSLContext | None = None,
    tunnel_use_env_proxy: bool = True,
    port_entrypoint_factory: Callable[[int], PortEntrypoint] | None = None,
) -> ShellctlRuntimeLease:
    """Create adapters around one new shellctl client without owning control-plane lifecycle."""
    factory = client_factory or create_default_shellctl_client_factory(entrypoint=entrypoint, token=token)
    client = factory()
    tunnel_dial_config = build_tunnel_dial_config(
        entrypoint=entrypoint,
        token=token,
        tunnel_base_url=tunnel_base_url,
        tunnel_headers=tunnel_headers,
        tunnel_ssl_context=tunnel_ssl_context,
        tunnel_use_env_proxy=tunnel_use_env_proxy,
    )
    return ShellctlRuntimeLease(
        handle=handle,
        layout=layout,
        client=client,
        commands=ShellctlCommands(
            client=client,
            home_dir=layout.home_dir,
            workspace_dir=layout.workspace_dir,
        ),
        owned_transport=owned_transport,
        tunnel_dial_config=tunnel_dial_config,
        port_entrypoint_factory=port_entrypoint_factory,
    )


async def create_owned_shellctl_lease(
    *,
    handle: str,
    layout: RuntimeLayout,
    entrypoint: str,
    token: str,
    client_factory: ShellctlClientFactory,
    owned_transport: AsyncCloseable,
    tunnel_base_url: str | None = None,
    tunnel_headers: Mapping[str, str] | None = None,
    tunnel_ssl_context: ssl.SSLContext | None = None,
    tunnel_use_env_proxy: bool = True,
    port_entrypoint_factory: Callable[[int], PortEntrypoint] | None = None,
) -> ShellctlRuntimeLease:
    """Create a lease that owns an injected transport, closing it if construction fails."""
    try:
        return create_shellctl_lease(
            handle=handle,
            layout=layout,
            entrypoint=entrypoint,
            token=token,
            client_factory=client_factory,
            owned_transport=owned_transport,
            tunnel_base_url=tunnel_base_url,
            tunnel_headers=tunnel_headers,
            tunnel_ssl_context=tunnel_ssl_context,
            tunnel_use_env_proxy=tunnel_use_env_proxy,
            port_entrypoint_factory=port_entrypoint_factory,
        )
    except BaseException:
        try:
            await owned_transport.aclose()
        except BaseException as cleanup_exc:
            logger.warning("Failed to close owned shellctl transport after lease construction failed: %s", cleanup_exc)
        raise


async def run_shellctl_control_command(
    commands: ShellCommandProtocol,
    script: str,
    *,
    timeout: float = 30.0,
) -> CompleteShellCommandResult:
    """Run a bounded POSIX sh snippet and delete its transient job.

    ``script`` must not start with a shebang: the prepended ``exec 2>&1``
    makes the runner select sh. This in-shell redirection preserves stderr
    diagnostics in the stdout-only result before transient job cleanup.
    Ordinary stdio callers retain separate stdout and stderr streams.
    """
    result = await commands.run("exec 2>&1\n" + script, cwd=None, env=None, timeout=timeout, mode="stdio")
    job_id = result.job_id
    output_parts = [result.output]
    try:
        while result.truncated or not result.done:
            result = await commands.wait(result.job_id, offset=result.offset, timeout=timeout)
            output_parts.append(result.output)
            if sum(len(part.encode("utf-8")) for part in output_parts) > _CONTROL_COMMAND_OUTPUT_LIMIT:
                raise RuntimeError("shellctl control command exceeded its output limit")
        return CompleteShellCommandResult(
            job_id=result.job_id,
            status=result.status,
            done=result.done,
            exit_code=result.exit_code,
            output="".join(output_parts),
            output_complete=True,
            incomplete_reason=None,
            offset=result.offset,
            output_path=result.output_path,
        )
    finally:
        try:
            await commands.delete(job_id, force=True)
        except Exception as exc:
            logger.warning("Failed to delete transient shellctl control job %s: %s", job_id, exc)


__all__ = [
    "AsyncCloseable",
    "ShellctlRuntimeLease",
    "build_tunnel_dial_config",
    "create_owned_shellctl_lease",
    "create_shellctl_lease",
    "run_shellctl_control_command",
]
