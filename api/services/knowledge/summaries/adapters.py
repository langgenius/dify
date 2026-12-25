"""Adapters for existing ORM-based summary callers and indexing infrastructure."""

import logging
from collections.abc import Callable
from dataclasses import replace

from configs import dify_config
from core.app.apps.exc import ModerationInvocationError
from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from core.workflow.file_reference import build_file_reference
from enums.knowledge import DocType, IndexTechniqueType
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.model_runtime.entities.model_entities import ModelType
from models.dataset import Dataset, DocumentSegment, DocumentSegmentSummary
from models.dataset import Document as DatasetDocument
from services.knowledge.embedding.vector import Vector, VectorRuntime
from services.knowledge.entities.document import Document
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import DatasetRef, SegmentRef
from services.knowledge.summaries.application import SummaryIndexService, SummaryPersistence
from services.knowledge.summaries.contracts import (
    SummaryDataset,
    SummaryDocument,
    SummarySegment,
    SummarySnapshot,
    SummaryVectorInput,
    SummaryVectorResult,
)

logger = logging.getLogger(__name__)


def _delete_summary_vectors(
    dataset: SummaryDataset, node_ids: list[str], *, vector_type: str, runtime: VectorRuntime | None
) -> None:
    Vector(dataset, vector_type=vector_type, runtime=runtime).delete_by_ids(node_ids)


