"""Client-safe types and URL helpers for the Agent Stub reverse tunnel."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
import ssl
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable
from urllib.parse import quote, urlsplit, urlunsplit

if TYPE_CHECKING:
    from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol

type AgentStubChannelMode = Literal["auto", "tunnel", "direct"]
type ASGIScope = MutableMapping[str, Any]
type ASGIMessage = MutableMapping[str, Any]
type ASGIReceive = Callable[[], Awaitable[ASGIMessage]]
type ASGISend = Callable[[ASGIMessage], Awaitable[None]]
type ASGIApp = Callable[[ASGIScope, ASGIReceive, ASGISend], Awaitable[None]]


@runtime_checkable
class _HasStatusCode(Protocol):
    status_code: object


class AgentStubTunnelError(RuntimeError):
    """Base error for Agent Stub reverse tunnel setup and operation."""

    status_code: int | None

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AgentStubTunnelConnectError(AgentStubTunnelError):
    """Raised when the initial reverse tunnel WebSocket or HTTP/2 handshake fails."""


class AgentStubTunnelUnavailableError(AgentStubTunnelError):
    """Raised when the Agent Stub reverse tunnel is required or has no fallback."""


@dataclass(slots=True, frozen=True)
class TunnelDialConfig:
    """Backend-derived WebSocket dial configuration for one shellctl tunnel."""

    ws_base_url: str
    headers: dict[str, str] = field(default_factory=dict)
    ssl_context: ssl.SSLContext | None = None
    use_env_proxy: bool = True


@dataclass(slots=True, frozen=True)
class AgentStubTunnelTarget:
    """Control-plane shellctl client paired with its WebSocket dial configuration."""

    client: ShellctlClientProtocol
    dial_config: TunnelDialConfig


def derive_tunnel_ws_base_url(http_base_url: str) -> str:
    """Convert an ``http(s)://`` shellctl base URL into ``ws(s)://`` preserving path prefix."""
    stripped = http_base_url.strip()
    parsed = urlsplit(stripped)
    if parsed.scheme == "http":
        ws_scheme = "ws"
    elif parsed.scheme == "https":
        ws_scheme = "wss"
    elif parsed.scheme in {"ws", "wss"}:
        ws_scheme = parsed.scheme
    else:
        raise ValueError(f"Unsupported tunnel base URL scheme: {parsed.scheme!r}")
    if not parsed.netloc:
        raise ValueError("Tunnel base URL must include a host")
    normalized_path = parsed.path.rstrip("/")
    return urlunsplit((ws_scheme, parsed.netloc, normalized_path, "", ""))


def build_tunnel_stream_url(ws_base_url: str, tunnel_id: str) -> str:
    """Build the WebSocket stream URL for one allocated tunnel id."""
    return f"{ws_base_url.rstrip('/')}/v1/tunnels/{quote(tunnel_id, safe='')}/stream"


def extract_http_status_code(exc: BaseException) -> int | None:
    """Extract an integer HTTP status code from a client or tunnel exception, if present."""
    if isinstance(exc, _HasStatusCode) and isinstance(exc.status_code, int):
        return exc.status_code
    return None


__all__ = [
    "ASGIApp",
    "ASGIMessage",
    "ASGIReceive",
    "ASGIScope",
    "ASGISend",
    "AgentStubChannelMode",
    "AgentStubTunnelConnectError",
    "AgentStubTunnelError",
    "AgentStubTunnelTarget",
    "AgentStubTunnelUnavailableError",
    "TunnelDialConfig",
    "build_tunnel_stream_url",
    "derive_tunnel_ws_base_url",
    "extract_http_status_code",
]
