"""Console routes of Uploads: staged files, upload sessions, and the documents list and upload of a knowledge base.

A browser stages a file in the workspace first and then claims it into a knowledge base with a
JSON request to ``/documents``; older clients still send the file itself there as multipart form
data. Clients that upload to object storage themselves drive an upload session instead.
"""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Literal

from flask import request
from flask_restx import Resource
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, RootModel, ValidationError

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSRateLimitHTTPError,
    KnowledgeFSRequestRejectedHTTPError,
    KnowledgeFSRequestTooLargeHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    KnowledgeFSStagedUploadConflictHTTPError,
    KnowledgeFSStagedUploadInvalidHTTPError,
    KnowledgeFSStagedUploadNotFoundHTTPError,
    KnowledgeFSStagedUploadTooLargeHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS,
    knowledge_fs_enabled,
    knowledge_fs_idempotency_key,
    knowledge_fs_validate,
)
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import RelayedHTTPError
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the Service API documents list, which answers with the same models.
from services.knowledge_fs.product_dto import (
    KnowledgeFSCursorQuery,
    KnowledgeFSDocumentListResponse,
    KnowledgeFSDocumentResponse,
)
from services.knowledge_fs.uploads.contracts import (
    KnowledgeFSUploadSessionMode,
    KnowledgeFSUploadSessionStatus,
    NewUploadSession,
    UploadedDocumentFile,
    UploadedPart,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadConflictError,
    KnowledgeFSStagedUploadInvalidError,
    KnowledgeFSStagedUploadNotFoundError,
    KnowledgeFSStagedUploadScanBlockedError,
    KnowledgeFSStagedUploadTooLargeError,
    UploadRequestMalformedError,
    UploadRequestTooLargeError,
    UploadSessionRequestInvalidError,
)

# Room for the multipart boundaries and headers around a file of the largest accepted size.
_MULTIPART_OVERHEAD_MAX_BYTES = 64 * 1024
# The error code of a scan refusal that names no reason.
_SCAN_REFUSED_WITHOUT_REASON = "file_scan_unavailable"

_STAGED_UPLOAD_PARAMS = {
    "file": {
        "description": "Workspace-scoped document bytes staged before Agent Knowledge Base admission",
        "in": "formData",
        "type": "file",
        "required": True,
    }
}
_SMALL_FILE_UPLOAD_PARAMS = {
    "file": {
        "description": "Strictly bounded small-file fallback payload",
        "in": "formData",
        "type": "file",
        "required": True,
    }
}


