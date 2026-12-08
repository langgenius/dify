"""Content gating for node-specific OTel parsers.

With ``ENTERPRISE_ENABLED=True`` and ``ENTERPRISE_INCLUDE_CONTENT=False`` the LLM, tool and
retrieval parsers must not write prompts, completions, tool arguments/results or retrieval
queries/documents. Non-content attributes stay unchanged.
"""

from collections.abc import Callable, Iterator
from datetime import datetime

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util.types import Attributes

from configs import dify_config
from core.tools.entities.tool_entities import ToolProviderType
from dify_graph.entities.base_node_data import BaseNodeData
from dify_graph.enums import BuiltinNodeTypes
from dify_graph.graph_events import NodeRunSucceededEvent
from dify_graph.node_events import NodeRunResult
from dify_graph.nodes.base.node import Node
from dify_graph.nodes.tool.entities import ToolNodeData
from dify_graph.runtime import GraphRuntimeState, VariablePool
from extensions.otel.parser import LLMNodeOTelParser, NodeOTelParser, RetrievalNodeOTelParser, ToolNodeOTelParser
from tests.workflow_test_utils import build_test_graph_init_params

LLM_CONTENT_KEYS = {"gen_ai.prompt", "gen_ai.completion", "gen_ai.input.messages", "gen_ai.output.messages"}
TOOL_CONTENT_KEYS = {"gen_ai.tool.call.arguments", "gen_ai.tool.call.result"}
RETRIEVAL_CONTENT_KEYS = {"retrieval.query", "retrieval.document"}
CHAIN_CONTENT_KEYS = {"input.value", "output.value"}


class _StubNodeData(BaseNodeData):
    pass


class _StubNodeMixin:
    @classmethod
    def version(cls) -> str:
        # Below the production version, so the shared node registry never resolves to a stub.
        return "0"

    def _run(self) -> NodeRunResult:
        raise NotImplementedError


class _LLMNode(_StubNodeMixin, Node[_StubNodeData]):
    node_type = BuiltinNodeTypes.LLM


class _ToolNode(_StubNodeMixin, Node[ToolNodeData]):
    node_type = BuiltinNodeTypes.TOOL


class _RetrievalNode(_StubNodeMixin, Node[_StubNodeData]):
    node_type = BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL


def _build_node[NodeDataT: BaseNodeData](node_class: type[Node[NodeDataT]], data: NodeDataT) -> Node[NodeDataT]:
    node = node_class(
        "node",
        {"id": "node", "data": data},
        graph_init_params=build_test_graph_init_params(),
        graph_runtime_state=GraphRuntimeState(variable_pool=VariablePool(), start_at=0.0),
    )
    node.ensure_execution_id()
    return node


def _set_gate(monkeypatch: pytest.MonkeyPatch, *, enterprise: bool, include_content: bool) -> None:
    monkeypatch.setattr(dify_config, "ENTERPRISE_ENABLED", enterprise)
    monkeypatch.setattr(dify_config, "ENTERPRISE_INCLUDE_CONTENT", include_content)


type ParserCase = tuple[
    NodeOTelParser, Node[_StubNodeData] | Node[ToolNodeData], NodeRunResult, set[str], dict[str, str | int]
]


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
    node: Node[_StubNodeData] | Node[ToolNodeData],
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
    parser.parse(node=node, span=span, error=None, result_event=event)
    span.end()
    (finished,) = exporter.get_finished_spans()
    return finished.attributes


def _llm_case() -> ParserCase:
    node = _build_node(_LLMNode, _StubNodeData(type=BuiltinNodeTypes.LLM, title="LLM"))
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
    node = _build_node(_ToolNode, tool_data)
    result = NodeRunResult(inputs={"arg": "secret arg"}, outputs={"text": "secret result"}, metadata={})
    kept: dict[str, str | int] = {"gen_ai.tool.name": "Tool", "gen_ai.tool.type": ToolProviderType.BUILT_IN.value}
    return ToolNodeOTelParser(), node, result, TOOL_CONTENT_KEYS, kept


def _retrieval_case() -> ParserCase:
    node = _build_node(_RetrievalNode, _StubNodeData(type=BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL, title="Retrieval"))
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_gate(monkeypatch, enterprise=True, include_content=False)
    parser, node, result, content_keys, kept = case()

    attrs = _parse(tracer_provider, parser, node, result)

    assert attrs is not None
    assert not (content_keys | CHAIN_CONTENT_KEYS) & set(attrs)
    for key, value in kept.items():
        assert attrs[key] == value


@pytest.mark.parametrize(
    ("enterprise", "include_content"),
    [
        (True, True),
        (False, False),
    ],
)
@pytest.mark.parametrize("case", CASES, ids=["llm", "tool", "retrieval"])
def test_content_attributes_written_when_allowed(
    case: Callable[[], ParserCase],
    enterprise: bool,
    include_content: bool,
    tracer_provider: tuple[TracerProvider, InMemorySpanExporter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_gate(monkeypatch, enterprise=enterprise, include_content=include_content)
    parser, node, result, content_keys, kept = case()

    attrs = _parse(tracer_provider, parser, node, result)

    assert attrs is not None
    assert content_keys <= set(attrs)
    for key, value in kept.items():
        assert attrs[key] == value


def test_llm_without_prompts_or_text_writes_only_empty_messages(
    tracer_provider: tuple[TracerProvider, InMemorySpanExporter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_gate(monkeypatch, enterprise=True, include_content=True)
    parser, node, _, content_keys, _ = _llm_case()

    attrs = _parse(tracer_provider, parser, node, NodeRunResult())

    assert attrs is not None
    assert {key: attrs[key] for key in content_keys & set(attrs)} == {
        "gen_ai.input.messages": "[]",
        "gen_ai.output.messages": "[]",
    }
