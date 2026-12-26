"""SQLAlchemy repository for tenant-owned document state."""

import datetime
import json
import logging
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from typing import Any

import sqlalchemy as sa
from pydantic import TypeAdapter
from sqlalchemy import Select, delete, exists, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import resolve_local_file_record_id
from domain.website_crawl.job_ref import StoredWebsiteSource
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id
from enums.knowledge import BuiltInField, IndexStructureType
from libs.datetime_utils import naive_utc_now
from libs.pagination import paginate_query
from models import Account
from models.dataset import (
    ChildChunk,
    Dataset,
    Document,
    DocumentSegment,
    Pipeline,
)
from models.enums import (
    DataSourceType,
    DocumentCreatedFrom,
    DocumentDocType,
    IndexingStatus,
    SegmentStatus,
)
from models.model import UploadFile
from repositories.file.upload_file_repository import (
    lock_and_validate_owned_upload_files_in_session,
)
from repositories.knowledge.datasets.dataset_read_repository import (
    dataset_for_tenant_query,
    get_dataset_creator,
    get_dataset_doc_form,
    get_dataset_for_tenant,
    get_dataset_process_rules,
    get_latest_dataset_process_rule,
)
from repositories.knowledge.datasets.dataset_repository import lock_dataset_for_child_write
from repositories.knowledge.documents.creation import (
    _check_doc_form,
    _document_cleanup_file_ids,
    build_dataset_for_documents,
    prepare_document_batch_cleanup,
    save_prepared_documents,
)
from repositories.knowledge.documents.document_query_repository import (
    _get_document,
    apply_document_display_status_filter,
    get_document_process_rule,
    get_document_segment_counts,
    get_documents_position,
    latest_document_execution_log,
    load_document_read_batch,
    load_document_read_projections,
)
from repositories.knowledge.metadata_filter import query_metadata_filter_document_ids
from repositories.knowledge.metadata_repository import (
    lock_metadata_dataset,
    lock_metadata_document,
    lock_metadata_document_bindings,
)
from repositories.knowledge.rag_pipeline.pipeline_query_repository import get_pipeline_dataset
from repositories.knowledge.segments.dataset_docstore import child_node_ids_for_segments
from repositories.knowledge.summary_repository import (
    get_document_summary_status_detail,
    get_documents_summary_index_status,
)
from services.file_reference_parser import trusted_upload_file_ids
from services.knowledge.document_sync import SyncDocumentRecord
from services.knowledge.documents.contracts import (
    DocumentBatchCleanupJob,
    DocumentCleanupJob,
    DocumentCreationDataset,
    DocumentCreationProjection,
    DocumentDatasetProjection,
    DocumentDetailProjection,
    DocumentIndexingJobs,
    DocumentListFilter,
    DocumentMetadataDetail,
    DocumentMetadataProjection,
    DocumentPageProjection,
    DocumentPersistenceArchivedError,
    DocumentPersistenceDatasetNotFoundError,
    DocumentPersistenceInvalidStateError,
    DocumentPersistenceNotFoundError,
    DocumentReadProjection,
    DocumentRetryBatch,
    DocumentState,
    DocumentStatusAction,
    DocumentStatusMutation,
    DocumentStatusRollback,
    DocumentSummaryConfiguration,
    DocumentWriteConfig,
    NotionCleanupOutcome,
    NotionPreflightFailureOutcome,
    UnchangedNotionSyncOutcome,
    build_initialized_dataset_identity,
)
from services.knowledge.embedding.contracts import read_vector_index
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.read_results import (
    DocumentSummaryStatusDetailDict,
    IndexingStatuses,
    IndexingStatusRecord,
    ProcessRuleResult,
    stored_rules,
)
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.hit_testing.entities import RetrievalDocumentRecord
from services.knowledge.indexing.contracts import (
    EstimateDocumentRecord,
    IndexingDocument,
    StoredSource,
    pending_upload_cleanup_ids,
)
from services.knowledge.indexing.errors import (
    DocumentIsDeletedPausedError,
    DocumentIsPausedError,
)

logger = logging.getLogger(__name__)

_MAPPING_ADAPTER = TypeAdapter(dict[str, object])
_PENDING_NOTION_SOURCE_VERSION_KEY = "pending_last_edited_time"
# Characters a crawl job identifier never contains; a stored source holding one names no crawl job.
_JOB_ID_UNSAFE_CHARACTERS = "/\\\x00"
_NOTION_SYNC_RECOVERABLE_INDEX_KEY = "_notion_sync_recoverable_index"


@dataclass(frozen=True)
class _DocumentStatusSnapshot:
    enabled: bool
    disabled_at: datetime.datetime | None
    disabled_by: str | None
    archived: bool
    archived_at: datetime.datetime | None
    archived_by: str | None
    updated_at: datetime.datetime


def _status_snapshot(document: Document) -> _DocumentStatusSnapshot:
    return _DocumentStatusSnapshot(
        enabled=bool(document.enabled),
        disabled_at=document.disabled_at,
        disabled_by=document.disabled_by,
        archived=bool(document.archived),
        archived_at=document.archived_at,
        archived_by=document.archived_by,
        updated_at=document.updated_at,
    )


def _mapping(value: object) -> Mapping[str, object] | None:
    if value is None:
        return None
    try:
        if isinstance(value, str):
            return _MAPPING_ADAPTER.validate_json(value)
        return _MAPPING_ADAPTER.validate_python(value)
    except (TypeError, ValueError):
        return {}


def _estimate_document_record(document: Document) -> EstimateDocumentRecord:
    return EstimateDocumentRecord(
        id=document.id,
        workspace_id=document.tenant_id,
        dataset_id=document.dataset_id,
        data_source_type=str(document.data_source_type),
        data_source_info=_mapping(document.data_source_info),
        indexing_status=str(document.indexing_status),
        doc_form=str(document.doc_form),
        doc_language=document.doc_language,
        dataset_process_rule_id=document.dataset_process_rule_id,
    )


def _document_state(document: Document) -> DocumentState:
    return DocumentState(
        id=document.id,
        archived=bool(document.archived),
        indexing_status=str(document.indexing_status),
        display_status=document.display_status,
        is_paused=bool(document.is_paused),
        data_source_type=str(document.data_source_type),
        doc_form=str(document.doc_form),
        need_summary=bool(document.need_summary),
        enabled=bool(document.enabled),
        data_source_info=_mapping(document.data_source_info),
    )


def _lock_document(session: Session, ref: DocumentRef) -> Document | None:
    if lock_dataset_for_child_write(session, ref.dataset) is None:
        return None
    return _lock_document_row(session, ref)


def _lock_document_row(session: Session, ref: DocumentRef) -> Document | None:
    """Lock the child only after the scoped dataset row has been locked."""
    return session.scalar(
        select(Document)
        .where(
            Document.id == ref.document_id,
            Document.dataset_id == ref.dataset.dataset_id,
            Document.tenant_id == ref.dataset.tenant_id,
        )
        .order_by(Document.id.asc())
        .with_for_update(of=Document)
        .execution_options(populate_existing=True)
    )


