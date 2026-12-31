import os
import ssl
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from queue import Empty
from typing import TypedDict
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from celery import Celery
from celery.app.trace import build_tracer
from celery.contrib.testing.app import TestApp, setup_default_app
from celery.exceptions import Retry
from kombu.message import Message
from kombu.simple import SimpleQueue
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider

from configs.feature import CeleryScheduleTasksConfig, LoggingConfig
from core.logging.context import (
    LoggingContext,
    clear_request_context,
    get_logging_context,
    is_trace_correlation_suppressed,
    set_identity_context,
    task_logging_context,
    workflow_logging_context,
)
from core.logging.filters import TraceContextFilter
from dify_app import DifyApp
from enums import DeploymentEdition
from extensions import ext_celery
from extensions.ext_celery import (
    get_celery_broker_transport_options,
    init_app,
)
from schedule.collect_agent_sandbox_usage import collect_agent_sandbox_usage
from services.app_generate_service import AppGenerateService
from services.knowledge_fs.background_contract import OPERATION_QUEUES, OPERATION_TASK
from services.knowledge_fs.lifecycle_readiness import KnowledgeFSLifecycleWorkerReadiness
from tasks.application_trace_task import export_application_trace
from tasks.trace_delivery_task import deliver_trace_event, retry_trace_export
from tests.helpers.unit.config_override import apply_config_overrides, config_overrides_context
from tests.helpers.unit.worker_bootstrap import preserve_worker_bootstrap_state

"""Tests for Celery SSL configuration."""


def test_task_correlation_and_worker_reuse_after_failure_and_success() -> None:
    clear_request_context()
    tracer = TracerProvider().get_tracer(__name__)
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://", CELERY_BACKEND="disabled", DISABLE_TELEMETRY=True, ENABLE_OTEL=True
        ),
        init_app(DifyApp(__name__)) as app,
    ):
        entered: list[LoggingContext] = []

        @app.task(name="test.correlation", shared=False)
        def execute(tenant: str) -> None:
            entered.append(get_logging_context())
            set_identity_context(
                tenant_id=tenant, user_id=f"user-{tenant}", user_type="account", app_id=f"app-{tenant}"
            )
            with workflow_logging_context(tenant_id=tenant, app_id=f"app-{tenant}", workflow_run_id=f"run-{tenant}"):
                assert get_logging_context().workflow_run_id == f"run-{tenant}"
                if tenant == "a":
                    raise ValueError("first task failed")

        with (
            app.connection_for_write() as connection,
            SimpleQueue(connection, "correlation-test") as inbox,
            task_logging_context("req-a"),
        ):
            set_identity_context(tenant_id="publisher", app_id="publisher-app")
            execute.apply_async(args=("a",), queue="correlation-test")
            delivery = inbox.get(block=False)
            assert delivery.headers["X-Request-ID"] == "req-a"
            assert "publisher" not in str(delivery.headers)
            delivery.ack()

        with (
            tracer.start_as_current_span("first", attributes={"dify.request_id": "caller-id"}) as first,
            pytest.raises(ValueError, match="first task failed"),
        ):
            execute.apply(args=("a",), headers=delivery.headers, throw=True)
        assert isinstance(first, ReadableSpan)
        assert first.attributes is not None
        assert first.attributes["dify.request_id"] == "caller-id"
        assert get_logging_context() == LoggingContext()
        with tracer.start_as_current_span("second") as second:
            execute.apply(args=("b",), headers={"X-Request-ID": "req-b"}, throw=True)
        assert isinstance(second, ReadableSpan)
        assert second.attributes is not None
        assert "dify.request_id" not in second.attributes
        assert entered == [LoggingContext(request_id="req-a"), LoggingContext(request_id="req-b")]
        assert get_logging_context() == LoggingContext()

        with task_logging_context("outer"):
            execute.apply(args=("c",), headers={"X-Request-ID": "rejected value"}, throw=True)
            assert entered[-1] == LoggingContext()
            assert get_logging_context() == LoggingContext(request_id="outer")
        assert get_logging_context() == LoggingContext()


@pytest.mark.parametrize("use_delay", [False, True])
def test_eager_task_without_headers_inherits_only_caller_correlation(use_delay: bool) -> None:
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://", CELERY_BACKEND="disabled", DISABLE_TELEMETRY=True, ENABLE_OTEL=True
        ),
        init_app(DifyApp(__name__)) as app,
    ):
        app.conf.task_always_eager = True

        @app.task(name="test.eager_request_correlation", shared=False)
        def execute() -> None:
            assert get_logging_context() == LoggingContext(request_id="caller-id")
            assert is_trace_correlation_suppressed()
            set_identity_context(tenant_id="task-tenant")

        with task_logging_context("caller-id", suppress_trace_correlation=True):
            set_identity_context(tenant_id="caller-tenant")
            previous = get_logging_context()
            result = execute.delay() if use_delay else execute.apply()
            assert result.get() is None
            assert get_logging_context() == previous


