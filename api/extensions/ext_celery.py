from __future__ import annotations

import logging
import ssl
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from celery import Celery, Task
from celery.signals import beat_init
from typing_extensions import TypedDict

from configs import dify_config
from enums import DeploymentEdition
from extensions.celery_beat import (
    COMMUNITY_TELEMETRY_HEARTBEAT_TASK,
    FILE_TRANSFER_CLEAN_INTERVAL,
    FILE_TRANSFER_SWEEP_INTERVAL,
    CeleryBeatScheduleEntry,
    build_celery_beat_configuration,
    build_celery_task_routes,
)
from extensions.redis_names import normalize_redis_key_prefix

if TYPE_CHECKING:
    from dify_app import DifyApp

logger = logging.getLogger(__name__)

# Dataset and document tasks that the knowledge services dispatch through function-level
# imports. Nothing imports these modules while the worker starts, so the worker must load
# them explicitly or it rejects their messages as unregistered tasks.
DATASET_TASK_MODULES = (
    "tasks.add_document_to_index_task",
    "tasks.batch_clean_document_task",
    "tasks.clean_dataset_task",
    "tasks.clean_document_task",
    "tasks.clean_notion_document_task",
    "tasks.deal_dataset_index_update_task",
    "tasks.deal_dataset_vector_index_task",
    "tasks.document_indexing_sync_task",
    "tasks.document_indexing_update_task",
    "tasks.recover_document_indexing_task",
    "tasks.remove_document_from_index_task",
    "tasks.retry_document_indexing_task",
    "tasks.sync_website_document_indexing_task",
)

_celery_application_factory: type[Celery] = Celery
_celery_application_created = False


def configure_worker_application_factory(factory: type[Celery]) -> None:
    """Select an internal worker bootstrap factory before creating any Dify app.

    Ordinary API/worker startup retains Celery and its existing FlaskTask closure.
    The dedicated cold-spawn bootstrap supplies a process-local reconstruction
    subclass. Changing factories after construction is rejected so one process
    cannot silently mix worker serialization or application-context contracts.
    """
    global _celery_application_factory
    if _celery_application_created and factory is not _celery_application_factory:
        raise RuntimeError("The worker application factory must be selected before Dify initialization.")
    _celery_application_factory = factory


class _CelerySentinelKwargsDict(TypedDict):
    socket_timeout: float | None
    password: str | None


class CelerySentinelTransportDict(TypedDict, total=False):
    master_name: str | None
    sentinel_kwargs: _CelerySentinelKwargsDict
    global_keyprefix: str
    visibility_timeout: int
    socket_timeout: float


class CelerySSLOptionsDict(TypedDict):
    ssl_cert_reqs: int
    ssl_ca_certs: str | None
    ssl_certfile: str | None
    ssl_keyfile: str | None


def _enqueue_initial_community_telemetry_heartbeat(sender: Any, **_: Any) -> None:
    """Enqueue an immediate community telemetry heartbeat when Beat starts.

    Preconditions: ``sender`` is a Celery Beat service exposing ``sender.app``
    with ``conf.beat_schedule`` and ``tasks``.
    Postconditions: when ``community_telemetry_heartbeat`` is scheduled,
    dispatches the task via the registered task object if loaded, or via
    ``sender.app.send_task`` (routing through ``task_routes``) when running in
    the lightweight Beat process without imported task modules.
    """
    task_name = COMMUNITY_TELEMETRY_HEARTBEAT_TASK.name
    entry = sender.app.conf.beat_schedule.get("community_telemetry_heartbeat")
    if entry is None:
        return

    task = sender.app.tasks.get(task_name)
    if task is not None:
        task.apply_async()
        return

    send_task = getattr(sender.app, "send_task", None)
    if callable(send_task):
        options = entry.get("options") if isinstance(entry, Mapping) else None
        send_task(task_name, **(dict(options) if isinstance(options, Mapping) else {}))


beat_init.connect(_enqueue_initial_community_telemetry_heartbeat, weak=False)


