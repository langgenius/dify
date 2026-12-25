"""Single source of truth for Celery Beat task definitions, routes, and schedules.

This module intentionally avoids importing Flask, SQLAlchemy, models, services,
or task implementation modules at import time so that both the full Dify
application (`extensions.ext_celery.init_app`) and the lightweight Celery Beat
entrypoint (`celery_beat_entrypoint`) consume the exact same Beat task names,
queues, schedules, and routing rules without duplicating definitions or pulling
the full API runtime into Beat processes.

Invariants:
- Every Beat-scheduled task has one canonical ``BeatTaskSpec`` (or dynamic
  contract such as ``OPERATION_TASK`` / ``OPERATION_QUEUES``) shared between
  task decorators and Beat routing.
- Every entry emitted in ``beat_schedule`` resolves to a non-empty queue via
  either explicit ``options["queue"]`` or ``task_routes``, ensuring Beat can
  dispatch via ``send_task`` without importing task implementation modules and
  never falls back to Celery's default ``"celery"`` queue.
"""

from __future__ import annotations

import fnmatch
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final, NotRequired

from celery.schedules import crontab
from typing_extensions import TypedDict

logger = logging.getLogger(__name__)

KNOWLEDGE_FS_UPGRADE_QUEUE: Final[str] = "knowledge_fs_upgrade"
FILE_TRANSFER_CLEAN_INTERVAL: Final[timedelta] = timedelta(minutes=10)
# Lists every stored transfer file, so it runs rarely; it only catches bytes a failed write left behind.
FILE_TRANSFER_SWEEP_INTERVAL: Final[timedelta] = timedelta(days=1)


