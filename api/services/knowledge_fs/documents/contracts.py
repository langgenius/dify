"""Documents of an Agent Knowledge Base, their deletion, metadata fields, processing jobs and background tasks.

A logical document is what the console lists as one document: a title with the revisions uploaded
for it, one of which is active (searched). A document asset is one uploaded file; each revision
points at one version of an asset. Metadata fields are the custom fields documents may carry.
Compilation jobs process one asset, bulk jobs act on many documents, and background tasks are
what the console shows of both, together with source imports.

Records hold what KnowledgeFS reported, already validated. ``DocumentsGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.document_detail.contracts import DocumentRevision, DocumentRevisionPage
from services.knowledge_fs.space_access.contracts import SpaceGrant

type DocumentMetadata = dict[str, object]
type PublicFailureParameter = str | int | float | bool


class KnowledgeFSDocumentParserStatus(StrEnum):
    """How far parsing of an uploaded file got."""

    PENDING = "pending"
    PARSED = "parsed"
    FAILED = "failed"


class KnowledgeFSDocumentDisplayStatus(StrEnum):
    """The status the console filters the document list by."""

    READY = "ready"
    QUEUED = "queued"
    PROCESSING = "processing"
    FAILED = "failed"
    DISABLED = "disabled"


class KnowledgeFSLogicalDocumentStatus(StrEnum):
    """Where a logical document stands."""

    DELETING = "deleting"
    FAILED = "failed"
    PENDING = "pending"
    READY = "ready"


class KnowledgeFSDocumentAvailabilityFailureStatus(StrEnum):
    """Why one document of a bulk availability change was left unchanged."""

    CONFLICT = "conflict"
    NOT_FOUND = "not_found"


class KnowledgeFSMetadataFieldType(StrEnum):
    STRING = "string"
    NUMBER = "number"
    TIME = "time"


class KnowledgeFSDeletionCheckpoint(StrEnum):
    """The last step a durable deletion finished."""

    COMPLETED = "completed"
    DELETING_DERIVED_DATA = "deleting_derived_data"
    DELETING_OBJECTS = "deleting_objects"
    DELETING_PRIMARY_DATA = "deleting_primary_data"
    QUIESCING = "quiescing"
    REQUESTED = "requested"


class KnowledgeFSDeletionMode(StrEnum):
    """Whether deleting a source deletes its documents too."""

    CASCADE = "cascade"
    KEEP = "keep"


class KnowledgeFSDeletionRunState(StrEnum):
    CANCELED = "canceled"
    COMPLETED = "completed"
    DISPATCH_PENDING = "dispatch_pending"
    FAILED = "failed"
    QUEUED = "queued"
    RETRY_WAIT = "retry_wait"
    RUNNING = "running"


class KnowledgeFSDeletionTargetType(StrEnum):
    DOCUMENT = "document"
    KNOWLEDGE_SPACE = "knowledge_space"
    LOGICAL_DOCUMENT = "logical_document"
    SOURCE = "source"


class KnowledgeFSBulkDeletionStatus(StrEnum):
    """What became of one document of a bulk deletion."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class KnowledgeFSCompilationStage(StrEnum):
    """The last stage a compilation job reached."""

    CANCELED = "canceled"
    FAILED = "failed"
    NODES_GENERATED = "nodes_generated"
    OUTLINE_BUILT = "outline_built"
    PARSED = "parsed"
    PROJECTION_BUILT = "projection_built"
    PUBLISHED = "published"
    QUEUED = "queued"
    SMOKE_EVAL_PASSED = "smoke_eval_passed"


class KnowledgeFSBulkJobStatus(StrEnum):
    CANCELED = "canceled"
    COMPLETED = "completed"
    FAILED = "failed"
    RUNNING = "running"


class KnowledgeFSBulkJobType(StrEnum):
    DOCUMENT_DELETE = "document_delete"
    DOCUMENT_REINDEX = "document_reindex"
    DOCUMENT_UPLOAD = "document_upload"


class KnowledgeFSSemanticEnrichmentState(StrEnum):
    NOT_SCHEDULED = "not_scheduled"
    PENDING = "pending"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"
    DISABLED = "disabled"


class KnowledgeFSBackgroundTaskOperation(StrEnum):
    DOCUMENT_DELETE = "document_delete"
    DOCUMENT_PROCESSING = "document_processing"
    DOCUMENT_REINDEX = "document_reindex"
    DOCUMENT_UPLOAD = "document_upload"
    SOURCE_BULK = "source_bulk"
    SOURCE_CRAWL_IMPORT = "source_crawl_import"
    SOURCE_CRAWL_PREVIEW = "source_crawl_preview"
    SOURCE_ONLINE_DOCUMENT_IMPORT = "source_online_document_import"
    SOURCE_ONLINE_DRIVE_IMPORT = "source_online_drive_import"
    SOURCE_SYNC = "source_sync"