def get_celery_ssl_options() -> CelerySSLOptionsDict | None:
    """Get SSL configuration for Celery broker/backend connections."""
    # Only apply SSL if we're using Redis as broker/backend
    if not dify_config.BROKER_USE_SSL:
        return None

    # Check if Celery is actually using Redis
    broker_is_redis = dify_config.CELERY_BROKER_URL and (
        dify_config.CELERY_BROKER_URL.startswith("redis://") or dify_config.CELERY_BROKER_URL.startswith("rediss://")
    )

    if not broker_is_redis:
        return None

    # Map certificate requirement strings to SSL constants
    cert_reqs_map = {
        "CERT_NONE": ssl.CERT_NONE,
        "CERT_OPTIONAL": ssl.CERT_OPTIONAL,
        "CERT_REQUIRED": ssl.CERT_REQUIRED,
    }

    ssl_cert_reqs = cert_reqs_map.get(dify_config.REDIS_SSL_CERT_REQS, ssl.CERT_NONE)

    return CelerySSLOptionsDict(
        ssl_cert_reqs=ssl_cert_reqs,
        ssl_ca_certs=dify_config.REDIS_SSL_CA_CERTS,
        ssl_certfile=dify_config.REDIS_SSL_CERTFILE,
        ssl_keyfile=dify_config.REDIS_SSL_KEYFILE,
    )


def get_celery_broker_transport_options() -> CelerySentinelTransportDict | dict[str, Any]:
    """Get broker transport options (e.g. Redis Sentinel) for Celery connections."""
    transport_options: CelerySentinelTransportDict | dict[str, Any]
    if dify_config.CELERY_USE_SENTINEL:
        transport_options = CelerySentinelTransportDict(
            master_name=dify_config.CELERY_SENTINEL_MASTER_NAME,
            sentinel_kwargs=_CelerySentinelKwargsDict(
                socket_timeout=dify_config.CELERY_SENTINEL_SOCKET_TIMEOUT,
                password=dify_config.CELERY_SENTINEL_PASSWORD,
            ),
        )
    else:
        transport_options = {}

    # Without a socket timeout, a publish on a connection the broker dropped without closing
    # blocks until the kernel gives up retransmitting, which takes about 15 minutes on Linux.
    if dify_config.CELERY_BROKER_SOCKET_TIMEOUT is not None:
        transport_options["socket_timeout"] = dify_config.CELERY_BROKER_SOCKET_TIMEOUT

    global_keyprefix = get_celery_redis_global_keyprefix()
    if global_keyprefix:
        transport_options["global_keyprefix"] = global_keyprefix

    visibility = dify_config.CELERY_BROKER_VISIBILITY_TIMEOUT
    if isinstance(visibility, int) and not isinstance(visibility, bool):
        transport_options["visibility_timeout"] = visibility
    if dify_config.KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED is True:
        broker = dify_config.CELERY_BROKER_URL or ""
        if not broker:
            raise ValueError("KnowledgeFS workers require an explicit CELERY_BROKER_URL")
        if broker.startswith(("redis://", "rediss://", "sentinel://")) and (
            not isinstance(visibility, int)
            or visibility <= dify_config.KNOWLEDGE_FS_BACKGROUND_TASK_TIMEOUT_SECONDS + 30
        ):
            raise ValueError("KnowledgeFS workers require CELERY_BROKER_VISIBILITY_TIMEOUT above their hard task limit")

    return transport_options


def get_celery_redis_global_keyprefix() -> str | None:
    """Return the Redis transport prefix for Celery when namespace isolation is enabled."""
    normalized_prefix = normalize_redis_key_prefix(dify_config.REDIS_KEY_PREFIX)
    if not normalized_prefix:
        return None
    return f"{normalized_prefix}:"


def setup_workflow_warm_shutdown_handler() -> None:
    """Keep the ordinary shutdown hook available without loading workflow code in BYOA."""
    from extensions.workflow_warm_shutdown import (
        setup_workflow_warm_shutdown_handler as _setup_workflow_warm_shutdown_handler,
    )

    _setup_workflow_warm_shutdown_handler()


