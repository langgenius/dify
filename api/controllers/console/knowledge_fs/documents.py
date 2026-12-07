"""Console routes of Documents: the documents of a knowledge base, their files, metadata fields and jobs."""

from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Literal
from urllib.parse import quote

from flask import Response, send_file
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from controllers.common.fields import BinaryFileResponse
from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSDocumentObjectNotFoundHTTPError,
    KnowledgeFSDownloadTooLargeHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSObjectStorageUnavailableHTTPError,
    KnowledgeFSRequestTooLargeHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS,
    knowledge_fs_enabled,
    knowledge_fs_idempotency_key,
    knowledge_fs_query,
    knowledge_fs_validate,
)
from controllers.console.wraps import RBACPermission
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.knowledge_fs.document_revision import KnowledgeFSDocumentRevisionResponse
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.documents.contracts import (
    DocumentAvailabilityChange,
    DocumentDeletionRequest,
    DocumentReindexTarget,
    KnowledgeFSBackgroundTaskKind,
    KnowledgeFSBackgroundTaskOperation,
    KnowledgeFSBackgroundTaskState,
    KnowledgeFSBulkDeletionStatus,
    KnowledgeFSBulkJobStatus,
    KnowledgeFSBulkJobType,
    KnowledgeFSCompilationStage,
    KnowledgeFSDocumentAvailabilityFailureStatus,
    KnowledgeFSDocumentDisplayStatus,
    KnowledgeFSDocumentReindexStatus,
    KnowledgeFSLogicalDocumentStatus,
    KnowledgeFSMetadataFieldType,
    KnowledgeFSSemanticEnrichmentState,
)
from services.knowledge_fs.documents.errors import (
    DocumentArchiveTooLargeError,
    DocumentFileNotFoundError,
    DocumentFileStorageUnavailableError,
    LogicalDocumentNotDownloadableError,
)

# Shared with the upload and source routes that still answer with them, until those slices move them.
from services.knowledge_fs.product_dto import (
    KnowledgeFSDocumentResponse,
    KnowledgeFSDurableDeletionAcceptedResponse,
    KnowledgeFSDurableDeletionErrorResponse,
    KnowledgeFSDurableDeletionJobResponse,
)
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse

_ZIP_DOWNLOAD_NAME = "knowledge-documents.zip"
_DOWNLOAD_PERMISSION = RBACCheck(RBACPermission.DATASET_DOCUMENT_DOWNLOAD, Workspace())


class KnowledgeFSLogicalDocumentListQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)
    query: str | None = Field(default=None, max_length=200)
    status: KnowledgeFSDocumentDisplayStatus | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str | None) -> str | None:
        """A query of only whitespace is no query."""
        return value.strip() or None if value is not None else None


