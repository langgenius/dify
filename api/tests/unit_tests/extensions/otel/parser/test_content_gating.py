"""Content gating for node-specific OTel parsers.

With ``DEPLOYMENT_EDITION=ENTERPRISE`` and ``ENTERPRISE_INCLUDE_CONTENT=False`` the LLM, tool and
retrieval parsers must not write prompts, completions, tool arguments/results or retrieval
queries/documents. Non-content attributes stay unchanged.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import cast

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util.types import Attributes

from core.tools.entities.tool_entities import ToolProviderType
from enums import DeploymentEdition
from extensions.otel.parser import LLMNodeOTelParser, NodeOTelParser, RetrievalNodeOTelParser, ToolNodeOTelParser
from graphon.engine_events import NodeRunSucceededEvent
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, NodeType
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.tool.entities import ToolNodeData

LLM_CONTENT_KEYS = {"gen_ai.prompt", "gen_ai.completion", "gen_ai.input.messages", "gen_ai.output.messages"}
TOOL_CONTENT_KEYS = {"gen_ai.tool.call.arguments", "gen_ai.tool.call.result"}
RETRIEVAL_CONTENT_KEYS = {"retrieval.query", "retrieval.document"}
CHAIN_CONTENT_KEYS = {"input.value", "output.value"}


@dataclass
class _ParserNode:
    """Only the node fields the OTel parsers read."""

    id: str
    title: str
    execution_id: str
    node_type: NodeType
    _node_data: ToolNodeData | None = None


type ParserCase = tuple[NodeOTelParser, _ParserNode, NodeRunResult, set[str], dict[str, str | int]]


@pytest.fixture
def tracer_provider() -> Iterator[tuple[TracerProvider, InMemorySpanExporter]]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield provider, exporter
    provider.shutdown()


def _parse(
    tracer_provider: tuple[TracerProvider, InMemorySpanExporter],
    parser: NodeOTelParser,
    node: _ParserNode,
    result: NodeRunResult,
) -> Attributes:
    provider, exporter = tracer_provider
    span = provider.get_tracer(__name__).start_span(node.title)
    event = NodeRunSucceededEvent(
        id=node.execution_id,
        node_id=node.id,
        node_type=node.node_type,
        start_at=datetime.now(),
        node_run_result=result,
    )
    parser.parse(node=cast(Node[BaseNodeData], node), span=span, error=None, result_event=event)
    span.end()
    (finished,) = exporter.get_finished_spans()
    return finished.attributes


def _llm_case() -> ParserCase:
    node = _ParserNode(id="llm", title="LLM", execution_id="llm-exec", node_type=BuiltinNodeTypes.LLM)
    result = NodeRunResult(
        inputs={"query": "secret question"},
        outputs={"text": "secret answer", "finish_reason": "stop"},
        process_data={
            "model_name": "gpt-4",
            "model_provider": "openai",
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
            "prompts": [{"role": "user", "text": "secret prompt"}],
        },
        metadata={},
    )
    kept: dict[str, str | int] = {
        "gen_ai.request.model": "gpt-4",
        "gen_ai.provider.name": "openai",
        "gen_ai.usage.input_tokens": 10,
        "gen_ai.usage.output_tokens": 20,
        "gen_ai.usage.total_tokens": 30,
        "gen_ai.response.finish_reason": "stop",
    }
    return LLMNodeOTelParser(), node, result, LLM_CONTENT_KEYS, kept


def _tool_case() -> ParserCase:
    tool_data = ToolNodeData(
        title="Tool",
        desc=None,
        provider_id="provider-id",
        provider_type=ToolProviderType.BUILT_IN,
        provider_name="provider",
        tool_name="tool",
        tool_label="Tool",
        tool_configurations={},
        tool_parameters={},
    )
    node = _ParserNode(
        id="tool", title="Tool", execution_id="tool-exec", node_type=BuiltinNodeTypes.TOOL, _node_data=tool_data
    )
    result = NodeRunResult(inputs={"arg": "secret arg"}, outputs={"text": "secret result"}, metadata={})
    kept: dict[str, str | int] = {"gen_ai.tool.name": "Tool", "gen_ai.tool.type": ToolProviderType.BUILT_IN.value}
    return ToolNodeOTelParser(), node, result, TOOL_CONTENT_KEYS, kept


def _retrieval_case() -> ParserCase:
    node = _ParserNode(
        id="retrieval", title="Retrieval", execution_id="retrieval-exec", node_type=BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL
    )
    result = NodeRunResult(
        inputs={"query": "secret query"},
        outputs={"result": [{"content": "secret chunk", "metadata": {"score": 0.9, "document_id": "doc-1"}}]},
        metadata={},
    )
    kept: dict[str, str | int] = {"gen_ai.span.kind": "RETRIEVER"}
    return RetrievalNodeOTelParser(), node, result, RETRIEVAL_CONTENT_KEYS, kept


CASES: list[Callable[[], ParserCase]] = [
    _llm_case,
    _tool_case,
    _retrieval_case,
]


@pytest.mark.parametrize("case", CASES, ids=["llm", "tool", "retrieval"])
def test_enterprise_content_disabled_drops_content_attributes(
    case: Callable[[], ParserCase],
    tracer_provider: tuple[TracerProvider, InMemorySpanExporter],
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENTERPRISE_INCLUDE_CONTENT=False)
    parser, node, result, content_keys, kept = case()

    attrs = _parse(tracer_provider, parser, node, result)

    assert attrs is not None
    assert not (content_keys | CHAIN_CONTENT_KEYS) & set(attrs)
    for key, value in kept.items():
        assert attrs[key] == value


@pytest.mark.parametrize(
    ("edition", "include_content"),
    [
        (DeploymentEdition.ENTERPRISE, True),
        (DeploymentEdition.COMMUNITY, False),
        (DeploymentEdition.CLOUD, False),
    ],
)
@pytest.mark.parametrize("case", CASES, ids=["llm", "tool", "retrieval"])
def test_content_attributes_written_when_allowed(
    case: Callable[[], ParserCase],
    edition: DeploymentEdition,
    include_content: bool,
    tracer_provider: tuple[TracerProvider, InMemorySpanExporter],
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition, ENTERPRISE_INCLUDE_CONTENT=include_content)
    parser, node, result, content_keys, kept = case()

    attrs = _parse(tracer_provider, parser, node, result)

    assert attrs is not None
    assert content_keys <= set(attrs)
    for key, value in kept.items():
        assert attrs[key] == value
