import concurrent.futures
import logging
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager

from flask import Flask, current_app

from configs import dify_config
from core.app.file_access.scope import get_current_file_access_scope
from core.model_manager import ModelManager
from enums.knowledge import QueryType, RerankMode, RetrievalMethod
from extensions.otel import propagate_context, trace_span
from graphon.model_runtime.entities.model_entities import ModelType
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import Document
from services.knowledge.entities.resource_scope import SegmentRef
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.keyword.jieba import Jieba
from services.knowledge.retrieval.candidate_search import CandidateReranker
from services.knowledge.retrieval.retrieval import SearchDataset, SearchRepository

logger = logging.getLogger(__name__)


def capture_worker_context() -> Callable[[], AbstractContextManager[object]]:
    """Bind the app now so each retrieval worker opens its own context."""
    return current_app.app_context


def record_hits_async(increment: Callable[[Sequence[SegmentRef]], None], segments: tuple[SegmentRef, ...]) -> None:
    """Dispatch only immutable, authorized owners. Statistics failures do not invalidate the response."""

    def record() -> None:
        try:
            increment(segments)
        except Exception:
            logger.warning("Failed to record knowledge retrieval hit counts", exc_info=True)

    threading.Thread(target=record).start()


class DatasetCandidateRetriever:
    """Run provider searches with detached inputs from the shared retrieval store."""

    def __init__(self, *, store: SearchRepository, reranker: CandidateReranker) -> None:
        self._reranker = reranker
        self._store = store

    @trace_span()
    def retrieve(
        self,
        retrieval_method: RetrievalMethod,
        dataset_id: str,
        query: str,
        top_k: int = 4,
        score_threshold: float | None = 0.0,
        reranking_model: RerankingModelDict | None = None,
        reranking_mode: str = "reranking_model",
        weights: WeightsDict | None = None,
        document_ids_filter: list[str] | None = None,
        allowed_document_ids_filter: Sequence[str] | None = None,
        attachment_ids: list[str] | None = None,
    ) -> list[Document]:
        if not query and not attachment_ids:
            return []
        dataset = self._get_dataset(dataset_id)
        if not dataset:
            return []

        allowed_document_ids = (
            tuple(dict.fromkeys(str(document_id) for document_id in allowed_document_ids_filter))
            if allowed_document_ids_filter is not None
            else None
        )
        all_documents: list[Document] = []
        exceptions: list[str] = []

        # Optimize multithreading with thread pools
        with ThreadPoolExecutor(max_workers=dify_config.RETRIEVAL_SERVICE_EXECUTORS) as executor:  # type: ignore
            futures = []
            if query:
                futures.append(
                    executor.submit(
                        propagate_context(self._retrieve),
                        flask_app=current_app._get_current_object(),  # type: ignore
                        retrieval_method=retrieval_method,
                        dataset=dataset,
                        query=query,
                        top_k=top_k,
                        score_threshold=score_threshold,
                        reranking_model=reranking_model,
                        reranking_mode=reranking_mode,
                        weights=weights,
                        document_ids_filter=document_ids_filter,
                        allowed_document_ids_filter=allowed_document_ids,
                        attachment_id=None,
                        all_documents=all_documents,
                        exceptions=exceptions,
                    )
                )
            if attachment_ids:
                for attachment_id in attachment_ids:
                    futures.append(
                        executor.submit(
                            propagate_context(self._retrieve),
                            flask_app=current_app._get_current_object(),  # type: ignore
                            retrieval_method=retrieval_method,
                            dataset=dataset,
                            query=None,
                            top_k=top_k,
                            score_threshold=score_threshold,
                            reranking_model=reranking_model,
                            reranking_mode=reranking_mode,
                            weights=weights,
                            document_ids_filter=document_ids_filter,
                            allowed_document_ids_filter=allowed_document_ids,
                            attachment_id=attachment_id,
                            all_documents=all_documents,
                            exceptions=exceptions,
                        )
                    )

            if futures:
                for future in concurrent.futures.as_completed(futures, timeout=3600):
                    try:
                        future.result()
                    except Exception:
                        for pending_future in futures:
                            if pending_future is not future:
                                pending_future.cancel()
                        raise

        if exceptions:
            raise ValueError(";\n".join(exceptions))

        if dataset.provider != "external" and dataset.indexing_technique == "high_quality":
            self._store.verify_target(dataset)

        for document in all_documents:
            # These values are stamped after provider retrieval and therefore
            # describe the trusted query scope, not provider-owned metadata.
            document.metadata["_retrieval_source_dataset_id"] = dataset_id
            if allowed_document_ids is not None:
                document.metadata["_retrieval_allowed_document_ids"] = allowed_document_ids
            else:
                document.metadata.pop("_retrieval_allowed_document_ids", None)

        all_documents = self._deduplicate_documents(all_documents)
        all_documents.sort(
            key=lambda document: float((document.metadata or {}).get("score") or 0.0),
            reverse=True,
        )
        # Keep the bounded per-backend candidate pool intact until persisted
        # eligibility is known. A stale high-scoring vector must not evict a
        # current lower-scoring hit before canonical retrieval finalization.
        return all_documents

    @classmethod
    def _filter_documents_by_vector_score_threshold(
        cls, documents: list[Document], score_threshold: float | None
    ) -> list[Document]:
        """Keep documents whose stored retrieval score meets the threshold.

        Used when hybrid search skips early vector thresholding but no rerank
        runner applies a threshold afterward (same rule as ``calculate_vector_score``).
        """
        if score_threshold is None:
            return documents
        return [
            document
            for document in documents
            if document.metadata and document.metadata.get("score", 0) >= score_threshold
        ]

    @classmethod
    def _deduplicate_documents(cls, documents: list[Document]) -> list[Document]:
        """Deduplicate documents in O(n) while preserving first-seen order.

        Rules:
        - If metadata["doc_id"] exists (any provider): deduplicate by (provider, doc_id) key;
          keep the doc with the highest metadata["score"] among duplicates. If a later duplicate
          has no score, ignore it.
        - If metadata["doc_id"] is absent: deduplicate by content key (provider, page_content),
          keeping the first occurrence.
        """
        if not documents:
            return documents

        # Map of dedup key -> chosen Document
        chosen: dict[tuple, Document] = {}
        # Preserve the order of first appearance of each dedup key
        order: list[tuple] = []

        for doc in documents:
            doc_id = (doc.metadata or {}).get("doc_id")

            if doc_id:
                key = (doc.provider or "dify", doc_id)
                if key not in chosen:
                    chosen[key] = doc
                    order.append(key)
                else:
                    # Only replace if the new one has a score and it's strictly higher
                    if "score" in doc.metadata:
                        new_score = float(doc.metadata.get("score", 0.0))
                        old_score = float(chosen[key].metadata.get("score", 0.0)) if chosen[key].metadata else 0.0
                        if new_score > old_score:
                            chosen[key] = doc
            else:
                # Content-based dedup for non-dify or dify without doc_id
                content_key = (doc.provider or "dify", doc.page_content)
                if content_key not in chosen:
                    chosen[content_key] = doc
                    order.append(content_key)
                # If duplicate content appears, we keep the first occurrence (no score comparison)

        return [chosen[k] for k in order]

    def _get_dataset(self, dataset_id: str) -> SearchDataset | None:
        return self._store.search_dataset(dataset_id)

    @trace_span()
    def keyword_search(
        self,
        flask_app: Flask,
        dataset_id: str,
        query: str,
        top_k: int,
        all_documents: list[Document],
        exceptions: list[str],
        document_ids_filter: list[str] | None = None,
    ):
        with flask_app.app_context():
            try:
                dataset = self._get_dataset(dataset_id)
                if not dataset:
                    raise ValueError("dataset not found")

                documents = Jieba(dataset).search(
                    self.escape_query_for_search(query),
                    store=self._store,
                    top_k=top_k,
                    document_ids_filter=document_ids_filter,
                )
                all_documents.extend(documents)
            except Exception as e:
                logger.error(e, exc_info=True)
                exceptions.append(str(e))

    @trace_span()
    def embedding_search(
        self,
        flask_app: Flask,
        dataset_id: str,
        query: str,
        top_k: int,
        score_threshold: float | None,
        reranking_model: RerankingModelDict | None,
        all_documents: list[Document],
        retrieval_method: RetrievalMethod,
        exceptions: list[str],
        document_ids_filter: list[str] | None = None,
        allowed_document_ids_filter: Sequence[str] | None = None,
        query_type: QueryType = QueryType.TEXT_QUERY,
    ):
        with flask_app.app_context():
            try:
                dataset = self._get_dataset(dataset_id)
                if not dataset:
                    raise ValueError("dataset not found")

                documents = []
                # Hybrid search merges keyword / full-text / vector hits and then reranks
                # (weighted fusion or reranking model). Applying the user score threshold at
                # vector retrieval time uses embedding similarity, which is not comparable to
                # reranked or fused scores and incorrectly drops high-quality chunks (#35233).
                embedding_score_threshold = (
                    0.0 if retrieval_method == RetrievalMethod.HYBRID_SEARCH else score_threshold
                )
                if query_type == QueryType.IMAGE_QUERY and not dataset.is_multimodal:
                    return

                vector_type, query_file_key = self._store.search_route(
                    dataset,
                    vector_store=dify_config.VECTOR_STORE,
                    whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
                    query_file_id=query if query_type == QueryType.IMAGE_QUERY else None,
                    scope=get_current_file_access_scope() if query_type == QueryType.IMAGE_QUERY else None,
                )
                if query_type == QueryType.IMAGE_QUERY and query_file_key is None:
                    raise ValueError("Attachment file is not accessible")
                vector = Vector(dataset=dataset, vector_type=vector_type)
                if query_type == QueryType.TEXT_QUERY:
                    documents.extend(
                        vector.search_by_vector(
                            query,
                            search_type="similarity_score_threshold",
                            top_k=top_k,
                            score_threshold=embedding_score_threshold,
                            filter={"group_id": [dataset.id]},
                            document_ids_filter=document_ids_filter,
                        )
                    )
                if query_type == QueryType.IMAGE_QUERY:
                    assert query_file_key is not None
                    documents.extend(
                        vector.search_by_file(
                            file_id=query,
                            file_key=query_file_key,
                            top_k=top_k,
                            score_threshold=embedding_score_threshold,
                            filter={"group_id": [dataset.id]},
                            document_ids_filter=document_ids_filter,
                        )
                    )

                if documents:
                    if (
                        reranking_model
                        and reranking_model["reranking_model_name"]
                        and reranking_model["reranking_provider_name"]
                        and retrieval_method == RetrievalMethod.SEMANTIC_SEARCH
                    ):
                        supports_query = not dataset.is_multimodal or ModelManager.for_tenant(
                            tenant_id=dataset.tenant_id
                        ).check_model_support_vision(
                            tenant_id=dataset.tenant_id,
                            provider=reranking_model["reranking_provider_name"],
                            model=reranking_model["reranking_model_name"],
                            model_type=ModelType.RERANK,
                        )
                        if supports_query:
                            documents, _ = self._reranker.rerank(
                                tenant_id=str(dataset.tenant_id),
                                reranking_mode=RerankMode.RERANKING_MODEL,
                                reranking_model=reranking_model,
                                weights=None,
                                dataset_document_filters={dataset.id: allowed_document_ids_filter},
                                query=query,
                                documents=documents,
                                score_threshold=score_threshold,
                                query_type=query_type,
                            )
                    all_documents.extend(documents)
            except Exception as e:
                logger.error(e, exc_info=True)
                exceptions.append(str(e))

    @trace_span()
    def full_text_index_search(
        self,
        flask_app: Flask,
        dataset_id: str,
        query: str,
        top_k: int,
        score_threshold: float | None,
        reranking_model: RerankingModelDict | None,
        all_documents: list[Document],
        retrieval_method: str,
        exceptions: list[str],
        document_ids_filter: list[str] | None = None,
        allowed_document_ids_filter: Sequence[str] | None = None,
    ):
        with flask_app.app_context():
            try:
                dataset = self._get_dataset(dataset_id)
                if not dataset:
                    raise ValueError("dataset not found")

                vector_type, _ = self._store.search_route(
                    dataset,
                    vector_store=dify_config.VECTOR_STORE,
                    whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
                    query_file_id=None,
                    scope=None,
                )
                vector_processor = Vector(dataset=dataset, vector_type=vector_type)
                documents = vector_processor.search_by_full_text(
                    self.escape_query_for_search(query), top_k=top_k, document_ids_filter=document_ids_filter
                )
                if documents:
                    if (
                        reranking_model
                        and reranking_model["reranking_model_name"]
                        and reranking_model["reranking_provider_name"]
                        and retrieval_method == RetrievalMethod.FULL_TEXT_SEARCH
                    ):
                        documents, _ = self._reranker.rerank(
                            tenant_id=str(dataset.tenant_id),
                            reranking_mode=RerankMode.RERANKING_MODEL,
                            reranking_model=reranking_model,
                            weights=None,
                            dataset_document_filters={dataset.id: allowed_document_ids_filter},
                            query=query,
                            documents=documents,
                            score_threshold=score_threshold,
                            query_type=QueryType.TEXT_QUERY,
                        )
                    all_documents.extend(documents)
            except Exception as e:
                logger.error(e, exc_info=True)
                exceptions.append(str(e))

    @staticmethod
    def escape_query_for_search(query: str) -> str:
        return query.replace('"', '\\"')

    @trace_span()
    def _retrieve(
        self,
        flask_app: Flask,
        retrieval_method: RetrievalMethod,
        dataset: SearchDataset,
        all_documents: list[Document],
        exceptions: list[str],
        query: str | None = None,
        top_k: int = 4,
        score_threshold: float | None = 0.0,
        reranking_model: RerankingModelDict | None = None,
        reranking_mode: str = "reranking_model",
        weights: WeightsDict | None = None,
        document_ids_filter: list[str] | None = None,
        allowed_document_ids_filter: Sequence[str] | None = None,
        attachment_id: str | None = None,
    ):
        if not query and not attachment_id:
            return
        with flask_app.app_context():
            all_documents_item: list[Document] = []
            # Optimize multithreading with thread pools
            with ThreadPoolExecutor(max_workers=dify_config.RETRIEVAL_SERVICE_EXECUTORS) as executor:  # type: ignore
                futures = []
                if retrieval_method == RetrievalMethod.KEYWORD_SEARCH and query:
                    futures.append(
                        executor.submit(
                            propagate_context(self.keyword_search),
                            flask_app=current_app._get_current_object(),  # type: ignore
                            dataset_id=dataset.id,
                            query=query,
                            top_k=top_k,
                            all_documents=all_documents_item,
                            exceptions=exceptions,
                            document_ids_filter=document_ids_filter,
                        )
                    )
                if RetrievalMethod.is_support_semantic_search(retrieval_method):
                    if query:
                        futures.append(
                            executor.submit(
                                propagate_context(self.embedding_search),
                                flask_app=current_app._get_current_object(),  # type: ignore
                                dataset_id=dataset.id,
                                query=query,
                                top_k=top_k,
                                score_threshold=score_threshold,
                                reranking_model=reranking_model,
                                all_documents=all_documents_item,
                                retrieval_method=retrieval_method,
                                exceptions=exceptions,
                                document_ids_filter=document_ids_filter,
                                allowed_document_ids_filter=allowed_document_ids_filter,
                                query_type=QueryType.TEXT_QUERY,
                            )
                        )
                    if attachment_id:
                        futures.append(
                            executor.submit(
                                propagate_context(self.embedding_search),
                                flask_app=current_app._get_current_object(),  # type: ignore
                                dataset_id=dataset.id,
                                query=attachment_id,
                                top_k=top_k,
                                score_threshold=score_threshold,
                                reranking_model=reranking_model,
                                all_documents=all_documents_item,
                                retrieval_method=retrieval_method,
                                exceptions=exceptions,
                                document_ids_filter=document_ids_filter,
                                allowed_document_ids_filter=allowed_document_ids_filter,
                                query_type=QueryType.IMAGE_QUERY,
                            )
                        )
                if RetrievalMethod.is_support_fulltext_search(retrieval_method) and query:
                    futures.append(
                        executor.submit(
                            propagate_context(self.full_text_index_search),
                            flask_app=current_app._get_current_object(),  # type: ignore
                            dataset_id=dataset.id,
                            query=query,
                            top_k=top_k,
                            score_threshold=score_threshold,
                            reranking_model=reranking_model,
                            all_documents=all_documents_item,
                            retrieval_method=retrieval_method,
                            exceptions=exceptions,
                            document_ids_filter=document_ids_filter,
                            allowed_document_ids_filter=allowed_document_ids_filter,
                        )
                    )
                # Use as_completed for early error propagation - cancel remaining futures on first error
                if futures:
                    for future in concurrent.futures.as_completed(futures, timeout=300):
                        try:
                            future.result()
                        except Exception:
                            for pending_future in futures:
                                if pending_future is not future:
                                    pending_future.cancel()
                            raise

            if exceptions:
                raise ValueError(";\n".join(exceptions))

            # Deduplicate documents for hybrid search to avoid duplicate chunks
            if retrieval_method == RetrievalMethod.HYBRID_SEARCH:
                if attachment_id and reranking_mode == RerankMode.WEIGHTED_SCORE:
                    all_documents.extend(all_documents_item)
                all_documents_item = self._deduplicate_documents(all_documents_item)

                if query:
                    rerank_query = query
                    query_type = QueryType.TEXT_QUERY
                elif attachment_id:
                    rerank_query = attachment_id
                    query_type = QueryType.IMAGE_QUERY
                else:
                    return
                all_documents_item, reranked = self._reranker.rerank(
                    tenant_id=str(dataset.tenant_id),
                    reranking_mode=reranking_mode,
                    reranking_model=reranking_model,
                    weights=weights,
                    dataset_document_filters={dataset.id: allowed_document_ids_filter},
                    query=rerank_query,
                    documents=all_documents_item,
                    score_threshold=score_threshold,
                    query_type=query_type,
                )
                if not reranked and score_threshold:
                    all_documents_item = self._filter_documents_by_vector_score_threshold(
                        all_documents_item, score_threshold
                    )

            all_documents.extend(all_documents_item)
