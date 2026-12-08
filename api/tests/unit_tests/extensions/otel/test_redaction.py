"""Exception text is removed from exported spans; everything else is kept."""

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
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
# Each continuation line imitates a part of a traceback that is otherwise kept.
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


@pytest.fixture
def pipeline() -> Iterator[_Pipeline]:
    original, redacted = InMemorySpanExporter(), InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(original))
    provider.add_span_processor(SimpleSpanProcessor(ContentRedactingSpanExporter(redacted)))
    yield _Pipeline(provider.get_tracer("test", "1.0"), original, redacted)
    provider.shutdown()


def _raise(message: str) -> None:
    raise ValueError(message)


def _raise_chained(message: str) -> None:
    try:
        _raise(f"{MARKER} inner\n{MARKER}: inner continuation")
    except ValueError as exc:
        raise RuntimeError(message) from exc


def _stacktrace(span: ReadableSpan) -> str:
    attributes = next(event.attributes for event in span.events if event.name == "exception")
    assert attributes is not None
    return str(attributes["exception.stacktrace"])


def _frames(stacktrace: str) -> list[str]:
    return [line for line in stacktrace.split("\n") if line.startswith('  File "/')]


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


def test_decorator_handler_keeps_frames_and_types_of_chained_exceptions(pipeline: _Pipeline) -> None:
    with pytest.raises(RuntimeError):
        SpanHandler().wrapper(pipeline.tracer, _raise_chained, MULTILINE_MESSAGE)

    original, redacted = pipeline.single_span()
    assert MARKER in original.to_json()
    assert MARKER not in redacted.to_json()
    _assert_structure_kept(original, redacted)
    assert redacted.status.description == "RuntimeError"

    stacktrace = _stacktrace(redacted)
    assert _frames(stacktrace) == _frames(_stacktrace(original))
    assert "in _raise\n    raise ValueError(message)\n" in stacktrace
    assert "\nValueError\n\nThe above exception was the direct cause of the following exception:\n" in stacktrace
    assert stacktrace.endswith("\nRuntimeError\n")

    for before, after in zip(original.events, redacted.events, strict=True):
        assert before.attributes is not None
        assert after.attributes is not None
        assert set(before.attributes) - set(after.attributes) == {"exception.message"}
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


def test_rejected_source_of_a_syntax_error_is_removed(pipeline: _Pipeline) -> None:
    source = f"{MARKER} = = 1"
    with pytest.raises(SyntaxError), pipeline.tracer.start_as_current_span("compile"):
        compile(source, "<string>", "exec")

    original, redacted = pipeline.single_span()
    assert MARKER in original.to_json()
    assert MARKER not in redacted.to_json()
    assert _stacktrace(redacted).endswith("\nSyntaxError\n")


def test_exception_without_traceback_keeps_its_type(pipeline: _Pipeline) -> None:
    with pipeline.tracer.start_as_current_span("node") as span:
        span.record_exception(ValueError(MARKER))

    _, redacted = pipeline.single_span()
    assert _stacktrace(redacted) == "ValueError\n"


def test_error_message_of_other_events_is_removed(pipeline: _Pipeline) -> None:
    with pipeline.tracer.start_as_current_span("retrieval") as span:
        span.add_event("dataset_retrieval.skipped", {"dataset_id": "ds", "error.type": "E", "error.message": MARKER})

    _, redacted = pipeline.single_span()
    assert redacted.events[0].attributes == {"dataset_id": "ds", "error.type": "E"}


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("500 INTERNAL SERVER ERROR", "500 INTERNAL SERVER ERROR"),
        ("ReadTimeout", "ReadTimeout"),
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
