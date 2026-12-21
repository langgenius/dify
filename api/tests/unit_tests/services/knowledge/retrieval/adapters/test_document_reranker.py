from unittest.mock import patch

import pytest
from sqlalchemy.orm import sessionmaker

from enums.knowledge import QueryType, RerankMode
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from repositories.knowledge.retrieval.retrieval_source_repository import SQLAlchemyRetrievalRepository
from services.knowledge.entities.document import Document
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.retrieval.adapters.post_processing import DocumentReranker
from services.knowledge.retrieval.adapters.rerank.rerank_model import RerankModelRunner
from services.knowledge.retrieval.adapters.rerank.weight_rerank import WeightRerankRunner

MODEL: RerankingModelDict = {"reranking_provider_name": "provider", "reranking_model_name": "reranker"}
SCOPE = {"dataset": ("document",)}
MODULE = "services.knowledge.retrieval.adapters.post_processing"


def _rank(
    documents: list[Document], mode: str, *, model: RerankingModelDict | None = None, weights: WeightsDict | None = None
) -> tuple[list[Document], bool]:
    reranker = DocumentReranker(files=SQLAlchemyRetrievalRepository(session_factory=sessionmaker()))
    return reranker.rerank(
        tenant_id="tenant",
        reranking_mode=mode,
        reranking_model=model,
        weights=weights,
        dataset_document_filters=SCOPE,
        documents=documents,
        query="query",
        query_type=QueryType.IMAGE_QUERY,
        score_threshold=0.3,
    )


@pytest.mark.parametrize("mode", ["unsupported", RerankMode.WEIGHTED_SCORE, RerankMode.RERANKING_MODEL])
def test_missing_strategy_or_settings_keep_original_documents(mode: str) -> None:
    documents = [Document(page_content="a")]
    assert _rank(documents, mode) == (documents, False)


def test_weighted_score_uses_request_weights() -> None:
    weights: WeightsDict = {
        "vector_setting": {
            "vector_weight": 0.7,
            "embedding_provider_name": "provider",
            "embedding_model_name": "embedding",
        },
        "keyword_setting": {"keyword_weight": 0.3},
    }
    documents = [Document(page_content="a"), Document(page_content="b")]
    with patch.object(WeightRerankRunner, "run", autospec=True, return_value=documents[::-1]) as run:
        assert _rank(documents, "weighted_score", weights=weights) == (documents[::-1], True)
    runner = run.call_args.args[0]
    assert runner.tenant_id == "tenant"
    assert runner.weights.model_dump() == weights


def test_model_rerank_preserves_authorized_scope_and_query_type() -> None:
    documents = [Document(page_content="a"), Document(page_content="b")]
    with (
        patch(f"{MODULE}.ModelManager.for_tenant") as manager,
        patch.object(RerankModelRunner, "run", autospec=True, return_value=documents[::-1]) as run,
    ):
        assert _rank(documents, RerankMode.RERANKING_MODEL, model=MODEL) == (documents[::-1], True)
    manager.assert_called_once_with(tenant_id="tenant")
    manager.return_value.get_model_instance.assert_called_once_with(
        tenant_id="tenant", provider="provider", model_type=ModelType.RERANK, model="reranker"
    )
    runner = run.call_args.args[0]
    assert runner.rerank_model_instance is manager.return_value.get_model_instance.return_value
    assert runner._dataset_document_filters == SCOPE
    run.assert_called_once_with(runner, "query", documents, 0.3, 2, QueryType.IMAGE_QUERY)


def test_unavailable_model_leaves_threshold_filtering_to_caller() -> None:
    documents = [Document(page_content="a")]
    with patch(f"{MODULE}.ModelManager.for_tenant") as manager:
        manager.return_value.get_model_instance.side_effect = InvokeAuthorizationError("not authorized")
        assert _rank(documents, RerankMode.RERANKING_MODEL, model=MODEL) == (documents, False)
        incomplete: RerankingModelDict = {"reranking_provider_name": "provider", "reranking_model_name": ""}
        assert _rank(documents, RerankMode.RERANKING_MODEL, model=incomplete) == (documents, False)
        manager.return_value.get_model_instance.assert_called_once()
