"""Unit tests for telemetry gateway contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from enterprise.telemetry.contracts import CaseRoute, SignalType, TelemetryCase, TelemetryEnvelope


class TestTelemetryCase:
    """Tests for TelemetryCase enum."""

    def test_case_names_and_values(self) -> None:
        """Verify the names and values of all 14 telemetry cases."""
        assert {case.name: case.value for case in TelemetryCase} == {
            "WORKFLOW_RUN": "workflow_run",
            "NODE_EXECUTION": "node_execution",
            "DRAFT_NODE_EXECUTION": "draft_node_execution",
            "MESSAGE_RUN": "message_run",
            "TOOL_EXECUTION": "tool_execution",
            "MODERATION_CHECK": "moderation_check",
            "SUGGESTED_QUESTION": "suggested_question",
            "DATASET_RETRIEVAL": "dataset_retrieval",
            "GENERATE_NAME": "generate_name",
            "PROMPT_GENERATION": "prompt_generation",
            "APP_CREATED": "app_created",
            "APP_UPDATED": "app_updated",
            "APP_DELETED": "app_deleted",
            "FEEDBACK_CREATED": "feedback_created",
        }


class TestCaseRoute:
    """Tests for CaseRoute model."""

    def test_valid_trace_route(self) -> None:
        """Verify valid trace route creation."""
        route = CaseRoute(signal_type=SignalType.TRACE, ce_eligible=True)
        assert route.signal_type == SignalType.TRACE
        assert route.ce_eligible is True

    def test_valid_metric_log_route(self) -> None:
        """Verify valid metric_log route creation."""
        route = CaseRoute(signal_type=SignalType.METRIC_LOG, ce_eligible=False)
        assert route.signal_type == SignalType.METRIC_LOG
        assert route.ce_eligible is False

    def test_invalid_signal_type(self) -> None:
        """Verify invalid signal_type is rejected."""
        with pytest.raises(ValidationError):
            CaseRoute(signal_type="invalid", ce_eligible=True)


class TestTelemetryEnvelope:
    """Tests for TelemetryEnvelope model."""

    def test_valid_envelope_minimal(self) -> None:
        """Verify valid minimal envelope creation."""
        envelope = TelemetryEnvelope(
            case=TelemetryCase.WORKFLOW_RUN,
            tenant_id="tenant-123",
            event_id="event-456",
            payload={"key": "value"},
        )
        assert envelope.case == TelemetryCase.WORKFLOW_RUN
        assert envelope.tenant_id == "tenant-123"
        assert envelope.event_id == "event-456"
        assert envelope.payload == {"key": "value"}
        assert envelope.metadata is None

    def test_valid_envelope_full(self) -> None:
        """Verify valid envelope with all fields."""
        metadata = {"payload_ref": "telemetry/tenant-789/event-012.json"}
        envelope = TelemetryEnvelope(
            case=TelemetryCase.MESSAGE_RUN,
            tenant_id="tenant-789",
            event_id="event-012",
            payload={"message": "hello"},
            metadata=metadata,
        )
        assert envelope.case == TelemetryCase.MESSAGE_RUN
        assert envelope.tenant_id == "tenant-789"
        assert envelope.event_id == "event-012"
        assert envelope.payload == {"message": "hello"}
        assert envelope.metadata == metadata

    def test_metadata_none(self) -> None:
        """Verify metadata can be None."""
        envelope = TelemetryEnvelope(
            case=TelemetryCase.WORKFLOW_RUN,
            tenant_id="tenant-123",
            event_id="event-456",
            payload={"key": "value"},
            metadata=None,
        )
        assert envelope.metadata is None


class TestEventRoutingMetadata:
    """Verify event classes declare correct routing fields (replaces CASE_ROUTING table tests)."""

    def test_trace_enterprise_only_events(self) -> None:
        from core.telemetry.events import DraftNodeExecutionTraceEvent, PromptGenerationEvent

        for cls in (DraftNodeExecutionTraceEvent, PromptGenerationEvent):
            assert cls.signal_type is SignalType.TRACE  # type: ignore[attr-defined]
            assert cls.ce_eligible is False  # type: ignore[attr-defined]
            assert hasattr(cls, "trace_payload")

    def test_metric_log_events(self) -> None:
        from core.telemetry.events import (
            AppCreatedEvent,
            AppDeletedEvent,
            AppUpdatedEvent,
            FeedbackCreatedEvent,
        )

        for cls in (AppCreatedEvent, AppUpdatedEvent, AppDeletedEvent, FeedbackCreatedEvent):
            assert cls.signal_type is SignalType.METRIC_LOG  # type: ignore[attr-defined]
            assert cls.ce_eligible is False  # type: ignore[attr-defined]
            assert not hasattr(cls, "trace_payload")
