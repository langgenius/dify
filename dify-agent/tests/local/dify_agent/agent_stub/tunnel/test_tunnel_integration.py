"""Integration tests across shellctl SDK, Agent Stub router, shell, KnowledgeFS, and BindingFileService."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from dataclasses import dataclass
import json
from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx2 as httpx
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
import pytest
from shellctl.client import ShellctlClient, ShellctlClientError
from shellctl.shared import CreateTunnelResponse, HealthResponse, RunJobRequest
import websockets
from websockets.asyncio.server import ServerConnection

from dify_agent.adapters.shell.protocols import ShellCommandProtocol, ShellCommandResult, ShellExecutionMode
from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol
from dify_agent.agent_stub.protocol import (
    AGENT_STUB_API_BASE_URL_ENV_VAR,
    AGENT_STUB_AUTH_JWE_ENV_VAR,
)
from dify_agent.agent_stub.protocol.agent_stub import AgentStubFileUploadResponse
from dify_agent.agent_stub.server.agent_stub_files import AgentStubFileRequestHandler
import httpx as std_httpx
from dify_agent.agent_stub.server.router import create_agent_stub_router
from dify_agent.agent_stub.server.routes.difyctl import create_difyctl_router
from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.tokens.agent_stub import (
    AGENT_STUB_TOKEN_SCOPE_CONNECT,
    AgentStubPrincipal,
)
from dify_agent.agent_stub.tunnel.types import ASGIApp, AgentStubTunnelTarget, TunnelDialConfig
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.knowledge_fs.configs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.knowledge_fs.layer import Capability as KnowledgeFsCapability
from dify_agent.layers.knowledge_fs.session import KnowledgeFsSession
from dify_agent.layers.shell.configs import DifyShellLayerConfig
from dify_agent.layers.shell.layer import Capability as ShellCapability, ShellSession, State as ShellState
from dify_agent.protocol import BindingFileDownloadRequest
from dify_agent.protocol.knowledge_fs import (
    KnowledgeFsBinding,
    KnowledgeFsCommand,
    KnowledgeFsCommandResult,
    KnowledgeFsError,
)
from dify_agent.runtime.context import Deps, Services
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
async def test_shell_capability_tunnel_lifecycle_env_isolation_and_teardown_order() -> None:
    events: list[str] = []
    run_calls: list[tuple[str, dict[str, str] | None, str | None]] = []
    seen_knowledge_principals: list[AgentStubPrincipal] = []

    class FakeCommands:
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
            del cwd, timeout, mode
            run_calls.append((script, env, tunnel_id))
            return ShellCommandResult(
                job_id=f"job-{len(run_calls)}",
                status="exited",
                done=True,
                exit_code=0,
                output="ok\n",
                offset=3,
                truncated=False,
            )

        async def wait(self, job_id: str, *, offset: int, timeout: float) -> ShellCommandResult:
            raise AssertionError((job_id, offset, timeout))

        async def read_output(self, job_id: str, *, offset: int) -> ShellCommandResult:
            raise AssertionError((job_id, offset))

        async def input(self, job_id: str, text: str, *, offset: int, timeout: float) -> ShellCommandResult:
            raise AssertionError((job_id, text, offset, timeout))

        async def interrupt(self, job_id: str, *, grace_seconds: float):
            raise AssertionError((job_id, grace_seconds))

        async def tail(self, job_id: str) -> ShellCommandResult:
            raise AssertionError(job_id)

        async def delete(self, job_id: str, *, force: bool = False, grace_seconds: float | None = None) -> None:
            del force, grace_seconds
            events.append(f"delete_job:{job_id}")

    class FakeShellctlClient:
        async def health(self) -> HealthResponse:
            return HealthResponse(status="ok", capabilities=["tunnel_v1"])

        async def create_tunnel(self) -> CreateTunnelResponse:
            events.append("create_tunnel")
            return CreateTunnelResponse(tunnel_id="tun-shell-1")

        async def delete_tunnel(self, tunnel_id: str) -> None:
            events.append(f"delete_tunnel:{tunnel_id}")

    class FakeKnowledgeHandler:
        async def execute(
            self,
            principal: AgentStubPrincipal,
            command: KnowledgeFsCommand,
            is_disconnected: Callable[[], Awaitable[bool]],
        ) -> KnowledgeFsCommandResult:
            del is_disconnected
            seen_knowledge_principals.append(principal)
            return KnowledgeFsCommandResult(
                command_id=command.command_id,
                command=command.command,
                status="ok",
                data={"session_id": principal.session_id, "token_id": principal.token_id},
            )

    embedded = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    embedded.include_router(
        create_agent_stub_router(
            token_codec=None,
            knowledge_request_handler=cast(object, FakeKnowledgeHandler()),
        )
    )

    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        lease = _FakeRuntimeLease(
            commands=FakeCommands(),
            layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
            agent_stub_tunnel_target=AgentStubTunnelTarget(
                client=cast(ShellctlClientProtocol, cast(object, FakeShellctlClient())),
                dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
            ),
        )
        async with httpx.AsyncClient() as http_client:
            deps = Deps(
                layers={
                    "execution_context": {
                        "config": _execution_context().model_dump(mode="json"),
                        "state": {},
                    },
                    "shell": {
                        "config": DifyShellLayerConfig(execution_context="execution_context").model_dump(mode="json"),
                        "state": ShellState().model_dump(mode="json"),
                    },
                },
                services=Services(
                    plugin_daemon_http_client=http_client,
                    dify_api_http_client=http_client,
                    agent_stub_channel_mode="tunnel",
                    embedded_agent_stub_app=cast(ASGIApp, embedded),
                    agent_stub_api_base_url=None,
                    agent_stub_token_factory=None,
                ),
                run_id="run-1",
            )
            deps.resources.leases["runtime"] = lease
            ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
            cap = ShellCapability("shell")

            async def handler() -> object:
                session = deps.resources.shells["shell"]
                assert session.agent_stub_tunnel_id == "tun-shell-1"
                assert session.has_agent_stub_channel is True

                # 1. User shell_run passes tunnel_id and injects NO Agent Stub env vars or JWE.
                await session._tool_run("dify-agent connect")
                # 2. Remote script with inject_agent_stub_env=True passes tunnel_id and no JWE.
                await session.run_remote_script("dify-agent knowledge spaces", inject_agent_stub_env=True)
                # 3. Internal script with inject_agent_stub_env=False passes tunnel_id=None.
                await session.run_remote_script("echo internal", inject_agent_stub_env=False)

                # 4. Live traffic over the negotiated tunnel reaches embedded FastAPI app
                # and dynamically reflects session.agent_stub_session_id mutations.
                h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
                status, _, body = await h2_client.request(
                    "POST",
                    "/agent-stub/connections",
                    headers=[("content-type", "application/json")],
                    body=json.dumps({"protocol_version": 1, "argv": ["connect"]}).encode(),
                )
                assert status == 200
                assert json.loads(body)["status"] == "connected"

                cmd_body = json.dumps(
                    {"version": 1, "command_id": "11111111-1111-4111-8111-111111111111", "command": "spaces"}
                ).encode()
                for expected_session_id in (None, "kfs-live-1", None):
                    session.agent_stub_session_id = expected_session_id
                    status, _, body = await h2_client.request(
                        "POST",
                        "/agent-stub/knowledge/commands",
                        headers=[("content-type", "application/json")],
                        body=cmd_body,
                    )
                    assert status == 200
                    assert json.loads(body)["data"] == {
                        "session_id": expected_session_id,
                        "token_id": "tunnel:tun-shell-1",
                    }

                ws_done.set()
                return "done"

            result = await cap.wrap_run(ctx, handler=handler)  # pyright: ignore[reportArgumentType]
            assert result == "done"

    assert [p.session_id for p in seen_knowledge_principals] == [None, "kfs-live-1", None]
    assert [p.token_id for p in seen_knowledge_principals] == [
        "tunnel:tun-shell-1",
        "tunnel:tun-shell-1",
        "tunnel:tun-shell-1",
    ]

    # Verify env isolation & tunnel_id routing.
    assert run_calls[0][2] == "tun-shell-1"
    assert run_calls[0][1] is not None
    assert AGENT_STUB_API_BASE_URL_ENV_VAR not in run_calls[0][1]
    assert AGENT_STUB_AUTH_JWE_ENV_VAR not in run_calls[0][1]
    assert run_calls[1][2] == "tun-shell-1"
    assert run_calls[1][1] is not None
    assert AGENT_STUB_API_BASE_URL_ENV_VAR not in run_calls[1][1]
    assert AGENT_STUB_AUTH_JWE_ENV_VAR not in run_calls[1][1]
    assert run_calls[2][2] is None

    # Teardown ordering inside ShellCapability.wrap_run: ephemeral remote scripts delete on return,
    # then tracked interactive job-1 deletes BEFORE closing the reverse tunnel.
    assert events == [
        "create_tunnel",
        "delete_job:job-2",
        "delete_job:job-3",
        "delete_job:job-1",
        "delete_tunnel:tun-shell-1",
    ]


@pytest.mark.anyio
async def test_shell_capability_wrap_run_binds_difyctl_token_over_reverse_tunnel() -> None:
    """Verify ShellCapability.wrap_run binds difyctl_token in tunnel server memory only."""
    captured_upstream: list[std_httpx.Request] = []
    run_calls: list[tuple[str, dict[str, str] | None, str | None]] = []
    difyctl_secret = "pat_wrap_run_memory_only_secret"

    class _JsonStream(std_httpx.AsyncByteStream):
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        async def __aiter__(self):
            yield self._payload

        async def aclose(self) -> None:
            return None

    def upstream_handler(request: std_httpx.Request) -> std_httpx.Response:
        captured_upstream.append(request)
        return std_httpx.Response(
            200,
            headers={"Content-Type": "application/json"},
            stream=_JsonStream(b'{"workspaces":[{"id":"tenant-1"}]}'),
        )

    upstream_http = std_httpx.AsyncClient(transport=std_httpx.MockTransport(upstream_handler))
    embedded = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    embedded.include_router(create_agent_stub_router(token_codec=None))
    embedded.include_router(
        create_difyctl_router(
            inner_api_url="http://dify-api.internal:5001",
            get_http_client=lambda: upstream_http,
        )
    )

    class FakeCommands:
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
            del cwd, timeout, mode
            run_calls.append((script, dict(env) if env is not None else None, tunnel_id))
            return ShellCommandResult(
                job_id=f"job-difyctl-{len(run_calls)}",
                status="exited",
                done=True,
                exit_code=0,
                output="ok\n",
                offset=3,
                truncated=False,
            )

        async def wait(self, job_id: str, *, offset: int, timeout: float) -> ShellCommandResult:
            raise AssertionError((job_id, offset, timeout))

        async def read_output(self, job_id: str, *, offset: int) -> ShellCommandResult:
            raise AssertionError((job_id, offset))

        async def input(self, job_id: str, text: str, *, offset: int, timeout: float) -> ShellCommandResult:
            raise AssertionError((job_id, text, offset, timeout))

        async def interrupt(self, job_id: str, *, grace_seconds: float):
            raise AssertionError((job_id, grace_seconds))

        async def tail(self, job_id: str) -> ShellCommandResult:
            raise AssertionError(job_id)

        async def delete(self, job_id: str, *, force: bool = False, grace_seconds: float | None = None) -> None:
            del job_id, force, grace_seconds

    class FakeShellctlClient:
        async def health(self) -> HealthResponse:
            return HealthResponse(status="ok", capabilities=["tunnel_v1"])

        async def create_tunnel(self) -> CreateTunnelResponse:
            return CreateTunnelResponse(tunnel_id="tun-difyctl-1")

        async def delete_tunnel(self, tunnel_id: str) -> None:
            del tunnel_id

    h2_client_ready: asyncio.Future[_H2ClientOverWS] = asyncio.get_running_loop().create_future()
    ws_done = asyncio.Event()

    async def ws_handler(ws: ServerConnection) -> None:
        client = _H2ClientOverWS(ws)
        await client.start()
        if not h2_client_ready.done():
            h2_client_ready.set_result(client)
        await ws_done.wait()
        await client.aclose()

    try:
        async with websockets.serve(ws_handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            lease = _FakeRuntimeLease(
                commands=FakeCommands(),
                layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
                agent_stub_tunnel_target=AgentStubTunnelTarget(
                    client=cast(ShellctlClientProtocol, cast(object, FakeShellctlClient())),
                    dial_config=TunnelDialConfig(ws_base_url=f"ws://127.0.0.1:{port}", use_env_proxy=False),
                ),
            )
            async with httpx.AsyncClient() as http_client:
                deps = Deps(
                    layers={
                        "execution_context": {
                            "config": _execution_context().model_dump(mode="json"),
                            "state": {},
                        },
                        "shell": {
                            "config": DifyShellLayerConfig(
                                execution_context="execution_context",
                                difyctl_token=difyctl_secret,
                            ).model_dump(mode="json"),
                            "state": ShellState().model_dump(mode="json"),
                        },
                    },
                    services=Services(
                        plugin_daemon_http_client=http_client,
                        dify_api_http_client=http_client,
                        agent_stub_channel_mode="tunnel",
                        embedded_agent_stub_app=cast(ASGIApp, embedded),
                        agent_stub_api_base_url=None,
                        agent_stub_token_factory=None,
                    ),
                    run_id="run-difyctl-1",
                )
                deps.resources.leases["runtime"] = lease
                ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
                cap = ShellCapability("shell")

                async def handler() -> object:
                    try:
                        session = deps.resources.shells["shell"]
                        await session._tool_run("dify-agent difyctl list workspaces")

                        h2_client = await asyncio.wait_for(h2_client_ready, timeout=5.0)
                        status, _, body = await h2_client.request(
                            "GET",
                            "/difyctl/openapi/v1/workspaces",
                            headers=[("accept", "application/json")],
                        )
                        assert status == 200
                        assert json.loads(body) == {"workspaces": [{"id": "tenant-1"}]}
                        return "ok"
                    finally:
                        ws_done.set()

                result = await cap.wrap_run(ctx, handler=handler)  # pyright: ignore[reportArgumentType]
                assert result == "ok"
    finally:
        await upstream_http.aclose()

    assert len(captured_upstream) == 1
    assert str(captured_upstream[0].url) == "http://dify-api.internal:5001/openapi/v1/workspaces"
    assert captured_upstream[0].headers["authorization"] == f"Bearer {difyctl_secret}"
    assert run_calls and all(
        difyctl_secret not in script
        and difyctl_secret not in (env or {}).values()
        and "DIFY_TOKEN" not in (env or {})
        for script, env, _tunnel_id in run_calls
    )


@pytest.mark.anyio
async def test_knowledge_fs_start_and_tunnel_mode_masking() -> None:
    created_sessions: list[str] = []
    closed_sessions: list[str] = []
    probe_runs: list[tuple[str, dict[str, str] | None, str | None]] = []

    class FakeKnowledgeSessionStore:
        async def create(
            self,
            *,
            run_id: str,
            execution_context: DifyExecutionContextLayerConfig,
            bindings: list[KnowledgeFsBinding],
            agent_supports_vision: bool,
            resume_budget_id: str | None = None,
        ) -> KnowledgeFsSession:
            del resume_budget_id
            session = KnowledgeFsSession(
                id="kfs-sess-1",
                budget_id="11111111-1111-4111-8111-111111111111",
                run_id=run_id,
                execution_context=execution_context,
                bindings=bindings,
                agent_supports_vision=agent_supports_vision,
            )
            created_sessions.append(session.id)
            return session

        async def begin_investigation(self, session: KnowledgeFsSession, query: str) -> None:
            del session, query

        async def refresh(self, session: KnowledgeFsSession) -> None:
            del session

        async def close(self, session: KnowledgeFsSession) -> None:
            closed_sessions.append(session.id)

    class FakeProbeCommands:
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
            del cwd, timeout, mode
            probe_runs.append((script, env, tunnel_id))
            if "--protocol-version" in script:
                out = "1\n"
            elif "knowledge spaces" in script:
                out = KnowledgeFsCommandResult(
                    command_id="22222222-2222-4222-8222-222222222222",
                    command="spaces",
                    status="ok",
                    data={"spaces": []},
                ).model_dump_json()
            else:
                raise AssertionError(f"unexpected script: {script}")
            return ShellCommandResult(
                job_id=f"job-kfs-{len(probe_runs)}",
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

    def _build_deps(
        http_client: httpx.AsyncClient,
        *,
        channel_mode: str,
        api_base_url: str | None,
        token_factory: object | None,
    ) -> Deps:
        deps = Deps(
            layers={
                "execution_context": {
                    "config": _execution_context().model_dump(mode="json"),
                    "state": {},
                },
                "shell": {
                    "config": DifyShellLayerConfig(execution_context="execution_context").model_dump(mode="json"),
                    "state": ShellState().model_dump(mode="json"),
                },
                "knowledge_fs": {
                    "config": DifyKnowledgeFsLayerConfig(
                        execution_context="execution_context",
                        shell="shell",
                        spaces=[
                            KnowledgeFsBinding(
                                id="kb-1",
                                control_space_id="11111111-1111-4111-8111-111111111111",
                                name="Docs",
                            )
                        ],
                    ).model_dump(mode="json"),
                    "state": {},
                },
            },
            services=Services(
                plugin_daemon_http_client=http_client,
                dify_api_http_client=http_client,
                agent_stub_channel_mode=channel_mode,  # type: ignore[arg-type]
                agent_stub_api_base_url=api_base_url,
                agent_stub_token_factory=cast(object, token_factory),  # pyright: ignore[reportArgumentType]
                knowledge_session_store=cast(object, FakeKnowledgeSessionStore()),  # pyright: ignore[reportArgumentType]
            ),
            run_id="run-kfs",
        )
        lease = _FakeRuntimeLease(
            commands=FakeProbeCommands(),
            layout=RuntimeLayout(home_dir="/home/agent", workspace_dir="/workspace"),
            agent_stub_tunnel_target=None,
        )
        deps.resources.leases["runtime"] = lease
        return deps

    async with httpx.AsyncClient() as http_client:
        # 1. Without tunnel or direct config -> KNOWLEDGE_STUB_UNAVAILABLE.
        deps = _build_deps(http_client, channel_mode="auto", api_base_url=None, token_factory=None)
        shell = ShellSession("shell", deps)
        deps.resources.shells["shell"] = shell
        cap = KnowledgeFsCapability("knowledge_fs")
        assert shell.has_agent_stub_channel is False
        with pytest.raises(KnowledgeFsError) as exc_info:
            await cap._start(deps, query="test")
        assert exc_info.value.code == "KNOWLEDGE_STUB_UNAVAILABLE"

        # 2. tunnel mode masks legacy direct URL + token_factory when no tunnel is active.
        deps_masked = _build_deps(
            http_client,
            channel_mode="tunnel",
            api_base_url="https://stub.example/agent-stub",
            token_factory=lambda ctx, *, session_id: "legacy-direct-jwe",
        )
        masked_shell = ShellSession("shell", deps_masked)
        deps_masked.resources.shells["shell"] = masked_shell
        assert masked_shell.has_agent_stub_channel is False
        with pytest.raises(KnowledgeFsError) as masked_exc:
            await KnowledgeFsCapability("knowledge_fs")._start(deps_masked, query="test")
        assert masked_exc.value.code == "KNOWLEDGE_STUB_UNAVAILABLE"

        # 3. With active tunnel_id and NO direct URL/token factory -> _start succeeds end-to-end.
        shell.agent_stub_tunnel_id = "tun-kfs-1"
        assert shell.has_agent_stub_channel is True
        try:
            await cap._start(deps, query="find docs")
            assert created_sessions == ["kfs-sess-1"]
            assert shell.agent_stub_session_id == "kfs-sess-1"
            assert len(probe_runs) == 2
            for _script, env, tunnel_id in probe_runs:
                assert tunnel_id == "tun-kfs-1"
                assert env is not None
                assert AGENT_STUB_API_BASE_URL_ENV_VAR not in env
                assert AGENT_STUB_AUTH_JWE_ENV_VAR not in env
        finally:
            if cap._heartbeat is not None:
                cap._heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await cap._heartbeat
            await cap.invalidate()
        assert shell.agent_stub_session_id is None
        assert closed_sessions == ["kfs-sess-1"]


# ---------------------------------------------------------------------------
# 4. BindingFileService.download_file tunnel-only, auto-fallback & fail-fast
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
