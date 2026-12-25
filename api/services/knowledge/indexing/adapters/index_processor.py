import concurrent.futures
import logging
import time
from collections.abc import Sequence
from typing import Any, Protocol

from flask import current_app

from core.workflow.nodes.knowledge_index.exc import KnowledgeIndexNodeError
from core.workflow.nodes.knowledge_index.protocols import (
    IndexChunks,
    IndexingResultDict,
    Preview,
    PreviewItem,
    QaPreview,
)
from enums.knowledge import IndexStructureType, IndexTechniqueType
from models.dataset import Dataset, Document
from services.extraction.images import IndexFiles
from services.file_service import UploadFileCreator
from services.knowledge.entities.document import Document as Chunk
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.adapters.cleanup import delete_index_entries
from services.knowledge.indexing.adapters.index_processor_base import (
    BaseIndexProcessor,
    IndexMaintenance,
    PipelineSegments,
)
from services.knowledge.indexing.contracts import IndexDataset
from services.vector_space_admission_service import VectorSpaceAdmissionService

from .paragraph_index_processor import ParagraphIndexProcessor
from .parent_child_index_processor import ParentChildIndexProcessor
from .qa_index_processor import QAIndexProcessor

logger = logging.getLogger(__name__)


class IndexProcessorFactory:
    """Select the processor for a document's index structure."""

    def __init__(self, index_type: str | None, *, files: UploadFileCreator | None = None):
        self._index_type = index_type
        self._files = files

    def init_index_processor(self) -> BaseIndexProcessor:
        """Select a processor or raise for an unsupported form. Vector creation stays lazy until load."""
        if not self._index_type:
            raise ValueError("Index type must be specified.")

        if self._index_type == IndexStructureType.PARAGRAPH_INDEX:
            return ParagraphIndexProcessor(files=self._files)
        elif self._index_type == IndexStructureType.QA_INDEX:
            return QAIndexProcessor(files=self._files)
        elif self._index_type == IndexStructureType.PARENT_CHILD_INDEX:
            return ParentChildIndexProcessor(files=self._files)
        else:
            raise ValueError(f"Index type {self._index_type} is not supported.")


class DatasetIndexAdapter:
    """Bind the processor before a worker claims documents. Provider I/O stays lazy."""

    def __init__(self, form: str, *, maintenance: IndexMaintenance) -> None:
        """Resolve a supported form or fail before any status changes."""
        self._processor = IndexProcessorFactory(form).init_index_processor()
        self._maintenance = maintenance

    def clean(self, dataset: IndexDataset, *, with_keywords: bool) -> None:
        """Delete the whole index without removing persisted children. Propagate provider errors."""
        self._processor.clean(
            dataset, None, with_keywords=with_keywords, delete_child_chunks=False, maintenance=self._maintenance
        )

    def load(
        self, dataset: IndexDataset, chunks: list[Chunk], *, upload_keys: dict[str, str], include_attachments: bool
    ) -> str | None:
        """Index materialized chunks, returning any newly initialized index structure to the worker."""
        return self._processor.load(
            dataset,
            chunks,
            with_keywords=False,
            maintenance=self._maintenance,
            multimodal_documents=[item for chunk in chunks for item in chunk.attachments or ()]
            if include_attachments
            else None,
            upload_file_keys=upload_keys,
        )


class PipelineDocuments(Protocol):
    def pipeline_inputs(
        self, dataset_id: str, document_id: str, original_document_id: str = ""
    ) -> tuple[Dataset | None, Document | None, list[str]]: ...
    def pipeline_child_ids(self, dataset: Dataset, node_ids: Sequence[str]) -> list[str]: ...
    def remove_pipeline_segments(self, ref: DocumentRef, *, child_ids: Sequence[str]) -> None: ...
    def complete_pipeline_index(
        self, ref: DocumentRef, *, latency: float, need_summary: bool, initial_index_struct: str | None
    ) -> None: ...


