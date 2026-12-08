"""Documents over the remote KnowledgeFS service and Dify's file storage."""

from collections.abc import Generator, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from services.knowledge_fs.document_detail.contracts import DocumentRevisionPage
from services.knowledge_fs.documents.contracts import (
    BackgroundTask,
    BackgroundTaskPage,
    BulkAvailabilityResult,
    BulkDeletionAccepted,
    BulkJob,
    CompilationJob,
    DeletionAccepted,
    DeletionJob,
    Document,
    DocumentAvailabilityChange,
    DocumentDeletionRequest,
    DocumentMetadata,
    DocumentPage,
    DocumentReindexResult,
    DocumentReindexTarget,
    DownloadableFile,
    KnowledgeFSBackgroundTaskKind,
    KnowledgeFSBackgroundTaskOperation,
    KnowledgeFSBackgroundTaskState,
    KnowledgeFSBulkDeletionStatus,
    KnowledgeFSBulkJobStatus,
    KnowledgeFSBulkJobType,
    KnowledgeFSCompilationStage,
    KnowledgeFSDeletionCheckpoint,
    KnowledgeFSDeletionMode,
    KnowledgeFSDeletionRunState,
    KnowledgeFSDeletionTargetType,
    KnowledgeFSDocumentAvailabilityFailureStatus,
    KnowledgeFSDocumentDisplayStatus,
    KnowledgeFSDocumentParserStatus,
    KnowledgeFSDocumentReindexStatus,
    KnowledgeFSLogicalDocumentStatus,
    KnowledgeFSMetadataFieldType,
    KnowledgeFSSemanticEnrichmentState,
    LogicalDocument,
    LogicalDocumentPage,
    MetadataField,
    MetadataFieldDeletion,
    MetadataFieldPage,
    ResolvedDocumentReference,
)
from services.knowledge_fs.documents.errors import (
    DocumentArchiveTooLargeError,
    DocumentFileNotFoundError,
    DocumentFileStorageUnavailableError,
)
from services.knowledge_fs.download_service import (
    KnowledgeFSDownloadObjectNotFoundError,
    KnowledgeFSDownloadService,
    KnowledgeFSDownloadTooLargeError,
    KnowledgeFSDownloadUnavailableError,
)
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.product_dto import KnowledgeFSDocumentDownloadDescriptor
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse
from services.knowledge_fs.space_access.contracts import SpaceGrant

_IDEMPOTENCY_HEADER = "Idempotency-Key"


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


def _items_or_data() -> AliasChoices:
    return AliasChoices("data", "items")


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _DocumentReply(_Reply):
    id: str
    knowledge_space_id: str
    filename: str
    metadata: dict[str, object]
    mime_type: str
    object_key: str
    parser_status: KnowledgeFSDocumentParserStatus
    sha256: str
    size_bytes: int = Field(ge=0)
    source_id: str | None = None
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime | None = None


