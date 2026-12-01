"""Integration tests across shellctl SDK, Agent Stub router, shell, KnowledgeFS, and BindingFileService."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx2 as httpx
import pytest
from shellctl.client import ShellctlClient, ShellctlClientError
from shellctl.shared import CreateTunnelResponse, HealthResponse, RunJobRequest
import websockets
from websockets.asyncio.server import ServerConnection

from dify_agent.adapters.shell.protocols import ShellCommandProtocol, ShellCommandResult, ShellExecutionMode
from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol
from dify_agent.agent_stub.protocol import (
    AGENT_STUB_AUTH_JWE_ENV_VAR,
)
from dify_agent.agent_stub.protocol.agent_stub import AgentStubFileUploadResponse
from dify_agent.agent_stub.server.agent_stub_files import AgentStubFileRequestHandler
from dify_agent.agent_stub.server.router import create_agent_stub_router
from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.tokens.agent_stub import (
    AGENT_STUB_TOKEN_SCOPE_CONNECT,
    AgentStubPrincipal,
)
from dify_agent.agent_stub.tunnel.types import ASGIApp, AgentStubTunnelTarget, TunnelDialConfig
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.protocol import BindingFileDownloadRequest
from dify_agent.runtime_backend import RuntimeLayout, RuntimeLease
from dify_agent.server.binding_files import BindingFileError, BindingFileService
from tests.local.dify_agent.agent_stub.tunnel.test_tunnel import _H2ClientOverWS


@dataclass(slots=True)
class _FakeRuntimeLease:
    commands: ShellCommandProtocol
    layout: RuntimeLayout
    agent_stub_tunnel_target: AgentStubTunnelTarget | None = None


def _execution_context() -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        agent_id="agent-1",
        agent_mode="agent_app",
        invoke_from="service-api",
    )


# ---------------------------------------------------------------------------
# 1. shellctl shared schemas & SDK tunnel operations
# ---------------------------------------------------------------------------


def test_shellctl_tunnel_schemas() -> None:
    assert HealthResponse(status="ok").capabilities == []
    assert HealthResponse(status="ok", capabilities=["tunnel_v1"]).capabilities == ["tunnel_v1"]
    assert CreateTunnelResponse(tunnel_id="tun-1").tunnel_id == "tun-1"
    assert RunJobRequest(script="echo hi").tunnel_id is None
    assert RunJobRequest(script="echo hi", tunnel_id="tun-1").tunnel_id == "tun-1"


@pytest.mark.anyio
async def test_shellctl_client_create_delete_tunnel_and_run_tunnel_id() -> None:
    seen: list[tuple[str, str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.content))
        if request.method == "POST" and request.url.path == "/v1/tunnels":
            return httpx.Response(201, json={"tunnel_id": "tun-abc"})
        if request.method == "DELETE" and request.url.path == "/v1/tunnels/tun-abc":
            return httpx.Response(204)
        if request.method == "DELETE" and request.url.path == "/v1/tunnels/missing":
            return httpx.Response(404, json={"error": {"code": "tunnel_not_found", "message": "not found"}})
        if request.method == "POST" and request.url.path == "/v1/jobs/run":
            body = json.loads(request.content.decode("utf-8"))
            assert body["tunnel_id"] == "tun-abc"
            return httpx.Response(
                200,
                json={
                    "job_id": "job-1",
                    "done": True,
                    "status": "exited",
                    "exit_code": 0,
                    "output_path": "/tmp/out.log",
                    "output": "ok",
                    "offset": 2,
                    "truncated": False,
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url.path}")

    async with ShellctlClient(
        "http://127.0.0.1:5004",
        token="secret",
        transport=httpx.MockTransport(handler),
    ) as client:
        created = await client.create_tunnel()
        assert created == CreateTunnelResponse(tunnel_id="tun-abc")
        result = await client.run("echo hi", tunnel_id="tun-abc")
        assert result.job_id == "job-1"
        await client.delete_tunnel("tun-abc")
        with pytest.raises(ShellctlClientError) as exc_info:
            await client.delete_tunnel("missing")
        assert exc_info.value.status_code == 404
        assert exc_info.value.code == "tunnel_not_found"

    assert [(method, path) for method, path, _ in seen] == [
        ("POST", "/v1/tunnels"),
        ("POST", "/v1/jobs/run"),
        ("DELETE", "/v1/tunnels/tun-abc"),
        ("DELETE", "/v1/tunnels/missing"),
    ]


# ---------------------------------------------------------------------------
# 2. Agent Stub routes trusted ASGI scope principal convergence
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_agent_stub_router_with_no_token_codec_accepts_only_trusted_scope_principal() -> None:
    embedded = FastAPI()
    embedded.include_router(create_agent_stub_router(token_codec=None))

    # Direct HTTP call without trusted scope key is rejected (503 token codec unavailable).
    client = TestClient(embedded)
    resp = client.post(
        "/agent-stub/connections",
        headers={"Authorization": "Bearer forged-token"},
        json={"protocol_version": 1, "argv": ["connect"]},
    )
    assert resp.status_code == 503

    # ASGI call with trusted principal in scope succeeds even with forged/missing Authorization.
    principal = AgentStubPrincipal(
        execution_context=_execution_context(),
        session_id="sess-1",
        scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
        token_id="tunnel:tun-1",
    )
    body_bytes = json.dumps({"protocol_version": 1, "argv": ["connect"]}).encode("utf-8")
    sent_messages: list[dict[str, object]] = []
    body_sent = False

    async def receive() -> dict[str, object]:
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, object]) -> None:
        sent_messages.append(msg)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "2",
        "method": "POST",
        "scheme": "http",
        "path": "/agent-stub/connections",
        "raw_path": b"/agent-stub/connections",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"agent-stub.internal"),
            (b"content-type", b"application/json"),
            (b"authorization", b"Bearer forged-token"),
        ],
        "client": ("127.0.0.1", 0),
        "server": ("agent-stub.internal", 80),
        AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY: principal,
    }
    await embedded(scope, receive, send)
    start = next(m for m in sent_messages if m["type"] == "http.response.start")
    assert start["status"] == 200
    response_body = b"".join(
        cast(bytes, m.get("body", b"")) for m in sent_messages if m["type"] == "http.response.body"
    )
    assert json.loads(response_body)["status"] == "connected"


# ---------------------------------------------------------------------------
# 3. ShellCapability.wrap_run, ShellSession, and KnowledgeFS tunnel lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_binding_file_download_tunnel_only_and_auto_fallback() -> None:
    reference = "dify-file-ref:eyJyZWNvcmRfaWQiOiJ0b29sLTEifQ=="
    events: list[str] = []
    seen_runs: list[tuple[dict[str, str] | None, str | None]] = []
    seen_file_principals: list[AgentStubPrincipal] = []
    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()

    class _FakeFileHandler:
        async def create_upload_request(self, *, principal: AgentStubPrincipal, request: object):
            del request
            seen_file_principals.append(principal)
            return AgentStubFileUploadResponse(upload_url="https://files.example/upload?sig=1")

        async def create_download_request(self, *, principal: AgentStubPrincipal, request: object):
            del principal, request
            raise AssertionError("unexpected download")

    @dataclass(slots=True)
    class _FakeCommands:
        exercise_tunnel: bool = False

        async def run(
            self,
            script: str,
            *,
            cwd: str | None = None,
            env: dict[str, str] | None = None,
            timeout: float,
            mode: ShellExecutionMode = "pty",
            tunnel_id: str | None = None,
        ) -> ShellCommandResult:
            del script, cwd, timeout, mode
            seen_runs.append((env, tunnel_id))
            if self.exercise_tunnel:
                h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
                status, _, body = await h2_client.request(
                    "POST",
                    "/agent-stub/files/upload-request",
                    headers=[("content-type", "application/json")],
                    body=json.dumps({"filename": "out.csv", "mimetype": "text/csv"}).encode(),
                )
                assert status == 200
                assert json.loads(body)["upload_url"] == "https://files.example/upload?sig=1"
            out = json.dumps({"transfer_method": "tool_file", "reference": reference})
            return ShellCommandResult(
                job_id="job-dl",
                status="exited",
                done=True,
                exit_code=0,
                output=out,
                offset=len(out),
                truncated=False,
            )

        async def wait(self, job_id: str, *, offset: int, timeout: float):
            raise AssertionError((job_id, offset, timeout))

        async def read_output(self, job_id: str, *, offset: int):
            raise AssertionError((job_id, offset))

        async def input(self, job_id: str, text: str, *, offset: int, timeout: float):
            raise AssertionError((job_id, text, offset, timeout))

        async def interrupt(self, job_id: str, *, grace_seconds: float):
            raise AssertionError((job_id, grace_seconds))

        async def tail(self, job_id: str):
            raise AssertionError(job_id)

        async def delete(self, job_id: str, *, force: bool = False, grace_seconds: float | None = None) -> None:
            del job_id, force, grace_seconds

    class _FakeShellctl:
        def __init__(self, capabilities: list[str]) -> None:
            self._capabilities = capabilities

        async def health(self) -> HealthResponse:
            return HealthResponse(status="ok", capabilities=list(self._capabilities))

        async def create_tunnel(self) -> CreateTunnelResponse:
            events.append("create_tunnel")
            return CreateTunnelResponse(tunnel_id="tun-dl-1")

        async def delete_tunnel(self, tunnel_id: str) -> None:
            events.append(f"delete_tunnel:{tunnel_id}")

    class _FakeBackend:
        def __init__(self, lease: RuntimeLease) -> None:
            self._lease = lease

        async def acquire(self, binding_ref: str) -> RuntimeLease:
            del binding_ref
            events.append("acquire_lease")
            return self._lease

        async def release(self, lease: RuntimeLease) -> None:
            del lease
            events.append("release_lease")

    embedded = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    embedded.include_router(
        create_agent_stub_router(
            token_codec=None,
            file_request_handler=cast(AgentStubFileRequestHandler, _FakeFileHandler()),
        )
    )

    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    request = BindingFileDownloadRequest(
        backend_binding_ref="binding-1",
        path="reports/out.csv",
        execution_context=_execution_context(),
    )

    # 1. Tunnel-only mode succeeds, serves /files/upload-request with session_id=None,
    # and closes tunnel before releasing the lease.
    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        lease = _FakeRuntimeLease(
            commands=_FakeCommands(exercise_tunnel=True),
            layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
            agent_stub_tunnel_target=AgentStubTunnelTarget(
                client=cast(ShellctlClientProtocol, cast(object, _FakeShellctl(["tunnel_v1"]))),
                dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
            ),
        )
        service = BindingFileService(
            execution_bindings=cast(object, _FakeBackend(lease)),  # pyright: ignore[reportArgumentType]
            agent_stub_api_base_url=None,
            agent_stub_token_factory=None,
            download_command_timeout_seconds=30.0,
            agent_stub_channel_mode="tunnel",
            embedded_agent_stub_app=cast(ASGIApp, embedded),
        )
        resp = await service.download_file(request)
        ws_done.set()

    assert resp.reference == reference
    assert seen_runs[-1] == ({"HOME": "/home/agent"}, "tun-dl-1")
    assert len(seen_file_principals) == 1
    assert seen_file_principals[0].session_id is None
    assert seen_file_principals[0].token_id == "tunnel:tun-dl-1"
    assert events == ["acquire_lease", "create_tunnel", "delete_tunnel:tun-dl-1", "release_lease"]

    # 2. Auto mode falls back to direct JWE when shellctl lacks tunnel_v1.
    fallback_lease = _FakeRuntimeLease(
        commands=_FakeCommands(),
        layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
        agent_stub_tunnel_target=AgentStubTunnelTarget(
            client=cast(ShellctlClientProtocol, cast(object, _FakeShellctl([]))),
            dial_config=TunnelDialConfig(ws_base_url="ws://127.0.0.1:1"),
        ),
    )
    fallback_service = BindingFileService(
        execution_bindings=cast(object, _FakeBackend(fallback_lease)),  # pyright: ignore[reportArgumentType]
        agent_stub_api_base_url="https://stub.example/agent-stub",
        agent_stub_token_factory=lambda ctx, *, session_id: "direct-jwe-secret",
        download_command_timeout_seconds=30.0,
        agent_stub_channel_mode="auto",
        embedded_agent_stub_app=cast(ASGIApp, embedded),
    )
    fallback_resp = await fallback_service.download_file(request)
    assert fallback_resp.reference == reference
    assert seen_runs[-1][1] is None
    assert seen_runs[-1][0] is not None
    assert seen_runs[-1][0][AGENT_STUB_AUTH_JWE_ENV_VAR] == "direct-jwe-secret"

    # 3. Tunnel mode fails fast against legacy shellctl (no tunnel_v1) even when direct config exists,
    # runs zero upload commands, and still releases the runtime lease.
    events.clear()
    runs_before_failfast = len(seen_runs)
    strict_tunnel_service = BindingFileService(
        execution_bindings=cast(object, _FakeBackend(fallback_lease)),  # pyright: ignore[reportArgumentType]
        agent_stub_api_base_url="https://stub.example/agent-stub",
        agent_stub_token_factory=lambda ctx, *, session_id: "direct-jwe-secret",
        download_command_timeout_seconds=30.0,
        agent_stub_channel_mode="tunnel",
        embedded_agent_stub_app=cast(ASGIApp, embedded),
    )
    with pytest.raises(BindingFileError) as failfast_exc:
        await strict_tunnel_service.download_file(request)
    assert failfast_exc.value.status_code == 502
    assert failfast_exc.value.code == "binding_unavailable"
    assert len(seen_runs) == runs_before_failfast
    assert events == ["acquire_lease", "release_lease"]

    # 4. Tunnel mode with embedded_agent_stub_app=None fails with 503 BEFORE acquiring a lease
    # even when legacy direct URL + token_factory are configured.
    events.clear()
    tunnel_no_embedded = BindingFileService(
        execution_bindings=cast(object, _FakeBackend(fallback_lease)),  # pyright: ignore[reportArgumentType]
        agent_stub_api_base_url="https://stub.example/agent-stub",
        agent_stub_token_factory=lambda ctx, *, session_id: "direct-jwe-secret",
        download_command_timeout_seconds=30.0,
        agent_stub_channel_mode="tunnel",
        embedded_agent_stub_app=None,
    )
    with pytest.raises(BindingFileError) as masked_exc:
        await tunnel_no_embedded.download_file(request)
    assert masked_exc.value.status_code == 503
    assert masked_exc.value.code == "agent_stub_upload_unavailable"
    assert events == []

    # 5. Direct mode without URL/token_factory -> 503 agent_stub_upload_unavailable.
    unconfigured = BindingFileService(
        execution_bindings=cast(object, _FakeBackend(fallback_lease)),  # pyright: ignore[reportArgumentType]
        agent_stub_api_base_url=None,
        agent_stub_token_factory=None,
        download_command_timeout_seconds=30.0,
        agent_stub_channel_mode="direct",
        embedded_agent_stub_app=cast(ASGIApp, embedded),
    )
    with pytest.raises(BindingFileError) as exc_info:
        await unconfigured.download_file(request)
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "agent_stub_upload_unavailable"
