"""
Tests for ObservabilityLayer.

Test coverage:
- Initialization and enable/disable logic
- Node span lifecycle (start, end, error handling)
- Parser integration (default, tool, LLM, and retrieval parsers)
- Result event parameter extraction (inputs/outputs)
- Graph lifecycle management
- Disabled mode behavior
"""

from unittest.mock import patch

import pytest
from opentelemetry.trace import StatusCode

from core.app.workflow.layers.observability import ObservabilityLayer
from dify_graph.enums import BuiltinNodeTypes


class TestObservabilityLayerInitialization:
    """Test ObservabilityLayer initialization logic."""

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_initialization_when_otel_enabled(self, tracer_provider_with_memory_exporter):
        """Test that layer initializes correctly when OTel is enabled."""
        layer = ObservabilityLayer()
        assert not layer._is_disabled
        assert layer._tracer is not None
        assert BuiltinNodeTypes.TOOL in layer._parsers
        assert layer._default_parser is not None

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", False)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_true")
    def test_initialization_when_instrument_flag_enabled(self, tracer_provider_with_memory_exporter):
        """Test that layer enables when instrument flag is enabled."""
        layer = ObservabilityLayer()
        assert not layer._is_disabled
        assert layer._tracer is not None
        assert BuiltinNodeTypes.TOOL in layer._parsers
        assert layer._default_parser is not None


