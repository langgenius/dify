"""HITL human input form file uploads.

This controller exposes a single public upload endpoint for both local files and
remote URLs. The caller always submits a multipart form: when a non-empty
``url`` field is present, the request follows the remote fetch flow; otherwise it
falls back to the local file upload flow.
"""

from typing import Any

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import Forbidden

import services
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    NotFoundError,
    RemoteFileAccessDeniedError,
    RemoteFileInvalidResponseError,
    RemoteFileInvalidUrlError,
    RemoteFileNotFoundError,
    RemoteFileUnavailableError,
    RemoteFileUrlBlockedError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models, register_schema_models
from controllers.web import web_ns
from controllers.web.human_input_form import resolve_form_app_site
from extensions.ext_application_services import application_services
from fields.file_fields import FileResponse, FileWithSignedUrl
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from services.human_input_file_upload_service import (
    HITL_UPLOAD_TOKEN_PREFIX,
    HumanInputFileUploadService,
    HumanInputUploadContext,
    InvalidUploadTokenError,
)
from services.human_input_service import FormExpiredError, FormSubmittedError
from services.remote_file_service import (
    RemoteFileAccessDeniedError as RemoteFileAccessDeniedServiceError,
)
from services.remote_file_service import (
    RemoteFileInvalidResponseError as RemoteFileInvalidResponseServiceError,
)
from services.remote_file_service import RemoteFileInvalidUrlError as RemoteFileInvalidUrlServiceError
from services.remote_file_service import RemoteFileNotFoundError as RemoteFileNotFoundServiceError
from services.remote_file_service import RemoteFileUnavailableError as RemoteFileUnavailableServiceError
from services.remote_file_service import RemoteFileUrlBlockedError as RemoteFileUrlBlockedServiceError


class InvalidUploadTokenBadRequestError(BaseHTTPException):
    error_code = "malformed_upload_token"
    description = "The upload token is malformed."
    code = 400


class InvalidUploadTokenUnauthorizedError(BaseHTTPException):
    error_code = "upload_token_required"
    description = "Upload token is required."
    code = 401


class InvalidUploadTokenForbiddenError(BaseHTTPException):
    error_code = "invalid_upload_token"
    description = "Upload token is invalid or expired."
    code = 403


class HumanInputFileUploadFormPayload(BaseModel):
    """Parsed multipart form fields for HITL uploads."""

    model_config = ConfigDict(extra="ignore")

    url: HttpUrl | None = Field(default=None, description="Remote file URL")


register_schema_models(web_ns, HumanInputFileUploadFormPayload)
register_response_schema_models(web_ns, FileResponse, FileWithSignedUrl)


def _extract_hitl_upload_token() -> str:
    """Read HITL upload token from Authorization without invoking other bearer auth chains."""

    authorization = request.headers.get("Authorization")
    if authorization is None:
        raise InvalidUploadTokenUnauthorizedError()

    # Keep capability identity parsing identical to the Gateway's HTTP OWS
    # boundary; Unicode/control separators must not bypass IP enforcement.
    parts = [part for part in authorization.replace("\t", " ").split(" ") if part]
    if len(parts) != 2:
        raise InvalidUploadTokenUnauthorizedError()

    scheme, token = parts
    if scheme.lower() != "bearer":
        raise InvalidUploadTokenBadRequestError()
    if not token:
        raise InvalidUploadTokenUnauthorizedError()
    if not token.startswith(HITL_UPLOAD_TOKEN_PREFIX):
        raise InvalidUploadTokenBadRequestError()
    return token


def _validate_context(service: HumanInputFileUploadService, token: str) -> HumanInputUploadContext:
    try:
        context = service.validate_upload_token(token)
    except InvalidUploadTokenError as exc:
        raise InvalidUploadTokenForbiddenError() from exc

    # The form page applies the same check. When the app is gone, has no site,
    # or its workspace is archived, the upload token stops working too.
    try:
        resolve_form_app_site(app_id=context.app_id, tenant_id=context.tenant_id)
    except (NotFoundError, Forbidden) as exc:
        raise InvalidUploadTokenForbiddenError() from exc
    return context


def _parse_local_upload_file() -> FileStorage:
    if "file" not in request.files:
        raise NoFileUploadedError()
    if len(request.files) > 1:
        raise TooManyFilesError()

    file = request.files["file"]
    if not file.filename:
        raise FilenameNotExistsError()

    return file


