"""
Base parser interface and utilities for OpenTelemetry node parsers.

Content gating: ``should_include_content()`` controls whether content-bearing
span attributes (inputs, outputs, prompts, completions, documents) are written.
Gate is only active in the Enterprise edition when
``ENTERPRISE_INCLUDE_CONTENT=False``; CE behaviour is unchanged.
"""

import json
from collections.abc import Mapping
from typing import Any, Protocol

from opentelemetry.trace import Span
from opentelemetry.trace.status import Status, StatusCode

from configs import dify_config
from enums import DeploymentEdition
from extensions.otel.semconv.gen_ai import ChainAttributes, GenAIAttributes
from graphon.engine_events import NodeEvent
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.base.node import Node
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter


def should_include_content() -> bool:
    """Return True if content should be written to spans.

    Community and Cloud editions: always True — no behaviour change.
    """
    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
        return True
    return dify_config.ENTERPRISE_INCLUDE_CONTENT


def safe_json_dumps(obj: Any, ensure_ascii: bool = False) -> str:
    """
    Safely serialize objects to JSON using Graphon's runtime encoder.

    Delegates Segment (including sensitive SecretSegment / SegmentGroup masking),
    File, Decimal, and BaseModel conversion to ``WorkflowRuntimeTypeConverter``,
    falling back to ``str()`` for unknown types.

    Args:
        obj: Object to serialize
        ensure_ascii: Whether to ensure ASCII encoding

    Returns:
        JSON string representation of the object
    """
    converter = WorkflowRuntimeTypeConverter()

    def _default(value: Any) -> Any:
        if isinstance(value, Mapping):
            return converter.value_to_json_encodable_recursive(dict(value))
        return str(value)

    try:
        target = dict(obj) if isinstance(obj, Mapping) and not isinstance(obj, dict) else obj
        converted = converter.value_to_json_encodable_recursive(target)
        return json.dumps(converted, ensure_ascii=ensure_ascii, default=_default)
    except (TypeError, ValueError) as e:
        # If conversion still fails, return error message as string
        return json.dumps(
            {"error": f"Failed to serialize: {type(obj).__name__}", "message": str(e)}, ensure_ascii=ensure_ascii
        )


class NodeOTelParser(Protocol):
    """Parser interface for node-specific OpenTelemetry enrichment."""

    def parse(
        self, *, node: Node, span: "Span", error: Exception | None, result_event: NodeEvent | None = None
    ) -> None: ...


class DefaultNodeOTelParser:
    """Fallback parser used when no node-specific parser is registered."""

    def parse(
        self, *, node: Node, span: "Span", error: Exception | None, result_event: NodeEvent | None = None
    ) -> None:
        span.set_attribute("node.id", node.id)
        if node.execution_id:
            span.set_attribute("node.execution_id", node.execution_id)
        span.set_attribute("node.type", node.node_type)

        span.set_attribute(GenAIAttributes.FRAMEWORK, "dify")

        match node.node_type:
            case BuiltinNodeTypes.LLM:
                span.set_attribute(GenAIAttributes.SPAN_KIND, "LLM")
            case BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
                span.set_attribute(GenAIAttributes.SPAN_KIND, "RETRIEVER")
            case BuiltinNodeTypes.TOOL:
                span.set_attribute(GenAIAttributes.SPAN_KIND, "TOOL")
            case _:
                span.set_attribute(GenAIAttributes.SPAN_KIND, "TASK")

        # Extract inputs and outputs from result_event
        if result_event and result_event.node_run_result:
            node_run_result = result_event.node_run_result
            if should_include_content():
                if node_run_result.inputs:
                    span.set_attribute(ChainAttributes.INPUT_VALUE, safe_json_dumps(node_run_result.inputs))
                if node_run_result.outputs:
                    span.set_attribute(ChainAttributes.OUTPUT_VALUE, safe_json_dumps(node_run_result.outputs))

        if error:
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
        else:
            span.set_status(Status(StatusCode.OK))
