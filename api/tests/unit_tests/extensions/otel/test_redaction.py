"""Exception text is removed from exported spans; everything else is kept."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import ReadableSpan, SpanLimits, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode, Tracer

from dify_app import DifyApp
from enums import DeploymentEdition
from extensions import ext_otel
from extensions.otel.decorators.handler import SpanHandler
from extensions.otel.instrumentation import ExceptionLoggingHandler
from extensions.otel.redaction import ContentRedactingSpanExporter

MARKER = "SECRET"
# Each continuation line imitates a part of a formatted traceback.
MULTILINE_MESSAGE = "\n".join(
    [
        f"{MARKER} first line",
        MARKER,
        f"{MARKER}: looks like an exception header",
        f'  File "{MARKER}.py", line 1, in {MARKER}',
        f"    {MARKER} = 1",
        "",
        "During handling of the above exception, another exception occurred:",
        "",
        "Traceback (most recent call last):",
        f'  File "{MARKER}.py", line 1, in {MARKER}',
        f"{MARKER}Error: nested",
    ]
)


@dataclass
class _Pipeline:
    """One provider that sends every span to a plain and a redacting exporter."""

    tracer: Tracer
    original: InMemorySpanExporter
    redacted: InMemorySpanExporter

    def single_span(self) -> tuple[ReadableSpan, ReadableSpan]:
        (original,) = self.original.get_finished_spans()
        (redacted,) = self.redacted.get_finished_spans()
        return original, redacted


def _build_pipeline(span_limits: SpanLimits | None = None) -> _Pipeline:
    original, redacted = InMemorySpanExporter(), InMemorySpanExporter()
    provider = TracerProvider(span_limits=span_limits, shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(original))
    provider.add_span_processor(SimpleSpanProcessor(ContentRedactingSpanExporter(redacted)))
    return _Pipeline(provider.get_tracer("test", "1.0"), original, redacted)


@pytest.fixture
def pipeline() -> _Pipeline:
    return _build_pipeline()


def _raise(message: str) -> None:
    raise ValueError(message)


def _raise_chained(message: str) -> None:
    try:
        _raise(MULTILINE_MESSAGE)
    except ValueError as exc:
        raise RuntimeError(message) from exc


def _assert_structure_kept(original: ReadableSpan, redacted: ReadableSpan) -> None:
    for field in (
        "name",
        "context",
        "parent",
        "kind",
        "start_time",
        "end_time",
        "attributes",
        "links",
        "resource",
        "instrumentation_scope",
        "dropped_attributes",
        "dropped_events",
        "dropped_links",
    ):
        assert vars(type(original))[field].fget(redacted) == vars(type(original))[field].fget(original), field
    assert redacted.status.status_code is original.status.status_code
    assert [(e.name, e.timestamp) for e in redacted.events] == [(e.name, e.timestamp) for e in original.events]


def test_chained_exception_keeps_only_its_type(pipeline: _Pipeline) -> None:
    with pytest.raises(RuntimeError):
        SpanHandler().wrapper(pipeline.tracer, _raise_chained, MARKER)

    original, redacted = pipeline.single_span()
    assert MARKER in original.to_json()
    assert MARKER not in redacted.to_json()
    _assert_structure_kept(original, redacted)
    assert redacted.status.description == "RuntimeError"

    for before, after in zip(original.events, redacted.events, strict=True):
        assert before.attributes is not None
        assert after.attributes is not None
        assert set(before.attributes) - set(after.attributes) == {"exception.message", "exception.stacktrace"}
        assert after.attributes["exception.type"] == "RuntimeError"
        assert after.attributes["exception.escaped"] == before.attributes["exception.escaped"]


def test_logged_exception_keeps_log_location(pipeline: _Pipeline) -> None:
    logger = logging.Logger("test.redaction")
    logger.addHandler(ExceptionLoggingHandler())
    with pipeline.tracer.start_as_current_span("request"):
        try:
            _raise(MULTILINE_MESSAGE)
        except ValueError:
            logger.exception("failed for %s", MARKER)

    original, redacted = pipeline.single_span()
    assert MARKER in original.to_json()
    assert MARKER not in redacted.to_json()
    _assert_structure_kept(original, redacted)
    log_event = redacted.events[0]
    assert log_event.name == "log.exception"
    assert log_event.attributes is not None
    assert set(log_event.attributes) == {"log.level", "log.logger", "log.file.path", "log.file.line"}
    assert redacted.status.description == "ValueError"


def test_error_message_of_other_events_is_removed(pipeline: _Pipeline) -> None:
    with pipeline.tracer.start_as_current_span("retrieval") as span:
        span.add_event("dataset_retrieval.skipped", {"dataset_id": "ds", "error.type": "E", "error.message": MARKER})

    _, redacted = pipeline.single_span()
    assert redacted.events[0].attributes == {"dataset_id": "ds", "error.type": "E"}


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("500 INTERNAL SERVER ERROR", "500 INTERNAL SERVER ERROR"),
        # Exception text can look like a type name.
        (f"{MARKER}ValueError", None),
        # SQLAlchemy and WSGI instrumentation set exception text without an exception event.
        (f'duplicate key value violates unique constraint "x" DETAIL: ({MARKER})', None),
        (MARKER, None),
        (f"500 {MARKER}", None),
    ],
)
def test_status_description_without_exception_event(
    pipeline: _Pipeline, description: str, expected: str | None
) -> None:
    with pipeline.tracer.start_as_current_span("db") as span:
        span.set_status(Status(StatusCode.ERROR, description))

    original, redacted = pipeline.single_span()
    _assert_structure_kept(original, redacted)
    assert redacted.status.description == expected


def test_status_uses_the_exception_type_when_other_events_follow(pipeline: _Pipeline) -> None:
    with pipeline.tracer.start_as_current_span("node") as span:
        span.record_exception(ValueError(MARKER))
        span.add_event("cleanup")
        span.set_status(Status(StatusCode.ERROR, MARKER))

    _, redacted = pipeline.single_span()
    assert redacted.status.description == "ValueError"


def test_force_flush_is_forwarded() -> None:
    assert ContentRedactingSpanExporter(InMemorySpanExporter()).force_flush()


def test_status_description_is_removed_when_the_sdk_drops_the_exception_event() -> None:
    pipeline = _build_pipeline(SpanLimits(max_events=0))
    error = ValueError(f"{MARKER}ValueError")
    with pipeline.tracer.start_as_current_span("node") as span:
        span.record_exception(error)
        span.set_status(Status(StatusCode.ERROR, str(error)))

    original, redacted = pipeline.single_span()
    assert original.status.description == f"{MARKER}ValueError"
    assert not original.events
    assert original.dropped_events == 1
    _assert_structure_kept(original, redacted)
    assert redacted.status.description is None


def test_successful_span_is_unchanged(pipeline: _Pipeline) -> None:
    with pipeline.tracer.start_as_current_span("ok", attributes={"key": "value"}) as span:
        span.add_event("checkpoint", {"step": 1})
        span.set_status(Status(StatusCode.OK))

    original, redacted = pipeline.single_span()
    assert redacted.to_json() == original.to_json()


@pytest.mark.parametrize(
    ("edition", "include_content", "redacts"),
    [
        (DeploymentEdition.ENTERPRISE, False, True),
        (DeploymentEdition.ENTERPRISE, True, False),
        (DeploymentEdition.COMMUNITY, False, False),
        (DeploymentEdition.CLOUD, False, False),
    ],
)
def test_init_app_redacts_only_when_content_is_disabled(
    edition: DeploymentEdition,
    include_content: bool,
    redacts: bool,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=edition,
        ENTERPRISE_INCLUDE_CONTENT=include_content,
        OTEL_EXPORTER_TYPE="console",
        OTEL_SAMPLING_RATE=1.0,
    )
    exporter = InMemorySpanExporter()
    tracer_providers: list[TracerProvider] = []
    meter_providers: list[MeterProvider] = []
    monkeypatch.setattr("opentelemetry.sdk.trace.export.ConsoleSpanExporter", lambda: exporter)
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", tracer_providers.append)
    monkeypatch.setattr("opentelemetry.metrics.set_meter_provider", meter_providers.append)
    monkeypatch.setattr("extensions.otel.instrumentation.init_instruments", lambda _app: None)
    monkeypatch.setattr("extensions.otel.runtime.setup_context_propagation", lambda: None)
    monkeypatch.setattr("services.moderation_tracing._include_content", True)
    monkeypatch.setattr("atexit.register", lambda _callback: None)

    ext_otel.init_app(DifyApp(__name__))

    (provider,) = tracer_providers
    with pytest.raises(ValueError, match=MARKER), provider.get_tracer("test").start_as_current_span("span"):
        _raise(MARKER)
    provider.force_flush()
    (span,) = exporter.get_finished_spans()
    provider.shutdown()
    meter_providers[0].shutdown()

    assert (MARKER not in span.to_json()) is redacts