class KnowledgeFSDocumentStagedUploadPayload(BaseModel):
    upload_id: str = Field(min_length=1, max_length=255)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSUploadSessionCreatePayload(BaseModel):
    checksum_sha256_base64: str = Field(min_length=1, max_length=255, alias="checksumSha256Base64")
    content_type: str = Field(min_length=1, max_length=255, alias="contentType")
    expected_size_bytes: int = Field(gt=0, alias="expectedSizeBytes")
    file_name: str = Field(min_length=1, max_length=512, alias="fileName")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSUploadPartPresignPayload(BaseModel):
    checksum_sha256_base64: str = Field(min_length=1, max_length=255, alias="checksumSha256Base64")
    content_length: int = Field(gt=0, alias="contentLength")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSUploadSessionPartPayload(BaseModel):
    checksum_sha256_base64: str | None = Field(default=None, min_length=1, max_length=255, alias="checksumSha256Base64")
    etag: str = Field(min_length=1, max_length=255)
    part_number: int = Field(ge=1, le=10_000, alias="partNumber")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSUploadSessionCompletePayload(BaseModel):
    parts: list[KnowledgeFSUploadSessionPartPayload] | None = Field(default=None, max_length=10_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSUploadSessionAbortPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeFSStagedUploadResponse(ResponseModel):
    id: str
    file_name: str = Field(validation_alias=AliasChoices("file_name", "fileName"))
    content_type: str = Field(validation_alias=AliasChoices("content_type", "contentType"))
    size_bytes: int = Field(gt=0, validation_alias=AliasChoices("size_bytes", "sizeBytes"))
    status: KnowledgeFSStagedUploadStatus
    expires_at: datetime = Field(validation_alias=AliasChoices("expires_at", "expiresAt"))


class KnowledgeFSDocumentStagedUploadAcceptedResponse(ResponseModel):
    status: Literal["accepted"] = "accepted"
    upload_id: str
    document_asset_id: str
    compilation_job_id: str


class KnowledgeFSDocumentUploadCompilationJobResponse(ResponseModel):
    id: str
    stage: Literal["queued"]


class KnowledgeFSDocumentUploadLogicalDocumentResponse(ResponseModel):
    id: str
    revision: int = Field(ge=1)


class KnowledgeFSDocumentUploadAcceptedResponse(ResponseModel):
    asset: KnowledgeFSDocumentResponse
    asset_status_url: str | None = Field(
        default=None, validation_alias=AliasChoices("asset_status_url", "assetStatusUrl")
    )
    compilation_job: KnowledgeFSDocumentUploadCompilationJobResponse = Field(
        validation_alias=AliasChoices("compilation_job", "compilationJob")
    )
    document_revision: int = Field(ge=1, validation_alias=AliasChoices("document_revision", "documentRevision"))
    logical_document: KnowledgeFSDocumentUploadLogicalDocumentResponse = Field(
        validation_alias=AliasChoices("logical_document", "logicalDocument")
    )
    logical_document_id: str = Field(validation_alias=AliasChoices("logical_document_id", "logicalDocumentId"))
    status: Literal["accepted"] | None = None
    status_url: str = Field(validation_alias=AliasChoices("status_url", "statusUrl"))


class KnowledgeFSDocumentCreateAcceptedResponse(
    RootModel[KnowledgeFSDocumentStagedUploadAcceptedResponse | KnowledgeFSDocumentUploadAcceptedResponse]
):
    """Accepted staged or legacy multipart upload, preserving both response shapes."""


class KnowledgeFSUploadSessionResponse(ResponseModel):
    compilation_job_id: str | None = Field(
        default=None, validation_alias=AliasChoices("compilation_job_id", "compilationJobId")
    )
    completed_at: int | None = Field(default=None, validation_alias=AliasChoices("completed_at", "completedAt"))
    document_asset_id: str | None = Field(
        default=None, validation_alias=AliasChoices("document_asset_id", "documentAssetId")
    )
    expected_size_bytes: int = Field(gt=0, validation_alias=AliasChoices("expected_size_bytes", "expectedSizeBytes"))
    expires_at: int = Field(ge=0, validation_alias=AliasChoices("expires_at", "expiresAt"))
    id: str = Field(min_length=1, max_length=255)
    mode: KnowledgeFSUploadSessionMode
    multipart_part_count: int | None = Field(
        default=None, ge=1, validation_alias=AliasChoices("multipart_part_count", "multipartPartCount")
    )
    multipart_part_size_bytes: int | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("multipart_part_size_bytes", "multipartPartSizeBytes"),
    )
    status: KnowledgeFSUploadSessionStatus


class KnowledgeFSPresignedUploadResponse(ResponseModel):
    expires_at: int = Field(ge=0, validation_alias=AliasChoices("expires_at", "expiresAt"))
    headers: dict[str, str]
    method: Literal["PUT"]
    url: str = Field(min_length=1, max_length=8_192)


class KnowledgeFSUploadSessionCreateResponse(ResponseModel):
    session: KnowledgeFSUploadSessionResponse
    upload: KnowledgeFSPresignedUploadResponse | None = None


class KnowledgeFSUploadSessionMutationResponse(ResponseModel):
    session: KnowledgeFSUploadSessionResponse


class KnowledgeFSSmallFileUploadResponse(ResponseModel):
    session: KnowledgeFSUploadSessionResponse


register_schema_models(
    console_ns,
    KnowledgeFSCursorQuery,
    KnowledgeFSDocumentStagedUploadPayload,
    KnowledgeFSUploadPartPresignPayload,
    KnowledgeFSUploadSessionAbortPayload,
    KnowledgeFSUploadSessionCompletePayload,
    KnowledgeFSUploadSessionCreatePayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSDocumentListResponse,
    KnowledgeFSDocumentResponse,
    KnowledgeFSDocumentUploadAcceptedResponse,
    KnowledgeFSDocumentStagedUploadAcceptedResponse,
    KnowledgeFSDocumentCreateAcceptedResponse,
    KnowledgeFSSmallFileUploadResponse,
    KnowledgeFSStagedUploadResponse,
    KnowledgeFSPresignedUploadResponse,
    KnowledgeFSUploadSessionCreateResponse,
    KnowledgeFSUploadSessionMutationResponse,
)


