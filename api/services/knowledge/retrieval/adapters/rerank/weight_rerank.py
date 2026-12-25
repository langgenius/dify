import numpy as np

from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from enums.knowledge import DocType, QueryType
from graphon.model_runtime.entities.model_entities import ModelType
from services.knowledge.embedding.cached_embedding import CacheEmbedding
from services.knowledge.embedding.vector import build_cached_embedding
from services.knowledge.entities.document import Document
from services.knowledge.entities.retrieval_settings import VectorSetting, WeightedScoreConfig
from services.knowledge.keyword.extraction import keyword_scores


class WeightRerankRunner:
    def __init__(self, tenant_id: str, weights: WeightedScoreConfig):
        self.tenant_id = tenant_id
        self.weights = weights

    def run(
        self,
        query: str,
        documents: list[Document],
        score_threshold: float | None = None,
        top_n: int | None = None,
        query_type: QueryType = QueryType.TEXT_QUERY,
    ) -> list[Document]:
        """
        Run rerank model
        :param query: search query
        :param documents: documents for reranking
        :param score_threshold: score threshold
        :param top_n: top n

        :return:
        """
        unique_documents = []
        document_identities: set[tuple[str | None, str]] = set()
        for document in documents:
            if document.provider == "dify" and document.metadata is not None and document.metadata.get("doc_id"):
                if query_type == QueryType.TEXT_QUERY and document.metadata.get("doc_type") not in {None, DocType.TEXT}:
                    continue
                source_dataset_id = document.metadata.get("_retrieval_source_dataset_id")
                if source_dataset_id is None:
                    source_dataset_id = document.metadata.get("dataset_id")
                identity = (
                    str(source_dataset_id) if source_dataset_id is not None else None,
                    str(document.metadata["doc_id"]),
                )
                if identity in document_identities:
                    continue
                document_identities.add(identity)
                unique_documents.append(document)
            elif document not in unique_documents:
                unique_documents.append(document)

        documents = unique_documents

        if query_type == QueryType.IMAGE_QUERY:
            documents = [
                document
                for document in documents
                if document.metadata is not None
                and (score := document.metadata.get("score")) is not None
                and (score_threshold is None or score >= score_threshold)
            ]
            documents.sort(key=lambda document: document.metadata["score"], reverse=True)
            return documents[:top_n] if top_n else documents

        query_scores = keyword_scores(query, documents)
        query_vector_scores = self._calculate_cosine(self.tenant_id, query, documents, self.weights.vector_setting)

        rerank_documents = []
        for document, query_score, query_vector_score in zip(
            documents, query_scores, query_vector_scores, strict=False
        ):
            score = (
                self.weights.vector_setting.vector_weight * query_vector_score
                + self.weights.keyword_setting.keyword_weight * query_score
            )
            if score_threshold and score < score_threshold:
                continue
            if document.metadata is not None:
                document.metadata["score"] = score
                rerank_documents.append(document)

        rerank_documents.sort(key=lambda x: x.metadata["score"] if x.metadata else 0, reverse=True)
        return rerank_documents[:top_n] if top_n else rerank_documents

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_RETRIEVAL)
    def _calculate_cosine(
        self, tenant_id: str, query: str, documents: list[Document], vector_setting: VectorSetting
    ) -> list[float]:
        """
        Calculate cosine scores, resolving the query vector only for unscored documents.
        :param query: search query
        :param documents: documents for reranking

        :return:
        """
        query_vector_scores = []
        query_vector: list[float] | None = None
        for document in documents:
            # calculate cosine similarity
            if document.metadata and "score" in document.metadata:
                query_vector_scores.append(document.metadata["score"])
            else:
                if query_vector is None:
                    query_vector = CacheEmbedding.get_cached_query_embedding(
                        vector_setting.embedding_provider_name, vector_setting.embedding_model_name, query
                    )
                    if query_vector is None:
                        model_manager = ModelManager.for_tenant(tenant_id=tenant_id)
                        embedding_model = model_manager.get_model_instance(
                            tenant_id=tenant_id,
                            provider=vector_setting.embedding_provider_name,
                            model_type=ModelType.TEXT_EMBEDDING,
                            model=vector_setting.embedding_model_name,
                        )
                        query_vector = build_cached_embedding(embedding_model).embed_query(query)

                # transform to NumPy
                vec1 = np.array(query_vector)
                vec2 = np.array(document.vector)

                # calculate dot product
                dot_product = np.dot(vec1, vec2)

                # calculate norm
                norm_vec1 = np.linalg.norm(vec1)
                norm_vec2 = np.linalg.norm(vec2)

                # calculate cosine similarity
                cosine_sim = dot_product / (norm_vec1 * norm_vec2)
                query_vector_scores.append(cosine_sim)

        return query_vector_scores
