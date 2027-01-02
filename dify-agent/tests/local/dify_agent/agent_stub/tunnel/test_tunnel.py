"""Unit and integration tests for the Agent Stub reverse tunnel module."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import json
import logging
from typing import cast

from fastapi import FastAPI, Request
import h2.config
import h2.connection
import h2.errors
import h2.events
import pytest
from shellctl.shared import CreateTunnelResponse, HealthResponse
import websockets
from websockets.asyncio.server import ServerConnection
from websockets.datastructures import Headers as WsHeaders
from websockets.http11 import Request as WsRequest, Response as WsResponse

from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol
from dify_agent.agent_stub.protocol.agent_stub import (
    AgentStubConfigManifestResponse,
    AgentStubConfigVersionInfo,
    AgentStubFileUploadResponse,
)
from dify_agent.agent_stub.server.agent_stub_config import AgentStubConfigRequestHandler
from dify_agent.agent_stub.server.agent_stub_files import AgentStubFileRequestHandler
from dify_agent.agent_stub.server.router import create_agent_stub_router
from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.tokens.agent_stub import (
    AGENT_STUB_TOKEN_SCOPE_CONNECT,
    AgentStubPrincipal,
)
from dify_agent.agent_stub.tunnel.channel import open_agent_stub_channel
from dify_agent.agent_stub.tunnel.server import AgentStubTunnelClient
from dify_agent.agent_stub.tunnel.types import (
    ASGIApp,
    AgentStubTunnelConnectError,
    AgentStubTunnelTarget,
    AgentStubTunnelUnavailableError,
    TunnelDialConfig,
    build_tunnel_stream_url,
    derive_tunnel_ws_base_url,
)
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.protocol.knowledge_fs import KnowledgeFsCommand, KnowledgeFsCommandResult
from dify_agent.runtime_backend.protocols import RuntimeLease


def _execution_context() -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        agent_id="agent-1",
        agent_mode="agent_app",
        invoke_from="service-api",
    )


def _default_principal() -> AgentStubPrincipal:
    return AgentStubPrincipal(
        execution_context=_execution_context(),
        session_id=None,
        scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
        token_id="",
    )


@dataclass(slots=True)
class _FakeShellctlTunnelClient:
    capabilities: list[str] = field(default_factory=lambda: ["tunnel_v1"])
    tunnel_id: str = "tun-test-1"
    health_error: Exception | None = None
    create_error: Exception | None = None
    health_calls: int = 0
    created_tunnels: list[str] = field(default_factory=list)
    deleted_tunnels: list[str] = field(default_factory=list)

    async def health(self) -> HealthResponse:
        self.health_calls += 1
        if self.health_error is not None:
            raise self.health_error
        return HealthResponse(status="ok", capabilities=list(self.capabilities))

    async def create_tunnel(self) -> CreateTunnelResponse:
        if self.create_error is not None:
            raise self.create_error
        self.created_tunnels.append(self.tunnel_id)
        return CreateTunnelResponse(tunnel_id=self.tunnel_id)

    async def delete_tunnel(self, tunnel_id: str) -> None:
        self.deleted_tunnels.append(tunnel_id)


@dataclass(slots=True)
class _FakeLease:
    target: AgentStubTunnelTarget | None = None

    @property
    def agent_stub_tunnel_target(self) -> AgentStubTunnelTarget | None:
        return self.target


class _H2ClientOverWS:
    """Test double acting as shellctl's H2-client side over a WebSocket connection."""

    def __init__(self, ws: ServerConnection) -> None:
        self._ws = ws
        self._conn = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=True, header_encoding="utf-8")
        )
        self._next_stream_id = 1
        self._responses: dict[int, asyncio.Future[tuple[int, dict[str, str], bytes]]] = {}
        self._headers: dict[int, tuple[int, dict[str, str]]] = {}
        self._bodies: dict[int, bytearray] = {}
        self._window_event = asyncio.Event()
        self._reader_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._conn.initiate_connection()
        await self._flush()
        self._reader_task = asyncio.create_task(self._read_loop())

    async def aclose(self) -> None:
        if self._reader_task is not None and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass

    async def _flush(self) -> None:
        data = self._conn.data_to_send()
        if data:
            await self._ws.send(data)

    async def _read_loop(self) -> None:
        try:
            async for message in self._ws:
                if not isinstance(message, bytes):
                    continue
                events = self._conn.receive_data(message)
                for event in events:
                    if isinstance(event, h2.events.ResponseReceived):
                        headers_map: dict[str, str] = {}
                        status = 0
                        for name, value in event.headers:
                            k = name.decode("latin-1") if isinstance(name, bytes) else str(name)
                            v = value.decode("latin-1") if isinstance(value, bytes) else str(value)
                            if k == ":status":
                                status = int(v)
                            else:
                                headers_map[k.lower()] = v
                        self._headers[event.stream_id] = (status, headers_map)
                        self._bodies.setdefault(event.stream_id, bytearray())
                    elif isinstance(event, h2.events.DataReceived):
                        self._bodies.setdefault(event.stream_id, bytearray()).extend(event.data)
                        if event.flow_controlled_length > 0:
                            self._conn.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                    elif isinstance(event, h2.events.StreamEnded):
                        fut = self._responses.pop(event.stream_id, None)
                        status, headers_map = self._headers.pop(event.stream_id, (0, {}))
                        body = bytes(self._bodies.pop(event.stream_id, bytearray()))
                        if fut is not None and not fut.done():
                            fut.set_result((status, headers_map, body))
                    elif isinstance(event, h2.events.WindowUpdated):
                        self._window_event.set()
                    elif isinstance(event, h2.events.StreamReset):
                        fut = self._responses.pop(event.stream_id, None)
                        if fut is not None and not fut.done():
                            fut.set_exception(RuntimeError(f"stream reset: {event.error_code}"))
                await self._flush()
        except Exception as exc:
            for fut in self._responses.values():
                if not fut.done():
                    fut.set_exception(exc)

    async def _send_body(
        self,
        stream_id: int,
        body: bytes,
        *,
        stop_check: Callable[[], bool] | None = None,
    ) -> None:
        offset = 0
        while offset < len(body) and (stop_check is None or not stop_check()):
            window = self._conn.local_flow_control_window(stream_id)
            if window <= 0:
                self._window_event.clear()
                await asyncio.wait_for(self._window_event.wait(), timeout=2.0)
                continue
            chunk_size = min(window, self._conn.max_outbound_frame_size, len(body) - offset)
            chunk = body[offset : offset + chunk_size]
            offset += chunk_size
            end = offset >= len(body)
            try:
                self._conn.send_data(stream_id, chunk, end_stream=end)
            except h2.exceptions.H2Error:
                break
            await self._flush()

    async def request(
        self,
        method: str,
        path: str,
        *,
        authority: str = "agent-stub.internal",
        headers: list[tuple[str, str]] | None = None,
        body: bytes = b"",
    ) -> tuple[int, dict[str, str], bytes]:
        stream_id = self._next_stream_id
        self._next_stream_id += 2
        fut: asyncio.Future[tuple[int, dict[str, str], bytes]] = asyncio.get_running_loop().create_future()
        self._responses[stream_id] = fut

        req_headers = [
            (":method", method),
            (":scheme", "http"),
            (":authority", authority),
            (":path", path),
            *(headers or []),
        ]
        self._conn.send_headers(stream_id, req_headers, end_stream=not body)
        await self._flush()
        if body:
            await self._send_body(stream_id, body, stop_check=fut.done)
        return await asyncio.wait_for(fut, timeout=5.0)

    async def open_stream(self, method: str, path: str, body: bytes = b"") -> int:
        stream_id = self._next_stream_id
        self._next_stream_id += 2
        req_headers = [
            (":method", method),
            (":scheme", "http"),
            (":authority", "agent-stub.internal"),
            (":path", path),
            ("content-type", "application/json"),
        ]
        self._conn.send_headers(stream_id, req_headers, end_stream=not body)
        await self._flush()
        if body:
            await self._send_body(stream_id, body)
        return stream_id

    async def reset_stream(self, stream_id: int) -> None:
        self._conn.reset_stream(stream_id, error_code=h2.errors.ErrorCodes.CANCEL)
        await self._flush()


