"""Indexing adapters that materialize database inputs before external I/O."""

import logging
from collections.abc import Callable, Sequence
from typing import Protocol
from uuid import uuid4

from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by
from core.model_manager import ModelManager
from enums.knowledge import DocType, IndexStructureType, IndexTechniqueType
from graphon.model_runtime.entities.model_entities import ModelType
from libs.datetime_utils import naive_utc_now
from models.enums import SegmentType, SummaryStatus
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import Document
from services.knowledge.entities.processing import Rule
from services.knowledge.entities.resource_scope import DocumentRef, SegmentRef
from services.knowledge.entities.segments import ChildChunkRecord
from services.knowledge.indexing.adapters.cleanup import delete_index_entries
from services.knowledge.indexing.adapters.index_processor_base import PreviewFiles, publish_index_vectors
from services.knowledge.indexing.adapters.parent_child_index_processor import ParentChildIndexProcessor
from services.knowledge.indexing.locks import KnowledgeIndexingLease, KnowledgeIndexingLeaseLostError
from services.knowledge.keyword.jieba import HasKeywordStore, Jieba
from services.knowledge.segments.adapters import RedisSegmentClient
from services.knowledge.segments.application import ChildChunkStore
from services.knowledge.segments.contracts import (
    ChildChunkState,
    SegmentDatasetRecord,
    SegmentIndexBatch,
    SegmentIndexDataset,
    SegmentIndexingSnapshot,
    SegmentIndexTarget,
)
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from services.knowledge.summaries.contracts import SummarySnapshot

logger = logging.getLogger(__name__)


class SegmentIndexingStore(ChildChunkStore, HasKeywordStore, Protocol):
    def completed_segment_ref(self, segment_id: str) -> SegmentRef | None: ...
    def fail_single_segment_enable(self, ref: SegmentRef, error: str) -> None: ...
    def enable_inputs(
        self, document_id: str, *, dataset_id: str | None, segment_ids: Sequence[str] | None, require_enabled: bool
    ) -> SegmentIndexBatch | None: ...
    def vector_route(self, dataset: SegmentIndexDataset) -> str: ...
    def confirm_enabled(self, ref: DocumentRef, *, whole_document: bool, initial_index_struct: str | None) -> bool: ...
    def fail_segment_enable(self, ref: DocumentRef, segment_ids: Sequence[str], error: str) -> None: ...
    def fail_document_enable(self, document_id: str, error: str, *, terminal: bool) -> None: ...
    def get_indexing_snapshot(self, segment_ref: SegmentRef) -> SegmentIndexingSnapshot: ...
    def get_indexing_snapshots(
        self, document_ref: DocumentRef, segment_ids: Sequence[str]
    ) -> tuple[SegmentIndexingSnapshot, ...]: ...
    def replace_attachments(self, segment_ref: SegmentRef, attachment_ids: Sequence[str]) -> None: ...
    def save_summary(
        self, segment_ref: SegmentRef, content: str | None, *, expected: SummarySnapshot | None = None
    ) -> SummarySnapshot | None: ...