def _lock_documents(session: Session, ref: DatasetRef, document_ids: Sequence[str]) -> list[Document]:
    if lock_dataset_for_child_write(session, ref) is None:
        return []
    unique_ids = tuple(sorted(set(document_ids)))
    if not unique_ids:
        return []
    return list(
        session.scalars(
            select(Document)
            .where(
                Document.id.in_(unique_ids),
                Document.dataset_id == ref.dataset_id,
                Document.tenant_id == ref.tenant_id,
            )
            .order_by(Document.id.asc())
            .with_for_update(of=Document)
            .execution_options(populate_existing=True)
        ).all()
    )


def _indexing_status_values(document: Document, counts: tuple[int, int]) -> IndexingStatusRecord:
    return {
        "id": document.id,
        "display_status": document.display_status,
        "processing_started_at": document.processing_started_at,
        "parsing_completed_at": document.parsing_completed_at,
        "cleaning_completed_at": document.cleaning_completed_at,
        "splitting_completed_at": document.splitting_completed_at,
        "completed_at": document.completed_at,
        "paused_at": document.paused_at,
        "error": document.error,
        "_processing_error": document.error,
        "stopped_at": document.stopped_at,
        "indexing_status": IndexingStatus.PAUSED if document.is_paused else document.indexing_status,
        "completed_segments": counts[0],
        "total_segments": counts[1],
    }


def lock_index_target(session: Session, ref: DocumentRef, initial_index_struct: str | None) -> None:
    """Serialize first publication with all other writes to this dataset before locking children."""
    dataset = lock_dataset_for_child_write(session, ref.dataset)
    if dataset is None:
        raise DocumentPersistenceDatasetNotFoundError()
    set_initial_index_struct(dataset, initial_index_struct)


def set_initial_index_struct(dataset: Dataset, initial_index_struct: str | None) -> None:
    """Under the dataset lock, publish the first route or verify the existing route is equivalent."""
    if initial_index_struct:
        initial = read_vector_index(initial_index_struct)
        if not dataset.index_struct:
            dataset.index_struct = initial_index_struct
        elif read_vector_index(dataset.index_struct) != initial:
            raise DocumentPersistenceInvalidStateError("Dataset vector configuration changed during indexing.")


def require_indexing_document(session: Session, ref: DocumentRef, *, lock: bool = False) -> Document:
    """Validate the persisted owner chain before each indexing phase."""
    statement = (
        select(Document)
        .join(Dataset, Dataset.id == Document.dataset_id)
        .where(
            Document.id == ref.document_id,
            Document.dataset_id == ref.dataset.dataset_id,
            Document.tenant_id == ref.dataset.tenant_id,
            Dataset.tenant_id == ref.dataset.tenant_id,
        )
    )
    if lock:
        statement = statement.with_for_update(of=Document)
    document = session.scalar(statement)
    if document is None or not document.enabled or document.archived:
        raise DocumentIsDeletedPausedError()
    if document.is_paused:
        raise DocumentIsPausedError()
    return document