def test_derive_tunnel_ws_base_url_and_stream_url() -> None:
    assert derive_tunnel_ws_base_url("http://127.0.0.1:5004/") == "ws://127.0.0.1:5004"
    assert derive_tunnel_ws_base_url("https://gw.example.com/proxy/") == "wss://gw.example.com/proxy"
    assert derive_tunnel_ws_base_url("ws://127.0.0.1:5004/sub/") == "ws://127.0.0.1:5004/sub"
    assert (
        build_tunnel_stream_url("wss://gw.example.com/proxy", "tun/1")
        == "wss://gw.example.com/proxy/v1/tunnels/tun%2F1/stream"
    )
    with pytest.raises(ValueError, match="Unsupported tunnel base URL scheme"):
        derive_tunnel_ws_base_url("ftp://example.com")


@pytest.mark.anyio
async def test_openshell_host_override_emits_single_host_header_and_bypasses_env_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for env_key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(env_key, "http://127.0.0.1:1")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/agent-stub/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    raw_upgrade_headers: list[tuple[str, str]] = []
    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        if ws.request is not None:
            raw_upgrade_headers.extend(ws.request.headers.raw_items())
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    fake_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-openshell-1")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        target = AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, fake_shellctl)),
            dial_config=TunnelDialConfig(
                ws_base_url=f"ws://127.0.0.1:{port}",
                headers={
                    "Host": "sb-1.openshell.localhost:18080",
                    "Authorization": "Bearer os-secret",
                },
                use_env_proxy=False,
            ),
        )
        tunnel = AgentStubTunnelClient(
            target=target,
            asgi_app=app,
            principal_resolver=_default_principal,
        )
        await tunnel.start()
        try:
            h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
            host_headers = [v for k, v in raw_upgrade_headers if k.lower() == "host"]
            assert host_headers == ["sb-1.openshell.localhost:18080"]
            auth_headers = [v for k, v in raw_upgrade_headers if k.lower() == "authorization"]
            assert auth_headers == ["Bearer os-secret"]

            status, _, body = await h2_client.request("GET", "/agent-stub/ping")
            assert status == 200
            assert json.loads(body) == {"ok": True}
        finally:
            ws_done.set()
            await tunnel.aclose()


