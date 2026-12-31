"""Operation-scoped RuntimeLease acquisition and release."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import logging
from typing import TYPE_CHECKING

from dify_agent.runtime_backend.protocols import ExecutionBindingBackend, RuntimeLease

if TYPE_CHECKING:
    from dify_agent.adapters.shell.protocols import ShellCommandProtocol
    from dify_agent.agent_stub.tunnel.types import AgentStubTunnelTarget
    from dify_agent.runtime_backend.protocols import RuntimeLayout
    from dify_agent.runtime_backend.shellctl import ShellctlRuntimeLease

logger = logging.getLogger(__name__)


class _RuntimeLeaseDataPlaneMixin:
    """Forward the RuntimeLease surface to an owned shellctl data-plane lease."""

    data_plane: ShellctlRuntimeLease

    @property
    def handle(self) -> str:
        return self.data_plane.handle

    @property
    def layout(self) -> RuntimeLayout:
        return self.data_plane.layout

    @property
    def commands(self) -> ShellCommandProtocol:
        return self.data_plane.commands

    @property
    def agent_stub_tunnel_target(self) -> AgentStubTunnelTarget | None:
        return self.data_plane.agent_stub_tunnel_target


@asynccontextmanager
async def open_runtime_lease(
    backend: ExecutionBindingBackend,
    binding_ref: str,
) -> AsyncGenerator[RuntimeLease, None]:
    """Acquire one Binding and deterministically release its lease."""

    lease = await backend.acquire(binding_ref)
    primary_error: BaseException | None = None
    try:
        yield lease
    except BaseException as exc:
        primary_error = exc
        raise
    finally:
        try:
            await backend.release(lease)
        except BaseException:
            if primary_error is None:
                raise
            logger.warning("failed to release RuntimeLease after operation failed", exc_info=True)


__all__ = ["open_runtime_lease"]
