"""Reversed HTTP/2-over-WebSocket server bridged directly to an in-process ASGI app."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass, field
import json
import logging
import posixpath
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions
import h2.settings
from websockets.asyncio.client import ClientConnection, connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubPrincipal
from dify_agent.agent_stub.tunnel.types import (
    ASGIApp,
    ASGIMessage,
    ASGIScope,
    AgentStubTunnelConnectError,
    AgentStubTunnelTarget,
    build_tunnel_stream_url,
    extract_http_status_code,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = logging.getLogger(__name__)

DEFAULT_MAX_CONCURRENT_STREAMS = 16
DEFAULT_MAX_HEADER_LIST_SIZE = 16 * 1024
DEFAULT_MAX_REQUEST_BODY_BYTES = 1024 * 1024
DEFAULT_WS_PING_INTERVAL_SECONDS = 20.0
DEFAULT_WS_PING_TIMEOUT_SECONDS = 10.0
DEFAULT_WS_OPEN_TIMEOUT_SECONDS = 10.0
DEFAULT_HANDSHAKE_TIMEOUT_SECONDS = 10.0
DEFAULT_RECONNECT_GRACE_SECONDS = 30.0
DEFAULT_RECONNECT_BACKOFF_SECONDS: tuple[float, ...] = (0.2, 0.5, 1.0, 2.0)
DEFAULT_CLOSE_DRAIN_SECONDS = 2.0
_MAX_WS_MESSAGE_BYTES = 2 * 1024 * 1024
_FIXED_INTERNAL_HOST = b"agent-stub.internal"
_ALLOWED_PATH_PREFIX = "/agent-stub/"

_STRIPPED_REQUEST_HEADERS = frozenset(
    {
        b"authorization",
        b"x-inner-api-key",
        b"cookie",
        b"host",
        b"forwarded",
        b"x-dify-tunnel-token",
        b"connection",
        b"keep-alive",
        b"proxy-authenticate",
        b"proxy-authorization",
        b"proxy-connection",
        b"te",
        b"trailer",
        b"transfer-encoding",
        b"upgrade",
    }
)

_STRIPPED_RESPONSE_HEADERS = frozenset(
    {
        b"connection",
        b"keep-alive",
        b"proxy-connection",
        b"transfer-encoding",
        b"upgrade",
        b"te",
    }
)


@dataclass(slots=True)
class _StreamState:
    stream_id: int
    receive_queue: asyncio.Queue[tuple[dict[str, Any], int]] = field(default_factory=asyncio.Queue)
    window_event: asyncio.Event = field(default_factory=asyncio.Event)
    request_ended: bool = False
    response_started: bool = False
    response_ended: bool = False
    disconnected: bool = False
    rejected: bool = False
    received_body_bytes: int = 0
    task: asyncio.Task[None] | None = None


class _H2Session:
    """Per-WebSocket HTTP/2 server session bound to one tunnel."""

    def __init__(
        self,
        *,
        ws: ClientConnection,
        h2_conn: h2.connection.H2Connection,
        asgi_app: ASGIApp,
        resolve_principal: Callable[[], AgentStubPrincipal],
        max_concurrent_streams: int,
        max_request_body_bytes: int,
    ) -> None:
        self.ws = ws
        self.h2_conn = h2_conn
        self._asgi_app = asgi_app
        self._resolve_principal = resolve_principal
        self._max_concurrent_streams = max_concurrent_streams
        self._max_request_body_bytes = max_request_body_bytes
        self._send_lock = asyncio.Lock()
        self._streams: dict[int, _StreamState] = {}
        self._closed = False

    async def process_events(self, events: Sequence[h2.events.Event]) -> bool:
        """Handle a batch of inbound H2 events. Returns False if connection should close."""
        for event in events:
            if isinstance(event, h2.events.RequestReceived):
                await self._handle_request_received(event)
            elif isinstance(event, h2.events.DataReceived):
                await self._handle_data_received(event)
            elif isinstance(event, h2.events.StreamEnded):
                self._handle_stream_ended(event.stream_id)
            elif isinstance(event, h2.events.StreamReset):
                await self._handle_stream_reset(event.stream_id)
            elif isinstance(event, h2.events.WindowUpdated):
                self._handle_window_updated(event.stream_id)
            elif isinstance(event, h2.events.ConnectionTerminated):
                return False
        await self._send_h2_frames()
        return True

    async def read_loop(self, initial_events: Sequence[h2.events.Event]) -> None:
        """Read binary WebSocket frames and dispatch HTTP/2 events until closed."""
        if initial_events:
            keep_open = await self.process_events(initial_events)
            if not keep_open:
                return
        while not self._closed:
            raw_message = await self.ws.recv()
            if isinstance(raw_message, str):
                raise h2.exceptions.ProtocolError("unexpected text WebSocket frame on HTTP/2 tunnel")
            async with self._send_lock:
                events = self.h2_conn.receive_data(raw_message)
            keep_open = await self.process_events(events)
            if not keep_open:
                return

    async def close(self, *, drain_timeout: float = DEFAULT_CLOSE_DRAIN_SECONDS) -> None:
        """Disconnect all in-flight ASGI streams and close the WebSocket."""
        if self._closed:
            return
        self._closed = True
        tasks: list[asyncio.Task[None]] = []
        for stream in list(self._streams.values()):
            self._drain_unacked_flow_bytes(stream)
            self._mark_stream_disconnected(stream)
            if stream.task is not None and not stream.task.done():
                tasks.append(stream.task)
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=drain_timeout)
            for task in pending:
                task.cancel()
            if pending:
                with contextlib.suppress(BaseException):
                    await asyncio.gather(*pending, return_exceptions=True)
        with contextlib.suppress(Exception):
            async with self._send_lock:
                with contextlib.suppress(h2.exceptions.H2Error):
                    self.h2_conn.close_connection()
                data = self.h2_conn.data_to_send()
                if data:
                    await self.ws.send(data)
        with contextlib.suppress(Exception):
            await self.ws.close()

    async def _handle_request_received(self, event: h2.events.RequestReceived) -> None:
        stream_id = event.stream_id
        if len(self._streams) >= self._max_concurrent_streams:
            await self._reset_stream(stream_id, h2.errors.ErrorCodes.REFUSED_STREAM)
            return

        parsed = _parse_and_validate_request_headers(event.headers)
        if parsed is None:
            await self._send_simple_json_response(stream_id, 403, {"detail": "Forbidden"})
            return

        method, raw_path, decoded_path, query_string, sanitized_headers = parsed
        declared_content_length = _parse_content_length(sanitized_headers)
        if declared_content_length is not None and declared_content_length > self._max_request_body_bytes:
            await self._send_simple_json_response(stream_id, 413, {"detail": "Request Entity Too Large"})
            return
        try:
            principal = self._resolve_principal()
        except Exception:
            logger.exception("Failed to resolve Agent Stub tunnel principal for stream %s", stream_id)
            await self._send_simple_json_response(stream_id, 500, {"detail": "Internal Server Error"})
            return

        stream = _StreamState(stream_id=stream_id)
        self._streams[stream_id] = stream
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "2",
            "method": method,
            "scheme": "http",
            "path": decoded_path,
            "raw_path": raw_path.encode("ascii"),
            "query_string": query_string.encode("ascii"),
            "root_path": "",
            "headers": sanitized_headers,
            "client": ("127.0.0.1", 0),
            "server": ("agent-stub.internal", 80),
            AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY: principal,
        }
        stream.task = asyncio.create_task(
            self._run_asgi_stream(stream, scope),
            name=f"agent-stub-tunnel-stream-{stream_id}",
        )

    async def _handle_data_received(self, event: h2.events.DataReceived) -> None:
        stream_id = event.stream_id
        flow_len = event.flow_controlled_length
        stream = self._streams.get(stream_id)
        if stream is None or stream.disconnected or stream.rejected:
            if flow_len > 0:
                await self._ack_received_data(flow_len, stream_id)
            return

        data = bytes(event.data)
        stream.received_body_bytes += len(data)
        if stream.received_body_bytes > self._max_request_body_bytes:
            stream.rejected = True
            unacked = self._drain_unacked_flow_bytes(stream) + flow_len
            self._mark_stream_disconnected(stream)
            if unacked > 0:
                await self._ack_received_data(unacked, stream_id)
            if not stream.response_started:
                await self._send_simple_json_response(stream_id, 413, {"detail": "Request Entity Too Large"})
            else:
                await self._reset_stream(stream_id, h2.errors.ErrorCodes.ENHANCE_YOUR_CALM)
            return

        stream.receive_queue.put_nowait(
            ({"type": "http.request", "body": data, "more_body": True}, flow_len)
        )

    def _handle_stream_ended(self, stream_id: int) -> None:
        stream = self._streams.get(stream_id)
        if stream is None or stream.request_ended or stream.disconnected or stream.rejected:
            return
        stream.request_ended = True
        stream.receive_queue.put_nowait(
            ({"type": "http.request", "body": b"", "more_body": False}, 0)
        )

    async def _handle_stream_reset(self, stream_id: int) -> None:
        stream = self._streams.get(stream_id)
        if stream is None:
            return
        unacked = self._drain_unacked_flow_bytes(stream)
        self._mark_stream_disconnected(stream)
        if unacked > 0:
            await self._ack_received_data(unacked, stream_id)

    def _handle_window_updated(self, stream_id: int) -> None:
        if stream_id == 0:
            for stream in self._streams.values():
                stream.window_event.set()
        else:
            stream = self._streams.get(stream_id)
            if stream is not None:
                stream.window_event.set()

    @staticmethod
    def _drain_unacked_flow_bytes(stream: _StreamState) -> int:
        """Drain queued inbound body chunks and return their total unacknowledged flow bytes."""
        unacked = 0
        while True:
            try:
                _, flow_len = stream.receive_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if flow_len > 0:
                unacked += flow_len
        return unacked

    def _mark_stream_disconnected(self, stream: _StreamState) -> None:
        if not stream.disconnected:
            stream.disconnected = True
            stream.receive_queue.put_nowait(({"type": "http.disconnect"}, 0))
        stream.window_event.set()

    async def _run_asgi_stream(self, stream: _StreamState, scope: ASGIScope) -> None:
        async def receive() -> ASGIMessage:
            if stream.receive_queue.empty() and stream.disconnected:
                return {"type": "http.disconnect"}
            message, flow_len = await stream.receive_queue.get()
            if flow_len > 0:
                await self._ack_received_data(flow_len, stream.stream_id)
            return message

        async def send(message: ASGIMessage) -> None:
            if self._closed or stream.disconnected or stream.rejected or stream.response_ended:
                return
            msg_type = message.get("type")
            if msg_type == "http.response.start":
                if stream.response_started:
                    return
                stream.response_started = True
                status = int(message["status"])
                raw_headers = message.get("headers") or ()
                h2_headers: list[tuple[bytes, bytes]] = [(b":status", str(status).encode("ascii"))]
                for name, value in raw_headers:
                    name_bytes = name.lower() if isinstance(name, bytes) else str(name).lower().encode("latin-1")
                    if name_bytes in _STRIPPED_RESPONSE_HEADERS or name_bytes.startswith(b":"):
                        continue
                    value_bytes = value if isinstance(value, bytes) else str(value).encode("latin-1")
                    h2_headers.append((name_bytes, value_bytes))
                await self._send_headers(stream.stream_id, h2_headers, end_stream=False)
            elif msg_type == "http.response.body":
                body = bytes(message.get("body") or b"")
                more_body = bool(message.get("more_body", False))
                await self._send_body_chunk(stream, body, end_stream=not more_body)
                if not more_body:
                    stream.response_ended = True

        try:
            await self._asgi_app(scope, receive, send)
            if not self._closed and not stream.disconnected and not stream.rejected:
                if not stream.response_started:
                    await self._send_simple_json_response(
                        stream.stream_id, 500, {"detail": "Internal Server Error"}
                    )
                elif not stream.response_ended:
                    await self._send_body_chunk(stream, b"", end_stream=True)
                    stream.response_ended = True
        except Exception:
            logger.exception("Unhandled exception in embedded Agent Stub ASGI handler on stream %s", stream.stream_id)
            if not self._closed and not stream.disconnected and not stream.rejected:
                if not stream.response_started:
                    await self._send_simple_json_response(
                        stream.stream_id, 500, {"detail": "Internal Server Error"}
                    )
                elif not stream.response_ended:
                    await self._reset_stream(stream.stream_id, h2.errors.ErrorCodes.INTERNAL_ERROR)
        finally:
            self._streams.pop(stream.stream_id, None)
            unacked = self._drain_unacked_flow_bytes(stream)
            if unacked > 0:
                await self._ack_received_data(unacked, stream.stream_id)

    async def _send_h2_frames(self, mutate: Callable[[], None] | None = None) -> None:
        """Apply an optional H2 state mutation under ``_send_lock`` and flush outbound frames."""
        async with self._send_lock:
            if self._closed:
                return
            if mutate is not None:
                try:
                    mutate()
                except h2.exceptions.H2Error:
                    return
            data = self.h2_conn.data_to_send()
            if data:
                with contextlib.suppress(ConnectionClosed, OSError):
                    await self.ws.send(data)

    async def _send_simple_json_response(self, stream_id: int, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        headers = [
            (b":status", str(status).encode("ascii")),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]

        def _write() -> None:
            self.h2_conn.send_headers(stream_id, headers, end_stream=False)
            self.h2_conn.send_data(stream_id, body, end_stream=True)

        await self._send_h2_frames(_write)

    async def _send_headers(self, stream_id: int, headers: list[tuple[bytes, bytes]], *, end_stream: bool) -> None:
        await self._send_h2_frames(lambda: self.h2_conn.send_headers(stream_id, headers, end_stream=end_stream))

    async def _send_body_chunk(self, stream: _StreamState, body: bytes, *, end_stream: bool) -> None:
        offset = 0
        total = len(body)
        if total == 0:
            if not end_stream or stream.disconnected:
                return
            await self._send_h2_frames(
                lambda: None
                if stream.disconnected
                else self.h2_conn.send_data(stream.stream_id, b"", end_stream=True)
            )
            return

        while offset < total:
            wait_for_window = False
            async with self._send_lock:
                if self._closed or stream.disconnected:
                    return
                try:
                    window = self.h2_conn.local_flow_control_window(stream.stream_id)
                except h2.exceptions.H2Error:
                    return
                if window <= 0:
                    stream.window_event.clear()
                    wait_for_window = True
                else:
                    max_frame = max(1, self.h2_conn.max_outbound_frame_size)
                    chunk_size = min(total - offset, window, max_frame)
                    chunk = body[offset : offset + chunk_size]
                    offset += chunk_size
                    chunk_end_stream = end_stream and offset >= total
                    try:
                        self.h2_conn.send_data(stream.stream_id, chunk, end_stream=chunk_end_stream)
                        data = self.h2_conn.data_to_send()
                    except h2.exceptions.H2Error:
                        return
                    if data:
                        with contextlib.suppress(ConnectionClosed, OSError):
                            await self.ws.send(data)
            if wait_for_window:
                await stream.window_event.wait()

    async def _ack_received_data(self, acknowledged_size: int, stream_id: int) -> None:
        await self._send_h2_frames(lambda: self.h2_conn.acknowledge_received_data(acknowledged_size, stream_id))

    async def _reset_stream(self, stream_id: int, error_code: h2.errors.ErrorCodes) -> None:
        await self._send_h2_frames(lambda: self.h2_conn.reset_stream(stream_id, error_code=error_code))


class AgentStubTunnelClient:
    """Manage one shellctl reverse tunnel lifecycle and its Reversed H2-over-WS bridge.

    ``principal_resolver`` is called on every inbound HTTP/2 stream to construct
    the trusted ``AgentStubPrincipal`` injected into the embedded ASGI scope.
    When the returned principal leaves ``token_id=""``, the client fills
    ``token_id=f"tunnel:{self.tunnel_id}"`` automatically.
    """

    def __init__(
        self,
        *,
        target: AgentStubTunnelTarget,
        asgi_app: ASGIApp,
        principal_resolver: Callable[[], AgentStubPrincipal],
        ping_interval: float = DEFAULT_WS_PING_INTERVAL_SECONDS,
        ping_timeout: float = DEFAULT_WS_PING_TIMEOUT_SECONDS,
        open_timeout: float = DEFAULT_WS_OPEN_TIMEOUT_SECONDS,
        handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT_SECONDS,
        reconnect_grace_seconds: float = DEFAULT_RECONNECT_GRACE_SECONDS,
        reconnect_backoff_seconds: Sequence[float] = DEFAULT_RECONNECT_BACKOFF_SECONDS,
        max_concurrent_streams: int = DEFAULT_MAX_CONCURRENT_STREAMS,
        max_header_list_size: int = DEFAULT_MAX_HEADER_LIST_SIZE,
        max_request_body_bytes: int = DEFAULT_MAX_REQUEST_BODY_BYTES,
    ) -> None:
        self._target = target
        self._asgi_app = asgi_app
        self._principal_resolver = principal_resolver
        self._ping_interval = ping_interval
        self._ping_timeout = ping_timeout
        self._open_timeout = open_timeout
        self._handshake_timeout = handshake_timeout
        self._reconnect_grace_seconds = reconnect_grace_seconds
        self._reconnect_backoff_seconds = tuple(reconnect_backoff_seconds) or (0.2,)
        self._max_concurrent_streams = max_concurrent_streams
        self._max_header_list_size = max_header_list_size
        self._max_request_body_bytes = max_request_body_bytes
        self._tunnel_id: str | None = None
        self._session: _H2Session | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def tunnel_id(self) -> str:
        if self._tunnel_id is None:
            raise RuntimeError("AgentStubTunnelClient has not been started")
        return self._tunnel_id

    async def start(self) -> str:
        """Allocate a tunnel in shellctl and complete the initial WS + HTTP/2 handshake."""
        if self._tunnel_id is not None:
            return self._tunnel_id

        created = await self._target.client.create_tunnel()
        self._tunnel_id = created.tunnel_id
        try:
            session, initial_events = await self._open_and_handshake(self._tunnel_id)
        except BaseException as exc:
            await self._delete_tunnel_best_effort()
            self._tunnel_id = None
            if isinstance(exc, AgentStubTunnelConnectError):
                raise
            if isinstance(exc, Exception):
                raise AgentStubTunnelConnectError(
                    f"Failed to establish reverse tunnel stream: {exc}",
                    status_code=_extract_ws_status_code(exc),
                ) from exc
            raise

        self._session = session
        self._runner_task = asyncio.create_task(
            self._run_loop(session, initial_events),
            name=f"agent-stub-tunnel-{self._tunnel_id}",
        )
        return self._tunnel_id

    async def aclose(self) -> None:
        """Stop reconnecting, drain in-flight streams, close WS, and delete remote tunnel."""
        if self._closed:
            return
        self._closed = True

        runner = self._runner_task
        self._runner_task = None
        if runner is not None and not runner.done():
            runner.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await runner

        session = self._session
        self._session = None
        if session is not None:
            await session.close()

        await self._delete_tunnel_best_effort()

    def _resolve_stream_principal(self) -> AgentStubPrincipal:
        principal = self._principal_resolver()
        if principal.token_id or self._tunnel_id is None:
            return principal
        return AgentStubPrincipal(
            execution_context=principal.execution_context,
            session_id=principal.session_id,
            scope=list(principal.scope),
            token_id=f"tunnel:{self._tunnel_id}",
        )

    async def _open_and_handshake(self, tunnel_id: str) -> tuple[_H2Session, list[h2.events.Event]]:
        dial = self._target.dial_config
        stream_url = build_tunnel_stream_url(dial.ws_base_url, tunnel_id)
        host_override, additional_headers = _split_host_override(dial.headers)
        connect_kwargs: dict[str, Any] = {
            "additional_headers": additional_headers or None,
            "ping_interval": self._ping_interval,
            "ping_timeout": self._ping_timeout,
            "open_timeout": self._open_timeout,
            "close_timeout": 5.0,
            "max_size": _MAX_WS_MESSAGE_BYTES,
            "compression": None,
            "proxy": True if dial.use_env_proxy else None,
        }
        if host_override is not None:
            connect_kwargs["create_connection"] = _make_host_override_connection(host_override)
        if dial.ssl_context is not None:
            connect_kwargs["ssl"] = dial.ssl_context

        ws = await ws_connect(stream_url, **connect_kwargs)
        try:
            h2_conn = h2.connection.H2Connection(
                config=h2.config.H2Configuration(client_side=False, header_encoding=None)
            )
            h2_conn.initiate_connection()
            h2_conn.update_settings(
                {
                    h2.settings.SettingCodes.MAX_CONCURRENT_STREAMS: self._max_concurrent_streams,
                    h2.settings.SettingCodes.MAX_HEADER_LIST_SIZE: self._max_header_list_size,
                    h2.settings.SettingCodes.ENABLE_PUSH: 0,
                }
            )
            preface_bytes = h2_conn.data_to_send()
            if preface_bytes:
                await ws.send(preface_bytes)

            pending_events: list[h2.events.Event] = []
            handshake_complete = False
            async with asyncio.timeout(self._handshake_timeout):
                while not handshake_complete:
                    frame = await ws.recv()
                    if isinstance(frame, str):
                        raise h2.exceptions.ProtocolError("unexpected text frame during HTTP/2 handshake")
                    events = h2_conn.receive_data(frame)
                    out = h2_conn.data_to_send()
                    if out:
                        await ws.send(out)
                    for event in events:
                        if isinstance(event, h2.events.RemoteSettingsChanged):
                            handshake_complete = True
                        elif isinstance(event, h2.events.ConnectionTerminated):
                            raise AgentStubTunnelConnectError(
                                "Remote shellctl terminated HTTP/2 tunnel during handshake"
                            )
                        else:
                            pending_events.append(event)

            session = _H2Session(
                ws=ws,
                h2_conn=h2_conn,
                asgi_app=self._asgi_app,
                resolve_principal=self._resolve_stream_principal,
                max_concurrent_streams=self._max_concurrent_streams,
                max_request_body_bytes=self._max_request_body_bytes,
            )
            return session, pending_events
        except BaseException:
            with contextlib.suppress(Exception):
                await ws.close()
            raise

    async def _run_loop(
        self,
        initial_session: _H2Session,
        initial_events: list[h2.events.Event],
    ) -> None:
        session: _H2Session | None = initial_session
        pending_events: list[h2.events.Event] = initial_events
        while not self._closed:
            assert session is not None
            try:
                await session.read_loop(pending_events)
            except Exception as exc:
                if not self._closed:
                    logger.warning(
                        "Agent Stub reverse tunnel stream disconnected (tunnel_id=%s): %s",
                        self._tunnel_id,
                        exc,
                    )
            finally:
                await session.close()
                if self._session is session:
                    self._session = None
                session = None
                pending_events = []

            if self._closed or self._tunnel_id is None:
                return

            reconnected = await self._reconnect_within_grace(self._tunnel_id)
            if reconnected is None:
                return
            session, pending_events = reconnected
            self._session = session

    async def _reconnect_within_grace(self, tunnel_id: str) -> tuple[_H2Session, list[h2.events.Event]] | None:
        deadline = time.monotonic() + self._reconnect_grace_seconds
        attempt = 0
        while not self._closed:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning(
                    "Agent Stub reverse tunnel reconnect grace window expired (tunnel_id=%s)",
                    tunnel_id,
                )
                return None
            delay = min(
                self._reconnect_backoff_seconds[min(attempt, len(self._reconnect_backoff_seconds) - 1)],
                remaining,
            )
            attempt += 1
            await asyncio.sleep(delay)
            if self._closed:
                return None
            try:
                return await self._open_and_handshake(tunnel_id)
            except Exception as exc:
                status_code = _extract_ws_status_code(exc)
                if status_code == 404:
                    logger.warning(
                        "Agent Stub reverse tunnel %s no longer exists on shellctl (status=404); stopping reconnect",
                        tunnel_id,
                    )
                    return None
                logger.warning(
                    "Agent Stub reverse tunnel reconnect attempt %d failed (tunnel_id=%s status=%s): %s",
                    attempt,
                    tunnel_id,
                    status_code,
                    exc,
                )
        return None

    async def _delete_tunnel_best_effort(self) -> None:
        tunnel_id = self._tunnel_id
        if tunnel_id is None:
            return
        try:
            await self._target.client.delete_tunnel(tunnel_id)
        except Exception as exc:
            logger.warning("Failed to delete shellctl tunnel %s during cleanup: %s", tunnel_id, exc)


def _split_host_override(headers: dict[str, str]) -> tuple[str | None, dict[str, str]]:
    """Separate any case-insensitive ``Host`` header from additional WS handshake headers.

    ``websockets`` appends ``additional_headers`` onto its pre-built ``Host``
    header rather than replacing it, which would emit duplicate ``Host`` lines
    on the wire and trigger HTTP 400 rejections on strict HTTP/1.1 servers.
    """
    host_override: str | None = None
    filtered: dict[str, str] = {}
    for name, value in headers.items():
        if name.lower() == "host":
            host_override = value
        else:
            filtered[name] = value
    return host_override, filtered


def _make_host_override_connection(host_header: str) -> type[ClientConnection]:
    """Build a ``ClientConnection`` subclass that replaces the WS handshake ``Host`` header."""

    class _HostOverrideClientConnection(ClientConnection):
        def __init__(self, protocol: Any, *args: Any, **kwargs: Any) -> None:
            orig_connect = protocol.connect

            def _connect_with_host() -> Any:
                request = orig_connect()
                if "Host" in request.headers:
                    del request.headers["Host"]
                request.headers["Host"] = host_header
                return request

            protocol.connect = _connect_with_host
            super().__init__(protocol, *args, **kwargs)

    return _HostOverrideClientConnection


def _extract_ws_status_code(exc: BaseException) -> int | None:
    if isinstance(exc, InvalidStatus):
        return int(exc.response.status_code)
    return extract_http_status_code(exc)


def _parse_content_length(headers: list[tuple[bytes, bytes]]) -> int | None:
    for name, value in headers:
        if name == b"content-length":
            try:
                parsed = int(value.decode("ascii").strip())
            except (UnicodeDecodeError, ValueError):
                return None
            return parsed if parsed >= 0 else None
    return None


def _parse_and_validate_request_headers(
    headers: Sequence[tuple[bytes, bytes]],
) -> tuple[str, str, str, str, list[tuple[bytes, bytes]]] | None:
    """Validate HTTP/2 request pseudo-headers and sanitize forwarded headers."""
    method_bytes: bytes | None = None
    path_bytes: bytes | None = None
    sanitized: list[tuple[bytes, bytes]] = []

    for raw_name, raw_value in headers:
        name = raw_name.lower()
        if name == b":method":
            method_bytes = raw_value
            continue
        if name == b":path":
            path_bytes = raw_value
            continue
        if name.startswith(b":"):
            continue
        if name in _STRIPPED_REQUEST_HEADERS or name.startswith(b"x-forwarded-"):
            continue
        sanitized.append((name, raw_value))

    if not method_bytes or not path_bytes:
        return None

    try:
        method = method_bytes.decode("ascii")
        full_path = path_bytes.decode("ascii")
    except UnicodeDecodeError:
        return None

    if not method or any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in method):
        return None

    if not full_path.startswith("/"):
        return None

    raw_path, _, query_string = full_path.partition("?")
    if not _is_safe_agent_stub_path(raw_path):
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in query_string):
        return None

    decoded_path = unquote(raw_path)
    if not _is_safe_agent_stub_path(decoded_path):
        return None

    # Re-normalize double-encoded traversal attempts (%252e%252e).
    if not _is_safe_agent_stub_path(unquote(decoded_path)):
        return None

    sanitized.append((b"host", _FIXED_INTERNAL_HOST))
    return method, raw_path, decoded_path, query_string, sanitized


def _is_safe_agent_stub_path(path: str) -> bool:
    if not path.startswith(_ALLOWED_PATH_PREFIX):
        return False
    if "\\" in path or "\x00" in path or "\r" in path or "\n" in path:
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in path):
        return False
    segments = path.split("/")
    if any(seg in {".", ".."} for seg in segments):
        return False
    normalized = posixpath.normpath(path)
    if path.endswith("/") and not normalized.endswith("/"):
        normalized = f"{normalized}/"
    return normalized.startswith(_ALLOWED_PATH_PREFIX)


__all__ = [
    "AgentStubTunnelClient",
    "DEFAULT_CLOSE_DRAIN_SECONDS",
    "DEFAULT_HANDSHAKE_TIMEOUT_SECONDS",
    "DEFAULT_MAX_CONCURRENT_STREAMS",
    "DEFAULT_MAX_HEADER_LIST_SIZE",
    "DEFAULT_MAX_REQUEST_BODY_BYTES",
    "DEFAULT_RECONNECT_BACKOFF_SECONDS",
    "DEFAULT_RECONNECT_GRACE_SECONDS",
    "DEFAULT_WS_OPEN_TIMEOUT_SECONDS",
    "DEFAULT_WS_PING_INTERVAL_SECONDS",
    "DEFAULT_WS_PING_TIMEOUT_SECONDS",
]