@pytest.mark.anyio
async def test_reversed_h2_over_ws_embedded_agent_stub_and_dynamic_principal() -> None:
    seen_principals: list[AgentStubPrincipal] = []
    seen_headers: list[dict[str, str]] = []
    current_session_id: dict[str, str | None] = {"value": None}

    class FakeFileHandler:
        async def create_upload_request(self, *, principal: AgentStubPrincipal, request: object):
            del request
            seen_principals.append(principal)
            return AgentStubFileUploadResponse(
                upload_url="https://files.example/upload?sig=1",
            )

        async def create_download_request(self, *, principal: AgentStubPrincipal, request: object):
            del principal, request
            raise AssertionError("unexpected download")

    class FakeConfigHandler:
        async def manifest(self, *, principal: AgentStubPrincipal):
            seen_principals.append(principal)
            return AgentStubConfigManifestResponse(
                agent_id="agent-1",
                config_version=AgentStubConfigVersionInfo(id="v1", kind="build_draft", writable=True),
            )

    class FakeKnowledgeHandler:
        async def execute(
            self,
            principal: AgentStubPrincipal,
            command: KnowledgeFsCommand,
            is_disconnected: Callable[[], Awaitable[bool]],
        ) -> KnowledgeFsCommandResult:
            seen_principals.append(principal)
            assert await is_disconnected() is False
            return KnowledgeFsCommandResult(
                command_id=command.command_id,
                command=command.command,
                status="ok",
                data={"session_id": principal.session_id},
            )

    embedded_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @embedded_app.middleware("http")
    async def capture_headers(request: Request, call_next):
        seen_headers.append(dict(request.headers))
        return await call_next(request)

    embedded_app.include_router(
        create_agent_stub_router(
            token_codec=None,
            file_request_handler=cast(AgentStubFileRequestHandler, FakeFileHandler()),
            config_request_handler=cast(AgentStubConfigRequestHandler, FakeConfigHandler()),
            knowledge_request_handler=cast(object, FakeKnowledgeHandler()),
        )
    )

    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    received_ws_paths: list[str] = []
    received_ws_headers: list[dict[str, str]] = []
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        received_ws_paths.append(ws.request.path if ws.request else "")
        received_ws_headers.append({k.lower(): v for k, v in (ws.request.headers.items() if ws.request else [])})
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    fake_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-live-1")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        target = AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, fake_shellctl)),
            dial_config=TunnelDialConfig(
                ws_base_url=f"ws://127.0.0.1:{port}/proxy",
                headers={"Authorization": "Bearer shellctl-secret", "X-Sandbox-Id": "sb-1"},
                use_env_proxy=False,
            ),
        )
        tunnel = AgentStubTunnelClient(
            target=target,
            asgi_app=embedded_app,
            principal_resolver=lambda: AgentStubPrincipal(
                execution_context=_execution_context(),
                session_id=current_session_id["value"],
                scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
                token_id="",
            ),
        )
        tunnel_id = await tunnel.start()
        assert tunnel_id == "tun-live-1"
        try:
            h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
            assert received_ws_paths == ["/proxy/v1/tunnels/tun-live-1/stream"]
            assert received_ws_headers[0]["authorization"] == "Bearer shellctl-secret"
            assert received_ws_headers[0]["x-sandbox-id"] == "sb-1"

            # 1. POST /agent-stub/connections with forged sensitive headers -> scrubbed & fixed Host
            status, _, body = await h2_client.request(
                "POST",
                "/agent-stub/connections",
                authority="evil.example",
                headers=[
                    ("content-type", "application/json"),
                    ("authorization", "Bearer forged-jwe"),
                    ("x-inner-api-key", "forged-key"),
                    ("cookie", "session=evil"),
                    ("x-forwarded-for", "1.2.3.4"),
                    ("forwarded", "for=1.2.3.4"),
                    ("host", "evil.example"),
                ],
                body=json.dumps({"protocol_version": 1, "argv": ["connect"]}).encode(),
            )
            assert status == 200
            assert json.loads(body)["status"] == "connected"
            last_headers = seen_headers[-1]
            assert last_headers.get("host") == "agent-stub.internal"
            for forbidden in ("authorization", "x-inner-api-key", "cookie", "x-forwarded-for", "forwarded"):
                assert forbidden not in last_headers

            # 2. GET /agent-stub/config/manifest
            status, _, body = await h2_client.request("GET", "/agent-stub/config/manifest")
            assert status == 200
            assert json.loads(body)["agent_id"] == "agent-1"
            assert seen_principals[-1].token_id == "tunnel:tun-live-1"
            assert seen_principals[-1].session_id is None

            # 3. POST /agent-stub/files/upload-request
            status, _, body = await h2_client.request(
                "POST",
                "/agent-stub/files/upload-request",
                headers=[("content-type", "application/json")],
                body=json.dumps({"filename": "a.txt", "mimetype": "text/plain"}).encode(),
            )
            assert status == 200
            assert json.loads(body)["upload_url"] == "https://files.example/upload?sig=1"

            # 4. Dynamic principal_resolver reflects updated session_id for /knowledge/commands
            current_session_id["value"] = "kfs-session-99"
            status, _, body = await h2_client.request(
                "POST",
                "/agent-stub/knowledge/commands",
                headers=[("content-type", "application/json")],
                body=json.dumps(
                    {"version": 1, "command_id": "11111111-1111-4111-8111-111111111111", "command": "spaces"}
                ).encode(),
            )
            assert status == 200
            assert json.loads(body)["data"]["session_id"] == "kfs-session-99"
            assert seen_principals[-1].session_id == "kfs-session-99"
            assert seen_principals[-1].token_id == "tunnel:tun-live-1"

            # 5. Path prefix & traversal rejection -> 403 without hitting embedded_app
            header_count_before = len(seen_headers)
            for bad_path in (
                "/runs",
                "/agent-stub/../runs",
                "/agent-stub/%2e%2e/runs",
                "/agent-stub/foo\\bar",
                "http://evil/agent-stub/connections",
            ):
                status, _, _ = await h2_client.request("GET", bad_path)
                assert status == 403, f"expected 403 for {bad_path}, got {status}"
            assert len(seen_headers) == header_count_before

            # 6a. Oversized Content-Length (>1 MiB) -> 413 before entering ASGI app
            status, _, _ = await h2_client.request(
                "POST",
                "/agent-stub/connections",
                headers=[
                    ("content-type", "application/json"),
                    ("content-length", str(1024 * 1024 + 1)),
                ],
                body=b"",
            )
            assert status == 413
            assert len(seen_headers) == header_count_before

            # 6b. Streamed oversized request body (>1 MiB without Content-Length) -> 413
            oversized = b"x" * (1024 * 1024 + 64)
            status, _, _ = await h2_client.request(
                "POST",
                "/agent-stub/connections",
                headers=[("content-type", "application/json")],
                body=oversized,
            )
            assert status == 413
        finally:
            ws_done.set()
            await tunnel.aclose()

    assert fake_shellctl.created_tunnels == ["tun-live-1"]
    assert fake_shellctl.deleted_tunnels == ["tun-live-1"]