class KnowledgeFSBackgroundTaskState(StrEnum):
    CANCELED = "canceled"
    COMPLETED = "completed"
    FAILED = "failed"
    QUEUED = "queued"
    RUNNING = "running"


class KnowledgeFSBackgroundTaskKind(StrEnum):
    """What a background task acts on: one document, many documents, or a source."""

    DOCUMENT = "document"
    DOCUMENT_BULK = "document_bulk"
    SOURCE = "source"


class KnowledgeFSDocumentReindexStatus(StrEnum):
    """What became of one document of a reindex request."""

    DISABLED = "disabled"
    NOT_FOUND = "not_found"
    QUEUED = "queued"
    FAILED = "failed"
    PENDING = "pending"


@dataclass(frozen=True, slots=True)
class PublicFailure:
    """A failure as KnowledgeFS may show it to users, with a message Dify chose for its code.

    The vocabularies of ``code``, ``category``, ``retry_policy`` and ``action`` are the ones
    ``KnowledgeFSPublicFailureResponse`` accepts; the gateway only builds this record from a
    failure that model validated.
    """

    code: str
    category: str
    message: str
    retry_policy: str
    action: str | None
    parameters: Mapping[str, PublicFailureParameter] | None
    stage: str | None
    trace_id: str | None


@dataclass(frozen=True, slots=True)
class Document:
    """One uploaded file (a document asset) and where it is stored."""

    id: str
    knowledge_space_id: str
    filename: str
    metadata: DocumentMetadata
    mime_type: str
    object_key: str
    parser_status: KnowledgeFSDocumentParserStatus
    sha256: str
    size_bytes: int
    # ``None`` for a file uploaded by hand rather than imported from a source.
    source_id: str | None
    version: int
    created_at: datetime
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class DocumentPage:
    data: tuple[Document, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class BackgroundTaskDocumentFailure:
    """One document a bulk background task failed on."""

    document_id: str
    document_title: str | None
    error_code: str
    error_message: str
    failure: PublicFailure
    job_id: str | None


@dataclass(frozen=True, slots=True)
class SemanticEnrichment:
    """Progress of writing summaries and keywords for the sections of a document."""

    state: KnowledgeFSSemanticEnrichmentState
    nodes_completed: int
    nodes_total: int | None
    provider_calls: int | None
    provider_calls_maximum: int | None
    error_code: str | None
    error_message: str | None
    failure: PublicFailure | None
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class BackgroundTask:
    id: str
    knowledge_space_id: str
    task_kind: KnowledgeFSBackgroundTaskKind
    operation: KnowledgeFSBackgroundTaskOperation
    state: KnowledgeFSBackgroundTaskState
    can_cancel: bool
    can_retry: bool
    progress_completed: int
    progress_failed: int
    progress_percent: int
    progress_total: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    # Set for a task on one document.
    document_id: str | None
    document_title: str | None
    document_revision: int | None
    # Set for a task on a source.
    source_id: str | None
    source_title: str | None
    error_code: str | None
    error_message: str | None
    failure: PublicFailure | None
    # ``None`` when KnowledgeFS did not list failures; set only for tasks on many documents.
    failures: tuple[BackgroundTaskDocumentFailure, ...] | None
    semantic_enrichment: SemanticEnrichment | None


@dataclass(frozen=True, slots=True)
class BackgroundTaskPage:
    data: tuple[BackgroundTask, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class LogicalDocument:
    id: str
    knowledge_space_id: str
    title: str
    status: KnowledgeFSLogicalDocumentStatus
    enabled: bool
    row_version: int
    user_metadata: DocumentMetadata
    # ``None`` until a revision was processed and activated.
    active: DocumentRevision | None
    active_revision: int | None
    # The last task on the document, if KnowledgeFS reported one.
    latest_task: BackgroundTask | None
    # Set for a document imported from a source, with the item's identity at the provider.
    source_id: str | None
    provider_item_id: str | None
    disabled_at: datetime | None
    disabled_by_subject_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class LogicalDocumentPage:
    data: tuple[LogicalDocument, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class DocumentAvailabilityFailure:
    document_id: str
    status: KnowledgeFSDocumentAvailabilityFailureStatus


@dataclass(frozen=True, slots=True)
class BulkAvailabilityResult:
    """Each document of the change in request order: changed, or why it was left unchanged."""

    items: tuple[LogicalDocument | DocumentAvailabilityFailure, ...]
    total: int


@dataclass(frozen=True, slots=True)
class ResolvedDocumentReference:
    """The logical document and revision one version of an asset belongs to."""

    document_id: str
    revision: int


@dataclass(frozen=True, slots=True)
class MetadataField:
    id: str
    name: str
    type: KnowledgeFSMetadataFieldType
    # How many documents carry the field.
    count: int
    row_version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class MetadataFieldPage:
    data: tuple[MetadataField, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class MetadataFieldDeletion:
    # Always true: KnowledgeFS answers a deletion it did not make with an error.
    deleted: bool


@dataclass(frozen=True, slots=True)
class DeletionError:
    code: str
    message: str
    retryable: bool


@dataclass(frozen=True, slots=True)
class DeletionProgress:
    completed_items: int
    current_item_kind: str | None
    total_items: int | None


@dataclass(frozen=True, slots=True)
class DeletionJob:
    """A durable deletion: KnowledgeFS keeps deleting until every derived record is gone."""

    id: str
    knowledge_space_id: str
    target_type: KnowledgeFSDeletionTargetType
    target_id: str
    checkpoint: KnowledgeFSDeletionCheckpoint
    run_state: KnowledgeFSDeletionRunState
    # ``None`` for targets that have no deletion modes.
    mode: KnowledgeFSDeletionMode | None
    progress: DeletionProgress | None
    error: DeletionError | None
    retry_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DeletionAccepted:
    job: DeletionJob
    status_url: str
    document_title: str | None


@dataclass(frozen=True, slots=True)
class BulkDeletionAcceptedItem:
    document_id: str
    document_title: str | None
    job: DeletionJob
    status_url: str


@dataclass(frozen=True, slots=True)
class BulkDeletionResult:
    document_id: str
    status: KnowledgeFSBulkDeletionStatus
    job: DeletionJob | None
    status_url: str | None
    error: DeletionError | None


@dataclass(frozen=True, slots=True)
class BulkDeletionAccepted:
    batch_id: str | None
    status_url: str | None
    results: tuple[BulkDeletionResult, ...]
    items: tuple[BulkDeletionAcceptedItem, ...]
    total: int


@dataclass(frozen=True, slots=True)
class CompilationJob:
    """Processing of one asset into searchable sections and chunks. Times are Unix seconds."""

    id: str
    knowledge_space_id: str
    document_asset_id: str
    stage: KnowledgeFSCompilationStage
    version: int
    created_at: float
    updated_at: float
    completed_at: float | None
    run_state: str | None
    base_head_revision: int | None
    candidate_fingerprint: str | None
    candidate_publication_id: str | None
    execution_attempts: int | None
    max_execution_attempts: int | None
    error: str | None
    failure: PublicFailure | None


@dataclass(frozen=True, slots=True)
class BulkJobFailure:
    document_id: str
    document_title: str | None
    job_id: str | None
    error_code: str
    error_message: str
    failure: PublicFailure | None


@dataclass(frozen=True, slots=True)
class BulkJob:
    id: str
    knowledge_space_id: str
    type: KnowledgeFSBulkJobType
    status: KnowledgeFSBulkJobStatus
    total_items: int
    completed_items: int
    failed_items: int
    canceled_items: int
    failed_item_ids: tuple[str, ...]
    failures: tuple[BulkJobFailure, ...]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DocumentReindexItem:
    status: KnowledgeFSDocumentReindexStatus
    document_id: str | None
    asset: Document | None
    # The queued job as KnowledgeFS described it; its shape is not fixed.
    compilation_job: DocumentMetadata | None
    code: str | None
    error: str | None
    status_url: str | None


@dataclass(frozen=True, slots=True)
class DocumentReindexResult:
    bulk_job_id: str
    items: tuple[DocumentReindexItem, ...]
    total: int


@dataclass(frozen=True, slots=True)
class DownloadableFile:
    """The stored file of the revision a logical document is downloaded as."""

    document_id: str
    filename: str
    mime_type: str
    object_key: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class OpenedDocumentFile:
    file: DownloadableFile
    body: Iterator[bytes]


@dataclass(frozen=True, slots=True)
class DocumentAvailabilityChange:
    document_id: str
    # The row version the change was decided on; KnowledgeFS refuses it once the row changed.
    expected_row_version: int


@dataclass(frozen=True, slots=True)
class DocumentDeletionRequest:
    document_id: str
    # The revision the deletion was decided on; KnowledgeFS refuses it once a newer one exists.
    expected_revision: int


@dataclass(frozen=True, slots=True)
class DocumentReindexTarget:
    """Which documents to reindex: all of them, or the listed ones.

    ``all`` and ``document_ids`` are forwarded as the caller set them, ``None`` meaning unset.
    """

    all: bool | None
    document_ids: tuple[str, ...] | None


class DocumentsGateway(Protocol):
    """Document operations of KnowledgeFS, each run under the grant issued for it.

    ``idempotency_key`` makes a deletion safe to send again: KnowledgeFS answers a repeated key
    with the first deletion.
    """

    def list_logical_documents(
        self,
        *,
        grant: SpaceGrant,
        cursor: str | None,
        limit: int,
        query: str | None,
        status: KnowledgeFSDocumentDisplayStatus | None,
    ) -> LogicalDocumentPage: ...

    def get_logical_document(self, *, grant: SpaceGrant, document_id: str) -> LogicalDocument: ...

    def update_logical_document_availability(
        self, *, grant: SpaceGrant, document_id: str, enabled: bool, expected_row_version: int
    ) -> LogicalDocument: ...

    def bulk_update_logical_document_availability(
        self, *, grant: SpaceGrant, documents: tuple[DocumentAvailabilityChange, ...], enabled: bool
    ) -> BulkAvailabilityResult: ...

    def delete_logical_document(
        self, *, grant: SpaceGrant, document_id: str, expected_revision: int, idempotency_key: str
    ) -> DeletionAccepted: ...

    def bulk_delete_logical_documents(
        self, *, grant: SpaceGrant, documents: tuple[DocumentDeletionRequest, ...], idempotency_key: str
    ) -> BulkDeletionAccepted: ...

    def get_deletion_job(self, *, grant: SpaceGrant, job_id: str) -> DeletionJob: ...

    def list_documents(self, *, grant: SpaceGrant, cursor: str | None) -> DocumentPage: ...

    def get_document(self, *, grant: SpaceGrant, document_id: str) -> Document: ...

    def list_document_revisions(self, *, grant: SpaceGrant, document_id: str, limit: int) -> DocumentRevisionPage: ...

    def resolve_document_reference(
        self, *, grant: SpaceGrant, document_asset_id: str, document_asset_version: int
    ) -> ResolvedDocumentReference: ...

    def update_document_metadata(
        self, *, grant: SpaceGrant, document_id: str, expected_row_version: int, patch: DocumentMetadata
    ) -> LogicalDocument: ...

    def delete_document(
        self, *, grant: SpaceGrant, document_id: str, expected_revision: int, idempotency_key: str
    ) -> DeletionAccepted: ...

    def bulk_delete_documents(
        self, *, grant: SpaceGrant, documents: tuple[DocumentDeletionRequest, ...], idempotency_key: str
    ) -> BulkDeletionAccepted: ...

    def reindex_documents(self, *, grant: SpaceGrant, target: DocumentReindexTarget) -> DocumentReindexResult: ...

    def list_metadata_fields(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> MetadataFieldPage: ...

    def create_metadata_field(
        self, *, grant: SpaceGrant, name: str, field_type: KnowledgeFSMetadataFieldType
    ) -> MetadataField: ...

    def update_metadata_field(
        self, *, grant: SpaceGrant, field_id: str, expected_row_version: int, name: str
    ) -> MetadataField: ...

    def delete_metadata_field(
        self, *, grant: SpaceGrant, field_id: str, expected_row_version: int
    ) -> MetadataFieldDeletion: ...

    def get_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob: ...

    def cancel_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob: ...

    def retry_compilation_job(self, *, grant: SpaceGrant, job_id: str) -> CompilationJob: ...

    def get_bulk_job(self, *, grant: SpaceGrant, job_id: str) -> BulkJob: ...

    def list_background_tasks(
        self, *, grant: SpaceGrant, cursor: str | None, limit: int, task_ids: str | None
    ) -> BackgroundTaskPage:
        """List tasks newest first; ``task_ids`` (comma-separated) asks for exactly those tasks."""
        ...

    def cancel_background_task(
        self, *, grant: SpaceGrant, task_kind: KnowledgeFSBackgroundTaskKind, task_id: str
    ) -> BackgroundTask: ...

    def retry_background_task(
        self, *, grant: SpaceGrant, task_kind: KnowledgeFSBackgroundTaskKind, task_id: str
    ) -> BackgroundTask: ...


class DocumentFileStore(Protocol):
    """The uploaded files of documents, read from Dify's file storage."""

    def open(self, file: DownloadableFile) -> Iterator[bytes]:
        """Open the file for reading, provided it still has ``file.size_bytes`` bytes.

        Raises ``DocumentFileNotFoundError`` when the file is gone, changed size or is damaged,
        and ``DocumentFileStorageUnavailableError`` when the key is malformed or the storage
        refuses with a KnowledgeFS storage error. Other storage failures pass through.
        """
        ...

    def archive(self, files: tuple[DownloadableFile, ...]) -> AbstractContextManager[str]:
        """Write the files into one ZIP file and yield its path; the file is removed on exit.

        Entry names are the file names made safe and unique. Raises
        ``DocumentArchiveTooLargeError`` on entry when the files together are larger than one
        archive may be, and the errors of ``open`` while writing.
        """
        ...
