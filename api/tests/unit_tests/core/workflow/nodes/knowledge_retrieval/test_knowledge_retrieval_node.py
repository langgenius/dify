import time
from collections.abc import Mapping
from decimal import Decimal
from typing import override

import pytest

from core.app.entities.app_invoke_entities import UserFrom
from core.workflow.nodes.knowledge_retrieval.entities import (
    KnowledgeRetrievalNodeData,
    MultipleRetrievalConfig,
    SingleRetrievalConfig,
)
from core.workflow.nodes.knowledge_retrieval.knowledge_retrieval_node import (
    KnowledgeRetrievalNode,
    _normalize_metadata_filter_scalar,
    _normalize_metadata_filter_sequence_item,
)
from graphon.enums import WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.nodes.llm.entities import ModelConfig
from graphon.runtime import InitParams, RuntimeState, VariablePool
from graphon.variables import ArrayObjectSegment, SecretSegment, SecretVariable, StringSegment
from services.errors.knowledge_retrieval import RateLimitExceededError
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResult,
    RetrievalMode,
    Source,
    SourceMetadata,
)
from services.knowledge.entities.retrieval_settings import (
    KeywordSetting,
    RerankingModelConfig,
    VectorSetting,
    WeightedScoreConfig,
)
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import (
    EmptyKnowledgeRetriever,
    RecordingKnowledgeRetriever,
)
from tests.workflow_test_utils import build_test_graph_init_params


class _SingleAnswerRetriever(EmptyKnowledgeRetriever):
    """Answer one known request, once. Any other or repeated request fails, and the node reports that failure."""

    def __init__(self) -> None:
        self._answer: tuple[KnowledgeRetrievalRequest, KnowledgeRetrievalResult] | None = None

    def set_answer(self, request: KnowledgeRetrievalRequest, result: KnowledgeRetrievalResult) -> None:
        self._answer = (request, result)

    @override
    def retrieve(
        self,
        request: KnowledgeRetrievalRequest,
        *,
        request_metadata: Mapping[str, object] | None,
    ) -> KnowledgeRetrievalResult:
        if self._answer is None:
            raise LookupError("the request was already answered")
        known_request, result = self._answer
        if request != known_request or request_metadata != {"app_id": known_request.app_id, "app_type": "unknown"}:
            raise LookupError(f"no answer for {request!r} with {request_metadata!r}")
        self._answer = None
        return result


def _make_node(
    data: KnowledgeRetrievalNodeData,
    pool: VariablePool,
    retriever: KnowledgeRetriever,
    init_params: InitParams | None = None,
) -> KnowledgeRetrievalNode:
    """Build a node from data that went through the same dump and validation as a stored graph."""
    return KnowledgeRetrievalNode(
        node_id="retrieval",
        data=KnowledgeRetrievalNodeData.model_validate(data.model_dump()),
        init_params=init_params or build_test_graph_init_params(),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=pool, start_at=time.perf_counter()),
        retrieval=retriever,
    )


def _single_data(*, dataset_ids: list[str], model: ModelConfig) -> KnowledgeRetrievalNodeData:
    return KnowledgeRetrievalNodeData(
        title="Knowledge Retrieval",
        type="knowledge-retrieval",
        dataset_ids=dataset_ids,
        query_variable_selector=["start", "query"],
        retrieval_mode="single",
        single_retrieval_config=SingleRetrievalConfig(model=model),
    )


def _multiple_data(
    *,
    query_selector: list[str] | None = None,
    attachment_selector: list[str] | None = None,
    dataset_ids: list[str] | None = None,
    config: MultipleRetrievalConfig | None = None,
) -> KnowledgeRetrievalNodeData:
    return KnowledgeRetrievalNodeData(
        title="Knowledge Retrieval",
        type="knowledge-retrieval",
        dataset_ids=dataset_ids or ["dataset-1"],
        query_variable_selector=query_selector,
        query_attachment_selector=attachment_selector,
        retrieval_mode="multiple",
        multiple_retrieval_config=config
        or MultipleRetrievalConfig(
            top_k=5,
            score_threshold=0.7,
            reranking_mode="reranking_model",
            reranking_enable=True,
            reranking_model=RerankingModelConfig(provider="cohere", model="rerank-v2"),
        ),
    )


def _source(name: str) -> Source:
    return Source(
        metadata=SourceMetadata(
            dataset_id=f"{name}-dataset",
            dataset_name="Knowledge",
            document_id=f"{name}-document",
            document_name=name,
            data_source_type="upload_file",
        ),
        title=name,
        content=f"{name} is a programming language",
    )