@pytest.mark.parametrize("transport", ["pubsub", "streams"])
def test_deferred_publish_and_non_eager_failure_preserve_delivery_correlation(
    caplog: pytest.LogCaptureFixture, transport: str
) -> None:
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            PUBSUB_REDIS_CHANNEL_TYPE=transport,
        ),
        init_app(DifyApp(__name__)) as app,
        app.connection_for_write() as connection,
        SimpleQueue(connection, "deferred-correlation-test") as inbox,
    ):

        @app.task(name="test.deferred_correlation_failure", shared=False)
        def execute() -> None:
            assert get_logging_context() == LoggingContext(request_id="original-request")
            assert is_trace_correlation_suppressed()
            raise ValueError("synthetic failure")

        def publish() -> None:
            execute.apply_async(queue="deferred-correlation-test")

        with task_logging_context("original-request", suppress_trace_correlation=True):
            subscribe = AppGenerateService._build_streaming_task_on_subscribe(publish)
        if transport == "streams":
            # The first subscriber can run after the originating request has exited.
            with task_logging_context("unrelated-request"):
                subscribe()
                assert get_logging_context().request_id == "unrelated-request"
        delivery = inbox.get(timeout=5)
        assert delivery.headers["X-Request-ID"] == "original-request"
        assert delivery.headers["dify_suppress_trace_correlation"] is True

        # Use the non-eager worker tracer on the real Kombu queue delivery.
        worker_request = dict(delivery.headers, properties=delivery.properties, delivery_info=delivery.delivery_info)
        args, kwargs, _ = delivery.payload
        tracer = build_tracer(execute.name, app.tasks[execute.name], app=app)
        capture_filter = TraceContextFilter()
        caplog.handler.addFilter(capture_filter)
        try:
            result = tracer(worker_request["id"], args, kwargs, worker_request)
        finally:
            caplog.handler.removeFilter(capture_filter)
            delivery.ack()
        assert result.info.state == "FAILURE"
        assert isinstance(result.info.retval, ValueError)
        assert str(result.info.retval) == "synthetic failure"
        error = next(record for record in caplog.records if record.name == "celery.app.trace" and record.exc_info)
        assert vars(error)["req_id"] == "original-request"
        assert not is_trace_correlation_suppressed()
        assert get_logging_context() == LoggingContext()

        @app.task(name="test.next_delivery", shared=False)
        def next_delivery() -> None:
            assert get_logging_context().request_id == "legacy-id"
            assert not is_trace_correlation_suppressed()

        next_delivery.apply(headers={"X-Request-ID": "invalid header", "request_id": "legacy-id"}, throw=True)


class _CeleryTaskAnnotation(TypedDict, total=False):
    """Test-side shape of one CELERY_TASK_ANNOTATIONS entry: task name to Task option overrides."""

    rate_limit: str | float | None
    queue: str | None


@pytest.fixture
def external_worker_application_factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[Celery]]:
    """Load the real dedicated factory while isolating process-start side effects.

    Only Billiard's process-wide mode change is intercepted; the selected
    production Celery class and dedicated broker application execute normally.
    """
    monkeypatch.setattr(ext_celery, "_celery_application_factory", Celery)
    monkeypatch.setattr(ext_celery, "_celery_application_created", False)

    def select_without_mutating_process_mode(method: str, *, force: bool) -> None:
        assert method == "spawn"
        assert force

    monkeypatch.setattr("billiard.set_start_method", select_without_mutating_process_mode)
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            SECRET_KEY="external-worker-test",
            SENTRY_DSN="",
            LOG_FILE="",
        ),
    ):
        name = "external_agent_celery_entrypoint"
        spec = spec_from_file_location(name, Path(__file__).resolve().parents[3] / f"{name}.py")
        assert spec is not None
        assert spec.loader is not None
        module = module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        try:
            # Restore process globals before yielding to pytest's call phase;
            # do not detach/close capture handlers across fixture phases.
            with preserve_worker_bootstrap_state():
                spec.loader.exec_module(module)
            factory = module.__dict__["ExternalSpawnCelery"]
            assert isinstance(factory, type)
            assert issubclass(factory, Celery)
            yield factory
        finally:
            celery_app = module.__dict__.get("celery")
            if isinstance(celery_app, Celery):
                celery_app.close()


def test_worker_factory_can_be_selected_before_constructing_real_dify_app(
    external_worker_application_factory: type[Celery],
) -> None:
    """Bootstrap selection controls the real constructor without changing normal Celery."""
    factory = external_worker_application_factory
    ext_celery.configure_worker_application_factory(factory)
    application = DifyApp("selected-external-worker")
    celery_app = init_app(application)
    try:
        assert type(celery_app) is factory
        assert application.extensions["celery"] is celery_app
        assert celery_app.conf.worker_proc_alive_timeout == 60
        assert ext_celery._celery_application_created is True
    finally:
        celery_app.close()


def test_worker_factory_cannot_change_after_constructing_real_dify_app(
    external_worker_application_factory: type[Celery],
) -> None:
    """An initialized process cannot silently switch its serialization/context contract."""
    factory = external_worker_application_factory
    application = DifyApp("frozen-external-worker")
    celery_app = init_app(application)
    try:
        with pytest.raises(RuntimeError, match="before Dify initialization"):
            ext_celery.configure_worker_application_factory(Celery)
        assert ext_celery._celery_application_factory is factory
        assert application.extensions["celery"] is celery_app
        assert type(celery_app) is factory
    finally:
        celery_app.close()


def test_worker_factory_same_selection_remains_idempotent_after_initialization(
    external_worker_application_factory: type[Celery],
) -> None:
    """Repeating the same bootstrap preserves existing and later application types."""
    factory = external_worker_application_factory
    first = init_app(DifyApp("first-external-worker"))
    second: Celery | None = None
    try:
        ext_celery.configure_worker_application_factory(factory)
        assert ext_celery._celery_application_factory is factory
        second = init_app(DifyApp("second-external-worker"))
        assert type(first) is type(second) is factory
        assert first.conf.worker_proc_alive_timeout == second.conf.worker_proc_alive_timeout == 60
    finally:
        first.close()
        if second is not None:
            second.close()


