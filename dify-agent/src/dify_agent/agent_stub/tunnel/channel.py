"""Unified Agent Stub channel negotiation context manager."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
import logging
from typing import TYPE_CHECKING, NoReturn, Protocol, runtime_checkable

from dify_agent.agent_stub.tunnel.types import (
    ASGIApp,
    AgentStubChannelMode,
    AgentStubTunnelError,
    AgentStubTunnelTarget,
    AgentStubTunnelUnavailableError,
    extract_http_status_code,
)

if TYPE_CHECKING:
    from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubPrincipal
    from dify_agent.agent_stub.tunnel.server import AgentStubTunnelClient
    from dify_agent.runtime_backend.protocols import RuntimeLease

logger = logging.getLogger(__name__)

TUNNEL_CAPABILITY_V1 = "tunnel_v1"


@runtime_checkable
class _HasAgentStubTunnelTarget(Protocol):
    @property
    def agent_stub_tunnel_target(self) -> AgentStubTunnelTarget | None: ...


@asynccontextmanager
async def open_agent_stub_channel(
    *,
    channel_mode: AgentStubChannelMode,
    lease: RuntimeLease,
    embedded_asgi_app: ASGIApp | None,
    principal_resolver: Callable[[], AgentStubPrincipal],
    direct_available: bool,
) -> AsyncIterator[str | None]:
    """Negotiate an Agent Stub control-plane channel for one lease scope.

    Yields a non-empty ``tunnel_id`` when the reverse tunnel is active, or
    ``None`` when the caller should fall back to direct HTTP + JWE injection.
    Tunnel teardown is strictly owned by this context manager's ``finally``
    block so callers never manage tunnel lifetimes manually.

    ``principal_resolver`` is invoked dynamically on every inbound HTTP/2
    stream so callers can reflect run-scoped state (such as a rotating
    KnowledgeFS ``session_id``). Returning an empty ``token_id=""`` is
    supported: ``AgentStubTunnelClient`` automatically populates
    ``token_id=f"tunnel:{tunnel_id}"`` before injecting the trusted principal
    into the embedded ASGI scope.
    """
    if channel_mode == "direct":
        yield None
        return

    tunnel, failure_reason, failure_status, failure_exc = await _try_open_tunnel(
        lease=lease,
        embedded_asgi_app=embedded_asgi_app,
        principal_resolver=principal_resolver,
    )
    if tunnel is not None:
        try:
            yield tunnel.tunnel_id
        finally:
            await tunnel.aclose()
        return

    if channel_mode == "tunnel":
        _raise_tunnel_unavailable(
            message=failure_reason,
            status_code=failure_status,
            cause=failure_exc,
        )

    # channel_mode == "auto"
    logger.warning(
        "Agent Stub reverse tunnel unavailable (reason=%s status=%s direct_fallback=%s)",
        failure_reason,
        failure_status,
        direct_available,
    )
    if direct_available:
        yield None
        return

    prefix = (
        "Agent Stub reverse tunnel failed and direct mode is not configured"
        if failure_exc is not None
        else "Agent Stub reverse tunnel unavailable and direct mode is not configured"
    )
    _raise_tunnel_unavailable(
        message=f"{prefix}: {failure_reason}",
        status_code=failure_status,
        cause=failure_exc,
    )


def _raise_tunnel_unavailable(
    *,
    message: str,
    status_code: int | None,
    cause: Exception | None,
) -> NoReturn:
    if isinstance(cause, AgentStubTunnelError):
        raise cause
    if cause is not None:
        raise AgentStubTunnelUnavailableError(message, status_code=status_code) from cause
    raise AgentStubTunnelUnavailableError(message, status_code=status_code)


async def _try_open_tunnel(
    *,
    lease: RuntimeLease,
    embedded_asgi_app: ASGIApp | None,
    principal_resolver: Callable[[], AgentStubPrincipal],
) -> tuple[AgentStubTunnelClient | None, str, int | None, Exception | None]:
    if embedded_asgi_app is None:
        return None, "embedded Agent Stub ASGI app is not configured", None, None

    target = lease.agent_stub_tunnel_target if isinstance(lease, _HasAgentStubTunnelTarget) else None
    if target is None:
        return None, "runtime lease does not expose a tunnel target", None, None

    try:
        health = await target.client.health()
    except Exception as exc:
        status_code = extract_http_status_code(exc)
        return None, f"shellctl health probe failed: {type(exc).__name__}", status_code, exc

    if TUNNEL_CAPABILITY_V1 not in health.capabilities:
        return None, f"shellctl does not advertise {TUNNEL_CAPABILITY_V1}", None, None

    from dify_agent.agent_stub.tunnel.server import AgentStubTunnelClient

    tunnel = AgentStubTunnelClient(
        target=target,
        asgi_app=embedded_asgi_app,
        principal_resolver=principal_resolver,
    )
    try:
        _ = await tunnel.start()
    except Exception as exc:
        status_code = extract_http_status_code(exc)
        return None, f"tunnel handshake failed: {type(exc).__name__}", status_code, exc

    return tunnel, "", None, None


__all__ = ["TUNNEL_CAPABILITY_V1", "open_agent_stub_channel"]
