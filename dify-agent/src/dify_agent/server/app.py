"""FastAPI application factory for the Dify Agent run server.

The HTTP process owns Redis clients plus separate shared ``httpx.AsyncClient``
instances for plugin-daemon and Dify API inner calls, route wiring, and a
process-local scheduler. Run execution happens in background ``asyncio`` tasks
rather than request handlers, so client disconnects do not cancel the agent
runtime. Redis persists run records and per-run event streams with configured
retention. Optional provider accounting is exposed as a separate one-shot HTTP
endpoint driven by Celery Beat; it starts no tasks during lifespan startup and
adds no reporting to business operations. Redis is not used as a run job queue.
Modules borrow lifespan-owned services through run dependencies; their JSON
configuration and state never retain live infrastructure. The external HTTP
Agent Stub router is mounted only when direct access is enabled (``channel_mode
!= "tunnel"`` and ``agent_stub_api_base_url`` is configured); whenever tunnel
dispatch is enabled (``channel_mode != "direct"``), an embedded in-process
FastAPI sub-app without a JWE codec is injected into run services and binding
file operations. Startup also configures idempotent single-line structured JSON
stderr logging on the ``dify_agent`` logger hierarchy via
``configure_agent_logging()`` when no handlers are already attached, keeping
propagation enabled. Process-level platform Logfire instrumentation is configured
at app construction time. Logfire-platform export is token-gated; standard OTLP
export follows the SDK environment configuration, including server dotenv
files. Agent trajectory export is a separate opt-in Logfire instance owned by
the app lifespan and injected into each run's runner.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing_extensions import cast

import httpx
from fastapi import APIRouter, FastAPI
from redis.asyncio import Redis

from dify_agent.agent_stub.server.knowledge import AgentStubKnowledgeHandler
from dify_agent.agent_stub.shell_env import ShellAgentStubTokenFactory
from dify_agent.agent_stub.server.router import create_agent_stub_router
from dify_agent.agent_stub.server.routes.difyctl import create_difyctl_router
from dify_agent.agent_stub.tunnel.types import ASGIApp
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.runtime.context import Services
from dify_agent.runtime.run_scheduler import RunScheduler
from dify_agent.server.auth import create_bearer_token_dependency
from dify_agent.server.logging_config import configure_agent_logging
from dify_agent.server.observability import (
    configure_agent_observability,
    configure_application_observability,
    configure_server_observability,
)
from dify_agent.server.routes.e2b_usage import create_e2b_usage_router
from dify_agent.server.routes.runs import create_runs_router
from dify_agent.server.routes.execution_bindings import create_execution_bindings_router
from dify_agent.server.routes.home_snapshots import create_home_snapshots_router
from dify_agent.server.routes.binding_files import create_binding_files_router
from dify_agent.server.execution_bindings import ExecutionBindingService
from dify_agent.server.binding_files import BindingFileService
from dify_agent.server.home_snapshots import HomeSnapshotService
from dify_agent.server.settings import ServerSettings
from dify_agent.storage.redis_knowledge_sessions import RedisKnowledgeSessionStore
from dify_agent.storage.redis_run_store import RedisRunStore


def create_app(settings: ServerSettings | None = None) -> FastAPI:
    """Build the FastAPI app with one shared Redis store and local scheduler."""
    resolved_settings = settings or ServerSettings()
    configure_agent_logging()
    state: dict[str, object] = {}

    def get_knowledge_store() -> RedisKnowledgeSessionStore:
        return cast(RedisKnowledgeSessionStore, state["knowledge_store"])

    def get_dify_api_inner_http_client() -> httpx.AsyncClient:
        return cast(httpx.AsyncClient, state["dify_api_inner_http"])

    knowledge_request_handler = (
        AgentStubKnowledgeHandler(
            get_store=get_knowledge_store,
            get_http_client=get_dify_api_inner_http_client,
            inner_api_url=resolved_settings.inner_api_url,
            inner_api_key=resolved_settings.inner_api_key or "",
        )
        if resolved_settings.inner_api_key
        else None
    )
    agent_stub_token_codec = resolved_settings.create_agent_stub_token_codec()
    agent_stub_token_factory: ShellAgentStubTokenFactory | None = None
    if agent_stub_token_codec is not None:
        # Runtime receives only this callable boundary; the HTTP router keeps
        # the concrete token codec on the server side.
        def issue_agent_stub_token(
            execution_context: DifyExecutionContextLayerConfig,
            *,
            session_id: str | None,
        ) -> str:
            return agent_stub_token_codec.encode_connection_token(
                execution_context,
                session_id=session_id,
            )

        agent_stub_token_factory = issue_agent_stub_token
    agent_stub_file_request_handler = resolved_settings.create_agent_stub_file_request_handler()
    agent_stub_config_request_handler = resolved_settings.create_agent_stub_config_request_handler()
    embedded_agent_stub_app: ASGIApp | None = None
    if resolved_settings.agent_stub_channel_mode != "direct":
        embedded_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        embedded_app.include_router(
            create_agent_stub_router(
                token_codec=None,
                file_request_handler=agent_stub_file_request_handler,
                config_request_handler=agent_stub_config_request_handler,
                knowledge_request_handler=knowledge_request_handler,
            )
        )
        embedded_app.include_router(
            create_difyctl_router(
                inner_api_url=resolved_settings.inner_api_url,
                get_http_client=get_dify_api_inner_http_client,
            )
        )
        embedded_agent_stub_app = embedded_app
    runtime_backend_profile = resolved_settings.build_runtime_backend_profile()
    binding_file_service = (
        BindingFileService(
            execution_bindings=runtime_backend_profile.execution_bindings,
            agent_stub_api_base_url=resolved_settings.agent_stub_api_base_url,
            agent_stub_token_factory=agent_stub_token_factory,
            download_command_timeout_seconds=resolved_settings.binding_file_download_command_timeout_seconds,
            agent_stub_channel_mode=resolved_settings.agent_stub_channel_mode,
            embedded_agent_stub_app=embedded_agent_stub_app,
        )
        if runtime_backend_profile is not None
        else None
    )
    home_snapshot_service = (
        HomeSnapshotService(
            home_snapshots=runtime_backend_profile.home_snapshots,
            execution_bindings=runtime_backend_profile.execution_bindings,
        )
        if runtime_backend_profile is not None
        else None
    )
    execution_binding_service = (
        ExecutionBindingService(backend=runtime_backend_profile.execution_bindings)
        if runtime_backend_profile is not None
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        agent_observability = configure_agent_observability(resolved_settings)
        application_observability = configure_application_observability(resolved_settings)
        _app.state.agent_observability = agent_observability
        _app.state.application_observability = application_observability
        redis = Redis.from_url(resolved_settings.redis_url)
        plugin_daemon_http_client = create_plugin_daemon_http_client(resolved_settings)
        dify_api_inner_http_client = create_dify_api_inner_http_client(resolved_settings)
        knowledge_store = RedisKnowledgeSessionStore(redis, prefix=resolved_settings.redis_prefix)
        state["knowledge_store"] = knowledge_store
        state["dify_api_inner_http"] = dify_api_inner_http_client
        store = RedisRunStore(
            redis,
            prefix=resolved_settings.redis_prefix,
            run_retention_seconds=resolved_settings.run_retention_seconds,
            run_event_stream_max_length=resolved_settings.run_event_stream_max_length,
        )
        scheduler = RunScheduler(
            store=store,
            services=Services(
                plugin_daemon_http_client=plugin_daemon_http_client,
                dify_api_http_client=dify_api_inner_http_client,
                plugin_daemon_url=resolved_settings.plugin_daemon_url,
                plugin_daemon_api_key=resolved_settings.plugin_daemon_api_key,
                inner_api_url=resolved_settings.inner_api_url,
                inner_api_key=resolved_settings.inner_api_key or "",
                agent_file_upload_max_bytes=resolved_settings.stub_upload_file_size_limit * 1024 * 1024,
                runtime_backend_profile=runtime_backend_profile,
                shell_redact_patterns=resolved_settings.get_shell_redact_patterns(),
                agent_stub_channel_mode=resolved_settings.agent_stub_channel_mode,
                embedded_agent_stub_app=embedded_agent_stub_app,
                agent_stub_api_base_url=resolved_settings.agent_stub_api_base_url,
                agent_stub_token_factory=agent_stub_token_factory,
                knowledge_session_store=knowledge_store,
            ),
            shutdown_grace_seconds=resolved_settings.shutdown_grace_seconds,
            run_timeout_seconds=resolved_settings.run_timeout_seconds,
            stream_text_delta_coalescing_enabled=resolved_settings.stream_text_delta_coalescing_enabled,
            stream_text_delta_flush_interval_seconds=(resolved_settings.stream_text_delta_flush_interval_ms / 1000),
            stream_text_delta_max_chars=resolved_settings.stream_text_delta_max_chars,
            agent_observability=agent_observability,
            application_observability=application_observability,
        )
        state["store"] = store
        state["scheduler"] = scheduler
        try:
            yield
        finally:
            await scheduler.shutdown()
            await dify_api_inner_http_client.aclose()
            await plugin_daemon_http_client.aclose()
            await redis.aclose()
            # Closed last so runs draining above still reach the exporter.
            if agent_observability is not None:
                await agent_observability.aclose()
            if application_observability is not None:
                await application_observability.aclose()

    app = FastAPI(title="Dify Agent Run Server", version="0.1.0", lifespan=lifespan)
    app.state.platform_observability = configure_server_observability(app, settings=resolved_settings)

    def get_store() -> RedisRunStore:
        return cast(RedisRunStore, state["store"])

    def get_scheduler() -> RunScheduler:
        return cast(RunScheduler, state["scheduler"])

    control_plane_router = APIRouter(
        dependencies=[create_bearer_token_dependency(resolved_settings.api_token)],
    )
    control_plane_router.include_router(create_runs_router(get_store, get_scheduler))
    control_plane_router.include_router(create_execution_bindings_router(lambda: execution_binding_service))
    control_plane_router.include_router(create_home_snapshots_router(lambda: home_snapshot_service))
    control_plane_router.include_router(create_binding_files_router(lambda: binding_file_service))
    app.include_router(control_plane_router)
    app.include_router(create_e2b_usage_router(resolved_settings))
    if resolved_settings.agent_stub_channel_mode != "tunnel" and resolved_settings.agent_stub_api_base_url is not None:
        app.include_router(
            create_agent_stub_router(
                token_codec=agent_stub_token_codec,
                file_request_handler=agent_stub_file_request_handler,
                config_request_handler=agent_stub_config_request_handler,
                knowledge_request_handler=knowledge_request_handler,
            )
        )
    return app


def create_plugin_daemon_http_client(settings: ServerSettings) -> httpx.AsyncClient:
    """Create the lifespan-owned plugin daemon HTTP client with configured limits.

    The returned client is shared by all local background runs in this FastAPI
    process and must be closed by the app lifespan after the scheduler has stopped
    using it.
    """
    return _create_shared_http_client(settings)


def create_dify_api_inner_http_client(settings: ServerSettings) -> httpx.AsyncClient:
    """Create the lifespan-owned Dify API inner HTTP client.

    The Dify API inner client intentionally shares the generic outbound HTTP
    timeout and connection-pool settings with the plugin daemon client so
    operational tuning stays in one place while endpoint URL/API keys remain
    distinct server settings.
    """
    return _create_shared_http_client(settings)


def _create_shared_http_client(settings: ServerSettings) -> httpx.AsyncClient:
    """Build one shared HTTP client using generic outbound timeout/pool settings."""
    return httpx.AsyncClient(
        timeout=settings.create_outbound_http_timeout(),
        limits=httpx.Limits(
            max_connections=settings.outbound_http_max_connections,
            max_keepalive_connections=settings.outbound_http_max_keepalive_connections,
            keepalive_expiry=settings.outbound_http_keepalive_expiry,
        ),
        trust_env=False,
    )


app = create_app()


__all__ = ["app", "create_app", "create_dify_api_inner_http_client", "create_plugin_daemon_http_client"]
