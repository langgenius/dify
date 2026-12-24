"""File endpoints reached with an AppDeploy file grant.

The public ``files`` blueprint admits subject-scoped Bearer grants for uploads,
production, resolution and preview. Only multipart upload also accepts the
gateway audience, which may supply the user in the form body. Content instead
authenticates with a per-file query token so it can be used in ``<img src>``.
Workers with a produce grant may also materialize the owner without storing a file.
"""

from __future__ import annotations

from typing import IO
from urllib.parse import quote
from uuid import UUID

from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from werkzeug.datastructures import FileStorage

import services
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    RemoteFileUploadError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.files import files_ns
from controllers.files.wraps import (
    FileGrantInvalidError,
    GrantedFileNotFoundError,
    file_grant_required,
    upload_grant_required,
)
from controllers.trigger.webhook_request import WebhookRequestParser
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.file_fields import FileResponse
from fields.file_grant_fields import ResolvedFileResponse
from libs.exception import BaseHTTPException
from libs.helper import dump_response
from services.entities.file_grant_entities import (
    FileContent,
    FileGrantClaims,
    FileGrantOwnerRequest,
    FileGrantScope,
    FileKind,
    FileRef,
    GatewayUploadGrantClaims,
    StoredUpload,
)
from services.errors.file_grant import (
    AppNotFoundError,
    EndUserNotFoundError,
    InvalidFileGrantError,
    InvalidSubjectError,
    RemoteFileUnavailableError,
    TooManyFileRefsError,
)
from services.file_grant_service import MAX_FILE_GRANT_REFS, FileGrantService

# Everything outside this whitelist is served as an attachment. Produced files
# carry a plugin-declared MIME type, so SVG and the rest of the XML family must
# never render in the viewer's origin.
INLINE_MIME_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})


class InvalidFileRequestError(BaseHTTPException):
    error_code = "invalid_request"
    description = "The file request is malformed."
    code = 400


class InvalidParamError(BaseHTTPException):
    error_code = "invalid_param"
    description = "Invalid parameter."
    code = 400


class FileRefPayload(BaseModel):
    id: str
    kind: FileKind


class RemoteFileUploadPayload(BaseModel):
    url: HttpUrl = Field(description="Remote file URL to fetch and store")


class FileResolvePayload(BaseModel):
    files: list[FileRefPayload] = Field(default_factory=list, max_length=MAX_FILE_GRANT_REFS)


class FileContentQuery(BaseModel):
    token: str = Field(description="Signed content token scoped to this file")


class FilePreviewQuery(BaseModel):
    kind: FileKind = Field(default=FileKind.UPLOAD, description="File kind to preview (upload or tool)")


class RemoteFileUploadResponse(FileResponse):
    """Dify's upload shape plus the ``url`` key its remote-upload clients read.

    Dify has no service-api remote upload for this endpoint to stand in for, and
    the web and console one it does have answers under ``url``. Carrying both
    names lets a client of either move over untouched; they hold one URL.
    """

    url: str


class ProducedFileResponse(ResponseModel):
    id: str
    name: str
    size: int
    mime_type: str | None = None
    url: str
    internal_url: str


class FileResolveResponse(ResponseModel):
    files: list[ResolvedFileResponse]


class FileGrantOwnerResponse(ResponseModel):
    end_user_id: str


register_schema_models(files_ns, RemoteFileUploadPayload, FileResolvePayload)
register_response_schema_models(
    files_ns, FileResponse, RemoteFileUploadResponse, ProducedFileResponse, FileResolveResponse, FileGrantOwnerResponse
)


@files_ns.route("/appdeploy/upload")
class GrantedFileUploadApi(Resource):
    """Store one uploaded file against the grant's subject (or gateway-declared user)."""

    @upload_grant_required()
    @files_ns.doc("grant_upload_file")
    @files_ns.doc(
        responses={
            201: "File uploaded",
            400: "No file uploaded, invalid user, the file has no name, or its extension is blocked",
            401: "Invalid grant",
            403: "Grant lacks the upload scope",
            413: "File too large",
            415: "Unsupported file type",
        }
    )
    @files_ns.response(201, "File uploaded", files_ns.models[FileResponse.__name__])
    def post(self, grant: FileGrantClaims | GatewayUploadGrantClaims):
        if isinstance(grant, GatewayUploadGrantClaims):
            user = request.form.get("user")
            if user is None:
                raise InvalidParamError("user form field is required")
            try:
                FileGrantService.validate_run_user(user)
            except InvalidSubjectError as exc:
                raise InvalidParamError("user is invalid") from exc
            upload = _single_upload(require_filename=True)
            upload_file, signed_url = _store_gateway_upload(
                grant,
                user=user,
                filename=upload.filename or "",
                stream=upload.stream,
                mimetype=upload.mimetype,
            )
            return _granted_file_response(upload_file, signed_url=signed_url), 201

        upload = _single_upload(require_filename=True)
        upload_file, signed_url = _store_upload(
            grant,
            filename=upload.filename or "",
            stream=upload.stream,
            mimetype=upload.mimetype,
        )
        return _granted_file_response(upload_file, signed_url=signed_url), 201