@pytest.mark.anyio
async def test_reversed_h2_flow_control_and_stream_reset_disconnect() -> None:
    large_payload = b"A" * 120_000
    handler_entered = asyncio.Event()
    disconnect_observed = asyncio.Event()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/agent-stub/large")
    async def large_response(request: Request):
        assert AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY in request.scope
        from fastapi.responses import Response

        return Response(content=large_payload, media_type="application/octet-stream")

    @app.post("/agent-stub/wait-disconnect")
    async def wait_disconnect(request: Request):
        handler_entered.set()
        for _ in range(100):
            if await request.is_disconnected():
                disconnect_observed.set()
                return {"disconnected": True}
            await asyncio.sleep(0.01)
        return {"disconnected": False}

    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    fake_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-flow-1")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        target = AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, fake_shellctl)),
            dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
        )
        tunnel = AgentStubTunnelClient(
            target=target,
            asgi_app=app,
            principal_resolver=_default_principal,
        )
        await tunnel.start()
        try:
            h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
            status, _, body = await h2_client.request("GET", "/agent-stub/large")
            assert status == 200
            assert body == large_payload

            stream_id = await h2_client.open_stream("POST", "/agent-stub/wait-disconnect", b"{}")
            await asyncio.wait_for(handler_entered.wait(), timeout=2.0)
            await h2_client.reset_stream(stream_id)
            await asyncio.wait_for(disconnect_observed.wait(), timeout=2.0)
        finally:
            ws_done.set()
            await tunnel.aclose()