class CeleryBeatScheduleEntry(TypedDict):
    task: str
    schedule: crontab | timedelta
    kwargs: NotRequired[dict[str, str]]
    options: NotRequired[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class StaticQueueBeatTask:
    """Canonical identity and fixed queue for a Beat-scheduled task.

    Both task decorators and Beat ``task_routes`` consume this single
    definition so worker queues and Beat routes cannot drift.
    """

    name: str
    queue: str


@dataclass(frozen=True, slots=True)
class DynamicQueueBeatTask:
    """Canonical identity for a Beat-scheduled task whose queue comes from deployment config.

    Queue routing for these tasks is resolved dynamically from ``dify_config``
    (e.g. ``OPS_TRACE_QUEUE`` or ``external_agents_control_queue``) inside
    ``build_celery_task_routes``.
    """

    name: str


type BeatTaskSpec = StaticQueueBeatTask | DynamicQueueBeatTask


# Canonical Beat task specifications shared by task decorators, Beat schedules, and task_routes.
LOG_EXPORT_QUEUE_RECOVERY_TASK: Final = StaticQueueBeatTask(
    name="tasks.log_export_tasks.recover_log_export_queues",
    queue="retention",
)
EXTERNAL_AGENT_COMMANDS_TASK: Final = DynamicQueueBeatTask(
    name="tasks.external_agent_task.drain_external_commands",
)
EXTERNAL_AGENT_MAINTENANCE_TASK: Final = DynamicQueueBeatTask(
    name="tasks.external_agent_task.maintain_external_agents",
)
EVALUATION_RUN_RECONCILER_TASK: Final = StaticQueueBeatTask(
    name="tasks.evaluation_task.reconcile_stale_evaluation_runs",
    queue="evaluation",
)
KNOWLEDGE_FS_LIFECYCLE_WORKER_TASK: Final = StaticQueueBeatTask(
    name="tasks.knowledge_fs_lifecycle_tasks.run_knowledge_fs_lifecycle_worker",
    queue="knowledge_fs_lifecycle",
)
KNOWLEDGE_FS_STAGED_UPLOAD_CLEANUP_TASK: Final = StaticQueueBeatTask(
    name="tasks.knowledge_fs_lifecycle_tasks.cleanup_knowledge_fs_staged_uploads",
    queue="knowledge_fs_lifecycle",
)
KNOWLEDGE_FS_UPGRADE_RECOVERY_TASK: Final = StaticQueueBeatTask(
    name="tasks.knowledge_fs_upgrade_tasks.recover_stalled_knowledge_fs_upgrades",
    queue=KNOWLEDGE_FS_UPGRADE_QUEUE,
)
KNOWLEDGE_FS_UPGRADE_FILE_CLEANUP_TASK: Final = StaticQueueBeatTask(
    name="tasks.knowledge_fs_upgrade_tasks.cleanup_deferred_knowledge_fs_upgrade_files",
    queue=KNOWLEDGE_FS_UPGRADE_QUEUE,
)
TRACE_PAYLOAD_SWEEP_TASK: Final = DynamicQueueBeatTask(
    name="tasks.trace_delivery_task.sweep_trace_payloads",
)
APPLICATION_TRACE_RECONCILE_TASK: Final = DynamicQueueBeatTask(
    name="tasks.application_trace_task.reconcile_application_traces",
)
COLLECT_AGENT_SANDBOX_USAGE_TASK: Final = DynamicQueueBeatTask(
    name="schedule.collect_agent_sandbox_usage.collect_agent_sandbox_usage",
)
CONVERSATION_CLEANUP_SWEEPER_TASK: Final = StaticQueueBeatTask(
    name="tasks.delete_conversation_task.sweep_deleted_conversations",
    queue="conversation",
)
GUEST_CONNECTION_CLEANUP_TASK: Final = StaticQueueBeatTask(
    name="tasks.guest_connection_cleanup_task.cleanup_guest_connections",
    queue="retention",
)
CLEAN_EMBEDDING_CACHE_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_embedding_cache_task.clean_embedding_cache_task",
    queue="dataset",
)
CLEAN_UNUSED_DATASETS_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_unused_datasets_task.clean_unused_datasets_task",
    queue="dataset",
)
CREATE_TIDB_SERVERLESS_TASK: Final = StaticQueueBeatTask(
    name="schedule.create_tidb_serverless_task.create_tidb_serverless_task",
    queue="dataset",
)
UPDATE_TIDB_SERVERLESS_STATUS_TASK: Final = StaticQueueBeatTask(
    name="schedule.update_tidb_serverless_status_task.update_tidb_serverless_status_task",
    queue="dataset",
)
CLEAN_MESSAGES_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_messages.clean_messages",
    queue="retention",
)
MAIL_CLEAN_DOCUMENT_NOTIFY_TASK: Final = StaticQueueBeatTask(
    name="schedule.mail_clean_document_notify_task.mail_clean_document_notify_task",
    queue="dataset",
)
DATASETS_QUEUE_MONITOR_TASK: Final = StaticQueueBeatTask(
    name="schedule.queue_monitor_task.queue_monitor_task",
    queue="monitor",
)
HUMAN_INPUT_FORM_TIMEOUT_TASK: Final = StaticQueueBeatTask(
    name="human_input_form_timeout.check_and_resume",
    queue="schedule_executor",
)
DIFY_BUILDER_RECONCILE_TASK: Final = StaticQueueBeatTask(
    name="schedule.dify_builder_reconcile_task.reconcile_interrupted_sessions",
    queue="dify_builder",
)
CHECK_UPGRADABLE_PLUGIN_TASK: Final = StaticQueueBeatTask(
    name="schedule.check_upgradable_plugin_task.check_upgradable_plugin_task",
    queue="plugin",
)
CLEAN_WORKFLOW_RUNLOGS_PRECISE_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_workflow_runlogs_precise.clean_workflow_runlogs_precise",
    queue="retention",
)
CLEAN_WORKFLOW_RUNS_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_workflow_runs_task.clean_workflow_runs_task",
    queue="retention",
)
CLEAN_OAUTH_ACCESS_TOKENS_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_oauth_access_tokens_task.clean_oauth_access_tokens_task",
    queue="retention",
)
CLEAN_FILE_TRANSFERS_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_file_transfers_task.clean_file_transfers_task",
    queue="retention",
)
SWEEP_FILE_TRANSFERS_TASK: Final = StaticQueueBeatTask(
    name="schedule.clean_file_transfers_task.sweep_file_transfers_task",
    queue="retention",
)
WORKFLOW_SCHEDULE_POLLER_TASK: Final = StaticQueueBeatTask(
    name="schedule.workflow_schedule_task.poll_workflow_schedules",
    queue="schedule_poller",
)
TRIGGER_PROVIDER_REFRESH_TASK: Final = StaticQueueBeatTask(
    name="schedule.trigger_provider_refresh_task.trigger_provider_refresh",
    queue="trigger_refresh_publisher",
)
UPDATE_API_TOKEN_LAST_USED_TASK: Final = StaticQueueBeatTask(
    name="schedule.update_api_token_last_used_task.batch_update_api_token_last_used",
    queue="api_token",
)
COMMUNITY_TELEMETRY_HEARTBEAT_TASK: Final = StaticQueueBeatTask(
    name="community_telemetry.send_heartbeat",
    queue="schedule_executor",
)

