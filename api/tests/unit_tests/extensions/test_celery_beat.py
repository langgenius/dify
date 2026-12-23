"""Unit tests for the SSOT Celery Beat catalog and lightweight Beat entrypoint."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from queue import Empty
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from celery.beat import ScheduleEntry
from celery.contrib.testing.app import TestApp, setup_default_app
from kombu.simple import SimpleQueue

from dify_app import DifyApp
from enums import DeploymentEdition
from extensions.celery_beat import (
    BEAT_TASK_SPECS,
    COMMUNITY_TELEMETRY_HEARTBEAT_TASK,
    BeatTaskSpec,
    CeleryBeatScheduleEntry,
    DynamicQueueBeatTask,
    StaticQueueBeatTask,
    _validate_beat_schedule_routes,
)
from extensions.ext_celery import (
    _enqueue_initial_community_telemetry_heartbeat,
    create_beat_celery_app,
    init_app,
)
from services.knowledge_fs.background_contract import OPERATION_QUEUES
from services.knowledge_fs.lifecycle_readiness import KnowledgeFSLifecycleWorkerReadiness
from tests.helpers.unit.config_override import config_overrides_context

_API_ROOT = Path(__file__).resolve().parents[3]


def _all_beat_overrides(*, enabled: bool) -> dict[str, object]:
    """Build a deterministic config override dict toggling every Beat schedule switch."""
    return {
        "CELERY_BROKER_URL": "memory://",
        "CELERY_BACKEND": "disabled",
        "CELERY_USE_SENTINEL": False,
        "REDIS_KEY_PREFIX": "beat-ssot-test",
        "LOG_TZ": "Asia/Shanghai",
        "LOG_FILE": None,
        "CELERY_BEAT_SCHEDULER_TIME": 1,
        "CELERY_BROKER_VISIBILITY_TIMEOUT": 10800,
        "OPS_TRACE_QUEUE": "ops_trace_custom",
        "EXTERNAL_AGENTS_ENABLED": enabled,
        "EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED": False,
        "EXTERNAL_AGENTS_QUEUE": "ext_runtime_q",
        "EXTERNAL_AGENTS_CONTROL_QUEUE": "ext_control_q",
        "EXTERNAL_AGENTS_SWEEP_SECONDS": 45,
        "ENABLE_LOG_EXPORT_QUEUE_RECOVERY_TASK": enabled,
        "ENABLE_EVALUATION_RUN_RECONCILER": enabled,
        "KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED": enabled,
        "KNOWLEDGE_FS_BACKGROUND_POLL_INTERVAL_SECONDS": 5,
        "KNOWLEDGE_FS_BACKGROUND_TASK_TIMEOUT_SECONDS": 7200,
        "KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS": 3,
        "ENABLE_TRACE_PAYLOAD_SWEEP_TASK": enabled,
        "OPS_AGENT_TRACE_ENABLED": enabled,
        "ENABLE_APPLICATION_TRACE_RECONCILE_TASK": enabled,
        "AGENT_SANDBOX_METERING_ENABLED": enabled,
        "AGENT_SANDBOX_METERING_INTERVAL_SECONDS": 60,
        "ENABLE_CONVERSATION_CLEANUP_TASK": enabled,
        "CONVERSATION_CLEANUP_TASK_INTERVAL": 5,
        "ENABLE_GUEST_CONNECTION_CLEANUP_TASK": enabled,
        "GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES": 30,
        "ENABLE_CLEAN_EMBEDDING_CACHE_TASK": enabled,
        "ENABLE_CLEAN_UNUSED_DATASETS_TASK": enabled,
        "ENABLE_CREATE_TIDB_SERVERLESS_TASK": enabled,
        "ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK": enabled,
        "ENABLE_CLEAN_MESSAGES": enabled,
        "ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK": enabled,
        "ENABLE_DATASETS_QUEUE_MONITOR": enabled,
        "QUEUE_MONITOR_INTERVAL": 15,
        "ENABLE_HUMAN_INPUT_TIMEOUT_TASK": enabled,
        "HUMAN_INPUT_TIMEOUT_TASK_INTERVAL": 2,
        "ENABLE_DIFY_BUILDER_RECONCILER": enabled,
        "DIFY_BUILDER_RECONCILE_INTERVAL": 5,
        "ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK": enabled,
        "MARKETPLACE_ENABLED": enabled,
        "WORKFLOW_LOG_CLEANUP_ENABLED": enabled,
        "ENABLE_WORKFLOW_RUN_CLEANUP_TASK": enabled,
        "ENABLE_CLEAN_OAUTH_ACCESS_TOKENS_TASK": enabled,
        "OPENAPI_MCP_ENABLED": enabled,
        "ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK": enabled,
        "WORKFLOW_SCHEDULE_POLLER_INTERVAL": 1,
        "ENABLE_TRIGGER_PROVIDER_REFRESH_TASK": enabled,
        "TRIGGER_PROVIDER_REFRESH_INTERVAL": 10,
        "ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK": enabled,
        "API_TOKEN_LAST_USED_UPDATE_INTERVAL": 20,
        "DEPLOYMENT_EDITION": DeploymentEdition.COMMUNITY if enabled else DeploymentEdition.ENTERPRISE,
        "DISABLE_TELEMETRY": not enabled,
        "DO_NOT_TRACK": not enabled,
        "CI": not enabled,
        "TELEMETRY_HEARTBEAT_INTERVAL_MINUTES": 60,
        "ENTERPRISE_TELEMETRY_ENABLED": False,
    }


@pytest.mark.parametrize("enabled", [False, True], ids=["all-disabled", "all-enabled"])
def test_beat_app_and_full_app_share_identical_schedule_routes_and_broker_settings(enabled: bool) -> None:
    """Lightweight Beat and full Flask Celery init must produce identical Beat configuration."""
    readiness = KnowledgeFSLifecycleWorkerReadiness(ready=enabled, blockers=() if enabled else ("disabled",))
    with (
        setup_default_app(TestApp()),
        config_overrides_context(**_all_beat_overrides(enabled=enabled)),
        patch(
            "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
            return_value=readiness,
        ),
    ):
        beat_celery = create_beat_celery_app()
        full_celery = init_app(DifyApp(__name__))
        try:
            assert beat_celery.conf.beat_schedule == full_celery.conf.beat_schedule
            assert beat_celery.conf.task_routes == full_celery.conf.task_routes
            assert beat_celery.conf.broker_transport_options == full_celery.conf.broker_transport_options
            assert beat_celery.conf.timezone == full_celery.conf.timezone
            assert beat_celery.conf.imports == ()
            assert len(full_celery.conf.imports) > 0
            if enabled:
                assert len(beat_celery.conf.beat_schedule) == len(BEAT_TASK_SPECS) + len(OPERATION_QUEUES)
            else:
                assert beat_celery.conf.beat_schedule == {}
        finally:
            beat_celery.close()
            full_celery.close()


def test_every_scheduled_entry_resolves_to_non_default_queue_in_lightweight_beat() -> None:
    """Every enabled Beat entry must route to an explicit queue via Celery's AMQP router without task imports."""
    readiness = KnowledgeFSLifecycleWorkerReadiness(ready=True, blockers=())
    with (
        setup_default_app(TestApp()),
        config_overrides_context(**_all_beat_overrides(enabled=True)),
        patch(
            "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
            return_value=readiness,
        ),
    ):
        beat_celery = create_beat_celery_app()
        try:
            for schedule_name, entry in beat_celery.conf.beat_schedule.items():
                task_name = entry["task"]
                options = dict(entry.get("options", {}))
                routed = beat_celery.amqp.router.route(options, task_name, kwargs=entry.get("kwargs"))
                queue_obj = routed.get("queue")
                queue_name = getattr(queue_obj, "name", queue_obj)
                assert isinstance(queue_name, str), (
                    f"Beat schedule entry {schedule_name!r} ({task_name!r}) routed to non-string queue {queue_name!r}"
                )
                assert queue_name != "", f"Beat schedule entry {schedule_name!r} ({task_name!r}) routed to empty queue"
                assert queue_name != "celery", (
                    f"Beat schedule entry {schedule_name!r} ({task_name!r}) fell back to default 'celery' queue"
                )
        finally:
            beat_celery.close()