class IndexProcessor:
    def __init__(
        self,
        *,
        documents: PipelineDocuments,
        segments: PipelineSegments,
        admission: VectorSpaceAdmissionService,
        uploads: IndexFiles,
        files: UploadFileCreator | None = None,
    ) -> None:
        self._documents = documents
        self._segments = segments
        self._admission = admission
        self._uploads = uploads
        self._files = files

    def format_preview(self, chunk_structure: str, chunks: Any) -> Preview:
        index_processor = IndexProcessorFactory(chunk_structure, files=self._files).init_index_processor()
        preview = index_processor.format_preview(chunks)
        data = Preview(
            chunk_structure=preview["chunk_structure"],
            total_segments=preview["total_segments"],
            preview=[],
            parent_mode=None,
            qa_preview=[],
        )
        if "parent_mode" in preview:
            data.parent_mode = preview["parent_mode"]

        # Different index processors return different preview shapes:
        # - paragraph/parent-child processors: {"preview": [...]}
        # - QA processor: {"qa_preview": [...]} (no "preview" key)
        for item in preview.get("preview", []):
            if "content" in item and "child_chunks" in item:
                data.preview.append(
                    PreviewItem(content=item["content"], child_chunks=item["child_chunks"], summary=None)
                )
            elif "question" in item and "answer" in item:
                data.qa_preview.append(QaPreview(question=item["question"], answer=item["answer"]))
            elif "content" in item:
                data.preview.append(PreviewItem(content=item["content"], child_chunks=None, summary=None))

        for item in preview.get("qa_preview", []):
            if "question" in item and "answer" in item:
                data.qa_preview.append(QaPreview(question=item["question"], answer=item["answer"]))
        return data

    def index_and_clean(
        self,
        dataset_id: str,
        document_id: str,
        original_document_id: str,
        chunks: IndexChunks,
        batch: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
    ) -> IndexingResultDict:
        dataset, document, index_node_ids = self._documents.pipeline_inputs(
            dataset_id, document_id, original_document_id
        )
        if dataset is None:
            raise KnowledgeIndexNodeError(f"Dataset {dataset_id} not found.")
        if document is None:
            raise KnowledgeIndexNodeError(f"Document {document_id} not found.")

        scope = DatasetRef(dataset.tenant_id, dataset.id)
        document_name, created_at = document.name, document.created_at
        if summary_index_setting is None:
            summary_index_setting = dataset.summary_index_setting
        index_processor = IndexProcessorFactory(dataset.chunk_structure, files=self._files).init_index_processor()
        indexing_start_at = time.perf_counter()
        if not original_document_id:
            self._admission.ensure_pipeline_can_be_indexed(
                dataset=dataset,
                document_id=document.id,
                chunk_structure=dataset.chunk_structure,
                chunks=chunks,
                include_summaries=bool(summary_index_setting and summary_index_setting.get("enable")),
                vector_route=self._segments.vector_route,
            )
        high_quality = dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY
        hierarchical = dataset.chunk_structure == IndexStructureType.PARENT_CHILD_INDEX
        child_ids = (
            self._documents.pipeline_child_ids(dataset, index_node_ids)
            if index_node_ids and hierarchical and high_quality
            else []
        )
        initializing = not dataset.index_struct
        index_processor.index(
            dataset,
            document,
            chunks,
            self._segments,
            uploads=self._uploads,
            replace_existing=original_document_id == document_id,
        )
        # Retain the old index until the replacement passed validation and was published.
        if index_node_ids:
            delete_index_entries(
                IndexDataset.model_validate(dataset),
                vector_node_ids=child_ids if hierarchical else index_node_ids,
                vector_type=self._segments.vector_route(dataset) if high_quality else None,
                keyword_node_ids=[] if hierarchical else index_node_ids,
                store=self._segments,
            )

            if original_document_id != document_id:
                self._documents.remove_pipeline_segments(scope.document(original_document_id), child_ids=child_ids)

        self._documents.complete_pipeline_index(
            scope.document(document_id),
            initial_index_struct=dataset.index_struct if initializing else None,
            latency=time.perf_counter() - indexing_start_at,
            need_summary=bool(summary_index_setting and summary_index_setting.get("enable") is True),
        )

        result: IndexingResultDict = {
            "dataset_id": dataset_id,
            "dataset_name": dataset.name,
            "batch": batch,
            "document_id": document_id,
            "document_name": document_name,
            "created_at": created_at.timestamp(),
            "display_status": "completed",
        }
        return result

    def get_preview_output(
        self,
        chunks: Any,
        dataset_id: str,
        document_id: str,
        chunk_structure: str,
        summary_index_setting: SummaryIndexSettingDict | None,
    ) -> Preview:
        dataset, document, _ = self._documents.pipeline_inputs(dataset_id, document_id)
        if dataset is None:
            raise KnowledgeIndexNodeError(f"Dataset {dataset_id} not found.")
        if summary_index_setting is None:
            summary_index_setting = dataset.summary_index_setting

        doc_language = document.doc_language if document else None
        indexing_technique = dataset.indexing_technique
        tenant_id = dataset.tenant_id
        preview_output = self.format_preview(chunk_structure, chunks)
        if indexing_technique != IndexTechniqueType.HIGH_QUALITY:
            return preview_output

        if not summary_index_setting or not summary_index_setting.get("enable"):
            return preview_output

        if preview_output.preview is not None:
            chunk_count = len(preview_output.preview)
            logger.info(
                "Generating summaries for %s chunks in preview mode (dataset: %s)",
                chunk_count,
                dataset_id,
            )

            flask_app = None
            try:
                flask_app = current_app._get_current_object()  # type: ignore
            except RuntimeError:
                logger.warning("No Flask application context available, summary generation may fail")

            def generate_summary_for_chunk(preview_item: PreviewItem) -> None:
                """Generate summary for a single chunk."""
                if flask_app:
                    with flask_app.app_context():
                        summary, _ = ParagraphIndexProcessor.generate_summary(
                            tenant_id=tenant_id,
                            text=preview_item.content if preview_item.content is not None else "",
                            summary_index_setting=summary_index_setting,
                            document_language=doc_language,
                            files=self._uploads,
                        )
                        if summary:
                            preview_item.summary = summary

            # Generate summaries concurrently using ThreadPoolExecutor
            # Set a reasonable timeout to prevent hanging (60 seconds per chunk, max 5 minutes total)
            timeout_seconds = min(300, 60 * len(preview_output.preview))
            errors: list[Exception] = []

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(preview_output.preview))) as executor:
                futures = [
                    executor.submit(generate_summary_for_chunk, preview_item) for preview_item in preview_output.preview
                ]
                # Wait for all tasks to complete with timeout
                done, not_done = concurrent.futures.wait(futures, timeout=timeout_seconds)

                # Cancel tasks that didn't complete in time
                if not_done:
                    timeout_error_msg = (
                        f"Summary generation timeout: {len(not_done)} chunks did not complete within {timeout_seconds}s"
                    )
                    logger.warning("%s. Cancelling remaining tasks...", timeout_error_msg)
                    # In preview mode, timeout is also an error
                    errors.append(TimeoutError(timeout_error_msg))
                    for future in not_done:
                        future.cancel()
                    # Wait a bit for cancellation to take effect
                    concurrent.futures.wait(not_done, timeout=5)

                # Collect exceptions from completed futures
                for future in done:
                    try:
                        future.result()  # This will raise any exception that occurred
                    except Exception as e:
                        logger.exception("Error in summary generation future")
                        errors.append(e)

            # In preview mode, if there are any errors, fail the request
            if errors:
                error_messages = [str(e) for e in errors]
                error_summary = (
                    f"Failed to generate summaries for {len(errors)} chunk(s). "
                    f"Errors: {'; '.join(error_messages[:3])}"  # Show first 3 errors
                )
                if len(errors) > 3:
                    error_summary += f" (and {len(errors) - 3} more)"
                logger.error("Summary generation failed in preview mode: %s", error_summary)
                raise KnowledgeIndexNodeError(error_summary)

            completed_count = sum(1 for item in preview_output.preview if item.summary is not None)
            logger.info(
                "Completed summary generation for preview chunks: %s/%s succeeded",
                completed_count,
                len(preview_output.preview),
            )
        return preview_output