BEAT_TASK_SPECS: Final[tuple[BeatTaskSpec, ...]] = (
    LOG_EXPORT_QUEUE_RECOVERY_TASK,
    EXTERNAL_AGENT_COMMANDS_TASK,
    EXTERNAL_AGENT_MAINTENANCE_TASK,
    EVALUATION_RUN_RECONCILER_TASK,
    KNOWLEDGE_FS_LIFECYCLE_WORKER_TASK,
    KNOWLEDGE_FS_STAGED_UPLOAD_CLEANUP_TASK,
    KNOWLEDGE_FS_UPGRADE_RECOVERY_TASK,
    KNOWLEDGE_FS_UPGRADE_FILE_CLEANUP_TASK,
    TRACE_PAYLOAD_SWEEP_TASK,
    APPLICATION_TRACE_RECONCILE_TASK,
    COLLECT_AGENT_SANDBOX_USAGE_TASK,
    CONVERSATION_CLEANUP_SWEEPER_TASK,
    GUEST_CONNECTION_CLEANUP_TASK,
    CLEAN_EMBEDDING_CACHE_TASK,
    CLEAN_UNUSED_DATASETS_TASK,
    CREATE_TIDB_SERVERLESS_TASK,
    UPDATE_TIDB_SERVERLESS_STATUS_TASK,
    CLEAN_MESSAGES_TASK,
    MAIL_CLEAN_DOCUMENT_NOTIFY_TASK,
    DATASETS_QUEUE_MONITOR_TASK,
    HUMAN_INPUT_FORM_TIMEOUT_TASK,
    DIFY_BUILDER_RECONCILE_TASK,
    CHECK_UPGRADABLE_PLUGIN_TASK,
    CLEAN_WORKFLOW_RUNLOGS_PRECISE_TASK,
    CLEAN_WORKFLOW_RUNS_TASK,
    CLEAN_OAUTH_ACCESS_TOKENS_TASK,
    CLEAN_FILE_TRANSFERS_TASK,
    SWEEP_FILE_TRANSFERS_TASK,
    WORKFLOW_SCHEDULE_POLLER_TASK,
    TRIGGER_PROVIDER_REFRESH_TASK,
    UPDATE_API_TOKEN_LAST_USED_TASK,
    COMMUNITY_TELEMETRY_HEARTBEAT_TASK,
)


@dataclass(frozen=True, slots=True)
class CeleryBeatConfiguration:
    """Resolved Beat schedule, task routes, and conditional worker imports.

    Preconditions: produced by ``build_celery_beat_configuration``.
    Postconditions: every entry in ``beat_schedule`` resolves to a non-empty
    queue via either ``entry["options"]["queue"]`` or ``task_routes``.
    """

    beat_schedule: dict[str, CeleryBeatScheduleEntry]
    task_routes: dict[str, dict[str, Any]]
    conditional_worker_imports: tuple[str, ...]