class SummaryIndexAdapter:
    """Adapt index inputs to independent generation and vector publication attempts."""

    def __init__(
        self,
        *,
        store: SummaryPersistence,
        runtime: VectorRuntime | None = None,
        service_for: Callable[[Dataset | SummaryDataset, Callable[[], Vector]], SummaryIndexService],
    ) -> None:
        self._store = store
        self._service_for = service_for
        self._runtime = runtime

    def generate_document(self, dataset_id: str, document_id: str, segment_ids: list[str] | None) -> int:
        target = self._store.task_target(dataset_id, document_id)
        if target is None:
            return 0
        config, document = target
        if document is None or not config.summary_index_setting:
            return 0
        try:
            return len(
                self.generate_summaries_for_document(
                    dataset=config,
                    document=document,
                    summary_index_setting=config.summary_index_setting,
                    segment_ids=segment_ids or None,
                )
            )
        except Exception as error:
            if segment_ids:
                self._store.record_task_error(
                    DatasetRef(config.tenant_id, dataset_id).document(document_id),
                    segment_ids,
                    f"Summary generation failed: {error}",
                )
            raise

    def regenerate(
        self,
        dataset_id: str,
        *,
        vectors_only: bool,
    ) -> int:
        target = self._store.task_target(dataset_id)
        if target is None:
            return 0
        config, _ = target
        if config.indexing_technique != IndexTechniqueType.HIGH_QUALITY:
            return 0
        setting = config.summary_index_setting or {}
        if not vectors_only and not setting.get("enable"):
            return 0
        dataset = config
        ref = DatasetRef(config.tenant_id, config.id)
        count = 0
        for segment, command in self._store.regeneration_inputs(ref, vectors_only=vectors_only):
            try:
                if vectors_only:
                    published = self._publish(command)
                else:
                    published = self.generate_and_vectorize_summary(
                        segment, dataset, setting, expected=command.snapshot
                    )
                count += int(published is not None)
            except Exception:
                logger.exception("Failed to regenerate summary for segment %s", segment.id)
        return count

    @staticmethod
    def _ref(segment: DocumentSegment | SummarySegment, dataset: Dataset | SummaryDataset) -> SegmentRef:
        if segment.tenant_id != dataset.tenant_id or segment.dataset_id != dataset.id:
            raise ValueError("Segment does not belong to the dataset")
        return DatasetRef(dataset.tenant_id, dataset.id).document(segment.document_id).segment(segment.id)

    def _vector_target(self, ref: DatasetRef) -> tuple[SummaryDataset, str]:
        return self._store.vector_target(
            ref,
            vector_store=dify_config.VECTOR_STORE,
            whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
        )

    def _summary_images(self, segment_ref: SegmentRef) -> list[File]:
        return [
            File(
                file_id=file.id,
                filename=file.name,
                extension=f".{file.extension}",
                mime_type=file.mime_type,
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                remote_url=file.source_url,
                reference=build_file_reference(record_id=file.id),
                size=file.size,
                storage_key=file.storage_key,
            )
            for file in self._store.get_summary_image_files(segment_ref)
        ]

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def generate_summary_for_segment(
        self,
        segment: DocumentSegment | SummarySegment,
        dataset: Dataset | SummaryDataset,
        summary_index_setting: SummaryIndexSettingDict,
    ) -> tuple[str, LLMUsage]:
        from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor

        ref = self._ref(segment, dataset)
        content, usage = ParagraphIndexProcessor.generate_summary_from_inputs(
            dataset.tenant_id,
            segment.content,
            summary_index_setting,
            document_language=self._store.language(ref.document),
            image_loader=lambda: self._summary_images(ref),
        )
        if not content:
            raise ValueError("Generated summary is empty")
        return content, usage

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def vectorize_summary(
        self,
        summary_record: DocumentSegmentSummary | SummarySnapshot,
        segment: DocumentSegment | SummarySegment,
        dataset: Dataset | SummaryDataset,
    ) -> bool:
        if dataset.indexing_technique != IndexTechniqueType.HIGH_QUALITY:
            return False
        ref = self._ref(segment, dataset)
        if (summary_record.dataset_id, summary_record.document_id, summary_record.chunk_id) != (
            dataset.id,
            segment.document_id,
            segment.id,
        ):
            raise ValueError("Summary does not belong to the segment")
        command = SummaryVectorInput(
            ref, SummarySnapshot.model_validate(summary_record), segment.content, enable_on_success=True
        )
        return self._publish(command) is not None

    def _publish(self, command: SummaryVectorInput) -> SummaryVectorResult | None:
        """Resolve the current route and embedding model together after generation has finished."""
        if not command.content.strip():
            raise ValueError(f"Summary content is empty for segment {command.ref.segment_id}, cannot vectorize")
        try:
            dataset, route = self._vector_target(command.ref.document.dataset)
            if dataset.indexing_technique != IndexTechniqueType.HIGH_QUALITY:
                raise ValueError("Summary vector indexing is no longer enabled")
        except Exception as error:
            self._store.failed(command, f"Vectorization failed: {error}")
            raise

        def vector_factory() -> Vector:
            return Vector(dataset, vector_type=route, runtime=self._runtime)

        return self._service_for(dataset, vector_factory).vectorize(command)

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def generate_and_vectorize_summary(
        self,
        segment: DocumentSegment | SummarySegment,
        dataset: Dataset | SummaryDataset,
        summary_index_setting: SummaryIndexSettingDict,
        *,
        expected: SummarySnapshot | None = None,
        enable_on_success: bool = False,
    ) -> SummaryVectorResult | None:
        """Preserve the enabled state on background regeneration. An explicit edit can restore the summary."""
        command = self._store.begin_generation(
            self._ref(segment, dataset), segment_content=segment.content, expected=expected
        )
        if command is None:
            return None
        try:
            content, _ = self.generate_summary_for_segment(segment, dataset, summary_index_setting)
            if not content.strip():
                raise ValueError("Generated summary is empty")
            generated = self._store.save_generated(command, content)
        except Exception as error:
            self._store.failed(
                command,
                str(error)
                if expected is not None or isinstance(error, ModerationInvocationError)
                else f"Summary generation failed: {error}",
            )
            raise
        if generated is None:
            return None
        return self._publish(replace(generated, enable_on_success=enable_on_success))

    def generate_summaries_for_document(
        self,
        dataset: Dataset | SummaryDataset,
        document: SummaryDocument | DatasetDocument,
        summary_index_setting: SummaryIndexSettingDict,
        segment_ids: list[str] | None = None,
    ) -> list[SummaryVectorResult]:
        if (
            dataset.indexing_technique != IndexTechniqueType.HIGH_QUALITY
            or not summary_index_setting
            or not summary_index_setting.get("enable")
            or document.doc_form == "qa_model"
        ):
            return []
        ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id)
        batch = self._store.prepare_batch(ref, segment_ids)
        results = []
        for segment, snapshot in batch:
            try:
                result = self.generate_and_vectorize_summary(segment, dataset, summary_index_setting, expected=snapshot)
                if result is not None:
                    results.append(result)
            except Exception:
                logger.exception("Failed to generate summary for segment %s", segment.id)
        return results

    def disable_summaries_for_segments(
        self, dataset: Dataset | SummaryDataset, segment_ids: list[str] | None = None, disabled_by: str | None = None
    ) -> None:
        ref = DatasetRef(dataset.tenant_id, dataset.id)
        nodes = self._store.disable(ref, segment_ids, disabled_by=disabled_by)
        if nodes and dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            try:
                target, route = self._vector_target(ref)
                _delete_summary_vectors(target, nodes, vector_type=route, runtime=self._runtime)
            except Exception:
                logger.warning("Failed to remove summary vectors", exc_info=True)

    def enable_summaries_for_segments(
        self, dataset: Dataset | SummaryDataset, segment_ids: list[str] | None = None
    ) -> None:
        if dataset.indexing_technique != IndexTechniqueType.HIGH_QUALITY:
            return
        for command in self._store.disabled(DatasetRef(dataset.tenant_id, dataset.id), segment_ids):
            try:
                self._publish(command)
            except Exception:
                logger.exception("Failed to re-vectorize summary %s", command.snapshot.id)

    def delete_summaries_for_segments(
        self, dataset: Dataset | SummaryDataset, segment_ids: list[str], *, document_id: str
    ) -> None:
        ref = DatasetRef(dataset.tenant_id, dataset.id)
        document = ref.document(document_id)
        pending = self._store.pending_deletion(document, segment_ids)
        if not pending:
            return
        nodes = [row.summary_index_node_id for row in pending if row.summary_index_node_id]
        if nodes and dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            target, route = self._vector_target(ref)
            _delete_summary_vectors(target, nodes, vector_type=route, runtime=self._runtime)
        self._store.confirm_deletion(document, pending)


