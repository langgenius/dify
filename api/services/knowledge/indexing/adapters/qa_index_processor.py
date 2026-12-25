"""Question-and-answer index processor."""

import logging
import re
import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypedDict, override

from flask import Flask
from flask.globals import app_ctx

from core.app.apps.exc import ModerationInvocationError
from core.entities.knowledge_entities import PreviewDetail
from core.llm_generator.llm_generator import LLMGenerator
from core.tools.utils.text_processing_utils import remove_leading_symbols
from enums.knowledge import IndexStructureType, IndexTechniqueType
from libs import helper
from models.account import Account
from models.dataset import Dataset
from models.dataset import Document as DatasetDocument
from services.extraction.images import IndexFiles
from services.knowledge.embedding.token_counter import calculate_segment_token_counts
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import AttachmentDocument, Document, QAStructureChunk
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.processing import Rule
from services.knowledge.indexing.adapters.index_processor_base import (
    BaseIndexProcessor,
    IndexMaintenance,
    PipelineSegments,
    PreviewFiles,
)
from services.knowledge.indexing.cleaning import CleanProcessor
from services.knowledge.indexing.contracts import IndexDataset

logger = logging.getLogger(__name__)


class QAFormatPreviewDict(TypedDict):
    chunk_structure: str
    qa_preview: list[dict[str, Any]]
    total_segments: int


