"""Unit tests for enterprise/telemetry/telemetry_log.py."""

from __future__ import annotations

import logging

import pytest

from enterprise.telemetry.telemetry_log import (
    compute_span_id_hex,
    compute_trace_id_hex,
    emit_metric_only_event,
    emit_telemetry_log,
)

_UUID_1 = "123e4567-e89b-12d3-a456-426614174000"
_UUID_2 = "987fbc97-4bed-5078-9f07-9141ba07c9f3"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, ""),
        ("", ""),
        ("a" * 32, "a" * 32),
        (_UUID_1, "123e4567e89b12d3a456426614174000"),
        (_UUID_2, "987fbc974bed50789f079141ba07c9f3"),
        (f"  {_UUID_1}  ", "123e4567e89b12d3a456426614174000"),
        (_UUID_1.upper(), "123e4567e89b12d3a456426614174000"),
        ("not-a-uuid", ""),
    ],
)
def test_compute_trace_id_hex(source: str | None, expected: str) -> None:
    assert compute_trace_id_hex(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, ""),
        ("", ""),
        ("abcdef0123456789", "abcdef0123456789"),
        (_UUID_1, "a456426614174000"),
        (_UUID_2, "9f079141ba07c9f3"),
        ("not-a-uuid-at-all!", ""),
    ],
)
def test_compute_span_id_hex(source: str | None, expected: str) -> None:
    assert compute_span_id_hex(source) == expected


def test_trace_id_is_cached() -> None:
    compute_trace_id_hex.cache_clear()

    assert compute_trace_id_hex(_UUID_1) == compute_trace_id_hex(_UUID_1)
    assert compute_trace_id_hex.cache_info().hits >= 1


def test_span_id_is_cached() -> None:
    compute_span_id_hex.cache_clear()

    assert compute_span_id_hex(_UUID_1) == compute_span_id_hex(_UUID_1)
    assert compute_span_id_hex.cache_info().hits >= 1


def _only_record(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    (record,) = caplog.records
    assert record.levelno == logging.INFO
    return record


def _identity(record: logging.LogRecord) -> dict[str, str]:
    """Return the correlation and identity fields present on a log record."""
    fields = ("trace_id", "span_id", "tenant_id", "user_id")
    return {name: record.__dict__[name] for name in fields if name in record.__dict__}


@pytest.mark.parametrize(
    ("event_name", "signal"), [("dify.workflow.run", "metric_only"), ("test.event", "span_detail")]
)
def test_logs_event_name_signal_and_attributes(caplog: pytest.LogCaptureFixture, event_name: str, signal: str) -> None:
    with caplog.at_level(logging.INFO, logger="dify.telemetry"):
        emit_telemetry_log(event_name=event_name, attributes={"tenant_id": "t1"}, signal=signal)

    record = _only_record(caplog)
    assert record.getMessage() == f"telemetry.{signal}"
    assert record.__dict__["attributes"] == {
        "dify.event.name": event_name,
        "dify.event.signal": signal,
        "tenant_id": "t1",
    }


def test_optional_fields_are_absent_by_default(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="dify.telemetry"):
        emit_telemetry_log(event_name="dify.node.run", attributes={"node_type": "code", "elapsed": 0.5})

    record = _only_record(caplog)
    assert record.getMessage() == "telemetry.metric_only"
    assert record.__dict__["attributes"] == {
        "dify.event.name": "dify.node.run",
        "dify.event.signal": "metric_only",
        "node_type": "code",
        "elapsed": 0.5,
    }
    assert _identity(record) == {}


@pytest.mark.parametrize(
    ("trace_id_source", "span_id_source", "tenant_id", "user_id", "expected"),
    [
        (_UUID_1, None, None, None, {"trace_id": "123e4567e89b12d3a456426614174000"}),
        ("bad-id", None, None, None, {}),
        (None, _UUID_1, None, None, {"span_id": "a456426614174000"}),
        (None, None, "tenant-99", None, {"tenant_id": "tenant-99"}),
        (None, None, None, "user-42", {"user_id": "user-42"}),
        (None, None, "t1", "u1", {"tenant_id": "t1", "user_id": "u1"}),
        (
            _UUID_1,
            _UUID_2,
            None,
            None,
            {"trace_id": "123e4567e89b12d3a456426614174000", "span_id": "9f079141ba07c9f3"},
        ),
    ],
)
def test_identity_fields_are_added_when_provided(
    caplog: pytest.LogCaptureFixture,
    trace_id_source: str | None,
    span_id_source: str | None,
    tenant_id: str | None,
    user_id: str | None,
    expected: dict[str, str],
) -> None:
    with caplog.at_level(logging.INFO, logger="dify.telemetry"):
        emit_telemetry_log(
            event_name="test.event",
            attributes={},
            trace_id_source=trace_id_source,
            span_id_source=span_id_source,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        emit_metric_only_event(
            event_name="dify.app.created",
            attributes={"app_id": "app-1"},
            trace_id_source=trace_id_source,
            span_id_source=span_id_source,
            tenant_id=tenant_id,
            user_id=user_id,
        )

    record, metric_only_record = caplog.records
    assert _identity(record) == expected
    assert _identity(metric_only_record) == expected
    assert metric_only_record.__dict__["attributes"] == {
        "dify.event.name": "dify.app.created",
        "dify.event.signal": "metric_only",
        "app_id": "app-1",
    }


def test_nothing_is_logged_when_info_is_disabled(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="dify.telemetry"):
        emit_telemetry_log(event_name="dify.workflow.run", attributes={})
        emit_metric_only_event(event_name="dify.workflow.run", attributes={})

    assert caplog.records == []