def _parse_upload_form() -> HumanInputFileUploadFormPayload:
    fields: dict[str, object] = dict(request.form.to_dict(flat=True))
    # Remote-URL uploads carry no file, so contract clients send their fields as JSON.
    if not fields and request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            fields = payload
    return HumanInputFileUploadFormPayload.model_validate(fields)


def _upload_local_file(
    *,
    service: HumanInputFileUploadService,
    context: HumanInputUploadContext,
) -> dict[str, Any]:
    file = _parse_local_upload_file()

    try:
        upload_file = service.upload_local_file(
            context=context,
            filename=file.filename or "",
            content=file.read(),
            mimetype=file.mimetype,
        )
    except services.errors.file.FileTooLargeError as file_too_large_error:
        raise FileTooLargeError(file_too_large_error.description or "File size exceeded.") from file_too_large_error
    except services.errors.file.UnsupportedFileTypeError as error:
        raise UnsupportedFileTypeError() from error
    except services.errors.file.BlockedFileExtensionError as exc:
        raise BlockedFileExtensionError() from exc

    return dump_response(FileResponse, upload_file)


def _upload_remote_file(
    *,
    service: HumanInputFileUploadService,
    context: HumanInputUploadContext,
    url: str,
) -> dict[str, Any]:
    try:
        upload_file = service.upload_remote_file(context=context, url=url)
    except RemoteFileInvalidUrlServiceError as error:
        raise RemoteFileInvalidUrlError() from error
    except RemoteFileUrlBlockedServiceError as error:
        raise RemoteFileUrlBlockedError() from error
    except RemoteFileNotFoundServiceError as error:
        raise RemoteFileNotFoundError() from error
    except RemoteFileAccessDeniedServiceError as error:
        raise RemoteFileAccessDeniedError() from error
    except RemoteFileUnavailableServiceError as error:
        raise RemoteFileUnavailableError() from error
    except RemoteFileInvalidResponseServiceError as error:
        raise RemoteFileInvalidResponseError() from error
    except services.errors.file.FileTooLargeError as file_too_large_error:
        raise FileTooLargeError(file_too_large_error.description or "File size exceeded.") from file_too_large_error
    except services.errors.file.UnsupportedFileTypeError as error:
        raise UnsupportedFileTypeError() from error
    except services.errors.file.BlockedFileExtensionError as exc:
        raise BlockedFileExtensionError() from exc

    return dump_response(FileWithSignedUrl, upload_file)


@web_ns.route("/human-input-forms/files")
@web_ns.response(201, "File uploaded successfully", web_ns.models[FileResponse.__name__])
class HumanInputFileUploadApi(Resource):
    @error_responses(
        BlockedFileExtensionError,
        FilenameNotExistsError,
        FileTooLargeError,
        FormExpiredError,
        FormSubmittedError,
        InvalidUploadTokenBadRequestError,
        InvalidUploadTokenForbiddenError,
        InvalidUploadTokenUnauthorizedError,
        NoFileUploadedError,
        RemoteFileAccessDeniedError,
        RemoteFileInvalidResponseError,
        RemoteFileInvalidUrlError,
        RemoteFileNotFoundError,
        RemoteFileUnavailableError,
        RemoteFileUrlBlockedError,
        TooManyFilesError,
        UnsupportedFileTypeError,
    )
    @web_ns.doc(
        consumes=["multipart/form-data"],
        params={
            "file": {"description": "Local file to upload", "in": "formData", "type": "file", "required": False},
            "url": {
                "description": "Remote file URL to fetch; may also be sent as a JSON body",
                "in": "formData",
                "type": "string",
                "required": False,
            },
        },
    )
    def post(self) -> JsonResponseWithStatus:
        """Upload one local file or remote URL file for a HITL human input form."""

        token = _extract_hitl_upload_token()
        upload_service = application_services().human_input_file_uploads
        context = _validate_context(upload_service, token)
        form = _parse_upload_form()

        # The browser always submits multipart/form-data. A non-empty `url`
        # switches the endpoint into the remote-fetch flow; otherwise the
        # request must carry a local `file`.
        try:
            if form.url is not None:
                response = _upload_remote_file(
                    service=upload_service,
                    context=context,
                    url=str(form.url),
                )
            else:
                response = _upload_local_file(service=upload_service, context=context)
        except InvalidUploadTokenError as exc:
            # The form/token owner is rechecked after the potentially slow file
            # write. A deletion in that window is still an invalid capability,
            # not an internal upload failure.
            raise InvalidUploadTokenForbiddenError() from exc

        # response-contract:ignore pre-dumped response. See above
        return response, 201
