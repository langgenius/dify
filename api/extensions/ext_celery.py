import logging
import ssl
from contextlib import ExitStack
from datetime import timedelta
from typing import Any, Final, NotRequired, override
from zoneinfo import ZoneInfo

from celery import Celery, Task
from celery.schedules import crontab
from celery.signals import beat_init, before_task_publish, task_postrun, task_prerun
from opentelemetry import trace
from pydantic import BaseModel, Field, field_validator
from typing_extensions import TypedDict

from configs import dify_config
from core.logging.context import (
    get_request_id,
    is_trace_correlation_suppressed,
    task_logging_context,
    validate_request_id,
)
from dify_app import DifyApp
from enums import DeploymentEdition
from extensions.redis_names import normalize_redis_key_prefix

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

FILE_TRANSFER_CLEAN_INTERVAL: Final = timedelta(minutes=10)
# Lists every stored transfer file, so it runs rarely; it only catches bytes a failed write left behind.
FILE_TRANSFER_SWEEP_INTERVAL: Final = timedelta(days=1)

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


class CeleryBeatScheduleEntry(TypedDict):
    task: str
    schedule: crontab | timedelta
    kwargs: NotRequired[dict[str, str]]
    options: NotRequired[dict[str, Any]]


def _enqueue_initial_community_telemetry_heartbeat(sender: Any, **_: Any) -> None:
    task_name = "community_telemetry.send_heartbeat"
    if "community_telemetry_heartbeat" not in sender.app.conf.beat_schedule:
        return

    task = sender.app.tasks.get(task_name)
    if task is not None:
        task.apply_async()


beat_init.connect(_enqueue_initial_community_telemetry_heartbeat, weak=False)


class _CeleryCorrelation(BaseModel):
    """Validated fields owned by Dify in an otherwise open Celery message header map."""

    request_id: str = Field(default="", alias="X-Request-ID")
    legacy_request_id: str = Field(default="", alias="request_id")
    suppress_trace: bool = Field(default=False, alias="dify_suppress_trace_correlation")

    @field_validator("request_id", "legacy_request_id", mode="before")
    @classmethod
    def _validate_id(cls, value: object) -> str:
        return validate_request_id(value)

    @field_validator("suppress_trace", mode="before")
    @classmethod
    def _validate_suppression(cls, value: object) -> bool:
        return value is True


_TASK_LOGGING_SCOPE = "_dify_task_logging_scope"


class _DifyTask(Task):
    @override
    def apply(self, *args: Any, **kwargs: Any) -> Any:
        """Let eager tasks inherit trace ancestry without mutating their caller's span."""
        parent = trace.NonRecordingSpan(trace.get_current_span().get_span_context())
        with trace.use_span(parent):
            return super().apply(*args, **kwargs)


@task_prerun.connect(weak=False)
def _start_task_logging(sender: object, **_: object) -> None:
    """Bind delivery correlation, inheriting the caller's ID only for headerless eager tasks."""
    if isinstance(sender, _DifyTask):
        request = sender.request
        correlation = _CeleryCorrelation.model_validate(request.headers or {})
        request_id = correlation.request_id or correlation.legacy_request_id
        if request.is_eager and correlation.model_fields_set.isdisjoint({"request_id", "legacy_request_id"}):
            # Eager delivery bypasses the broker's publish signal.
            request_id = get_request_id()
        scope = ExitStack()
        scope.enter_context(
            task_logging_context(
                request_id,
                suppress_trace_correlation=correlation.suppress_trace
                or (request.is_eager and is_trace_correlation_suppressed()),
            )
        )
        vars(request)[_TASK_LOGGING_SCOPE] = scope


@task_postrun.connect(weak=False)
def _finish_task_logging(sender: object, **_: object) -> None:
    """Restore the caller after Celery has recorded success, retry or failure."""
    if isinstance(sender, _DifyTask):
        scope = vars(sender.request).pop(_TASK_LOGGING_SCOPE, None)
        if isinstance(scope, ExitStack):
            scope.close()


@before_task_publish.connect(weak=False)
def _propagate_request_id(headers: dict[str, object] | None = None, **_: object) -> None:
    """Preserve explicit delivery correlation and propagate only Dify's validated fields."""
    if headers is not None:
        correlation = _CeleryCorrelation.model_validate(headers)
        outgoing = correlation.model_copy(
            update={
                "request_id": correlation.request_id or correlation.legacy_request_id or get_request_id(),
                "suppress_trace": correlation.suppress_trace or is_trace_correlation_suppressed(),
            }
        )
        for key in ("X-Request-ID", "request_id", "dify_suppress_trace_correlation"):
            headers.pop(key, None)
        headers.update(outgoing.model_dump(by_alias=True, exclude_defaults=True))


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


