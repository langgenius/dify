"""Unit tests for EnterpriseExporter and _ExporterFactory."""

from __future__ import annotations

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter as RealGRPCMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter as RealGRPCSpanExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter as RealHTTPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter as RealHTTPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import HistogramDataPoint, InMemoryMetricReader, NumberDataPoint
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util.types import AttributeValue

import enterprise.telemetry.exporter as exporter_module
from configs import DifyConfig
from configs.enterprise import EnterpriseTelemetryConfig
from enterprise.telemetry.entities import EnterpriseTelemetryCounter, EnterpriseTelemetryHistogram
from enterprise.telemetry.exporter import EnterpriseExporter, _datetime_to_ns, _parse_otlp_headers
from tests.helpers.unit.otlp import otlp_receiver


def _make_grpc_config(**overrides: object) -> DifyConfig:
    defaults: dict[str, object] = {
        "ENTERPRISE_OTLP_ENDPOINT": "https://collector.example.com",
        "ENTERPRISE_OTLP_HEADERS": "",
        "ENTERPRISE_OTLP_PROTOCOL": "grpc",
        "APPLICATION_NAME": "dify",
        "ENTERPRISE_OTEL_SAMPLING_RATE": 1.0,
        "ENTERPRISE_INCLUDE_CONTENT": True,
        "ENTERPRISE_OTLP_API_KEY": "",
    }
    defaults.update(overrides)
    return DifyConfig.model_validate(defaults)


@contextmanager
def _running_exporter(config: DifyConfig) -> Generator[EnterpriseExporter]:
    exporter = EnterpriseExporter(config)
    try:
        yield exporter
    finally:
        exporter._tracer_provider.shutdown()
        exporter._meter_provider.shutdown()


def _recording[**P, T](factory: Callable[P, T], calls: list[dict[str, object]]) -> Callable[P, T]:
    """Wrap an exporter class so each construction records its keyword arguments."""

    def create(*args: P.args, **kwargs: P.kwargs) -> T:
        calls.append(dict(kwargs))
        return factory(*args, **kwargs)

    return create


def _record_grpc_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    span_calls: list[dict[str, object]] = []
    metric_calls: list[dict[str, object]] = []
    monkeypatch.setattr(exporter_module, "GRPCSpanExporter", _recording(RealGRPCSpanExporter, span_calls))
    monkeypatch.setattr(exporter_module, "GRPCMetricExporter", _recording(RealGRPCMetricExporter, metric_calls))
    return span_calls, metric_calls


def _record_http_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    span_calls: list[dict[str, object]] = []
    metric_calls: list[dict[str, object]] = []
    monkeypatch.setattr(exporter_module, "HTTPSpanExporter", _recording(RealHTTPSpanExporter, span_calls))
    monkeypatch.setattr(exporter_module, "HTTPMetricExporter", _recording(RealHTTPMetricExporter, metric_calls))
    return span_calls, metric_calls


def test_config_api_key_default_empty() -> None:
    """Test that ENTERPRISE_OTLP_API_KEY defaults to empty string."""
    config = EnterpriseTelemetryConfig()
    assert config.ENTERPRISE_OTLP_API_KEY == ""


@pytest.mark.parametrize(
    ("custom_headers", "api_key", "expected"),
    [
        ("", "test-secret-key", (("authorization", "Bearer test-secret-key"),)),
        ("", "", None),
        ("x-custom=foo", "test-key", (("x-custom", "foo"), ("authorization", "Bearer test-key"))),
        # Special characters are preserved without mangling.
        ("", "abc+def/ghi=jkl==", (("authorization", "Bearer abc+def/ghi=jkl=="),)),
    ],
)
def test_grpc_headers_combine_custom_headers_and_api_key(
    monkeypatch: pytest.MonkeyPatch,
    custom_headers: str,
    api_key: str,
    expected: tuple[tuple[str, str], ...] | None,
) -> None:
    span_calls, metric_calls = _record_grpc_construction(monkeypatch)
    config = _make_grpc_config(ENTERPRISE_OTLP_HEADERS=custom_headers, ENTERPRISE_OTLP_API_KEY=api_key)

    with _running_exporter(config):
        pass

    assert span_calls[0]["headers"] == expected
    assert metric_calls[0]["headers"] == expected
    # An https:// endpoint keeps TLS, also when credentials are sent.
    assert span_calls[0]["insecure"] is False
    assert metric_calls[0]["insecure"] is False


