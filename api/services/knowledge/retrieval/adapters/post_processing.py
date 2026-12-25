from collections.abc import Mapping, Sequence

from core.model_manager import ModelInstance, ModelManager
from enums.knowledge import QueryType, RerankMode
from extensions.otel import trace_span
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from services.knowledge.entities.document import Document
from services.knowledge.entities.retrieval_settings import (
    RerankingModelDict,
    WeightedScoreConfig,
    WeightsDict,
)
from services.knowledge.retrieval.adapters.rerank.rerank_model import RerankModelRunner
from services.knowledge.retrieval.adapters.rerank.weight_rerank import WeightRerankRunner
from services.knowledge.retrieval.retrieval import RerankFiles


class DocumentReranker:
    """Apply one ranking strategy and report whether it handled the score threshold."""

    def __init__(self, *, files: RerankFiles) -> None:
        self._files = files

    @trace_span()
    def rerank(
        self,
        *,
        tenant_id: str,
        reranking_mode: str,
        reranking_model: RerankingModelDict | None,
        weights: WeightsDict | None,
        dataset_document_filters: Mapping[str, Sequence[str] | None],
        documents: list[Document],
        query: str,
        query_type: QueryType,
        score_threshold: float | None,
    ) -> tuple[list[Document], bool]:
        runner: RerankModelRunner | WeightRerankRunner
        if reranking_mode == RerankMode.WEIGHTED_SCORE and weights:
            runner = WeightRerankRunner(tenant_id=tenant_id, weights=WeightedScoreConfig.model_validate(weights))
        elif reranking_mode == RerankMode.RERANKING_MODEL:
            model = self._get_rerank_model_instance(tenant_id, reranking_model)
            if model is None:
                return documents, False
            runner = RerankModelRunner(
                rerank_model_instance=model,
                tenant_id=tenant_id,
                files=self._files,
                dataset_document_filters=dataset_document_filters,
            )
        else:
            return documents, False
        return runner.run(query, documents, score_threshold, len(documents), query_type), True

    @staticmethod
    def _get_rerank_model_instance(tenant_id: str, reranking_model: RerankingModelDict | None) -> ModelInstance | None:
        if reranking_model:
            try:
                model_manager = ModelManager.for_tenant(tenant_id=tenant_id)
                reranking_provider_name = reranking_model.get("reranking_provider_name")
                reranking_model_name = reranking_model.get("reranking_model_name")
                if not reranking_provider_name or not reranking_model_name:
                    return None
                rerank_model_instance = model_manager.get_model_instance(
                    tenant_id=tenant_id,
                    provider=reranking_provider_name,
                    model_type=ModelType.RERANK,
                    model=reranking_model_name,
                )
                return rerank_model_instance
            except InvokeAuthorizationError:
                return None
        return None