def test_spawn_reconstruction_initializes_only_the_child_application(
    external_worker_application_factory: type[Celery], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = sys.modules[external_worker_application_factory.__module__]
    app = module.__dict__["app"]
    celery_app = module.__dict__["celery"]
    initialize_calls: list[DifyApp] = []

    def initialize(application: DifyApp) -> None:
        assert os.environ["FORKED_BY_MULTIPROCESSING"] == "1"
        initialize_calls.append(application)

    monkeypatch.setattr(module, "initialize_external_agent_task_runtime", initialize)
    monkeypatch.setenv("FORKED_BY_MULTIPROCESSING", "parent")
    reconstruct, args = celery_app.__reduce__()
    assert args == (os.getpid(),)
    assert reconstruct(*args) is celery_app
    assert os.environ["FORKED_BY_MULTIPROCESSING"] == "parent"
    assert not initialize_calls
    assert reconstruct(-1) is celery_app
    assert initialize_calls == [app]


@pytest.mark.parametrize(
    ("backend", "shared"),
    [
        pytest.param("redis", True, id="redis-backend-is-shared"),
        pytest.param("disabled", False, id="other-backends-stay-per-thread"),
    ],
)
def test_result_backend_is_built_once_per_process_only_for_redis(backend: str, shared: bool) -> None:
    """The gevent pool runs each task in a new greenlet; a per-thread backend is rebuilt for every task."""
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="redis://localhost:6379/1" if backend == "redis" else "memory://",
            CELERY_BACKEND=backend,
            DISABLE_TELEMETRY=True,
        ),
    ):
        celery_app = init_app(DifyApp(__name__))
        # A worker builds its backend once while it starts, before any task runs.
        backend_at_startup = celery_app.backend
        backends_seen_in_other_threads: list[object] = []

        def read_backend() -> None:
            backends_seen_in_other_threads.append(celery_app.backend)

        threads = [threading.Thread(target=read_backend) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert len(backends_seen_in_other_threads) == 3
        reused = [seen is backend_at_startup for seen in backends_seen_in_other_threads]
        assert reused == [shared, shared, shared]


@pytest.mark.parametrize("use_sentinel", [False, True], ids=["redis", "sentinel"])
def test_broker_socket_timeout_reaches_the_broker_only_when_configured(use_sentinel: bool) -> None:
    """Unset must leave the transport options as they were before the setting existed."""
    with config_overrides_context(CELERY_USE_SENTINEL=use_sentinel, CELERY_BROKER_SOCKET_TIMEOUT=None):
        assert "socket_timeout" not in get_celery_broker_transport_options()

    with config_overrides_context(CELERY_USE_SENTINEL=use_sentinel, CELERY_BROKER_SOCKET_TIMEOUT=5.0):
        assert get_celery_broker_transport_options()["socket_timeout"] == 5.0


@pytest.mark.parametrize(
    ("configured", "iana_name"),
    [
        ("utc", "UTC"),
        ("asia/shanghai", "Asia/Shanghai"),
    ],
)
def test_init_app_uses_validated_logging_timezone(configured: str, iana_name: str) -> None:
    logging_config = LoggingConfig(LOG_TZ=configured)
    assert logging_config.LOG_TZ is not None

    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            LOG_TZ=logging_config.LOG_TZ,
        ),
    ):
        celery_app = init_app(DifyApp(__name__))
        try:
            expected_timezone = ZoneInfo(iana_name)
            for instant in (
                datetime(2026, 1, 15, 12, tzinfo=UTC),
                datetime(2026, 7, 15, 12, tzinfo=UTC),
            ):
                assert (
                    instant.astimezone(celery_app.conf.timezone).utcoffset()
                    == instant.astimezone(expected_timezone).utcoffset()
                )
        finally:
            celery_app.close()


@pytest.mark.parametrize(
    ("enabled", "override_minutes", "expected_minutes"),
    [(False, None, 60), (True, None, 60), (True, 17, 17)],
)
def test_guest_connection_cleanup_schedule_and_worker_queue(
    monkeypatch: pytest.MonkeyPatch, enabled: bool, override_minutes: int | None, expected_minutes: int
) -> None:
    """Check that opt-in Beat uses the hourly default or a supplied override on the retention queue."""
    monkeypatch.delenv("GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES", raising=False)
    interval = (
        CeleryScheduleTasksConfig().GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES
        if override_minutes is None
        else override_minutes
    )
    module = "tasks.guest_connection_cleanup_task"
    task_name = f"{module}.cleanup_guest_connections"
    import_module(module)
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            ENABLE_GUEST_CONNECTION_CLEANUP_TASK=enabled,
            GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES=interval,
            DISABLE_TELEMETRY=True,
        ),
        init_app(DifyApp(__name__)) as celery_app,
    ):
        assert module in celery_app.conf.imports
        assert celery_app.tasks[task_name].queue == "retention"
        schedule = celery_app.conf.beat_schedule
        if enabled:
            assert schedule["guest_connection_cleanup"] == {
                "task": task_name,
                "schedule": timedelta(minutes=expected_minutes),
                "options": {"expires": expected_minutes * 60},
            }
        else:
            assert "guest_connection_cleanup" not in schedule


@pytest.mark.parametrize(
    ("enabled", "fake", "backend_url", "expected"),
    [
        (True, False, "http://agent.test", True),
        (False, False, "http://agent.test", False),
        (True, True, "http://agent.test", False),
        (True, False, None, False),
    ],
)
def test_native_call_recovery_beat_requires_a_real_native_backend(
    enabled: bool, fake: bool, backend_url: str | None, expected: bool
) -> None:
    """Schedule durable recovery in the existing queue only when the Native runtime can consume it."""
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            ENABLE_AGENT_CALL_RECOVERY_TASK=enabled,
            AGENT_BACKEND_USE_FAKE=fake,
            AGENT_BACKEND_BASE_URL=backend_url,
            AGENT_CALL_RECOVERY_INTERVAL_SECONDS=20,
        ),
        init_app(DifyApp(__name__)) as app,
    ):
        file_cleanup = app.conf.beat_schedule.get("cleanup-retired-agent-call-files")
        assert file_cleanup == (
            {
                "task": "tasks.native_agent_call_task.cleanup_retired_agent_call_files",
                "schedule": timedelta(minutes=1),
                "options": {"queue": "conversation", "expires": 55},
            }
            if expected
            else None
        )
        schedule = app.conf.beat_schedule.get("native-agent-call-recovery")
        assert schedule == (
            {
                "task": "tasks.native_agent_call_task.recover_native_agent_calls",
                "schedule": timedelta(seconds=20),
                "options": {"queue": "conversation", "expires": 40},
            }
            if expected
            else None
        )


