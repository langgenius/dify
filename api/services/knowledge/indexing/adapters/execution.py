"""Adapt legacy processors to committed document-indexing phases."""

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Protocol, cast

from flask import Flask, current_app
from werkzeug.exceptions import HTTPException
from werkzeug.local import LocalProxy

from configs import dify_config
from core.errors.error import (
    AppInvokeQuotaExceededError,
    InvokeRateLimitError,
    LLMError,
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from core.model_manager import ModelManager
from core.plugin.impl.exc import PluginDaemonError
from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from extensions.otel import propagate_context
from graphon.model_runtime.entities.model_entities import ModelType
from libs import helper
from libs.datetime_utils import naive_utc_now
from models.account import Account
from models.dataset import Dataset
from models.dataset import Document as DatasetDocument
from models.enums import DataSourceType
from services.entities.upload_file import CreatedUploadArtifact
from services.extraction.contracts import ExtractionResult
from services.extraction.images import ExtractionImageFileStore, ExtractionImages, ExtractionImageWriter
from services.extraction.processor import ExtractProcessor, WebsitePageReader
from services.file_scan import FileScanBlockedError, FileScanService, ScanScope
from services.file_scan.entities import SCOPE_DATASET
from services.file_service import FileService
from services.knowledge.embedding.token_counter import calculate_segment_token_counts
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import Document
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.adapters.cleanup import delete_index_entries, update_index_keywords
from services.knowledge.indexing.adapters.index_processor import IndexProcessorFactory
from services.knowledge.indexing.adapters.index_processor_base import publish_index_vectors
from services.knowledge.indexing.adapters.sources import (
    CompositeStoredSourceResolver,
)
from services.knowledge.indexing.contracts import IndexDataset, IndexingDocument
from services.knowledge.indexing.errors import DocumentIsPausedError
from services.knowledge.indexing.execution import IndexingTransformResult
from services.knowledge.keyword.jieba import HasKeywordStore
from services.vector_space_admission_service import VectorSpaceAdmissionService

logger = logging.getLogger(__name__)


class PipelineSummaryIndexDispatcher:
    """Dispatch summary generation after pipeline indexing commits."""

    def generate_and_vectorize_summary(
        self,
        dataset_id: str,
        document_id: str,
        is_preview: bool,
        summary_index_setting: SummaryIndexSettingDict | None = None,
    ) -> None:
        del summary_index_setting
        if is_preview:
            raise ValueError("Pipeline summary dispatch is unavailable in preview mode")

        from tasks.generate_summary_index_task import generate_summary_index_task

        generate_summary_index_task.delay(dataset_id, document_id, None)


class IndexingInputs(Protocol):
    def get_indexing_models(self, ref: DocumentRef) -> tuple[Dataset, DatasetDocument]: ...
    def get_indexing_user(self, ref: DocumentRef) -> Account: ...
    def get_indexing_dataset(self, dataset_ref: DatasetRef) -> Dataset | None: ...


class IndexingSegments(HasKeywordStore, Protocol):
    def vector_route(self, dataset: Dataset | IndexDataset) -> str: ...
    def complete_indexing_segments(
        self, ref: DocumentRef, node_ids: Sequence[str], *, initial_index_struct: str | None = None
    ) -> None: ...


class IndexingExecutionAdapter:
    def __init__(
        self,
        *,
        images: ExtractionImageFileStore,
        scanner: FileScanService,
        admission: VectorSpaceAdmissionService,
        documents: IndexingInputs,
        segments: IndexingSegments,
        sources: CompositeStoredSourceResolver,
        files: FileService,
        website: WebsitePageReader,
    ) -> None:
        self._images = images
        self._scanner = scanner
        self._admission = admission
        self._documents = documents
        self._segments = segments
        self._sources = sources
        self._files = files
        self._website = website

    def describe_error(self, error: Exception) -> str:
        """Preserve provider and extractor descriptions without their transport prefixes."""
        if isinstance(
            error,
            (
                LLMError,
                ProviderTokenNotInitError,
                QuotaExceededError,
                AppInvokeQuotaExceededError,
                ModelCurrentlyNotSupportError,
                InvokeRateLimitError,
                PluginDaemonError,
                HTTPException,
            ),
        ):
            return str(error.description)
        return str(error)

    def check_paused(self, ref: DocumentRef) -> None:
        if redis_client.get(f"document_{ref.document_id}_is_paused"):
            raise DocumentIsPausedError(f"Document paused, document id: {ref.document_id}")

    def extract(self, document: IndexingDocument) -> ExtractionResult[Document]:
        if not document.processing_rule:
            raise ValueError("no process rule found")
        self._scan_uploaded_file(document)
        setting = self._sources.resolve(document.source)
        created_artifacts: dict[str, CreatedUploadArtifact] = {}
        commit_started = False

        def record_artifact(artifact: CreatedUploadArtifact) -> None:
            created_artifacts[artifact.id] = artifact

        try:
            images = ExtractionImages(self._images)
            image_writer = (
                ExtractionImageWriter(
                    files=images,
                    tenant_id=setting.upload_file.tenant_id,
                    user_id=setting.upload_file.created_by,
                    source_file_id=setting.upload_file.id,
                    storage_type=dify_config.STORAGE_TYPE,
                    files_url=dify_config.FILES_URL,
                    save_blob=storage.save,
                    on_artifact_created=record_artifact,
                    clock=naive_utc_now,
                )
                if setting.upload_file is not None
                else None
            )
            extraction = ExtractProcessor.extract(
                setting,
                is_automatic=document.processing_rule["mode"] in ("automatic", "hierarchical"),
                image_writer=image_writer,
                website_pages=self._website,
                capture_source_version=True,
            )
            # A commit exception has an unknown outcome. From this point,
            # cleanup must use the published file identity, never the raw key.
            commit_started = True
            images.publish()
            created_artifacts.update((artifact.id, artifact) for artifact in extraction.created_upload_artifacts)
            for text in extraction.documents:
                text.metadata.update(document_id=document.ref.document_id, dataset_id=document.ref.dataset.dataset_id)
            return replace(extraction, created_upload_artifacts=tuple(created_artifacts.values()))
        except Exception:
            if commit_started:
                self._delete_unreferenced_files(document, tuple(created_artifacts))
            else:
                self._delete_uncommitted_artifacts(tuple(created_artifacts.values()))
            raise

    def cleanup_created_upload_files(self, document: IndexingDocument, file_ids: Sequence[str]) -> None:
        self._delete_unreferenced_files(document, file_ids)

    def reclaim_upload_files(self, document: IndexingDocument, file_ids: Sequence[str]) -> None:
        """Reconcile durable replacement candidates and surface failures for retry."""

        for file_id in dict.fromkeys(file_ids):
            self._files.delete_file(tenant_id=document.ref.dataset.tenant_id, file_id=file_id)

    def _delete_unreferenced_files(self, document: IndexingDocument, file_ids: Sequence[str]) -> None:
        for file_id in dict.fromkeys(file_ids):
            try:
                self._files.delete_file(tenant_id=document.ref.dataset.tenant_id, file_id=file_id)
            except Exception:
                logger.exception("Failed to clean file created by document indexing: %s", file_id)

    def _delete_uncommitted_artifacts(self, artifacts: Sequence[CreatedUploadArtifact]) -> None:
        for artifact in {artifact.key: artifact for artifact in artifacts}.values():
            try:
                self._files.delete_uncommitted_artifact(artifact=artifact)
            except Exception:
                logger.exception(
                    "Failed to clean uncommitted extraction artifact: file_id=%s, key=%s",
                    artifact.id,
                    artifact.key,
                )

    def _scan_uploaded_file(self, document: IndexingDocument) -> None:
        """Stop this document before its uploaded file is read when the malware scan rejects it.

        The scan covers one document, so a rejected file fails only its own indexing run.
        """
        source = document.source
        if source.source_type != DataSourceType.UPLOAD_FILE or not source.source_info:
            return
        upload_file_id = source.source_info.get("upload_file_id")
        if not isinstance(upload_file_id, str) or not upload_file_id:
            return
        dataset = document.ref.dataset
        outcome = self._scanner.scan_upload_file(
            tenant_id=dataset.tenant_id,
            upload_file_id=upload_file_id,
            scope=ScanScope(SCOPE_DATASET, dataset.dataset_id),
        )
        if not outcome.allowed:
            raise FileScanBlockedError(outcome)

    def transform(self, document: IndexingDocument, texts: list[Document]) -> IndexingTransformResult:
        dataset, _ = self._documents.get_indexing_models(document.ref)
        user = self._documents.get_indexing_user(document.ref)
        if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            manager = ModelManager.for_tenant(tenant_id=dataset.tenant_id)
            if dataset.embedding_model_provider:
                manager.get_model_instance(
                    tenant_id=dataset.tenant_id,
                    provider=dataset.embedding_model_provider,
                    model_type=ModelType.TEXT_EMBEDDING,
                    model=dataset.embedding_model,
                )
            else:
                manager.get_default_model_instance(tenant_id=dataset.tenant_id, model_type=ModelType.TEXT_EMBEDDING)
        processor = IndexProcessorFactory(document.doc_form, files=self._files).init_index_processor()
        created_upload_file_ids: list[str] = []
        try:
            chunks = processor.transform(
                texts,
                user,
                process_rule=document.processing_rule,
                tenant_id=dataset.tenant_id,
                doc_language=document.doc_language,
                on_upload_file_created=created_upload_file_ids.append,
                uploads=self._images,
            )

        except Exception:
            self.cleanup_created_upload_files(document, created_upload_file_ids)
            raise
        return IndexingTransformResult(chunks=chunks, created_upload_file_ids=tuple(created_upload_file_ids))

    def count_tokens(self, document: IndexingDocument, chunks: list[Document]) -> list[int]:
        dataset, _ = self._documents.get_indexing_models(document.ref)
        return calculate_segment_token_counts(dataset=dataset, documents=chunks)

    def ensure_admission(self, document: IndexingDocument, chunks: list[Document]) -> None:
        dataset, _ = self._documents.get_indexing_models(document.ref)
        self._admission.ensure_document_can_be_indexed(
            dataset=dataset,
            document_id=document.ref.document_id,
            doc_form=document.doc_form,
            documents=chunks,
            include_summaries=document.need_summary,
            vector_route=self._segments.vector_route,
        )

    def load(self, document: IndexingDocument, chunks: list[Document]) -> None:
        """Share one immutable dataset snapshot across all chunk workers."""
        dataset, _ = self._documents.get_indexing_models(document.ref)
        target = IndexDataset.model_validate(dataset)
        app = cast(LocalProxy[Flask], current_app)._get_current_object()
        if target.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            groups: list[list[Document]] = [[] for _ in range(10)]
            for chunk in chunks:
                groups[int(helper.generate_text_hash(chunk.page_content), 16) % 10].append(chunk)
            with ThreadPoolExecutor(max_workers=10) as executor:
                futures = [
                    executor.submit(propagate_context(self._process_chunk), app, document, group, target)
                    for group in groups
                    if group
                ]
                for future in futures:
                    future.result()
        elif (
            target.indexing_technique == IndexTechniqueType.ECONOMY
            and document.doc_form != IndexStructureType.PARENT_CHILD_INDEX
        ):
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(propagate_context(self._process_chunk), app, document, chunks, target).result()

    def discard(self, document: IndexingDocument, chunks: list[Document]) -> None:
        """Remove the index entries ``load`` writes for ``chunks`` through ``delete_index_entries``.

        Mirrors ``_process_chunk``: child vectors for parent-child documents, body vectors
        otherwise, and body keywords for economy datasets. Some ids may never have been
        written; each store handles that as it does when document cleanup issues the same call.
        """
        dataset = self._documents.get_indexing_dataset(document.ref.dataset)
        if dataset is None:
            return
        if document.doc_form == IndexStructureType.PARENT_CHILD_INDEX:
            node_ids = [child.metadata["doc_id"] for chunk in chunks for child in chunk.children or []]
        else:
            node_ids = [chunk.metadata["doc_id"] for chunk in chunks]
        if not node_ids:
            return
        vector_type = None
        if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            vector_type = self._segments.vector_route(dataset)
        writes_keywords = (
            dataset.indexing_technique == IndexTechniqueType.ECONOMY
            and document.doc_form != IndexStructureType.PARENT_CHILD_INDEX
        )
        delete_index_entries(
            IndexDataset.model_validate(dataset),
            vector_node_ids=node_ids,
            vector_type=vector_type,
            keyword_node_ids=node_ids if writes_keywords else [],
            store=self._segments,
        )

    def _process_chunk(
        self, app: Flask, document: IndexingDocument, chunks: list[Document], dataset: IndexDataset
    ) -> None:
        ref = document.ref
        with app.app_context():
            self.check_paused(ref)
            self._documents.get_indexing_models(ref)
            initial_index_struct = None
            if dataset.indexing_technique == IndexTechniqueType.ECONOMY:
                update_index_keywords(dataset, chunks, self._segments)
            elif dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                vector_type = self._segments.vector_route(dataset)
                vector = Vector(dataset, vector_type=vector_type)
                initial_index_struct = vector.initial_index_struct if not dataset.index_struct else None
                publish_index_vectors(
                    vector,
                    chunks,
                    doc_form=document.doc_form,
                    tenant_id=dataset.tenant_id,
                    multimodal=dataset.is_multimodal,
                    files=self._files,
                )
            self.check_paused(ref)
            self._segments.complete_indexing_segments(
                ref, [str(chunk.metadata["doc_id"]) for chunk in chunks], initial_index_struct=initial_index_struct
            )