class QAIndexProcessor(BaseIndexProcessor):
    @override
    def transform(
        self,
        documents: list[Document],
        current_user: Account | None = None,
        *,
        process_rule: Mapping[str, object],
        tenant_id: str,
        on_upload_file_created: Callable[[str], None],
        uploads: IndexFiles,
        doc_language: str = "English",
        preview: bool = False,
    ) -> list[Document]:
        """Generate QA chunks in source order, propagating moderation failures from preview and bounded workers.

        No partial result is returned after a failed moderation check. Ordinary
        generation failures retain the formatter's existing best-effort behavior.
        """
        if not process_rule:
            raise ValueError("No process rule found.")
        mode = process_rule.get("mode")
        if not isinstance(mode, str):
            raise ValueError("Invalid process rule mode.")
        if not process_rule.get("rules"):
            raise ValueError("No rules found in process rule.")
        rules = Rule.model_validate(process_rule.get("rules"))
        splitter = self._get_splitter(
            processing_rule_mode=mode,
            max_tokens=rules.segmentation.max_tokens if rules.segmentation else 0,
            chunk_overlap=rules.segmentation.chunk_overlap if rules.segmentation else 0,
            separator=rules.segmentation.separator if rules.segmentation else "",
        )

        # Split the text documents into nodes.
        all_documents: list[Document] = []
        all_qa_documents: list[Document] = []
        for document in documents:
            # document clean
            document_text = CleanProcessor.clean(document.page_content, dict(process_rule))
            document.page_content = document_text

            # parse document to nodes
            document_nodes = splitter.split_documents([document])
            split_documents = []
            for document_node in document_nodes:
                if document_node.page_content.strip():
                    doc_id = str(uuid.uuid4())
                    hash = helper.generate_text_hash(document_node.page_content)
                    if document_node.metadata is not None:
                        document_node.metadata["doc_id"] = doc_id
                        document_node.metadata["doc_hash"] = hash
                    # delete Splitter character
                    page_content = document_node.page_content
                    document_node.page_content = remove_leading_symbols(page_content)
                    split_documents.append(document_node)
            all_documents.extend(split_documents)
        if not isinstance(tenant_id, str) or not tenant_id:
            raise ValueError("tenant_id is required for QA generation")
        flask_app = app_ctx.app
        if preview:
            self._format_qa_document(
                flask_app,
                tenant_id,
                all_documents[0],
                all_qa_documents,
                doc_language,
            )
        else:
            with ThreadPoolExecutor(max_workers=10) as executor:
                for start in range(0, len(all_documents), 10):
                    batch = all_documents[start : start + 10]
                    batch_results: list[list[Document]] = [[] for _ in batch]
                    futures = [
                        executor.submit(
                            self._format_qa_document,
                            flask_app,
                            tenant_id,
                            document,
                            chunk_results,
                            doc_language,
                        )
                        for document, chunk_results in zip(batch, batch_results, strict=True)
                    ]
                    for future, chunk_results in zip(futures, batch_results, strict=True):
                        future.result()
                        all_qa_documents.extend(chunk_results)
        return all_qa_documents

    @override
    def load(
        self,
        dataset: Dataset | IndexDataset,
        documents: list[Document],
        multimodal_documents: list[AttachmentDocument] | None = None,
        with_keywords: bool = True,
        *,
        upload_file_keys: dict[str, str] | None = None,
        maintenance: IndexMaintenance,
    ) -> str | None:
        if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            vector = maintenance.vector(dataset)
            vector.create(documents)
            if multimodal_documents and dataset.is_multimodal:
                vector.create_multimodal(multimodal_documents, upload_file_keys=upload_file_keys)
            return vector.initial_index_struct
        return None

    @override
    def _clean(
        self,
        dataset: Dataset | IndexDataset,
        node_ids: list[str] | None,
        with_keywords: bool = True,
        *,
        maintenance: IndexMaintenance,
        delete_child_chunks: bool = False,
        precomputed_child_node_ids: list[str] | None = None,
    ) -> None:
        vector = maintenance.vector(dataset)
        if node_ids is not None:
            vector.delete_by_ids(node_ids)
        else:
            vector.delete()

    @override
    def index(
        self,
        dataset: Dataset,
        document: DatasetDocument,
        chunks: Any,
        store: PipelineSegments,
        *,
        uploads: IndexFiles,
        replace_existing: bool = False,
    ) -> None:
        qa_chunks = QAStructureChunk.model_validate(chunks)
        documents = []
        for qa_chunk in qa_chunks.qa_chunks:
            metadata = {
                "dataset_id": dataset.id,
                "document_id": document.id,
                "doc_id": str(uuid.uuid4()),
                "doc_hash": helper.generate_text_hash(qa_chunk.question),
                "answer": qa_chunk.answer,
            }
            doc = Document(page_content=qa_chunk.question, metadata=metadata)
            documents.append(doc)
        if replace_existing and not documents:
            raise ValueError("Cannot replace a document with empty chunks")
        if documents:
            token_counts = calculate_segment_token_counts(dataset=dataset, documents=documents)
            store.save_pipeline_chunks(
                dataset, document, chunks=documents, token_counts=token_counts, replace_existing=replace_existing
            )
            if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                vector = Vector(dataset, vector_type=store.vector_route(dataset))
                vector.create(documents)
            else:
                raise ValueError("Indexing technique must be high quality.")

    @override
    def format_preview(self, chunks: Any) -> QAFormatPreviewDict:
        qa_chunks = QAStructureChunk.model_validate(chunks)
        preview = []
        for qa_chunk in qa_chunks.qa_chunks:
            preview.append({"question": qa_chunk.question, "answer": qa_chunk.answer})
        result: QAFormatPreviewDict = {
            "chunk_structure": IndexStructureType.QA_INDEX,
            "qa_preview": preview,
            "total_segments": len(qa_chunks.qa_chunks),
        }
        return result

    @override
    def generate_summary_preview(
        self,
        tenant_id: str,
        preview_texts: list[PreviewDetail],
        summary_index_setting: SummaryIndexSettingDict,
        doc_language: str | None = None,
        *,
        files: PreviewFiles,
    ) -> list[PreviewDetail]:
        """
        QA model doesn't generate summaries, so this method returns preview_texts unchanged.

        Note: QA model uses question-answer pairs, which don't require summary generation.
        """
        # QA model doesn't generate summaries, return as-is
        return preview_texts

    def _format_qa_document(self, flask_app: Flask, tenant_id: str, document_node, all_qa_documents, document_language):
        """Append generated QA chunks; moderation errors propagate instead of becoming empty chunks."""
        format_documents = []
        if document_node.page_content is None or not document_node.page_content.strip():
            return
        with flask_app.app_context():
            try:
                # qa model document
                response = LLMGenerator.generate_qa_document(tenant_id, document_node.page_content, document_language)
                document_qa_list = self._format_split_text(response)
                qa_documents = []
                for result in document_qa_list:
                    qa_document = Document(page_content=result["question"], metadata=document_node.metadata.copy())
                    if qa_document.metadata is not None:
                        doc_id = str(uuid.uuid4())
                        hash = helper.generate_text_hash(result["question"])
                        qa_document.metadata["answer"] = result["answer"]
                        qa_document.metadata["doc_id"] = doc_id
                        qa_document.metadata["doc_hash"] = hash
                    qa_documents.append(qa_document)
                format_documents.extend(qa_documents)
            except ModerationInvocationError:
                raise
            except Exception:
                logger.exception("Failed to format qa document")

            all_qa_documents.extend(format_documents)

    def _format_split_text(self, text):
        regex = r"Q\d+:\s*(.*?)\s*A\d+:\s*([\s\S]*?)(?=Q\d+:|$)"
        matches = re.findall(regex, text, re.UNICODE)

        return [{"question": q, "answer": re.sub(r"\n\s*", "\n", a.strip())} for q, a in matches if q and a]