def build_celery_task_routes(config: Any) -> dict[str, dict[str, Any]]:
    """Build the canonical Celery ``task_routes`` table from config and static Beat specs.

    Preconditions: ``config`` exposes ``external_agents_control_queue``,
    ``EXTERNAL_AGENTS_QUEUE``, and ``OPS_TRACE_QUEUE``.
    Postconditions: returns a fresh route mapping covering both dynamic
    config-driven routes and every static-queue ``BeatTaskSpec``.
    """
    routes: dict[str, dict[str, Any]] = {
        EXTERNAL_AGENT_COMMANDS_TASK.name: {"queue": config.external_agents_control_queue},
        EXTERNAL_AGENT_MAINTENANCE_TASK.name: {"queue": config.external_agents_control_queue},
        "tasks.external_agent_task.execute_external_trace_delivery": {"queue": config.OPS_TRACE_QUEUE},
        "tasks.external_agent_task.*": {"queue": config.EXTERNAL_AGENTS_QUEUE},
        "tasks.trace_delivery_task.*": {"queue": config.OPS_TRACE_QUEUE},
        "tasks.application_trace_task.*": {"queue": config.OPS_TRACE_QUEUE},
        COLLECT_AGENT_SANDBOX_USAGE_TASK.name: {"queue": config.OPS_TRACE_QUEUE},
    }
    for spec in BEAT_TASK_SPECS:
        if isinstance(spec, StaticQueueBeatTask):
            routes[spec.name] = {"queue": spec.queue}
    return routes


def _is_non_empty_queue(queue: Any) -> bool:
    """Return True when ``queue`` represents a non-empty queue name."""
    if queue is None:
        return False
    if isinstance(queue, str):
        return bool(queue.strip())
    return True


def _resolve_route_queue(task_name: str, task_routes: Mapping[str, Mapping[str, Any]]) -> Any:
    """Find the queue configured for ``task_name`` in ``task_routes`` (exact or glob match)."""
    exact = task_routes.get(task_name)
    if exact is not None:
        return exact.get("queue")
    for pattern, route in task_routes.items():
        if fnmatch.fnmatchcase(task_name, pattern):
            return route.get("queue")
    return None


def _validate_beat_schedule_routes(
    beat_schedule: Mapping[str, CeleryBeatScheduleEntry],
    task_routes: Mapping[str, Mapping[str, Any]],
) -> None:
    """Enforce that every Beat entry resolves to an explicit queue without task imports.

    Preconditions: ``beat_schedule`` and ``task_routes`` have been built from
    the same configuration snapshot.
    Postconditions: returns ``None`` if every schedule entry resolves to a
    non-empty queue; otherwise raises ``ValueError`` listing unrouted entries.
    """
    unrouted: list[str] = []
    for schedule_name, entry in beat_schedule.items():
        options = entry.get("options")
        entry_queue = options.get("queue") if isinstance(options, Mapping) else None
        route_queue = _resolve_route_queue(entry["task"], task_routes)
        if not (_is_non_empty_queue(entry_queue) or _is_non_empty_queue(route_queue)):
            unrouted.append(f"{schedule_name} ({entry['task']})")
    if unrouted:
        raise ValueError(
            "Every Celery Beat schedule entry must specify an explicit queue via BeatTaskSpec, "
            f"task_routes, or schedule options; missing queue for: {', '.join(unrouted)}"
        )


