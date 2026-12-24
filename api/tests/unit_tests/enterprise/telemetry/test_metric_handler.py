"""Unit tests for EnterpriseMetricHandler."""

import json
import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple
from unittest.mock import MagicMock, patch

import pytest
from opentelemetry.util.types import AttributeValue

from enterprise.telemetry.contracts import TelemetryCase, TelemetryEnvelope
from enterprise.telemetry.entities import EnterpriseTelemetryCounter, EnterpriseTelemetryEvent
from enterprise.telemetry.metric_handler import EnterpriseMetricHandler


class _Counter(NamedTuple):
    name: EnterpriseTelemetryCounter
    value: int
    labels: dict[str, AttributeValue]


class _Event(NamedTuple):
    attributes: dict[str, AttributeValue | None]
    tenant_id: str | None
    user_id: str | None


@dataclass
class _TelemetrySink:
    """The exporter the handler counts on, with the telemetry log lines it wrote."""

    caplog: pytest.LogCaptureFixture
    include_content: bool = False
    counters: list[_Counter] = field(default_factory=list)

    def increment_counter(
        self, name: EnterpriseTelemetryCounter, value: int, labels: dict[str, AttributeValue]
    ) -> None:
        self.counters.append(_Counter(name, value, labels))

    @property
    def events(self) -> list[_Event]:
        records = [record for record in self.caplog.records if record.name == "dify.telemetry"]
        assert all(record.levelno == logging.INFO for record in records)
        return [
            _Event(
                dict(record.__dict__["attributes"]),
                record.__dict__.get("tenant_id"),
                record.__dict__.get("user_id"),
            )
            for record in records
        ]


@pytest.fixture
def mock_redis() -> Iterator[MagicMock]:
    with patch("enterprise.telemetry.metric_handler.redis_client") as mock:
        yield mock


@pytest.fixture
def telemetry_sink(caplog: pytest.LogCaptureFixture) -> Iterator[_TelemetrySink]:
    """Capture the structured telemetry log and the exported counters."""
    sink = _TelemetrySink(caplog)
    with (
        patch("extensions.ext_enterprise_telemetry.get_enterprise_exporter") as mock_get_exporter,
        caplog.at_level(logging.INFO, logger="dify.telemetry"),
    ):
        mock_get_exporter.return_value = sink
        yield sink


def _make_envelope(
    case: TelemetryCase,
    payload: Mapping[str, str | None] | None = None,
    *,
    event_id: str = "test-event",
    tenant_id: str = "test-tenant",
    metadata: dict[str, str] | None = None,
) -> TelemetryEnvelope:
    return TelemetryEnvelope(
        case=case,
        tenant_id=tenant_id,
        event_id=event_id,
        payload=dict(payload or {}),
        metadata=metadata,
    )


@pytest.mark.parametrize(
    ("case", "payload", "event_name", "event_attributes", "timestamp", "counter", "counter_labels"),
    [
        (
            TelemetryCase.APP_CREATED,
            {"app_id": "app-789", "mode": "chat"},
            EnterpriseTelemetryEvent.APP_CREATED,
            {"dify.app.mode": "chat"},
            "dify.app.created_at",
            EnterpriseTelemetryCounter.APP_CREATED,
            {"mode": "chat"},
        ),
        (
            TelemetryCase.APP_UPDATED,
            {"app_id": "app-789"},
            EnterpriseTelemetryEvent.APP_UPDATED,
            {},
            "dify.app.updated_at",
            EnterpriseTelemetryCounter.APP_UPDATED,
            {},
        ),
        (
            TelemetryCase.APP_DELETED,
            {"app_id": "app-789"},
            EnterpriseTelemetryEvent.APP_DELETED,
            {},
            "dify.app.deleted_at",
            EnterpriseTelemetryCounter.APP_DELETED,
            {},
        ),
    ],
)
def test_handle_app_event_emits_event_and_counter(
    mock_redis: MagicMock,
    telemetry_sink: _TelemetrySink,
    case: TelemetryCase,
    payload: dict[str, str],
    event_name: EnterpriseTelemetryEvent,
    event_attributes: dict[str, str],
    timestamp: str,
    counter: EnterpriseTelemetryCounter,
    counter_labels: dict[str, str],
) -> None:
    mock_redis.set.return_value = True

    EnterpriseMetricHandler().handle(_make_envelope(case, payload, event_id="event-456", tenant_id="tenant-123"))

    (event,) = telemetry_sink.events
    assert event.tenant_id == "tenant-123"
    assert event.attributes.pop(timestamp)
    assert event.attributes == {
        "dify.event.name": event_name,
        "dify.event.signal": "metric_only",
        "dify.app_id": "app-789",
        "dify.tenant_id": "tenant-123",
        "dify.event.id": "event-456",
        **event_attributes,
    }
    assert telemetry_sink.counters == [(counter, 1, {"tenant_id": "tenant-123", "app_id": "app-789", **counter_labels})]


