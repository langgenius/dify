"""Remove exception text from spans before they leave the process.

Exception messages, log messages and formatted stack traces can quote user input. Exception
types, span structure, status codes and timings are kept. Application logs and Sentry are
not affected.
"""

from collections.abc import Sequence
from typing import override

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.util import BoundedList
from opentelemetry.semconv.attributes.exception_attributes import (
    EXCEPTION_MESSAGE,
    EXCEPTION_STACKTRACE,
    EXCEPTION_TYPE,
)
from opentelemetry.trace import Status, StatusCode
from werkzeug.http import HTTP_STATUS_CODES

_EXCEPTION_EVENT = "exception"
_CONTENT_KEYS = frozenset({EXCEPTION_MESSAGE, EXCEPTION_STACKTRACE, "log.message", "error.message"})

# Status descriptions that never contain exception text.
_HTTP_STATUS_LINES = frozenset(f"{code} {phrase.upper()}" for code, phrase in HTTP_STATUS_CODES.items())


class ContentRedactingSpanExporter(SpanExporter):
    """Forward spans to another exporter with exception text removed."""

    def __init__(self, exporter: SpanExporter) -> None:
        self._exporter = exporter

    @override
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._exporter.export([_redact_span(span) for span in spans])

    @override
    def shutdown(self) -> None:
        self._exporter.shutdown()

    @override
    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def _redact_span(span: ReadableSpan) -> ReadableSpan:
    events: BoundedList = BoundedList(None)
    events.extend([_redact_event(event) for event in span.events])
    events.dropped = span.dropped_events
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=span.attributes,
        events=events,
        links=span.links,
        kind=span.kind,
        status=_redact_status(span.status, span.events),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def _redact_event(event: Event) -> Event:
    attributes = event.attributes or {}
    if _CONTENT_KEYS.isdisjoint(attributes):
        return event

    redacted = {key: value for key, value in attributes.items() if key not in _CONTENT_KEYS}
    return Event(event.name, attributes=redacted, timestamp=event.timestamp)


def _redact_status(status: Status, events: Sequence[Event]) -> Status:
    """Keep HTTP status lines; replace any other description with the recorded exception type, if there is one."""
    description = status.description
    if not description or description in _HTTP_STATUS_LINES:
        return status

    for event in reversed(events):
        if event.name == _EXCEPTION_EVENT and event.attributes and EXCEPTION_TYPE in event.attributes:
            return Status(StatusCode.ERROR, str(event.attributes[EXCEPTION_TYPE]))

    return Status(StatusCode.ERROR)
