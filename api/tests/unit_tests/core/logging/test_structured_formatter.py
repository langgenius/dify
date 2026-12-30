"""Tests for structured JSON formatter."""

import json
import logging
import re
import sys
from pathlib import Path

from opentelemetry.trace import NonRecordingSpan, SpanContext, use_span

from core.logging.context import task_logging_context, workflow_logging_context
from core.logging.filters import IdentityContextFilter, TraceContextFilter
from core.logging.structured_formatter import StructuredJSONFormatter


def _make_record(
    *, level: int = logging.INFO, lineno: int = 1, msg: str = "Test", args: tuple[object, ...] = ()
) -> logging.LogRecord:
    return logging.LogRecord(
        name="test", level=level, pathname="test.py", lineno=lineno, msg=msg, args=args, exc_info=None
    )


class TestStructuredJSONFormatter:
    def test_basic_log_format(self) -> None:
        formatter = StructuredJSONFormatter(service_name="test-service")

        log_dict = json.loads(formatter.format(_make_record(lineno=42, msg="Test message")))

        # ISO 8601 in UTC with milliseconds and a Z suffix
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", log_dict.pop("ts"))
        # Trace, identity, attributes and stack trace are omitted when the record has none
        assert log_dict == {
            "severity": "INFO",
            "service": "test-service",
            "caller": "test.py:42",
            "message": "Test message",
        }

    def test_severity_mapping(self) -> None:
        formatter = StructuredJSONFormatter()

        test_cases = [
            (logging.DEBUG, "DEBUG"),
            (logging.INFO, "INFO"),
            (logging.WARNING, "WARN"),
            (logging.ERROR, "ERROR"),
            (logging.CRITICAL, "ERROR"),
        ]

        for level, expected_severity in test_cases:
            log_dict = json.loads(formatter.format(_make_record(level=level)))
            assert log_dict["severity"] == expected_severity, f"Level {level} should map to {expected_severity}"

    def test_error_with_stack_trace(self) -> None:
        record = _make_record(level=logging.ERROR, msg="Error occurred")
        try:
            raise ValueError("Test error")
        except ValueError:
            record.exc_info = sys.exc_info()

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["severity"] == "ERROR"
        assert "ValueError: Test error" in log_dict["stack_trace"]

    def test_error_with_call_stack_and_without_exception(self) -> None:
        stack_info = 'Stack (most recent call last):\n  File "test.py", line 10'
        record = _make_record(level=logging.ERROR, msg="Invalid provider response")
        record.stack_info = stack_info

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["stack_trace"] == stack_info

    def test_no_stack_trace_for_info(self) -> None:
        record = _make_record(msg="Info message")
        try:
            raise ValueError("Test error")
        except ValueError:
            record.exc_info = sys.exc_info()

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert "stack_trace" not in log_dict

    def test_trace_context_included(self) -> None:
        record = _make_record()
        span = NonRecordingSpan(SpanContext(0x5B8AA5A2D2C872E8321CF37308D69DF2, 0x051581BF3BB55C45, False))
        with use_span(span):
            TraceContextFilter().filter(record)

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["trace_id"] == "5b8aa5a2d2c872e8321cf37308d69df2"
        assert log_dict["span_id"] == "051581bf3bb55c45"

    def test_correlation_snapshot_and_business_attributes(self) -> None:
        record = _make_record(lineno=42)
        record.pathname = str(Path(__file__).parents[4] / "core/logging/filters.py")
        extras = {"order_id": "order", "request_id": "ignored"}
        record.attributes = extras
        record.trace_id = "1" * 32
        record.span_id = "1" * 16
        with (
            use_span(NonRecordingSpan(SpanContext(1, 0, False))),
            task_logging_context("req-1"),
            workflow_logging_context(tenant_id="tenant", app_id="app", workflow_run_id="run"),
        ):
            TraceContextFilter().filter(record)
            IdentityContextFilter().filter(record)

        event = json.loads(StructuredJSONFormatter().format(record))
        assert event["caller"] == "core/logging/filters.py:42"
        assert "trace_id" not in event
        assert "span_id" not in event
        assert event["identity"] == {"tenant_id": "tenant"}
        assert event["attributes"] == {
            "request_id": "req-1",
            "app_id": "app",
            "workflow_run_id": "run",
            "order_id": "order",
        }
        assert extras == {"order_id": "order", "request_id": "ignored"}

    def test_caller_hides_external_package_path(self) -> None:
        record = logging.LogRecord("ext", logging.INFO, "/opt/site-packages/lib/worker.py", 9, "test", (), None)
        assert json.loads(StructuredJSONFormatter().format(record))["caller"] == "worker.py:9"

    def test_identity_context_included(self) -> None:
        record = _make_record()
        record.tenant_id = "t-global-corp"
        record.user_id = "u-admin-007"
        record.user_type = "admin"

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["identity"] == {
            "tenant_id": "t-global-corp",
            "user_id": "u-admin-007",
            "user_type": "admin",
        }

    def test_attributes_included(self) -> None:
        record = _make_record()
        record.attributes = {"order_id": "ord-123", "amount": 99.99}

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["attributes"] == {"order_id": "ord-123", "amount": 99.99}

    def test_message_with_args(self) -> None:
        record = _make_record(msg="User %s logged in from %s", args=("john", "192.168.1.1"))

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["message"] == "User john logged in from 192.168.1.1"

    def test_fallback_for_non_serializable_attributes(self) -> None:
        record = _make_record(msg="Test with non-serializable")
        record.attributes = {"items": {1, 2, 3}, "custom": object(), "id": 2**100}

        log_dict = json.loads(StructuredJSONFormatter().format(record))

        assert log_dict["attributes"]["id"] == 2**100
        assert log_dict["attributes"]["items"] == "{1, 2, 3}"
        assert isinstance(log_dict["attributes"]["custom"], str)
        assert log_dict["message"] == "Test with non-serializable"
