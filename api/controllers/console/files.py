from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from flask import request
from flask_restx import Resource
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import Forbidden

import services
from configs import dify_config
from constants import DOCUMENT_EXTENSIONS
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    NotFoundError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.fields import AllowedExtensionsResponse, TextContentResponse
from controllers.common.schema import JsonResponseWithStatus, register_response_schema_models
from controllers.console import console_ns
from controllers.console.file_upload_source import FileUploadSource
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import (
    account_initialization_required,
    cloud_edition_billing_resource_check,
    setup_required,
    with_current_user,
)
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from fields.file_fields import FileResponse, UploadConfig
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import current_account_with_tenant, login_required
from machinery.context import RequestContext
from models import Account
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.errors.file import FileNotExistsError as FileNotExistsServiceError
from services.feature_service import FeatureService

register_response_schema_models(
    console_ns,
    UploadConfig,
    FileResponse,
    AllowedExtensionsResponse,
    TextContentResponse,
)

PREVIEW_WORDS_LIMIT = 3000

FILE_UPLOAD_PARAMS = {
    "file": {
        "description": "File to upload",
        "in": "formData",
        "type": "file",
        "required": True,
    },
    "source": {
        "description": "Optional upload source",
        "in": "formData",
        "type": "string",
        "enum": [source.value for source in FileUploadSource],
        "required": False,
    },
}

# Multipart framing around the file itself: boundary lines, part headers and the
# other form fields. Sized generously so a file at the configured limit is never
# refused for its envelope.
_MULTIPART_ENVELOPE_BYTES = 1024 * 1024


def _max_upload_bytes() -> int:
    """Largest body any console upload may carry.

    ``FileService.upload_file`` picks the real limit per extension, and the
    dataset source additionally widens it to
    ``KNOWLEDGE_UPLOAD_FILE_SIZE_LIMIT_FOR_PAID_PLAN`` on paid cloud plans. Both
    depend on the filename and the tenant, which are only known after the body
    arrives, so take the widest configured limit as the envelope ceiling: too
    coarse to reject a file the later check would accept, precise enough to
    bound the read.
    """
    limits_mib = (
        dify_config.UPLOAD_FILE_SIZE_LIMIT,
        dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT,
        dify_config.UPLOAD_VIDEO_FILE_SIZE_LIMIT,
        dify_config.UPLOAD_AUDIO_FILE_SIZE_LIMIT,
        dify_config.KNOWLEDGE_UPLOAD_FILE_SIZE_LIMIT_FOR_PAID_PLAN,
    )
    return max(limits_mib) * 1024 * 1024


def _cap_upload_body() -> None:
    """Cap the request body before the handler reads the uploaded file.

    ``file.stream.read()`` materializes the whole part below, and Flask defaults
    ``max_content_length`` to None, so the configured size limits are only
    consulted after the process has already buffered the upload: an oversized
    request is answered with 413 once every byte has been accepted. Werkzeug
    captures this value when ``request.files`` is first accessed, so it has to
    be set before that.
    """
    request.max_content_length = _max_upload_bytes() + _MULTIPART_ENVELOPE_BYTES


def _parse_file_upload() -> tuple[FileStorage, str, FileUploadSource | None]:
    """Validate multipart shape before checking source-specific permissions."""
    _cap_upload_body()
    if "file" not in request.files:
        raise NoFileUploadedError()

    if len(request.files) > 1:
        raise TooManyFilesError()
    file = request.files["file"]

    if not file.filename:
        raise FilenameNotExistsError()

    return file, file.filename, FileUploadSource.from_request()


@contextmanager
def _file_upload_errors() -> Generator[None]:
    try:
        yield
    except services.errors.file.FileTooLargeError as file_too_large_error:
        raise FileTooLargeError(file_too_large_error.description or "File size exceeded.") from file_too_large_error
    except services.errors.file.UnsupportedFileTypeError as unsupported_file_type_error:
        raise UnsupportedFileTypeError() from unsupported_file_type_error
    except services.errors.file.BlockedFileExtensionError as blocked_extension_error:
        raise BlockedFileExtensionError(blocked_extension_error.description) from blocked_extension_error


def _persist_file_upload(
    *, file: FileStorage, filename: str, source: FileUploadSource | None, actor: FileUploadActor, tenant_id: str
) -> UploadFileRecord:
    """Apply the resource workspace's upload limits after admitting the caller."""
    knowledge_limit = FeatureService.get_knowledge_file_size_limit(tenant_id) if source is not None else None

    with _file_upload_errors():
        if source is FileUploadSource.KNOWLEDGE_PIPELINE and knowledge_limit is not None:
            # Media-specific limits also apply in FileService, so cap the read at the knowledge limit.
            max_bytes = knowledge_limit * 1024 * 1024
            content = file.stream.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise services.errors.file.FileTooLargeError()
        else:
            content = file.stream.read()

        return application_services().files.upload_file(
            filename=filename,
            content=content,
            mimetype=file.mimetype,
            actor=actor,
            tenant_id=tenant_id,
            allowed_extensions=frozenset(DOCUMENT_EXTENSIONS) if source is FileUploadSource.DATASETS else None,
            default_file_size_limit=knowledge_limit,
        )


