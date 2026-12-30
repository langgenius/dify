from __future__ import annotations

import base64
from collections.abc import Iterator
import logging
import os
import time
from typing import ClassVar

import httpx
from dify_agent.runtime.context import Services
import pytest
from fastapi.testclient import TestClient

import dify_agent.server.app as app_module
import dify_agent.server.observability as server_observability
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.server.app import create_app, create_dify_api_inner_http_client, create_plugin_daemon_http_client
from dify_agent.server.settings import ServerSettings


@pytest.fixture(autouse=True)
def _isolated_app_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep app construction independent of developer dotenv, SDK env, and logger state.

    ``ServerSettings`` resolves ``.env``/``dify-agent/.env`` against the current
    directory, and importing this module builds ``app_module.app``, which already
    latched the process-global trace context mode and attached a stderr handler
    to the ``dify_agent`` logger. Pinning the settings source, resetting those
    latches, and clearing the ``dify_agent`` logger before and after each test
    keeps cases order-independent and prevents leaking handlers to other modules.
    """
    for name in tuple(os.environ):
        if name.startswith(("DIFY_AGENT_", "OTEL_", "LOGFIRE_")):
            monkeypatch.delenv(name)
    monkeypatch.setitem(ServerSettings.model_config, "env_file", None)
    monkeypatch.setattr(server_observability, "_global_instrumentation_ready", False)
    monkeypatch.setattr(server_observability, "_global_trace_context_mode", None)
    agent_logger = logging.getLogger("dify_agent")
    agent_logger.handlers.clear()
    agent_logger.setLevel(logging.NOTSET)
    agent_logger.propagate = True
    try:
        yield
    finally:
        agent_logger.handlers.clear()
        agent_logger.setLevel(logging.NOTSET)
        agent_logger.propagate = True


def _base64url_secret(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _execution_context() -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        agent_mode="workflow_run",
        invoke_from="service-api",
    )


def _patch_app_lifecycle(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeRedis, FakePluginDaemonHttpClient]:
    fake_redis = FakeRedis()
    fake_http_client = FakePluginDaemonHttpClient()
    FakeRunScheduler.created.clear()
    FakeRedisModule.fake_redis = fake_redis
    monkeypatch.setattr(app_module, "Redis", FakeRedisModule)
    monkeypatch.setattr(app_module, "RunScheduler", FakeRunScheduler)

    def fake_create_plugin_daemon_http_client(_settings: ServerSettings) -> FakePluginDaemonHttpClient:
        return fake_http_client

    monkeypatch.setattr(app_module, "create_plugin_daemon_http_client", fake_create_plugin_daemon_http_client)
    return fake_redis, fake_http_client


class FakeRedis:
    closed: bool

    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class FakeRunScheduler:
    created: list["FakeRunScheduler"] = []

    store: object
    shutdown_grace_seconds: float
    run_timeout_seconds: float
    stream_text_delta_coalescing_enabled: bool
    stream_text_delta_flush_interval_seconds: float
    stream_text_delta_max_chars: int
    services: Services
    plugin_daemon_http_client: FakePluginDaemonHttpClient
    dify_api_http_client: FakePluginDaemonHttpClient
    shutdown_called: bool

    def __init__(
        self,
        *,
        store: object,
        services: Services,
        shutdown_grace_seconds: float,
        run_timeout_seconds: float,
        stream_text_delta_coalescing_enabled: bool,
        stream_text_delta_flush_interval_seconds: float,
        stream_text_delta_max_chars: int,
        agent_observability: object | None = None,
        application_observability: object | None = None,
    ) -> None:
        self.store = store
        self.shutdown_grace_seconds = shutdown_grace_seconds
        self.run_timeout_seconds = run_timeout_seconds
        self.stream_text_delta_coalescing_enabled = stream_text_delta_coalescing_enabled
        self.stream_text_delta_flush_interval_seconds = stream_text_delta_flush_interval_seconds
        self.stream_text_delta_max_chars = stream_text_delta_max_chars
        self.services = services
        self.plugin_daemon_http_client = services.plugin_daemon_http_client
        self.dify_api_http_client = services.dify_api_http_client
        self.agent_observability = agent_observability
        self.application_observability = application_observability
        self.shutdown_called = False
        self.created.append(self)

    async def shutdown(self) -> None:
        self.shutdown_called = True


class FakePluginDaemonHttpClient:
    timeout: object | None
    limits: object | None
    trust_env: bool | None
    is_closed: bool

    def __init__(
        self,
        *,
        timeout: object | None = None,
        limits: object | None = None,
        trust_env: bool | None = None,
    ) -> None:
        self.timeout = timeout
        self.limits = limits
        self.trust_env = trust_env
        self.is_closed = False

    async def aclose(self) -> None:
        self.is_closed = True


class FakeTimeout:
    connect: float
    read: float
    write: float
    pool: float

    def __init__(self, *, connect: float, read: float, write: float, pool: float) -> None:
        self.connect = connect
        self.read = read
        self.write = write
        self.pool = pool


class FakeLimits:
    max_connections: int
    max_keepalive_connections: int
    keepalive_expiry: float

    def __init__(self, *, max_connections: int, max_keepalive_connections: int, keepalive_expiry: float) -> None:
        self.max_connections = max_connections
        self.max_keepalive_connections = max_keepalive_connections
        self.keepalive_expiry = keepalive_expiry


class FakeRedisModule:
    fake_redis: ClassVar[FakeRedis | None] = None

    @staticmethod
    def from_url(_url: str) -> FakeRedis:
        assert FakeRedisModule.fake_redis is not None
        return FakeRedisModule.fake_redis


class FakeHttpxModule:
    Timeout: ClassVar[type[FakeTimeout]] = FakeTimeout
    Limits: ClassVar[type[FakeLimits]] = FakeLimits
    AsyncClient: ClassVar[type[FakePluginDaemonHttpClient]] = FakePluginDaemonHttpClient


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/runs"),
        ("GET", "/runs/run-1"),
        ("POST", "/runs/run-1/cancel"),
        ("GET", "/runs/run-1/events"),
        ("GET", "/runs/run-1/events/sse"),
        ("POST", "/execution-bindings"),
        ("POST", "/execution-bindings/destroy"),
        ("POST", "/home-snapshots/from-binding"),
        ("POST", "/home-snapshots/delete"),
        ("POST", "/execution-bindings/files/list"),
        ("POST", "/execution-bindings/files/read"),
        ("POST", "/execution-bindings/files/download"),
    ],
)
def test_create_app_authenticates_control_plane_routes(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    _patch_app_lifecycle(monkeypatch)
    settings = ServerSettings(redis_url="redis://example.invalid/0", api_token="secret-token")

    with TestClient(create_app(settings)) as client:
        request_kwargs = {"json": {}} if method == "POST" else {}
        assert client.request(method, path, **request_kwargs).status_code == 401
        assert (
            client.request(
                method,
                path,
                headers={"Authorization": "Bearer wrong-token"},
                **request_kwargs,
            ).status_code
            == 401
        )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/runs"),
        ("GET", "/runs/run-1"),
        ("POST", "/runs/run-1/cancel"),
        ("GET", "/runs/run-1/events"),
        ("GET", "/runs/run-1/events/sse"),
        ("POST", "/execution-bindings"),
        ("POST", "/execution-bindings/destroy"),
        ("POST", "/home-snapshots/from-binding"),
        ("POST", "/home-snapshots/delete"),
        ("POST", "/execution-bindings/files/list"),
        ("POST", "/execution-bindings/files/read"),
        ("POST", "/execution-bindings/files/download"),
        ("POST", "/internal/e2b/usage/collect"),
    ],
)
@pytest.mark.parametrize("api_token", [None, "", "   "])
def test_create_app_fails_closed_on_control_plane_routes_when_api_token_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    api_token: str | None,
) -> None:
    _patch_app_lifecycle(monkeypatch)
    settings = ServerSettings(redis_url="redis://example.invalid/0", api_token=api_token)

    with TestClient(create_app(settings)) as client:
        request_kwargs = {"json": {}} if method == "POST" else {}
        assert client.request(method, path, **request_kwargs).status_code == 503
        assert (
            client.request(
                method,
                path,
                headers={"Authorization": "Bearer any-token"},
                **request_kwargs,
            ).status_code
            == 503
        )


def test_create_app_allows_authenticated_control_plane_post_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_app_lifecycle(monkeypatch)
    settings = ServerSettings(redis_url="redis://example.invalid/0", api_token="secret-token")

    with TestClient(create_app(settings)) as client:
        for path in (
            "/runs",
            "/execution-bindings",
            "/home-snapshots/from-binding",
            "/execution-bindings/files/list",
        ):
            assert client.post(path, headers={"Authorization": "Bearer secret-token"}, json={}).status_code != 401


def test_create_app_wires_authenticated_agent_stub_connection_route(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_redis, fake_http_client = _patch_app_lifecycle(monkeypatch)
    settings = ServerSettings(
        redis_url="redis://example.invalid/0",
        agent_stub_api_base_url="https://agent.example.com/agent-stub",
        server_secret_key=_base64url_secret(b"1" * 32),
    )
    token_codec = settings.create_agent_stub_token_codec()
    assert token_codec is not None
    token = token_codec.encode_connection_token(_execution_context(), now=int(time.time()) - 1)

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/agent-stub/connections",
            headers={"Authorization": f"Bearer {token}"},
            json={"protocol_version": 1, "argv": ["connect"]},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "connected"
    assert isinstance(response.json()["connection_id"], str)
    assert FakeRunScheduler.created[0].shutdown_called is True
    assert fake_http_client.is_closed is True
    assert fake_redis.closed is True


def test_create_app_wires_authenticated_agent_stub_file_upload_route(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_redis, fake_http_client = _patch_app_lifecycle(monkeypatch)
    settings = ServerSettings(
        redis_url="redis://example.invalid/0",
        agent_stub_api_base_url="https://agent.example.com/agent-stub",
        server_secret_key=_base64url_secret(b"1" * 32),
        inner_api_url="https://api.example.com",
        inner_api_key="inner-secret",
        sandbox_files_base_url="https://files.example.com",
    )
    token_codec = settings.create_agent_stub_token_codec()
    assert token_codec is not None
    token = token_codec.encode_connection_token(_execution_context(), now=int(time.time()) - 1)

    original_async_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.example.com/inner/api/agent/files/upload-request"
        assert request.headers["X-Inner-Api-Key"] == "inner-secret"
        return httpx.Response(200, json={"upload_uri": "/files/upload/for-plugin?sign=1"})

    monkeypatch.setattr(
        "dify_agent.agent_stub.server.agent_stub_files.httpx.AsyncClient",
        lambda **kwargs: original_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/agent-stub/files/upload-request",
            headers={"Authorization": f"Bearer {token}"},
            json={"filename": "report.pdf", "mimetype": "application/pdf"},
        )

    assert response.status_code == 200
    assert response.json() == {"upload_url": "https://files.example.com/files/upload/for-plugin?sign=1"}
    assert FakeRunScheduler.created[0].shutdown_called is True
    assert fake_http_client.is_closed is True
    assert fake_redis.closed is True


def test_create_app_external_and_embedded_agent_stub_routing_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = _base64url_secret(b"9" * 32)

    # Case A: tunnel mode (even with agent_stub_api_base_url set) -> external route NOT mounted, embedded app IS built.
    _patch_app_lifecycle(monkeypatch)
    app_tunnel = create_app(
        ServerSettings(
            _env_file=None,
            redis_url="redis://example.invalid/0",
            agent_stub_channel_mode="tunnel",
            agent_stub_api_base_url="https://stub.example/agent-stub",
            server_secret_key=secret,
        )
    )
    with TestClient(app_tunnel) as client:
        assert client.post("/agent-stub/connections", json={"protocol_version": 1, "argv": []}).status_code == 404
    assert FakeRunScheduler.created[-1].services.agent_stub_channel_mode == "tunnel"
    assert FakeRunScheduler.created[-1].services.embedded_agent_stub_app is not None

    # Case B: auto mode WITHOUT agent_stub_api_base_url -> external route NOT mounted, embedded app IS built.
    _patch_app_lifecycle(monkeypatch)
    app_auto_no_url = create_app(
        ServerSettings(_env_file=None, redis_url="redis://example.invalid/0", agent_stub_channel_mode="auto")
    )
    with TestClient(app_auto_no_url) as client:
        assert client.post("/agent-stub/connections", json={"protocol_version": 1, "argv": []}).status_code == 404
    assert FakeRunScheduler.created[-1].services.embedded_agent_stub_app is not None

    # Case C: auto mode WITH agent_stub_api_base_url -> external route IS mounted (401) AND embedded app IS built.
    _patch_app_lifecycle(monkeypatch)
    app_auto_with_url = create_app(
        ServerSettings(
            _env_file=None,
            redis_url="redis://example.invalid/0",
            agent_stub_channel_mode="auto",
            agent_stub_api_base_url="https://stub.example/agent-stub",
            server_secret_key=secret,
        )
    )
    with TestClient(app_auto_with_url) as client:
        assert client.post("/agent-stub/connections", json={"protocol_version": 1, "argv": []}).status_code == 401
    assert FakeRunScheduler.created[-1].services.embedded_agent_stub_app is not None

    # Case D: direct mode WITH agent_stub_api_base_url -> external route mounted (401), embedded app None.
    _patch_app_lifecycle(monkeypatch)
    app_direct = create_app(
        ServerSettings(
            _env_file=None,
            redis_url="redis://example.invalid/0",
            agent_stub_channel_mode="direct",
            agent_stub_api_base_url="https://stub.example/agent-stub",
            server_secret_key=secret,
        )
    )
    with TestClient(app_direct) as client:
        assert client.post("/agent-stub/connections", json={"protocol_version": 1, "argv": []}).status_code == 401
        assert client.get("/difyctl/openapi/v1/_catalog").status_code == 404
    assert FakeRunScheduler.created[-1].services.embedded_agent_stub_app is None


@pytest.mark.anyio
async def test_create_app_mounts_difyctl_only_on_embedded_app_with_lifespan_http_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from fastapi import FastAPI
    from starlette.routing import Route
    from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
    from dify_agent.agent_stub.server.tokens.agent_stub import AGENT_STUB_TOKEN_SCOPE_CONNECT, AgentStubPrincipal

    captured: list[httpx.Request] = []

    class _JsonStream(httpx.AsyncByteStream):
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        async def __aiter__(self):
            yield self._payload

        async def aclose(self) -> None:
            return None

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json"},
            stream=_JsonStream(b'{"catalog":"ok"}'),
        )

    upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    _patch_app_lifecycle(monkeypatch)
    monkeypatch.setattr(app_module, "create_dify_api_inner_http_client", lambda _settings: upstream_client)

    secret = _base64url_secret(b"8" * 32)
    app = create_app(
        ServerSettings(
            _env_file=None,
            redis_url="redis://example.invalid/0",
            inner_api_url="http://dify-api.internal:5001",
            agent_stub_channel_mode="auto",
            agent_stub_api_base_url="https://stub.example/agent-stub",
            server_secret_key=secret,
        )
    )
    with TestClient(app) as external_client:
        # External app must NEVER expose /difyctl/*
        assert external_client.get("/difyctl/openapi/v1/_catalog").status_code == 404

        embedded = FakeRunScheduler.created[-1].services.embedded_agent_stub_app
        assert isinstance(embedded, FastAPI)
        embedded_paths = {route.path for route in embedded.routes if isinstance(route, Route)}
        assert "/difyctl/openapi/v1/{path:path}" in embedded_paths

        principal = AgentStubPrincipal(
            execution_context=_execution_context(),
            session_id=None,
            scope=[AGENT_STUB_TOKEN_SCOPE_CONNECT],
            token_id="tunnel:tun-lifespan",
            difyctl_token="pat_lifespan_test",
        )

        async def _inject_principal(scope: dict[str, object], receive: object, send: object) -> None:
            scope[AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY] = principal
            await embedded(scope, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_inject_principal),  # type: ignore[arg-type]
            base_url="http://agent-stub.local",
        ) as embedded_client:
            resp = await embedded_client.get("/difyctl/openapi/v1/workspaces")

        assert resp.status_code == 200
        assert resp.json() == {"catalog": "ok"}
        assert len(captured) == 1
        assert str(captured[0].url) == "http://dify-api.internal:5001/openapi/v1/workspaces"
        assert captured[0].headers["authorization"] == "Bearer pat_lifespan_test"
    assert upstream_client.is_closed is True


def test_create_plugin_daemon_http_client_uses_generic_outbound_httpx_construction_args(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_module, "httpx", FakeHttpxModule)

    client = create_plugin_daemon_http_client(
        ServerSettings(
            outbound_http_connect_timeout=1,
            outbound_http_read_timeout=2,
            outbound_http_write_timeout=3,
            outbound_http_pool_timeout=4,
            outbound_http_max_connections=5,
            outbound_http_max_keepalive_connections=3,
            outbound_http_keepalive_expiry=6,
        )
    )

    assert isinstance(client, FakePluginDaemonHttpClient)
    assert client.timeout.connect == 1
    assert client.timeout.read == 2
    assert client.timeout.write == 3
    assert client.timeout.pool == 4
    assert isinstance(client.limits, FakeLimits)
    assert client.limits.max_connections == 5
    assert client.limits.max_keepalive_connections == 3
    assert client.limits.keepalive_expiry == 6
    assert client.trust_env is False


def test_create_dify_api_inner_http_client_uses_generic_outbound_httpx_construction_args(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_module, "httpx", FakeHttpxModule)

    client = create_dify_api_inner_http_client(
        ServerSettings(
            outbound_http_connect_timeout=1,
            outbound_http_read_timeout=2,
            outbound_http_write_timeout=3,
            outbound_http_pool_timeout=4,
            outbound_http_max_connections=5,
            outbound_http_max_keepalive_connections=3,
            outbound_http_keepalive_expiry=6,
        )
    )

    assert isinstance(client, FakePluginDaemonHttpClient)
    assert client.timeout.connect == 1
    assert client.timeout.read == 2
    assert client.timeout.write == 3
    assert client.timeout.pool == 4
    assert isinstance(client.limits, FakeLimits)
    assert client.limits.max_connections == 5
    assert client.limits.max_keepalive_connections == 3
    assert client.limits.keepalive_expiry == 6
    assert client.trust_env is False


def test_create_app_lifecycle_owns_agent_observability_instance(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_app_lifecycle(monkeypatch)
    events: list[str] = []

    class FakeAgentObservability:
        async def aclose(self) -> None:
            events.append("agent-observability-close")

    sentinel = FakeAgentObservability()

    def fake_configure_agent_observability(_settings: ServerSettings) -> object:
        events.append("agent-observability-configure")
        return sentinel

    async def recording_shutdown(self: FakeRunScheduler) -> None:
        self.shutdown_called = True
        events.append("scheduler-shutdown")

    monkeypatch.setattr(app_module, "configure_agent_observability", fake_configure_agent_observability)
    monkeypatch.setattr(FakeRunScheduler, "shutdown", recording_shutdown)
    FakeRunScheduler.created.clear()

    app = create_app(ServerSettings(redis_url="redis://example.invalid/0"))
    with TestClient(app):
        assert app.state.agent_observability is sentinel
        assert FakeRunScheduler.created[0].agent_observability is sentinel
        assert events == ["agent-observability-configure"]

    # The instance is closed after the scheduler drains, so spans from runs
    # finishing during shutdown still reach the exporter.
    assert events == ["agent-observability-configure", "scheduler-shutdown", "agent-observability-close"]


def test_create_app_defaults_agent_observability_to_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_app_lifecycle(monkeypatch)
    FakeRunScheduler.created.clear()
    settings = ServerSettings(redis_url="redis://example.invalid/0", trajectory_enabled=False)
    created: list[ServerSettings] = []
    real_configure = app_module.configure_agent_observability

    def recording_configure(settings: ServerSettings):
        created.append(settings)
        return real_configure(settings)

    monkeypatch.setattr(app_module, "configure_agent_observability", recording_configure)
    app = create_app(settings)
    with TestClient(app):
        assert app.state.agent_observability is None
        assert FakeRunScheduler.created[0].agent_observability is None

    assert created == [settings]
    assert app.state.platform_observability is not None


def test_create_app_passes_settings_to_server_observability(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_app_lifecycle(monkeypatch)
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_configure(app, *, settings=None):
        captured["app"] = app
        captured["settings"] = settings
        return sentinel

    monkeypatch.setattr(app_module, "configure_server_observability", fake_configure)
    settings = ServerSettings(
        _env_file=None,
        redis_url="redis://example.invalid/0",
        trajectory_trace_context_mode="shared",
    )

    app = create_app(settings)

    assert captured["app"] is app
    assert captured["settings"] is settings
    assert app.state.platform_observability is sentinel


def test_server_settings_use_generic_outbound_http_args_for_shared_clients() -> None:
    model_fields = ServerSettings.model_fields

    assert "inner_api_url" in model_fields
    assert "inner_api_key" in model_fields
    assert "outbound_http_connect_timeout" in model_fields
    assert "outbound_http_read_timeout" in model_fields
    assert "outbound_http_write_timeout" in model_fields
    assert "outbound_http_pool_timeout" in model_fields
    assert "outbound_http_max_connections" in model_fields
    assert "outbound_http_max_keepalive_connections" in model_fields
    assert "outbound_http_keepalive_expiry" in model_fields


@pytest.mark.parametrize("enabled", [False, True])
def test_optional_metering_never_starts_a_collector_or_blocks_runtime_startup(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    import dify_agent.server.routes.e2b_usage as usage_route

    _patch_app_lifecycle(monkeypatch)

    def unexpected_collector(*args: object, **kwargs: object) -> None:
        raise AssertionError("collector must only be constructed by an explicit scheduled request")

    monkeypatch.setattr(usage_route, "E2BUsageCollector", unexpected_collector)
    settings = ServerSettings(
        _env_file=None,
        sandbox_metering_enabled=enabled,
        runtime_backend="local",
        api_token="control-token",
        e2b_project_id="",
        e2b_api_key=None,
        inner_api_key=None,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/openapi.json").status_code == 200
        response = client.post(
            "/internal/e2b/usage/collect",
            headers={"Authorization": "Bearer control-token"},
            json={"project_id": "project"},
        )
        assert response.status_code == 503
    assert FakeRunScheduler.created[-1].shutdown_called


def test_default_outbound_http_keepalive_limits_avoid_api_pool_exhaustion() -> None:
    settings = ServerSettings(_env_file=None)
    assert settings.outbound_http_max_keepalive_connections == 4
    assert settings.outbound_http_keepalive_expiry == 5.0