class TestObservabilityLayerNodeSpanLifecycle:
    """Test node span creation and lifecycle management."""

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_node_span_created_and_ended(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_llm_node
    ):
        """Test that span is created on node start and ended on node end."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_llm_node)
        layer.on_node_run_end(mock_llm_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == mock_llm_node.title
        assert spans[0].status.status_code == StatusCode.OK

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_node_error_recorded_in_span(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_llm_node
    ):
        """Test that node execution errors are recorded in span."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        error = ValueError("Test error")
        layer.on_node_run_start(mock_llm_node)
        layer.on_node_run_end(mock_llm_node, error)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].status.status_code == StatusCode.ERROR
        assert len(spans[0].events) > 0
        assert any("exception" in event.name.lower() for event in spans[0].events)

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_node_end_without_start_handled_gracefully(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_llm_node
    ):
        """Test that ending a node without start doesn't crash."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_end(mock_llm_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 0


class TestObservabilityLayerParserIntegration:
    """Test parser integration for different node types."""

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_default_parser_used_for_regular_node(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_start_node
    ):
        """Test that default parser is used for non-tool nodes."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_start_node)
        layer.on_node_run_end(mock_start_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert attrs["node.id"] == mock_start_node.id
        assert attrs["node.execution_id"] == mock_start_node.execution_id
        assert attrs["node.type"] == mock_start_node.node_type

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_tool_parser_used_for_tool_node(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_tool_node
    ):
        """Test that tool parser is used for tool nodes."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_tool_node)
        layer.on_node_run_end(mock_tool_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert attrs["node.id"] == mock_tool_node.id
        assert attrs["gen_ai.tool.name"] == mock_tool_node.title
        assert attrs["gen_ai.tool.type"] == mock_tool_node._node_data.provider_type.value

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_llm_parser_used_for_llm_node(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_llm_node, mock_result_event
    ):
        """Test that LLM parser is used for LLM nodes and extracts LLM-specific attributes."""
        from dify_graph.node_events.base import NodeRunResult

        mock_result_event.node_run_result = NodeRunResult(
            inputs={},
            outputs={"text": "test completion", "finish_reason": "stop"},
            process_data={
                "model_name": "gpt-4",
                "model_provider": "openai",
                "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                "prompts": [{"role": "user", "text": "test prompt"}],
            },
            metadata={},
        )

        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_llm_node)
        layer.on_node_run_end(mock_llm_node, None, mock_result_event)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert attrs["node.id"] == mock_llm_node.id
        assert attrs["gen_ai.request.model"] == "gpt-4"
        assert attrs["gen_ai.provider.name"] == "openai"
        assert attrs["gen_ai.usage.input_tokens"] == 10
        assert attrs["gen_ai.usage.output_tokens"] == 20
        assert attrs["gen_ai.usage.total_tokens"] == 30
        assert attrs["gen_ai.completion"] == "test completion"
        assert attrs["gen_ai.response.finish_reason"] == "stop"

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_retrieval_parser_used_for_retrieval_node(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_retrieval_node, mock_result_event
    ):
        """Test that retrieval parser is used for retrieval nodes and extracts retrieval-specific attributes."""
        from dify_graph.node_events.base import NodeRunResult

        mock_result_event.node_run_result = NodeRunResult(
            inputs={"query": "test query"},
            outputs={"result": [{"content": "test content", "metadata": {"score": 0.9, "document_id": "doc1"}}]},
            process_data={},
            metadata={},
        )

        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_retrieval_node)
        layer.on_node_run_end(mock_retrieval_node, None, mock_result_event)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert attrs["node.id"] == mock_retrieval_node.id
        assert attrs["retrieval.query"] == "test query"
        assert "retrieval.document" in attrs

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_result_event_extracts_inputs_and_outputs(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_start_node, mock_result_event
    ):
        """Test that result_event parameter allows parsers to extract inputs and outputs."""
        from dify_graph.node_events.base import NodeRunResult

        mock_result_event.node_run_result = NodeRunResult(
            inputs={"input_key": "input_value"},
            outputs={"output_key": "output_value"},
            process_data={},
            metadata={},
        )

        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_start_node)
        layer.on_node_run_end(mock_start_node, None, mock_result_event)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert "input.value" in attrs
        assert "output.value" in attrs


class TestObservabilityLayerGraphLifecycle:
    """Test graph lifecycle management."""

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_on_graph_start_clears_contexts(self, tracer_provider_with_memory_exporter, mock_llm_node):
        """Test that on_graph_start clears node contexts."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_llm_node)
        assert len(layer._node_contexts) == 1

        layer.on_graph_start()
        assert len(layer._node_contexts) == 0

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_on_graph_end_with_no_unfinished_spans(
        self, tracer_provider_with_memory_exporter, memory_span_exporter, mock_llm_node
    ):
        """Test that on_graph_end handles normal completion."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_llm_node)
        layer.on_node_run_end(mock_llm_node, None)
        layer.on_graph_end(None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_on_graph_end_with_unfinished_spans_logs_warning(
        self, tracer_provider_with_memory_exporter, mock_llm_node, caplog
    ):
        """Test that on_graph_end logs warning for unfinished spans."""
        layer = ObservabilityLayer()
        layer.on_graph_start()

        layer.on_node_run_start(mock_llm_node)
        assert len(layer._node_contexts) == 1

        layer.on_graph_end(None)

        assert len(layer._node_contexts) == 0
        assert "node spans were not properly ended" in caplog.text


class TestObservabilityLayerDisabledMode:
    """Test behavior when layer is disabled."""

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", False)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_disabled_mode_skips_node_start(self, memory_span_exporter, mock_start_node):
        """Test that disabled layer doesn't create spans on node start."""
        layer = ObservabilityLayer()
        assert layer._is_disabled

        layer.on_graph_start()
        layer.on_node_run_start(mock_start_node)
        layer.on_node_run_end(mock_start_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 0

    @patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", False)
    @pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false")
    def test_disabled_mode_skips_node_end(self, memory_span_exporter, mock_llm_node):
        """Test that disabled layer doesn't process node end."""
        layer = ObservabilityLayer()
        assert layer._is_disabled

        layer.on_node_run_end(mock_llm_node, None)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 0


def test_safe_json_dumps_masks_sensitive_segments_and_mapping_proxies() -> None:
    import json
    from types import MappingProxyType

    from dify_graph.variables import SecretVariable, SegmentGroup, StringSegment
    from extensions.otel.parser.base import safe_json_dumps

    raw_secret = "synthetic-test-value"
    secret_variable = SecretVariable(name="api_key", value=raw_secret)
    secret_group = SegmentGroup(value=[StringSegment(value="Bearer "), secret_variable])
    plain_group = SegmentGroup(value=[StringSegment(value="a"), StringSegment(value="b")])

    class _FallbackObj:
        def __str__(self) -> str:
            return "fallback-repr"

    payload = MappingProxyType(
        {
            "variable": secret_variable,
            "group": secret_group,
            "nested": MappingProxyType({"token": secret_variable, "parts": plain_group}),
            "plain": StringSegment(value="hello"),
            "fallback": _FallbackObj(),
        }
    )

    serialized = safe_json_dumps(payload)

    assert raw_secret not in serialized
    assert json.loads(serialized) == {
        "variable": secret_variable.log,
        "group": f"Bearer {secret_variable.log}",
        "nested": {"token": secret_variable.log, "parts": ["a", "b"]},
        "plain": "hello",
        "fallback": "fallback-repr",
    }


@patch("core.app.workflow.layers.observability.dify_config.ENABLE_OTEL", True)
@pytest.mark.usefixtures("mock_is_instrument_flag_enabled_false", "tracer_provider_with_memory_exporter")
def test_otel_parsers_mask_sensitive_segments(
    memory_span_exporter,
    mock_start_node,
    mock_retrieval_node,
    mock_result_event,
) -> None:
    import json

    from dify_graph.node_events.base import NodeRunResult
    from dify_graph.variables import SecretVariable, SegmentGroup, StringSegment

    raw_secret = "synthetic-test-value"
    secret = SecretVariable(name="token", value=raw_secret)
    group = SegmentGroup(value=[StringSegment(value="Bearer "), secret])

    layer = ObservabilityLayer()
    layer.on_graph_start()

    mock_result_event.node_run_result = NodeRunResult(
        inputs={"auth": group},
        outputs={"token": secret},
        process_data={},
        metadata={},
    )
    layer.on_node_run_start(mock_start_node)
    layer.on_node_run_end(mock_start_node, None, mock_result_event)

    mock_result_event.node_run_result = NodeRunResult(
        inputs={"query": secret},
        outputs={},
        process_data={},
        metadata={},
    )
    layer.on_node_run_start(mock_retrieval_node)
    layer.on_node_run_end(mock_retrieval_node, None, mock_result_event)

    start_span, retrieval_span = memory_span_exporter.get_finished_spans()
    assert json.loads(str(start_span.attributes["input.value"])) == {"auth": f"Bearer {secret.log}"}
    assert json.loads(str(start_span.attributes["output.value"])) == {"token": secret.log}
    assert retrieval_span.attributes["retrieval.query"] == secret.log
    assert json.loads(str(retrieval_span.attributes["input.value"])) == {"query": secret.log}
    for span in (start_span, retrieval_span):
        for attr_value in span.attributes.values():
            assert raw_secret not in str(attr_value)
