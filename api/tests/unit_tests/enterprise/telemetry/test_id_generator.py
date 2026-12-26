"""Unit tests for enterprise/telemetry/id_generator.py."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest

from enterprise.telemetry.id_generator import (
    CorrelationIdGenerator,
    _span_id_source_context,
    compute_deterministic_span_id,
    get_correlation_id,
    set_correlation_id,
    set_span_id_source,
)

_UUID_1 = "123e4567-e89b-12d3-a456-426614174000"
_UUID_2 = "987fbc97-4bed-5078-9f07-9141ba07c9f3"


class TestComputeDeterministicSpanId:
    def test_returns_lower_64_bits_of_uuid(self) -> None:
        assert compute_deterministic_span_id(_UUID_1) == 0xA456426614174000
        assert compute_deterministic_span_id(_UUID_2) == 0x9F079141BA07C9F3
        assert compute_deterministic_span_id(_UUID_1) == 0xA456426614174000

    def test_zero_lower_bits_returns_one(self) -> None:
        """When the lower 64 bits of the UUID int are 0, the function must return 1 (OTEL requirement)."""
        assert compute_deterministic_span_id(str(uuid.UUID(int=1 << 64))) == 1

    def test_raises_on_invalid_uuid(self) -> None:
        with pytest.raises((ValueError, AttributeError)):
            compute_deterministic_span_id("not-a-uuid")


class TestContextVariableHelpers:
    def test_set_and_clear_correlation_id(self) -> None:
        set_correlation_id("corr-123")
        assert get_correlation_id() == "corr-123"

        set_correlation_id(None)
        assert get_correlation_id() is None

    def test_set_and_clear_span_id_source(self) -> None:
        set_span_id_source("span-src-1")
        assert _span_id_source_context.get() == "span-src-1"

        set_span_id_source(None)
        assert _span_id_source_context.get() is None


class TestCorrelationIdGeneratorGenerateTraceId:
    def teardown_method(self) -> None:
        set_correlation_id(None)

    def test_returns_uuid_int_when_correlation_id_set(self) -> None:
        generator = CorrelationIdGenerator()

        set_correlation_id(_UUID_1)
        assert generator.generate_trace_id() == 0x123E4567E89B12D3A456426614174000
        set_correlation_id(_UUID_2)
        assert generator.generate_trace_id() == 0x987FBC974BED50789F079141BA07C9F3

    @pytest.mark.parametrize("correlation_id", [None, "not-a-valid-uuid"])
    def test_returns_random_without_a_usable_correlation_id(self, correlation_id: str | None) -> None:
        set_correlation_id(correlation_id)

        with patch("enterprise.telemetry.id_generator.random.getrandbits", return_value=42) as mock_rng:
            trace_id = CorrelationIdGenerator().generate_trace_id()

        mock_rng.assert_called_once_with(128)
        assert trace_id == 42


class TestCorrelationIdGeneratorGenerateSpanId:
    def teardown_method(self) -> None:
        set_span_id_source(None)

    def test_uses_deterministic_span_id_when_source_set(self) -> None:
        generator = CorrelationIdGenerator()

        set_span_id_source(_UUID_1)
        assert generator.generate_span_id() == 0xA456426614174000
        set_span_id_source(_UUID_2)
        assert generator.generate_span_id() == 0x9F079141BA07C9F3

    @pytest.mark.parametrize("source", [None, "not-a-uuid"])
    @pytest.mark.parametrize(("draws", "expected"), [([7], 7), ([0, 99], 99)])
    def test_returns_first_non_zero_random_without_a_usable_source(
        self, source: str | None, draws: list[int], expected: int
    ) -> None:
        """generate_span_id must never return 0, so it draws until the value is non-zero."""
        set_span_id_source(source)

        with patch("enterprise.telemetry.id_generator.random.getrandbits", side_effect=draws):
            assert CorrelationIdGenerator().generate_span_id() == expected