@pytest.mark.parametrize(
    "secret",
    [
        SecretVariable(name="query", value="sk-secret-value-123"),
        SecretSegment(value="sk-secret-value-123"),
    ],
)
def test_query_rejects_secret_segment(secret: SecretSegment) -> None:
    pool = VariablePool()
    pool.add(["env", "query"], secret)
    retriever = RecordingKnowledgeRetriever()
    data = _multiple_data(
        query_selector=["env", "query"], config=MultipleRetrievalConfig(top_k=5, reranking_enable=False)
    )

    result = _make_node(data, pool, retriever)._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "Query variable is not string type."
    assert result.inputs == {}
    assert retriever.requests == []
    assert "sk-secret-value-123" not in result.error


def test_metadata_filter_normalizers_preserve_numeric_scalars_and_stringify_other_values() -> None:
    assert _normalize_metadata_filter_scalar(3) == 3
    assert _normalize_metadata_filter_scalar(True) == "True"
    assert _normalize_metadata_filter_sequence_item(4) == "4"


def test_run_with_no_query_or_attachment() -> None:
    retriever = RecordingKnowledgeRetriever()

    result = _make_node(_multiple_data(), VariablePool(), retriever)._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.inputs == {}
    assert result.outputs == {}
    assert retriever.requests == []


