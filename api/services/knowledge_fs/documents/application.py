"""Documents use cases: authorize each operation on the knowledge base, then forward it.

Every method takes the caller's ``RequestContext`` and the control space the knowledge base is
reached through. A refused authorization raises the shared space access errors before anything
is forwarded; KnowledgeFS refusals and unreadable replies raise the shared KnowledgeFS errors.
"""

from contextlib import AbstractContextManager

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from machinery.context import RequestContext
from services.knowledge_fs.document_detail.contracts import DocumentRevision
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
    DocumentFileStore,
    DocumentMetadata,
    DocumentPage,
    DocumentReindexResult,
    DocumentReindexTarget,
    DocumentsGateway,
    DownloadableFile,
    KnowledgeFSBackgroundTaskKind,
    KnowledgeFSDocumentDisplayStatus,
    KnowledgeFSLogicalDocumentStatus,
    KnowledgeFSMetadataFieldType,
    LogicalDocument,
    LogicalDocumentPage,
    MetadataField,
    MetadataFieldDeletion,
    MetadataFieldPage,
    OpenedDocumentFile,
    ResolvedDocumentReference,
)
from services.knowledge_fs.documents.errors import LogicalDocumentNotDownloadableError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, authorize_request


class DocumentsService:
    def __init__(self, *, space_access: SpaceAccess, gateway: DocumentsGateway, files: DocumentFileStore) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._files = files

    def list_logical_documents(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        cursor: str | None,
        limit: int,
        query: str | None,
        status: KnowledgeFSDocumentDisplayStatus | None,
    ) -> LogicalDocumentPage:
        """List documents, only those whose title matches ``query`` and in ``status`` when given."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_LOGICAL_DOCUMENTS
        )
        return self._gateway.list_logical_documents(grant=grant, cursor=cursor, limit=limit, query=query, status=status)

    def get_logical_document(
        self, *, context: RequestContext, control_space_id: str, document_id: str
    ) -> LogicalDocument:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_LOGICAL_DOCUMENT,
            resource_id=document_id,
        )
        return self._gateway.get_logical_document(grant=grant, document_id=document_id)

    def update_logical_document_availability(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        enabled: bool,
        expected_row_version: int,
    ) -> LogicalDocument:
        """Switch whether the document is searched; refused once its row version moved past the expected one."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.UPDATE_LOGICAL_DOCUMENT_AVAILABILITY,
            resource_id=document_id,
        )
        return self._gateway.update_logical_document_availability(
            grant=grant, document_id=document_id, enabled=enabled, expected_row_version=expected_row_version
        )

    def bulk_update_logical_document_availability(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        documents: tuple[DocumentAvailabilityChange, ...],
        enabled: bool,
    ) -> BulkAvailabilityResult:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.BULK_UPDATE_LOGICAL_DOCUMENT_AVAILABILITY,
        )
        return self._gateway.bulk_update_logical_document_availability(
            grant=grant, documents=documents, enabled=enabled
        )

    def delete_logical_document(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        expected_revision: int,
        idempotency_key: str,
    ) -> DeletionAccepted:
        """Start the durable deletion of the document and every revision of it."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.DELETE_LOGICAL_DOCUMENT,
            resource_id=document_id,
        )
        return self._gateway.delete_logical_document(
            grant=grant, document_id=document_id, expected_revision=expected_revision, idempotency_key=idempotency_key
        )

    def bulk_delete_logical_documents(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        documents: tuple[DocumentDeletionRequest, ...],
        idempotency_key: str,
    ) -> BulkDeletionAccepted:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.BULK_DELETE_LOGICAL_DOCUMENTS
        )
        return self._gateway.bulk_delete_logical_documents(
            grant=grant, documents=documents, idempotency_key=idempotency_key
        )

    def get_deletion_job(self, *, context: RequestContext, control_space_id: str, job_id: str) -> DeletionJob:
        """Read how far a durable deletion got."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.GET_DELETION_JOB, resource_id=job_id
        )
        return self._gateway.get_deletion_job(grant=grant, job_id=job_id)

    def open_logical_document_file(
        self, *, context: RequestContext, control_space_id: str, document_id: str
    ) -> OpenedDocumentFile:
        """Open the stored file the document is downloaded as.

        Raises ``LogicalDocumentNotDownloadableError`` as ``downloadable_file`` does, and the
        errors of ``DocumentFileStore.open``.
        """
        file = self.downloadable_file(context=context, control_space_id=control_space_id, document_id=document_id)
        return OpenedDocumentFile(file=file, body=self._files.open(file))

    def archive_logical_document_files(
        self, *, context: RequestContext, control_space_id: str, document_ids: tuple[str, ...]
    ) -> AbstractContextManager[str]:
        """Find the file of every document, in order, then write them into one ZIP file.

        Every document is resolved before any file is read, so a document that cannot be
        downloaded fails the request before the archive is started. Returns the store's archive
        context manager, which yields the ZIP file's path.
        """
        files = tuple(
            self.downloadable_file(context=context, control_space_id=control_space_id, document_id=document_id)
            for document_id in document_ids
        )
        return self._files.archive(files)

    def downloadable_file(
        self, *, context: RequestContext, control_space_id: str, document_id: str
    ) -> DownloadableFile:
        """Find the stored file of the revision the document is downloaded as.

        That is the active revision; a document whose processing failed has none, and is
        downloaded as its latest revision provided that one failed too. The revision's asset must
        still be at the version the revision was made from.

        Raises ``LogicalDocumentNotDownloadableError`` when there is no such revision or the asset
        moved on to another version.
        """
        document = self.get_logical_document(
            context=context, control_space_id=control_space_id, document_id=document_id
        )
        revision = document.active or self._latest_failed_revision(context, control_space_id, document_id, document)
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_DOCUMENT,
            resource_id=revision.document_asset_id,
        )
        asset = self._gateway.get_document(grant=grant, document_id=revision.document_asset_id)
        if asset.version != revision.document_asset_version:
            raise LogicalDocumentNotDownloadableError("Logical document revision asset version is unavailable")
        return DownloadableFile(
            document_id=document.id,
            filename=asset.filename,
            mime_type=asset.mime_type,
            object_key=asset.object_key,
            sha256=asset.sha256,
            size_bytes=asset.size_bytes,
        )

    def list_documents(self, *, context: RequestContext, control_space_id: str, cursor: str | None) -> DocumentPage:
        """List the uploaded files (document assets) of the knowledge base, a page from ``cursor`` on."""
        grant = authorize_request(self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_DOCUMENTS)
        return self._gateway.list_documents(grant=grant, cursor=cursor)

    def get_document(self, *, context: RequestContext, control_space_id: str, document_id: str) -> Document:
        """Read one uploaded file (document asset); ``document_id`` is the asset id."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.GET_DOCUMENT, resource_id=document_id
        )
        return self._gateway.get_document(grant=grant, document_id=document_id)

    def resolve_document_reference(
        self, *, context: RequestContext, control_space_id: str, document_asset_id: str, document_asset_version: int
    ) -> ResolvedDocumentReference:
        """Find the logical document and revision one version of an asset belongs to."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.RESOLVE_DOCUMENT_REFERENCE
        )
        return self._gateway.resolve_document_reference(
            grant=grant, document_asset_id=document_asset_id, document_asset_version=document_asset_version
        )

    def update_document_metadata(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        expected_row_version: int,
        patch: DocumentMetadata,
    ) -> LogicalDocument:
        """Set the custom field values in ``patch`` on the document; a ``None`` value clears the field."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.UPDATE_DOCUMENT_METADATA,
            resource_id=document_id,
        )
        return self._gateway.update_document_metadata(
            grant=grant, document_id=document_id, expected_row_version=expected_row_version, patch=patch
        )

    def delete_document(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        expected_revision: int,
        idempotency_key: str,
    ) -> DeletionAccepted:
        """Start the durable deletion of one uploaded file; ``document_id`` is the asset id."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.DELETE_DOCUMENT, resource_id=document_id
        )
        return self._gateway.delete_document(
            grant=grant, document_id=document_id, expected_revision=expected_revision, idempotency_key=idempotency_key
        )

    def bulk_delete_documents(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        documents: tuple[DocumentDeletionRequest, ...],
        idempotency_key: str,
    ) -> BulkDeletionAccepted:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.BULK_DELETE_DOCUMENTS
        )
        return self._gateway.bulk_delete_documents(grant=grant, documents=documents, idempotency_key=idempotency_key)

    def reindex_documents(
        self, *, context: RequestContext, control_space_id: str, target: DocumentReindexTarget
    ) -> DocumentReindexResult:
        grant = authorize_request(self._space_access, context, control_space_id, KnowledgeFSOperation.REINDEX_DOCUMENTS)
        return self._gateway.reindex_documents(grant=grant, target=target)

    def list_metadata_fields(
        self, *, context: RequestContext, control_space_id: str, cursor: str | None, limit: int
    ) -> MetadataFieldPage:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_METADATA_FIELDS
        )
        return self._gateway.list_metadata_fields(grant=grant, cursor=cursor, limit=limit)

    def create_metadata_field(
        self, *, context: RequestContext, control_space_id: str, name: str, field_type: KnowledgeFSMetadataFieldType
    ) -> MetadataField:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.CREATE_METADATA_FIELD
        )
        return self._gateway.create_metadata_field(grant=grant, name=name, field_type=field_type)

    def update_metadata_field(
        self, *, context: RequestContext, control_space_id: str, field_id: str, expected_row_version: int, name: str
    ) -> MetadataField:
        """Rename the field; refused once its row version moved past the expected one."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.UPDATE_METADATA_FIELD
        )
        return self._gateway.update_metadata_field(
            grant=grant, field_id=field_id, expected_row_version=expected_row_version, name=name
        )

    def delete_metadata_field(
        self, *, context: RequestContext, control_space_id: str, field_id: str, expected_row_version: int
    ) -> MetadataFieldDeletion:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.DELETE_METADATA_FIELD
        )
        return self._gateway.delete_metadata_field(
            grant=grant, field_id=field_id, expected_row_version=expected_row_version
        )

    def get_compilation_job(self, *, context: RequestContext, control_space_id: str, job_id: str) -> CompilationJob:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.GET_COMPILATION_JOB, resource_id=job_id
        )
        return self._gateway.get_compilation_job(grant=grant, job_id=job_id)

    def cancel_compilation_job(self, *, context: RequestContext, control_space_id: str, job_id: str) -> CompilationJob:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.CANCEL_COMPILATION_JOB,
            resource_id=job_id,
        )
        return self._gateway.cancel_compilation_job(grant=grant, job_id=job_id)

    def retry_compilation_job(self, *, context: RequestContext, control_space_id: str, job_id: str) -> CompilationJob:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.RETRY_COMPILATION_JOB,
            resource_id=job_id,
        )
        return self._gateway.retry_compilation_job(grant=grant, job_id=job_id)

    def get_bulk_job(self, *, context: RequestContext, control_space_id: str, job_id: str) -> BulkJob:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.GET_BULK_JOB, resource_id=job_id
        )
        return self._gateway.get_bulk_job(grant=grant, job_id=job_id)

    def list_background_tasks(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        cursor: str | None,
        limit: int,
        task_ids: str | None,
    ) -> BackgroundTaskPage:
        """List tasks newest first; ``task_ids`` (comma-separated) asks for exactly those tasks."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_BACKGROUND_TASKS
        )
        return self._gateway.list_background_tasks(grant=grant, cursor=cursor, limit=limit, task_ids=task_ids)

    def cancel_background_task(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        task_kind: KnowledgeFSBackgroundTaskKind,
        task_id: str,
    ) -> BackgroundTask:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.CANCEL_BACKGROUND_TASK,
            resource_id=task_id,
        )
        return self._gateway.cancel_background_task(grant=grant, task_kind=task_kind, task_id=task_id)

    def retry_background_task(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        task_kind: KnowledgeFSBackgroundTaskKind,
        task_id: str,
    ) -> BackgroundTask:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.RETRY_BACKGROUND_TASK,
            resource_id=task_id,
        )
        return self._gateway.retry_background_task(grant=grant, task_kind=task_kind, task_id=task_id)

    def _latest_failed_revision(
        self, context: RequestContext, control_space_id: str, document_id: str, document: LogicalDocument
    ) -> DocumentRevision:
        """The latest revision of a failed document without an active one, provided it failed too.

        The revisions are listed under ``document_id``, the id the caller asked for.
        """
        if document.status != KnowledgeFSLogicalDocumentStatus.FAILED:
            raise LogicalDocumentNotDownloadableError("Logical document has no downloadable revision")
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS,
            resource_id=document_id,
        )
        revisions = self._gateway.list_document_revisions(grant=grant, document_id=document_id, limit=1)
        latest = revisions.data[0] if revisions.data else None
        if latest is None or latest.state != KnowledgeFSDocumentRevisionState.FAILED:
            raise LogicalDocumentNotDownloadableError("Logical document has no downloadable revision")
        return latest