class SegmentIndexingGateway:
    def __init__(
        self,
        *,
        segments: SegmentIndexingStore,
        uploads: PreviewFiles,
        redis: RedisSegmentClient,
        summaries: SummaryIndexAdapter,
        delete_task: Callable[..., object],
        enable_task: Callable[..., object],
        disable_task: Callable[..., object],
    ) -> None:
        self._segments = segments
        self._uploads = uploads
        self._redis = redis
        self._summaries = summaries
        self._delete_task = delete_task
        self._enable_task = enable_task
        self._disable_task = disable_task

    def fail_document_enable(self, document_id: str, error: Exception, *, terminal: bool) -> None:
        """Preserve the task's distinct terminal retry and provider failure messages."""
        message = f"Document could not be added to the index: {error}" if terminal else str(error)
        try:
            self._segments.fail_document_enable(document_id, message, terminal=terminal)
        except Exception:
            logger.exception("Failed to record document index error for %s", document_id)

    def enable_single(self, segment_id: str) -> None:
        """Handle the original one-ID delivery without acquiring the batch task's lease."""
        ref = self._segments.completed_segment_ref(segment_id)
        if ref is None:
            return
        try:
            batch = self._segments.enable_inputs(
                ref.document.document_id,
                dataset_id=ref.document.dataset.dataset_id,
                segment_ids=[segment_id],
                require_enabled=False,
            )
            if batch is not None:
                self._publish_enabled(batch, whole_document=False, lease=None)
        except Exception as error:
            logger.exception("Failed to enable segment %s", segment_id)
            self._segments.fail_single_segment_enable(ref, str(error))
        finally:
            self._redis.delete(f"segment_{segment_id}_indexing")

    def enable(
        self,
        document_id: str,
        *,
        lease: KnowledgeIndexingLease,
        dataset_id: str | None = None,
        segment_ids: Sequence[str] | None = None,
    ) -> None:
        """Publish an eligible document or its enabled segments under the caller's document lease."""
        batch = self._segments.enable_inputs(
            document_id, dataset_id=dataset_id, segment_ids=segment_ids, require_enabled=True
        )
        if batch is None:
            return
        try:
            self._publish_enabled(batch, whole_document=segment_ids is None, lease=lease)
        except KnowledgeIndexingLeaseLostError:
            raise
        except Exception as error:
            lease.assert_owned()
            if segment_ids is not None:
                self._segments.fail_segment_enable(batch.ref, batch.segment_ids, str(error))
                raise
            logger.exception("Failed to add document to index: %s", document_id)
            self.fail_document_enable(document_id, error, terminal=False)

    def _publish_enabled(
        self, batch: SegmentIndexBatch, *, whole_document: bool, lease: KnowledgeIndexingLease | None
    ) -> None:
        """Resolve and publish the validated batch. Propagate routing and write failures to the same handler."""
        dataset = batch.dataset
        chunks = list(batch.chunks)
        if lease:
            lease.assert_owned()
        initial_index_struct = None
        vector_type = None
        if chunks and dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            vector_type = self._segments.vector_route(dataset)
            vector = Vector(dataset, vector_type=vector_type)
            initial_index_struct = vector.initial_index_struct
            publish_index_vectors(
                vector,
                chunks,
                doc_form=batch.doc_form,
                tenant_id=dataset.tenant_id,
                multimodal=dataset.is_multimodal,
                files=self._uploads,
            )
        elif chunks and batch.doc_form == IndexStructureType.PARAGRAPH_INDEX:
            self._write_keywords(dataset, chunks, None, replace_existing=False)
        if lease:
            lease.assert_owned()
        if not self._segments.confirm_enabled(
            batch.ref, whole_document=whole_document, initial_index_struct=initial_index_struct
        ):
            # A concurrent disable or archive invalidates publication without failing the document.
            try:
                ids = [chunk.metadata["doc_id"] for chunk in chunks]
                if batch.doc_form == IndexStructureType.PARENT_CHILD_INDEX:
                    ids = [child.metadata["doc_id"] for chunk in chunks for child in chunk.children or []]
                delete_index_entries(
                    dataset,
                    vector_node_ids=ids,
                    vector_type=vector_type,
                    keyword_node_ids=ids if batch.doc_form == IndexStructureType.PARAGRAPH_INDEX else [],
                    store=self._segments,
                )
            except Exception:
                logger.warning("Could not discard stale index for %s", batch.ref.document_id, exc_info=True)
            return
        if batch.segment_ids:
            if lease:
                lease.assert_owned()
            try:
                self._summaries.enable_summaries_for_segments(dataset=dataset, segment_ids=list(batch.segment_ids))
            except KnowledgeIndexingLeaseLostError:
                raise
            except Exception:
                logger.warning("Failed to enable summaries for document %s", batch.ref.document_id, exc_info=True)

    def count_tokens(self, dataset: SegmentDatasetRecord, text: str) -> int:
        return self.count_tokens_many(dataset, [text])[0]

    def count_tokens_many(self, dataset: SegmentDatasetRecord, texts: Sequence[str]) -> list[int]:
        if dataset.indexing_technique != "high_quality":
            return [0] * len(texts)
        model = ModelManager.for_tenant(tenant_id=dataset.workspace_id).get_model_instance(
            tenant_id=dataset.workspace_id,
            provider=dataset.embedding_model_provider or "",
            model_type=ModelType.TEXT_EMBEDDING,
            model=dataset.embedding_model or "",
        )
        return model.get_text_embedding_num_tokens(texts=list(texts))

    @staticmethod
    def _vector(snapshot: SegmentIndexingSnapshot) -> Vector:
        return Vector(snapshot.dataset, vector_type=snapshot.vector_type)

    @staticmethod
    def _document(snapshot: SegmentIndexingSnapshot) -> Document:
        segment = snapshot.segment
        return Document(
            page_content=segment.content,
            metadata={
                "doc_id": segment.index_node_id,
                "doc_hash": segment.index_node_hash,
                "document_id": segment.document_id,
                "dataset_id": segment.dataset_id,
                "doc_type": DocType.TEXT,
            },
        )

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def create_many(
        self,
        document_ref: DocumentRef,
        *,
        segment_ids: Sequence[str],
        keywords_list: Sequence[Sequence[str] | None] | None,
    ) -> None:
        """Materialize the whole scoped batch before indexing any of its records."""
        snapshots = self._segments.get_indexing_snapshots(document_ref, segment_ids)
        if not snapshots:
            return
        first = snapshots[0]
        documents = [self._document(snapshot) for snapshot in snapshots]
        if first.doc_form == "hierarchical_model":
            for snapshot in snapshots:
                self._regenerate_children(document_ref.segment(snapshot.segment.id), snapshot, replace_existing=False)
        elif first.dataset.indexing_technique == "high_quality":
            self._vector(first).create(documents)
        elif first.doc_form != "qa_model":
            self._write_keywords(first.dataset, documents, keywords_list, replace_existing=False)
        if first.dataset.is_multimodal:
            files = self._uploads.get_files(
                tenant_id=document_ref.dataset.tenant_id,
                file_ids=tuple(attachment_id for snapshot in snapshots for attachment_id in snapshot.attachment_ids),
            )
            attachments = [
                document
                for snapshot in snapshots
                for document in self._attachment_documents(
                    snapshot, [files[file_id] for file_id in snapshot.attachment_ids if file_id in files]
                )
            ]
            if attachments and first.dataset.indexing_technique == "high_quality":
                self._vector(first).create_multimodal(
                    attachments, upload_file_keys={file_id: file.key for file_id, file in files.items()}
                )

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def create(self, segment_ref: SegmentRef, *, keywords: Sequence[str] | None, attachment_ids: Sequence[str]) -> None:
        snapshot = self._segments.get_indexing_snapshot(segment_ref)
        files = self._uploads.get_files(tenant_id=segment_ref.document.dataset.tenant_id, file_ids=attachment_ids)
        self._segments.replace_attachments(segment_ref, attachment_ids)
        if snapshot.doc_form == "hierarchical_model":
            self._regenerate_children(segment_ref, snapshot, replace_existing=False)
        elif snapshot.dataset.indexing_technique == "high_quality":
            self._vector(snapshot).create([self._document(snapshot)])
        else:
            self._update_keywords(segment_ref, snapshot, keywords, replace_existing=False)
        if files and snapshot.dataset.is_multimodal:
            self._vector(snapshot).create_multimodal(
                self._attachment_documents(snapshot, files.values()),
                upload_file_keys={file_id: file.key for file_id, file in files.items()},
            )

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def update(self, segment_ref: SegmentRef, *, keywords: Sequence[str] | None, regenerate_children: bool) -> None:
        snapshot = self._segments.get_indexing_snapshot(segment_ref)
        if regenerate_children:
            self._regenerate_children(segment_ref, snapshot, replace_existing=True)
        elif snapshot.dataset.indexing_technique == "high_quality":
            vector = self._vector(snapshot)
            assert snapshot.segment.index_node_id is not None
            vector.delete_by_ids([snapshot.segment.index_node_id])
            vector.add_texts([self._document(snapshot)], duplicate_check=True)
        else:
            self._update_keywords(segment_ref, snapshot, keywords, replace_existing=True)

    def _regenerate_children(
        self, segment_ref: SegmentRef, snapshot: SegmentIndexingSnapshot, *, replace_existing: bool
    ) -> None:
        if snapshot.dataset.indexing_technique != "high_quality":
            raise ValueError("The knowledge base index technique is not high quality!")
        if snapshot.rule_mode is None:
            if replace_existing:
                return
            raise ValueError("No processing rule found.")
        children = ParentChildIndexProcessor().split_child_nodes(
            self._document(snapshot), Rule.model_validate(snapshot.rules), snapshot.rule_mode
        )
        previous = self._segments.get_children(segment_ref) or ()
        vector = self._vector(snapshot)
        if replace_existing and previous:
            vector.delete_by_ids([child.index_node_id for child in previous if child.index_node_id])
        if children:
            vector.create([child.to_document() for child in children])
        now = naive_utc_now()
        added = tuple(
            ChildChunkState(
                data=ChildChunkRecord(
                    id=str(uuid4()),
                    segment_id=segment_ref.segment_id,
                    content=child.page_content,
                    position=position,
                    word_count=len(child.page_content),
                    type=SegmentType.AUTOMATIC,
                    created_at=now,
                    updated_at=now,
                ),
                index_node_id=child.metadata["doc_id"],
                index_node_hash=child.metadata["doc_hash"],
                created_by=snapshot.created_by,
            )
            for position, child in enumerate(children, start=1)
        )
        self._segments.save_children(segment_ref, added=added, deleted=previous if replace_existing else ())

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def update_children(
        self,
        segment_ref: SegmentRef,
        *,
        added: Sequence[ChildChunkState] = (),
        updated: Sequence[ChildChunkState] = (),
        deleted: Sequence[ChildChunkState] = (),
    ) -> None:
        snapshot = self._segments.get_indexing_snapshot(segment_ref)
        if snapshot.dataset.indexing_technique != "high_quality":
            return
        documents = [
            Document(
                page_content=child.data.content,
                metadata={
                    "doc_id": child.index_node_id,
                    "doc_hash": child.index_node_hash,
                    "document_id": segment_ref.document.document_id,
                    "dataset_id": segment_ref.document.dataset.dataset_id,
                },
            )
            for child in (*added, *updated)
        ]
        vector = self._vector(snapshot)
        deleted_ids = []
        for child in (*updated, *deleted):
            assert child.index_node_id is not None
            deleted_ids.append(child.index_node_id)
        previous = self._segments.get_children(segment_ref) or ()
        previous_documents = [
            Document(
                page_content=child.data.content,
                metadata={
                    "doc_id": child.index_node_id,
                    "doc_hash": child.index_node_hash,
                    "document_id": segment_ref.document.document_id,
                    "dataset_id": segment_ref.document.dataset.dataset_id,
                },
            )
            for child in previous
            if child.index_node_id in deleted_ids
        ]
        attempted_ids = [str(document.metadata["doc_id"]) for document in documents]
        try:
            if deleted_ids:
                vector.delete_by_ids(deleted_ids)
            if documents:
                vector.add_texts(documents, duplicate_check=True)
        except Exception:
            # A failed add may already have written a subset of its nodes.
            # Rebuild the previously published representation before returning.
            try:
                if attempted_ids:
                    vector.delete_by_ids(attempted_ids)
                if previous_documents:
                    vector.add_texts(previous_documents, duplicate_check=True)
            except Exception:
                logger.exception("Failed to restore child vectors after publication failure: %s", segment_ref)
            raise

    @staticmethod
    def _attachment_documents(snapshot: SegmentIndexingSnapshot, files) -> list[Document]:
        return [
            Document(
                page_content=file.name,
                metadata={
                    "doc_id": file.id,
                    "doc_hash": "",
                    "dataset_id": snapshot.dataset.id,
                    "document_id": snapshot.segment.document_id,
                    "doc_type": DocType.IMAGE,
                },
            )
            for file in files
        ]

    @with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
    def update_attachments(self, segment_ref: SegmentRef, attachment_ids: Sequence[str]) -> None:
        snapshot = self._segments.get_indexing_snapshot(segment_ref)
        if snapshot.dataset.indexing_technique != "high_quality" or set(snapshot.attachment_ids) == set(attachment_ids):
            return
        self._segments.replace_attachments(segment_ref, attachment_ids)
        files = self._uploads.get_files(tenant_id=snapshot.dataset.tenant_id, file_ids=attachment_ids)
        # Attachment vectors use the physical attachment id as their
        # dataset-wide identity and may be shared by multiple bindings. An
        # owner-level replacement has no exclusion boundary with other binding
        # writers, so it must not delete the physical vector. The current
        # binding graph filters removed attachments on reads; a whole-dataset
        # index cleanup owns physical vector reclamation.
        if snapshot.dataset.is_multimodal and files:
            self._vector(snapshot).create_multimodal(
                self._attachment_documents(snapshot, files.values()),
                upload_file_keys={file_id: file.key for file_id, file in files.items()},
            )

    def update_summary(self, segment_ref: SegmentRef, *, summary: str | None, content_changed: bool) -> None:
        if summary is None and not content_changed:
            return
        snapshot = self._segments.get_indexing_snapshot(segment_ref)
        if snapshot.dataset.indexing_technique != "high_quality" or snapshot.doc_form == "qa_model":
            return
        setting = snapshot.dataset.summary_index_setting
        previous = snapshot.summary
        # Keep manual summaries until explicitly edited. Only automatic generation
        # replaces an unchanged summary when the body changes.
        if summary is None or (previous is not None and summary == previous.summary_content):
            if content_changed and previous and setting and setting.get("enable") is True:
                self._summaries.generate_and_vectorize_summary(
                    snapshot.segment,
                    snapshot.dataset,
                    setting,
                    expected=previous,
                    enable_on_success=True,
                )
            return
        if not summary.strip():
            previous_node_id = previous.summary_index_node_id if previous else None
            self._segments.save_summary(segment_ref, None)
            if previous_node_id:
                try:
                    self._vector(snapshot).delete_by_ids([previous_node_id])
                except Exception:
                    logger.exception("Failed to delete summary vector for %s", segment_ref.segment_id)
            return
        record = self._segments.save_summary(segment_ref, summary, expected=previous)
        if record is None or record.status == SummaryStatus.COMPLETED:
            return
        self._summaries.vectorize_summary(
            record,
            snapshot.segment,
            snapshot.dataset,
        )

    def _update_keywords(
        self,
        segment_ref: SegmentRef,
        snapshot: SegmentIndexingSnapshot,
        keywords: Sequence[str] | None,
        *,
        replace_existing: bool,
    ) -> None:
        assert snapshot.segment.index_node_id is not None
        self._write_keywords(
            snapshot.dataset,
            [self._document(snapshot)],
            [keywords],
            replace_existing=replace_existing,
        )

    def _write_keywords(
        self,
        dataset: SegmentIndexDataset,
        documents: list[Document],
        keywords_list: Sequence[Sequence[str] | None] | None,
        *,
        replace_existing: bool,
    ) -> None:
        Jieba(dataset, locks=self._redis).update_texts(
            documents,
            self._segments.keywords,
            keywords_list=keywords_list,
            replace_existing=replace_existing,
        )

    def delete(
        self, document_ref: DocumentRef, segments: Sequence[SegmentIndexTarget], children: Sequence[ChildChunkState]
    ) -> None:
        self._delete_task(
            [segment.index_node_id for segment in segments],
            document_ref.dataset.dataset_id,
            document_ref.document_id,
            [segment.id for segment in segments],
            [child.index_node_id for child in children if child.index_node_id],
        )

    def change_status(self, document_ref: DocumentRef, segment_ids: Sequence[str], action: str) -> None:
        task = self._enable_task if action == "enable" else self._disable_task
        task(list(segment_ids), document_ref.dataset.dataset_id, document_ref.document_id)