class _DocumentPageReply(_Reply):
    data: list[_DocumentReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _RevisionReply(_Reply):
    activated_at: datetime | None = None
    content_hash: str
    created_at: datetime
    document_asset_id: str
    document_asset_version: int = Field(ge=1)
    document_id: str
    knowledge_space_id: str
    mime_type: str
    revision: int = Field(ge=1)
    size_bytes: int = Field(ge=0)
    state: KnowledgeFSDocumentRevisionState


class _RevisionPageReply(_Reply):
    data: list[_RevisionReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _TaskDocumentFailureReply(_Reply):
    document_id: str
    document_title: str | None = None
    error_code: str
    error_message: str
    failure: KnowledgeFSPublicFailureResponse
    job_id: str | None = None


class _SemanticEnrichmentReply(_Reply):
    error_code: str | None = None
    error_message: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    nodes_completed: int = Field(ge=0)
    nodes_total: int | None = Field(default=None, ge=0)
    provider_calls: int | None = Field(default=None, ge=0)
    provider_calls_maximum: int | None = Field(default=None, ge=0)
    state: KnowledgeFSSemanticEnrichmentState
    updated_at: datetime | None = None


class _BackgroundTaskReply(_Reply):
    can_cancel: bool
    can_retry: bool
    completed_at: datetime | None = None
    created_at: datetime
    document_id: str | None = None
    document_title: str | None = None
    document_revision: int | None = Field(default=None, ge=1)
    error_code: str | None = None
    error_message: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    failures: list[_TaskDocumentFailureReply] | None = None
    id: str
    knowledge_space_id: str
    operation: KnowledgeFSBackgroundTaskOperation
    progress_completed: int = Field(ge=0)
    progress_failed: int = Field(ge=0)
    progress_percent: int = Field(ge=0, le=100)
    progress_total: int = Field(ge=0)
    semantic_enrichment: _SemanticEnrichmentReply | None = None
    source_id: str | None = None
    source_title: str | None = None
    state: KnowledgeFSBackgroundTaskState
    task_kind: KnowledgeFSBackgroundTaskKind
    updated_at: datetime


class _BackgroundTaskPageReply(_Reply):
    data: list[_BackgroundTaskReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _LogicalDocumentReply(_Reply):
    latest_task: _BackgroundTaskReply | None = None
    active: _RevisionReply | None
    active_revision: int | None = Field(default=None, ge=1)
    created_at: datetime
    disabled_at: datetime | None = None
    disabled_by_subject_id: str | None = None
    enabled: bool = True
    id: str
    knowledge_space_id: str
    provider_item_id: str | None = None
    row_version: int = Field(ge=0)
    source_id: str | None = None
    status: KnowledgeFSLogicalDocumentStatus
    title: str
    updated_at: datetime
    user_metadata: dict[str, object]


class _LogicalDocumentPageReply(_Reply):
    data: list[_LogicalDocumentReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _AvailabilityFailureReply(_Reply):
    document_id: str
    status: KnowledgeFSDocumentAvailabilityFailureStatus


class _BulkAvailabilityReply(_Reply):
    items: list[_LogicalDocumentReply | _AvailabilityFailureReply]
    total: int = Field(ge=0)


class _ResolvedReferenceReply(_Reply):
    document_id: str
    revision: int = Field(ge=1)


class _MetadataFieldReply(_Reply):
    count: int = Field(ge=0)
    created_at: datetime
    id: str
    name: str
    row_version: int = Field(ge=0)
    type: KnowledgeFSMetadataFieldType
    updated_at: datetime


class _MetadataFieldPageReply(_Reply):
    data: list[_MetadataFieldReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _MetadataFieldDeletionReply(_Reply):
    # KnowledgeFS confirms a deletion with ``true``; anything else is not a confirmation.
    deleted: Literal[True]


class _DeletionErrorReply(_Reply):
    code: str
    message: str
    retryable: bool


class _DeletionProgressReply(_Reply):
    completed_items: int = Field(ge=0)
    current_item_kind: str | None = None
    total_items: int | None = Field(default=None, ge=0)


class _DeletionJobReply(_Reply):
    checkpoint: KnowledgeFSDeletionCheckpoint
    completed_at: datetime | None = None
    created_at: datetime
    error: _DeletionErrorReply | None = None
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSDeletionMode | None = None
    progress: _DeletionProgressReply | None = None
    retry_at: datetime | None = None
    run_state: KnowledgeFSDeletionRunState
    target_id: str
    target_type: KnowledgeFSDeletionTargetType
    updated_at: datetime


class _DeletionAcceptedReply(_Reply):
    document_title: str | None = None
    job: _DeletionJobReply
    status_url: str


class _BulkDeletionAcceptedItemReply(_Reply):
    document_id: str
    document_title: str | None = None
    job: _DeletionJobReply
    status_url: str


class _BulkDeletionResultReply(_Reply):
    document_id: str
    status: KnowledgeFSBulkDeletionStatus
    job: _DeletionJobReply | None = None
    status_url: str | None = None
    error: _DeletionErrorReply | None = None


class _BulkDeletionAcceptedReply(_Reply):
    batch_id: str | None = None
    status_url: str | None = None
    results: list[_BulkDeletionResultReply] = Field(default_factory=list)
    items: list[_BulkDeletionAcceptedItemReply]
    total: int = Field(ge=1)


class _CompilationJobReply(_Reply):
    failure: KnowledgeFSPublicFailureResponse | None = None
    base_head_revision: int | None = Field(default=None, ge=0)
    candidate_fingerprint: str | None = None
    candidate_publication_id: str | None = None
    completed_at: float | None = None
    created_at: float
    document_asset_id: str
    error: str | None = None
    execution_attempts: int | None = Field(default=None, ge=0)
    id: str
    knowledge_space_id: str
    max_execution_attempts: int | None = Field(default=None, ge=1)
    run_state: str | None = None
    stage: KnowledgeFSCompilationStage
    updated_at: float
    version: int = Field(ge=1)


class _BulkJobFailureReply(_Reply):
    document_id: str
    document_title: str | None = None
    job_id: str | None = None
    error_code: str
    error_message: str
    failure: KnowledgeFSPublicFailureResponse | None = None


class _BulkJobReply(_Reply):
    failures: list[_BulkJobFailureReply] = Field(default_factory=list)
    canceled_items: int = Field(ge=0)
    completed_items: int = Field(ge=0)
    created_at: datetime
    failed_item_ids: list[str]
    failed_items: int = Field(ge=0)
    id: str
    knowledge_space_id: str
    status: KnowledgeFSBulkJobStatus
    total_items: int = Field(ge=0)
    type: KnowledgeFSBulkJobType
    updated_at: datetime


class _ReindexItemReply(_Reply):
    asset: _DocumentReply | None = None
    compilation_job: dict[str, object] | None = None
    document_id: str | None = None
    status: KnowledgeFSDocumentReindexStatus
    code: str | None = None
    error: str | None = None
    status_url: str | None = None


class _ReindexReply(_Reply):
    bulk_job_id: str
    items: list[_ReindexItemReply]
    total: int = Field(ge=0)


_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])
_DOCUMENT = TypeAdapter(Document)
_DOCUMENT_PAGE = TypeAdapter(DocumentPage)
_REVISION_PAGE = TypeAdapter(DocumentRevisionPage)
_BACKGROUND_TASK = TypeAdapter(BackgroundTask)
_BACKGROUND_TASK_PAGE = TypeAdapter(BackgroundTaskPage)
_LOGICAL_DOCUMENT = TypeAdapter(LogicalDocument)
_LOGICAL_DOCUMENT_PAGE = TypeAdapter(LogicalDocumentPage)
_BULK_AVAILABILITY = TypeAdapter(BulkAvailabilityResult)
_RESOLVED_REFERENCE = TypeAdapter(ResolvedDocumentReference)
_METADATA_FIELD = TypeAdapter(MetadataField)
_METADATA_FIELD_PAGE = TypeAdapter(MetadataFieldPage)
_METADATA_FIELD_DELETION = TypeAdapter(MetadataFieldDeletion)
_DELETION_JOB = TypeAdapter(DeletionJob)
_DELETION_ACCEPTED = TypeAdapter(DeletionAccepted)
_BULK_DELETION_ACCEPTED = TypeAdapter(BulkDeletionAccepted)
_COMPILATION_JOB = TypeAdapter(CompilationJob)
_BULK_JOB = TypeAdapter(BulkJob)
_REINDEX = TypeAdapter(DocumentReindexResult)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump(by_alias=False))
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid documents reply") from error


def _query(*items: tuple[str, str | int | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters in the given order, without the ones the caller left unset."""
    return tuple((name, str(value)) for name, value in items if value is not None)


def _idempotency(key: str) -> tuple[tuple[str, str], ...]:
    return ((_IDEMPOTENCY_HEADER, key),)


def _deletions(documents: tuple[DocumentDeletionRequest, ...]) -> list[JsonValue]:
    return [
        {"expectedRevision": document.expected_revision, "documentId": document.document_id} for document in documents
    ]


def read_deletion_accepted(reply: JsonValue) -> DeletionAccepted:
    """A durable deletion KnowledgeFS accepted, of a document or of a source.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` when the reply is not an accepted deletion.
    """
    return _read(_DeletionAcceptedReply, _DELETION_ACCEPTED, reply)


class RemoteDocumentsGateway:
    """Request bodies keep the key order KnowledgeFS has always received."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def list_logical_documents(
        self,
        *,
        grant: SpaceGrant,
        cursor: str | None,
        limit: int,
        query: str | None,
        status: KnowledgeFSDocumentDisplayStatus | None,
    ) -> LogicalDocumentPage:
        reply = self._remote.json(
            grant=grant,
            query=_query(("cursor", cursor), ("limit", limit), ("query", query), ("status", status)),
        )
        return _read(_LogicalDocumentPageReply, _LOGICAL_DOCUMENT_PAGE, reply)

    def get_logical_document(self, *, grant: SpaceGrant, document_id: str) -> LogicalDocument:
        reply = self._remote.json(grant=grant, path_parameters=(("documentId", document_id),))
        return _read(_LogicalDocumentReply, _LOGICAL_DOCUMENT, reply)

    def update_logical_document_availability(
        self, *, grant: SpaceGrant, document_id: str, enabled: bool, expected_row_version: int
    ) -> LogicalDocument:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("documentId", document_id),),
            payload={"enabled": enabled, "expectedRowVersion": expected_row_version},
        )
        return _read(_LogicalDocumentReply, _LOGICAL_DOCUMENT, reply)

    def bulk_update_logical_document_availability(
        self, *, grant: SpaceGrant, documents: tuple[DocumentAvailabilityChange, ...], enabled: bool
    ) -> BulkAvailabilityResult:
        payload: JsonValue = {
            "documents": [
                {"documentId": document.document_id, "expectedRowVersion": document.expected_row_version}
                for document in documents
            ],
            "enabled": enabled,
        }
        reply = self._remote.json(grant=grant, payload=payload)
        return _read(_BulkAvailabilityReply, _BULK_AVAILABILITY, reply)

    def delete_logical_document(
        self, *, grant: SpaceGrant, document_id: str, expected_revision: int, idempotency_key: str
    ) -> DeletionAccepted:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("documentId", document_id),),
            payload={"expectedRevision": expected_revision},
            headers=_idempotency(idempotency_key),
        )
        return read_deletion_accepted(reply)

    def bulk_delete_logical_documents(
        self, *, grant: SpaceGrant, documents: tuple[DocumentDeletionRequest, ...], idempotency_key: str
    ) -> BulkDeletionAccepted:
        reply = self._remote.json(
            grant=grant, payload={"documents": _deletions(documents)}, headers=_idempotency(idempotency_key)
        )
        return _read(_BulkDeletionAcceptedReply, _BULK_DELETION_ACCEPTED, reply)

    def get_deletion_job(self, *, grant: SpaceGrant, job_id: str) -> DeletionJob:
        reply = self._remote.json(grant=grant, path_parameters=(("jobId", job_id),))
        return _read(_DeletionJobReply, _DELETION_JOB, reply)

    def list_documents(self, *, grant: SpaceGrant, cursor: str | None) -> DocumentPage:
        reply = self._remote.json(grant=grant, query=_query(("cursor", cursor or None)))
        return _read(_DocumentPageReply, _DOCUMENT_PAGE, reply)

    def get_document(self, *, grant: SpaceGrant, document_id: str) -> Document:
        reply = self._remote.json(grant=grant, path_parameters=(("documentId", document_id),))
        return _read(_DocumentReply, _DOCUMENT, reply)

    def list_document_revisions(self, *, grant: SpaceGrant, document_id: str, limit: int) -> DocumentRevisionPage:
        reply = self._remote.json(
            grant=grant, path_parameters=(("documentId", document_id),), query=_query(("limit", limit))
        )
        return _read(_RevisionPageReply, _REVISION_PAGE, reply)

    def resolve_document_reference(
        self, *, grant: SpaceGrant, document_asset_id: str, document_asset_version: int
    ) -> ResolvedDocumentReference:
        reply = self._remote.json(
            grant=grant,
            query=_query(("documentAssetId", document_asset_id), ("documentAssetVersion", document_asset_version)),
        )
        return _read(_ResolvedReferenceReply, _RESOLVED_REFERENCE, reply)

    def update_document_metadata(
        self, *, grant: SpaceGrant, document_id: str, expected_row_version: int, patch: DocumentMetadata
    ) -> LogicalDocument:
        payload = _JSON_OBJECT.validate_python({"expectedRowVersion": expected_row_version, "patch": patch})
        reply = self._remote.json(grant=grant, path_parameters=(("documentId", document_id),), payload=payload)
        return _read(_LogicalDocumentReply, _LOGICAL_DOCUMENT, reply)

    def delete_document(
        self, *, grant: SpaceGrant, document_id: str, expected_revision: int, idempotency_key: str
    ) -> DeletionAccepted:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("documentId", document_id),),
            payload={"expectedRevision": expected_revision},
            headers=_idempotency(idempotency_key),
        )
        return read_deletion_accepted(reply)

    def bulk_delete_documents(
        self, *, grant: SpaceGrant, documents: tuple[DocumentDeletionRequest, ...], idempotency_key: str
    ) -> BulkDeletionAccepted:
        reply = self._remote.json(
            grant=grant, payload={"documents": _deletions(documents)}, headers=_idempotency(idempotency_key)
        )
        return _read(_BulkDeletionAcceptedReply, _BULK_DELETION_ACCEPTED, reply)

    def reindex_documents(self, *, grant: SpaceGrant, target: DocumentReindexTarget) -> DocumentReindexResult:
        payload: dict[str, JsonValue] = {}
        if target.all is not None:
            payload["all"] = target.all
        if target.document_ids is not None:
            payload["documentIds"] = list(target.document_ids)
        reply = self._remote.json(grant=grant, payload=payload)
        return _read(_ReindexReply, _REINDEX, reply)

    def list_metadata_fields(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> MetadataFieldPage:
        reply = self._remote.json(grant=grant, query=_query(("cursor", cursor), ("limit", limit)))
        return _read(_MetadataFieldPageReply, _METADATA_FIELD_PAGE, reply)

    def create_metadata_field(
        self, *, grant: SpaceGrant, name: str, field_type: KnowledgeFSMetadataFieldType
    ) -> MetadataField:
        reply = self._remote.json(grant=grant, payload={"name": name, "type": field_type.value})
        return _read(_MetadataFieldReply, _METADATA_FIELD, reply)

    def update_metadata_field(
        self, *, grant: SpaceGrant, field_id: str, expected_row_version: int, name: str
    ) -> MetadataField:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("fieldId", field_id),),
            payload={"expectedRowVersion": expected_row_version, "name": name},
        )
        return _read(_MetadataFieldReply, _METADATA_FIELD, reply)

    def delete_metadata_field(
        self, *, grant: SpaceGrant, field_id: str, expected_row_version: int
    ) -> MetadataFieldDeletion:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("fieldId", field_id),),
            query=_query(("expectedRowVersion", expected_row_version)),
        )
        return _read(_MetadataFieldDeletionReply, _METADATA_FIELD_DELETION, reply)

    def get_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob:
        return _read(_CompilationJobReply, _COMPILATION_JOB, self._remote.json(grant=grant, resource_id=job_id))

    def cancel_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob:
        return _read(_CompilationJobReply, _COMPILATION_JOB, self._remote.json(grant=grant, resource_id=job_id))

    def retry_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob:
        return _read(_CompilationJobReply, _COMPILATION_JOB, self._remote.json(grant=grant, resource_id=job_id))

    def get_bulk_job(self, *, grant: SpaceGrant, job_id: str) -> BulkJob:
        return _read(_BulkJobReply, _BULK_JOB, self._remote.json(grant=grant, resource_id=job_id))

    def list_background_tasks(
        self, *, grant: SpaceGrant, cursor: str | None, limit: int, task_ids: str | None
    ) -> BackgroundTaskPage:
        # Empty values are left out, as unset ones are.
        reply = self._remote.json(
            grant=grant, query=_query(("limit", limit), ("cursor", cursor or None), ("taskIds", task_ids or None))
        )
        return _read(_BackgroundTaskPageReply, _BACKGROUND_TASK_PAGE, reply)

    def cancel_background_task(
        self, *, grant: SpaceGrant, task_kind: KnowledgeFSBackgroundTaskKind, task_id: str
    ) -> BackgroundTask:
        reply = self._remote.json(grant=grant, path_parameters=(("taskKind", task_kind.value), ("taskId", task_id)))
        return _read(_BackgroundTaskReply, _BACKGROUND_TASK, reply)

    def retry_background_task(
        self, *, grant: SpaceGrant, task_kind: KnowledgeFSBackgroundTaskKind, task_id: str
    ) -> BackgroundTask:
        reply = self._remote.json(grant=grant, path_parameters=(("taskKind", task_kind.value), ("taskId", task_id)))
        return _read(_BackgroundTaskReply, _BACKGROUND_TASK, reply)


def _descriptor(file: DownloadableFile) -> KnowledgeFSDocumentDownloadDescriptor:
    return KnowledgeFSDocumentDownloadDescriptor(
        document_id=file.document_id,
        filename=file.filename,
        mime_type=file.mime_type,
        object_key=file.object_key,
        sha256=file.sha256,
        size_bytes=file.size_bytes,
    )


class StorageDocumentFileStore:
    """Document files in the KnowledgeFS namespace of Dify's file storage."""

    def __init__(self, *, downloads: KnowledgeFSDownloadService) -> None:
        self._downloads = downloads

    def open(self, file: DownloadableFile) -> Iterator[bytes]:
        try:
            return self._downloads.load_stream(_descriptor(file))
        except KnowledgeFSDownloadObjectNotFoundError as error:
            raise DocumentFileNotFoundError(file.object_key) from error
        except KnowledgeFSDownloadUnavailableError as error:
            raise DocumentFileStorageUnavailableError(file.object_key) from error

    def archive(self, files: tuple[DownloadableFile, ...]) -> AbstractContextManager[str]:
        return self._archive(files)

    @contextmanager
    def _archive(self, files: tuple[DownloadableFile, ...]) -> Generator[str]:
        try:
            with self._downloads.build_zip_tempfile([_descriptor(file) for file in files]) as path:
                yield path
        except KnowledgeFSDownloadTooLargeError as error:
            raise DocumentArchiveTooLargeError(str(error)) from error
        except KnowledgeFSDownloadObjectNotFoundError as error:
            raise DocumentFileNotFoundError(str(error)) from error
        except KnowledgeFSDownloadUnavailableError as error:
            raise DocumentFileStorageUnavailableError(str(error)) from error