@pytest.mark.anyio
async def test_inbound_h2_flow_control_window_does_not_leak_on_early_return_413_or_reset() -> None:
    """Verify unread body chunks never leak connection-level HTTP/2 inbound window."""
    release_blocked = asyncio.Event()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/agent-stub/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/agent-stub/early-return")
    async def early_return() -> dict[str, bool]:
        # Intentionally return without reading the request body.
        return {"ok": True}

    @app.post("/agent-stub/blocked-no-read")
    async def blocked_no_read() -> dict[str, bool]:
        # Intentionally hold stream open without calling receive() so inbound
        # DATA frames stay queued until 413 rejection or StreamReset drains them.
        await release_blocked.wait()
        return {"ok": True}

    @app.post("/agent-stub/echo-len")
    async def echo_len(request: Request) -> dict[str, int]:
        body = await request.body()
        return {"size": len(body)}

    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    fake_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-win-1")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        target = AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, fake_shellctl)),
            dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
        )
        tunnel = AgentStubTunnelClient(
            target=target,
            asgi_app=app,
            principal_resolver=_default_principal,
            max_request_body_bytes=32 * 1024,
        )
        await tunnel.start()
        try:
            h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)

            # 1. Early-return ASGI handler (5 x 20 KiB = 100 KiB > 65535 B H2 connection window).
            for _ in range(5):
                status, _, body = await h2_client.request(
                    "POST",
                    "/agent-stub/early-return",
                    body=b"e" * 20_480,
                )
                assert status == 200
                assert json.loads(body) == {"ok": True}

            # 2. Streamed 413 rejection while earlier chunks remain unconsumed in receive_queue
            # (2 x 40 KiB = 80 KiB > 65535 B window).
            for _ in range(2):
                status, _, _ = await h2_client.request(
                    "POST",
                    "/agent-stub/blocked-no-read",
                    body=b"o" * 40_960,
                )
                assert status == 413

            # 3. Client StreamReset while 24 KiB of unconsumed DATA frames sit in receive_queue
            # (3 x 24 KiB = 72 KiB > 65535 B window). A FIFO ping guarantees the server has
            # already queued all 24 KiB before RST_STREAM arrives.
            for _ in range(3):
                stream_id = await h2_client.open_stream("POST", "/agent-stub/blocked-no-read", b"r" * 24_576)
                ping_status, _, _ = await h2_client.request("GET", "/agent-stub/ping")
                assert ping_status == 200
                await h2_client.reset_stream(stream_id)

            # 4. Final request with a 24 KiB body must complete without stalling on connection window.
            status, _, body = await h2_client.request("POST", "/agent-stub/echo-len", body=b"z" * 24_576)
            assert status == 200
            assert json.loads(body) == {"size": 24_576}
        finally:
            release_blocked.set()
            ws_done.set()
            await tunnel.aclose()