@files_ns.route("/appdeploy/remote-upload")
class GrantedRemoteFileUploadApi(Resource):
    """Fetch a remote URL through the SSRF-safe fetcher and store it."""

    @file_grant_required(FileGrantScope.UPLOAD)
    @files_ns.doc("grant_upload_remote_file")
    @files_ns.expect(files_ns.models[RemoteFileUploadPayload.__name__])
    @files_ns.doc(
        responses={
            201: "Remote file uploaded",
            400: "Invalid URL, unfetchable remote file, or a blocked extension",
            401: "Invalid grant",
            403: "Grant lacks the upload scope",
            413: "File too large",
            415: "Unsupported file type",
        }
    )
    @files_ns.response(201, "Remote file uploaded", files_ns.models[RemoteFileUploadResponse.__name__])
    def post(self, grant: FileGrantClaims):
        try:
            payload = RemoteFileUploadPayload.model_validate(files_ns.payload or {})
        except ValidationError as exc:
            raise InvalidFileRequestError(str(exc)) from exc

        try:
            upload_file, signed_url = application_services().file_grants.store_remote_upload(
                claims=grant,
                url=str(payload.url),
            )
        except RemoteFileUnavailableError as exc:
            raise RemoteFileUploadError(f"Failed to fetch file from {payload.url}") from exc
        except InvalidSubjectError as exc:
            raise FileGrantInvalidError() from exc
        except (AppNotFoundError, EndUserNotFoundError) as exc:
            raise GrantedFileNotFoundError() from exc
        except services.errors.file.FileTooLargeError as exc:
            raise FileTooLargeError(exc.description) from exc
        except services.errors.file.BlockedFileExtensionError as exc:
            raise BlockedFileExtensionError(exc.description) from exc
        except services.errors.file.UnsupportedFileTypeError as caught_error:
            raise UnsupportedFileTypeError() from caught_error
        return _granted_file_response(upload_file, signed_url=signed_url) | {"url": signed_url}, 201


@files_ns.route("/appdeploy/owner")
class GrantedFileOwnerApi(Resource):
    """Materialize the owner already authorized by a worker's produce grant."""

    @file_grant_required(FileGrantScope.PRODUCE)
    @files_ns.doc("grant_materialize_file_owner")
    @files_ns.doc(responses={401: "Invalid grant", 403: "Grant lacks the produce scope", 404: "App not found"})
    @files_ns.response(200, "File owner materialized", files_ns.models[FileGrantOwnerResponse.__name__])
    def post(self, grant: FileGrantClaims) -> dict[str, object]:
        """Return the grant's persisted EndUser ID, without using any request-body values."""
        try:
            owner = application_services().file_grants.ensure_owner(
                FileGrantOwnerRequest(
                    tenant_id=grant.tenant_id,
                    app_id=grant.app_id,
                    subject=grant.subject,
                    is_anonymous=grant.is_anonymous,
                )
            )
        except InvalidSubjectError as exc:
            raise FileGrantInvalidError() from exc
        except AppNotFoundError as exc:
            raise GrantedFileNotFoundError() from exc
        return FileGrantOwnerResponse(end_user_id=owner.end_user_id).model_dump(mode="json")


