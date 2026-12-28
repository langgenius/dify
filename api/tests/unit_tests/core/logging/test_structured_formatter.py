"""Tests for structured JSON formatter."""

import logging
import sys
from pathlib import Path

import orjson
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
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter(service_name="test-service")
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=42,
            msg="Test message",
            args=(),
            exc_info=None,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert log_dict["severity"] == "INFO"
        assert log_dict["service"] == "test-service"
        assert log_dict["caller"] == "test.py:42"
        assert log_dict["message"] == "Test message"
        assert "ts" in log_dict
        assert log_dict["ts"].endswith("Z")

    def test_severity_mapping(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()

        test_cases = [
            (logging.DEBUG, "DEBUG"),
            (logging.INFO, "INFO"),
            (logging.WARNING, "WARN"),
            (logging.ERROR, "ERROR"),
            (logging.CRITICAL, "ERROR"),
        ]

        for level, expected_severity in test_cases:
            record = logging.LogRecord(
                name="test",
                level=level,
                pathname="test.py",
                lineno=1,
                msg="Test",
                args=(),
                exc_info=None,
            )
            output = formatter.format(record)
            log_dict = orjson.loads(output)
            assert log_dict["severity"] == expected_severity, f"Level {level} should map to {expected_severity}"

    def test_error_with_stack_trace(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()

        try:
            raise ValueError("Test error")
        except ValueError:
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=10,
            msg="Error occurred",
            args=(),
            exc_info=exc_info,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert log_dict["severity"] == "ERROR"
        assert "stack_trace" in log_dict
        assert "ValueError: Test error" in log_dict["stack_trace"]

    def test_error_with_call_stack_and_without_exception(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=10,
            msg="Invalid provider response",
            args=(),
            exc_info=None,
            sinfo='Stack (most recent call last):\n  File "test.py", line 10',
        )

        output = orjson.loads(StructuredJSONFormatter().format(record))

        assert output["stack_trace"] == record.stack_info

    def test_no_stack_trace_for_info(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()

        try:
            raise ValueError("Test error")
        except ValueError:
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Info message",
            args=(),
            exc_info=exc_info,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert "stack_trace" not in log_dict

    def test_trace_context_included(self) -> None:
        record = _make_record()
        span = NonRecordingSpan(SpanContext(0x5B8AA5A2D2C872E8321CF37308D69DF2, 0x051581BF3BB55C45, False))
        with use_span(span):
            TraceContextFilter().filter(record)

        log_dict = orjson.loads(StructuredJSONFormatter().format(record))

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

        event = orjson.loads(StructuredJSONFormatter().format(record))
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
        assert orjson.loads(StructuredJSONFormatter().format(record))["caller"] == "worker.py:9"

    def test_identity_context_included(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test",
            args=(),
            exc_info=None,
        )
        record.tenant_id = "t-global-corp"
        record.user_id = "u-admin-007"
        record.user_type = "admin"

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert "identity" in log_dict
        assert log_dict["identity"]["tenant_id"] == "t-global-corp"
        assert log_dict["identity"]["user_id"] == "u-admin-007"
        assert log_dict["identity"]["user_type"] == "admin"

    def test_no_identity_when_empty(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test",
            args=(),
            exc_info=None,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert "identity" not in log_dict

    def test_attributes_included(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test",
            args=(),
            exc_info=None,
        )
        record.attributes = {"order_id": "ord-123", "amount": 99.99}

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert log_dict["attributes"]["order_id"] == "ord-123"
        assert log_dict["attributes"]["amount"] == 99.99

    def test_message_with_args(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="User %s logged in from %s",
            args=("john", "192.168.1.1"),
            exc_info=None,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        assert log_dict["message"] == "User john logged in from 192.168.1.1"

    def test_timestamp_format(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test",
            args=(),
            exc_info=None,
        )

        output = formatter.format(record)
        log_dict = orjson.loads(output)

        # Verify ISO 8601 format with Z suffix
        ts = log_dict["ts"]
        assert ts.endswith("Z")
        assert "T" in ts
        # Should have milliseconds
        assert "." in ts

    def test_fallback_for_non_serializable_attributes(self) -> None:
        from core.logging.structured_formatter import StructuredJSONFormatter

        formatter = StructuredJSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test with non-serializable",
            args=(),
            exc_info=None,
        )
        # Set is not serializable by orjson
        record.attributes = {"items": {1, 2, 3}, "custom": object()}

        # Should not raise, fallback to json.dumps with default=str
        output = formatter.format(record)

        # Verify it's valid JSON (parsed by stdlib json since orjson may fail)
        import json

        log_dict = json.loads(output)
        assert log_dict["message"] == "Test with non-serializable"
        assert "attributes" in log_dict
