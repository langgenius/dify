from flask import request
from flask_restx import Resource
from flask_restx.api import HTTPStatus

import services
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models
from controllers.service_api import service_api_ns
from controllers.service_api.schema import multipart_file_params
from controllers.service_api.wraps import FetchUserArg, WhereisUserArg, validate_app_token
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from fields.file_fields import FileResponse
from libs.external_api import error_responses
from libs.helper import dump_response
from models import App, EndUser
from services.entities.upload_file import FileUploadActor
from services.file_upload_policy import read_upload_content, upload_content_limit_bytes

register_response_schema_models(service_api_ns, FileResponse)


@service_api_ns.route("/files/upload")
class FileApi(Resource):
    @error_responses(
        BlockedFileExtensionError,
        FilenameNotExistsError,
        FileTooLargeError,
        NoFileUploadedError,
        TooManyFilesError,
        UnsupportedFileTypeError,
    )
    @service_api_ns.doc(
        summary="Upload File",
        description=(
            "Upload a file for use when sending messages, enabling multimodal understanding of images, "
            "documents, audio, and video. Uploaded files are for use by the current end-user only."
        ),
        tags=["Files"],
        responses={
            201: "File uploaded successfully.",
            400: (
                "- `no_file_uploaded` : No file was provided in the request.\n"
                "- `too_many_files` : Only one file is allowed per request.\n"
                "- `filename_not_exists_error` : The uploaded file has no filename.\n"
                "- `file_extension_blocked` : The file extension is blocked for security reasons."
            ),
            413: "`file_too_large` : File size exceeded.",
            415: "`unsupported_file_type` : File type not allowed.",
        },
    )
    @service_api_ns.doc("upload_file")
    @service_api_ns.doc(description="Upload a file for use in conversations")
    @service_api_ns.doc(consumes=["multipart/form-data"], params=multipart_file_params(include_user=True))
    @service_api_ns.doc(
        responses={
            201: "File uploaded successfully",
            400: "Bad request - no file or invalid file",
            401: "Unauthorized - invalid API token",
            413: "File too large",
            415: "Unsupported file type",
        }
    )
    @validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.FORM))  # type: ignore
    @service_api_ns.response(HTTPStatus.CREATED, "File uploaded", service_api_ns.models[FileResponse.__name__])
    def post(self, app_model: App, end_user: EndUser) -> JsonResponseWithStatus:
        """Upload a file for use in conversations.

        Accepts a single file upload via multipart/form-data.
        """
        # check file
        if "file" not in request.files:
            raise NoFileUploadedError()

        if len(request.files) > 1:
            raise TooManyFilesError()

        file = request.files["file"]
        if not file.mimetype:
            raise UnsupportedFileTypeError()

        if not file.filename:
            raise FilenameNotExistsError()

        try:
            content = read_upload_content(
                stream=file.stream,
                max_bytes=upload_content_limit_bytes(filename=file.filename),
            )
            upload_file = application_services().files.upload_file(
                filename=file.filename,
                content=content,
                mimetype=file.mimetype,
                actor=FileUploadActor(id=end_user.id, creator_role=CreatorUserRole.END_USER),
                tenant_id=app_model.tenant_id,
            )
        except services.errors.file.FileTooLargeError as file_too_large_error:
            raise FileTooLargeError(file_too_large_error.description) from file_too_large_error
        except services.errors.file.UnsupportedFileTypeError as unsupported_file_type_error:
            raise UnsupportedFileTypeError() from unsupported_file_type_error
        except services.errors.file.BlockedFileExtensionError as blocked_file_extension_error:
            raise BlockedFileExtensionError() from blocked_file_extension_error

        return dump_response(FileResponse, upload_file), 201
