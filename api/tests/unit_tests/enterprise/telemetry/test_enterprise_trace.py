"""Unit tests for EnterpriseOtelTrace."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NamedTuple
from unittest.mock import patch

import pytest
from opentelemetry.util.types import AttributeValue
from sqlalchemy.orm import Session, sessionmaker

from enterprise.telemetry.enterprise_trace import EnterpriseOtelTrace
from enterprise.telemetry.entities import EnterpriseTelemetryCounter, EnterpriseTelemetryHistogram
from graphon.enums import WorkflowNodeExecutionStatus
from models.enums import CreatorUserRole
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom
from services.tracing.records import (
    BaseTraceInfo,
    DatasetRetrievalTraceInfo,
    DraftNodeExecutionTrace,
    GenerateNameTraceInfo,
    MessageTraceInfo,
    ModerationTraceInfo,
    PromptGenerationTraceInfo,
    SuggestedQuestionTraceInfo,
    ToolTraceInfo,
    TraceMessage,
    WorkflowNodeTraceInfo,
    WorkflowTraceInfo,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _Span(NamedTuple):
    name: str
    attributes: dict[str, AttributeValue | None]
    correlation_id: str | None
    span_id_source: str | None
    start_time: datetime | None
    end_time: datetime | None
    trace_correlation_override: str | None
    parent_span_id_source: str | None


class _Counter(NamedTuple):
    name: EnterpriseTelemetryCounter
    value: int
    labels: dict[str, AttributeValue]


class _Histogram(NamedTuple):
    name: EnterpriseTelemetryHistogram
    value: float
    labels: dict[str, AttributeValue]


class _Log(NamedTuple):
    attributes: dict[str, AttributeValue | None]
    tenant_id: str | None
    user_id: str | None


@dataclass
class _RecordingExporter:
    """Records every span and metric the handler exports, in order."""

    include_content: bool = True
    spans: list[_Span] = field(default_factory=list)
    counters: list[_Counter] = field(default_factory=list)
    histograms: list[_Histogram] = field(default_factory=list)

    def export_span(
        self,
        name: str,
        attributes: dict[str, AttributeValue | None],
        correlation_id: str | None = None,
        span_id_source: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        trace_correlation_override: str | None = None,
        parent_span_id_source: str | None = None,
    ) -> None:
        self.spans.append(
            _Span(
                name,
                dict(attributes),
                correlation_id,
                span_id_source,
                start_time,
                end_time,
                trace_correlation_override,
                parent_span_id_source,
            )
        )

    def increment_counter(
        self, name: EnterpriseTelemetryCounter, value: int, labels: dict[str, AttributeValue]
    ) -> None:
        self.counters.append(_Counter(name, value, labels))

    def record_histogram(
        self, name: EnterpriseTelemetryHistogram, value: float, labels: dict[str, AttributeValue]
    ) -> None:
        self.histograms.append(_Histogram(name, value, labels))

    @property
    def counter_names(self) -> list[EnterpriseTelemetryCounter]:
        return [counter.name for counter in self.counters]


@dataclass
class _Telemetry:
    """A trace handler with the exporter and logger it writes to."""

    handler: EnterpriseOtelTrace
    exporter: _RecordingExporter
    caplog: pytest.LogCaptureFixture

    def trace(self, info: BaseTraceInfo) -> _Log:
        """Trace one record and return the only telemetry log line it wrote."""
        self.caplog.clear()
        with self.caplog.at_level(logging.INFO, logger="dify.telemetry"):
            self.handler.trace(info)
        (record,) = [record for record in self.caplog.records if record.name == "dify.telemetry"]
        assert record.levelno == logging.INFO
        fields = record.__dict__
        return _Log(fields["attributes"], fields.get("tenant_id"), fields.get("user_id"))


@pytest.fixture
def telemetry(caplog: pytest.LogCaptureFixture, sqlite_session_factory: sessionmaker[Session]) -> _Telemetry:
    exporter = _RecordingExporter()
    with patch("extensions.ext_enterprise_telemetry.get_enterprise_exporter", return_value=exporter):
        handler = EnterpriseOtelTrace(session_factory=sqlite_session_factory)
    return _Telemetry(handler, exporter, caplog)


# ---------------------------------------------------------------------------
# Factory helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2024, 1, 10, 12, 0, 0, tzinfo=UTC)
_T1 = datetime(2024, 1, 10, 12, 0, 5, tzinfo=UTC)


def _trace_message() -> TraceMessage:
    return TraceMessage(
        id="msg-001",
        app_id="app-001",
        conversation_id="conv-001",
        workflow_run_id=None,
        query="user input",
        answer="assistant output",
        error=None,
        created_at=_T0,
        model_provider="openai",
        model_id="gpt-4",
        total_price=None,
        currency="USD",
    )


def make_workflow_info(**overrides) -> WorkflowTraceInfo:
    defaults: dict[str, Any] = {
        "node_executions": [],
        "conversation_id": None,
        "message_started_at": None,
        "workflow_app_log_id": None,
        "error": None,
        "invoked_by": None,
        "workflow_id": "wf-001",
        "tenant_id": "tenant-abc",
        "workflow_run_id": "run-001",
        "workflow_run_elapsed_time": 4.5,
        "workflow_run_status": "succeeded",
        "workflow_run_inputs": {"query": "hello"},
        "workflow_run_outputs": {"answer": "world"},
        "workflow_run_version": "1",
        "total_tokens": 100,
        "prompt_tokens": 60,
        "completion_tokens": 40,
        "file_list": [],
        "query": "hello",
        "start_time": _T0,
        "end_time": _T1,
        "metadata": {
            "app_id": "app-001",
            "tenant_id": "tenant-abc",
            "app_name": "MyApp",
            "workspace_name": "WS",
            "triggered_from": "api",
        },
    }
    defaults.update(overrides)
    return WorkflowTraceInfo(**defaults)


def make_node_info(**overrides) -> WorkflowNodeTraceInfo:
    defaults: dict[str, Any] = {
        "workflow_id": "wf-001",
        "workflow_run_id": "run-001",
        "tenant_id": "tenant-abc",
        "node_execution_id": "ne-001",
        "node_id": "node-001",
        "node_type": "llm",
        "title": "LLM Node",
        "status": "succeeded",
        "elapsed_time": 2.5,
        "index": 1,
        "total_tokens": 80,
        "prompt_tokens": 50,
        "completion_tokens": 30,
        "model_provider": "openai",
        "model_name": "gpt-4",
        "start_time": _T0,
        "end_time": _T1,
        "metadata": {
            "app_id": "app-001",
            "tenant_id": "tenant-abc",
            "app_name": "MyApp",
        },
    }
    defaults.update(overrides)
    return WorkflowNodeTraceInfo(**defaults)


def make_draft_node_info(**overrides) -> DraftNodeExecutionTrace:
    defaults: dict[str, Any] = {
        "workflow_id": "wf-001",
        "workflow_run_id": "run-draft-001",
        "tenant_id": "tenant-abc",
        "node_execution_id": "ne-draft-001",
        "node_id": "node-001",
        "node_type": "llm",
        "title": "Draft LLM",
        "status": "succeeded",
        "elapsed_time": 1.2,
        "index": 0,
        "total_tokens": 50,
        "start_time": _T0,
        "end_time": _T1,
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return DraftNodeExecutionTrace(**defaults)


def make_message_info(**overrides) -> MessageTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "message_data": _trace_message(),
        "error": None,
        "file_list": [],
        "gen_ai_server_time_to_first_token": None,
        "llm_streaming_time_to_generate": None,
        "is_streaming_request": False,
        "conversation_model": "gpt-4",
        "message_tokens": 40,
        "answer_tokens": 60,
        "total_tokens": 100,
        "conversation_mode": "chat",
        "start_time": _T0,
        "end_time": _T1,
        "inputs": "user input",
        "outputs": "assistant output",
        "metadata": {
            "app_id": "app-001",
            "tenant_id": "tenant-abc",
            "from_source": "api",
            "ls_provider": "openai",
            "ls_model_name": "gpt-4",
            "status": "succeeded",
        },
    }
    defaults.update(overrides)
    return MessageTraceInfo(**defaults)


def make_tool_info(**overrides) -> ToolTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "tool_name": "web_search",
        "tool_inputs": {"query": "test"},
        "tool_outputs": "search results",
        "tool_config": {"max_results": 5},
        "tool_parameters": {"verbose": True},
        "time_cost": 1.5,
        "error": None,
        "file_url": None,
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return ToolTraceInfo(**defaults)


def make_moderation_info(**overrides) -> ModerationTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "flagged": False,
        "action": "pass",
        "preset_response": "",
        "query": "is this ok?",
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return ModerationTraceInfo(**defaults)


def make_suggested_question_info(**overrides) -> SuggestedQuestionTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "total_tokens": 30,
        "suggested_question": ["Question A?", "Question B?"],
        "level": "info",
        "status": "succeeded",
        "status_message": None,
        "error": None,
        "from_account_id": None,
        "agent_based": False,
        "from_source": "api",
        "workflow_run_id": None,
        "model_provider": "openai",
        "model_id": "gpt-3.5-turbo",
        "start_time": _T0,
        "end_time": _T1,
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return SuggestedQuestionTraceInfo(**defaults)


def make_dataset_retrieval_info(**overrides) -> DatasetRetrievalTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "documents": [
            {
                "metadata": {
                    "dataset_id": "ds-001",
                    "dataset_name": "MyDataset",
                    "document_id": "doc-001",
                    "segment_id": "seg-001",
                    "score": 0.95,
                }
            }
        ],
        "inputs": "search query",
        "error": None,
        "metadata": {
            "app_id": "app-001",
            "tenant_id": "tenant-abc",
            "embedding_models": {
                "ds-001": {
                    "embedding_model_provider": "openai",
                    "embedding_model": "text-embedding-3-small",
                }
            },
        },
    }
    defaults.update(overrides)
    return DatasetRetrievalTraceInfo(**defaults)


def make_generate_name_info(**overrides) -> GenerateNameTraceInfo:
    defaults: dict[str, Any] = {
        "message_id": "msg-001",
        "tenant_id": "tenant-abc",
        "conversation_id": "conv-001",
        "inputs": "some content",
        "outputs": "My Conversation",
        "start_time": _T0,
        "end_time": _T1,
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return GenerateNameTraceInfo(**defaults)


def make_prompt_generation_info(**overrides) -> PromptGenerationTraceInfo:
    defaults: dict[str, Any] = {
        "tenant_id": "tenant-abc",
        "user_id": "user-001",
        "app_id": "app-001",
        "operation_type": "rule_generate",
        "instruction": "Generate a helpful prompt",
        "prompt_tokens": 50,
        "completion_tokens": 100,
        "total_tokens": 150,
        "model_provider": "openai",
        "model_name": "gpt-4",
        "latency": 3.2,
        "total_price": None,
        "currency": None,
        "error": None,
        "metadata": {"app_id": "app-001", "tenant_id": "tenant-abc"},
    }
    defaults.update(overrides)
    return PromptGenerationTraceInfo(**defaults)


_APP = {"tenant_id": "tenant-abc", "app_id": "app-001"}
_MODEL = {"model_provider": "openai", "model_name": "gpt-4"}

# Attributes that every non-span event of the default message carries.
_COMMON_ATTRIBUTES = {
    "dify.event.signal": "metric_only",
    "dify.trace_id": "msg-001",
    "dify.tenant_id": "tenant-abc",
    "dify.app_id": "app-001",
    "dify.app.name": None,
    "dify.workspace.name": None,
    "gen_ai.user.id": None,
    "dify.message.id": "msg-001",
}


# ---------------------------------------------------------------------------
# Constructor and helper methods
# ---------------------------------------------------------------------------


def test_init_raises_when_exporter_is_none(sqlite_session_factory: sessionmaker[Session]) -> None:
    with patch("extensions.ext_enterprise_telemetry.get_enterprise_exporter", return_value=None):
        with pytest.raises(RuntimeError, match="exporter is not initialized"):
            EnterpriseOtelTrace(session_factory=sqlite_session_factory)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("hello", "hello"),
        ({"key": "val"}, {"key": "val"}),
        ([1, 2, 3], [1, 2, 3]),
        (None, None),
        (42, None),
        (True, None),
    ],
)
def test_safe_payload_value(
    telemetry: _Telemetry,
    value: str | dict[str, str] | list[int] | int | None,
    expected: str | dict[str, str] | list[int] | None,
):
    assert telemetry.handler._safe_payload_value(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("hello", "hello"),
        ({"a": 1}, '{"a": 1}'),
        ([1, 2], "[1, 2]"),
        # Values JSON cannot represent are written as strings.
        (_T0, '"2024-01-10 12:00:00+00:00"'),
        (ValueError("not a JSON type"), '"not a JSON type"'),
    ],
)
def test_maybe_json(
    telemetry: _Telemetry,
    value: str | dict[str, int] | list[int] | datetime | ValueError | None,
    expected: str | None,
):
    assert telemetry.handler._maybe_json(value) == expected


# ---------------------------------------------------------------------------
# Workflow runs
# ---------------------------------------------------------------------------


class TestWorkflowTrace:
    def test_emits_span_companion_log_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_workflow_info())

        span_attributes: dict[str, AttributeValue | None] = {
            "dify.trace_id": "run-001",
            "dify.tenant_id": "tenant-abc",
            "dify.app_id": "app-001",
            "dify.workflow.id": "wf-001",
            "dify.workflow.run_id": "run-001",
            "dify.workflow.status": "succeeded",
            "dify.workflow.error": None,
            "dify.workflow.elapsed_time": 4.5,
            "dify.invoke_from": "api",
            "dify.conversation.id": None,
            "dify.message.id": None,
            "dify.invoked_by": None,
            "gen_ai.usage.total_tokens": 100,
            "gen_ai.user.id": None,
        }
        assert telemetry.exporter.spans == [
            _Span(
                name="dify.workflow.run",
                attributes=span_attributes,
                correlation_id="run-001",
                span_id_source="run-001",
                start_time=_T0,
                end_time=_T1,
                trace_correlation_override=None,
                parent_span_id_source=None,
            )
        ]
        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **span_attributes,
            "dify.event.name": "dify.workflow.run",
            "dify.event.signal": "span_detail",
            "dify.app.name": "MyApp",
            "dify.workspace.name": "WS",
            "dify.workflow.version": "1",
            "dify.workflow.inputs": '{"query": "hello"}',
            "dify.workflow.outputs": '{"answer": "world"}',
            "dify.workflow.query": "hello",
        }
        token_labels = {
            **_APP,
            "operation_type": "workflow",
            "model_provider": "",
            "model_name": "",
            "node_type": "",
        }
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.TOKENS, 100, token_labels),
            (EnterpriseTelemetryCounter.INPUT_TOKENS, 60, token_labels),
            (EnterpriseTelemetryCounter.OUTPUT_TOKENS, 40, token_labels),
            (
                EnterpriseTelemetryCounter.REQUESTS,
                1,
                {**_APP, "type": "workflow", "status": "succeeded", "invoke_from": "api"},
            ),
        ]
        # The duration is the wall-clock time, not the recorded elapsed time.
        assert telemetry.exporter.histograms == [
            (EnterpriseTelemetryHistogram.WORKFLOW_DURATION, 5.0, {**_APP, "status": "succeeded"})
        ]

    def test_no_input_token_counter_when_prompt_tokens_zero(self, telemetry: _Telemetry):
        telemetry.trace(make_workflow_info(prompt_tokens=0))

        assert telemetry.exporter.counter_names == [
            EnterpriseTelemetryCounter.TOKENS,
            EnterpriseTelemetryCounter.OUTPUT_TOKENS,
            EnterpriseTelemetryCounter.REQUESTS,
        ]

    def test_parent_trace_context_injected_into_span_attrs(self, telemetry: _Telemetry):
        telemetry.trace(
            make_workflow_info(
                metadata={
                    "app_id": "app-001",
                    "tenant_id": "tenant-abc",
                    "parent_trace_context": {
                        "trace_id": "outer-trace",
                        "parent_node_execution_id": "outer-ne-001",
                        "parent_workflow_run_id": "outer-run-001",
                        "parent_app_id": "outer-app-001",
                    },
                }
            )
        )

        (span,) = telemetry.exporter.spans
        attrs = span.attributes
        assert attrs["dify.parent.trace_id"] == "outer-trace"
        assert attrs["dify.parent.node.execution_id"] == "outer-ne-001"
        assert attrs["dify.parent.workflow.run_id"] == "outer-run-001"
        assert attrs["dify.parent.app.id"] == "outer-app-001"


# ---------------------------------------------------------------------------
# Node executions
# ---------------------------------------------------------------------------


class TestNodeExecutionTrace:
    def test_emits_span_companion_log_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_node_info())

        span_attributes: dict[str, AttributeValue | None] = {
            "dify.trace_id": "run-001",
            "dify.tenant_id": "tenant-abc",
            "dify.app_id": "app-001",
            "dify.workflow.id": "wf-001",
            "dify.workflow.run_id": "run-001",
            "dify.message.id": None,
            "dify.conversation.id": None,
            "dify.node.execution_id": "ne-001",
            "dify.node.id": "node-001",
            "dify.node.type": "llm",
            "dify.node.title": "LLM Node",
            "dify.node.status": "succeeded",
            "dify.node.error": None,
            "dify.node.elapsed_time": 2.5,
            "dify.node.index": 1,
            "dify.node.predecessor_node_id": None,
            "dify.node.iteration_id": None,
            "dify.node.loop_id": None,
            "dify.node.parallel_id": None,
            "dify.node.invoked_by": None,
            "gen_ai.usage.input_tokens": 50,
            "gen_ai.usage.output_tokens": 30,
            "gen_ai.usage.total_tokens": 80,
            "gen_ai.request.model": "gpt-4",
            "gen_ai.provider.name": "openai",
            "gen_ai.user.id": None,
        }
        assert telemetry.exporter.spans == [
            _Span(
                name="dify.node.execution",
                attributes=span_attributes,
                correlation_id="run-001",
                span_id_source="ne-001",
                start_time=_T0,
                end_time=_T1,
                trace_correlation_override=None,
                parent_span_id_source="run-001",
            )
        ]
        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **span_attributes,
            "dify.event.name": "dify.node.execution",
            "dify.event.signal": "span_detail",
            "dify.app.name": "MyApp",
            "dify.workspace.name": None,
            "dify.invoke_from": None,
            "dify.node.total_price": 0.0,
            "dify.node.currency": None,
            "gen_ai.tool.name": None,
            "dify.node.iteration_index": None,
            "dify.node.loop_index": None,
            "dify.plugin.name": None,
            "dify.credential.name": None,
            "dify.credential.id": None,
            "dify.dataset.ids": None,
            "dify.dataset.names": None,
            "dify.node.inputs": None,
            "dify.node.outputs": None,
            "dify.node.process_data": None,
        }
        node_labels = {**_APP, **_MODEL, "node_type": "llm"}
        token_labels = {**node_labels, "operation_type": "node_execution"}
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.TOKENS, 80, token_labels),
            (EnterpriseTelemetryCounter.INPUT_TOKENS, 50, token_labels),
            (EnterpriseTelemetryCounter.OUTPUT_TOKENS, 30, token_labels),
            (EnterpriseTelemetryCounter.REQUESTS, 1, {**node_labels, "type": "node", "status": "succeeded"}),
        ]
        assert telemetry.exporter.histograms == [(EnterpriseTelemetryHistogram.NODE_DURATION, 2.5, node_labels)]

    def test_no_token_counters_when_total_tokens_zero(self, telemetry: _Telemetry):
        telemetry.trace(make_node_info(total_tokens=0))

        assert telemetry.exporter.counter_names == [EnterpriseTelemetryCounter.REQUESTS]

    @pytest.mark.parametrize(("node_type", "plugin_labels"), [("tool", {"plugin_name": "my-plugin"}), ("llm", {})])
    def test_plugin_name_labels_the_duration_of_tool_nodes_only(
        self, telemetry: _Telemetry, node_type: str, plugin_labels: dict[str, str]
    ):
        metadata = {"app_id": "app-001", "tenant_id": "tenant-abc", "plugin_name": "my-plugin"}
        telemetry.trace(make_node_info(node_type=node_type, metadata=metadata))

        (histogram,) = telemetry.exporter.histograms
        assert histogram.labels == {**_APP, **_MODEL, "node_type": node_type, **plugin_labels}

    def test_draft_node_uses_its_own_span_name_and_correlation(self, telemetry: _Telemetry):
        """DraftNodeExecutionTrace is a subclass of WorkflowNodeTraceInfo, but it must not be traced as one."""
        log = telemetry.trace(make_draft_node_info())

        (span,) = telemetry.exporter.spans
        assert span._replace(attributes={}) == _Span(
            name="dify.node.execution.draft",
            attributes={},
            correlation_id="ne-draft-001",
            span_id_source="ne-draft-001",
            start_time=_T0,
            end_time=_T1,
            trace_correlation_override="run-draft-001",
            parent_span_id_source=None,
        )
        assert log.attributes["dify.event.name"] == "dify.node.execution.draft"
        labels = {**_APP, "node_type": "llm", "model_provider": "", "model_name": ""}
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.TOKENS, 50, {**labels, "operation_type": "node_execution"}),
            (EnterpriseTelemetryCounter.REQUESTS, 1, {**labels, "type": "draft_node", "status": "succeeded"}),
        ]


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


class TestMessageTrace:
    def test_emits_event_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_message_info())

        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **_COMMON_ATTRIBUTES,
            "dify.event.name": "dify.message.run",
            "dify.workflow.run_id": None,
            "dify.invoke_from": "api",
            "dify.conversation.id": None,
            "dify.conversation.mode": "chat",
            "gen_ai.provider.name": "openai",
            "gen_ai.request.model": "gpt-4",
            "gen_ai.usage.input_tokens": 40,
            "gen_ai.usage.output_tokens": 60,
            "gen_ai.usage.total_tokens": 100,
            "dify.message.status": "succeeded",
            "dify.message.error": None,
            "dify.message.from_source": "api",
            "dify.message.from_end_user_id": None,
            "dify.message.from_account_id": None,
            "dify.streaming": False,
            "dify.message.time_to_first_token": None,
            "dify.message.streaming_duration": None,
            "dify.message.duration": 5.0,
            "dify.message.inputs": "user input",
            "dify.message.outputs": "assistant output",
        }
        labels = {**_APP, **_MODEL}
        token_labels = {**labels, "operation_type": "message", "node_type": ""}
        assert telemetry.exporter.spans == []
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.TOKENS, 100, token_labels),
            (EnterpriseTelemetryCounter.INPUT_TOKENS, 40, token_labels),
            (EnterpriseTelemetryCounter.OUTPUT_TOKENS, 60, token_labels),
            (
                EnterpriseTelemetryCounter.REQUESTS,
                1,
                {**labels, "type": "message", "status": "succeeded", "invoke_from": "api"},
            ),
        ]
        assert telemetry.exporter.histograms == [(EnterpriseTelemetryHistogram.MESSAGE_DURATION, 5.0, labels)]

    def test_no_duration_when_timestamps_missing(self, telemetry: _Telemetry):
        log = telemetry.trace(make_message_info(start_time=None, end_time=None))

        assert "dify.message.duration" not in log.attributes
        assert telemetry.exporter.histograms == []

    def test_records_time_to_first_token_when_present(self, telemetry: _Telemetry):
        log = telemetry.trace(make_message_info(gen_ai_server_time_to_first_token=0.42))

        assert log.attributes["dify.message.time_to_first_token"] == 0.42
        labels = {**_APP, **_MODEL}
        assert telemetry.exporter.histograms == [
            (EnterpriseTelemetryHistogram.MESSAGE_DURATION, 5.0, labels),
            (EnterpriseTelemetryHistogram.MESSAGE_TTFT, 0.42, labels),
        ]


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


def test_tool_trace_emits_event_and_metrics(telemetry: _Telemetry):
    log = telemetry.trace(make_tool_info())

    assert log.tenant_id == "tenant-abc"
    assert log.attributes == {
        **_COMMON_ATTRIBUTES,
        "dify.event.name": "dify.tool.execution",
        "dify.workflow.run_id": None,
        "dify.tool.name": "web_search",
        "dify.tool.duration": 1.5,
        "dify.tool.status": "succeeded",
        "dify.tool.error": None,
        "dify.tool.inputs": '{"query": "test"}',
        "dify.tool.outputs": "search results",
        "dify.tool.parameters": '{"verbose": true}',
        "dify.tool.config": '{"max_results": 5}',
    }
    labels = {**_APP, "tool_name": "web_search"}
    assert telemetry.exporter.spans == []
    assert telemetry.exporter.counters == [(EnterpriseTelemetryCounter.REQUESTS, 1, {**labels, "type": "tool"})]
    assert telemetry.exporter.histograms == [(EnterpriseTelemetryHistogram.TOOL_DURATION, 1.5, labels)]


# ---------------------------------------------------------------------------
# Moderation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flagged", [False, True])
def test_moderation_trace_emits_event_and_metrics(telemetry: _Telemetry, flagged: bool):
    log = telemetry.trace(make_moderation_info(flagged=flagged))

    assert log.tenant_id == "tenant-abc"
    assert log.attributes["dify.moderation.flagged"] is flagged
    assert log.attributes == {
        **_COMMON_ATTRIBUTES,
        "dify.event.name": "dify.moderation.check",
        "dify.workflow.run_id": None,
        "dify.moderation.flagged": flagged,
        "dify.moderation.action": "pass",
        "dify.moderation.preset_response": "",
        "dify.moderation.type": "input",
        "dify.moderation.categories": "[]",
        "dify.moderation.query": "is this ok?",
    }
    assert telemetry.exporter.spans == []
    assert telemetry.exporter.counters == [(EnterpriseTelemetryCounter.REQUESTS, 1, {**_APP, "type": "moderation"})]
    assert telemetry.exporter.histograms == []


# ---------------------------------------------------------------------------
# Suggested questions
# ---------------------------------------------------------------------------


class TestSuggestedQuestionTrace:
    def test_emits_event_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_suggested_question_info())

        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **_COMMON_ATTRIBUTES,
            "dify.event.name": "dify.suggested_question.generation",
            "dify.workflow.run_id": None,
            "gen_ai.usage.total_tokens": 30,
            "dify.suggested_question.status": "succeeded",
            "dify.suggested_question.error": None,
            "dify.suggested_question.duration": 5.0,
            "gen_ai.provider.name": "openai",
            "gen_ai.request.model": "gpt-3.5-turbo",
            "dify.suggested_question.count": 2,
            "dify.suggested_question.questions": '["Question A?", "Question B?"]',
        }
        assert telemetry.exporter.spans == []
        assert telemetry.exporter.counters == [
            (
                EnterpriseTelemetryCounter.REQUESTS,
                1,
                {
                    **_APP,
                    "type": "suggested_question",
                    "model_provider": "openai",
                    "model_name": "gpt-3.5-turbo",
                },
            )
        ]
        assert telemetry.exporter.histograms == []

    def test_duration_is_none_when_timestamps_missing(self, telemetry: _Telemetry):
        log = telemetry.trace(make_suggested_question_info(start_time=None, end_time=None))

        assert log.attributes["dify.suggested_question.duration"] is None

    def test_status_falls_back_to_succeeded_when_no_error(self, telemetry: _Telemetry):
        log = telemetry.trace(make_suggested_question_info(status=None, error=None))

        assert log.attributes["dify.suggested_question.status"] == "succeeded"


# ---------------------------------------------------------------------------
# Dataset retrieval
# ---------------------------------------------------------------------------


class TestDatasetRetrievalTrace:
    def test_emits_event_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_dataset_retrieval_info())

        documents = '[{"dataset_id": "ds-001", "document_id": "doc-001", "segment_id": "seg-001", "score": 0.95}]'
        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **_COMMON_ATTRIBUTES,
            "dify.event.name": "dify.dataset.retrieval",
            "dify.workflow.run_id": None,
            "dify.retrieval.error": None,
            "dify.retrieval.status": "succeeded",
            "dify.dataset.id": '["ds-001"]',
            "dify.dataset.name": '["MyDataset"]',
            "dify.retrieval.document_count": 1,
            "dify.dataset.embedding_providers": '["openai"]',
            "dify.dataset.embedding_models": '["text-embedding-3-small"]',
            "dify.retrieval.query": "search query",
            "dify.dataset.documents": documents,
        }
        assert telemetry.exporter.spans == []
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.REQUESTS, 1, {**_APP, "type": "dataset_retrieval"}),
            (
                EnterpriseTelemetryCounter.DATASET_RETRIEVALS,
                1,
                {
                    **_APP,
                    "dataset_id": "ds-001",
                    "embedding_model_provider": "openai",
                    "embedding_model": "text-embedding-3-small",
                    "rerank_model_provider": "",
                    "rerank_model": "",
                },
            ),
        ]
        assert telemetry.exporter.histograms == []

    def test_no_dataset_counter_when_no_documents(self, telemetry: _Telemetry):
        log = telemetry.trace(make_dataset_retrieval_info(documents=[]))

        assert log.attributes["dify.retrieval.document_count"] == 0
        assert telemetry.exporter.counter_names == [EnterpriseTelemetryCounter.REQUESTS]

    def test_no_model_attributes_when_not_provided(self, telemetry: _Telemetry):
        log = telemetry.trace(make_dataset_retrieval_info(metadata={"app_id": "app-001", "tenant_id": "tenant-abc"}))

        assert "dify.dataset.embedding_providers" not in log.attributes
        assert "dify.dataset.embedding_models" not in log.attributes
        assert "dify.retrieval.rerank_provider" not in log.attributes
        assert "dify.retrieval.rerank_model" not in log.attributes

    def test_rerank_attributes_set_when_present(self, telemetry: _Telemetry):
        log = telemetry.trace(
            make_dataset_retrieval_info(
                metadata={
                    "app_id": "app-001",
                    "tenant_id": "tenant-abc",
                    "rerank_model_provider": "cohere",
                    "rerank_model_name": "rerank-english",
                }
            )
        )

        assert log.attributes["dify.retrieval.rerank_provider"] == "cohere"
        assert log.attributes["dify.retrieval.rerank_model"] == "rerank-english"


# ---------------------------------------------------------------------------
# Conversation names
# ---------------------------------------------------------------------------


class TestGenerateNameTrace:
    def test_emits_event_and_metrics(self, telemetry: _Telemetry):
        log = telemetry.trace(make_generate_name_info())

        assert log.tenant_id == "tenant-abc"
        assert log.attributes == {
            **_COMMON_ATTRIBUTES,
            "dify.event.name": "dify.generate_name.execution",
            "dify.conversation.id": "conv-001",
            "dify.generate_name.duration": 5.0,
            "dify.generate_name.status": "succeeded",
            "dify.generate_name.error": None,
            "dify.generate_name.inputs": "some content",
            "dify.generate_name.outputs": "My Conversation",
        }
        assert telemetry.exporter.spans == []
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.REQUESTS, 1, {**_APP, "type": "generate_name"})
        ]
        assert telemetry.exporter.histograms == []

    def test_no_duration_when_timestamps_missing(self, telemetry: _Telemetry):
        log = telemetry.trace(make_generate_name_info(start_time=None, end_time=None))

        assert log.attributes["dify.generate_name.duration"] is None


# ---------------------------------------------------------------------------
# Prompt generation
# ---------------------------------------------------------------------------


class TestPromptGenerationTrace:
    @pytest.mark.parametrize("operation_type", ["rule_generate", "code_generate"])
    def test_emits_event_and_metrics(self, telemetry: _Telemetry, operation_type: str):
        log = telemetry.trace(make_prompt_generation_info(operation_type=operation_type))

        assert log.tenant_id == "tenant-abc"
        assert log.user_id == "user-001"
        # Without a price there is neither a total_price nor a currency attribute.
        assert log.attributes == {
            "dify.event.name": "dify.prompt_generation.execution",
            "dify.event.signal": "metric_only",
            "dify.trace_id": None,
            "dify.tenant_id": "tenant-abc",
            "gen_ai.user.id": "user-001",
            "dify.app_id": "app-001",
            "dify.app.name": None,
            "dify.workspace.name": None,
            "dify.prompt_generation.operation_type": operation_type,
            "gen_ai.provider.name": "openai",
            "gen_ai.request.model": "gpt-4",
            "gen_ai.usage.input_tokens": 50,
            "gen_ai.usage.output_tokens": 100,
            "gen_ai.usage.total_tokens": 150,
            "dify.prompt_generation.duration": 3.2,
            "dify.prompt_generation.status": "succeeded",
            "dify.prompt_generation.error": None,
            "dify.prompt_generation.instruction": "Generate a helpful prompt",
            "dify.prompt_generation.output": None,
        }
        labels = {**_APP, **_MODEL, "operation_type": operation_type}
        token_labels = {**labels, "node_type": ""}
        assert telemetry.exporter.spans == []
        assert telemetry.exporter.counters == [
            (EnterpriseTelemetryCounter.TOKENS, 150, token_labels),
            (EnterpriseTelemetryCounter.INPUT_TOKENS, 50, token_labels),
            (EnterpriseTelemetryCounter.OUTPUT_TOKENS, 100, token_labels),
            (
                EnterpriseTelemetryCounter.REQUESTS,
                1,
                {**labels, "type": "prompt_generation", "status": "succeeded"},
            ),
        ]
        assert telemetry.exporter.histograms == [
            (EnterpriseTelemetryHistogram.PROMPT_GENERATION_DURATION, 3.2, {**labels, "status": "succeeded"})
        ]

    def test_duration_histogram_status_failed(self, telemetry: _Telemetry):
        telemetry.trace(make_prompt_generation_info(error="boom"))

        labels = {**_APP, **_MODEL, "operation_type": "rule_generate", "status": "failed"}
        assert telemetry.exporter.histograms == [(EnterpriseTelemetryHistogram.PROMPT_GENERATION_DURATION, 3.2, labels)]

    def test_total_price_attribute_set_when_present(self, telemetry: _Telemetry):
        log = telemetry.trace(make_prompt_generation_info(total_price=0.05, currency="USD"))

        assert log.attributes["dify.prompt_generation.total_price"] == 0.05
        assert log.attributes["dify.prompt_generation.currency"] == "USD"


# ---------------------------------------------------------------------------
# Errors and content gating
# ---------------------------------------------------------------------------

_ERROR_TEXT = "failed on: user text"


def _generate_name_info(error: str | None) -> GenerateNameTraceInfo:
    return make_generate_name_info(metadata={"app_id": "app-001", "tenant_id": "tenant-abc", "error": error})


@pytest.mark.parametrize(
    ("make_info", "name", "status", "error_labels"),
    [
        (
            lambda: make_workflow_info(error=_ERROR_TEXT, workflow_run_status="failed"),
            "workflow",
            "failed",
            [{**_APP, "type": "workflow"}],
        ),
        (
            lambda: make_node_info(error=_ERROR_TEXT, status="failed"),
            "node",
            "failed",
            [{**_APP, **_MODEL, "node_type": "llm", "type": "node"}],
        ),
        # The message status comes from the message itself.
        (lambda: make_message_info(error=_ERROR_TEXT), "message", "succeeded", [{**_APP, **_MODEL, "type": "message"}]),
        (
            lambda: make_tool_info(error=_ERROR_TEXT),
            "tool",
            "failed",
            [{**_APP, "tool_name": "web_search", "type": "tool"}],
        ),
        (lambda: make_suggested_question_info(error=_ERROR_TEXT), "suggested_question", "failed", []),
        (lambda: make_dataset_retrieval_info(error=_ERROR_TEXT), "retrieval", "failed", []),
        (lambda: _generate_name_info(_ERROR_TEXT), "generate_name", "failed", []),
        (
            lambda: make_prompt_generation_info(error=_ERROR_TEXT),
            "prompt_generation",
            "failed",
            [{**_APP, **_MODEL, "operation_type": "rule_generate", "type": "prompt_generation"}],
        ),
    ],
)
def test_error_sets_status_and_error_counter(
    telemetry: _Telemetry,
    make_info: Callable[[], BaseTraceInfo],
    name: str,
    status: str,
    error_labels: list[dict[str, str]],
):
    log = telemetry.trace(make_info())

    assert log.attributes[f"dify.{name}.status"] == status
    errors = [counter for counter in telemetry.exporter.counters if counter.name == EnterpriseTelemetryCounter.ERRORS]
    assert errors == [(EnterpriseTelemetryCounter.ERRORS, 1, labels) for labels in error_labels]


@pytest.mark.parametrize(
    ("make_info", "ref", "content_attributes"),
    [
        (
            make_workflow_info,
            "ref:workflow_run_id=run-001",
            ["dify.workflow.inputs", "dify.workflow.outputs", "dify.workflow.query"],
        ),
        (
            lambda: make_node_info(
                node_inputs={"prompt": "hello"}, node_outputs={"text": "world"}, process_data={"step": 1}
            ),
            "ref:node_execution_id=ne-001",
            ["dify.node.inputs", "dify.node.outputs", "dify.node.process_data"],
        ),
        (make_message_info, "ref:message_id=msg-001", ["dify.message.inputs", "dify.message.outputs"]),
        (
            make_tool_info,
            "ref:message_id=msg-001",
            ["dify.tool.inputs", "dify.tool.outputs", "dify.tool.parameters", "dify.tool.config"],
        ),
        (make_moderation_info, "ref:message_id=msg-001", ["dify.moderation.query"]),
        (make_suggested_question_info, "ref:message_id=msg-001", ["dify.suggested_question.questions"]),
        (
            make_dataset_retrieval_info,
            "ref:message_id=msg-001",
            ["dify.retrieval.query", "dify.dataset.documents"],
        ),
        (
            make_generate_name_info,
            "ref:conversation_id=conv-001",
            ["dify.generate_name.inputs", "dify.generate_name.outputs"],
        ),
        (
            lambda: make_prompt_generation_info(trace_id="t-1", outputs="generated prompt"),
            "ref:trace_id=t-1",
            ["dify.prompt_generation.instruction", "dify.prompt_generation.output"],
        ),
    ],
)
def test_content_is_replaced_by_a_reference_when_disabled(
    telemetry: _Telemetry, make_info: Callable[[], BaseTraceInfo], ref: str, content_attributes: list[str]
):
    telemetry.exporter.include_content = False

    attributes = telemetry.trace(make_info()).attributes

    assert {name: attributes[name] for name in content_attributes} == dict.fromkeys(content_attributes, ref)


@pytest.mark.parametrize(
    ("make_info", "name", "ref"),
    [
        (lambda error: make_workflow_info(error=error), "workflow", "ref:workflow_run_id=run-001"),
        (lambda error: make_node_info(error=error), "node", "ref:node_execution_id=ne-001"),
        (lambda error: make_draft_node_info(error=error), "node", "ref:node_execution_id=ne-draft-001"),
        (lambda error: make_message_info(error=error), "message", "ref:message_id=msg-001"),
        (lambda error: make_tool_info(error=error), "tool", "ref:message_id=msg-001"),
        (lambda error: make_suggested_question_info(error=error), "suggested_question", "ref:message_id=msg-001"),
        (lambda error: make_dataset_retrieval_info(error=error), "retrieval", "ref:message_id=msg-001"),
        (_generate_name_info, "generate_name", "ref:conversation_id=conv-001"),
        (
            lambda error: make_prompt_generation_info(error=error, trace_id="t-1"),
            "prompt_generation",
            "ref:trace_id=t-1",
        ),
    ],
)
@pytest.mark.parametrize(
    ("include_content", "error"), [(False, _ERROR_TEXT), (True, _ERROR_TEXT), (False, None), (True, None)]
)
def test_error_text_follows_include_content(
    make_info: Callable[[str | None], BaseTraceInfo],
    name: str,
    ref: str,
    include_content: bool,
    error: str | None,
    telemetry: _Telemetry,
) -> None:
    telemetry.exporter.include_content = include_content
    expected = ref if error and not include_content else error

    log = telemetry.trace(make_info(error))

    for attributes in (log.attributes, *(span.attributes for span in telemetry.exporter.spans)):
        assert attributes[f"dify.{name}.error"] == expected
        assert f"dify.{name}.status" in attributes


def _add_node_execution(session: Session) -> None:
    created_at = datetime(2024, 1, 10, 12, 0, 0, tzinfo=UTC)
    execution = WorkflowNodeExecutionModel(
        id="node-exec-db-1",
        tenant_id="tenant-abc",
        app_id="app-001",
        workflow_id="wf-001",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id="run-001",
        index=1,
        predecessor_node_id=None,
        node_execution_id="ne-db-1",
        node_id="node-1",
        node_type="start",
        title="Start",
        agent_workspace_binding_id=None,
        inputs='{"query": "hello"}',
        process_data='{"step": "prepared"}',
        outputs='{"answer": "world"}',
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        error=None,
        elapsed_time=1.0,
        execution_metadata='{"total_tokens": 0}',
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=created_at,
    )
    execution.created_at = created_at
    execution.offload_data = []
    session.add(execution)
    session.commit()


def test_workflow_node_executions_are_read_through_shared_session_factory(
    telemetry: _Telemetry, sqlite_session: Session
) -> None:
    _add_node_execution(sqlite_session)

    telemetry.handler._emit_node_executions_for_workflow(make_workflow_info())

    assert len(telemetry.exporter.spans) == 1
    span = telemetry.exporter.spans[0]
    assert span.name == "dify.node.execution"
    assert span.attributes["dify.node.id"] == "node-1"
    assert span.attributes["dify.workflow.run_id"] == "run-001"