@files_ns.route("/appdeploy/produced")
class ProducedFileApi(Resource):
    """Store one file produced by a running workflow node."""

    @file_grant_required(FileGrantScope.PRODUCE)
    @files_ns.doc("grant_upload_produced_file")
    @files_ns.doc(
        responses={
            201: "Produced file stored",
            400: "No file uploaded or its extension is blocked",
            401: "Invalid grant",
            403: "Grant lacks the produce scope",
            413: "File too large",
        }
    )
    @files_ns.response(201, "Produced file stored", files_ns.models[ProducedFileResponse.__name__])
    def post(self, grant: FileGrantClaims):
        """Store a granted multipart file, detecting generic binary content.

        A valid produce grant and seekable multipart stream are required. Peek
        without consuming bytes; the existing service enforces ownership/size.
        An empty filename delegates name and extension generation to ToolFileManager.
        """
        upload = _single_upload(require_filename=False)
        mimetype = upload.mimetype
        if mimetype == "application/octet-stream":
            position = upload.stream.tell()
            mimetype = WebhookRequestParser._detect_binary_mimetype(upload.stream.read(1024))
            upload.stream.seek(position)
        try:
            tool_file, access = application_services().file_grants.store_produced(
                claims=grant,
                filename=upload.filename or None,
                stream=upload.stream,
                mimetype=mimetype,
            )
        except services.errors.file.FileTooLargeError as exc:
            raise FileTooLargeError(exc.description) from exc
        except services.errors.file.BlockedFileExtensionError as exc:
            raise BlockedFileExtensionError(exc.description) from exc
        except InvalidSubjectError as exc:
            raise FileGrantInvalidError() from exc
        except (AppNotFoundError, EndUserNotFoundError) as exc:
            raise GrantedFileNotFoundError() from exc

        return ProducedFileResponse(
            id=tool_file.id,
            name=tool_file.name,
            size=tool_file.size,
            mime_type=tool_file.mime_type,
            url=access.external_url,
            internal_url=access.internal_url,
        ).model_dump(mode="json"), 201


@files_ns.route("/appdeploy/resolve")
class GrantedFileResolveApi(Resource):
    """Re-check ownership and sign fresh URLs at the moment of use."""

    @file_grant_required(FileGrantScope.RESOLVE)
    @files_ns.doc("grant_resolve_files")
    @files_ns.expect(files_ns.models[FileResolvePayload.__name__])
    @files_ns.doc(
        responses={
            200: "Files resolved",
            400: "Malformed request",
            401: "Invalid grant",
            403: "Grant lacks the resolve scope",
            404: "Owner not found",
        }
    )
    @files_ns.response(200, "Files resolved", files_ns.models[FileResolveResponse.__name__])
    def post(self, grant: FileGrantClaims):
        try:
            payload = FileResolvePayload.model_validate(files_ns.payload or {})
        except ValidationError as exc:
            raise InvalidFileRequestError(str(exc)) from exc

        refs = [FileRef(id=ref.id, kind=ref.kind) for ref in payload.files]
        try:
            resolved = application_services().file_grants.resolve_file_access(
                claims=grant,
                refs=refs,
            )
        except InvalidSubjectError as exc:
            raise FileGrantInvalidError() from exc
        except EndUserNotFoundError as exc:
            raise GrantedFileNotFoundError() from exc
        except TooManyFileRefsError as exc:
            raise InvalidFileRequestError(str(exc)) from exc

        return FileResolveResponse(
            files=[ResolvedFileResponse.from_resolved(ref.id, file) for ref, file in zip(refs, resolved, strict=True)]
        ).model_dump(mode="json")


@files_ns.route("/appdeploy/<uuid:file_id>/preview")
class GrantedFilePreviewApi(Resource):
    """Authenticate ownership and stream one file's bytes in a single hop."""

    @file_grant_required(FileGrantScope.RESOLVE)
    @files_ns.doc("grant_file_preview")
    @files_ns.doc(params=query_params_from_model(FilePreviewQuery))
    @files_ns.doc(
        responses={
            200: "File stream returned",
            400: "Invalid query parameters",
            401: "Invalid grant",
            403: "Grant lacks the resolve scope",
            404: "File not found",
        }
    )
    def get(self, file_id: UUID, grant: FileGrantClaims):
        try:
            query = FilePreviewQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError as exc:
            raise InvalidFileRequestError(str(exc)) from exc

        try:
            content = application_services().file_grants.load_preview(
                claims=grant,
                file_id=str(file_id),
                kind=query.kind,
            )
        except InvalidSubjectError as exc:
            raise FileGrantInvalidError() from exc
        except EndUserNotFoundError as exc:
            raise GrantedFileNotFoundError() from exc
        if content is None:
            raise GrantedFileNotFoundError()

        return _preview_response(content)


@files_ns.route("/appdeploy/<uuid:file_id>/content")
class GrantedFileContentApi(Resource):
    """Stream one file only while it still belongs to the owner named by its content token."""

    @files_ns.doc("grant_file_content")
    @files_ns.doc(params=query_params_from_model(FileContentQuery))
    @files_ns.doc(
        responses={
            200: "File stream returned",
            401: "Invalid or expired content token",
            404: "File not found",
        }
    )
    def get(self, file_id: UUID):
        try:
            query = FileContentQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError as exc:
            raise FileGrantInvalidError() from exc

        try:
            content = application_services().file_grants.load_content(
                token=query.token,
                requested_file_id=str(file_id),
            )
        except InvalidFileGrantError as exc:
            raise FileGrantInvalidError() from exc
        if content is None:
            raise GrantedFileNotFoundError()

        return _content_response(content)


