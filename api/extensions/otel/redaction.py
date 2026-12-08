"""Remove exception text from spans before they leave the process.

Exception and log messages can quote user input. Exception types, stack frames, span
structure, status codes and timings are kept, so traces stay usable for debugging.
"""

import re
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
_MESSAGE_KEYS = frozenset({EXCEPTION_MESSAGE, "log.message", "error.message"})

_TRACEBACK_HEADER = "Traceback (most recent call last):"
_CHAIN_SEPARATOR = re.compile(
    r"(\n\n(?:The above exception was the direct cause of the following exception"
    r"|During handling of the above exception, another exception occurred):\n\n)"
    rf"(?={re.escape(_TRACEBACK_HEADER)}\n)"
)
_FRAME = re.compile(r'  File "(?P<file>.+)", line \d+, in .+')
_REPEATED_FRAME = re.compile(r"  \[Previous line repeated \d+ more times?\]")
_QUALIFIED_TYPE = re.compile(r"[\w.<>]+")

# Status descriptions that never contain exception text.
_HTTP_STATUS_LINES = frozenset(f"{code} {phrase.upper()}" for code, phrase in HTTP_STATUS_CODES.items())
_EXCEPTION_TYPE_NAME = re.compile(r"[A-Za-z_]\w*(?:Error|Exception|Timeout)")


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
    if _MESSAGE_KEYS.isdisjoint(attributes) and EXCEPTION_STACKTRACE not in attributes:
        return event

    redacted = {key: value for key, value in attributes.items() if key not in _MESSAGE_KEYS}
    if EXCEPTION_STACKTRACE in redacted:
        redacted[EXCEPTION_STACKTRACE] = _redact_stacktrace(
            str(redacted[EXCEPTION_STACKTRACE]), message=str(attributes.get(EXCEPTION_MESSAGE, ""))
        )
    return Event(event.name, attributes=redacted, timestamp=event.timestamp)


def _redact_status(status: Status, events: Sequence[Event]) -> Status:
    """Keep HTTP status lines and exception type names; any other description may be exception text."""
    description = status.description
    if not description or description in _HTTP_STATUS_LINES:
        return status

    for event in reversed(events):
        if event.name == _EXCEPTION_EVENT and event.attributes and EXCEPTION_TYPE in event.attributes:
            return Status(StatusCode.ERROR, str(event.attributes[EXCEPTION_TYPE]))

    if _EXCEPTION_TYPE_NAME.fullmatch(description):
        return status
    return Status(StatusCode.ERROR)


def _redact_stacktrace(stacktrace: str, *, message: str) -> str:
    # A multi-line message can itself contain a formatted traceback, so remove it before parsing.
    if "\n" in message:
        stacktrace = stacktrace.replace(message, "")

    # The capturing group leaves the separators at the odd positions.
    parts = _CHAIN_SEPARATOR.split(stacktrace)
    parts[::2] = [_redact_traceback(part) for part in parts[::2]]
    return "".join(parts) + "\n"


def _redact_traceback(text: str) -> str:
    """Keep the frames and the exception type of one traceback.

    The first unindented line after the frames is ``Type: message``. Everything after the
    type belongs to the message or its notes.
    """
    kept: list[str] = []
    keep_source = False
    for line in text.split("\n"):
        if line == _TRACEBACK_HEADER and not kept:
            kept.append(line)
        elif frame := _FRAME.fullmatch(line):
            kept.append(line)
            # Pseudo files such as "<string>" and "<template>" hold user-authored code.
            keep_source = not frame["file"].startswith("<")
        elif line.startswith("  "):
            if _REPEATED_FRAME.fullmatch(line):
                kept.append(line)
            elif not line.startswith("    "):
                # Not a frame: the location of a SyntaxError, followed by the rejected source.
                keep_source = False
            elif keep_source:
                kept.append(line)
        elif line:
            exception_type = line.partition(":")[0]
            if _QUALIFIED_TYPE.fullmatch(exception_type):
                kept.append(exception_type)
            break
    return "\n".join(kept)
