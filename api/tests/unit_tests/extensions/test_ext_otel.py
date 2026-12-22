"""
Guards the OpenTelemetry Flask instrumentation contract Dify relies on.

Flask can run teardown handlers more than once for a request. Instrumentation
versions before 0.63b0 left the span activation and context token in
``request.environ`` after the first teardown, so the second one detached an
already-used token and the OTel API logged "Failed to detach context" for every
affected request.
"""

import logging
from collections.abc import Callable, Iterator

import flask
import pytest
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import TracerProvider

from dify_app import DifyApp
from extensions import ext_otel
from tests.helpers.unit.otlp import otlp_receiver
from tests.unit_tests.extensions.otel.conftest import memory_span_exporter as memory_span_exporter  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import mock_account_user as mock_account_user  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import mock_app_model as mock_app_model  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import mock_end_user as mock_end_user  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import mock_workflow_runner as mock_workflow_runner  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import reset_handler_instances as reset_handler_instances  # noqa: PLC0414
from tests.unit_tests.extensions.otel.conftest import (
    tracer_provider_with_memory_exporter as tracer_provider_with_memory_exporter,  # noqa: PLC0414
)


@pytest.fixture
def instrumented_app() -> Iterator[flask.Flask]:
    app = flask.Flask(__name__)

    @app.route("/ping")
    def ping() -> str:
        return "pong"

    instrumentor = FlaskInstrumentor()
    instrumentor.instrument_app(app)
    yield app
    instrumentor.uninstrument_app(app)


@pytest.mark.usefixtures("tracer_provider_with_memory_exporter")
def test_duplicate_teardown_does_not_log_detach_failure(
    instrumented_app: flask.Flask, caplog: pytest.LogCaptureFixture
) -> None:
    handlers = instrumented_app.teardown_request_funcs[None]
    # instrument_app registers its teardown handler last.
    index = len(handlers) - 1
    instrumentation_teardown = handlers[index]
    calls = 0

    def teardown_twice(exc: BaseException | None) -> None:
        nonlocal calls
        calls += 1
        instrumentation_teardown(exc)
        instrumentation_teardown(exc)

    handlers[index] = teardown_twice
    try:
        with caplog.at_level(logging.ERROR, logger="opentelemetry.context"):
            assert instrumented_app.test_client().get("/ping").status_code == 200
    finally:
        handlers[index] = instrumentation_teardown

    assert calls == 1, "the instrumentation teardown never ran, so nothing was exercised"
    assert "Failed to detach context" not in caplog.text


def test_init_app_installs_gc_metrics_on_the_meter_provider_and_stops_them_at_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry.sdk.metrics import MeterProvider

    from configs import dify_config
    from dify_app import DifyApp
    from extensions import ext_otel

    def stop_gc_metrics() -> None:
        pass

    installed: list[object] = []
    providers: list[MeterProvider] = []
    registered: list[object] = []

    def init_gc_metrics(provider: MeterProvider) -> Callable[[], None]:
        installed.append(provider)
        return stop_gc_metrics

    monkeypatch.setattr(dify_config, "OTEL_EXPORTER_TYPE", "console")
    monkeypatch.setattr("opentelemetry.metrics.set_meter_provider", providers.append)
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", lambda _provider: None)
    monkeypatch.setattr("extensions.otel.gc_metrics.init_gc_metrics", init_gc_metrics)
    monkeypatch.setattr("extensions.otel.instrumentation.init_instruments", lambda _app: None)
    monkeypatch.setattr("extensions.otel.runtime.setup_context_propagation", lambda: None)
    monkeypatch.setattr("services.moderation_tracing.configure_moderation_tracing", lambda **_kwargs: None)
    monkeypatch.setattr(ext_otel.atexit, "register", registered.append)

    ext_otel.init_app(DifyApp(__name__))
    try:
        assert len(providers) == 1
        assert installed == providers
        assert stop_gc_metrics in registered
    finally:
        for provider in providers:
            provider.shutdown()


@pytest.mark.parametrize("signal_headers", [False, True])
@pytest.mark.parametrize("api_key", ["", "platform-only"])
def test_http_exports_use_sdk_headers_only_without_api_key(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], signal_headers: bool, api_key: str
) -> None:
    traces: list[TracerProvider] = []
    metrics: list[MeterProvider] = []
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", traces.append)
    monkeypatch.setattr("opentelemetry.metrics.set_meter_provider", metrics.append)
    monkeypatch.setattr("extensions.otel.instrumentation.init_instruments", lambda _app: None)
    monkeypatch.setattr("extensions.otel.runtime.setup_context_propagation", lambda: None)
    monkeypatch.setattr("services.moderation_tracing._include_content", True)
    monkeypatch.setattr("atexit.register", lambda _callback: None)

    with otlp_receiver(monkeypatch, signal_headers=signal_headers) as (endpoint, received):
        config_overrides(
            OTEL_EXPORTER_TYPE="otlp",
            OTEL_EXPORTER_OTLP_PROTOCOL="http",
            OTLP_BASE_ENDPOINT=endpoint,
            OTLP_TRACE_ENDPOINT="",
            OTLP_METRIC_ENDPOINT="",
            OTLP_API_KEY=api_key,
            OTEL_SAMPLING_RATE=1.0,
        )
        ext_otel.init_app(DifyApp(__name__))
        try:
            traces[0].get_tracer("example").start_span("example").end()
            metrics[0].get_meter("example").create_counter("example").add(1)
        finally:
            traces[0].shutdown()
            metrics[0].shutdown()

    assert {path for path, _ in received} == {"/v1/traces", "/v1/metrics"}
    for path, headers in received:
        assert headers["content-type"] == "application/x-protobuf"
        assert headers["content-encoding"] == ("gzip" if path == "/v1/traces" else "deflate")
        if api_key:
            assert headers["authorization"] == "Bearer platform-only"
            assert "x-global" not in headers
            assert "x-signal" not in headers
        elif signal_headers:
            assert headers["x-signal"] == ("TRACES" if path == "/v1/traces" else "METRICS")
        else:
            assert headers["x-global"] == "global"