@pytest.mark.parametrize(
    ("data", "user_from", "expected_request"),
    [
        pytest.param(
            _single_data(
                dataset_ids=["dataset-1"],
                model=ModelConfig(provider="openai", name="gpt-4", mode="chat", completion_params={"temperature": 0.7}),
            ),
            UserFrom.ACCOUNT,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-1",
                user_id="user-1",
                app_id="app-1",
                user_from="account",
                dataset_ids=["dataset-1"],
                retrieval_mode=RetrievalMode.SINGLE,
                model_provider="openai",
                model_name="gpt-4",
                model_mode="chat",
                completion_params={"temperature": 0.7},
            ),
            id="single-chat",
        ),
        pytest.param(
            _single_data(
                dataset_ids=["dataset-2", "dataset-3"],
                model=ModelConfig(
                    provider="tongyi", name="qwen", mode="completion", completion_params={"max_tokens": 64}
                ),
            ),
            UserFrom.END_USER,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-2",
                user_id="user-2",
                app_id="app-2",
                user_from="end-user",
                dataset_ids=["dataset-2", "dataset-3"],
                retrieval_mode=RetrievalMode.SINGLE,
                model_provider="tongyi",
                model_name="qwen",
                model_mode="completion",
                completion_params={"max_tokens": 64},
            ),
            id="single-completion",
        ),
        pytest.param(
            _multiple_data(
                query_selector=["start", "query"],
                dataset_ids=["dataset-4"],
                config=MultipleRetrievalConfig(
                    top_k=5,
                    score_threshold=0.7,
                    reranking_mode="reranking_model",
                    reranking_enable=True,
                    reranking_model=RerankingModelConfig(provider="cohere", model="rerank-v2"),
                ),
            ),
            UserFrom.ACCOUNT,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-3",
                user_id="user-3",
                app_id="app-3",
                user_from="account",
                dataset_ids=["dataset-4"],
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=5,
                score_threshold=0.7,
                reranking_mode="reranking_model",
                reranking_enable=True,
                reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-v2"},
            ),
            id="multiple-with-reranking",
        ),
        pytest.param(
            _multiple_data(
                query_selector=["start", "query"],
                dataset_ids=["dataset-5", "dataset-6"],
                config=MultipleRetrievalConfig(
                    top_k=4,
                    score_threshold=0.2,
                    reranking_mode="reranking_model",
                    reranking_enable=True,
                    reranking_model=RerankingModelConfig(provider="jina", model="rerank-v3"),
                ),
            ),
            UserFrom.END_USER,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-4",
                user_id="user-4",
                app_id="app-4",
                user_from="end-user",
                dataset_ids=["dataset-5", "dataset-6"],
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=4,
                score_threshold=0.2,
                reranking_mode="reranking_model",
                reranking_enable=True,
                reranking_model={"reranking_provider_name": "jina", "reranking_model_name": "rerank-v3"},
            ),
            id="multiple-with-other-reranking-model",
        ),
        pytest.param(
            _multiple_data(
                query_selector=["start", "query"],
                dataset_ids=["dataset-7"],
                config=MultipleRetrievalConfig(
                    top_k=3, score_threshold=0.7, reranking_mode="reranking_model", reranking_enable=False
                ),
            ),
            UserFrom.ACCOUNT,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-5",
                user_id="user-5",
                app_id="app-5",
                user_from="account",
                dataset_ids=["dataset-7"],
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=3,
                score_threshold=0.7,
                reranking_mode="reranking_model",
                reranking_enable=False,
                reranking_model=None,
            ),
            id="multiple-without-reranking",
        ),
        pytest.param(
            _multiple_data(
                query_selector=["start", "query"],
                dataset_ids=["dataset-8"],
                config=MultipleRetrievalConfig(
                    top_k=6,
                    score_threshold=None,
                    reranking_mode="weighted_score",
                    weights=WeightedScoreConfig(
                        vector_setting=VectorSetting(
                            vector_weight=0.6,
                            embedding_provider_name="openai",
                            embedding_model_name="text-embedding-3-small",
                        ),
                        keyword_setting=KeywordSetting(keyword_weight=0.4),
                    ),
                ),
            ),
            UserFrom.END_USER,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-6",
                user_id="user-6",
                app_id="app-6",
                user_from="end-user",
                dataset_ids=["dataset-8"],
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=6,
                score_threshold=0.0,
                reranking_mode="weighted_score",
                reranking_model=None,
                weights={
                    "vector_setting": {
                        "vector_weight": 0.6,
                        "embedding_provider_name": "openai",
                        "embedding_model_name": "text-embedding-3-small",
                    },
                    "keyword_setting": {"keyword_weight": 0.4},
                },
            ),
            id="multiple-with-weights",
        ),
        # The editor saves Weighted Score with reranking_enable false; the request still asks for the weights.
        pytest.param(
            _multiple_data(
                query_selector=["start", "query"],
                dataset_ids=["dataset-9", "dataset-10"],
                config=MultipleRetrievalConfig(
                    top_k=2,
                    reranking_mode="weighted_score",
                    reranking_enable=False,
                    weights=WeightedScoreConfig(
                        vector_setting=VectorSetting(
                            vector_weight=0.3,
                            embedding_provider_name="langgenius/openai/openai",
                            embedding_model_name="text-embedding-3-small",
                        ),
                        keyword_setting=KeywordSetting(keyword_weight=0.7),
                    ),
                ),
            ),
            UserFrom.ACCOUNT,
            KnowledgeRetrievalRequest(
                tenant_id="tenant-7",
                user_id="user-7",
                app_id="app-7",
                user_from="account",
                dataset_ids=["dataset-9", "dataset-10"],
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=2,
                score_threshold=0.0,
                reranking_mode="weighted_score",
                reranking_enable=True,
                reranking_model=None,
                weights={
                    "vector_setting": {
                        "vector_weight": 0.3,
                        "embedding_provider_name": "langgenius/openai/openai",
                        "embedding_model_name": "text-embedding-3-small",
                    },
                    "keyword_setting": {"keyword_weight": 0.7},
                },
            ),
            id="multiple-with-weights-saved-by-the-editor",
        ),
    ],
)
def test_run_sends_configured_request_and_returns_sources(
    data: KnowledgeRetrievalNodeData, user_from: UserFrom, expected_request: KnowledgeRetrievalRequest
) -> None:
    pool = VariablePool()
    retriever = _SingleAnswerRetriever()
    init_params = build_test_graph_init_params(
        tenant_id=expected_request.tenant_id,
        app_id=expected_request.app_id,
        user_id=expected_request.user_id,
        user_from=user_from,
    )
    node = _make_node(data, pool, retriever, init_params)

    # One node runs three times, so a query, source or usage kept from an earlier run is detected.
    for query, sources, total_tokens, total_price in [
        ("What is Python?", [_source("Python")], 12, Decimal("0.003")),
        ("What is Rust?", [_source("Rust")], 34, Decimal("0.005")),
        ("What is unknown?", [], 56, Decimal("0.007")),
    ]:
        pool.add(["start", "query"], StringSegment(value=query))
        usage = LLMUsage.empty_usage().model_copy(update={"total_tokens": total_tokens, "total_price": total_price})
        retriever.set_answer(
            expected_request.model_copy(update={"query": query}), KnowledgeRetrievalResult(sources=sources, usage=usage)
        )

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
        assert result.inputs == {"query": query}
        assert result.outputs == {
            "result": ArrayObjectSegment(value=[source.model_dump(by_alias=True) for source in sources])
        }
        # Citations read the serialized alias, not the field name.
        assert [item["metadata"]["_source"] for item in result.outputs["result"].value] == ["knowledge"] * len(sources)
        assert result.llm_usage == usage
        assert result.metadata == {
            WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: total_tokens,
            WorkflowNodeExecutionMetadataKey.TOTAL_PRICE: total_price,
            WorkflowNodeExecutionMetadataKey.CURRENCY: "USD",
        }


@pytest.mark.parametrize(
    ("data", "value", "expected_error"),
    [
        pytest.param(
            _multiple_data(query_selector=["start", "input"]),
            [1, 2, 3],
            "Query variable is not string type.",
            id="query",
        ),
        pytest.param(
            _multiple_data(attachment_selector=["start", "input"]),
            "not a file",
            "Attachments variable is not array file or file type.",
            id="attachment",
        ),
    ],
)
def test_run_rejects_invalid_variable_type(
    data: KnowledgeRetrievalNodeData, value: list[int] | str, expected_error: str
) -> None:
    pool = VariablePool()
    pool.add(["start", "input"], value)
    retriever = RecordingKnowledgeRetriever()

    result = _make_node(data, pool, retriever)._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == expected_error
    assert result.inputs == {}
    assert retriever.requests == []


