"""
Tests for trace_span decorator.

Test coverage:
- Arguments and return value of the decorated function
- Spans exported by the default handler
"""

from collections.abc import Callable

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from extensions.otel.decorators.base import trace_span


@pytest.fixture(autouse=True)
def _otel_enabled(config_overrides: Callable[..., None]) -> None:
    config_overrides(ENABLE_OTEL=True)


class TestTraceSpan:
    """Test functions decorated with trace_span."""

    @pytest.mark.usefixtures("tracer_provider_with_memory_exporter")
    def test_decorated_function_receives_arguments(self) -> None:
        """Test that each call passes on its own positional, keyword and default arguments."""

        @trace_span()
        def add(a: int, b: int, c: int = 10) -> int:
            return a + b + c

        assert add(2, 3) == 15
        assert add(1, 2, c=3) == 6

    @pytest.mark.usefixtures("tracer_provider_with_memory_exporter")
    def test_success_exports_ok_span_named_after_function(self, memory_span_exporter: InMemorySpanExporter) -> None:
        """Test that a call without arguments exports exactly one OK span."""

        @trace_span()
        def my_test_function() -> str:
            return "result"

        assert my_test_function() == "result"

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == (
            f"{__name__}.TestTraceSpan.test_success_exports_ok_span_named_after_function.<locals>.my_test_function"
        )
        assert spans[0].status.status_code == StatusCode.OK

    @pytest.mark.usefixtures("tracer_provider_with_memory_exporter")
    def test_exception_is_raised_and_recorded_in_span(self, memory_span_exporter: InMemorySpanExporter) -> None:
        """Test that a failing call exports exactly one error span with the exception."""

        @trace_span()
        def test_func() -> None:
            raise ValueError("test error")

        with pytest.raises(ValueError, match="test error"):
            test_func()

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].status.status_code == StatusCode.ERROR
        assert spans[0].events
        for event in spans[0].events:
            assert event.name == "exception"
            assert event.attributes is not None
            assert event.attributes["exception.type"] == "ValueError"
            assert event.attributes["exception.message"] == "test error"
