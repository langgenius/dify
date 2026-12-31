"""Contract tests for difyctl reverse-tunnel proxy, path safety, and ShellLayer integration."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI

from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.routes.difyctl import create_difyctl_router
from dify_agent.agent_stub.server.tokens.agent_stub import (
    AGENT_STUB_TOKEN_SCOPE_CONNECT,
    AgentStubPrincipal,
)
from dify_agent.agent_stub.tunnel.server import (
    AgentStubTunnelClient,
    _is_safe_agent_stub_path,
    _parse_and_validate_request_headers,
)
from dify_agent.agent_stub.tunnel.types import AgentStubTunnelTarget, TunnelDialConfig
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.shell.configs import DifyShellLayerConfig
from dify_agent.layers.shell.layer import (
    ShellSession,
    _shell_config_env,
    _shell_config_export_lines,
)
from dify_agent.runtime.context import Deps, RunResources, Services
from dify_agent.runtime_backend import RuntimeLayout, RuntimeLease
from tests.local.dify_agent.shell_support import FakeCommands


class _ChunkStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


@dataclass(slots=True)
class _FakeLease:
    commands: FakeCommands
    layout: RuntimeLayout


def _execution_context(
    *,
    user_from: str = "account",
    tenant_id: str = "tenant-1",
    trace_id: str | None = "trace-abc",
) -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig(
        tenant_id=tenant_id,
        user_id="user-1",
        user_from=cast(Any, user_from),
        agent_id="agent-1",
        agent_mode="agent_app",
        invoke_from="service-api",
        trace_id=trace_id,
    )


def _principal(
    *,
    difyctl_token: str | None = "pat_secret_1234",
    user_from: str = "account",
    trace_id: str | None = "trace-abc",
) -> AgentStubPrincipal:
    return AgentStubPrincipal(
        execution_context=_execution_context(user_from=user_from, trace_id=trace_id),
        session_id=None,
        scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
        token_id="tunnel:tun-1",
        difyctl_token=difyctl_token,
    )


def _build_difyctl_app(
    upstream_transport: httpx.AsyncBaseTransport,
    *,
    trusted_principal: AgentStubPrincipal | None,
) -> tuple[FastAPI, httpx.AsyncClient]:
    upstream_client = httpx.AsyncClient(transport=upstream_transport)
    app = FastAPI()

    @app.middleware("http")
    async def inject_principal(request: Any, call_next: Any) -> Any:
        if trusted_principal is not None:
            request.scope[AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY] = trusted_principal
        return await call_next(request)

    app.include_router(
        create_difyctl_router(
            inner_api_url="http://dify-api.internal:5001",
            get_http_client=lambda: upstream_client,
        )
    )
    return app, upstream_client


@pytest.mark.anyio
async def test_difyctl_requires_trusted_principal() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(200))
    app, upstream = _build_difyctl_app(transport, trusted_principal=None)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/difyctl/openapi/v1/_catalog")
        assert resp.status_code == 503
    finally:
        await upstream.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("metadata_path", ["_catalog", "_version"])
async def test_difyctl_public_metadata_passthrough_without_pat(metadata_path: str) -> None:
    captured: list[httpx.Request] = []
    streams: list[_ChunkStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        stream = _ChunkStream([b'{"version":', b'"1.0"}'])
        streams.append(stream)
        return httpx.Response(
            200,
            stream=stream,
            headers={
                "Content-Type": "application/json",
                "X-Dify-Catalog": "fp-abc",
            },
        )

    app, upstream = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token=None),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get(
                f"/difyctl/openapi/v1/{metadata_path}?v=1",
                headers={
                    "Accept": "application/json",
                    "X-Dify-Catalog": "fp-old",
                    "Cookie": "session=secret",
                    "X-Inner-Api-Key": "leak",
                },
            )
        assert resp.status_code == 200
        assert resp.json() == {"version": "1.0"}
        assert resp.headers["x-dify-catalog"] == "fp-abc"
        assert streams[0].closed is True
        assert len(captured) == 1
        req = captured[0]
        assert str(req.url) == f"http://dify-api.internal:5001/openapi/v1/{metadata_path}?v=1"
        assert "authorization" not in req.headers
        assert "cookie" not in req.headers
        assert "x-inner-api-key" not in req.headers
        assert req.headers["x-dify-catalog"] == "fp-old"
    finally:
        await upstream.aclose()


@pytest.mark.anyio
async def test_difyctl_rejects_missing_pat_and_device_oauth() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    # 1. Missing PAT on protected route -> 403
    app_no_pat, upstream1 = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token=None),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_no_pat), base_url="http://test") as client:
            resp = await client.get("/difyctl/openapi/v1/workspaces")
        assert resp.status_code == 403
        assert "Personal Access Token" in resp.json()["detail"]
        assert not called
    finally:
        await upstream1.aclose()

    # 1b. Non-GET on public metadata path without PAT -> 403
    app_post_pub, upstream_post_pub = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token=None),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_post_pub), base_url="http://test") as client:
            resp = await client.post("/difyctl/openapi/v1/_catalog")
        assert resp.status_code == 403
        assert not called
    finally:
        await upstream_post_pub.aclose()

    # 2. Device OAuth path (including double-slash variants) and invalid empty segments blocked -> 403
    app_with_pat, upstream2 = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token="pat_valid"),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_with_pat), base_url="http://test") as client:
            for blocked in (
                "oauth/device",
                "oauth/device/code",
                "/oauth/device/code",
                "oauth//device/code",
                "/workspaces",
                "workspaces//list",
                "/_catalog",
            ):
                resp = await client.post(f"/difyctl/openapi/v1/{blocked}")
                assert resp.status_code == 403, f"expected 403 for {blocked!r}, got {resp.status_code}"
        assert not called
    finally:
        await upstream2.aclose()


@pytest.mark.anyio
async def test_difyctl_maps_upstream_http_error_to_502() -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("upstream unreachable", request=request)

    app, upstream = _build_difyctl_app(
        httpx.MockTransport(failing_handler),
        trusted_principal=_principal(difyctl_token="pat_valid"),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/difyctl/openapi/v1/workspaces")
        assert resp.status_code == 502
        assert "Failed to forward difyctl request" in resp.json()["detail"]
    finally:
        await upstream.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("user_from", ["account", "end-user"])
async def test_difyctl_forwards_protected_request_with_header_allowlist_and_pat(user_from: str) -> None:
    captured: list[httpx.Request] = []
    streams: list[_ChunkStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        stream = _ChunkStream([b"data: hello\n\n", b"data: world\n\n"])
        streams.append(stream)
        return httpx.Response(
            201,
            stream=stream,
            headers={
                "Content-Type": "text/event-stream",
                "Content-Disposition": 'inline; filename="out.txt"',
            },
        )

    app, upstream = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token="pat_live_9876", user_from=user_from, trace_id="trace-xyz"),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/difyctl/openapi/v1/workspaces/ws-1/apps?mode=chat",
                content=b'{"name":"demo"}',
                headers={
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                    "X-Dify-Stream-Result": "1",
                    "X-Dify-Job-Wait-Seconds": "30",
                    "X-Dify-File-Result": "inline",
                    "Idempotency-Key": "idem-1",
                    "Authorization": "Bearer forged-inbound",
                    "X-Evil-Header": "drop-me",
                    "Cookie": "a=b",
                },
            )
        assert resp.status_code == 201
        assert resp.content == b"data: hello\n\ndata: world\n\n"
        assert resp.headers["content-type"] == "text/event-stream"
        assert resp.headers["content-disposition"] == 'inline; filename="out.txt"'
        assert streams[0].closed is True

        assert len(captured) == 1
        req = captured[0]
        assert req.method == "POST"
        assert str(req.url) == "http://dify-api.internal:5001/openapi/v1/workspaces/ws-1/apps?mode=chat"
        assert req.content == b'{"name":"demo"}'
        assert req.headers["authorization"] == "Bearer pat_live_9876"
        assert req.headers["x-trace-id"] == "trace-xyz"
        assert req.headers["content-type"] == "application/json"
        assert req.headers["accept"] == "text/event-stream"
        assert req.headers["x-dify-stream-result"] == "1"
        assert req.headers["x-dify-job-wait-seconds"] == "30"
        assert req.headers["x-dify-file-result"] == "inline"
        assert req.headers["idempotency-key"] == "idem-1"
        assert "x-evil-header" not in req.headers
        assert "cookie" not in req.headers
    finally:
        await upstream.aclose()


def test_tunnel_path_allowlist_and_principal_replace() -> None:
    assert _is_safe_agent_stub_path("/agent-stub/connections")
    assert _is_safe_agent_stub_path("/difyctl/openapi/v1/_catalog")
    assert _is_safe_agent_stub_path("/difyctl/openapi/v1/workspaces/ws-1/apps")
    assert not _is_safe_agent_stub_path("/difyctl/../agent-stub/connections")
    assert not _is_safe_agent_stub_path("/other/openapi/v1/_catalog")

    parsed = _parse_and_validate_request_headers(
        [
            (b":method", b"GET"),
            (b":path", b"/difyctl/openapi/v1/_catalog?v=1"),
            (b"authorization", b"Bearer should-be-stripped"),
            (b"accept", b"application/json"),
        ]
    )
    assert parsed is not None
    method, raw_path, decoded_path, query_string, sanitized = parsed
    assert (method, raw_path, decoded_path, query_string) == (
        "GET",
        "/difyctl/openapi/v1/_catalog",
        "/difyctl/openapi/v1/_catalog",
        "v=1",
    )
    assert all(k != b"authorization" for k, _ in sanitized)

    # Traversal via double-encoding rejected
    assert (
        _parse_and_validate_request_headers(
            [
                (b":method", b"GET"),
                (b":path", b"/difyctl/%252e%252e/secret"),
            ]
        )
        is None
    )

    # _resolve_stream_principal preserves difyctl_token via dataclasses.replace
    principal = AgentStubPrincipal(
        execution_context=_execution_context(),
        session_id="sess-1",
        scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
        token_id="",
        difyctl_token="pat_preserved_value",
    )
    assert "pat_preserved_value" not in repr(principal)
    client = AgentStubTunnelClient(
        target=AgentStubTunnelTarget(
            client=cast(Any, object()),
            dial_config=TunnelDialConfig(ws_base_url="ws://127.0.0.1:5004", headers={}),
        ),
        asgi_app=cast(Any, object()),
        principal_resolver=lambda: principal,
    )
    client._tunnel_id = "tun-99"
    resolved = client._resolve_stream_principal()
    assert resolved.token_id == "tunnel:tun-99"
    assert resolved.difyctl_token == "pat_preserved_value"
    assert resolved.session_id == "sess-1"


def test_shell_layer_env_isolation_and_conditional_difyctl_prompt() -> None:
    cfg = DifyShellLayerConfig(difyctl_token="pat_must_never_leak")
    assert "pat_must_never_leak" not in repr(cfg)
    assert _shell_config_env(cfg) == {}
    assert _shell_config_export_lines(cfg) == []

    def _make_session(*, difyctl_token: str | None, user_from: str = "end-user") -> ShellSession:
        lease = cast(
            RuntimeLease,
            _FakeLease(
                commands=FakeCommands(),
                layout=RuntimeLayout(home_dir="/home/dify", workspace_dir="/workspace"),
            ),
        )
        deps = Deps(
            services=Services(
                plugin_daemon_http_client=cast(Any, object()),
                dify_api_http_client=cast(Any, object()),
                plugin_daemon_url="http://plugin",
                plugin_daemon_api_key="key",
                inner_api_url="http://api",
                inner_api_key="inner",
                agent_stub_channel_mode="tunnel",
            ),
            run_id="run-1",
            resources=RunResources(leases={"runtime": lease}),
            layers={
                "shell": {
                    "config": DifyShellLayerConfig(difyctl_token=difyctl_token).model_dump(mode="json"),
                    "state": {},
                },
                "execution_context": {
                    "config": _execution_context(user_from=user_from, tenant_id="ws-tenant-7").model_dump(mode="json"),
                    "state": {},
                },
            },
        )
        return ShellSession("shell", deps)

    # 1. With token + active tunnel -> prompt includes Dify CLI guidance; env has DIFY_AGENT_WORKSPACE_ID only
    session = _make_session(difyctl_token="pat_secret_abc", user_from="end-user")
    session.agent_stub_tunnel_id = "tun-active"
    env = session._build_shell_command_env(include_agent_stub_env=False)
    assert env["DIFY_AGENT_WORKSPACE_ID"] == "ws-tenant-7"
    assert "DIFY_WORKSPACE_ID" not in env
    assert "pat_secret_abc" not in str(env)

    prompt = session.build_prefix_prompt()
    assert "Dify CLI (difyctl):" in prompt
    assert "dify-agent difyctl" in prompt
    assert "/usr/local/share/dify-agent/skills/difyctl/SKILL.md" in prompt

    # 2. With token but NO active tunnel (direct mode) -> zero difyctl prompt injection
    session.agent_stub_tunnel_id = None
    assert "Dify CLI (difyctl):" not in session.build_prefix_prompt()

    # 3. With active tunnel but NO token -> zero difyctl prompt injection
    session_no_tok = _make_session(difyctl_token=None, user_from="account")
    session_no_tok.agent_stub_tunnel_id = "tun-active"
    assert "Dify CLI (difyctl):" not in session_no_tok.build_prefix_prompt()
    env_acc = session_no_tok._build_shell_command_env(include_agent_stub_env=False)
    assert env_acc["DIFY_AGENT_WORKSPACE_ID"] == "ws-tenant-7"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "encoded_path",
    [
        "oauth/device/code",
        "oauth%2Fdevice%2Fcode",
        "oauth%2fdevice%2fcode",
        "oauth%252Fdevice%252Fcode",
        "oauth%252fdevice%252fcode",
        "oauth%25252Fdevice%25252Fcode",
        "oauth%2525252Fdevice%2525252Fcode",
        "%2Foauth%2Fdevice%2Fcode",
        "%252Foauth%252Fdevice%252Fcode",
        "oauth%255Cdevice",  # encoded backslash separator
        "%252e%252e%252fsecret",  # double-encoded traversal
    ],
)
async def test_difyctl_rejects_encoded_device_oauth_variants(encoded_path: str) -> None:
    """Encoded separators must not bypass the device OAuth blocklist.

    Regression for double-percent-encoded ``oauth/device`` paths that resolved
    past ``_is_blocked_device_oauth_path`` and ``_has_invalid_subpath``.
    """
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    app, upstream = _build_difyctl_app(
        httpx.MockTransport(handler),
        trusted_principal=_principal(difyctl_token="pat_secret_1234"),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(f"/difyctl/openapi/v1/{encoded_path}")
        assert resp.status_code == 403, f"expected 403 for {encoded_path!r}, got {resp.status_code}"
        assert not called
    finally:
        await upstream.aclose()


def test_fully_unquote_path_unwraps_nested_escapes() -> None:
    from dify_agent.agent_stub.server.routes.difyctl import _fully_unquote_path

    assert _fully_unquote_path("oauth/device") == "oauth/device"
    assert _fully_unquote_path("oauth%2Fdevice") == "oauth/device"
    assert _fully_unquote_path("oauth%252Fdevice") == "oauth/device"
    assert _fully_unquote_path("oauth%25252Fdevice") == "oauth/device"
