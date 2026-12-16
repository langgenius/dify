import base64
from collections.abc import Mapping, Sequence
from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelInstance, ModelManager
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.query_type import QueryType
from core.rag.models.document import Document
from core.rag.rerank.rerank_base import BaseRerankRunner
from extensions.ext_storage import storage
from extensions.otel import trace_span
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.rerank_entities import MultimodalRerankInput, RerankResult
from models.model import UploadFile
from repositories.retrieval_source_repository import get_authorized_retrieval_attachment_file_keys


class RerankModelRunner(BaseRerankRunner):
    _session: Session

    def __init__(
        self,
        rerank_model_instance: ModelInstance,
        *,
        session: Session,
        dataset_document_filters: Mapping[str, Sequence[str] | None] | None = None,
    ):
        self.rerank_model_instance = rerank_model_instance
        self._session = session
        self._dataset_document_filters = dataset_document_filters or {}

    @override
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
        model_manager = ModelManager.for_tenant(
            tenant_id=self.rerank_model_instance.provider_model_bundle.configuration.tenant_id
        )
        is_support_vision = model_manager.check_model_support_vision(
            tenant_id=self.rerank_model_instance.provider_model_bundle.configuration.tenant_id,
            provider=self.rerank_model_instance.provider,
            model=self.rerank_model_instance.model_name,
            model_type=ModelType.RERANK,
        )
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
                # format document
                rerank_document = Document(
                    page_content=result.text,
                    metadata=unique_documents[result.index].metadata,
                    provider=unique_documents[result.index].provider,
                )
                if rerank_document.metadata is not None:
                    rerank_document.metadata["score"] = result.score
                    rerank_documents.append(rerank_document)

        rerank_documents.sort(key=lambda x: x.metadata.get("score", 0.0), reverse=True)
        return rerank_documents[:top_n] if top_n else rerank_documents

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
        doc_ids = set()
        unique_documents = []
        for document in documents:
            if (
                document.provider == "dify"
                and document.metadata.get("doc_id")
                and document.metadata["doc_id"] not in doc_ids
            ):
                if not document.metadata.get("doc_type") or document.metadata.get("doc_type") == DocType.TEXT:
                    doc_ids.add(document.metadata["doc_id"])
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
        """Rank a text or image query against the caller's eligible retrieval candidates.

        Text queries fall back to text reranking when no image is in scope.
        Keep model inputs and source documents aligned after filtering and deduplication.
        """
        if query_type not in (QueryType.TEXT_QUERY, QueryType.IMAGE_QUERY):
            raise ValueError(f"Query type {query_type} is not supported")

        attachment_ids = {
            str(doc.metadata["doc_id"])
            for doc in documents
            if doc.provider == "dify" and doc.metadata.get("doc_type") == DocType.IMAGE and doc.metadata.get("doc_id")
        }
        if query_type == QueryType.TEXT_QUERY and not attachment_ids:
            return self.fetch_text_rerank(query, documents, score_threshold, top_n)

        tenant_id = self.rerank_model_instance.provider_model_bundle.configuration.tenant_id
        image_keys = get_authorized_retrieval_attachment_file_keys(
            tenant_id=tenant_id,
            attachment_ids=tuple(attachment_ids),
            dataset_document_filters=self._dataset_document_filters,
            session=self._session,
        )
        if query_type == QueryType.TEXT_QUERY:
            if not image_keys:
                return self.fetch_text_rerank(query, documents, score_threshold, top_n)
            query_input = MultimodalRerankInput(content=query, content_type=DocType.TEXT)
        else:
            # File access imports app configuration, which imports the reranker factory.
            from core.app.file_access import DatabaseFileAccessController

            stmt = select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id == query)
            upload_file = self._session.scalar(DatabaseFileAccessController().apply_upload_file_filters(stmt))
            if not upload_file:
                raise ValueError(f"Upload file not found for query: {query}")
            query_input = MultimodalRerankInput(
                content=base64.b64encode(storage.load_once(upload_file.key)).decode(),
                content_type=DocType.IMAGE,
            )

        docs: list[MultimodalRerankInput] = []
        doc_ids = set()
        unique_documents: list[Document] = []
        for document in documents:
            doc_id = document.metadata.get("doc_id")
            doc_type = document.metadata.get("doc_type") or DocType.TEXT
            if (
                document.provider == "dify"
                and doc_id
                and doc_id not in doc_ids
                and (doc_type != DocType.IMAGE or doc_id in image_keys)
            ):
                content = document.page_content
                if doc_type == DocType.IMAGE:
                    content = base64.b64encode(storage.load_once(image_keys[doc_id])).decode()
                doc_ids.add(doc_id)
                docs.append(MultimodalRerankInput(content=content, content_type=doc_type))
                unique_documents.append(document)
            elif document.provider == "external" and document not in unique_documents:
                docs.append(MultimodalRerankInput(content=document.page_content, content_type=doc_type))
                unique_documents.append(document)

        rerank_result = self.rerank_model_instance.invoke_multimodal_rerank(
            query=query_input, docs=docs, score_threshold=score_threshold, top_n=top_n
        )
        return rerank_result, unique_documents