def build_celery_beat_configuration(
    config: Any,
    *,
    community_telemetry_enabled: bool,
) -> CeleryBeatConfiguration:
    """Build the single-source-of-truth Beat schedule, routes, and conditional worker imports.

    Preconditions: ``config`` is ``dify_config`` (or a test double exposing the
    same schedule feature-flag attributes) and ``community_telemetry_enabled``
    reflects the deployment edition and telemetry opt-out policy.
    Postconditions: returns an immutable ``CeleryBeatConfiguration`` whose
    ``beat_schedule`` entries are guaranteed to route to explicit queues even
    when Celery Beat does not import task implementation modules.
    """
    day = config.CELERY_BEAT_SCHEDULER_TIME
    beat_schedule: dict[str, CeleryBeatScheduleEntry] = {}
    conditional_imports: list[str] = []

    # if you add a new task, please add the switch to CeleryScheduleTasksConfig
    if config.ENABLE_LOG_EXPORT_QUEUE_RECOVERY_TASK:
        beat_schedule["log-export-queue-recovery"] = {
            "task": LOG_EXPORT_QUEUE_RECOVERY_TASK.name,
            "schedule": timedelta(minutes=5),
            "options": {"expires": 240},
        }
    if config.EXTERNAL_AGENTS_ENABLED or config.EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED:
        beat_schedule["external_agent_commands"] = {
            "task": EXTERNAL_AGENT_COMMANDS_TASK.name,
            "schedule": timedelta(seconds=1 if config.EXTERNAL_AGENTS_ENABLED else 5),
            "options": {"queue": config.external_agents_control_queue, "expires": 30},
        }
        beat_schedule["external_agent_maintenance"] = {
            "task": EXTERNAL_AGENT_MAINTENANCE_TASK.name,
            "schedule": timedelta(seconds=config.EXTERNAL_AGENTS_SWEEP_SECONDS),
            "options": {"queue": config.external_agents_control_queue, "expires": 60},
        }
    if config.ENABLE_EVALUATION_RUN_RECONCILER:
        beat_schedule["evaluation-run-reconciler"] = {
            "task": EVALUATION_RUN_RECONCILER_TASK.name,
            "schedule": timedelta(minutes=1),
        }
    if config.KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED is True:
        from services.knowledge_fs.background_contract import OPERATION_QUEUES, OPERATION_TASK

        interval = config.KNOWLEDGE_FS_BACKGROUND_POLL_INTERVAL_SECONDS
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
        conditional_imports.extend(
            (
                "tasks.knowledge_fs_initial_source_tasks",
                "tasks.knowledge_fs_lifecycle_tasks",
                "tasks.knowledge_fs_source_import_tasks",
            )
        )
        beat_schedule["knowledge_fs_lifecycle_worker"] = {
            "task": KNOWLEDGE_FS_LIFECYCLE_WORKER_TASK.name,
            "schedule": timedelta(seconds=config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
        beat_schedule["knowledge_fs_staged_upload_cleanup"] = {
            "task": KNOWLEDGE_FS_STAGED_UPLOAD_CLEANUP_TASK.name,
            "schedule": timedelta(seconds=config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
        beat_schedule["knowledge_fs_upgrade_recovery"] = {
            "task": KNOWLEDGE_FS_UPGRADE_RECOVERY_TASK.name,
            "schedule": timedelta(seconds=60),
            "options": {"expires": 60},
        }
        beat_schedule["knowledge_fs_upgrade_file_cleanup"] = {
            "task": KNOWLEDGE_FS_UPGRADE_FILE_CLEANUP_TASK.name,
            "schedule": timedelta(seconds=config.KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS),
        }
    if config.ENABLE_TRACE_PAYLOAD_SWEEP_TASK:
        beat_schedule["sweep_trace_payloads"] = {
            "task": TRACE_PAYLOAD_SWEEP_TASK.name,
            "schedule": crontab(minute="30", hour="3"),
        }
    if config.OPS_AGENT_TRACE_ENABLED:
        conditional_imports.append("tasks.application_trace_task")
    if config.OPS_AGENT_TRACE_ENABLED and config.ENABLE_APPLICATION_TRACE_RECONCILE_TASK:
        beat_schedule["reconcile_application_traces"] = {
            "task": APPLICATION_TRACE_RECONCILE_TASK.name,
            "schedule": timedelta(seconds=30),
            "options": {"expires": 25},
        }
    if config.AGENT_SANDBOX_METERING_ENABLED:
        try:
            interval = int(config.AGENT_SANDBOX_METERING_INTERVAL_SECONDS)
            if interval < 1:
                raise ValueError("collection interval must be positive")
            collection_schedule = timedelta(seconds=interval)
        except (ValueError, OverflowError):
            logger.warning("Skipping sandbox usage schedule: interval must be a valid positive number of seconds")
        else:
            beat_schedule["collect_agent_sandbox_usage"] = {
                "task": COLLECT_AGENT_SANDBOX_USAGE_TASK.name,
                "schedule": collection_schedule,
                "options": {"expires": interval},
            }
    if config.ENABLE_CONVERSATION_CLEANUP_TASK:
        conditional_imports.append("tasks.delete_conversation_task")
        beat_schedule["conversation_cleanup_sweeper"] = {
            "task": CONVERSATION_CLEANUP_SWEEPER_TASK.name,
            "schedule": timedelta(minutes=config.CONVERSATION_CLEANUP_TASK_INTERVAL),
        }
    if config.ENABLE_GUEST_CONNECTION_CLEANUP_TASK is True:
        interval = config.GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES
        beat_schedule["guest_connection_cleanup"] = {
            "task": GUEST_CONNECTION_CLEANUP_TASK.name,
            "schedule": timedelta(minutes=interval),
            "options": {"expires": interval * 60},
        }
    if config.ENABLE_CLEAN_EMBEDDING_CACHE_TASK:
        conditional_imports.append("schedule.clean_embedding_cache_task")
        beat_schedule["clean_embedding_cache_task"] = {
            "task": CLEAN_EMBEDDING_CACHE_TASK.name,
            "schedule": crontab(minute="0", hour="2", day_of_month=f"*/{day}"),
        }
    if config.ENABLE_CLEAN_UNUSED_DATASETS_TASK:
        conditional_imports.append("schedule.clean_unused_datasets_task")
        beat_schedule["clean_unused_datasets_task"] = {
            "task": CLEAN_UNUSED_DATASETS_TASK.name,
            "schedule": crontab(minute="0", hour="3", day_of_month=f"*/{day}"),
        }
    if config.ENABLE_CREATE_TIDB_SERVERLESS_TASK:
        conditional_imports.append("schedule.create_tidb_serverless_task")
        beat_schedule["create_tidb_serverless_task"] = {
            "task": CREATE_TIDB_SERVERLESS_TASK.name,
            "schedule": crontab(minute="0", hour="*"),
        }
    if config.ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK:
        conditional_imports.append("schedule.update_tidb_serverless_status_task")
        beat_schedule["update_tidb_serverless_status_task"] = {
            "task": UPDATE_TIDB_SERVERLESS_STATUS_TASK.name,
            "schedule": timedelta(minutes=10),
        }
    if config.ENABLE_CLEAN_MESSAGES:
        conditional_imports.append("schedule.clean_messages")
        beat_schedule["clean_messages"] = {
            "task": CLEAN_MESSAGES_TASK.name,
            "schedule": crontab(minute="0", hour="4", day_of_month=f"*/{day}"),
        }
    if config.ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK:
        conditional_imports.append("schedule.mail_clean_document_notify_task")
        beat_schedule["mail_clean_document_notify_task"] = {
            "task": MAIL_CLEAN_DOCUMENT_NOTIFY_TASK.name,
            "schedule": crontab(minute="0", hour="10", day_of_week="1"),
        }
    if config.ENABLE_DATASETS_QUEUE_MONITOR:
        conditional_imports.append("schedule.queue_monitor_task")
        beat_schedule["datasets-queue-monitor"] = {
            "task": DATASETS_QUEUE_MONITOR_TASK.name,
            "schedule": timedelta(minutes=config.QUEUE_MONITOR_INTERVAL or 30),
        }
    if config.ENABLE_HUMAN_INPUT_TIMEOUT_TASK:
        conditional_imports.append("tasks.human_input_timeout_tasks")
        beat_schedule["human_input_form_timeout"] = {
            "task": HUMAN_INPUT_FORM_TIMEOUT_TASK.name,
            "schedule": timedelta(minutes=config.HUMAN_INPUT_TIMEOUT_TASK_INTERVAL),
        }
    if config.ENABLE_DIFY_BUILDER_RECONCILER:
        conditional_imports.append("schedule.dify_builder_reconcile_task")
        beat_schedule["dify_builder_reconcile"] = {
            "task": DIFY_BUILDER_RECONCILE_TASK.name,
            "schedule": timedelta(minutes=config.DIFY_BUILDER_RECONCILE_INTERVAL),
        }
    if config.ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK and config.MARKETPLACE_ENABLED:
        conditional_imports.extend(
            ("schedule.check_upgradable_plugin_task", "tasks.process_tenant_plugin_autoupgrade_check_task")
        )
        beat_schedule["check_upgradable_plugin_task"] = {
            "task": CHECK_UPGRADABLE_PLUGIN_TASK.name,
            "schedule": crontab(minute="*/15"),
        }
    if config.WORKFLOW_LOG_CLEANUP_ENABLED:
        # 2:00 AM every day
        conditional_imports.append("schedule.clean_workflow_runlogs_precise")
        beat_schedule["clean_workflow_runlogs_precise"] = {
            "task": CLEAN_WORKFLOW_RUNLOGS_PRECISE_TASK.name,
            "schedule": crontab(minute="0", hour="2"),
        }
    if config.ENABLE_WORKFLOW_RUN_CLEANUP_TASK:
        # for saas only
        conditional_imports.append("schedule.clean_workflow_runs_task")
        beat_schedule["clean_workflow_runs_task"] = {
            "task": CLEAN_WORKFLOW_RUNS_TASK.name,
            "schedule": crontab(minute="0", hour="0"),
        }
    if config.ENABLE_CLEAN_OAUTH_ACCESS_TOKENS_TASK:
        conditional_imports.append("schedule.clean_oauth_access_tokens_task")
        beat_schedule["clean_oauth_access_tokens_task"] = {
            "task": CLEAN_OAUTH_ACCESS_TOKENS_TASK.name,
            "schedule": crontab(minute="0", hour="5", day_of_month=f"*/{day}"),
        }
    if config.OPENAPI_MCP_ENABLED:
        conditional_imports.append("schedule.clean_file_transfers_task")
        beat_schedule["clean_file_transfers_task"] = {
            "task": CLEAN_FILE_TRANSFERS_TASK.name,
            "schedule": FILE_TRANSFER_CLEAN_INTERVAL,
        }
        beat_schedule["sweep_file_transfers_task"] = {
            "task": SWEEP_FILE_TRANSFERS_TASK.name,
            "schedule": FILE_TRANSFER_SWEEP_INTERVAL,
        }
    if config.ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK:
        conditional_imports.append("schedule.workflow_schedule_task")
        beat_schedule["workflow_schedule_task"] = {
            "task": WORKFLOW_SCHEDULE_POLLER_TASK.name,
            "schedule": timedelta(minutes=config.WORKFLOW_SCHEDULE_POLLER_INTERVAL),
        }
    if config.ENABLE_TRIGGER_PROVIDER_REFRESH_TASK:
        conditional_imports.append("schedule.trigger_provider_refresh_task")
        beat_schedule["trigger_provider_refresh"] = {
            "task": TRIGGER_PROVIDER_REFRESH_TASK.name,
            "schedule": timedelta(minutes=config.TRIGGER_PROVIDER_REFRESH_INTERVAL),
        }
    if config.ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK:
        conditional_imports.append("schedule.update_api_token_last_used_task")
        beat_schedule["batch_update_api_token_last_used"] = {
            "task": UPDATE_API_TOKEN_LAST_USED_TASK.name,
            "schedule": timedelta(minutes=config.API_TOKEN_LAST_USED_UPDATE_INTERVAL),
        }
    if community_telemetry_enabled:
        conditional_imports.append("tasks.community_telemetry_task")
        beat_schedule["community_telemetry_heartbeat"] = {
            "task": COMMUNITY_TELEMETRY_HEARTBEAT_TASK.name,
            "schedule": timedelta(minutes=config.TELEMETRY_HEARTBEAT_INTERVAL_MINUTES),
        }

    task_routes = build_celery_task_routes(config)
    _validate_beat_schedule_routes(beat_schedule, task_routes)
    return CeleryBeatConfiguration(
        beat_schedule=beat_schedule,
        task_routes=task_routes,
        conditional_worker_imports=tuple(conditional_imports),
    )