@pytest.mark.parametrize(
    ("error", "expected_message", "expected_type"),
    [
        pytest.param(
            RateLimitExceededError("knowledge base request rate limit exceeded"),
            "knowledge base request rate limit exceeded",
            "RateLimitExceededError",
            id="rate-limit",
        ),
        pytest.param(Exception("Unexpected error"), "Unexpected error", "Exception", id="generic"),
    ],
)
def test_run_reports_retrieval_error(error: Exception, expected_message: str, expected_type: str) -> None:
    pool = VariablePool()
    pool.add(["start", "query"], StringSegment(value="What is Python?"))
    retriever = RecordingKnowledgeRetriever()
    retriever.error = error

    result = _make_node(_multiple_data(query_selector=["start", "query"]), pool, retriever)._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == expected_message
    assert result.error_type == expected_type
    assert result.inputs == {"query": "What is Python?"}
    assert result.outputs == {}


@pytest.mark.parametrize(
    ("node_id", "data", "expected"),
    [
        pytest.param(
            "knowledge_node_1",
            _multiple_data(query_selector=["start", "query"], attachment_selector=["start", "attachments"]),
            {
                "knowledge_node_1.query": ["start", "query"],
                "knowledge_node_1.queryAttachment": ["start", "attachments"],
            },
            id="query-and-attachment",
        ),
        pytest.param(
            "knowledge_node_2",
            _multiple_data(query_selector=["llm", "text"], attachment_selector=["sys", "files"]),
            {"knowledge_node_2.query": ["llm", "text"], "knowledge_node_2.queryAttachment": ["sys", "files"]},
            id="other-node-and-selectors",
        ),
    ],
)
def test_extract_variable_selector_to_variable_mapping(
    node_id: str, data: KnowledgeRetrievalNodeData, expected: dict[str, list[str]]
) -> None:
    mapping = KnowledgeRetrievalNode._extract_variable_selector_to_variable_mapping(
        graph_config={}, node_id=node_id, node_data=data
    )

    assert mapping == expected


@pytest.mark.parametrize(("logical_operator", "year"), [("and", 2025), ("or", 2026)])
def test_run_sends_metadata_conditions_with_templates_resolved(logical_operator: str, year: int) -> None:
    """Templates in scalar and list values follow the pool; literal strings and numbers stay unchanged."""

    def conditions(name: str) -> MetadataFilteringCondition:
        return MetadataFilteringCondition.model_validate(
            {
                "logical_operator": logical_operator,
                "conditions": [
                    Condition(name="document_name", comparison_operator="is", value=name),
                    Condition(name="tags", comparison_operator="in", value=["x", name]),
                    Condition(name="year", comparison_operator="=", value=year),
                ],
            }
        )

    data = _multiple_data(
        query_selector=["start", "query"],
        config=MultipleRetrievalConfig(
            top_k=4,
            score_threshold=0.0,
            reranking_mode="reranking_model",
            reranking_enable=True,
            reranking_model=RerankingModelConfig(provider="cohere", model="rerank-v2"),
        ),
    )
    data.metadata_filtering_mode = "manual"
    data.metadata_filtering_conditions = conditions("{{#start.name#}}")
    pool = VariablePool()
    pool.add(["start", "query"], StringSegment(value="hi"))
    retriever = _SingleAnswerRetriever()
    init_params = build_test_graph_init_params(
        tenant_id="tenant-1", app_id="app-1", user_id="user-1", user_from=UserFrom.ACCOUNT
    )
    node = _make_node(data, pool, retriever, init_params)

    # The second run must resolve the original template again, not reuse the first value.
    for name in ["readme", "changelog"]:
        pool.add(["start", "name"], StringSegment(value=name))
        source = _source(name)
        retriever.set_answer(
            KnowledgeRetrievalRequest(
                tenant_id="tenant-1",
                user_id="user-1",
                app_id="app-1",
                user_from="account",
                dataset_ids=["dataset-1"],
                query="hi",
                retrieval_mode=RetrievalMode.MULTIPLE,
                top_k=4,
                score_threshold=0.0,
                reranking_mode="reranking_model",
                reranking_enable=True,
                reranking_model={"reranking_provider_name": "cohere", "reranking_model_name": "rerank-v2"},
                metadata_filtering_mode="manual",
                metadata_filtering_conditions=conditions(name),
            ),
            KnowledgeRetrievalResult(sources=[source], usage=LLMUsage.empty_usage()),
        )

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
        assert result.outputs == {"result": ArrayObjectSegment(value=[source.model_dump(by_alias=True)])}