class KnowledgeFSDocumentReferenceQuery(BaseModel):
    document_asset_id: str = Field(min_length=1, max_length=255)
    document_asset_version: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSMetadataFieldListQuery(BaseModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)
    limit: int = Field(default=100, ge=1, le=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSMetadataFieldDeleteQuery(BaseModel):
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBackgroundTaskListQuery(BaseModel):
    task_ids: str | None = Field(
        default=None,
        max_length=3699,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(,[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}){0,99}$",
        description="Comma-separated document or document_bulk task IDs for an exact lookup",
    )
    cursor: str | None = Field(default=None, min_length=1, max_length=8_192)
    limit: int = Field(default=50, ge=1, le=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSDocumentAvailabilityPayload(BaseModel):
    enabled: bool
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBulkDocumentAvailabilityItem(BaseModel):
    document_id: str = Field(alias="documentId")
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBulkDocumentAvailabilityPayload(BaseModel):
    documents: list[KnowledgeFSBulkDocumentAvailabilityItem] = Field(min_length=1, max_length=100)
    enabled: bool

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSDocumentDeletePayload(BaseModel):
    expected_revision: int = Field(ge=1, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSLogicalDocumentDeletePayload(BaseModel):
    expected_revision: int = Field(ge=0, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBulkLogicalDocumentDeleteItemPayload(KnowledgeFSLogicalDocumentDeletePayload):
    document_id: str = Field(min_length=1, alias="documentId")


class KnowledgeFSBulkLogicalDocumentDeletePayload(BaseModel):
    documents: list[KnowledgeFSBulkLogicalDocumentDeleteItemPayload] = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBulkDocumentDeleteItemPayload(KnowledgeFSDocumentDeletePayload):
    document_id: str = Field(min_length=1, alias="documentId")


class KnowledgeFSBulkDocumentDeletePayload(BaseModel):
    documents: list[KnowledgeFSBulkDocumentDeleteItemPayload] = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSDocumentBatchDownloadPayload(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid")

    @field_validator("document_ids")
    @classmethod
    def validate_document_ids(cls, value: list[str]) -> list[str]:
        """Trim the ids; refuse blank and repeated ones."""
        normalized = [document_id.strip() for document_id in value]
        if any(not document_id for document_id in normalized):
            raise ValueError("document_ids must not contain empty identifiers")
        if len(set(normalized)) != len(normalized):
            raise ValueError("document_ids must be unique")
        return normalized


class KnowledgeFSDocumentMetadataPayload(BaseModel):
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")
    patch: dict[str, object]

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSMetadataFieldCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    type: KnowledgeFSMetadataFieldType

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSMetadataFieldUpdatePayload(BaseModel):
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")
    name: str = Field(min_length=1, max_length=255)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSDocumentReindexPayload(BaseModel):
    all: bool | None = None
    document_ids: list[str] | None = Field(default=None, min_length=1, max_length=100, alias="documentIds")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_target(self) -> "KnowledgeFSDocumentReindexPayload":
        """Exactly one target: ``all`` set to true, or a non-empty list of ids."""
        if bool(self.all) == bool(self.document_ids):
            raise ValueError("Exactly one of all=true or document_ids is required")
        return self


class KnowledgeFSBackgroundTaskFailureResponse(ResponseModel):
    document_id: str
    document_title: str | None = None
    error_code: str
    error_message: str
    failure: KnowledgeFSPublicFailureResponse
    job_id: str | None = None


class KnowledgeFSSemanticEnrichmentResponse(ResponseModel):
    error_code: str | None = None
    error_message: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    nodes_completed: int = Field(ge=0)
    nodes_total: int | None = Field(default=None, ge=0)
    provider_calls: int | None = Field(default=None, ge=0)
    provider_calls_maximum: int | None = Field(default=None, ge=0)
    state: KnowledgeFSSemanticEnrichmentState
    updated_at: datetime | None = None


class KnowledgeFSBackgroundTaskResponse(ResponseModel):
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
    failures: list[KnowledgeFSBackgroundTaskFailureResponse] | None = None
    id: str
    knowledge_space_id: str
    operation: KnowledgeFSBackgroundTaskOperation
    progress_completed: int = Field(ge=0)
    progress_failed: int = Field(ge=0)
    progress_percent: int = Field(ge=0, le=100)
    progress_total: int = Field(ge=0)
    semantic_enrichment: KnowledgeFSSemanticEnrichmentResponse | None = None
    source_id: str | None = None
    source_title: str | None = None
    state: KnowledgeFSBackgroundTaskState
    task_kind: KnowledgeFSBackgroundTaskKind
    updated_at: datetime


class KnowledgeFSBackgroundTaskListResponse(ResponseModel):
    data: list[KnowledgeFSBackgroundTaskResponse]
    next_cursor: str | None = None


class KnowledgeFSLogicalDocumentResponse(ResponseModel):
    latest_task: KnowledgeFSBackgroundTaskResponse | None = None
    active: KnowledgeFSDocumentRevisionResponse | None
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


class KnowledgeFSLogicalDocumentListResponse(ResponseModel):
    data: list[KnowledgeFSLogicalDocumentResponse]
    next_cursor: str | None = None


class KnowledgeFSBulkDocumentAvailabilityFailureResponse(ResponseModel):
    document_id: str
    status: KnowledgeFSDocumentAvailabilityFailureStatus


class KnowledgeFSBulkDocumentAvailabilityResponse(ResponseModel):
    items: list[KnowledgeFSLogicalDocumentResponse | KnowledgeFSBulkDocumentAvailabilityFailureResponse]
    total: int = Field(ge=0)


class KnowledgeFSResolvedDocumentReferenceResponse(ResponseModel):
    document_id: str
    revision: int = Field(ge=1)


class KnowledgeFSMetadataFieldResponse(ResponseModel):
    count: int = Field(ge=0)
    created_at: datetime
    id: str
    name: str
    row_version: int = Field(ge=0)
    type: KnowledgeFSMetadataFieldType
    updated_at: datetime


class KnowledgeFSMetadataFieldListResponse(ResponseModel):
    data: list[KnowledgeFSMetadataFieldResponse]
    next_cursor: str | None = None


class KnowledgeFSMetadataFieldDeleteResponse(ResponseModel):
    deleted: Literal[True]


class KnowledgeFSBulkDeletionAcceptedItemResponse(ResponseModel):
    document_id: str
    document_title: str | None = None
    job: KnowledgeFSDurableDeletionJobResponse
    status_url: str


class KnowledgeFSBulkDeletionResultResponse(ResponseModel):
    document_id: str
    status: KnowledgeFSBulkDeletionStatus
    job: KnowledgeFSDurableDeletionJobResponse | None = None
    status_url: str | None = None
    error: KnowledgeFSDurableDeletionErrorResponse | None = None


class KnowledgeFSBulkDeletionAcceptedResponse(ResponseModel):
    batch_id: str | None = None
    status_url: str | None = None
    results: list[KnowledgeFSBulkDeletionResultResponse] = Field(default_factory=list)
    items: list[KnowledgeFSBulkDeletionAcceptedItemResponse]
    total: int = Field(ge=1)


class KnowledgeFSDocumentCompilationJobResponse(ResponseModel):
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


class KnowledgeFSBulkJobFailureResponse(ResponseModel):
    document_id: str
    document_title: str | None = None
    job_id: str | None = None
    error_code: str
    error_message: str
    failure: KnowledgeFSPublicFailureResponse | None = None


class KnowledgeFSBulkJobResponse(ResponseModel):
    failures: list[KnowledgeFSBulkJobFailureResponse] = Field(default_factory=list)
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


class KnowledgeFSDocumentReindexItemResponse(ResponseModel):
    asset: KnowledgeFSDocumentResponse | None = None
    compilation_job: dict[str, object] | None = None
    document_id: str | None = None
    status: KnowledgeFSDocumentReindexStatus
    code: str | None = None
    error: str | None = None
    status_url: str | None = None


class KnowledgeFSDocumentReindexResponse(ResponseModel):
    bulk_job_id: str
    items: list[KnowledgeFSDocumentReindexItemResponse]
    total: int = Field(ge=0)


register_schema_models(
    console_ns,
    KnowledgeFSBackgroundTaskListQuery,
    KnowledgeFSDocumentReferenceQuery,
    KnowledgeFSBulkDocumentAvailabilityPayload,
    KnowledgeFSBulkDocumentDeletePayload,
    KnowledgeFSBulkLogicalDocumentDeletePayload,
    KnowledgeFSDocumentBatchDownloadPayload,
    KnowledgeFSDocumentDeletePayload,
    KnowledgeFSDocumentAvailabilityPayload,
    KnowledgeFSLogicalDocumentDeletePayload,
    KnowledgeFSDocumentMetadataPayload,
    KnowledgeFSMetadataFieldCreatePayload,
    KnowledgeFSMetadataFieldDeleteQuery,
    KnowledgeFSMetadataFieldListQuery,
    KnowledgeFSMetadataFieldUpdatePayload,
    KnowledgeFSDocumentReindexPayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSBackgroundTaskListResponse,
    KnowledgeFSBackgroundTaskResponse,
    KnowledgeFSBulkDeletionAcceptedResponse,
    KnowledgeFSBulkDocumentAvailabilityResponse,
    KnowledgeFSBulkJobResponse,
    KnowledgeFSDocumentCompilationJobResponse,
    KnowledgeFSDocumentReindexResponse,
    KnowledgeFSDocumentResponse,
    KnowledgeFSDurableDeletionAcceptedResponse,
    KnowledgeFSResolvedDocumentReferenceResponse,
    KnowledgeFSLogicalDocumentListResponse,
    KnowledgeFSLogicalDocumentResponse,
    KnowledgeFSMetadataFieldDeleteResponse,
    KnowledgeFSMetadataFieldListResponse,
    KnowledgeFSMetadataFieldResponse,
)


@contextmanager
def _documents_errors() -> Generator[None]:
    """Translate what the document routes can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except LogicalDocumentNotDownloadableError as error:
        raise KnowledgeFSResourceNotFoundHTTPError() from error
    except DocumentFileNotFoundError as error:
        raise KnowledgeFSDocumentObjectNotFoundHTTPError() from error
    except DocumentFileStorageUnavailableError as error:
        raise KnowledgeFSObjectStorageUnavailableHTTPError() from error
    except DocumentArchiveTooLargeError as error:
        raise KnowledgeFSDownloadTooLargeHTTPError() from error


def _task_kind(value: str) -> KnowledgeFSBackgroundTaskKind:
    """The task kind named in the path; an unknown kind is the KnowledgeFS ``invalid request`` error."""
    try:
        return KnowledgeFSBackgroundTaskKind(value)
    except ValueError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def _deletions(
    documents: list[KnowledgeFSBulkLogicalDocumentDeleteItemPayload] | list[KnowledgeFSBulkDocumentDeleteItemPayload],
) -> tuple[DocumentDeletionRequest, ...]:
    return tuple(
        DocumentDeletionRequest(document_id=document.document_id, expected_revision=document.expected_revision)
        for document in documents
    )


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/logical-documents")
class KnowledgeFSSpaceLogicalDocumentsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSLogicalDocumentListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base logical documents",
        console_ns.models[KnowledgeFSLogicalDocumentListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSLogicalDocumentListQuery)
    def get(self, query: KnowledgeFSLogicalDocumentListQuery, request_context: RequestContext, control_space_id: str):
        with _documents_errors():
            page = application_services().knowledge_fs.documents.list_logical_documents(
                context=request_context,
                control_space_id=control_space_id,
                cursor=query.cursor,
                limit=query.limit,
                query=query.query,
                status=query.status,
            )
        return dump_response(KnowledgeFSLogicalDocumentListResponse, page)

    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSBulkDocumentAvailabilityPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base logical document availability updated",
        console_ns.models[KnowledgeFSBulkDocumentAvailabilityResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBulkDocumentAvailabilityPayload)
    def patch(
        self,
        payload: KnowledgeFSBulkDocumentAvailabilityPayload,
        request_context: RequestContext,
        control_space_id: str,
    ):
        with _documents_errors():
            result = application_services().knowledge_fs.documents.bulk_update_logical_document_availability(
                context=request_context,
                control_space_id=control_space_id,
                documents=tuple(
                    DocumentAvailabilityChange(
                        document_id=document.document_id, expected_row_version=document.expected_row_version
                    )
                    for document in payload.documents
                ),
                enabled=payload.enabled,
            )
        return dump_response(KnowledgeFSBulkDocumentAvailabilityResponse, result)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/document-references/resolve")
class KnowledgeFSSpaceDocumentReferenceApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSDocumentReferenceQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Resolved Agent Knowledge Base document reference",
        console_ns.models[KnowledgeFSResolvedDocumentReferenceResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentReferenceQuery)
    def get(self, query: KnowledgeFSDocumentReferenceQuery, request_context: RequestContext, control_space_id: str):
        with _documents_errors():
            reference = application_services().knowledge_fs.documents.resolve_document_reference(
                context=request_context,
                control_space_id=control_space_id,
                document_asset_id=query.document_asset_id,
                document_asset_version=query.document_asset_version,
            )
        return dump_response(KnowledgeFSResolvedDocumentReferenceResponse, reference)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/logical-documents/bulk")
class KnowledgeFSSpaceBulkLogicalDocumentsApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSBulkLogicalDocumentDeletePayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base logical document deletions accepted",
        console_ns.models[KnowledgeFSBulkDeletionAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBulkLogicalDocumentDeletePayload)
    def delete(
        self,
        payload: KnowledgeFSBulkLogicalDocumentDeletePayload,
        request_context: RequestContext,
        control_space_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _documents_errors():
            accepted = application_services().knowledge_fs.documents.bulk_delete_logical_documents(
                context=request_context,
                control_space_id=control_space_id,
                documents=_deletions(payload.documents),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSBulkDeletionAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/logical-documents/download-zip")
class KnowledgeFSSpaceLogicalDocumentsDownloadApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentBatchDownloadPayload.__name__])
    @console_ns.produces(["application/zip"])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base logical documents ZIP",
        console_ns.models[BinaryFileResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge", rbac_checks=(_DOWNLOAD_PERMISSION,))
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentBatchDownloadPayload)
    def post(
        self, payload: KnowledgeFSDocumentBatchDownloadPayload, request_context: RequestContext, control_space_id: str
    ):
        with _documents_errors(), ExitStack() as stack:
            archive = application_services().knowledge_fs.documents.archive_logical_document_files(
                context=request_context, control_space_id=control_space_id, document_ids=tuple(payload.document_ids)
            )
            zip_path = stack.enter_context(archive)
            response = send_file(
                zip_path, mimetype="application/zip", as_attachment=True, download_name=_ZIP_DOWNLOAD_NAME
            )
            # The ZIP file is removed once the response is sent.
            cleanup = stack.pop_all()
            response.call_on_close(cleanup.close)
            return response


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/logical-documents/<string:document_id>/download")
class KnowledgeFSSpaceLogicalDocumentDownloadApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.produces(["application/octet-stream"])
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base logical document", console_ns.models[BinaryFileResponse.__name__]
    )
    @console_account_admission(billing_rate_limit="knowledge", rbac_checks=(_DOWNLOAD_PERMISSION,))
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, document_id: str):
        with _documents_errors():
            opened = application_services().knowledge_fs.documents.open_logical_document_file(
                context=request_context, control_space_id=control_space_id, document_id=document_id
            )
        response = Response(opened.body, content_type=opened.file.mime_type or "application/octet-stream")
        response.content_length = opened.file.size_bytes
        response.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(opened.file.filename, safe='')}"
        response.headers["ETag"] = f'"{opened.file.sha256}"'
        return response


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/logical-documents/<string:document_id>")
class KnowledgeFSSpaceLogicalDocumentApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base logical document",
        console_ns.models[KnowledgeFSLogicalDocumentResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, document_id: str):
        with _documents_errors():
            document = application_services().knowledge_fs.documents.get_logical_document(
                context=request_context, control_space_id=control_space_id, document_id=document_id
            )
        return dump_response(KnowledgeFSLogicalDocumentResponse, document)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentAvailabilityPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base logical document availability updated",
        console_ns.models[KnowledgeFSLogicalDocumentResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentAvailabilityPayload)
    def patch(
        self,
        payload: KnowledgeFSDocumentAvailabilityPayload,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
    ):
        with _documents_errors():
            document = application_services().knowledge_fs.documents.update_logical_document_availability(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                enabled=payload.enabled,
                expected_row_version=payload.expected_row_version,
            )
        return dump_response(KnowledgeFSLogicalDocumentResponse, document)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSLogicalDocumentDeletePayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base logical document deletion accepted",
        console_ns.models[KnowledgeFSDurableDeletionAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSLogicalDocumentDeletePayload)
    def delete(
        self,
        payload: KnowledgeFSLogicalDocumentDeletePayload,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _documents_errors():
            accepted = application_services().knowledge_fs.documents.delete_logical_document(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                expected_revision=payload.expected_revision,
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSDurableDeletionAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/metadata")
class KnowledgeFSSpaceMetadataApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSMetadataFieldListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base metadata fields",
        console_ns.models[KnowledgeFSMetadataFieldListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSMetadataFieldListQuery)
    def get(self, query: KnowledgeFSMetadataFieldListQuery, request_context: RequestContext, control_space_id: str):
        with _documents_errors():
            page = application_services().knowledge_fs.documents.list_metadata_fields(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor, limit=query.limit
            )
        return dump_response(KnowledgeFSMetadataFieldListResponse, page)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSMetadataFieldCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base metadata field created",
        console_ns.models[KnowledgeFSMetadataFieldResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSMetadataFieldCreatePayload)
    def post(
        self, payload: KnowledgeFSMetadataFieldCreatePayload, request_context: RequestContext, control_space_id: str
    ):
        with _documents_errors():
            field = application_services().knowledge_fs.documents.create_metadata_field(
                context=request_context, control_space_id=control_space_id, name=payload.name, field_type=payload.type
            )
        return dump_response(KnowledgeFSMetadataFieldResponse, field), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/metadata/<string:field_id>")
class KnowledgeFSSpaceMetadataFieldApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSMetadataFieldUpdatePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base metadata field updated",
        console_ns.models[KnowledgeFSMetadataFieldResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSMetadataFieldUpdatePayload)
    def patch(
        self,
        payload: KnowledgeFSMetadataFieldUpdatePayload,
        request_context: RequestContext,
        control_space_id: str,
        field_id: str,
    ):
        with _documents_errors():
            field = application_services().knowledge_fs.documents.update_metadata_field(
                context=request_context,
                control_space_id=control_space_id,
                field_id=field_id,
                expected_row_version=payload.expected_row_version,
                name=payload.name,
            )
        return dump_response(KnowledgeFSMetadataFieldResponse, field)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSMetadataFieldDeleteQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base metadata field deleted",
        console_ns.models[KnowledgeFSMetadataFieldDeleteResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, field_id: str):
        query = knowledge_fs_query(KnowledgeFSMetadataFieldDeleteQuery)
        with _documents_errors():
            deletion = application_services().knowledge_fs.documents.delete_metadata_field(
                context=request_context,
                control_space_id=control_space_id,
                field_id=field_id,
                expected_row_version=query.expected_row_version,
            )
        return dump_response(KnowledgeFSMetadataFieldDeleteResponse, deletion)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/bulk")
class KnowledgeFSSpaceBulkDocumentsApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSBulkDocumentDeletePayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base document deletions accepted",
        console_ns.models[KnowledgeFSBulkDeletionAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBulkDocumentDeletePayload)
    def delete(
        self, payload: KnowledgeFSBulkDocumentDeletePayload, request_context: RequestContext, control_space_id: str
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _documents_errors():
            accepted = application_services().knowledge_fs.documents.bulk_delete_documents(
                context=request_context,
                control_space_id=control_space_id,
                documents=_deletions(payload.documents),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSBulkDeletionAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/reindex")
class KnowledgeFSSpaceDocumentReindexApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentReindexPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document reindex queued",
        console_ns.models[KnowledgeFSDocumentReindexResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentReindexPayload)
    def post(self, payload: KnowledgeFSDocumentReindexPayload, request_context: RequestContext, control_space_id: str):
        target = DocumentReindexTarget(
            all=payload.all,
            document_ids=tuple(payload.document_ids) if payload.document_ids is not None else None,
        )
        with _documents_errors():
            result = application_services().knowledge_fs.documents.reindex_documents(
                context=request_context, control_space_id=control_space_id, target=target
            )
        return dump_response(KnowledgeFSDocumentReindexResponse, result)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>")
class KnowledgeFSSpaceDocumentApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document",
        console_ns.models[KnowledgeFSDocumentResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, document_id: str):
        with _documents_errors():
            document = application_services().knowledge_fs.documents.get_document(
                context=request_context, control_space_id=control_space_id, document_id=document_id
            )
        return dump_response(KnowledgeFSDocumentResponse, document)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentMetadataPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document metadata updated",
        console_ns.models[KnowledgeFSLogicalDocumentResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentMetadataPayload)
    def patch(
        self,
        payload: KnowledgeFSDocumentMetadataPayload,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
    ):
        with _documents_errors():
            document = application_services().knowledge_fs.documents.update_document_metadata(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                expected_row_version=payload.expected_row_version,
                patch=payload.patch,
            )
        return dump_response(KnowledgeFSLogicalDocumentResponse, document)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentDeletePayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base document deletion accepted",
        console_ns.models[KnowledgeFSDurableDeletionAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentDeletePayload)
    def delete(
        self,
        payload: KnowledgeFSDocumentDeletePayload,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _documents_errors():
            accepted = application_services().knowledge_fs.documents.delete_document(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                expected_revision=payload.expected_revision,
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSDurableDeletionAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/jobs/<string:job_id>")
class KnowledgeFSSpaceCompilationJobApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base compilation job",
        console_ns.models[KnowledgeFSDocumentCompilationJobResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, job_id: str):
        with _documents_errors():
            job = application_services().knowledge_fs.documents.get_compilation_job(
                context=request_context, control_space_id=control_space_id, job_id=job_id
            )
        return dump_response(KnowledgeFSDocumentCompilationJobResponse, job)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base compilation job canceled",
        console_ns.models[KnowledgeFSDocumentCompilationJobResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, job_id: str):
        with _documents_errors():
            job = application_services().knowledge_fs.documents.cancel_compilation_job(
                context=request_context, control_space_id=control_space_id, job_id=job_id
            )
        return dump_response(KnowledgeFSDocumentCompilationJobResponse, job)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/jobs/<string:job_id>/retry")
class KnowledgeFSSpaceCompilationJobRetryApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base compilation job retried",
        console_ns.models[KnowledgeFSDocumentCompilationJobResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, job_id: str):
        with _documents_errors():
            job = application_services().knowledge_fs.documents.retry_compilation_job(
                context=request_context, control_space_id=control_space_id, job_id=job_id
            )
        return dump_response(KnowledgeFSDocumentCompilationJobResponse, job)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/bulk-jobs/<string:job_id>")
class KnowledgeFSSpaceBulkJobApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base bulk job",
        console_ns.models[KnowledgeFSBulkJobResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, job_id: str):
        with _documents_errors():
            job = application_services().knowledge_fs.documents.get_bulk_job(
                context=request_context, control_space_id=control_space_id, job_id=job_id
            )
        return dump_response(KnowledgeFSBulkJobResponse, job)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/background-tasks")
class KnowledgeFSSpaceBackgroundTasksApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSBackgroundTaskListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base background tasks",
        console_ns.models[KnowledgeFSBackgroundTaskListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBackgroundTaskListQuery)
    def get(self, query: KnowledgeFSBackgroundTaskListQuery, request_context: RequestContext, control_space_id: str):
        with _documents_errors():
            page = application_services().knowledge_fs.documents.list_background_tasks(
                context=request_context,
                control_space_id=control_space_id,
                cursor=query.cursor,
                limit=query.limit,
                task_ids=query.task_ids,
            )
        return dump_response(KnowledgeFSBackgroundTaskListResponse, page)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/background-tasks/<string:task_kind>/<string:task_id>/cancel"
)
class KnowledgeFSSpaceBackgroundTaskCancelApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base background task canceled",
        console_ns.models[KnowledgeFSBackgroundTaskResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, task_kind: str, task_id: str):
        kind = _task_kind(task_kind)
        with _documents_errors():
            task = application_services().knowledge_fs.documents.cancel_background_task(
                context=request_context, control_space_id=control_space_id, task_kind=kind, task_id=task_id
            )
        return dump_response(KnowledgeFSBackgroundTaskResponse, task)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/background-tasks/<string:task_kind>/<string:task_id>/retry"
)
class KnowledgeFSSpaceBackgroundTaskRetryApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base background task retried",
        console_ns.models[KnowledgeFSBackgroundTaskResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, task_kind: str, task_id: str):
        kind = _task_kind(task_kind)
        with _documents_errors():
            task = application_services().knowledge_fs.documents.retry_background_task(
                context=request_context, control_space_id=control_space_id, task_kind=kind, task_id=task_id
            )
        return dump_response(KnowledgeFSBackgroundTaskResponse, task)