def _content_response(content: FileContent) -> Response:
    mime_type = _normalized_mime_type(content.mime_type)
    inline = mime_type in INLINE_MIME_TYPES

    response = Response(
        content.stream,
        mimetype=mime_type if inline else "application/octet-stream",
        direct_passthrough=True,
        headers={},
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not inline:
        encoded_filename = quote(content.name or "")
        response.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{encoded_filename}"
        response.headers["Content-Type"] = "application/octet-stream"
    # The sibling preview endpoints advertise `Accept-Ranges` for audio and video.
    # Every such type downloads here, so the hint could only ever ride on a
    # response no player will seek.
    if content.size > 0:
        response.headers["Content-Length"] = str(content.size)
    return response


def _preview_response(content: FileContent) -> Response:
    response = _content_response(content)
    response.headers["X-File-Name"] = quote(content.name or "", safe="")
    response.headers["X-File-Mime-Type"] = _normalized_mime_type(content.mime_type)
    response.headers["X-File-Extension"] = (content.extension or "").replace("\r", "").replace("\n", "")
    response.headers["X-File-Size"] = str(content.size)
    return response


def _normalized_mime_type(mime_type: str | None) -> str:
    return mime_type.split(";", 1)[0].strip().lower() if mime_type else ""


def _single_upload(*, require_filename: bool) -> FileStorage:
    """Require exactly one multipart file, optionally requiring its filename.

    Only produced files accept unnamed parts; ordinary uploads retain their
    filename validation. Missing or multiple files fail before storage.
    """
    if "file" not in request.files:
        raise NoFileUploadedError()
    if len(request.files) > 1 or len(request.files.getlist("file")) != 1:
        raise TooManyFilesError()

    upload = request.files["file"]
    if require_filename and not upload.filename:
        raise FilenameNotExistsError()
    return upload


def _store_upload(
    grant: FileGrantClaims,
    *,
    filename: str,
    stream: IO[bytes],
    mimetype: str,
) -> tuple[StoredUpload, str]:
    try:
        return application_services().file_grants.store_upload(
            claims=grant,
            filename=filename,
            stream=stream,
            mimetype=mimetype,
        )
    except InvalidSubjectError as exc:
        raise FileGrantInvalidError() from exc
    except (AppNotFoundError, EndUserNotFoundError) as exc:
        raise GrantedFileNotFoundError() from exc
    except services.errors.file.FileTooLargeError as exc:
        raise FileTooLargeError(exc.description) from exc
    except services.errors.file.BlockedFileExtensionError as exc:
        raise BlockedFileExtensionError(exc.description) from exc
    except services.errors.file.UnsupportedFileTypeError as caught_error:
        raise UnsupportedFileTypeError() from caught_error


def _store_gateway_upload(
    grant: GatewayUploadGrantClaims,
    *,
    user: str,
    filename: str,
    stream: IO[bytes],
    mimetype: str,
) -> tuple[StoredUpload, str]:
    try:
        return application_services().file_grants.store_gateway_upload(
            claims=grant,
            user=user,
            filename=filename,
            stream=stream,
            mimetype=mimetype,
        )
    except InvalidSubjectError as exc:
        raise InvalidParamError("user is invalid") from exc
    except (AppNotFoundError, EndUserNotFoundError) as exc:
        raise GrantedFileNotFoundError() from exc
    except services.errors.file.FileTooLargeError as exc:
        raise FileTooLargeError(exc.description) from exc
    except services.errors.file.BlockedFileExtensionError as exc:
        raise BlockedFileExtensionError(exc.description) from exc
    except services.errors.file.UnsupportedFileTypeError as caught_error:
        raise UnsupportedFileTypeError() from caught_error


def _granted_file_response(upload_file: StoredUpload, *, signed_url: str) -> dict[str, object]:
    """Answer an upload exactly as dify's own upload endpoints answer it.

    A client moving off ``POST /v1/files/upload`` must not have to read a second
    shape, so the same model reads the same ``upload_files`` row: every key dify
    leaves null for such a row is null here too. Only the value of ``source_url``
    is ours. Dify signs a ``file-preview`` URL there and this channel signs a
    content-token URL, which keeps that key's promise of a signed URL that
    retrieves the file while keeping the grant its only way in.
    """

    return dump_response(FileResponse, upload_file) | {"source_url": signed_url}


__all__ = [
    "GrantedFileContentApi",
    "GrantedFileOwnerApi",
    "GrantedFilePreviewApi",
    "GrantedFileResolveApi",
    "GrantedFileUploadApi",
    "GrantedRemoteFileUploadApi",
    "ProducedFileApi",
]