class SummaryVectorGateway:
    def __init__(self, dataset: Dataset | SummaryDataset, factory: Callable[[], Vector]) -> None:
        self._dataset, self._factory = dataset, factory

    def delete(self, node_id: str) -> None:
        self._factory().delete_by_ids([node_id])

    def count_tokens(self, content: str) -> int:
        dataset = self._dataset
        model = ModelManager.for_tenant(tenant_id=dataset.tenant_id).get_model_instance(
            tenant_id=dataset.tenant_id,
            provider=dataset.embedding_model_provider or "",
            model_type=ModelType.TEXT_EMBEDDING,
            model=dataset.embedding_model or "",
        )
        tokens = model.get_text_embedding_num_tokens([content])
        return tokens[0] if tokens and isinstance(tokens[0], int) else 0

    def write(self, command: SummaryVectorInput, result: SummaryVectorResult) -> None:
        document = Document(
            page_content=command.content,
            metadata={
                "doc_id": result.node_id,
                "doc_hash": result.content_hash,
                "dataset_id": command.ref.document.dataset.dataset_id,
                "document_id": command.ref.document.document_id,
                "original_chunk_id": command.ref.segment_id,
                "doc_type": DocType.TEXT,
                "is_summary": True,
            },
        )
        self._factory().add_texts([document], duplicate_check=False)
