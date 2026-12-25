import base64
from collections.abc import Mapping, Sequence

from core.app.file_access.scope import get_current_file_access_scope
from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelInstance
from enums.knowledge import DocType, QueryType
from extensions.ext_storage import storage
from extensions.otel import trace_span
from graphon.model_runtime.entities.model_entities import ModelFeature
from graphon.model_runtime.entities.rerank_entities import MultimodalRerankInput, RerankResult
from services.knowledge.entities.document import Document
from services.knowledge.retrieval.retrieval import RerankFiles


class RerankModelRunner:
    def __init__(
        self,
        rerank_model_instance: ModelInstance,
        *,
        tenant_id: str,
        files: RerankFiles,
        dataset_document_filters: Mapping[str, Sequence[str] | None],
    ):
        self.rerank_model_instance = rerank_model_instance
        self._tenant_id = tenant_id
        self._files = files
        self._dataset_document_filters = {
            str(dataset_id): None
            if document_ids is None
            else tuple(dict.fromkeys(str(document_id) for document_id in document_ids))
            for dataset_id, document_ids in dataset_document_filters.items()
        }

    def _resolve_multimodal_file_keys(
        self, *, query_file_id: str | None, candidate_attachment_ids: set[str]
    ) -> tuple[str | None, dict[str, str]]:
        return self._files.rerank_file_keys(
            tenant_id=self._tenant_id,
            query_file_id=query_file_id,
            scope=get_current_file_access_scope(),
            attachment_ids=tuple(candidate_attachment_ids),
            dataset_document_filters=self._dataset_document_filters,
        )

    @trace_span()
    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_RETRIEVAL)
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
        is_support_vision = self._check_model_support_vision()
        if not is_support_vision:
            if query_type == QueryType.TEXT_QUERY:
                rerank_result, unique_documents = self.fetch_text_rerank(query, documents, score_threshold, top_n)
            else:
                return documents
        else:
            rerank_result, unique_documents = self.fetch_multimodal_rerank(
                query, documents, score_threshold, top_n, query_type
            )

        rerank_documents = []
        for result in rerank_result.docs:
            if score_threshold is None or result.score >= score_threshold:
                representative = unique_documents[result.index]
                for source_document in self._source_documents(representative, documents):
                    rerank_document = source_document.model_copy(
                        deep=True,
                        update={
                            "page_content": result.text,
                            "metadata": {**source_document.metadata, "score": result.score},
                        },
                    )
                    rerank_documents.append(rerank_document)

        rerank_documents.sort(key=lambda x: x.metadata.get("score", 0.0), reverse=True)
        return rerank_documents[:top_n] if top_n else rerank_documents

    @staticmethod
    def _source_dataset_id(document: Document) -> str | None:
        source_dataset_id = document.metadata.get("_retrieval_source_dataset_id")
        if source_dataset_id is None:
            source_dataset_id = document.metadata.get("dataset_id")
        return str(source_dataset_id) if source_dataset_id is not None else None

    @classmethod
    def _source_documents(cls, representative: Document, documents: Sequence[Document]) -> list[Document]:
        if representative.provider != "dify" or not representative.metadata.get("doc_id"):
            return [representative]

        doc_id = str(representative.metadata["doc_id"])
        is_shared_attachment = representative.metadata.get("doc_type") == DocType.IMAGE
        source_documents: list[Document] = []
        source_dataset_ids: set[str | None] = set()
        for document in documents:
            if (
                document.provider != "dify"
                or str(document.metadata.get("doc_id")) != doc_id
                or (document.metadata.get("doc_type") == DocType.IMAGE) != is_shared_attachment
            ):
                continue
            source_dataset_id = cls._source_dataset_id(document)
            if not is_shared_attachment and source_dataset_id != cls._source_dataset_id(representative):
                continue
            if source_dataset_id in source_dataset_ids:
                continue
            source_dataset_ids.add(source_dataset_id)
            source_documents.append(document)
        return source_documents

    def _check_model_support_vision(self) -> bool:
        """Check capabilities on the model instance already resolved for this run."""
        model_schema = self.rerank_model_instance.get_model_schema()
        return ModelFeature.VISION in (model_schema.features or [])

    def fetch_text_rerank(
        self,
        query: str,
        documents: list[Document],
        score_threshold: float | None = None,
        top_n: int | None = None,
    ) -> tuple[RerankResult, list[Document]]:
        """
        Fetch text rerank
        :param query: search query
        :param documents: documents for reranking
        :param score_threshold: score threshold
        :param top_n: top n
        :return:
        """
        docs = []
        document_identities: set[tuple[str | None, str]] = set()
        unique_documents = []
        for document in documents:
            if document.provider == "dify" and document.metadata.get("doc_id"):
                if not document.metadata.get("doc_type") or document.metadata.get("doc_type") == DocType.TEXT:
                    identity = (self._source_dataset_id(document), str(document.metadata["doc_id"]))
                    if identity in document_identities:
                        continue
                    document_identities.add(identity)
                    docs.append(document.page_content)
                    unique_documents.append(document)
            elif document.provider == "external":
                if document not in unique_documents:
                    docs.append(document.page_content)
                    unique_documents.append(document)

        rerank_result = self.rerank_model_instance.invoke_rerank(
            query=query, docs=docs, score_threshold=score_threshold, top_n=top_n
        )
        return rerank_result, unique_documents

    def fetch_multimodal_rerank(
        self,
        query: str,
        documents: list[Document],
        score_threshold: float | None = None,
        top_n: int | None = None,
        query_type: QueryType = QueryType.TEXT_QUERY,
    ) -> tuple[RerankResult, list[Document]]:
        """
        Score a mixed candidate list with a vision-capable reranker.

        A text query needs no query upload. Only images in the caller's retrieval
        scope may be loaded. Without an eligible image, keep the text-only path.
        :param query: search query
        :param documents: documents for reranking
        :param score_threshold: score threshold
        :param top_n: top n
        :param query_type: query type
        :return: rerank result
        """
        if query_type not in (QueryType.TEXT_QUERY, QueryType.IMAGE_QUERY):
            raise ValueError(f"Query type {query_type} is not supported")

        candidate_attachment_ids = {
            str(document.metadata["doc_id"])
            for document in documents
            if document.provider == "dify"
            and document.metadata is not None
            and document.metadata.get("doc_type") == DocType.IMAGE
            and document.metadata.get("doc_id")
        }
        if query_type == QueryType.TEXT_QUERY and not candidate_attachment_ids:
            return self.fetch_text_rerank(query, documents, score_threshold, top_n)
        query_file_key, candidate_file_keys = self._resolve_multimodal_file_keys(
            query_file_id=query if query_type == QueryType.IMAGE_QUERY else None,
            candidate_attachment_ids=candidate_attachment_ids,
        )
        if query_type == QueryType.TEXT_QUERY and not candidate_file_keys:
            return self.fetch_text_rerank(query, documents, score_threshold, top_n)

        docs: list[MultimodalRerankInput] = []
        document_identities: set[tuple[str | None, str]] = set()
        unique_documents = []
        for document in documents:
            if document.provider == "dify" and document.metadata.get("doc_id"):
                if document.metadata.get("doc_type") == DocType.IMAGE:
                    identity = (None, str(document.metadata["doc_id"]))
                    file_key = candidate_file_keys.get(str(document.metadata["doc_id"]))
                    if file_key is None:
                        continue
                    if identity in document_identities:
                        continue
                    blob = storage.load_once(file_key)
                    document_file_base64 = base64.b64encode(blob).decode()
                    docs.append(
                        MultimodalRerankInput(
                            content=document_file_base64,
                            content_type=document.metadata["doc_type"],
                        )
                    )
                else:
                    identity = (self._source_dataset_id(document), str(document.metadata["doc_id"]))
                    if identity in document_identities:
                        continue
                    docs.append(
                        MultimodalRerankInput(
                            content=document.page_content,
                            content_type=document.metadata.get("doc_type") or DocType.TEXT,
                        )
                    )
                document_identities.add(identity)
                unique_documents.append(document)
            elif document.provider == "external":
                if document not in unique_documents:
                    docs.append(
                        MultimodalRerankInput(
                            content=document.page_content,
                            content_type=document.metadata.get("doc_type") or DocType.TEXT,
                        )
                    )
                    unique_documents.append(document)

        if query_type == QueryType.TEXT_QUERY:
            query_input = MultimodalRerankInput(content=query, content_type=DocType.TEXT)
        else:
            if query_file_key is None:
                raise ValueError(f"Upload file not found for query: {query}")
            blob = storage.load_once(query_file_key)
            file_query = base64.b64encode(blob).decode()
            query_input = MultimodalRerankInput(
                content=file_query,
                content_type=DocType.IMAGE,
            )
        rerank_result = self.rerank_model_instance.invoke_multimodal_rerank(
            query=query_input, docs=docs, score_threshold=score_threshold, top_n=top_n
        )
        return rerank_result, unique_documents
