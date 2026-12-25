"""Broker-only parent and isolated runtime for the External Agent worker.

The parent registers the same Flask-wrapped tasks but owns no database, Redis,
or business-service clients. Storage is opened only for the generated-key
fallback when necessary. Cold-spawn reconstruction
initializes those dependencies exactly once in each task child before Celery
can execute a task. No HTTP routes or generic application services are built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from flask import current_app

from configs import dify_config
from dify_app import DifyApp
from extensions import ext_celery, ext_logging, ext_sentry, ext_timezone, ext_warnings

if TYPE_CHECKING:
    from celery import Celery

    from extensions.application_services.external_agents import ExternalAgentServices, ExternalAgentTaskServices

_WORKER_KEY = "external_agent_worker"
_SERVICES_KEY = "external_agent_task_services"


def create_external_agent_worker_app() -> tuple[DifyApp, Celery]:
    """Create a broker-only app with the same deployment and task context configuration.

    Call after the native spawn Celery factory is selected. The resulting app
    has no task-runtime dependencies and cannot consume a command in the parent.
    """
    app = DifyApp(__name__)
    app.config.from_mapping(dify_config.model_dump())
    app.extensions[_WORKER_KEY] = True
    ext_timezone.init_app(app)
    ext_logging.init_app(app)
    ext_warnings.init_app(app)
    # Establish a shared persisted secret before any cold children can race
    # to create it. Normally SECRET_KEY is configured and the broker parent
    # never initializes storage; the generated-key fallback requires it.
    if not dify_config.SECRET_KEY:
        from core.app.workflow import file_runtime
        from extensions import ext_set_secretkey, ext_storage

        ext_storage.init_app(app)
        file_runtime.init_app(app)
        ext_set_secretkey.init_app(app)
    celery = ext_celery.init_app(app, external_agent_worker=True)
    # Preserve process-level error reporting for broker startup and native
    # child initialization; spawn gives each process its own SDK state.
    ext_sentry.init_app(app)
    return app, celery


def initialize_external_agent_task_runtime(app: DifyApp) -> None:
    """Initialize process-local clients and services before a cold child accepts work.

    Preconditions: the app belongs to the dedicated worker in a freshly spawned
    interpreter. Postconditions: DB, scoped file runtime, session factory,
    credentials, tracing/logstore and the exact shared runtime graph are ready;
    a failed initialization is not published as ready. Re-entry is idempotent.
    """
    if app.extensions.get(_WORKER_KEY) is not True:
        raise RuntimeError("External Agent task runtime requires the dedicated worker app.")
    if _SERVICES_KEY in app.extensions:
        return

    from context.flask_app_context import init_flask_context
    from core.app.workflow import file_runtime
    from core.db.session_factory import get_session_maker
    from extensions import (
        ext_database,
        ext_key_provider,
        ext_logstore,
        ext_otel,
        ext_redis,
        ext_session_factory,
        ext_set_secretkey,
        ext_storage,
    )
    from extensions.application_services.external_agents import build_external_agent_task_services
    from services.file_adapters import build_file_service

    init_flask_context()
    ext_database.init_app(app)
    ext_redis.init_app(app)
    if "workflow_file_runtime" not in app.extensions:
        ext_storage.init_app(app)
        file_runtime.init_app(app)
    ext_key_provider.init_app(app)
    ext_set_secretkey.init_app(app)
    if ext_logstore.is_enabled():
        ext_logstore.init_app(app)
    ext_session_factory.init_app(app)
    if ext_otel.is_enabled():
        # A cold child does not inherit the parent's worker_init signal state.
        from extensions.otel.runtime import init_celery_worker

        ext_otel.init_app(app)
        init_celery_worker()

    sessions = get_session_maker()
    app.extensions[_SERVICES_KEY] = build_external_agent_task_services(
        sessions=sessions, files=build_file_service(session_factory=sessions)
    )


def external_agent_task_services() -> ExternalAgentServices | ExternalAgentTaskServices:
    """Resolve the local runtime in the active task context.

    Dedicated tasks never fall through to the full API graph. Ordinary workers
    (notably OPS_TRACE_QUEUE) retain their existing application service graph.
    """
    from extensions.application_services.external_agents import ExternalAgentTaskServices

    if current_app.extensions.get(_WORKER_KEY) is True:
        services = current_app.extensions.get(_SERVICES_KEY)
        if not isinstance(services, ExternalAgentTaskServices):
            raise RuntimeError("External Agent task runtime is not initialized.")
        return services

    from extensions.ext_application_services import application_services

    return application_services().external_agents