@pytest.mark.parametrize(
    ("include_content", "content_attributes"), [(True, {"dify.feedback.content": "Great!"}), (False, {})]
)
def test_handle_feedback_created_emits_content_only_when_enabled(
    mock_redis: MagicMock,
    telemetry_sink: _TelemetrySink,
    include_content: bool,
    content_attributes: dict[str, str],
) -> None:
    telemetry_sink.include_content = include_content
    mock_redis.set.return_value = True
    envelope = _make_envelope(
        TelemetryCase.FEEDBACK_CREATED,
        {
            "message_id": "msg-001",
            "app_id": "app-789",
            "conversation_id": "conv-123",
            "from_end_user_id": "user-456",
            "from_account_id": None,
            "rating": "like",
            "from_source": "api",
            "content": "Great!",
        },
        event_id="event-456",
        tenant_id="tenant-123",
    )

    EnterpriseMetricHandler().handle(envelope)

    (event,) = telemetry_sink.events
    assert event.tenant_id == "tenant-123"
    assert event.user_id == "user-456"
    assert event.attributes.pop("dify.feedback.created_at")
    assert event.attributes == {
        "dify.event.name": EnterpriseTelemetryEvent.FEEDBACK_CREATED,
        "dify.event.signal": "metric_only",
        "dify.message.id": "msg-001",
        "dify.tenant_id": "tenant-123",
        "dify.event.id": "event-456",
        "dify.app_id": "app-789",
        "dify.conversation.id": "conv-123",
        "gen_ai.user.id": "user-456",
        "dify.feedback.rating": "like",
        "dify.feedback.from_source": "api",
        **content_attributes,
    }
    assert telemetry_sink.counters == [
        (
            EnterpriseTelemetryCounter.FEEDBACK,
            1,
            {"tenant_id": "tenant-123", "app_id": "app-789", "rating": "like"},
        )
    ]


def test_handle_skips_duplicate_event(mock_redis: MagicMock, telemetry_sink: _TelemetrySink) -> None:
    mock_redis.set.side_effect = [True, None]
    handler = EnterpriseMetricHandler()
    envelope = _make_envelope(TelemetryCase.APP_CREATED, {"app_id": "app-123", "mode": "chat"})

    handler.handle(envelope)
    handler.handle(envelope)

    assert len(telemetry_sink.events) == 1
    assert len(telemetry_sink.counters) == 1


def test_handle_processes_event_when_dedup_backend_is_unavailable(
    mock_redis: MagicMock,
    telemetry_sink: _TelemetrySink,
    caplog: pytest.LogCaptureFixture,
) -> None:
    mock_redis.set.side_effect = Exception("Redis unavailable")
    envelope = _make_envelope(TelemetryCase.APP_CREATED, {"app_id": "app-123", "mode": "chat"})

    EnterpriseMetricHandler().handle(envelope)

    assert len(telemetry_sink.events) == 1
    assert "Redis unavailable for deduplication check" in caplog.text


def test_handle_rehydrates_payload_from_object_storage(mock_redis: MagicMock, telemetry_sink: _TelemetrySink) -> None:
    mock_redis.set.return_value = True
    envelope = _make_envelope(
        TelemetryCase.APP_CREATED,
        metadata={"payload_ref": "telemetry/test-tenant/test-event.json"},
    )

    with patch("enterprise.telemetry.metric_handler.storage") as mock_storage:
        mock_storage.load.return_value = json.dumps({"app_id": "app-stored", "mode": "workflow"}).encode("utf-8")
        EnterpriseMetricHandler().handle(envelope)

    (event,) = telemetry_sink.events
    assert event.attributes["dify.app_id"] == "app-stored"
    assert event.attributes["dify.app.mode"] == "workflow"


@pytest.mark.parametrize("metadata", [None, {"payload_ref": "telemetry/test-tenant/test-event.json"}])
def test_handle_emits_degraded_event_when_payload_is_unavailable(
    mock_redis: MagicMock, telemetry_sink: _TelemetrySink, metadata: dict[str, str] | None
) -> None:
    """The payload is either missing altogether or its object cannot be loaded."""
    mock_redis.set.return_value = True

    with patch("enterprise.telemetry.metric_handler.storage") as mock_storage:
        mock_storage.load.side_effect = Exception("Storage unavailable")
        EnterpriseMetricHandler().handle(_make_envelope(TelemetryCase.APP_CREATED, metadata=metadata))

    (event,) = telemetry_sink.events
    assert event.tenant_id == "test-tenant"
    assert event.attributes == {
        "dify.event.name": EnterpriseTelemetryEvent.REHYDRATION_FAILED,
        "dify.event.signal": "metric_only",
        "tenant_id": "test-tenant",
        "dify.telemetry.error": "Payload rehydration failed for event_id=test-event",
        "dify.telemetry.payload_type": TelemetryCase.APP_CREATED,
        "dify.telemetry.correlation_id": "test-event",
    }
    assert telemetry_sink.counters == []


@pytest.mark.parametrize("case", list(TelemetryCase))
def test_handle_accepts_every_known_case(
    case: TelemetryCase, mock_redis: MagicMock, telemetry_sink: _TelemetrySink
) -> None:
    mock_redis.set.return_value = True

    EnterpriseMetricHandler().handle(_make_envelope(case, {"app_id": "app-1", "mode": "chat"}))

    assert len(telemetry_sink.events) <= 1