def _task_decorator_bindings(path: Path) -> dict[str, tuple[str | None, str | None]]:
    """Extract ``(name_spec_symbol, queue_spec_symbol)`` from Celery task decorators referencing BeatTaskSpec."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported_specs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "extensions.celery_beat":
            imported_specs.update(alias.asname or alias.name for alias in node.names)

    bindings: dict[str, tuple[str | None, str | None]] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    kw_map = {kw.arg: kw.value for kw in dec.keywords if kw.arg is not None}
                    name_expr = kw_map.get("name")
                    queue_expr = kw_map.get("queue")
                    name_sym = (
                        name_expr.value.id
                        if isinstance(name_expr, ast.Attribute)
                        and name_expr.attr == "name"
                        and isinstance(name_expr.value, ast.Name)
                        and name_expr.value.id in imported_specs
                        else None
                    )
                    queue_sym = (
                        queue_expr.value.id
                        if isinstance(queue_expr, ast.Attribute)
                        and queue_expr.attr == "queue"
                        and isinstance(queue_expr.value, ast.Name)
                        and queue_expr.value.id in imported_specs
                        else None
                    )
                    if name_sym is not None:
                        bindings[name_sym] = (name_sym, queue_sym)
    return bindings


def test_every_beat_task_decorator_consumes_canonical_ssot_spec() -> None:
    """All Beat task decorators across schedule/ and tasks/ must reference their canonical BeatTaskSpec."""
    import extensions.celery_beat as beat_module

    spec_symbols: dict[str, BeatTaskSpec] = {
        symbol: value
        for symbol, value in vars(beat_module).items()
        if isinstance(value, StaticQueueBeatTask | DynamicQueueBeatTask)
    }
    assert set(spec_symbols.values()) == set(BEAT_TASK_SPECS)

    discovered: dict[str, tuple[str | None, str | None]] = {}
    for directory in (_API_ROOT / "schedule", _API_ROOT / "tasks"):
        for py_file in sorted(directory.glob("*.py")):
            discovered.update(_task_decorator_bindings(py_file))

    for symbol, spec in spec_symbols.items():
        assert symbol in discovered, f"Task decorator for {symbol} ({spec.name}) must reference {symbol}.name"
        name_sym, queue_sym = discovered[symbol]
        assert name_sym == symbol
        if isinstance(spec, StaticQueueBeatTask):
            assert queue_sym == symbol, (
                f"Static-queue task decorator for {symbol} ({spec.name}) must reference {symbol}.queue"
            )
        else:
            assert queue_sym is None, f"Dynamic-queue task decorator for {symbol} ({spec.name}) must not bind .queue"


def test_lightweight_beat_dispatches_messages_to_expected_queues_without_importing_tasks() -> None:
    """Lightweight Beat must publish scheduled tasks and beat_init heartbeat to their real queues."""
    readiness = KnowledgeFSLifecycleWorkerReadiness(ready=True, blockers=())
    with (
        setup_default_app(TestApp()),
        config_overrides_context(**_all_beat_overrides(enabled=True)),
        patch(
            "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
            return_value=readiness,
        ),
    ):
        beat_celery = create_beat_celery_app()
        try:
            # Strip any @shared_task registrations left in Celery's process-global
            # registry by earlier tests in this pytest interpreter so we strictly
            # exercise the lightweight Beat codepath where zero Dify tasks are loaded.
            beat_celery.finalize()
            for registered_name in [name for name in beat_celery.tasks if not name.startswith("celery.")]:
                beat_celery.tasks.pop(registered_name, None)

            expected_deliveries: dict[str, tuple[str, str]] = {
                "conversation_cleanup_sweeper": (
                    "conversation",
                    "tasks.delete_conversation_task.sweep_deleted_conversations",
                ),
                "clean_messages": ("retention", "schedule.clean_messages.clean_messages"),
                "clean_embedding_cache_task": (
                    "dataset",
                    "schedule.clean_embedding_cache_task.clean_embedding_cache_task",
                ),
                "workflow_schedule_task": (
                    "schedule_poller",
                    "schedule.workflow_schedule_task.poll_workflow_schedules",
                ),
                "sweep_trace_payloads": ("ops_trace_custom", "tasks.trace_delivery_task.sweep_trace_payloads"),
                "external_agent_commands": ("ext_control_q", "tasks.external_agent_task.drain_external_commands"),
                "knowledge_fs_lifecycle_worker": (
                    "knowledge_fs_lifecycle",
                    "tasks.knowledge_fs_lifecycle_tasks.run_knowledge_fs_lifecycle_worker",
                ),
                "knowledge_fs_upgrade_recovery": (
                    "knowledge_fs_upgrade",
                    "tasks.knowledge_fs_upgrade_tasks.recover_stalled_knowledge_fs_upgrades",
                ),
                "evaluation-run-reconciler": (
                    "evaluation",
                    "tasks.evaluation_task.reconcile_stale_evaluation_runs",
                ),
                "dify_builder_reconcile": (
                    "dify_builder",
                    "schedule.dify_builder_reconcile_task.reconcile_interrupted_sessions",
                ),
                "knowledge_fs_background_document.dispatch": (
                    "knowledge_fs_dispatch",
                    "tasks.knowledge_fs_background_tasks.execute_operation",
                ),
            }

            with beat_celery.connection_for_write() as connection:
                for schedule_name, (_queue_name, expected_task) in expected_deliveries.items():
                    raw_entry = beat_celery.conf.beat_schedule[schedule_name]
                    entry = ScheduleEntry(
                        name=schedule_name,
                        task=raw_entry["task"],
                        schedule=raw_entry["schedule"],
                        kwargs=raw_entry.get("kwargs", {}),
                        options=raw_entry.get("options", {}),
                        app=beat_celery,
                    )
                    assert entry.task == expected_task
                    assert entry.task not in beat_celery.tasks
                    beat_celery.send_task(entry.task, entry.args, entry.kwargs, **entry.options)

                # Exercise beat_init initial heartbeat dispatch without imported task objects.
                assert COMMUNITY_TELEMETRY_HEARTBEAT_TASK.name not in beat_celery.tasks
                _enqueue_initial_community_telemetry_heartbeat(SimpleNamespace(app=beat_celery))

                for queue_name, expected_task in expected_deliveries.values():
                    with SimpleQueue(connection.channel(), queue_name) as inbox:
                        message = inbox.get(block=False)
                        assert message.headers["task"] == expected_task
                        message.ack()
                        with pytest.raises(Empty):
                            inbox.get(block=False)

                with SimpleQueue(connection.channel(), "schedule_executor") as telemetry_inbox:
                    message = telemetry_inbox.get(block=False)
                    assert message.headers["task"] == COMMUNITY_TELEMETRY_HEARTBEAT_TASK.name
                    message.ack()
                    with pytest.raises(Empty):
                        telemetry_inbox.get(block=False)

                with SimpleQueue(connection.channel(), "celery") as default_queue:
                    with pytest.raises(Empty):
                        default_queue.get(block=False)
        finally:
            beat_celery.close()


def test_validate_beat_schedule_routes_rejects_unrouted_entry() -> None:
    """Adding a Beat schedule without an explicit queue must fail fast."""
    schedule: dict[str, CeleryBeatScheduleEntry] = {
        "orphan_task": {
            "task": "tasks.orphan.run",
            "schedule": timedelta(minutes=5),
        }
    }
    with pytest.raises(ValueError, match="orphan_task"):
        _validate_beat_schedule_routes(schedule, {})


def test_celery_beat_entrypoint_imports_no_flask_or_heavy_runtime_in_fresh_subprocess() -> None:
    """Importing celery_beat_entrypoint must avoid booting Flask, models, controllers, or heavy data libraries."""
    forbidden = (
        "app",
        "app_factory",
        "dify_app",
        "flask",
        "flask_restx",
        "controllers",
        "models",
        "repositories",
        "extensions.ext_application_services",
        "extensions.ext_database",
        "extensions.ext_storage",
        "extensions.ext_blueprints",
        "graphon",
        "pandas",
        "pyarrow",
        "numpy",
        "openpyxl",
        "docx",
        "odfdo",
        "pydantic_ai",
        "dify_agent",
        "sqlalchemy",
    )
    script = (
        "import json, sys\n"
        "import celery_beat_entrypoint\n"
        f"forbidden = {forbidden!r}\n"
        "leaked = [name for name in forbidden if name in sys.modules]\n"
        "print(json.dumps({"
        "'leaked': leaked, "
        "'imports': list(celery_beat_entrypoint.celery.conf.imports), "
        "'schedule_count': len(celery_beat_entrypoint.celery.conf.beat_schedule), "
        "'module_count': len(sys.modules)"
        "}))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(_API_ROOT),
        "CELERY_BROKER_URL": "memory://",
        "CELERY_BACKEND": "disabled",
        "SENTRY_DSN": "",
        "LOG_FILE": "",
    }
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(_API_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["leaked"] == []
    assert payload["imports"] == []
    assert payload["schedule_count"] > 0