@contextmanager
def _uploads_errors() -> Generator[None]:
    """Translate what the upload routes can fail with; the staged-upload answers keep their generic bodies."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except KnowledgeFSStagedUploadScanBlockedError as error:
        # The details carry the structured reason so the upload UI can name the file, the cause
        # and the next step in the user's language.
        raise RelayedHTTPError(
            status=HTTPStatus.UNPROCESSABLE_ENTITY,
            error_code=error.verdict.error_code or _SCAN_REFUSED_WITHOUT_REASON,
            message=error.verdict.message,
            details=error.verdict.details,
        ) from error
    except KnowledgeFSStagedUploadNotFoundError as error:
        raise KnowledgeFSStagedUploadNotFoundHTTPError() from error
    except KnowledgeFSStagedUploadConflictError as error:
        raise KnowledgeFSStagedUploadConflictHTTPError() from error
    except KnowledgeFSStagedUploadTooLargeError as error:
        raise KnowledgeFSStagedUploadTooLargeHTTPError() from error
    except KnowledgeFSStagedUploadInvalidError as error:
        raise KnowledgeFSStagedUploadInvalidHTTPError() from error
    except UploadRequestTooLargeError as error:
        raise KnowledgeFSRequestTooLargeHTTPError() from error
    except UploadRequestMalformedError as error:
        raise KnowledgeFSRequestRejectedHTTPError() from error
    except UploadSessionRequestInvalidError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def _read_document_file(max_bytes: int) -> UploadedDocumentFile:
    """Read the request's one form field ``file``, holding at most ``max_bytes`` of it.

    Raises ``UploadRequestTooLargeError`` when the request or the file is larger, and
    ``UploadRequestMalformedError`` unless the form holds exactly one named, non-empty file and
    nothing else. A file without a declared type is ``application/octet-stream``.
    """
    content_length = request.content_length
    if content_length is not None and content_length > max_bytes + _MULTIPART_OVERHEAD_MAX_BYTES:
        raise UploadRequestTooLargeError("The upload request is too large")
    uploads = request.files.getlist("file")
    if set(request.files) != {"file"} or len(uploads) != 1 or request.form:
        raise UploadRequestMalformedError("The upload request must carry exactly one file")
    upload = uploads[0]
    if not upload.filename:
        raise UploadRequestMalformedError("The uploaded file has no name")
    body = upload.stream.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise UploadRequestTooLargeError("The uploaded file is too large")
    if not body:
        raise UploadRequestMalformedError("The uploaded file is empty")
    return UploadedDocumentFile(
        filename=upload.filename, content_type=upload.mimetype or "application/octet-stream", body=body
    )


def _read_small_file_body(max_bytes: int) -> bytes:
    """The bytes of the request's one form field ``file``, read as ``_read_document_file`` does."""
    return _read_document_file(max_bytes).body


def _staged_upload_claim() -> KnowledgeFSDocumentStagedUploadPayload:
    """The JSON body of a claim; one that does not match is the KnowledgeFS ``invalid request`` error."""
    try:
        return KnowledgeFSDocumentStagedUploadPayload.model_validate(console_ns.payload or {})
    except ValidationError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