def upload_file_from_request(*, current_user: Account, resource_tenant_id: str | None = None) -> UploadFileRecord:
    """Validate the multipart request and persist the file under the requested resource tenant."""
    file, filename, source = _parse_file_upload()
    if source is not None and not current_user.is_dataset_editor:
        raise Forbidden()

    tenant_id = resource_tenant_id or current_user.current_tenant_id
    if tenant_id is None:
        raise Forbidden()

    return _persist_file_upload(
        file=file,
        filename=filename,
        source=source,
        actor=FileUploadActor(id=current_user.id, creator_role=CreatorUserRole.ACCOUNT),
        tenant_id=tenant_id,
    )


def upload_file_from_request_context(*, request_context: RequestContext, resource_tenant_id: str) -> UploadFileRecord:
    """Admit a Console upload and pass only its creator and resource owner to storage."""
    file, filename, source = _parse_file_upload()
    if source is not None and not current_account_with_tenant().account.is_dataset_editor:
        raise Forbidden()

    return _persist_file_upload(
        file=file,
        filename=filename,
        source=source,
        actor=FileUploadActor(id=request_context.account_id, creator_role=CreatorUserRole.ACCOUNT),
        tenant_id=resource_tenant_id,
    )


@console_ns.route("/files/upload")
class FileApi(Resource):
    @console_ns.response(200, "Success", console_ns.models[UploadConfig.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext) -> JsonResponseWithStatus:
        config = UploadConfig(
            file_size_limit=dify_config.UPLOAD_FILE_SIZE_LIMIT,
            knowledge_file_size_limit=FeatureService.get_knowledge_file_size_limit(request_context.active_workspace_id),
            batch_count_limit=dify_config.UPLOAD_FILE_BATCH_LIMIT,
            file_upload_limit=dify_config.BATCH_UPLOAD_LIMIT,
            image_file_size_limit=dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT,
            video_file_size_limit=dify_config.UPLOAD_VIDEO_FILE_SIZE_LIMIT,
            audio_file_size_limit=dify_config.UPLOAD_AUDIO_FILE_SIZE_LIMIT,
            skill_file_size_limit=dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT,
            workflow_file_upload_limit=dify_config.WORKFLOW_FILE_UPLOAD_LIMIT,
            image_file_batch_limit=dify_config.IMAGE_FILE_BATCH_LIMIT,
            single_chunk_attachment_limit=dify_config.SINGLE_CHUNK_ATTACHMENT_LIMIT,
            attachment_image_file_size_limit=dify_config.ATTACHMENT_IMAGE_FILE_SIZE_LIMIT,
        )
        return dump_response(UploadConfig, config), 200

    @error_responses(
        BlockedFileExtensionError,
        FilenameNotExistsError,
        FileTooLargeError,
        NoFileUploadedError,
        TooManyFilesError,
        UnsupportedFileTypeError,
    )
    @setup_required
    @login_required
    @account_initialization_required
    @cloud_edition_billing_resource_check("documents")
    @console_ns.doc(consumes=["multipart/form-data"], params=FILE_UPLOAD_PARAMS)
    @console_ns.response(201, "File uploaded successfully", console_ns.models[FileResponse.__name__])
    @with_current_user
    def post(self, current_user: Account) -> JsonResponseWithStatus:
        upload_file = upload_file_from_request(current_user=current_user)

        return dump_response(FileResponse, upload_file), 201


@console_ns.route("/files/<uuid:file_id>/preview")
class FilePreviewApi(Resource):
    @console_ns.response(200, "Success", console_ns.models[TextContentResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext, file_id: UUID) -> dict[str, object]:
        current_tenant_id = request_context.active_workspace_id
        file_id_str = str(file_id)
        try:
            text = application_services().files.get_file_preview(file_id=file_id_str, tenant_id=current_tenant_id)
        except FileNotExistsServiceError as error:
            raise NotFoundError(description=error.description or "File not found") from error
        return dump_response(TextContentResponse, {"content": text})


@console_ns.route("/files/support-type")
class FileSupportTypeApi(Resource):
    @console_ns.response(200, "Success", console_ns.models[AllowedExtensionsResponse.__name__])
    @console_account_admission()
    def get(self, _request_context: RequestContext) -> dict[str, object]:
        return dump_response(
            AllowedExtensionsResponse,
            {"allowed_extensions": list(DOCUMENT_EXTENSIONS)},
        )