@pytest.mark.anyio
async def test_tunnel_reconnects_after_ws_drop_and_cleans_up_on_initial_handshake_failure() -> None:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    inflight_entered = asyncio.Event()
    inflight_disconnected = asyncio.Event()

    @app.get("/agent-stub/ping")
    async def ping():
        return {"ok": True}

    @app.post("/agent-stub/wait-drop")
    async def wait_drop(request: Request):
        inflight_entered.set()
        for _ in range(100):
            if await request.is_disconnected():
                inflight_disconnected.set()
                return {"disconnected": True}
            await asyncio.sleep(0.01)
        return {"disconnected": False}

    connections_seen = 0
    second_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    second_ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        nonlocal connections_seen
        connections_seen += 1
        client = _H2ClientOverWS(ws)
        await client.start()
        if connections_seen == 1:
            status, _, body = await client.request("GET", "/agent-stub/ping")
            assert status == 200 and json.loads(body) == {"ok": True}
            await client.open_stream("POST", "/agent-stub/wait-drop", b"{}")
            await asyncio.wait_for(inflight_entered.wait(), timeout=2.0)
            await client.aclose()
            await ws.close()
            return
        if not second_client_ready.done():
            second_client_ready.set_result(client)
        await second_ws_done.wait()
        await client.aclose()

    fake_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-reconn-1")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        target = AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, fake_shellctl)),
            dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
        )
        tunnel = AgentStubTunnelClient(
            target=target,
            asgi_app=app,
            principal_resolver=_default_principal,
            reconnect_backoff_seconds=(0.02,),
            reconnect_grace_seconds=2.0,
        )
        await tunnel.start()
        try:
            await asyncio.wait_for(inflight_disconnected.wait(), timeout=2.0)
            second_client = await asyncio.wait_for(second_client_ready, timeout=5.0)
            status, _, body = await second_client.request("GET", "/agent-stub/ping")
            assert status == 200
            assert json.loads(body) == {"ok": True}
            assert connections_seen == 2
        finally:
            second_ws_done.set()
            await tunnel.aclose()

    # Initial WS handshake failure -> best-effort delete_tunnel, reset tunnel state, raise AgentStubTunnelConnectError.
    failing_shellctl = _FakeShellctlTunnelClient(tunnel_id="tun-fail-1")
    failing_target = AgentStubTunnelTarget(
        client=cast(ShellctlClientProtocol, cast(object, failing_shellctl)),
        dial_config=TunnelDialConfig(ws_base_url="ws://127.0.0.1:1", use_env_proxy=False),
    )
    failing_tunnel = AgentStubTunnelClient(
        target=failing_target,
        asgi_app=app,
        principal_resolver=_default_principal,
    )
    with pytest.raises(AgentStubTunnelConnectError):
        await failing_tunnel.start()
    assert failing_shellctl.created_tunnels == ["tun-fail-1"]
    assert failing_shellctl.deleted_tunnels == ["tun-fail-1"]
    with pytest.raises(RuntimeError, match="has not been started"):
        _ = failing_tunnel.tunnel_id