@console_ns.route("/knowledge-fs/uploads")
class KnowledgeFSStagedUploadsApi(Resource):
    @error_responses(
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.doc(consumes=["multipart/form-data"], params=_STAGED_UPLOAD_PARAMS)
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base document bytes staged in the current workspace",
        console_ns.models[KnowledgeFSStagedUploadResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext):
        with _uploads_errors():
            staged = application_services().knowledge_fs.uploads.stage_upload(
                context=request_context, read_file=_read_document_file
            )
        return dump_response(KnowledgeFSStagedUploadResponse, staged), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/uploads/<string:upload_id>")
class KnowledgeFSStagedUploadApi(Resource):
    @error_responses(KnowledgeFSOperationUnavailableHTTPError)
    @console_ns.response(HTTPStatus.NO_CONTENT, "Agent Knowledge Base staged upload discarded")
    @console_account_admission()
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, upload_id: str):
        with _uploads_errors():
            application_services().knowledge_fs.uploads.abort_staged_upload(
                context=request_context, upload_id=upload_id
            )
        return "", HTTPStatus.NO_CONTENT


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents")
class KnowledgeFSSpaceDocumentsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSCursorQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base documents",
        console_ns.models[KnowledgeFSDocumentListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSCursorQuery)
    def get(self, query: KnowledgeFSCursorQuery, request_context: RequestContext, control_space_id: str):
        # ``limit`` is accepted but not forwarded: KnowledgeFS pages documents by its own size.
        with _uploads_errors():
            page = application_services().knowledge_fs.documents.list_documents(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor
            )
        return dump_response(KnowledgeFSDocumentListResponse, page)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
        KnowledgeFSRateLimitHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSDocumentStagedUploadPayload.__name__])
    @console_ns.doc(
        description=(
            "Claim a workspace-staged upload. Multipart file bodies remain accepted as a legacy compatibility path."
        )
    )
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base document accepted for processing",
        console_ns.models[KnowledgeFSDocumentCreateAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str):
        uploads = application_services().knowledge_fs.uploads
        if request.is_json:
            claim = _staged_upload_claim()
            with _uploads_errors():
                claimed = uploads.claim(
                    context=request_context, control_space_id=control_space_id, upload_id=claim.upload_id
                )
            return dump_response(KnowledgeFSDocumentStagedUploadAcceptedResponse, claimed), HTTPStatus.ACCEPTED
        with _uploads_errors():
            accepted = uploads.create_document(
                context=request_context, control_space_id=control_space_id, read_file=_read_document_file
            )
        return dump_response(KnowledgeFSDocumentUploadAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/upload-sessions")
class KnowledgeFSSpaceUploadSessionsApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSUploadSessionCreatePayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base upload session created",
        console_ns.models[KnowledgeFSUploadSessionCreateResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSUploadSessionCreatePayload)
    def post(
        self, payload: KnowledgeFSUploadSessionCreatePayload, request_context: RequestContext, control_space_id: str
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _uploads_errors():
            created = application_services().knowledge_fs.uploads.create_upload_session(
                context=request_context,
                control_space_id=control_space_id,
                upload=NewUploadSession(
                    checksum_sha256_base64=payload.checksum_sha256_base64,
                    content_type=payload.content_type,
                    expected_size_bytes=payload.expected_size_bytes,
                    file_name=payload.file_name,
                ),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSUploadSessionCreateResponse, created), HTTPStatus.CREATED


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/upload-sessions/"
    "<string:upload_session_id>/parts/<int:part_number>/presign",
)
class KnowledgeFSSpaceUploadSessionPartPresignApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSUploadPartPresignPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base upload part URL created",
        console_ns.models[KnowledgeFSPresignedUploadResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSUploadPartPresignPayload)
    def post(
        self,
        payload: KnowledgeFSUploadPartPresignPayload,
        request_context: RequestContext,
        control_space_id: str,
        upload_session_id: str,
        part_number: int,
    ):
        with _uploads_errors():
            presigned = application_services().knowledge_fs.uploads.presign_upload_session_part(
                context=request_context,
                control_space_id=control_space_id,
                upload_session_id=upload_session_id,
                part_number=part_number,
                checksum_sha256_base64=payload.checksum_sha256_base64,
                size=payload.content_length,
            )
        return dump_response(KnowledgeFSPresignedUploadResponse, presigned)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/upload-sessions/<string:upload_session_id>/complete",
)
class KnowledgeFSSpaceUploadSessionCompleteApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSUploadSessionCompletePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base upload session completed",
        console_ns.models[KnowledgeFSUploadSessionMutationResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSUploadSessionCompletePayload)
    def post(
        self,
        payload: KnowledgeFSUploadSessionCompletePayload,
        request_context: RequestContext,
        control_space_id: str,
        upload_session_id: str,
    ):
        parts = (
            None
            if payload.parts is None
            else tuple(
                UploadedPart(
                    etag=part.etag, part_number=part.part_number, checksum_sha256_base64=part.checksum_sha256_base64
                )
                for part in payload.parts
            )
        )
        with _uploads_errors():
            changed = application_services().knowledge_fs.uploads.complete_upload_session(
                context=request_context,
                control_space_id=control_space_id,
                upload_session_id=upload_session_id,
                parts=parts,
            )
        return dump_response(KnowledgeFSUploadSessionMutationResponse, changed)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/upload-sessions/<string:upload_session_id>/abort",
)
class KnowledgeFSSpaceUploadSessionAbortApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSUploadSessionAbortPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base upload session aborted",
        console_ns.models[KnowledgeFSUploadSessionMutationResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSUploadSessionAbortPayload)
    def post(
        self,
        payload: KnowledgeFSUploadSessionAbortPayload,
        request_context: RequestContext,
        control_space_id: str,
        upload_session_id: str,
    ):
        with _uploads_errors():
            changed = application_services().knowledge_fs.uploads.abort_upload_session(
                context=request_context, control_space_id=control_space_id, upload_session_id=upload_session_id
            )
        return dump_response(KnowledgeFSUploadSessionMutationResponse, changed)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/upload-sessions/<string:upload_session_id>/small-file"
)
class KnowledgeFSSpaceSmallFileUploadApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestTooLargeHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.doc(consumes=["multipart/form-data"], params=_SMALL_FILE_UPLOAD_PARAMS)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base small-file fallback completed",
        console_ns.models[KnowledgeFSSmallFileUploadResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, upload_session_id: str):
        with _uploads_errors():
            changed = application_services().knowledge_fs.uploads.upload_small_file(
                context=request_context,
                control_space_id=control_space_id,
                upload_session_id=upload_session_id,
                read_body=_read_small_file_body,
            )
        return dump_response(KnowledgeFSSmallFileUploadResponse, changed)