def _require_dataset(session: Session, ref: DatasetRef) -> Dataset:
    dataset = get_dataset_for_tenant(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
    if dataset is None:
        raise DocumentPersistenceDatasetNotFoundError()
    return dataset


def _require_document(session: Session, ref: DocumentRef) -> Document:
    document = _get_document(session, ref)
    if document is None:
        raise DocumentPersistenceNotFoundError("Document not found.")
    return document


def _require_actor(session: Session, *, tenant_id: str, actor_id: str) -> Account:
    account = session.get(Account, actor_id)
    if account is None:
        raise DocumentPersistenceDatasetNotFoundError()
    account.set_tenant_id_with_session(tenant_id, session=session)
    return account


def _created_response(
    dataset: Dataset,
    documents: Sequence[Document],
    batch: str,
    session: Session,
) -> DocumentCreationProjection:
    return DocumentCreationProjection(
        dataset=DocumentDatasetProjection(
            id=dataset.id,
            name=dataset.name,
            description=dataset.description,
            permission=dataset.permission,
            data_source_type=dataset.data_source_type,
            indexing_technique=dataset.indexing_technique,
            created_by=dataset.created_by,
            created_at=dataset.created_at,
        ),
        documents=load_document_read_projections(documents, session=session),
        batch=batch,
    )


class SQLAlchemyDocumentRepository:
    """Own SQL access to documents through their complete owner chain."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
    ) -> None:
        self._session_factory = session_factory

    def get_process_rule(self, ref: DatasetRef) -> ProcessRuleResult | None:
        with self._session_factory() as session:
            rule = get_latest_dataset_process_rule(_require_dataset(session, ref), session=session)
            return {"mode": rule.mode, "rules": stored_rules.validate_python(rule.rules_dict)} if rule else None

    def get_detail(self, ref: DocumentRef, *, metadata_only: bool) -> DocumentDetailProjection | DocumentMetadataDetail:
        with self._session_factory() as session:
            dataset = _require_dataset(session, ref.dataset)
            document = _require_document(session, ref)
            batch = load_document_read_batch([document], session=session, metadata_only=metadata_only)
            if metadata_only:
                return DocumentMetadataDetail(
                    id=document.id,
                    doc_type=document.doc_type,
                    name=document.name,
                    data_source_type=document.data_source_type,
                    created_at=document.created_at,
                    updated_at=document.updated_at,
                    metadata=tuple(
                        DocumentMetadataProjection(id=field.id, name=field.name, type=field.type)
                        for field in batch.metadatas.get(document.id, ())
                    )
                    if document.doc_metadata
                    else (),
                    doc_metadata=dict(document.doc_metadata or {}),
                    built_in_enabled=dataset.built_in_field_enabled,
                    uploader_name=batch.uploader_names.get(document.created_by),
                )
            summary_status = None
            mode, rules = get_dataset_process_rules(session, tenant_id=dataset.tenant_id, dataset_id=dataset.id)
            dataset_rule: ProcessRuleResult = {"mode": mode, "rules": stored_rules.validate_python(rules)}
            if (
                dataset.summary_index_setting
                and dataset.summary_index_setting.get("enable") is True
                and document.need_summary is True
            ):
                summary_status = get_documents_summary_index_status(
                    session, document_ids=(document.id,), tenant_id=dataset.tenant_id, dataset_id=dataset.id
                )[document.id]
            (projection,) = load_document_read_projections([document], session=session, batch=batch)
            return DocumentDetailProjection(
                document=replace(
                    projection,
                    summary_index_status=summary_status,
                    metadata=projection.metadata if projection.doc_metadata else (),
                ),
                doc_type=document.doc_type,
                indexing_latency=document.indexing_latency,
                segment_count=batch.segment_counts.get(document.id, 0),
                dataset_process_rule=dataset_rule,
            )

    def get_summary_status(self, ref: DocumentRef) -> DocumentSummaryStatusDetailDict:
        with self._session_factory() as session:
            _require_document(session, ref)
            return get_document_summary_status_detail(
                tenant_id=ref.dataset.tenant_id,
                document_id=ref.document_id,
                dataset_id=ref.dataset.dataset_id,
                session=session,
            )

    def list_dataset_website_sources(self, workspace_id: str, dataset_id: str) -> frozenset[StoredWebsiteSource]:
        """Return the distinct crawl jobs referenced by one dataset's website documents.

        Documents whose stored source does not name a job are skipped.
        """
        statement = _website_source_info(workspace_id).where(Document.dataset_id == dataset_id)
        with self._session_factory() as session:
            return frozenset(
                source for info in session.scalars(statement) if (source := _stored_website_source(info)) is not None
            )

    def list_website_sources_of_jobs(
        self,
        workspace_id: str,
        jobs: Set[tuple[WebsiteCrawlProvider, str]],
        *,
        excluding_dataset_id: str | None = None,
    ) -> frozenset[StoredWebsiteSource]:
        """Return the workspace's distinct references to the given jobs, optionally outside one dataset.

        A job is named by provider and job identifier. Rows are streamed and filtered as they arrive, so
        memory holds at most the references to ``jobs``, not one entry per document or per workspace job.
        """
        statement = _website_source_info(workspace_id)
        if excluding_dataset_id is not None:
            statement = statement.where(Document.dataset_id != excluding_dataset_id)
        with self._session_factory() as session:
            return frozenset(
                source
                for info in session.scalars(statement.execution_options(yield_per=500))
                if (source := _stored_website_source(info)) is not None and (source.provider, source.job_id) in jobs
            )

    def get_hit_testing_document_filter(self, ref: DatasetRef, conditions: dict[str, object]) -> list[str]:
        """Resolve manual metadata filters only within the active owned document set."""

        model = MetadataFilteringCondition.model_validate(conditions)
        with self._session_factory() as session:
            return query_metadata_filter_document_ids(
                session,
                tenant_id=ref.tenant_id,
                dataset_ids=(ref.dataset_id,),
                logical_operator=model.logical_operator,
                conditions=model.conditions,
            ).get(ref.dataset_id, [])

    def get_retrieval_documents(
        self,
        ref: DatasetRef,
        document_ids: Sequence[str],
    ) -> dict[str, RetrievalDocumentRecord]:
        """Load detached presentation values for current, enabled documents in one owned batch."""

        if not document_ids:
            return {}
        with self._session_factory() as session:
            documents = session.scalars(
                select(Document)
                .join(Dataset, Dataset.id == Document.dataset_id)
                .where(
                    Document.id.in_(document_ids),
                    Document.dataset_id == ref.dataset_id,
                    Document.tenant_id == ref.tenant_id,
                    Dataset.tenant_id == ref.tenant_id,
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                    Document.indexing_status == IndexingStatus.COMPLETED,
                )
            )
            return {
                document.id: RetrievalDocumentRecord(
                    id=document.id,
                    doc_form=str(document.doc_form),
                    values={
                        "id": document.id,
                        "data_source_type": document.data_source_type,
                        "name": document.name,
                        "doc_type": document.doc_type,
                        "doc_metadata": document.doc_metadata,
                    },
                )
                for document in documents
            }

    def get_creation_dataset(
        self,
        ref: DatasetRef,
        *,
        actor_id: str,
        doc_form: str,
        indexing_technique: str | None,
    ) -> DocumentCreationDataset:
        with self._session_factory() as session:
            dataset = _require_dataset(session, ref)
            _require_actor(session, tenant_id=ref.tenant_id, actor_id=actor_id)
            _check_doc_form(dataset, doc_form, session=session)
            return DocumentCreationDataset(
                dataset.tenant_id,
                dataset.indexing_technique,
                dataset.embedding_model,
                dataset.embedding_model_provider,
            )

    def resolve_file_document_actor(self, ref: DatasetRef, *, fallback_actor_id: str) -> str:
        """Use the dataset creator while they remain a member; otherwise retain the admitted actor."""
        with self._session_factory() as session:
            dataset = _require_dataset(session, ref)
            creator = get_dataset_creator(dataset, session=session)
            if creator is not None:
                creator.set_tenant_id_with_session(ref.tenant_id, session=session)
                if creator.current_tenant_id == ref.tenant_id:
                    return creator.id
            fallback = _require_actor(session, tenant_id=ref.tenant_id, actor_id=fallback_actor_id)
            if fallback.current_tenant_id != ref.tenant_id:
                raise DocumentPersistenceDatasetNotFoundError()
            return fallback.id

    def persist_creation(
        self,
        ref: DatasetRef,
        config: DocumentWriteConfig,
        *,
        actor_id: str,
        initialize: bool,
        created_from: DocumentCreatedFrom,
        priority: bool,
        initial_permission: str | None = None,
    ) -> tuple[DocumentCreationProjection, DocumentIndexingJobs]:
        """Persist document rows and return work that may be published after commit."""
        with self._session_factory() as session:
            account = _require_actor(session, tenant_id=ref.tenant_id, actor_id=actor_id)
            dataset = (
                build_dataset_for_documents(ref, config, account, session)
                if initialize
                else _require_dataset(session, ref)
            )
            documents, batch, jobs = save_prepared_documents(
                dataset,
                config,
                account,
                created_from=created_from,
                session=session,
            )
            if initialize:
                identity = build_initialized_dataset_identity(documents[0].name)
                dataset.name = identity.name
                dataset.description = identity.description
                if initial_permission is not None:
                    dataset.permission = initial_permission
                session.flush()
            result = _created_response(dataset, documents, batch, session)
            session.commit()
            return result, jobs

    def delete_document(self, ref: DocumentRef) -> DocumentCleanupJob | DocumentBatchCleanupJob | None:
        """Remove the owned document row and return post-commit cleanup inputs."""
        with self._session_factory.begin() as session:
            document = _lock_document(session, ref)
            if document is None:
                return None
            file_ids = _document_cleanup_file_ids(document)
            if pending_upload_cleanup_ids(document.data_source_info_dict) or len(file_ids) > 1:
                cleanup = prepare_document_batch_cleanup(
                    ref.dataset,
                    (document,),
                    str(document.doc_form),
                    session,
                )
            else:
                cleanup = DocumentCleanupJob(
                    document_id=ref.document_id,
                    dataset_id=ref.dataset.dataset_id,
                    doc_form=str(document.doc_form),
                    file_id=file_ids[0] if file_ids else None,
                )
                session.delete(document)
            return cleanup

    def delete_documents(
        self,
        ref: DatasetRef,
        document_ids: Sequence[str],
    ) -> DocumentBatchCleanupJob | None:
        """Remove the owned documents and return post-commit cleanup inputs."""
        with self._session_factory.begin() as session:
            documents = _lock_documents(session, ref, document_ids)
            if not documents:
                return None
            cleanup = prepare_document_batch_cleanup(
                ref,
                documents,
                get_dataset_doc_form(_require_dataset(session, ref), session=session),
                session,
            )
            return cleanup

    def update_metadata(
        self,
        ref: DocumentRef,
        *,
        doc_type: str,
        doc_metadata: Mapping[str, object],
        updated_at: datetime.datetime,
    ) -> None:
        with self._session_factory.begin() as session:
            dataset = lock_metadata_dataset(session, ref.dataset)
            if dataset is None:
                raise DocumentPersistenceDatasetNotFoundError("Dataset not found.")
            document = lock_metadata_document(session, ref.dataset, ref.document_id)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            current = dict(document.doc_metadata or {})
            bound = lock_metadata_document_bindings(session, ref.dataset, ref.document_id)
            custom_values = {field.name: current[field.name] for _binding, field in bound if field.name in current}
            values = dict(doc_metadata)
            for field in BuiltInField:
                values.pop(field.value, None)
            if dataset.built_in_field_enabled:
                values.update({field.value: current[field.value] for field in BuiltInField if field.value in current})
            values.update(custom_values)
            document.doc_type = DocumentDocType(doc_type)
            document.doc_metadata = values
            document.updated_at = updated_at

    def rename_document(self, ref: DocumentRef, name: str) -> DocumentReadProjection:
        with self._session_factory.begin() as session:
            dataset = lock_metadata_dataset(session, ref.dataset)
            if dataset is None:
                raise DocumentPersistenceDatasetNotFoundError("Dataset not found.")
            document = lock_metadata_document(session, ref.dataset, ref.document_id)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            if dataset.built_in_field_enabled:
                document.doc_metadata = {
                    **(document.doc_metadata or {}),
                    BuiltInField.document_name.value: name,
                }
            document.name = name
            file_id = document.data_source_info_dict.get("upload_file_id")
            if isinstance(file_id, str):
                session.execute(
                    update(UploadFile)
                    .where(UploadFile.id == file_id, UploadFile.tenant_id == ref.dataset.tenant_id)
                    .values(name=name)
                )
            session.flush()
            return load_document_read_projections((document,), session=session)[0]

    def pause_document(self, ref: DocumentRef, *, actor_id: str) -> None:
        with self._session_factory.begin() as session:
            document = _lock_document(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            if document.indexing_status not in {
                IndexingStatus.WAITING,
                IndexingStatus.PARSING,
                IndexingStatus.CLEANING,
                IndexingStatus.SPLITTING,
                IndexingStatus.INDEXING,
            }:
                raise DocumentPersistenceInvalidStateError("Cannot pause completed document.")
            document.is_paused = True
            document.paused_by = actor_id
            document.paused_at = naive_utc_now()

    def recover_document(self, ref: DocumentRef) -> None:
        with self._session_factory() as session:
            document = _lock_document(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            if not document.is_paused:
                raise DocumentPersistenceInvalidStateError("Document is not in paused status.")
            document.is_paused = False
            document.paused_by = None
            document.paused_at = None
            session.commit()

    def retry_documents(
        self,
        ref: DatasetRef,
        document_ids: Sequence[str],
        *,
        actor_id: str,
    ) -> DocumentRetryBatch | None:
        """Retry locked body-index failures and return only the documents actually enqueued."""

        with self._session_factory() as session:
            documents = _lock_documents(session, ref, document_ids)
            if not documents:
                return None
            documents = [
                document
                for document in documents
                if not document.archived and document.indexing_status == IndexingStatus.ERROR
            ]
            if not documents:
                return None
            # This value is the generation token fail_retry_dispatch compares
            # by equality. processing_started_at is a plain DateTime, which
            # MySQL stores (and rounds) at second precision, so the token is
            # produced without microseconds to match on every backend.
            retry_started_at = naive_utc_now().replace(microsecond=0)
            for document in documents:
                document.indexing_status = IndexingStatus.WAITING
                document.processing_started_at = retry_started_at
                document.error = None
                document.enabled = True
                document.disabled_at = None
                document.disabled_by = None
            ids = tuple(document.id for document in documents)
            session.commit()
            return DocumentRetryBatch(ids, retry_started_at)

    def fail_retry_dispatch(self, ref: DatasetRef, batch: DocumentRetryBatch) -> None:
        """Fail only the retry generation whose broker dispatch was not confirmed."""

        with self._session_factory() as session:
            documents = _lock_documents(session, ref, batch.document_ids)
            stopped_at = naive_utc_now()
            for document in documents:
                if (
                    document.indexing_status == IndexingStatus.WAITING
                    and document.processing_started_at == batch.started_at
                ):
                    document.indexing_status = IndexingStatus.ERROR
                    document.error = "Document retry could not be queued."
                    document.stopped_at = stopped_at
            session.commit()

    def change_status(
        self,
        ref: DatasetRef,
        document_ids: Sequence[str],
        *,
        action: DocumentStatusAction,
        actor_id: str,
    ) -> DocumentStatusMutation:
        with self._session_factory() as session:
            documents = _lock_documents(session, ref, document_ids)
            now = naive_utc_now()
            indexing_ids: list[str] = []
            previous_by_id: dict[str, _DocumentStatusSnapshot] = {}
            for document in documents:
                previous = _status_snapshot(document)
                was_active = bool(document.enabled and not document.archived)
                if action == "enable":
                    if not document.enabled:
                        document.enabled = True
                        document.disabled_at = None
                        document.disabled_by = None
                        document.updated_at = now
                elif action == "disable":
                    if not document.completed_at or document.indexing_status != IndexingStatus.COMPLETED:
                        raise DocumentPersistenceInvalidStateError(f"Document: {document.name} is not completed.")
                    if document.enabled:
                        document.enabled = False
                        document.disabled_at = now
                        document.disabled_by = actor_id
                        document.updated_at = now
                elif action == "archive":
                    if not document.archived:
                        document.archived = True
                        document.archived_at = now
                        document.archived_by = actor_id
                        document.updated_at = now
                elif action == "un_archive":
                    if document.archived:
                        document.archived = False
                        document.archived_at = None
                        document.archived_by = None
                        document.updated_at = now
                else:
                    raise DocumentPersistenceInvalidStateError(f"Invalid action: {action}")

                is_active = bool(document.enabled and not document.archived)
                if is_active != was_active:
                    indexing_ids.append(document.id)
                    previous_by_id[document.id] = previous
            session.flush()
            rollbacks: list[DocumentStatusRollback] = []
            for document in documents:
                previous = previous_by_id.get(document.id)
                if previous is None:
                    continue
                session.refresh(
                    document,
                    attribute_names=[
                        "enabled",
                        "disabled_at",
                        "disabled_by",
                        "archived",
                        "archived_at",
                        "archived_by",
                        "updated_at",
                    ],
                )
                applied = _status_snapshot(document)
                rollbacks.append(
                    DocumentStatusRollback(
                        document_id=document.id,
                        applied_updated_at=applied.updated_at,
                        applied_enabled=applied.enabled,
                        applied_disabled_at=applied.disabled_at,
                        applied_disabled_by=applied.disabled_by,
                        applied_archived=applied.archived,
                        applied_archived_at=applied.archived_at,
                        applied_archived_by=applied.archived_by,
                        enabled=previous.enabled,
                        disabled_at=previous.disabled_at,
                        disabled_by=previous.disabled_by,
                        archived=previous.archived,
                        archived_at=previous.archived_at,
                        archived_by=previous.archived_by,
                        updated_at=previous.updated_at,
                    )
                )
            session.commit()
            return DocumentStatusMutation(
                indexing_document_ids=tuple(indexing_ids),
                rollbacks=tuple(rollbacks),
            )

    def rollback_status_change(
        self,
        ref: DatasetRef,
        rollbacks: Sequence[DocumentStatusRollback],
    ) -> tuple[str, ...]:
        """Restore only status rows still owned by the failed post-commit dispatch."""

        if not rollbacks:
            return ()
        by_id = {rollback.document_id: rollback for rollback in rollbacks}
        restored: list[str] = []
        with self._session_factory() as session:
            for document in _lock_documents(session, ref, tuple(by_id)):
                rollback = by_id[document.id]
                if (
                    document.updated_at != rollback.applied_updated_at
                    or bool(document.enabled) != rollback.applied_enabled
                    or document.disabled_at != rollback.applied_disabled_at
                    or document.disabled_by != rollback.applied_disabled_by
                    or bool(document.archived) != rollback.applied_archived
                    or document.archived_at != rollback.applied_archived_at
                    or document.archived_by != rollback.applied_archived_by
                ):
                    continue
                document.enabled = rollback.enabled
                document.disabled_at = rollback.disabled_at
                document.disabled_by = rollback.disabled_by
                document.archived = rollback.archived
                document.archived_at = rollback.archived_at
                document.archived_by = rollback.archived_by
                document.updated_at = rollback.updated_at
                restored.append(document.id)
            session.commit()
        return tuple(restored)

    def sync_website(self, ref: DocumentRef) -> None:
        with self._session_factory() as session:
            document = _lock_document(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            if document.archived:
                raise DocumentPersistenceArchivedError("Document is archived.")
            if document.data_source_type != DataSourceType.WEBSITE_CRAWL:
                raise DocumentPersistenceInvalidStateError("Document is not a website document.")
            document.indexing_status = IndexingStatus.WAITING
            document.error = None
            data_source_info = document.data_source_info_dict
            data_source_info["mode"] = "scrape"
            document.data_source_info = json.dumps(data_source_info, ensure_ascii=False)
            session.commit()

    def sync_notion(self, ref: DocumentRef) -> None:
        """Mark one owned Notion document waiting before publishing its sync task."""

        with self._session_factory() as session:
            document = _lock_document(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            if document.archived:
                raise DocumentPersistenceArchivedError("Document is archived.")
            if document.data_source_type != DataSourceType.NOTION_IMPORT:
                raise DocumentPersistenceInvalidStateError("Document is not a Notion document.")
            source_info = dict(_mapping(document.data_source_info) or {})
            recoverable_index = document.completed_at is not None and (
                document.indexing_status == IndexingStatus.COMPLETED
                or (
                    document.indexing_status == IndexingStatus.WAITING
                    and source_info.get(_NOTION_SYNC_RECOVERABLE_INDEX_KEY) is True
                )
            )
            if recoverable_index:
                source_info[_NOTION_SYNC_RECOVERABLE_INDEX_KEY] = True
            else:
                # ``completed_at`` predates the current attempt and may survive
                # an older failed cleanup. It is not evidence that the vector
                # index is still published unless the current waiting attempt
                # already carries the explicit recovery marker.
                source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
                document.completed_at = None
            document.data_source_info = json.dumps(source_info, ensure_ascii=False)
            document.indexing_status = IndexingStatus.WAITING
            document.error = None
            session.commit()

    def complete_unchanged_notion_sync(
        self,
        ref: DocumentRef,
        *,
        expected_source_info: Mapping[str, object],
    ) -> UnchangedNotionSyncOutcome:
        """Keep healthy indexed material when a Notion source has not changed."""

        with self._session_factory.begin() as session:
            document = require_indexing_document(session, ref, lock=True)
            if (
                document.data_source_type != DataSourceType.NOTION_IMPORT
                or document.archived
                or not document.enabled
                or document.is_paused
            ):
                raise DocumentPersistenceInvalidStateError("Document is not eligible for Notion sync.")
            # A stale or duplicate task must not overwrite a newer indexing
            # attempt or a replacement Notion source with the same timestamp.
            if document.indexing_status != IndexingStatus.WAITING:
                return UnchangedNotionSyncOutcome.STALE
            source_info = dict(_mapping(document.data_source_info) or {})
            if source_info != dict(expected_source_info):
                return UnchangedNotionSyncOutcome.STALE
            if document.completed_at is None or source_info.get(_NOTION_SYNC_RECOVERABLE_INDEX_KEY) is not True:
                return UnchangedNotionSyncOutcome.REQUIRES_INDEXING
            source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
            document.data_source_info = json.dumps(source_info, ensure_ascii=False)
            document.indexing_status = IndexingStatus.COMPLETED
            document.completed_at = naive_utc_now()
            document.error = None
            return UnchangedNotionSyncOutcome.COMPLETED

    def begin_notion_sync_cleanup(
        self,
        ref: DocumentRef,
        *,
        expected_source_info: Mapping[str, object],
    ) -> NotionCleanupOutcome:
        """Persist the point after which a previous Notion index is not recoverable.

        The caller must still own the indexing lease and invoke this method
        before removing vector entries or segments. A matching WAITING attempt
        becomes CLEANING and loses both its recovery marker and ``completed_at``;
        a newer source or state remains untouched.
        """

        with self._session_factory.begin() as session:
            document = _lock_document(session, ref)
            if document is None:
                return NotionCleanupOutcome.STALE
            if (
                document.data_source_type != DataSourceType.NOTION_IMPORT
                or document.archived
                or not document.enabled
                or document.is_paused
                or document.indexing_status != IndexingStatus.WAITING
            ):
                return NotionCleanupOutcome.STALE
            source_info = dict(_mapping(document.data_source_info) or {})
            if source_info != dict(expected_source_info):
                return NotionCleanupOutcome.STALE
            source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
            document.data_source_info = json.dumps(source_info, ensure_ascii=False)
            document.indexing_status = IndexingStatus.CLEANING
            document.completed_at = None
            document.error = None
            return NotionCleanupOutcome.CLEANING

    def resolve_notion_sync_preflight_failure(
        self,
        ref: DocumentRef,
        *,
        expected_source_info: Mapping[str, object],
        error: str,
    ) -> NotionPreflightFailureOutcome:
        """Conditionally finish a Notion sync that failed before index cleanup.

        Preconditions: the caller still owns the document indexing lease and no
        existing segments or index entries have been removed. Postconditions: a
        matching WAITING document with a previously completed index becomes
        COMPLETED again; a matching first index becomes ERROR; a newer source or
        state is unchanged and reports ``stale``. The tenant and dataset owner
        chain is locked for every update.
        """

        with self._session_factory.begin() as session:
            document = _lock_document(session, ref)
            if document is None:
                return NotionPreflightFailureOutcome.STALE
            if (
                document.data_source_type != DataSourceType.NOTION_IMPORT
                or document.archived
                or not document.enabled
                or document.is_paused
                or document.indexing_status != IndexingStatus.WAITING
            ):
                return NotionPreflightFailureOutcome.STALE
            source_info = dict(_mapping(document.data_source_info) or {})
            if source_info != dict(expected_source_info):
                return NotionPreflightFailureOutcome.STALE
            had_recoverable_index = source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None) is True
            recoverable_index = document.completed_at is not None and had_recoverable_index
            document.data_source_info = json.dumps(source_info, ensure_ascii=False)
            if recoverable_index:
                document.indexing_status = IndexingStatus.COMPLETED
                document.error = None
                return NotionPreflightFailureOutcome.RESTORED
            document.indexing_status = IndexingStatus.ERROR
            document.error = error
            document.stopped_at = naive_utc_now()
            return NotionPreflightFailureOutcome.FAILED

    def enable_summary(self, ref: DatasetRef, document_ids: Sequence[str]) -> int:
        unique_ids = tuple(dict.fromkeys(document_ids))
        if not unique_ids:
            return 0
        with self._session_factory() as session:
            documents = [
                document
                for document in _lock_documents(session, ref, unique_ids)
                if document.doc_form != IndexStructureType.QA_INDEX
            ]
            dataset = session.scalar(
                dataset_for_tenant_query(tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
                .execution_options(populate_existing=True)
                .limit(1)
            )
            if dataset is None:
                return 0
            for document in documents:
                document.need_summary = True
            session.commit()
            return len(documents)

    def get_summary_configuration(self, ref: DatasetRef) -> DocumentSummaryConfiguration | None:
        with self._session_factory() as session:
            dataset = get_dataset_for_tenant(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
            if dataset is None:
                return None
            return DocumentSummaryConfiguration(
                indexing_technique=str(dataset.indexing_technique) if dataset.indexing_technique else None,
                enabled=bool(dataset.summary_index_setting and dataset.summary_index_setting.get("enable")),
            )

    def get_pipeline_dataset(self, pipeline: Pipeline, *, session: Session, dataset_id: str) -> Dataset | None:
        """Read within the pipeline caller's transaction, including uncommitted changes."""
        return get_pipeline_dataset(pipeline, session=session, dataset_id=dataset_id)

    def prepare_pipeline_replacement(self, session: Session, ref: DocumentRef) -> None:
        """Mark the document waiting in the caller's transaction if it belongs to the admitted dataset."""
        document = require_indexing_document(session, ref, lock=True)
        document.indexing_status = IndexingStatus.WAITING

    def next_document_position(self, session: Session, *, workspace_id: str, dataset_id: str) -> int:
        return get_documents_position(session, tenant_id=workspace_id, dataset_id=dataset_id)

    @staticmethod
    def lock_new_upload_file_references(
        session: Session,
        *,
        workspace_id: str,
        datasource_type: str,
        payloads: Sequence[Mapping[str, object]],
    ) -> None:
        file_ids = {file_id for payload in payloads for file_id in trusted_upload_file_ids(payload)}
        if datasource_type == DataSourceType.LOCAL_FILE:
            for payload in payloads:
                file_id = resolve_local_file_record_id(payload)
                if not file_id:
                    raise ValueError("A local file datasource requires an upload file reference")
                file_ids.add(file_id)
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=workspace_id,
            upload_file_ids=tuple(sorted(file_ids)),
        )

    def find_ref(self, *, workspace_id: str, document_id: str) -> DocumentRef | None:
        """Resolve a document to its complete tenant-owned reference."""
        with self._session_factory() as session:
            document = session.scalar(
                select(Document).where(Document.id == document_id, Document.tenant_id == workspace_id)
            )
            if document is None:
                return None
            return DatasetRef(workspace_id, document.dataset_id).document(document.id)

    def get_state(self, ref: DocumentRef) -> DocumentState | None:
        with self._session_factory() as session:
            document = _get_document(session, ref)
            if document is None:
                return None
            return _document_state(document)

    def get_states(self, ref: DatasetRef, document_ids: Sequence[str]) -> tuple[DocumentState, ...]:
        unique_ids = tuple(dict.fromkeys(document_ids))
        if not unique_ids:
            return ()
        with self._session_factory() as session:
            documents = session.scalars(
                select(Document).where(
                    Document.id.in_(unique_ids),
                    Document.dataset_id == ref.dataset_id,
                    Document.tenant_id == ref.tenant_id,
                )
            ).all()
            return tuple(_document_state(document) for document in documents)

    def list_documents(self, ref: DatasetRef, query: DocumentListFilter) -> DocumentPageProjection:
        """Return a detached page with all document-owned read projections."""

        with self._session_factory() as session:
            dataset = _require_dataset(session, ref)
            statement = select(Document).where(
                Document.dataset_id == ref.dataset_id,
                Document.tenant_id == ref.tenant_id,
            )
            statement = apply_document_display_status_filter(statement, query.status)
            if query.search:
                statement = statement.where(Document.name.like(f"%{query.search}%"))
            direction = sa.desc if query.sort.startswith("-") else sa.asc
            sort = query.sort.removeprefix("-")
            if sort == "hit_count":
                hits = (
                    select(DocumentSegment.document_id, sa.func.sum(DocumentSegment.hit_count).label("total_hit_count"))
                    .where(
                        DocumentSegment.dataset_id == ref.dataset_id,
                        DocumentSegment.tenant_id == ref.tenant_id,
                    )
                    .group_by(DocumentSegment.document_id)
                    .subquery()
                )
                statement = statement.outerjoin(hits, hits.c.document_id == Document.id).order_by(
                    direction(sa.func.coalesce(hits.c.total_hit_count, 0)),
                    direction(Document.position),
                )
            elif sort == "created_at":
                statement = statement.order_by(direction(Document.created_at), direction(Document.position))
            else:
                statement = statement.order_by(sa.desc(Document.created_at), sa.desc(Document.position))
            page = paginate_query(statement, session=session, page=query.page, per_page=query.limit, max_per_page=100)
            documents = list(page.items)
            if query.fetch:
                counts = get_document_segment_counts(session, documents)
                for document in documents:
                    document.completed_segments, document.total_segments = counts.get(document.id, (0, 0))
            values = load_document_read_projections(documents, session=session)
            summary_enabled = bool(
                dataset.summary_index_setting and dataset.summary_index_setting.get("enable") is True
            )
            summary_document_ids = [document.id for document in documents if document.need_summary is True]
            summary_statuses = (
                get_documents_summary_index_status(
                    session,
                    document_ids=summary_document_ids,
                    tenant_id=ref.tenant_id,
                    dataset_id=ref.dataset_id,
                )
                if summary_enabled and summary_document_ids
                else {}
            )
            values = tuple(
                replace(
                    value,
                    summary_index_status=(
                        summary_statuses.get(value.id) if summary_enabled and value.need_summary is True else None
                    ),
                )
                for value in values
            )
            return DocumentPageProjection(
                documents=values,
                has_more=page.has_next,
                limit=page.per_page,
                total=page.total,
                page=page.page,
            )

    def get_indexing_status(self, ref: DocumentRef) -> IndexingStatusRecord:
        with self._session_factory() as session:
            document = _get_document(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            counts = get_document_segment_counts(session, [document])
            return _indexing_status_values(document, counts.get(document.id, (0, 0)))

    def get_batch_indexing_status(self, ref: DatasetRef, batch: str) -> IndexingStatuses:
        with self._session_factory() as session:
            documents = list(
                session.scalars(
                    select(Document).where(
                        Document.tenant_id == ref.tenant_id,
                        Document.dataset_id == ref.dataset_id,
                        Document.batch == batch,
                    )
                ).all()
            )
            if not documents:
                raise DocumentPersistenceNotFoundError("Documents not found.")
            counts = get_document_segment_counts(session, documents)
            values = [_indexing_status_values(document, counts.get(document.id, (0, 0))) for document in documents]
            return {"data": values}

    def get_execution_log(self, ref: DocumentRef) -> dict[str, Any]:
        with self._session_factory() as session:
            if _get_document(session, ref) is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            log = latest_document_execution_log(session, ref.document_id)
            if log is None:
                return {}
            return {
                "datasource_info": json.loads(log.datasource_info),
                "datasource_type": log.datasource_type,
                "input_data": log.input_data,
                "datasource_node_id": log.datasource_node_id,
            }

    def get_upload_file_ids(self, dataset_ref: DatasetRef, document_ids: Sequence[str]) -> dict[str, str] | None:
        """Return upload ownership for a complete set of file-backed documents.

        ``dataset_ref`` is the required complete tenant/dataset scope. Success
        returns one upload id for every unique document, including an empty mapping
        for an empty request. ``None`` means at least one document is missing,
        foreign-scoped, unsupported, or lacks a valid file reference. Legacy uploads
        use ``upload_file_id``; converted pipeline documents use their local-file
        reference. This read does not validate that the UploadFile still exists.
        """
        unique_ids = tuple(dict.fromkeys(document_ids))
        if not unique_ids:
            return {}
        with self._session_factory() as session:
            documents = session.scalars(
                select(Document).where(
                    Document.id.in_(unique_ids),
                    Document.dataset_id == dataset_ref.dataset_id,
                    Document.tenant_id == dataset_ref.tenant_id,
                )
            ).all()
        if len(documents) != len(unique_ids):
            return None
        result: dict[str, str] = {}
        for document in documents:
            source_type = str(document.data_source_type)
            source_info = document.data_source_info_dict
            if source_type == "upload_file":
                upload_file_id = source_info.get("upload_file_id")
            elif source_type == "local_file":
                upload_file_id = resolve_local_file_record_id(source_info)
            else:
                return None
            if not upload_file_id:
                return None
            result[document.id] = str(upload_file_id)
        return result

    def get_indexing_document(self, ref: DocumentRef) -> IndexingDocument:
        with self._session_factory() as session:
            document = require_indexing_document(session, ref)
            rule = get_document_process_rule(document, session=session)
            return IndexingDocument(
                source=StoredSource.from_document(_estimate_document_record(document)),
                processing_rule=rule.to_dict() if rule else {},
                doc_language=document.doc_language or "English",
                need_summary=bool(document.need_summary),
            )

    def pipeline_inputs(
        self, dataset_id: str, document_id: str, original_document_id: str = ""
    ) -> tuple[Dataset | None, Document | None, list[str]]:
        """Load detached processor inputs without holding a connection across vector I/O."""
        with self._session_factory() as session:
            dataset = session.get(Dataset, dataset_id)
            if dataset is None or not document_id:
                return dataset, None, []
            scope = DatasetRef(dataset.tenant_id, dataset.id)
            if not original_document_id:
                return dataset, _get_document(session, scope.document(document_id)), []
            document = require_indexing_document(session, scope.document(document_id))
            if original_document_id != document_id:
                require_indexing_document(session, scope.document(original_document_id))
            ids = session.scalars(
                select(DocumentSegment.index_node_id).where(
                    DocumentSegment.tenant_id == scope.tenant_id,
                    DocumentSegment.dataset_id == scope.dataset_id,
                    DocumentSegment.document_id == original_document_id,
                )
            )
            return dataset, document, [node for node in ids if node]

    def pipeline_child_ids(self, dataset: Dataset, node_ids: Sequence[str]) -> list[str]:
        with self._session_factory() as session:
            return child_node_ids_for_segments(session, dataset, node_ids)

    def remove_pipeline_segments(self, ref: DocumentRef, *, child_ids: Sequence[str]) -> None:
        with self._session_factory.begin() as session:
            require_indexing_document(session, ref, lock=True)
            if child_ids:
                session.execute(
                    delete(ChildChunk).where(
                        ChildChunk.tenant_id == ref.dataset.tenant_id,
                        ChildChunk.dataset_id == ref.dataset.dataset_id,
                        ChildChunk.document_id == ref.document_id,
                        ChildChunk.index_node_id.in_(child_ids),
                    )
                )
            session.execute(
                delete(DocumentSegment).where(
                    DocumentSegment.tenant_id == ref.dataset.tenant_id,
                    DocumentSegment.dataset_id == ref.dataset.dataset_id,
                    DocumentSegment.document_id == ref.document_id,
                )
            )

    def complete_pipeline_index(
        self, ref: DocumentRef, *, latency: float, need_summary: bool, initial_index_struct: str | None
    ) -> None:
        with self._session_factory.begin() as session:
            lock_index_target(session, ref, initial_index_struct)
            document = _lock_document_row(session, ref)
            if document is None:
                raise DocumentPersistenceNotFoundError("Document not found.")
            scope = (
                DocumentSegment.tenant_id == ref.dataset.tenant_id,
                DocumentSegment.dataset_id == ref.dataset.dataset_id,
                DocumentSegment.document_id == ref.document_id,
            )
            document.word_count = session.scalar(select(func.sum(DocumentSegment.word_count)).where(*scope)) or 0
            document.completed_at = naive_utc_now()
            document.indexing_latency = latency
            document.indexing_status = IndexingStatus.COMPLETED
            document.is_paused = False
            document.paused_by = None
            document.paused_at = None
            document.need_summary = need_summary
            session.execute(
                update(DocumentSegment)
                .where(*scope)
                .values(
                    status=SegmentStatus.COMPLETED,
                    enabled=True,
                    completed_at=document.completed_at,
                )
            )

    def get_indexing_models(self, ref: DocumentRef) -> tuple[Dataset, Document]:
        """Detached legacy processor inputs; never pass them to another thread."""
        with self._session_factory() as session:
            document = require_indexing_document(session, ref)
            dataset = get_dataset_for_tenant(
                session, tenant_id=ref.dataset.tenant_id, dataset_id=ref.dataset.dataset_id
            )
            assert dataset is not None
            return dataset, document

    def get_indexing_dataset(self, dataset_ref: DatasetRef) -> Dataset | None:
        """Detached dataset for index cleanup after the document row may already be gone.

        None means the dataset was deleted too, so dataset cleanup owns its whole index.
        """
        with self._session_factory() as session:
            return get_dataset_for_tenant(session, tenant_id=dataset_ref.tenant_id, dataset_id=dataset_ref.dataset_id)

    def get_indexing_user(self, ref: DocumentRef) -> Account:
        with self._session_factory() as session:
            document = require_indexing_document(session, ref)
            account = session.get(Account, document.created_by)
            if account is None:
                raise ValueError("no current user found")
            account.set_tenant_id_with_session(ref.dataset.tenant_id, session=session)
            return account

    def mark_splitting(self, ref: DocumentRef, *, source_version: str | None = None) -> None:
        with self._session_factory.begin() as session:
            document = require_indexing_document(session, ref, lock=True)
            if document.data_source_type == DataSourceType.NOTION_IMPORT:
                source_info = dict(_mapping(document.data_source_info) or {})
                source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
                if source_version is None:
                    source_info.pop(_PENDING_NOTION_SOURCE_VERSION_KEY, None)
                else:
                    source_info[_PENDING_NOTION_SOURCE_VERSION_KEY] = source_version
                document.data_source_info = json.dumps(source_info)
            document.indexing_status = IndexingStatus.SPLITTING
            document.parsing_completed_at = naive_utc_now()

    def complete_indexing(
        self,
        ref: DocumentRef,
        *,
        tokens: int,
        latency: float,
    ) -> None:
        with self._session_factory.begin() as session:
            document = require_indexing_document(session, ref, lock=True)
            if document.data_source_type == DataSourceType.NOTION_IMPORT:
                source_info = dict(_mapping(document.data_source_info) or {})
                source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
                pending_source_version = source_info.pop(_PENDING_NOTION_SOURCE_VERSION_KEY, None)
                if isinstance(pending_source_version, str):
                    source_info["last_edited_time"] = pending_source_version
                document.data_source_info = json.dumps(source_info)
            document.indexing_status = IndexingStatus.COMPLETED
            document.tokens = tokens
            document.indexing_latency = latency
            document.completed_at = naive_utc_now()
            document.error = None

    def fail_indexing(self, ref: DocumentRef, error: str) -> None:
        try:
            with self._session_factory.begin() as session:
                document = require_indexing_document(session, ref, lock=True)
                if document.data_source_type == DataSourceType.NOTION_IMPORT:
                    source_info = dict(_mapping(document.data_source_info) or {})
                    source_info.pop(_NOTION_SYNC_RECOVERABLE_INDEX_KEY, None)
                    source_info.pop(_PENDING_NOTION_SOURCE_VERSION_KEY, None)
                    document.data_source_info = json.dumps(source_info)
                document.indexing_status = IndexingStatus.ERROR
                document.error = error
                document.stopped_at = naive_utc_now()
        except DocumentIsDeletedPausedError:
            return

    def exists(self, *, workspace_id: str, dataset_id: str, document_id: str) -> bool:
        with self._session_factory() as session:
            return bool(
                session.scalar(
                    select(
                        exists().where(
                            Document.tenant_id == workspace_id,
                            Document.dataset_id == dataset_id,
                            Document.id == document_id,
                        )
                    )
                )
            )

    def mark_failed(self, *, workspace_id: str, dataset_id: str, document_id: str, error: str) -> None:
        with self._session_factory.begin() as session:
            session.execute(
                update(Document)
                .where(
                    Document.tenant_id == workspace_id,
                    Document.dataset_id == dataset_id,
                    Document.id == document_id,
                )
                .values(
                    indexing_status=IndexingStatus.ERROR,
                    error=error,
                )
            )

    def get_converted_website_source(self, ref: DocumentRef) -> StoredSource:
        """Load the legacy crawl identity for a pipeline replay from its owning document."""
        with self._session_factory() as session:
            document = _get_document(session, ref)
            if (
                document is None
                or document.data_source_type != DataSourceType.WEBSITE_CRAWL
                or document.created_from == DocumentCreatedFrom.RAG_PIPELINE
                or document.data_source_info_dict.get("source_document_id") != ref.document_id
            ):
                raise ValueError("Converted website document not found")
            return StoredSource(ref, document.data_source_type, document.data_source_info_dict, document.doc_form)

    def get_estimate_document(self, document_ref: DocumentRef) -> EstimateDocumentRecord | None:
        with self._session_factory() as session:
            document = _get_document(session, document_ref)
            return _estimate_document_record(document) if document is not None else None

    def list_estimate_documents_by_batch(
        self, dataset_ref: DatasetRef, batch: str
    ) -> tuple[EstimateDocumentRecord, ...]:
        with self._session_factory() as session:
            documents = session.scalars(
                select(Document).where(
                    Document.tenant_id == dataset_ref.tenant_id,
                    Document.dataset_id == dataset_ref.dataset_id,
                    Document.batch == batch,
                )
            ).all()
            return tuple(_estimate_document_record(document) for document in documents)

    def get_sync_document(self, document_ref: DocumentRef) -> SyncDocumentRecord | None:
        with self._session_factory() as session:
            document = _get_document(session, document_ref)
            if document is None:
                return None
            return SyncDocumentRecord(id=document.id, data_source_type=str(document.data_source_type))

    def list_active_notion_refs(self, dataset_ref: DatasetRef) -> tuple[DocumentRef, ...]:
        with self._session_factory() as session:
            return tuple(
                dataset_ref.document(document_id)
                for document_id in session.scalars(
                    select(Document.id).where(
                        Document.tenant_id == dataset_ref.tenant_id,
                        Document.dataset_id == dataset_ref.dataset_id,
                        Document.data_source_type == "notion_import",
                        Document.enabled.is_(True),
                        Document.archived.is_(False),
                    )
                ).all()
            )

    def list_bound_notion_page_ids(self, dataset_ref: DatasetRef) -> frozenset[str]:
        page_ids: set[str] = set()
        with self._session_factory() as session:
            documents = session.scalars(
                select(Document).where(
                    Document.tenant_id == dataset_ref.tenant_id,
                    Document.dataset_id == dataset_ref.dataset_id,
                    Document.data_source_type == "notion_import",
                    Document.enabled.is_(True),
                )
            ).all()
        for document in documents:
            source_info = _mapping(document.data_source_info)
            if source_info is None:
                continue
            page_id = source_info.get("notion_page_id")
            if isinstance(page_id, str) and page_id:
                page_ids.add(page_id)
        return frozenset(page_ids)


def _website_source_info(workspace_id: str) -> Select[tuple[str | None]]:
    return select(Document.data_source_info).where(
        Document.tenant_id == workspace_id,
        Document.data_source_type == DataSourceType.WEBSITE_CRAWL,
    )


def _stored_website_source(data_source_info: str | None) -> StoredWebsiteSource | None:
    """Parse a document's stored source, or return None when it does not name a crawl job.

    A job identifier containing a path separator or NUL was never written by a crawl, so it names no job.
    """
    if not data_source_info:
        return None
    try:
        decoded = json.loads(data_source_info)
    except ValueError:
        return None
    if not isinstance(decoded, Mapping):
        return None
    provider = decoded.get("provider")
    job_id = decoded.get("job_id")
    provider_instance_id = decoded.get("provider_instance_id")
    if provider not in WebsiteCrawlProvider or not isinstance(job_id, str) or not job_id:
        return None
    if any(char in job_id for char in _JOB_ID_UNSAFE_CHARACTERS):
        return None
    if provider_instance_id is not None and not is_provider_instance_id(provider_instance_id):
        return None
    return StoredWebsiteSource(
        provider=WebsiteCrawlProvider(provider), job_id=job_id, provider_instance_id=provider_instance_id
    )