def test_api_key_overrides_conflicting_header(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that API key overrides conflicting authorization header and logs warning."""
    span_calls, _ = _record_grpc_construction(monkeypatch)
    config = _make_grpc_config(
        ENTERPRISE_OTLP_HEADERS="authorization=Basic+old",
        ENTERPRISE_OTLP_API_KEY="test-key",
    )

    with caplog.at_level(logging.WARNING, logger="enterprise.telemetry.exporter"):
        with _running_exporter(config):
            pass

    headers = span_calls[0]["headers"]
    assert isinstance(headers, tuple)
    assert ("authorization", "Bearer test-key") in headers
    assert ("authorization", "Basic old") not in headers

    assert "ENTERPRISE_OTLP_API_KEY is set" in caplog.text
    assert "authorization" in caplog.text


@pytest.mark.parametrize(
    ("endpoint", "expected_endpoint", "insecure"),
    [
        ("https://my-collector:4317", "https://my-collector:4317", False),
        ("http://collector.example.com", "http://collector.example.com", True),
        ("localhost:4317", "localhost:4317", True),
        ("collector.example.com:4317", "collector.example.com:4317", True),
        # An empty endpoint is normalised to None.
        ("", None, True),
    ],
)
def test_grpc_endpoint_and_transport_security(
    monkeypatch: pytest.MonkeyPatch, endpoint: str, expected_endpoint: str | None, insecure: bool
) -> None:
    """Only https:// endpoints use TLS, for both gRPC exporters."""
    span_calls, metric_calls = _record_grpc_construction(monkeypatch)

    with _running_exporter(_make_grpc_config(ENTERPRISE_OTLP_ENDPOINT=endpoint)):
        pass

    for calls in (span_calls, metric_calls):
        assert calls[0]["endpoint"] == expected_endpoint
        assert calls[0]["insecure"] is insecure


def test_insecure_not_passed_to_http_exporters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that insecure parameter is not passed to HTTP exporters."""
    span_calls, metric_calls = _record_http_construction(monkeypatch)
    config = _make_grpc_config(
        ENTERPRISE_OTLP_ENDPOINT="http://collector.example.com",
        ENTERPRISE_OTLP_PROTOCOL="http",
        ENTERPRISE_OTLP_API_KEY="test-key",
    )

    with _running_exporter(config):
        pass

    assert "insecure" not in span_calls[0]
    assert "insecure" not in metric_calls[0]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", {}), ("token=abc=def==", {"token": "abc=def=="}), ("key=%E4%BD%A0%E5%A5%BD", {"key": "你好"})],
)
def test_parse_otlp_headers(raw: str, expected: dict[str, str]) -> None:
    assert _parse_otlp_headers(raw) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2024, 1, 1, 0, 0, 1, tzinfo=UTC), 1_704_067_201_000_000_000),
        # A naive datetime is interpreted as UTC, not as local time.
        (datetime(2024, 1, 1, 0, 0, 0), 1_704_067_200_000_000_000),
        # 12:00 in New York is 16:00 UTC in summer.
        (datetime(2024, 6, 1, 12, 0, 0, tzinfo=ZoneInfo("America/New_York")), 1_717_257_600_000_000_000),
    ],
)
def test_datetime_to_ns(value: datetime, expected: int) -> None:
    result = _datetime_to_ns(value)

    assert isinstance(result, int)
    assert result == expected


@pytest.mark.parametrize("include_content", [True, False])
def test_include_content_stored_on_exporter(include_content: bool) -> None:
    with _running_exporter(_make_grpc_config(ENTERPRISE_INCLUDE_CONTENT=include_content)) as exporter:
        assert exporter.include_content is include_content


# ---------------------------------------------------------------------------
# EnterpriseExporter.export_span (lines 204-271)
# ---------------------------------------------------------------------------


@contextmanager
def _exporter_with_in_memory_tracer() -> Generator[tuple[EnterpriseExporter, InMemorySpanExporter]]:
    span_exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    with _running_exporter(_make_grpc_config()) as exporter:
        exporter._tracer = provider.get_tracer("test.enterprise")
        try:
            yield exporter, span_exporter
        finally:
            provider.shutdown()


def test_export_span_sets_and_clears_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """export_span sets correlation/span context before the span and clears them in finally."""
    correlation_ids: list[str | None] = []
    span_id_sources: list[str | None] = []
    monkeypatch.setattr(exporter_module, "set_correlation_id", correlation_ids.append)
    monkeypatch.setattr(exporter_module, "set_span_id_source", span_id_sources.append)

    with _exporter_with_in_memory_tracer() as (exporter, _):
        exporter.export_span(
            name="test.span",
            attributes={"k": "v"},
            correlation_id="corr-1",
            span_id_source="span-src-1",
        )

    assert correlation_ids == ["corr-1", None]
    assert span_id_sources == ["span-src-1", None]


def test_export_span_sets_attributes_on_span() -> None:
    """All non-None attribute values are set on the span via set_attribute."""
    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(
            name="test.span",
            attributes={"key1": "value1", "key2": None, "key3": 42},
        )
        attributes = span_exporter.get_finished_spans()[0].attributes

    assert attributes is not None
    assert attributes["key1"] == "value1"
    assert attributes["key3"] == 42
    assert "key2" not in attributes


def test_export_span_no_end_time_uses_end_on_exit() -> None:
    """When end_time is None, end_on_exit=True is passed to start_as_current_span."""
    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(name="test.span", attributes={})
        span = span_exporter.get_finished_spans()[0]

    assert span.end_time is not None


def test_export_span_with_end_time_calls_span_end() -> None:
    """When end_time is provided, span.end() is called with the converted ns timestamp."""
    start = datetime(2024, 1, 1, 0, 0, 0, tzinfo=UTC)
    end = datetime(2024, 1, 1, 0, 0, 5, tzinfo=UTC)

    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(name="test.span", attributes={}, start_time=start, end_time=end)
        span = span_exporter.get_finished_spans()[0]

    assert span.end_time == _datetime_to_ns(end)


def test_export_span_with_start_time_passed_to_start_as_current_span() -> None:
    """When start_time is provided it is converted to ns and passed to start_as_current_span."""
    start = datetime(2024, 3, 1, 12, 0, 0, tzinfo=UTC)
    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(name="test.span", attributes={}, start_time=start)
        span = span_exporter.get_finished_spans()[0]

    assert span.start_time == _datetime_to_ns(start)


def test_export_span_root_span_no_parent_context() -> None:
    """When span_id_source == correlation_id the span is root.

    An explicit empty ``Context`` is passed (not ``None``) so the root span never
    implicitly inherits an ambient active span from the surrounding context.
    """
    uid = "123e4567-e89b-12d3-a456-426614174000"
    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(
            name="root.span",
            attributes={},
            correlation_id=uid,
            span_id_source=uid,
        )
        span = span_exporter.get_finished_spans()[0]

    assert span.parent is None


@pytest.mark.parametrize(
    ("span_id_source", "parent_span_id_source", "expected_parent_span_id"),
    [
        # A span other than the workflow root is a child of that root.
        ("987fbc97-4bed-5078-9f07-9141ba07c9f3", None, 0xA456426614174000),
        # An explicit parent links the span across workflows.
        (None, "987fbc97-4bed-5078-9f07-9141ba07c9f3", 0x9F079141BA07C9F3),
    ],
)
def test_export_span_links_to_its_parent(
    span_id_source: str | None, parent_span_id_source: str | None, expected_parent_span_id: int
) -> None:
    with _exporter_with_in_memory_tracer() as (exporter, span_exporter):
        exporter.export_span(
            name="child.span",
            attributes={},
            correlation_id="123e4567-e89b-12d3-a456-426614174000",
            span_id_source=span_id_source,
            parent_span_id_source=parent_span_id_source,
        )
        span = span_exporter.get_finished_spans()[0]

    assert span.parent is not None
    assert span.parent.trace_id == 0x123E4567E89B12D3A456426614174000
    assert span.parent.span_id == expected_parent_span_id


def test_export_span_logs_exception_on_error(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the span block raises, the exception is logged and context is still cleared."""

    def raise_error(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("boom")

    with _exporter_with_in_memory_tracer() as (exporter, _):
        monkeypatch.setattr(exporter._tracer, "start_as_current_span", raise_error)
        with caplog.at_level(logging.ERROR, logger="enterprise.telemetry.exporter"):
            exporter.export_span(name="bad.span", attributes={})  # must not raise

    assert "Failed to export span" in caplog.text
    assert "bad.span" in caplog.text


def test_export_span_invalid_trace_correlation_logs_warning(caplog: pytest.LogCaptureFixture) -> None:
    """Invalid UUID for trace_correlation_override triggers a warning log."""
    parent_uid = "987fbc97-4bed-5078-9f07-9141ba07c9f3"
    with _exporter_with_in_memory_tracer() as (exporter, _):
        with caplog.at_level(logging.WARNING, logger="enterprise.telemetry.exporter"):
            exporter.export_span(
                name="link.span",
                attributes={},
                correlation_id="not-a-valid-uuid",
                parent_span_id_source=parent_uid,
            )

    assert "Invalid trace correlation UUID for cross-workflow link" in caplog.text


# ---------------------------------------------------------------------------
# EnterpriseExporter.increment_counter (lines 276-278)
# ---------------------------------------------------------------------------


def test_increment_counter_calls_add_on_counter() -> None:
    """increment_counter calls .add() on the matching counter instrument."""
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    counter = provider.get_meter("test").create_counter("test.tokens")

    labels: dict[str, AttributeValue] = {"tenant_id": "t1", "app_id": "app-1"}
    with _running_exporter(_make_grpc_config()) as exporter:
        exporter._counters[EnterpriseTelemetryCounter.TOKENS] = counter
        exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, 50, labels)

    metrics_data = reader.get_metrics_data()
    assert metrics_data is not None
    metrics = metrics_data.resource_metrics[0].scope_metrics[0].metrics
    data_point = metrics[0].data.data_points[0]
    assert isinstance(data_point, NumberDataPoint)
    assert data_point.value == 50
    assert data_point.attributes is not None
    assert dict(data_point.attributes) == labels
    provider.shutdown()


def test_increment_counter_unknown_name_is_noop() -> None:
    """increment_counter silently does nothing when the counter is not found."""
    with _running_exporter(_make_grpc_config()) as exporter:
        exporter._counters.clear()

        # Should not raise
        exporter.increment_counter(EnterpriseTelemetryCounter.TOKENS, 5, {})


# ---------------------------------------------------------------------------
# EnterpriseExporter.record_histogram (lines 283-285)
# ---------------------------------------------------------------------------


def test_record_histogram_calls_record_on_histogram() -> None:
    """record_histogram calls .record() on the matching histogram instrument."""
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    histogram = provider.get_meter("test").create_histogram("test.workflow.duration")

    labels: dict[str, AttributeValue] = {"tenant_id": "t1"}
    with _running_exporter(_make_grpc_config()) as exporter:
        exporter._histograms[EnterpriseTelemetryHistogram.WORKFLOW_DURATION] = histogram
        exporter.record_histogram(EnterpriseTelemetryHistogram.WORKFLOW_DURATION, float("3.14"), labels)

    metrics_data = reader.get_metrics_data()
    assert metrics_data is not None
    metrics = metrics_data.resource_metrics[0].scope_metrics[0].metrics
    data_point = metrics[0].data.data_points[0]
    assert isinstance(data_point, HistogramDataPoint)
    assert data_point.count == 1
    assert data_point.sum == float("3.14")
    assert data_point.attributes is not None
    assert dict(data_point.attributes) == labels
    provider.shutdown()


def test_record_histogram_unknown_name_is_noop() -> None:
    """record_histogram silently does nothing when the histogram is not found."""
    with _running_exporter(_make_grpc_config()) as exporter:
        exporter._histograms.clear()

        # Should not raise
        exporter.record_histogram(EnterpriseTelemetryHistogram.WORKFLOW_DURATION, 1.0, {})


@pytest.mark.parametrize("signal_headers", [False, True])
@pytest.mark.parametrize(
    ("custom_headers", "api_key"),
    [("", ""), ("x-scope-orgid=example", ""), ("x-scope-orgid=example", "enterprise-only")],
)
def test_http_exports_use_only_enterprise_headers(
    monkeypatch: pytest.MonkeyPatch, signal_headers: bool, custom_headers: str, api_key: str
) -> None:
    with otlp_receiver(monkeypatch, signal_headers=signal_headers) as (endpoint, received):
        config = _make_grpc_config(
            ENTERPRISE_OTLP_ENDPOINT=endpoint,
            ENTERPRISE_OTLP_PROTOCOL="http",
            ENTERPRISE_OTLP_HEADERS=custom_headers,
            ENTERPRISE_OTLP_API_KEY=api_key,
        )
        with _running_exporter(config) as exporter:
            exporter.export_span("example", {})
            exporter.increment_counter(EnterpriseTelemetryCounter.REQUESTS, 1, {})

    assert {path for path, _ in received} == {"/v1/traces", "/v1/metrics"}
    for path, headers in received:
        assert headers["content-type"] == "application/x-protobuf"
        assert headers["content-encoding"] == ("gzip" if path == "/v1/traces" else "deflate")
        assert headers.get("x-scope-orgid") == ("example" if custom_headers else None)
        assert headers.get("authorization") == ("Bearer enterprise-only" if api_key else None)
        assert "x-global" not in headers
        assert "x-signal" not in headers