@pytest.mark.parametrize(
    ("enabled", "drain_while_disabled", "command_interval", "call_recovery"),
    [
        pytest.param(False, False, None, True, id="disabled"),
        pytest.param(True, False, 1, True, id="enabled"),
        pytest.param(False, True, 5, True, id="drain-only"),
        pytest.param(False, True, 5, False, id="drain-with-call-recovery-disabled"),
    ],
)
@pytest.mark.parametrize("configured_control_queue", ["", " external-agents-test-control "])
def test_external_agent_beat_modes_and_isolated_delivery_routes(
    enabled: bool,
    drain_while_disabled: bool,
    command_interval: int | None,
    call_recovery: bool,
    configured_control_queue: str,
) -> None:
    """Exercise both timers and confirm existing task routes survive any Beat mode."""
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            EXTERNAL_AGENTS_ENABLED=enabled,
            EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED=drain_while_disabled,
            EXTERNAL_AGENTS_SWEEP_SECONDS=47,
            ENABLE_AGENT_CALL_RECOVERY_TASK=call_recovery,
            AGENT_CALL_RECOVERY_INTERVAL_SECONDS=7,
            EXTERNAL_AGENTS_QUEUE="external-agents-test-runtime",
            EXTERNAL_AGENTS_CONTROL_QUEUE=configured_control_queue,
            OPS_TRACE_QUEUE="external-agents-test-export",
        ),
    ):
        app = init_app(DifyApp(__name__))
        try:
            schedule = app.conf.beat_schedule
            runtime_queue = "external-agents-test-runtime"
            control_queue = configured_control_queue.strip() or runtime_queue
            export_queue = "external-agents-test-export"
            assert "tasks.external_agent_call_task" in app.conf.imports
            if command_interval is None or not call_recovery:
                assert "external-agent-call-recovery" not in schedule
            else:
                assert schedule["external-agent-call-recovery"] == {
                    "task": "tasks.external_agent_call_task.recover_external_agent_calls",
                    "schedule": timedelta(seconds=7),
                    "options": {"queue": "conversation", "expires": 30},
                }
            if command_interval is None:
                assert "external_agent_commands" not in schedule
                assert "external_agent_maintenance" not in schedule
            else:
                assert schedule["external_agent_commands"] == {
                    "task": "tasks.external_agent_task.drain_external_commands",
                    "schedule": timedelta(seconds=command_interval),
                    "options": {"queue": control_queue, "expires": 30},
                }
                assert schedule["external_agent_maintenance"] == {
                    "task": "tasks.external_agent_task.maintain_external_agents",
                    "schedule": timedelta(seconds=47),
                    "options": {"queue": control_queue, "expires": 60},
                }
            with app.connection_for_write() as connection:
                # A real old cleanup envelope stays queued while BYOA publishes
                # and consumes its own commands. No worker executes either here.
                legacy_name = "schedule.clean_messages.clean_messages"
                with SimpleQueue(connection, "retention") as legacy:
                    before = legacy.qsize()
                    retained_id = app.send_task(legacy_name, args=(), queue="retention").id
                    control_names = (
                        "tasks.external_agent_task.drain_external_commands",
                        "tasks.external_agent_task.maintain_external_agents",
                    )
                    runtime_name = "tasks.external_agent_task.execute_external_command"
                    for name in (*control_names, runtime_name):
                        app.send_task(name, args=())
                    export_name = "tasks.external_agent_task.execute_external_trace_delivery"
                    app.send_task(export_name, args=())
                    assert legacy.qsize() == before + 1
                    preserved: list[Message] = []
                    for _ in range(legacy.qsize()):
                        message = legacy.get(block=False)
                        if message.headers["id"] == retained_id:
                            assert message.headers["task"] == legacy_name
                            message.ack()
                        else:
                            preserved.append(message)
                    for message in reversed(preserved):
                        message.reject(requeue=True)
                deliveries: dict[str, tuple[str, ...]] = {runtime_queue: (runtime_name,), export_queue: (export_name,)}
                deliveries[control_queue] = (*control_names, *deliveries.get(control_queue, ()))
                for queue, names in deliveries.items():
                    with SimpleQueue(connection, queue) as inbox:
                        for name in names:
                            message = inbox.get(block=False)
                            assert message.headers["task"] == name
                            message.ack()
                        with pytest.raises(Empty):
                            inbox.get(block=False)
        finally:
            app.close()


@pytest.fixture
def tracing_celery(request: pytest.FixtureRequest) -> Iterator[Celery]:
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            OPS_TRACE_QUEUE=request.param,
            OPS_AGENT_TRACE_ENABLED=True,
            ENABLE_APPLICATION_TRACE_RECONCILE_TASK=True,
            ENABLE_TRACE_PAYLOAD_SWEEP_TASK=True,
            DISABLE_TELEMETRY=True,
        ),
    ):
        app = init_app(DifyApp(__name__))
        try:
            yield app
        finally:
            app.close()


@pytest.mark.parametrize("tracing_celery", ["ops_trace_v2", "ops_trace", "tracing-upgrade"], indirect=True)
def test_tracing_dispatch_and_beat_use_configured_queue(tracing_celery: Celery) -> None:
    queue = tracing_celery.conf.task_routes["tasks.trace_delivery_task.*"]["queue"]
    calls = {
        deliver_trace_event.name: ({"event": "{}"},),
        retry_trace_export.name: ("trace_payloads/job.json",),
        export_application_trace.name: ("run-1",),
        tracing_celery.conf.beat_schedule["sweep_trace_payloads"]["task"]: (),
        tracing_celery.conf.beat_schedule["reconcile_application_traces"]["task"]: (),
        collect_agent_sandbox_usage.name: (),
    }
    with tracing_celery.connection_for_write() as connection:
        if queue != "ops_trace":
            tracing_celery.send_task("tasks.ops_trace_task.process_trace_tasks", args=({},), queue="ops_trace")
        for name, args in calls.items():
            tracing_celery.tasks[name].apply_async(args=args)
        with SimpleQueue(connection.channel(), queue) as inbox:
            for name, args in calls.items():
                message = inbox.get(block=False)
                assert message.headers["task"] == name
                assert message.payload[0] == list(args)
                message.ack()
            with pytest.raises(Empty):
                inbox.get(block=False)
        if queue != "ops_trace":
            with SimpleQueue(connection.channel(), "ops_trace") as legacy:
                message = legacy.get(block=False)
                assert message.headers["task"] == "tasks.ops_trace_task.process_trace_tasks"
                message.ack()


