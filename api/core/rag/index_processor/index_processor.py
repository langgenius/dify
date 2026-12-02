import concurrent.futures
import datetime
import logging
import time
from collections.abc import Mapping
from typing import Any

from flask import current_app
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor_base import BaseIndexProcessor, SummaryIndexSettingDict
from core.workflow.nodes.knowledge_index.exc import KnowledgeIndexNodeError
from core.workflow.nodes.knowledge_index.protocols import IndexingResultDict, Preview, PreviewItem, QaPreview
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import IndexingStatus, SegmentStatus
from services.file_service import UploadFileCreator
from services.knowledge.indexing.locks import KnowledgeIndexingLease
from services.vector_space_admission_service import VectorSpaceAdmissionService

from .processor.paragraph_index_processor import ParagraphIndexProcessor
from .processor.parent_child_index_processor import ParentChildIndexProcessor
from .processor.qa_index_processor import QAIndexProcessor

logger = logging.getLogger(__name__)


class IndexProcessorFactory:
    """Select the processor for a document's index structure."""

    def __init__(self, index_type: str | None, *, files: UploadFileCreator | None = None):
        self._index_type = index_type
        self._files = files

    def init_index_processor(self) -> BaseIndexProcessor:
        """Create a processor for a supported index type."""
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


class IndexProcessor:
    def __init__(self, *, files: UploadFileCreator | None = None, lease: KnowledgeIndexingLease | None = None) -> None:
        self._files = files
        self._lease = lease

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
        chunks: Mapping[str, Any],
        batch: Any,
        summary_index_setting: SummaryIndexSettingDict | None = None,
        *,
        session: Session,
    ) -> IndexingResultDict:
        dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id).limit(1))
        if not dataset:
            raise KnowledgeIndexNodeError(f"Dataset {dataset_id} not found.")

        document = session.scalar(
            select(Document)
            .where(
                Document.id == document_id,
                Document.dataset_id == dataset.id,
                Document.tenant_id == dataset.tenant_id,
            )
            .limit(1)
        )
        if not document:
            raise KnowledgeIndexNodeError(f"Document {document_id} not found.")

        dataset_name_value = dataset.name
        document_name_value = document.name
        created_at_value = document.created_at
        if summary_index_setting is None:
            summary_index_setting = dataset.summary_index_setting
        index_node_ids = []

        index_processor = IndexProcessorFactory(dataset.chunk_structure, files=self._files).init_index_processor()
        if original_document_id:
            segments = session.scalars(
                select(DocumentSegment).where(
                    DocumentSegment.document_id == original_document_id,
                    DocumentSegment.dataset_id == dataset.id,
                    DocumentSegment.tenant_id == dataset.tenant_id,
                )
            ).all()
            if segments:
                index_node_ids = [segment.index_node_id for segment in segments if segment.index_node_id]

        indexing_start_at = time.perf_counter()
        # The metadata reads above must not keep a transaction open across vector I/O.
        session.commit()

        # V1 guards only first-time indexing.
        if not original_document_id:
            VectorSpaceAdmissionService().ensure_pipeline_can_be_indexed(
                dataset=dataset,
                document_id=document.id,
                chunk_structure=dataset.chunk_structure,
                chunks=chunks,
                include_summaries=bool(summary_index_setting and summary_index_setting.get("enable")),
                session=session,
            )

        if self._lease:
            self._lease.assert_owned()
        if index_node_ids:
            index_processor.clean(
                dataset, index_node_ids, with_keywords=True, delete_child_chunks=True, session=session
            )
            session.commit()
            segment_delete_stmt = delete(DocumentSegment).where(
                DocumentSegment.document_id == original_document_id,
                DocumentSegment.dataset_id == dataset.id,
                DocumentSegment.tenant_id == dataset.tenant_id,
            )
            if self._lease:
                self._lease.assert_owned()
            session.execute(segment_delete_stmt)
            session.commit()

        if self._lease:
            self._lease.assert_owned()
        index_processor.index(dataset, document, chunks, session)
        if self._lease:
            self._lease.assert_owned()
        session.commit()
        indexing_end_at = time.perf_counter()

        document.indexing_latency = indexing_end_at - indexing_start_at
        # A leased pipeline only finishes once its remaining nodes and summary dispatch have returned.
        if self._lease:
            document.indexing_status = IndexingStatus.INDEXING
        else:
            document.indexing_status = IndexingStatus.COMPLETED
            document.completed_at = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
        document.word_count = (
            session.scalar(
                select(func.sum(DocumentSegment.word_count)).where(
                    DocumentSegment.document_id == document_id,
                    DocumentSegment.dataset_id == dataset_id,
                    DocumentSegment.tenant_id == dataset.tenant_id,
                )
            )
        ) or 0
        # Update need_summary based on dataset's summary_index_setting
        document.need_summary = bool(summary_index_setting and summary_index_setting.get("enable") is True)
        session.add(document)
        # update document segment status
        session.execute(
            update(DocumentSegment)
            .where(
                DocumentSegment.document_id == document_id,
                DocumentSegment.dataset_id == dataset_id,
                DocumentSegment.tenant_id == dataset.tenant_id,
            )
            .values(
                status=SegmentStatus.COMPLETED,
                enabled=True,
                completed_at=datetime.datetime.now(datetime.UTC).replace(tzinfo=None),
            )
        )
        session.flush()

        result: IndexingResultDict = {
            "dataset_id": dataset_id,
            "dataset_name": dataset_name_value,
            "batch": batch,
            "document_id": document_id,
            "document_name": document_name_value,
            "created_at": created_at_value.timestamp(),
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
        *,
        session: Session,
    ) -> Preview:
        doc_language = None
        dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id).limit(1))
        if not dataset:
            raise KnowledgeIndexNodeError(f"Dataset {dataset_id} not found.")

        if document_id:
            document = session.scalar(
                select(Document)
                .where(
                    Document.id == document_id,
                    Document.dataset_id == dataset.id,
                    Document.tenant_id == dataset.tenant_id,
                )
                .limit(1)
            )
        else:
            document = None

        if summary_index_setting is None:
            summary_index_setting = dataset.summary_index_setting

        if document:
            doc_language = document.doc_language
        indexing_technique = dataset.indexing_technique
        tenant_id = dataset.tenant_id
        session.commit()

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
                        with session_factory.create_session() as worker_session:
                            summary, _ = ParagraphIndexProcessor.generate_summary(
                                tenant_id=tenant_id,
                                text=preview_item.content if preview_item.content is not None else "",
                                summary_index_setting=summary_index_setting,
                                document_language=doc_language,
                                session=worker_session,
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
