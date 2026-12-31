import math
from collections import Counter
from collections.abc import Sequence
from typing import override

import numpy as np

from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from core.rag.datasource.keyword.jieba.jieba_keyword_table_handler import JiebaKeywordTableHandler
from core.rag.embedding.cached_embedding import CacheEmbedding
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.query_type import QueryType
from core.rag.models.document import SCORE_FROM_FULL_TEXT_METADATA_KEY, Document
from core.rag.rerank.entity.weight import Weights
from core.rag.rerank.rerank_base import BaseRerankRunner
from graphon.model_runtime.entities.model_entities import ModelType
from services.knowledge.entities.retrieval_settings import VectorSetting


class WeightRerankRunner(BaseRerankRunner):
    def __init__(self, tenant_id: str, weights: Weights):
        self.tenant_id = tenant_id
        self.weights = weights

    @override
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

        query_scores = self._calculate_keyword_score(query, documents)
        # A zero vector weight discards the semantic score, so skip the embedding calls behind it.
        query_vector_scores = (
            [0.0] * len(documents)
            if self.weights.vector_setting.vector_weight == 0
            else self._calculate_cosine(self.tenant_id, query, documents, self.weights.vector_setting)
        )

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
                document.metadata.pop(SCORE_FROM_FULL_TEXT_METADATA_KEY, None)
                rerank_documents.append(document)

        rerank_documents.sort(key=lambda x: x.metadata["score"] if x.metadata else 0, reverse=True)
        return rerank_documents[:top_n] if top_n else rerank_documents

    def _calculate_keyword_score(self, query: str, documents: list[Document]) -> list[float]:
        """
        Calculate BM25 scores
        :param query: search query
        :param documents: documents for reranking

        :return:
        """
        keyword_table_handler = JiebaKeywordTableHandler()
        query_keywords = keyword_table_handler.extract_keywords(query, None)
        documents_keywords = []
        for document in documents:
            # get the document keywords
            document_keywords = keyword_table_handler.extract_keywords(document.page_content, None)
            if document.metadata is not None:
                document.metadata["keywords"] = document_keywords
                documents_keywords.append(document_keywords)

        # Counter query keywords(TF)
        query_keyword_counts = Counter(query_keywords)

        # total documents
        total_documents = len(documents)

        # calculate all documents' keywords IDF
        all_keywords = set()
        for document_keywords in documents_keywords:
            all_keywords.update(document_keywords)

        keyword_idf = {}
        for keyword in all_keywords:
            # calculate include query keywords' documents
            doc_count_containing_keyword = sum(1 for doc_keywords in documents_keywords if keyword in doc_keywords)
            # IDF
            keyword_idf[keyword] = math.log((1 + total_documents) / (1 + doc_count_containing_keyword)) + 1

        query_tfidf = {}

        for keyword, count in query_keyword_counts.items():
            tf = count
            idf = keyword_idf.get(keyword, 0)
            query_tfidf[keyword] = tf * idf

        # calculate all documents' TF-IDF
        documents_tfidf = []
        for document_keywords in documents_keywords:
            document_keyword_counts = Counter(document_keywords)
            document_tfidf = {}
            for keyword, count in document_keyword_counts.items():
                tf = count
                idf = keyword_idf.get(keyword, 0)
                document_tfidf[keyword] = tf * idf
            documents_tfidf.append(document_tfidf)

        def cosine_similarity(vec1, vec2):
            intersection = set(vec1.keys()) & set(vec2.keys())
            numerator = sum(vec1[x] * vec2[x] for x in intersection)

            sum1 = sum(vec1[x] ** 2 for x in vec1)
            sum2 = sum(vec2[x] ** 2 for x in vec2)
            denominator = math.sqrt(sum1) * math.sqrt(sum2)

            if not denominator:
                return 0.0
            else:
                return float(numerator) / denominator

        similarities = []
        for document_tfidf in documents_tfidf:
            similarity = cosine_similarity(query_tfidf, document_tfidf)
            similarities.append(similarity)

        # for idx, similarity in enumerate(similarities):
        #     print(f"Document {idx + 1} similarity: {similarity}")

        return similarities

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_RETRIEVAL)
    def _calculate_cosine(
        self, tenant_id: str, query: str, documents: list[Document], vector_setting: VectorSetting
    ) -> list[float]:
        """
        Calculate cosine scores, resolving the query vector only for unscored documents.

        A vector-search score in metadata["score"] is reused as the similarity. A full-text score
        (flagged with SCORE_FROM_FULL_TEXT_METADATA_KEY) is ignored: such a document is compared by
        its stored vector, or, when the vector store returned none, by the embedding of its page
        content, which CacheEmbedding normally serves from the embeddings cached at indexing time.

        :param query: search query
        :param documents: documents for reranking
        :return: one similarity per document, in input order
        """
        needs_vector = [
            not (
                document.metadata
                and "score" in document.metadata
                and not document.metadata.get(SCORE_FROM_FULL_TEXT_METADATA_KEY)
            )
            for document in documents
        ]
        if not any(needs_vector):
            return [document.metadata["score"] for document in documents]

        query_vector = CacheEmbedding.get_cached_query_embedding(
            vector_setting.embedding_provider_name, vector_setting.embedding_model_name, query
        )
        unvectorized_full_text_indices = [
            index
            for index, document in enumerate(documents)
            if needs_vector[index]
            and document.vector is None
            and document.metadata
            and document.metadata.get(SCORE_FROM_FULL_TEXT_METADATA_KEY)
        ]
        content_embeddings: Sequence[list[float] | None] = []
        if query_vector is None or unvectorized_full_text_indices:
            model_manager = ModelManager.for_tenant(tenant_id=tenant_id)
            embedding_model = model_manager.get_model_instance(
                tenant_id=tenant_id,
                provider=vector_setting.embedding_provider_name,
                model_type=ModelType.TEXT_EMBEDDING,
                model=vector_setting.embedding_model_name,
            )
            cache_embedding = CacheEmbedding(embedding_model)
            if query_vector is None:
                query_vector = cache_embedding.embed_query(query)
            if unvectorized_full_text_indices:
                content_embeddings = cache_embedding.embed_documents(
                    [documents[index].page_content for index in unvectorized_full_text_indices]
                )

        def cosine(document_vector: list[float] | None) -> float:
            vec1 = np.array(query_vector)
            vec2 = np.array(document_vector)
            return float(np.dot(vec1, vec2) / (np.linalg.norm(vec1) * np.linalg.norm(vec2)))

        # CacheEmbedding yields None for a text whose embedding is unusable (e.g. NaN).
        content_similarities = {
            index: cosine(embedding) if embedding is not None else 0.0
            for index, embedding in zip(unvectorized_full_text_indices, content_embeddings, strict=True)
        }
        return [
            content_similarities[index]
            if index in content_similarities
            else cosine(document.vector)
            if needs_vector[index]
            else document.metadata["score"]
            for index, document in enumerate(documents)
        ]