@pytest.mark.parametrize("tracing_celery", ["ops_trace"], indirect=True)
def test_redelivery_stays_on_original_queue_during_switchback(tracing_celery: Celery) -> None:
    task = tracing_celery.tasks["tasks.trace_delivery_task.deliver_trace_event"]
    task.push_request(
        id="trace-redelivery",
        args=({"event": "{}"},),
        kwargs={},
        retries=0,
        called_directly=False,
        delivery_info={"exchange": "", "routing_key": "ops_trace_v2"},
    )
    try:
        with pytest.raises(Retry):
            task.retry(countdown=5)
        with tracing_celery.connection_for_read() as connection:
            with SimpleQueue(connection.channel(), "ops_trace_v2") as original:
                message = original.get(block=False)
                assert message.headers["task"] == task.name
                assert message.headers["retries"] == 1
                message.ack()
            with SimpleQueue(connection.channel(), "ops_trace") as restored:
                with pytest.raises(Empty):
                    restored.get(block=False)
    finally:
        task.pop_request()


def test_build_collection_reconciliation_uses_retention_queue() -> None:
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
        ),
    ):
        celery_app = init_app(DifyApp(__name__))
        try:
            build_reconciliation = celery_app.conf["beat_schedule"]["reconcile_agent_build_collections"]
            assert build_reconciliation == {
                "task": "tasks.collect_agent_resources_task.reconcile_agent_build_collections",
                "schedule": timedelta(minutes=1),
                "options": {"queue": "retention", "expires": 55},
            }
            reconcile_task = celery_app.tasks[build_reconciliation["task"]]
            assert reconcile_task.queue == "retention"
            assert reconcile_task.time_limit == 60
            assert reconcile_task.soft_time_limit == 55
            assert reconcile_task.ignore_result is True
        finally:
            celery_app.close()


class TestCelerySslCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def restore_celery_app_state() -> Iterator[None]:
        # init_app replaces Celery's process-wide current/default app. Restore both
        # so later shared tasks do not enter this module's Flask app context.
        with setup_default_app(TestApp()):
            yield

    class TestCelerySSLConfiguration:
        """Test suite for Celery SSL configuration."""

        def test_get_celery_broker_transport_options_includes_global_keyprefix_for_redis(self) -> None:
            mock_config = MagicMock()
            mock_config.CELERY_USE_SENTINEL = False
            mock_config.REDIS_KEY_PREFIX = "enterprise-a"

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_broker_transport_options

                result = get_celery_broker_transport_options()

            assert result["global_keyprefix"] == "enterprise-a:"

        def test_get_celery_broker_transport_options_omits_global_keyprefix_when_prefix_empty(self) -> None:
            mock_config = MagicMock()
            mock_config.CELERY_USE_SENTINEL = False
            mock_config.REDIS_KEY_PREFIX = "   "

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_broker_transport_options

                result = get_celery_broker_transport_options()

            assert "global_keyprefix" not in result

        def test_get_celery_broker_transport_options_keeps_sentinel_and_adds_global_keyprefix(self) -> None:
            mock_config = MagicMock()
            mock_config.CELERY_USE_SENTINEL = True
            mock_config.CELERY_SENTINEL_MASTER_NAME = "mymaster"
            mock_config.CELERY_SENTINEL_SOCKET_TIMEOUT = 0.1
            mock_config.CELERY_SENTINEL_PASSWORD = "secret"
            mock_config.REDIS_KEY_PREFIX = "enterprise-a"

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_broker_transport_options

                result = get_celery_broker_transport_options()

            assert result["master_name"] == "mymaster"
            assert result["sentinel_kwargs"]["password"] == "secret"
            assert result["global_keyprefix"] == "enterprise-a:"

        def test_get_celery_ssl_options_when_ssl_disabled(self) -> None:
            """Test SSL options when BROKER_USE_SSL is False."""
            from configs import DifyConfig

            dify_config = DifyConfig(CELERY_BROKER_URL="redis://localhost:6379/0")

            with patch("extensions.ext_celery.dify_config", dify_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is None

        def test_get_celery_ssl_options_when_broker_not_redis(self) -> None:
            """Test SSL options when broker is not Redis."""
            mock_config = MagicMock()
            mock_config.CELERY_BROKER_URL = "amqp://localhost:5672"

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is None

        def test_get_celery_ssl_options_with_cert_none(self) -> None:
            """Test SSL options with CERT_NONE requirement."""
            mock_config = MagicMock()
            mock_config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            mock_config.REDIS_SSL_CERT_REQS = "CERT_NONE"
            mock_config.REDIS_SSL_CA_CERTS = None
            mock_config.REDIS_SSL_CERTFILE = None
            mock_config.REDIS_SSL_KEYFILE = None

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is not None
                assert result["ssl_cert_reqs"] == ssl.CERT_NONE
                assert result["ssl_ca_certs"] is None
                assert result["ssl_certfile"] is None
                assert result["ssl_keyfile"] is None

        def test_get_celery_ssl_options_with_cert_required(self) -> None:
            """Test SSL options with CERT_REQUIRED and certificates."""
            mock_config = MagicMock()
            mock_config.CELERY_BROKER_URL = "rediss://localhost:6380/0"
            mock_config.REDIS_SSL_CERT_REQS = "CERT_REQUIRED"
            mock_config.REDIS_SSL_CA_CERTS = "/path/to/ca.crt"
            mock_config.REDIS_SSL_CERTFILE = "/path/to/client.crt"
            mock_config.REDIS_SSL_KEYFILE = "/path/to/client.key"

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is not None
                assert result["ssl_cert_reqs"] == ssl.CERT_REQUIRED
                assert result["ssl_ca_certs"] == "/path/to/ca.crt"
                assert result["ssl_certfile"] == "/path/to/client.crt"
                assert result["ssl_keyfile"] == "/path/to/client.key"

        def test_get_celery_ssl_options_with_cert_optional(self) -> None:
            """Test SSL options with CERT_OPTIONAL requirement."""
            mock_config = MagicMock()
            mock_config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            mock_config.REDIS_SSL_CERT_REQS = "CERT_OPTIONAL"
            mock_config.REDIS_SSL_CA_CERTS = "/path/to/ca.crt"
            mock_config.REDIS_SSL_CERTFILE = None
            mock_config.REDIS_SSL_KEYFILE = None

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is not None
                assert result["ssl_cert_reqs"] == ssl.CERT_OPTIONAL
                assert result["ssl_ca_certs"] == "/path/to/ca.crt"

        def test_get_celery_ssl_options_with_invalid_cert_reqs(self) -> None:
            """Test SSL options with invalid cert requirement defaults to CERT_NONE."""
            mock_config = MagicMock()
            mock_config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            mock_config.REDIS_SSL_CERT_REQS = "INVALID_VALUE"
            mock_config.REDIS_SSL_CA_CERTS = None
            mock_config.REDIS_SSL_CERTFILE = None
            mock_config.REDIS_SSL_KEYFILE = None

            with patch("extensions.ext_celery.dify_config", mock_config):
                from extensions.ext_celery import get_celery_ssl_options

                result = get_celery_ssl_options()
                assert result is not None
                assert result["ssl_cert_reqs"] == ssl.CERT_NONE  # Should default to CERT_NONE

        def test_celery_init_applies_ssl_to_broker_and_backend(self) -> None:
            """Test that SSL options are applied to both broker and backend when using Redis."""
            mock_config = MagicMock()
            mock_config.HUMAN_INPUT_TIMEOUT_TASK_INTERVAL = 1
            mock_config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            mock_config.CELERY_BACKEND = "redis"
            mock_config.CELERY_RESULT_BACKEND = "redis://localhost:6379/0"
            mock_config.REDIS_SSL_CERT_REQS = "CERT_NONE"
            mock_config.REDIS_SSL_CA_CERTS = None
            mock_config.REDIS_SSL_CERTFILE = None
            mock_config.REDIS_SSL_KEYFILE = None
            mock_config.CELERY_USE_SENTINEL = False
            mock_config.LOG_FORMAT = "%(message)s"
            mock_config.LOG_TZ = "UTC"
            mock_config.LOG_FILE = None

            # Mock all the scheduler configs
            mock_config.CELERY_BEAT_SCHEDULER_TIME = 1
            mock_config.EXTERNAL_AGENTS_ENABLED = False
            mock_config.EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED = False
            mock_config.EXTERNAL_AGENTS_QUEUE = "external_agents"
            mock_config.external_agents_control_queue = "external_agents"
            mock_config.EXTERNAL_AGENTS_SWEEP_SECONDS = 30
            mock_config.AGENT_SANDBOX_METERING_ENABLED = False
            mock_config.ENABLE_CONVERSATION_CLEANUP_TASK = False
            mock_config.CONVERSATION_CLEANUP_TASK_INTERVAL = 5
            mock_config.ENABLE_CLEAN_EMBEDDING_CACHE_TASK = False
            mock_config.ENABLE_CLEAN_UNUSED_DATASETS_TASK = False
            mock_config.ENABLE_CREATE_TIDB_SERVERLESS_TASK = False
            mock_config.ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK = False
            mock_config.ENABLE_CLEAN_MESSAGES = False
            mock_config.OPENAPI_MCP_ENABLED = False
            mock_config.ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK = False
            mock_config.ENABLE_DATASETS_QUEUE_MONITOR = False
            mock_config.ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK = False
            mock_config.ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK = False
            mock_config.WORKFLOW_SCHEDULE_POLLER_INTERVAL = 1
            mock_config.WORKFLOW_SCHEDULE_POLLER_BATCH_SIZE = 100
            mock_config.WORKFLOW_SCHEDULE_MAX_DISPATCH_PER_TICK = 0
            mock_config.ENABLE_TRIGGER_PROVIDER_REFRESH_TASK = False
            mock_config.TRIGGER_PROVIDER_REFRESH_INTERVAL = 15
            mock_config.ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK = False
            mock_config.API_TOKEN_LAST_USED_UPDATE_INTERVAL = 30

            with (
                patch("extensions.ext_celery.dify_config", mock_config),
                patch(
                    "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
                    return_value=KnowledgeFSLifecycleWorkerReadiness(ready=False, blockers=()),
                ),
            ):
                from dify_app import DifyApp
                from extensions.ext_celery import init_app

                app = DifyApp(__name__)
                celery_app = init_app(app)

                # Check that SSL options were applied
                assert "broker_use_ssl" in celery_app.conf
                assert celery_app.conf["broker_use_ssl"] is not None
                assert celery_app.conf["broker_use_ssl"]["ssl_cert_reqs"] == ssl.CERT_NONE

                # Check that SSL is also applied to Redis backend
                assert "redis_backend_use_ssl" in celery_app.conf
                assert celery_app.conf["redis_backend_use_ssl"] is not None

        def test_celery_init_registers_required_agent_and_conversation_tasks(self) -> None:
            mock_config = MagicMock()
            mock_config.BROKER_USE_SSL = False
            mock_config.REDIS_KEY_PREFIX = "enterprise-a"
            mock_config.HUMAN_INPUT_TIMEOUT_TASK_INTERVAL = 1
            mock_config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            mock_config.CELERY_BACKEND = "redis"
            mock_config.CELERY_RESULT_BACKEND = "redis://localhost:6379/0"
            mock_config.CELERY_USE_SENTINEL = False
            mock_config.LOG_FORMAT = "%(message)s"
            mock_config.LOG_TZ = "UTC"
            mock_config.LOG_FILE = None
            mock_config.CELERY_TASK_ANNOTATIONS = dict[str, _CeleryTaskAnnotation]()

            mock_config.CELERY_BEAT_SCHEDULER_TIME = 1
            mock_config.EXTERNAL_AGENTS_ENABLED = False
            mock_config.EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED = False
            mock_config.EXTERNAL_AGENTS_QUEUE = "external_agents"
            mock_config.external_agents_control_queue = "external_agents"
            mock_config.EXTERNAL_AGENTS_SWEEP_SECONDS = 30
            mock_config.AGENT_SANDBOX_METERING_ENABLED = False
            mock_config.ENABLE_EVALUATION_RUN_RECONCILER = True
            mock_config.ENABLE_CONVERSATION_CLEANUP_TASK = True
            mock_config.CONVERSATION_CLEANUP_TASK_INTERVAL = 5
            mock_config.ENABLE_CLEAN_EMBEDDING_CACHE_TASK = False
            mock_config.ENABLE_CLEAN_UNUSED_DATASETS_TASK = False
            mock_config.ENABLE_CREATE_TIDB_SERVERLESS_TASK = False
            mock_config.ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK = False
            mock_config.ENABLE_CLEAN_MESSAGES = False
            mock_config.OPENAPI_MCP_ENABLED = False
            mock_config.ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK = False
            mock_config.ENABLE_DATASETS_QUEUE_MONITOR = False
            mock_config.ENABLE_HUMAN_INPUT_TIMEOUT_TASK = False
            mock_config.ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK = False
            mock_config.MARKETPLACE_ENABLED = False
            mock_config.WORKFLOW_LOG_CLEANUP_ENABLED = False
            mock_config.ENABLE_WORKFLOW_RUN_CLEANUP_TASK = False
            mock_config.ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK = False
            mock_config.WORKFLOW_SCHEDULE_POLLER_INTERVAL = 1
            mock_config.ENABLE_TRIGGER_PROVIDER_REFRESH_TASK = False
            mock_config.TRIGGER_PROVIDER_REFRESH_INTERVAL = 15
            mock_config.ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK = False
            mock_config.API_TOKEN_LAST_USED_UPDATE_INTERVAL = 30
            mock_config.DEPLOYMENT_EDITION = DeploymentEdition.COMMUNITY
            mock_config.ENTERPRISE_TELEMETRY_ENABLED = False

            with (
                patch("extensions.ext_celery.dify_config", mock_config),
                patch(
                    "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
                    return_value=KnowledgeFSLifecycleWorkerReadiness(ready=False, blockers=()),
                ),
            ):
                from dify_app import DifyApp
                from extensions.ext_celery import init_app

                app = DifyApp(__name__)
                celery_app = init_app(app)

            assert celery_app.conf["broker_transport_options"]["global_keyprefix"] == "enterprise-a:"
            assert celery_app.conf["result_backend_transport_options"]["global_keyprefix"] == "enterprise-a:"
            assert "tasks.collect_agent_resources_task" in celery_app.conf["imports"]
            assert "tasks.delete_conversation_task" in celery_app.conf["imports"]
            assert "tasks.workflow_run_archive_deletion_tasks" in celery_app.conf["imports"]
            from extensions.ext_celery import DATASET_TASK_MODULES

            assert set(DATASET_TASK_MODULES) <= set(celery_app.conf["imports"])
            import_module("tasks.workflow_run_archive_deletion_tasks")
            task_name = "tasks.workflow_run_archive_deletion_tasks.delete_workflow_run_archive_task"
            archive_deletion = celery_app.tasks[task_name]
            assert archive_deletion.queue == "workflow_archive"
            assert archive_deletion.acks_late is True
            assert archive_deletion.reject_on_worker_lost is True
            assert archive_deletion.autoretry_for == (Exception,)
            assert archive_deletion.retry_kwargs["max_retries"] == 5
            assert celery_app.conf["beat_schedule"]["conversation_cleanup_sweeper"]["task"] == (
                "tasks.delete_conversation_task.sweep_deleted_conversations"
            )
            assert celery_app.conf["beat_schedule"]["evaluation-run-reconciler"]["task"] == (
                "tasks.evaluation_task.reconcile_stale_evaluation_runs"
            )

        def test_celery_init_registers_dataset_tasks_dispatched_through_lazy_imports(self) -> None:
            from extensions.ext_celery import DATASET_TASK_MODULES

            celery_app = Celery("dataset-task-registration")
            celery_app.conf.update(imports=DATASET_TASK_MODULES)
            # The worker loads conf.imports at startup; the knowledge services only import
            # these modules inside the functions that dispatch them.
            celery_app.loader.import_default_modules()

            registered = set(celery_app.tasks)
            for module in DATASET_TASK_MODULES:
                task_name = f"{module}.{module.rsplit('.', 1)[1]}"
                assert task_name in registered


class TestKnowledgeFsCeleryCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def restore_celery_app_state() -> Iterator[None]:
        # init_app replaces Celery's process-wide current/default app; restore both so
        # later shared tasks still resolve against the app that registered them.
        with setup_default_app(TestApp()):
            yield

    @staticmethod
    @pytest.mark.parametrize("background_enabled", [False, True])
    @pytest.mark.parametrize("vector_store", ["qdrant", "tidb_on_qdrant", "elasticsearch", "weaviate"])
    def test_celery_registers_initial_source_task_when_knowledge_fs_lifecycle_is_ready(
        background_enabled: bool, vector_store: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A stale deployment variable must not suppress vector cleanup for the selected provider.
        monkeypatch.setenv("KNOWLEDGE_VECTOR_STORAGE", "postgres")
        apply_config_overrides(
            monkeypatch,
            REDIS_KEY_PREFIX="test",
            HUMAN_INPUT_TIMEOUT_TASK_INTERVAL=1,
            CELERY_BROKER_URL="redis://localhost:6379/0",
            CELERY_BACKEND="redis",
            CELERY_USE_SENTINEL=False,
            CELERY_BROKER_VISIBILITY_TIMEOUT=10800,
            KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED=background_enabled,
            VECTOR_STORE=vector_store,
            KNOWLEDGE_FS_BACKGROUND_POLL_INTERVAL_SECONDS=5,
            KNOWLEDGE_FS_BACKGROUND_TASK_TIMEOUT_SECONDS=7200,
            LOG_FORMAT="%(message)s",
            LOG_TZ="UTC",
            LOG_FILE=None,
            CELERY_TASK_ANNOTATIONS=dict[str, object](),
            CELERY_BEAT_SCHEDULER_TIME=1,
            KNOWLEDGE_FS_LIFECYCLE_POLL_INTERVAL_SECONDS=2,
            ENABLE_CONVERSATION_CLEANUP_TASK=True,
            CONVERSATION_CLEANUP_TASK_INTERVAL=5,
            ENABLE_CLEAN_EMBEDDING_CACHE_TASK=False,
            ENABLE_CLEAN_UNUSED_DATASETS_TASK=False,
            ENABLE_CREATE_TIDB_SERVERLESS_TASK=False,
            ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK=False,
            ENABLE_CLEAN_MESSAGES=False,
            ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK=False,
            ENABLE_DATASETS_QUEUE_MONITOR=False,
            ENABLE_HUMAN_INPUT_TIMEOUT_TASK=False,
            ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK=False,
            MARKETPLACE_ENABLED=False,
            WORKFLOW_LOG_CLEANUP_ENABLED=False,
            ENABLE_WORKFLOW_RUN_CLEANUP_TASK=False,
            ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK=False,
            WORKFLOW_SCHEDULE_POLLER_INTERVAL=1,
            ENABLE_TRIGGER_PROVIDER_REFRESH_TASK=False,
            TRIGGER_PROVIDER_REFRESH_INTERVAL=15,
            ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK=False,
            API_TOKEN_LAST_USED_UPDATE_INTERVAL=30,
            ENTERPRISE_TELEMETRY_ENABLED=False,
        )

        with (
            patch(
                "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
                return_value=KnowledgeFSLifecycleWorkerReadiness(ready=True, blockers=()),
            ),
        ):
            celery_app = init_app(DifyApp(__name__))

        assert "tasks.knowledge_fs_initial_source_tasks" in celery_app.conf["imports"]
        assert "tasks.knowledge_fs_initial_source_preview_tasks" in celery_app.conf["imports"]
        assert "tasks.knowledge_fs_failed_retrieval_tasks" in celery_app.conf["imports"]
        assert "tasks.knowledge_fs_lifecycle_tasks" in celery_app.conf["imports"]
        assert "tasks.knowledge_fs_source_import_tasks" in celery_app.conf["imports"]
        assert "tasks.delete_conversation_task" in celery_app.conf["imports"]
        assert celery_app.conf["beat_schedule"]["conversation_cleanup_sweeper"] == {
            "task": "tasks.delete_conversation_task.sweep_deleted_conversations",
            "schedule": timedelta(minutes=5),
        }
        assert celery_app.conf["beat_schedule"]["knowledge_fs_staged_upload_cleanup"] == {
            "task": "tasks.knowledge_fs_lifecycle_tasks.cleanup_knowledge_fs_staged_uploads",
            "schedule": timedelta(seconds=2),
        }
        assert celery_app.conf["beat_schedule"]["knowledge_fs_upgrade_file_cleanup"] == {
            "task": "tasks.knowledge_fs_upgrade_tasks.cleanup_deferred_knowledge_fs_upgrade_files",
            "schedule": timedelta(seconds=2),
        }
        assert celery_app.conf["beat_schedule"]["knowledge_fs_upgrade_recovery"] == {
            "task": "tasks.knowledge_fs_upgrade_tasks.recover_stalled_knowledge_fs_upgrades",
            "schedule": timedelta(seconds=60),
            "options": {"expires": 60},
        }
        schedules = celery_app.conf["beat_schedule"]
        if background_enabled:
            assert celery_app.conf["broker_transport_options"]["visibility_timeout"] == 10800
            for operation, queue in OPERATION_QUEUES.items():
                assert schedules[f"knowledge_fs_background_{operation}"] == {
                    "task": OPERATION_TASK,
                    "schedule": timedelta(seconds=5),
                    "kwargs": {"operation": operation},
                    "options": {"queue": queue, "expires": 30},
                }
        else:
            assert not any(name.startswith("knowledge_fs_background_") for name in schedules)

        with (
            patch(
                "services.knowledge_fs.lifecycle_readiness.get_configured_knowledge_fs_lifecycle_worker_readiness",
                return_value=KnowledgeFSLifecycleWorkerReadiness(ready=False, blockers=("test",)),
            ),
        ):
            preview_only_app = init_app(DifyApp(f"{__name__}.preview_only"))

        assert "tasks.knowledge_fs_initial_source_preview_tasks" in preview_only_app.conf["imports"]
        assert "tasks.knowledge_fs_failed_retrieval_tasks" in preview_only_app.conf["imports"]
        assert "tasks.knowledge_fs_initial_source_tasks" not in preview_only_app.conf["imports"]
        assert "tasks.knowledge_fs_lifecycle_tasks" not in preview_only_app.conf["imports"]
        assert "tasks.knowledge_fs_source_import_tasks" not in preview_only_app.conf["imports"]
        assert "knowledge_fs_upgrade_recovery" not in preview_only_app.conf["beat_schedule"]

    @staticmethod
    @pytest.mark.parametrize("visibility", [None, 3600, 7200, 7230])
    def test_long_running_delivery_rejects_an_unsafe_redis_visibility(visibility: int | None) -> None:
        with patch("extensions.ext_celery.dify_config") as config:
            config.CELERY_USE_SENTINEL = False
            config.REDIS_KEY_PREFIX = ""
            config.CELERY_BROKER_URL = "redis://localhost:6379/0"
            config.CELERY_BROKER_VISIBILITY_TIMEOUT = visibility
            config.KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED = True
            config.KNOWLEDGE_FS_BACKGROUND_TASK_TIMEOUT_SECONDS = 7200
            with pytest.raises(ValueError, match="VISIBILITY_TIMEOUT"):
                get_celery_broker_transport_options()