@pytest.mark.anyio
async def test_tunnel_reconnect_stops_promptly_on_404_and_on_grace_expiry() -> None:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    # Case 1: Reconnect receives HTTP 404 -> runner exits immediately without retrying until grace deadline.
    attempts_404 = 0

    async def reject_second_with_404(_conn: ServerConnection, _req: WsRequest) -> WsResponse | None:
        nonlocal attempts_404
        attempts_404 += 1
        if attempts_404 >= 2:
            return WsResponse(404, "Not Found", WsHeaders(), b"tunnel gone")
        return None

    async def drop_after_handshake(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        await client.aclose()
        await ws.close()

    shellctl_404 = _FakeShellctlTunnelClient(tunnel_id="tun-404")
    async with websockets.serve(
        drop_after_handshake,
        "127.0.0.1",
        0,
        process_request=reject_second_with_404,
    ) as server:
        port = server.sockets[0].getsockname()[1]
        tunnel = AgentStubTunnelClient(
            target=AgentStubTunnelTarget(
                client=cast(ShellctlClientProtocol, cast(object, shellctl_404)),
                dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
            ),
            asgi_app=app,
            principal_resolver=_default_principal,
            reconnect_backoff_seconds=(0.02,),
            reconnect_grace_seconds=10.0,
        )
        await tunnel.start()
        try:
            runner = tunnel._runner_task  # noqa: SLF001
            assert runner is not None
            await asyncio.wait_for(runner, timeout=1.5)
            assert attempts_404 == 2
        finally:
            await tunnel.aclose()

    # Case 2: Reconnect keeps failing with 503 until grace window expires -> retries multiple times then exits cleanly.
    attempts_grace = 0

    async def reject_retries_with_503(_conn: ServerConnection, _req: WsRequest) -> WsResponse | None:
        nonlocal attempts_grace
        attempts_grace += 1
        if attempts_grace >= 2:
            return WsResponse(503, "Service Unavailable", WsHeaders(), b"retry later")
        return None

    shellctl_grace = _FakeShellctlTunnelClient(tunnel_id="tun-grace")
    async with websockets.serve(
        drop_after_handshake,
        "127.0.0.1",
        0,
        process_request=reject_retries_with_503,
    ) as server:
        port = server.sockets[0].getsockname()[1]
        tunnel = AgentStubTunnelClient(
            target=AgentStubTunnelTarget(
                client=cast(ShellctlClientProtocol, cast(object, shellctl_grace)),
                dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
            ),
            asgi_app=app,
            principal_resolver=_default_principal,
            reconnect_backoff_seconds=(0.02,),
            reconnect_grace_seconds=0.15,
        )
        await tunnel.start()
        try:
            runner = tunnel._runner_task  # noqa: SLF001
            assert runner is not None
            await asyncio.wait_for(runner, timeout=1.5)
            assert attempts_grace >= 3
        finally:
            await tunnel.aclose()


@pytest.mark.anyio
async def test_open_agent_stub_channel_matrix(caplog: pytest.LogCaptureFixture) -> None:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    # 1. direct mode: skips health probe and yields None.
    direct_shellctl = _FakeShellctlTunnelClient(capabilities=["tunnel_v1"])
    direct_lease = cast(
        RuntimeLease,
        cast(
            object,
            _FakeLease(
                target=AgentStubTunnelTarget(
                    client=cast(ShellctlClientProtocol, cast(object, direct_shellctl)),
                    dial_config=TunnelDialConfig(ws_base_url="ws://127.0.0.1:1"),
                )
            ),
        ),
    )
    async with open_agent_stub_channel(
        channel_mode="direct",
        lease=direct_lease,
        embedded_asgi_app=cast(ASGIApp, app),
        principal_resolver=_default_principal,
        direct_available=True,
    ) as tunnel_id:
        assert tunnel_id is None
    assert direct_shellctl.health_calls == 0

    # 2. auto + old shellctl (no tunnel_v1) + direct_available=True -> warns and falls back to None.
    old_shellctl = _FakeShellctlTunnelClient(capabilities=[])
    old_lease = cast(
        RuntimeLease,
        cast(
            object,
            _FakeLease(
                target=AgentStubTunnelTarget(
                    client=cast(ShellctlClientProtocol, cast(object, old_shellctl)),
                    dial_config=TunnelDialConfig(
                        ws_base_url="ws://127.0.0.1:1",
                        headers={"Authorization": "Bearer super-secret-token"},
                    ),
                )
            ),
        ),
    )
    with caplog.at_level(logging.WARNING, logger="dify_agent.agent_stub.tunnel.channel"):
        async with open_agent_stub_channel(
            channel_mode="auto",
            lease=old_lease,
            embedded_asgi_app=cast(ASGIApp, app),
            principal_resolver=_default_principal,
            direct_available=True,
        ) as tunnel_id:
            assert tunnel_id is None
    assert "tunnel_v1" in caplog.text
    assert "super-secret-token" not in caplog.text

    # 3. auto + old shellctl + direct_available=False -> raises AgentStubTunnelUnavailableError.
    with pytest.raises(AgentStubTunnelUnavailableError, match="direct mode is not configured"):
        async with open_agent_stub_channel(
            channel_mode="auto",
            lease=old_lease,
            embedded_asgi_app=cast(ASGIApp, app),
            principal_resolver=_default_principal,
            direct_available=False,
        ):
            raise AssertionError("unreachable")

    # 4. tunnel + old shellctl -> fail-fast even when direct_available=True.
    with pytest.raises(AgentStubTunnelUnavailableError, match="tunnel_v1"):
        async with open_agent_stub_channel(
            channel_mode="tunnel",
            lease=old_lease,
            embedded_asgi_app=cast(ASGIApp, app),
            principal_resolver=_default_principal,
            direct_available=True,
        ):
            raise AssertionError("unreachable")

    # 5. tunnel + WS handshake failure -> fail-fast AgentStubTunnelConnectError and delete_tunnel.
    ws_fail_shellctl = _FakeShellctlTunnelClient(capabilities=["tunnel_v1"], tunnel_id="tun-ws-fail")
    ws_fail_lease = cast(
        RuntimeLease,
        cast(
            object,
            _FakeLease(
                target=AgentStubTunnelTarget(
                    client=cast(ShellctlClientProtocol, cast(object, ws_fail_shellctl)),
                    dial_config=TunnelDialConfig(ws_base_url="ws://127.0.0.1:1", use_env_proxy=False),
                )
            ),
        ),
    )
    with pytest.raises(AgentStubTunnelConnectError):
        async with open_agent_stub_channel(
            channel_mode="tunnel",
            lease=ws_fail_lease,
            embedded_asgi_app=cast(ASGIApp, app),
            principal_resolver=_default_principal,
            direct_available=True,
        ):
            raise AssertionError("unreachable")
    assert ws_fail_shellctl.deleted_tunnels == ["tun-ws-fail"]

    # 6. auto + WS handshake failure + direct_available=True -> cleans up remote tunnel and falls back to None.
    ws_fail_shellctl.deleted_tunnels.clear()
    async with open_agent_stub_channel(
        channel_mode="auto",
        lease=ws_fail_lease,
        embedded_asgi_app=cast(ASGIApp, app),
        principal_resolver=_default_principal,
        direct_available=True,
    ) as tunnel_id:
        assert tunnel_id is None
    assert ws_fail_shellctl.deleted_tunnels == ["tun-ws-fail"]

    # 7. tunnel mode happy path -> yields tunnel_id and closes tunnel on exit.
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        await ws_done.wait()
        await client.aclose()

    ok_shellctl = _FakeShellctlTunnelClient(capabilities=["tunnel_v1"], tunnel_id="tun-ok")
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ok_lease = cast(
            RuntimeLease,
            cast(
                object,
                _FakeLease(
                    target=AgentStubTunnelTarget(
                        client=cast(ShellctlClientProtocol, cast(object, ok_shellctl)),
                        dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
                    )
                ),
            ),
        )
        async with open_agent_stub_channel(
            channel_mode="tunnel",
            lease=ok_lease,
            embedded_asgi_app=cast(ASGIApp, app),
            principal_resolver=_default_principal,
            direct_available=False,
        ) as tunnel_id:
            assert tunnel_id == "tun-ok"
            ws_done.set()
    assert ok_shellctl.deleted_tunnels == ["tun-ok"]