def _apply_common_celery_config(
    celery_app: Celery,
    *,
    broker_transport_options: CelerySentinelTransportDict | dict[str, Any],
    task_routes: dict[str, dict[str, Any]],
    include_result_backend: bool,
) -> None:
    """Apply broker, timezone, logging, SSL, and routing settings shared by API, workers, and Beat.

    Preconditions: ``celery_app`` is an initialized ``Celery`` instance and
    ``task_routes`` comes from the canonical ``extensions.celery_beat`` builders.
    Postconditions: ``celery_app.conf`` contains the broker transport, SSL,
    timezone, logging, and route configuration matching ``dify_config``.
    """
    common_config: dict[str, Any] = {
        "broker_transport_options": broker_transport_options,
        "broker_connection_retry_on_startup": True,
        "worker_log_format": dify_config.LOG_FORMAT,
        "worker_task_log_format": dify_config.LOG_FORMAT,
        "worker_hijack_root_logger": False,
        "timezone": ZoneInfo(dify_config.LOG_TZ or "UTC"),
        "task_ignore_result": True,
        "task_annotations": dify_config.CELERY_TASK_ANNOTATIONS,
        "task_routes": task_routes,
    }
    if include_result_backend:
        common_config["result_backend"] = dify_config.CELERY_RESULT_BACKEND

    celery_app.conf.update(**common_config)

    if include_result_backend and dify_config.CELERY_BACKEND == "redis":
        celery_app.conf.update(
            result_backend_transport_options=broker_transport_options,
            # Celery keeps the result backend per thread unless it is declared thread safe. The
            # gevent pool runs every task in a new greenlet, so each task would build a new
            # backend, and building one scans the entry points of every installed package.
            # The Redis backend works through a connection pool and can be shared.
            result_backend_thread_safe=True,
        )

    if "visibility_timeout" in broker_transport_options:
        celery_app.conf.visibility_timeout = broker_transport_options["visibility_timeout"]

    # Apply SSL configuration if enabled
    ssl_options = get_celery_ssl_options()
    if ssl_options:
        ssl_config: dict[str, Any] = {"broker_use_ssl": ssl_options}
        if include_result_backend:
            # Also apply SSL to the backend if it's Redis
            ssl_config["redis_backend_use_ssl"] = ssl_options if dify_config.CELERY_BACKEND == "redis" else None
        celery_app.conf.update(**ssl_config)

    if dify_config.LOG_FILE:
        celery_app.conf.update(
            worker_logfile=dify_config.LOG_FILE,
        )


def _is_community_telemetry_enabled() -> bool:
    """Return True when the Community telemetry heartbeat should be scheduled.

    Preconditions: ``dify_config`` is loaded.
    Postconditions: pure predicate over deployment edition and opt-out flags.
    """
    return bool(
        dify_config.DEPLOYMENT_EDITION == DeploymentEdition.COMMUNITY
        and not dify_config.DISABLE_TELEMETRY
        and not dify_config.DO_NOT_TRACK
        and not dify_config.CI
    )


def create_beat_celery_app() -> Celery:
    """Create a broker-only Celery application for Celery Beat without booting Flask.

    Preconditions: ``dify_config`` reflects the deployment environment.
    Postconditions: returns a ``Celery`` application set as the process default,
    configured with the exact same broker, SSL, timezone, ``task_routes``, and
    ``beat_schedule`` produced by ``extensions.celery_beat`` as ``init_app``,
    with ``imports=()`` so Beat never imports Flask, models, controllers, or
    task implementation modules.
    """
    broker_transport_options = get_celery_broker_transport_options()
    beat_config = build_celery_beat_configuration(
        dify_config,
        community_telemetry_enabled=_is_community_telemetry_enabled(),
    )

    celery_app = Celery(
        "dify_beat",
        broker=dify_config.CELERY_BROKER_URL,
    )
    _apply_common_celery_config(
        celery_app,
        broker_transport_options=broker_transport_options,
        task_routes=beat_config.task_routes,
        include_result_backend=False,
    )
    celery_app.conf.update(
        beat_schedule=beat_config.beat_schedule,
        imports=(),
    )
    celery_app.set_default()
    return celery_app