def init_app(app: DifyApp, *, external_agent_worker: bool = False) -> Celery:
    """Register Celery routes and the periodic tasks enabled by deployment settings.

    External Agent workers can consume previously published work in any mode.
    Beat publishes periodic work only during admission or an explicit drain.
    The dedicated consumer registers only its own tasks; ordinary applications
    retain the complete task catalog, Beat schedule and workflow shutdown hooks.
    """
    global _celery_application_created

    class FlaskTask(_DifyTask):
        def __call__(self, *args: object, **kwargs: object) -> object:
            """Run in the delivery scope or isolate a direct call from its caller."""
            from extensions.otel.instrumentation import set_correlation_span_attributes

            with ExitStack() as stack:
                if _TASK_LOGGING_SCOPE not in vars(self.request):
                    stack.enter_context(
                        task_logging_context("", suppress_trace_correlation=is_trace_correlation_suppressed())
                    )
                    parent = trace.NonRecordingSpan(trace.get_current_span().get_span_context())
                    stack.enter_context(trace.use_span(parent))
                stack.enter_context(app.app_context())
                set_correlation_span_attributes()
                return self.run(*args, **kwargs)

    broker_transport_options = get_celery_broker_transport_options()

    celery_app = _celery_application_factory(
        app.name,
        task_cls=FlaskTask,
        broker=dify_config.CELERY_BROKER_URL,
        backend=dify_config.CELERY_BACKEND,
    )
    _celery_application_created = True

    celery_app.conf.update(
        result_backend=dify_config.CELERY_RESULT_BACKEND,
        broker_transport_options=broker_transport_options,
        broker_connection_retry_on_startup=True,
        worker_log_format=dify_config.LOG_FORMAT,
        worker_task_log_format=dify_config.LOG_FORMAT,
        worker_hijack_root_logger=False,
        timezone=ZoneInfo(dify_config.LOG_TZ or "UTC"),
        task_ignore_result=True,
        task_annotations=dify_config.CELERY_TASK_ANNOTATIONS,
        task_routes={
            "tasks.external_agent_task.drain_external_commands": {"queue": dify_config.external_agents_control_queue},
            "tasks.external_agent_task.maintain_external_agents": {"queue": dify_config.external_agents_control_queue},
            "tasks.external_agent_task.execute_external_trace_delivery": {"queue": dify_config.OPS_TRACE_QUEUE},
            "tasks.external_agent_task.*": {"queue": dify_config.EXTERNAL_AGENTS_QUEUE},
            "tasks.trace_delivery_task.*": {"queue": dify_config.OPS_TRACE_QUEUE},
            "tasks.application_trace_task.*": {"queue": dify_config.OPS_TRACE_QUEUE},
            "schedule.collect_agent_sandbox_usage.collect_agent_sandbox_usage": {"queue": dify_config.OPS_TRACE_QUEUE},
        },
    )

    if dify_config.CELERY_BACKEND == "redis":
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
        celery_app.conf.update(
            broker_use_ssl=ssl_options,
            # Also apply SSL to the backend if it's Redis
            redis_backend_use_ssl=ssl_options if dify_config.CELERY_BACKEND == "redis" else None,
        )

    if dify_config.LOG_FILE:
        celery_app.conf.update(
            worker_logfile=dify_config.LOG_FILE,
        )

    celery_app.set_default()
    app.extensions["celery"] = celery_app
    if external_agent_worker:
        celery_app.conf.update(imports=("tasks.external_agent_task",), beat_schedule={})
        return celery_app

    setup_workflow_warm_shutdown_handler()

    imports = [
        "tasks.external_agent_task",
        "tasks.external_agent_call_task",
        "tasks.native_agent_call_task",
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
        "tasks.log_export_tasks",  # CSV log export preparation
        "tasks.log_deletion_tasks",  # durable per-app log hard deletion and recovery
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
    ]
    day = dify_config.CELERY_BEAT_SCHEDULER_TIME

    # if you add a new task, please add the switch to CeleryScheduleTasksConfig
    beat_schedule: dict[str, CeleryBeatScheduleEntry] = {}
    if (
        dify_config.ENABLE_AGENT_CALL_RECOVERY_TASK
        and dify_config.AGENT_BACKEND_BASE_URL
        and not dify_config.AGENT_BACKEND_USE_FAKE
    ):
        call_interval = dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS
        beat_schedule["cleanup-retired-agent-call-files"] = {
            "task": "tasks.native_agent_call_task.cleanup_retired_agent_call_files",
            "schedule": timedelta(minutes=1),
            "options": {"queue": "conversation", "expires": 55},
        }
        beat_schedule["native-agent-call-recovery"] = {
            "task": "tasks.native_agent_call_task.recover_native_agent_calls",
            "schedule": timedelta(seconds=call_interval),
            "options": {"queue": "conversation", "expires": max(30, call_interval * 2)},
        }
    if dify_config.ENABLE_LOG_EXPORT_QUEUE_RECOVERY_TASK:
        beat_schedule["log-export-queue-recovery"] = {
            "task": "tasks.log_export_tasks.recover_log_export_queues",
            "schedule": timedelta(minutes=5),
            "options": {"expires": 240},
        }
    if dify_config.ENABLE_LOG_DELETION_RECOVERY_TASK:
        beat_schedule["log-deletion-task-recovery"] = {
            "task": "tasks.log_deletion_tasks.recover_log_deletion_tasks",
            "schedule": timedelta(minutes=5),
            "options": {"expires": 240},
        }
    if dify_config.EXTERNAL_AGENTS_ENABLED or dify_config.EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED:
        if dify_config.ENABLE_AGENT_CALL_RECOVERY_TASK:
            interval = dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS
            beat_schedule["external-agent-call-recovery"] = {
                "task": "tasks.external_agent_call_task.recover_external_agent_calls",
                "schedule": timedelta(seconds=interval),
                "options": {"queue": "conversation", "expires": max(30, interval * 2)},
            }
        beat_schedule["external_agent_commands"] = {
            "task": "tasks.external_agent_task.drain_external_commands",
            "schedule": timedelta(seconds=1 if dify_config.EXTERNAL_AGENTS_ENABLED else 5),
            "options": {"queue": dify_config.external_agents_control_queue, "expires": 30},
        }
        beat_schedule["external_agent_maintenance"] = {
            "task": "tasks.external_agent_task.maintain_external_agents",
            "schedule": timedelta(seconds=dify_config.EXTERNAL_AGENTS_SWEEP_SECONDS),
            "options": {"queue": dify_config.external_agents_control_queue, "expires": 60},
        }
    if dify_config.ENABLE_EVALUATION_RUN_RECONCILER:
        beat_schedule["evaluation-run-reconciler"] = {
            "task": "tasks.evaluation_task.reconcile_stale_evaluation_runs",
            "schedule": timedelta(minutes=1),
        }
    if dify_config.KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED is True:
        from services.knowledge_fs.background_contract import OPERATION_QUEUES, OPERATION_TASK

        interval = dify_config.KNOWLEDGE_FS_BACKGROUND_POLL_INTERVAL_SECONDS
        for operation, queue in OPERATION_QUEUES.items():
            beat_schedule[f"knowledge_fs_background_{operation}"] = {
                "task": OPERATION_TASK,
                "schedule": timedelta(seconds=interval),
                "kwargs": {"operation": operation},
                # These are recoverable database sweeps, not document messages. Expired wakeups
                # must not replay a backlog of timer ticks after an extended worker outage.
                "options": {"queue": queue, "expires": max(30, interval * 2)},
            }
    from services.knowledge_fs.lifecycle_readiness import get_configured_knowledge_fs_lifecycle_worker_readiness

    if get_configured_knowledge_fs_lifecycle_worker_readiness().ready:
        imports.extend(
            [
                "tasks.knowledge_fs_initial_source_tasks",
                "tasks.knowledge_fs_lifecycle_tasks",
                "tasks.knowledge_fs_source_import_tasks",
            ]
        )
        beat_schedule["knowledge_fs_lifecycle_worker"] = {
            "task": "tasks.knowledge_fs_lifecycle_tasks.run_knowledge_fs_lifecycle_worker",
            "schedule": timedelta(seconds=dify_config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
        beat_schedule["knowledge_fs_staged_upload_cleanup"] = {
            "task": "tasks.knowledge_fs_lifecycle_tasks.cleanup_knowledge_fs_staged_uploads",
            "schedule": timedelta(seconds=dify_config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
        beat_schedule["knowledge_fs_upgrade_recovery"] = {
            "task": "tasks.knowledge_fs_upgrade_tasks.recover_stalled_knowledge_fs_upgrades",
            "schedule": timedelta(seconds=60),
            "options": {"expires": 60},
        }
        beat_schedule["knowledge_fs_upgrade_file_cleanup"] = {
            "task": "tasks.knowledge_fs_upgrade_tasks.cleanup_deferred_knowledge_fs_upgrade_files",
            "schedule": timedelta(seconds=dify_config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
    if dify_config.ENABLE_TRACE_PAYLOAD_SWEEP_TASK:
        beat_schedule["sweep_trace_payloads"] = {
            "task": "tasks.trace_delivery_task.sweep_trace_payloads",
            "schedule": crontab(minute="30", hour="3"),
        }
    if dify_config.OPS_AGENT_TRACE_ENABLED:
        imports.append("tasks.application_trace_task")
    if dify_config.OPS_AGENT_TRACE_ENABLED and dify_config.ENABLE_APPLICATION_TRACE_RECONCILE_TASK:
        beat_schedule["reconcile_application_traces"] = {
            "task": "tasks.application_trace_task.reconcile_application_traces",
            "schedule": timedelta(seconds=30),
            "options": {"expires": 25},
        }
    if dify_config.AGENT_SANDBOX_METERING_ENABLED:
        try:
            interval = int(dify_config.AGENT_SANDBOX_METERING_INTERVAL_SECONDS)
            if interval < 1:
                raise ValueError("collection interval must be positive")
            collection_schedule = timedelta(seconds=interval)
        except (ValueError, OverflowError):
            logger.warning("Skipping sandbox usage schedule: interval must be a valid positive number of seconds")
        else:
            beat_schedule["collect_agent_sandbox_usage"] = {
                "task": "schedule.collect_agent_sandbox_usage.collect_agent_sandbox_usage",
                "schedule": collection_schedule,
                "options": {"expires": interval},
            }
    if dify_config.ENABLE_CONVERSATION_CLEANUP_TASK:
        imports.append("tasks.delete_conversation_task")
        beat_schedule["conversation_cleanup_sweeper"] = {
            "task": "tasks.delete_conversation_task.sweep_deleted_conversations",
            "schedule": timedelta(minutes=dify_config.CONVERSATION_CLEANUP_TASK_INTERVAL),
        }
    if dify_config.ENABLE_GUEST_CONNECTION_CLEANUP_TASK is True:
        interval = dify_config.GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES
        beat_schedule["guest_connection_cleanup"] = {
            "task": "tasks.guest_connection_cleanup_task.cleanup_guest_connections",
            "schedule": timedelta(minutes=interval),
            "options": {"expires": interval * 60},
        }
    if dify_config.ENABLE_CLEAN_EMBEDDING_CACHE_TASK:
        imports.append("schedule.clean_embedding_cache_task")
        beat_schedule["clean_embedding_cache_task"] = {
            "task": "schedule.clean_embedding_cache_task.clean_embedding_cache_task",
            "schedule": crontab(minute="0", hour="2", day_of_month=f"*/{day}"),
        }
    if dify_config.ENABLE_CLEAN_UNUSED_DATASETS_TASK:
        imports.append("schedule.clean_unused_datasets_task")
        beat_schedule["clean_unused_datasets_task"] = {
            "task": "schedule.clean_unused_datasets_task.clean_unused_datasets_task",
            "schedule": crontab(minute="0", hour="3", day_of_month=f"*/{day}"),
        }
    if dify_config.ENABLE_CREATE_TIDB_SERVERLESS_TASK:
        imports.append("schedule.create_tidb_serverless_task")
        beat_schedule["create_tidb_serverless_task"] = {
            "task": "schedule.create_tidb_serverless_task.create_tidb_serverless_task",
            "schedule": crontab(minute="0", hour="*"),
        }
    if dify_config.ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK:
        imports.append("schedule.update_tidb_serverless_status_task")
        beat_schedule["update_tidb_serverless_status_task"] = {
            "task": "schedule.update_tidb_serverless_status_task.update_tidb_serverless_status_task",
            "schedule": timedelta(minutes=10),
        }
    if dify_config.ENABLE_CLEAN_MESSAGES:
        imports.append("schedule.clean_messages")
        beat_schedule["clean_messages"] = {
            "task": "schedule.clean_messages.clean_messages",
            "schedule": crontab(minute="0", hour="4", day_of_month=f"*/{day}"),
        }
    if dify_config.ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK:
        imports.append("schedule.mail_clean_document_notify_task")
        beat_schedule["mail_clean_document_notify_task"] = {
            "task": "schedule.mail_clean_document_notify_task.mail_clean_document_notify_task",
            "schedule": crontab(minute="0", hour="10", day_of_week="1"),
        }
    if dify_config.ENABLE_DATASETS_QUEUE_MONITOR:
        imports.append("schedule.queue_monitor_task")
        beat_schedule["datasets-queue-monitor"] = {
            "task": "schedule.queue_monitor_task.queue_monitor_task",
            "schedule": timedelta(minutes=dify_config.QUEUE_MONITOR_INTERVAL or 30),
        }
    if dify_config.ENABLE_HUMAN_INPUT_TIMEOUT_TASK:
        imports.append("tasks.human_input_timeout_tasks")
        beat_schedule["human_input_form_timeout"] = {
            "task": "human_input_form_timeout.check_and_resume",
            "schedule": timedelta(minutes=dify_config.HUMAN_INPUT_TIMEOUT_TASK_INTERVAL),
        }
    if dify_config.ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK and dify_config.MARKETPLACE_ENABLED:
        imports.extend(("schedule.check_upgradable_plugin_task", "tasks.process_tenant_plugin_autoupgrade_check_task"))
        beat_schedule["check_upgradable_plugin_task"] = {
            "task": "schedule.check_upgradable_plugin_task.check_upgradable_plugin_task",
            "schedule": crontab(minute="*/15"),
        }
    if dify_config.WORKFLOW_LOG_CLEANUP_ENABLED:
        # 2:00 AM every day
        imports.append("schedule.clean_workflow_runlogs_precise")
        beat_schedule["clean_workflow_runlogs_precise"] = {
            "task": "schedule.clean_workflow_runlogs_precise.clean_workflow_runlogs_precise",
            "schedule": crontab(minute="0", hour="2"),
        }
    if dify_config.ENABLE_WORKFLOW_RUN_CLEANUP_TASK:
        # for saas only
        imports.append("schedule.clean_workflow_runs_task")
        beat_schedule["clean_workflow_runs_task"] = {
            "task": "schedule.clean_workflow_runs_task.clean_workflow_runs_task",
            "schedule": crontab(minute="0", hour="0"),
        }
    if dify_config.ENABLE_CLEAN_OAUTH_ACCESS_TOKENS_TASK:
        imports.append("schedule.clean_oauth_access_tokens_task")
        beat_schedule["clean_oauth_access_tokens_task"] = {
            "task": "schedule.clean_oauth_access_tokens_task.clean_oauth_access_tokens_task",
            "schedule": crontab(minute="0", hour="5", day_of_month=f"*/{day}"),
        }
    if dify_config.OPENAPI_MCP_ENABLED:
        imports.append("schedule.clean_file_transfers_task")
        beat_schedule["clean_file_transfers_task"] = {
            "task": "schedule.clean_file_transfers_task.clean_file_transfers_task",
            "schedule": FILE_TRANSFER_CLEAN_INTERVAL,
        }
        beat_schedule["sweep_file_transfers_task"] = {
            "task": "schedule.clean_file_transfers_task.sweep_file_transfers_task",
            "schedule": FILE_TRANSFER_SWEEP_INTERVAL,
        }
    if dify_config.ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK:
        imports.append("schedule.workflow_schedule_task")
        beat_schedule["workflow_schedule_task"] = {
            "task": "schedule.workflow_schedule_task.poll_workflow_schedules",
            "schedule": timedelta(minutes=dify_config.WORKFLOW_SCHEDULE_POLLER_INTERVAL),
        }
    if dify_config.ENABLE_TRIGGER_PROVIDER_REFRESH_TASK:
        imports.append("schedule.trigger_provider_refresh_task")
        beat_schedule["trigger_provider_refresh"] = {
            "task": "schedule.trigger_provider_refresh_task.trigger_provider_refresh",
            "schedule": timedelta(minutes=dify_config.TRIGGER_PROVIDER_REFRESH_INTERVAL),
        }

    if dify_config.ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK:
        imports.append("schedule.update_api_token_last_used_task")
        beat_schedule["batch_update_api_token_last_used"] = {
            "task": "schedule.update_api_token_last_used_task.batch_update_api_token_last_used",
            "schedule": timedelta(minutes=dify_config.API_TOKEN_LAST_USED_UPDATE_INTERVAL),
        }

    if (
        dify_config.DEPLOYMENT_EDITION == DeploymentEdition.COMMUNITY
        and not dify_config.DISABLE_TELEMETRY
        and not dify_config.DO_NOT_TRACK
        and not dify_config.CI
    ):
        imports.append("tasks.community_telemetry_task")
        beat_schedule["community_telemetry_heartbeat"] = {
            "task": "community_telemetry.send_heartbeat",
            "schedule": timedelta(minutes=dify_config.TELEMETRY_HEARTBEAT_INTERVAL_MINUTES),
        }

    if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE and dify_config.ENTERPRISE_TELEMETRY_ENABLED:
        imports.append("tasks.enterprise_telemetry_task")
    celery_app.conf.update(beat_schedule=beat_schedule, imports=imports)

    return celery_app
