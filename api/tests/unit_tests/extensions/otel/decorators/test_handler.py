"""
Tests for SpanHandler base class.

Test coverage:
- _build_span_name method, through the exported span name
- _extract_arguments method
- wrapper method default implementation
- Signature caching
"""

from collections.abc import Callable

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from extensions.otel.decorators.handler import SpanHandler


@pytest.fixture(autouse=True)
def _otel_enabled(config_overrides: Callable[..., None]) -> None:
    config_overrides(ENABLE_OTEL=True)


class TestSpanHandlerExtractArguments:
    """Test SpanHandler._extract_arguments method."""

    def test_extract_positional_and_keyword_arguments(self) -> None:
        """Test each way to pass arguments, both as the first call of a handler and after other calls."""

        def func(a: int, b: int, c: int) -> None:
            pass

        assert SpanHandler()._extract_arguments(func, 1, 2, 3) == {"a": 1, "b": 2, "c": 3}
        assert SpanHandler()._extract_arguments(func, a=1, b=2, c=3) == {"a": 1, "b": 2, "c": 3}

        handler = SpanHandler()
        assert handler._extract_arguments(func, 7, b=8, c=9) == {"a": 7, "b": 8, "c": 9}
        assert handler._extract_arguments(func, 1, 2, 3) == {"a": 1, "b": 2, "c": 3}
        assert handler._extract_arguments(func, a=4, b=5, c=6) == {"a": 4, "b": 5, "c": 6}

    def test_extract_arguments_with_defaults(self) -> None:
        """Test extracting arguments with default values."""
        handler = SpanHandler()

        def func(a: int, b: int = 10, c: int = 20) -> None:
            pass

        result = handler._extract_arguments(func, 1)

        assert result is not None
        assert result["a"] == 1
        assert result["b"] == 10
        assert result["c"] == 20

    def test_extract_arguments_handles_self(self) -> None:
        """Test extracting arguments from instance method (with self)."""
        handler = SpanHandler()

        class MyClass:
            def method(self, a: int, b: int) -> None:
                pass

        instance = MyClass()
        result = handler._extract_arguments(instance.method, 1, 2)

        assert result is not None
        assert result["a"] == 1
        assert result["b"] == 2

    def test_extract_arguments_returns_none_on_error(self) -> None:
        """Test that _extract_arguments returns None when extraction fails."""
        handler = SpanHandler()

        def func(a: int, b: int) -> None:
            pass

        result = handler._extract_arguments(func, 1)  # pyrefly: ignore[missing-argument]

        assert result is None

    def test_signature_caching(self) -> None:
        """Test that function signatures are cached."""
        handler = SpanHandler()

        def func(a: int, b: int) -> None:
            pass

        assert func not in handler._signature_cache

        handler._extract_arguments(func, 1, 2)
        assert func in handler._signature_cache

        cached_sig = handler._signature_cache[func]
        handler._extract_arguments(func, 3, 4)
        assert handler._signature_cache[func] is cached_sig


class TestSpanHandlerWrapper:
    """Test SpanHandler.wrapper default implementation."""

    def test_wrapper_returns_result_and_exports_ok_span(
        self, tracer_provider_with_memory_exporter: TracerProvider, memory_span_exporter: InMemorySpanExporter
    ) -> None:
        """Test that a successful call gets its arguments and exports one internal span named after the function."""
        handler = SpanHandler()
        tracer = tracer_provider_with_memory_exporter.get_tracer(__name__)

        def my_function(a: int, b: int, c: int = 10) -> int:
            return a + b + c

        result = handler.wrapper(tracer, my_function, 1, 2, c=3)

        assert result == 6
        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == (
            f"{__name__}.TestSpanHandlerWrapper.test_wrapper_returns_result_and_exports_ok_span.<locals>.my_function"
        )
        assert spans[0].kind == SpanKind.INTERNAL
        assert spans[0].status.status_code == StatusCode.OK

    def test_wrapper_records_and_re_raises_exception(
        self, tracer_provider_with_memory_exporter: TracerProvider, memory_span_exporter: InMemorySpanExporter
    ) -> None:
        """Test that a failing call exports one error span and raises the original exception."""
        handler = SpanHandler()
        tracer = tracer_provider_with_memory_exporter.get_tracer(__name__)
        error = ValueError("test error")

        def test_func() -> None:
            raise error

        with pytest.raises(ValueError, match="test error") as caught:
            handler.wrapper(tracer, test_func)

        assert caught.value is error
        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].status.status_code == StatusCode.ERROR
        assert spans[0].status.description is not None
        assert "test error" in spans[0].status.description
        assert spans[0].events
        for event in spans[0].events:
            assert event.name == "exception"
            assert event.attributes is not None
            assert event.attributes["exception.type"] == "ValueError"
            assert event.attributes["exception.message"] == "test error"