def init_app(app: DifyApp, *, external_agent_worker: bool = False) -> Celery:
    """Register Celery routes and the periodic tasks enabled by deployment settings.

    External Agent workers can consume previously published work in any mode.
    Beat publishes periodic work only during admission or an explicit drain.
    The dedicated consumer registers only its own tasks; ordinary applications
    retain the complete task catalog, Beat schedule and workflow shutdown hooks.

    Preconditions: ``app`` is a ``DifyApp`` instance and ``dify_config`` is loaded.
    Postconditions: attaches the configured ``Celery`` application to
    ``app.extensions["celery"]``, sets it as the Celery default app, and
    configures routes, schedules, and worker task imports from the shared SSOT.
    """
    global _celery_application_created

    class FlaskTask(Task):
        def __call__(self, *args: object, **kwargs: object) -> object:
            from core.logging.context import init_request_context

            with app.app_context():
                # Initialize logging context for this task (similar to before_request in Flask)
                init_request_context()
                return self.run(*args, **kwargs)

    broker_transport_options = get_celery_broker_transport_options()

    celery_app = _celery_application_factory(
        app.name,
        task_cls=FlaskTask,
        broker=dify_config.CELERY_BROKER_URL,
        backend=dify_config.CELERY_BACKEND,
    )
    _celery_application_created = True

    if external_agent_worker:
        _apply_common_celery_config(
            celery_app,
            broker_transport_options=broker_transport_options,
            task_routes=build_celery_task_routes(dify_config),
            include_result_backend=True,
        )
        celery_app.set_default()
        app.extensions["celery"] = celery_app
        celery_app.conf.update(imports=("tasks.external_agent_task",), beat_schedule={})
        return celery_app

    beat_config = build_celery_beat_configuration(
        dify_config,
        community_telemetry_enabled=_is_community_telemetry_enabled(),
    )
    _apply_common_celery_config(
        celery_app,
        broker_transport_options=broker_transport_options,
        task_routes=beat_config.task_routes,
        include_result_backend=True,
    )

    celery_app.set_default()
    app.extensions["celery"] = celery_app

    setup_workflow_warm_shutdown_handler()

    imports = [
        "tasks.external_agent_task",
        "schedule.collect_agent_sandbox_usage",  # optional background provider accounting
        "tasks.async_workflow_tasks",  # trigger workers
        "tasks.collect_agent_resources_task",  # retired Agent resource collection
        "tasks.trigger_processing_tasks",  # async trigger processing
        "tasks.trigger_subscription_refresh_tasks",  # trigger subscription refresh
        "tasks.workflow_schedule_tasks",  # scheduled workflow execution
        "tasks.generate_summary_index_task",  # summary index generation
        "tasks.regenerate_summary_index_task",  # summary index regeneration
        "tasks.document_indexing_task",  # document indexing
        "tasks.duplicate_document_indexing_task",  # duplicate document indexing
        *DATASET_TASK_MODULES,  # dataset and document tasks with lazy dispatch sites
        "tasks.rag_pipeline.rag_pipeline_run_task",  # regular RAG pipeline execution
        "tasks.rag_pipeline.priority_rag_pipeline_run_task",  # priority RAG pipeline execution
        "tasks.initialize_created_app_rbac_access_task",  # app access initialization
        "tasks.install_default_plugins_task",  # tenant default plugin installation
        "tasks.refresh_billing_vector_space_task",  # billing vector-space cache refresh
        "tasks.workflow_run_archive_download_tasks",  # workflow-run archive download preparation
        "tasks.dify_builder_advance_task",  # Dify Builder session advance
        "tasks.log_export_tasks",  # CSV log export preparation
        "tasks.mail_log_export_task",  # CSV log export email
        "tasks.im_message_inbox_tasks",  # durable IM callback processing
        "tasks.human_input_im_card_tasks",  # post-submission IM card updates
        "tasks.im_contact_sync_tasks",  # durable IM Contact directory synchronization
        "tasks.knowledge_fs_initial_source_preview_tasks",  # datasource previews use the standard dataset queue
        "tasks.knowledge_fs_agent_investigation_tasks",
        "tasks.knowledge_fs_failed_retrieval_tasks",  # best-effort Workflow quality capture uses dataset workers
        "tasks.knowledge_fs_upgrade_tasks",  # legacy Dataset upgrades use a dedicated queue and worker
        "tasks.knowledge_fs_background_tasks",  # local-engine tasks on dedicated prefork queues
        "tasks.workflow_run_archive_deletion_tasks",  # permanent monthly archive deletion
        "tasks.trace_delivery_task",  # trace delivery and provider export retries
        "tasks.ops_trace_task",  # retired endpoint; old workers must drain pre-upgrade tasks
        "tasks.evaluation_task",  # evaluation run execution
        "tasks.guest_connection_cleanup_task",  # Guest Connection retention and revocation recovery
        *beat_config.conditional_worker_imports,
    ]

    if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE and dify_config.ENTERPRISE_TELEMETRY_ENABLED:
        imports.append("tasks.enterprise_telemetry_task")
    celery_app.conf.update(beat_schedule=beat_config.beat_schedule, imports=imports)

    return celery_app


__all__ = [
    "DATASET_TASK_MODULES",
    "FILE_TRANSFER_CLEAN_INTERVAL",
    "FILE_TRANSFER_SWEEP_INTERVAL",
    "CeleryBeatScheduleEntry",
    "CelerySSLOptionsDict",
    "CelerySentinelTransportDict",
    "configure_worker_application_factory",
    "create_beat_celery_app",
    "get_celery_broker_transport_options",
    "get_celery_redis_global_keyprefix",
    "get_celery_ssl_options",
    "init_app",
    "setup_workflow_warm_shutdown_handler",
]
