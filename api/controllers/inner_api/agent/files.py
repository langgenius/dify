"""Agent-owned inner endpoints for CLI file URL allocation."""

from __future__ import annotations

from http import HTTPStatus
from typing import Literal

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from configs import dify_config
from controllers.common.schema import (
    register_response_schema_models,
    register_schema_models,
)
from controllers.console.wraps import setup_required
from controllers.files.agent_call_files import file_http_error
from controllers.inner_api import inner_api_ns
from controllers.inner_api.agent.errors import (
    AgentFileNotAccessibleHttpError,
    AgentFileTenantNotFoundHttpError,
    AgentFileUploadOwnerNotFoundHttpError,
    InvalidAgentRequestError,
)
from controllers.inner_api.wraps import agent_inner_api_only
from core.plugin.entities.request import (
    RequestDownloadFileMapping,
    RequestRequestUploadFile,
)
from core.tools.signature import bind_file_uri
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from services.agent_calls.files import CallFileError, FileAuthorityPayload
from services.errors.agent_inner import (
    AgentFileDownloadUnavailableError,
    AgentFileTenantNotFoundError,
    AgentFileUploadOwnerNotFoundError,
)


class AgentFileUploadRequestPayload(RequestRequestUploadFile):
    tenant_id: str
    user_id: str
    user_from: Literal["account", "end-user"] | None = None
    max_size: int = Field(ge=0, description="Maximum upload size in bytes")
    agent_call_authority: FileAuthorityPayload | None = None

    model_config = ConfigDict(extra="forbid")


class AgentFileDownloadRequestPayload(BaseModel):
    tenant_id: str
    user_id: str
    user_from: Literal["account", "end-user"]
    invoke_from: Literal[
        "service-api",
        "openapi",
        "web-app",
        "trigger",
        "explore",
        "debugger",
        "published",
        "validation",
    ]
    file: RequestDownloadFileMapping
    for_frontend: bool = True
    agent_call_authority: FileAuthorityPayload | None = None

    model_config = ConfigDict(extra="forbid")


class AgentFileUploadRequestResponse(ResponseModel):
    upload_uri: str


class AgentFileDownloadRequestResponse(ResponseModel):
    filename: str
    mime_type: str | None = None
    size: int
    download_uri: str
    allow_model_media: bool | None = Field(default=None, exclude_if=lambda value: value is None)


register_schema_models(inner_api_ns, AgentFileUploadRequestPayload, AgentFileDownloadRequestPayload)
register_response_schema_models(
    inner_api_ns,
    AgentFileUploadRequestResponse,
    AgentFileDownloadRequestResponse,
)


@inner_api_ns.route("/agent/files/upload-request")
class AgentFileUploadRequestApi(Resource):
    """Allocate an origin-free signed upload URI for the Agent CLI."""

    @setup_required
    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_file_upload_request")
    @inner_api_ns.expect(inner_api_ns.models[AgentFileUploadRequestPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK,
        "Upload URI allocated",
        inner_api_ns.models[AgentFileUploadRequestResponse.__name__],
    )
    def post(self) -> dict[str, object]:
        try:
            payload = AgentFileUploadRequestPayload.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise InvalidAgentRequestError(description=str(exc)) from exc

        if payload.agent_call_authority is not None:
            try:
                files = application_services().agent_call_files
                owner = files.open(payload.agent_call_authority.claims())
                upload_uri = files.upload_uri(owner, payload.filename, payload.mimetype, payload.max_size)
            except CallFileError as exc:
                raise file_http_error(exc) from exc
            return dump_response(AgentFileUploadRequestResponse, {"upload_uri": upload_uri})

        try:
            upload_uri = application_services().agent_file_requests.request_upload(
                filename=payload.filename,
                mimetype=payload.mimetype,
                tenant_id=payload.tenant_id,
                user_id=payload.user_id,
                conversation_id=payload.conversation_id,
                user_from=payload.user_from,
                max_size=payload.max_size,
            )
        except AgentFileTenantNotFoundError as exc:
            raise AgentFileTenantNotFoundHttpError(description=str(exc)) from exc
        except AgentFileUploadOwnerNotFoundError as exc:
            raise AgentFileUploadOwnerNotFoundHttpError(description=str(exc)) from exc

        return dump_response(AgentFileUploadRequestResponse, {"upload_uri": upload_uri})


@inner_api_ns.route("/agent/files/download-request")
class AgentFileDownloadRequestApi(Resource):
    """Allocate a transfer URI or frontend URL for one Agent CLI file."""

    @setup_required
    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_file_download_request")
    @inner_api_ns.expect(inner_api_ns.models[AgentFileDownloadRequestPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK,
        "Download URI allocated",
        inner_api_ns.models[AgentFileDownloadRequestResponse.__name__],
    )
    def post(self) -> dict[str, object]:
        try:
            payload = AgentFileDownloadRequestPayload.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise InvalidAgentRequestError(description=str(exc)) from exc

        if payload.agent_call_authority is not None:
            mapping = payload.file
            try:
                files = application_services().agent_call_files
                owner = files.open(payload.agent_call_authority.claims())
                if mapping.transfer_method in ("local_file", "tool_file"):
                    if not mapping.reference:
                        raise CallFileError("invalid_material_reference")
                    local_file = mapping.transfer_method == "local_file"
                    if files.uses_scoped_download(owner, mapping.reference, local_file=local_file):
                        file, download_uri = files.download_uri(owner, mapping.reference, local_file=local_file)
                        allow_model_media = files.can_use_model_media(owner, mapping.reference, local_file=local_file)
                        if payload.for_frontend:
                            download_uri = bind_file_uri(download_uri, dify_config.FILES_URL)
                        return dump_response(
                            AgentFileDownloadRequestResponse,
                            {
                                "filename": file.name,
                                "mime_type": file.mime_type,
                                "size": file.size,
                                "download_uri": download_uri,
                                "allow_model_media": allow_model_media,
                            },
                        )
                elif mapping.transfer_method == "datasource_file":
                    # datasource_file maps directly to UploadFile records; never fall through
                    # to the unscoped FileRequestService when an Agent Call authority is present.
                    if owner.child_call_id is not None:
                        raise CallFileError("permission_denied")
                    if not mapping.reference:
                        raise CallFileError("invalid_material_reference")
                    file, download_uri = files.download_uri(owner, mapping.reference, local_file=True)
                    if payload.for_frontend:
                        download_uri = bind_file_uri(download_uri, dify_config.FILES_URL)
                    return dump_response(
                        AgentFileDownloadRequestResponse,
                        {
                            "filename": file.name,
                            "mime_type": file.mime_type,
                            "size": file.size,
                            "download_uri": download_uri,
                            "allow_model_media": True,
                        },
                    )
                elif owner.child_call_id is not None:
                    raise CallFileError("permission_denied")
            except CallFileError as exc:
                raise file_http_error(exc) from exc

        try:
            result = application_services().agent_file_requests.request_download(
                tenant_id=payload.tenant_id,
                user_id=payload.user_id,
                user_from=payload.user_from,
                invoke_from=payload.invoke_from,
                file_mapping=payload.file.model_dump(mode="python", exclude_none=True),
            )
        except AgentFileTenantNotFoundError as exc:
            raise AgentFileTenantNotFoundHttpError(description=str(exc)) from exc
        except AgentFileDownloadUnavailableError as exc:
            raise AgentFileNotAccessibleHttpError(description=str(exc)) from exc

        download_uri = result.download_uri
        if payload.for_frontend:
            download_uri = bind_file_uri(download_uri, dify_config.FILES_URL)

        return dump_response(
            AgentFileDownloadRequestResponse,
            {
                "filename": result.filename,
                "mime_type": result.mime_type,
                "size": result.size,
                "download_uri": download_uri,
            },
            exclude={"allow_model_media"},
        )


__all__ = [
    "AgentFileDownloadRequestApi",
    "AgentFileDownloadRequestPayload",
    "AgentFileDownloadRequestResponse",
    "AgentFileUploadRequestApi",
    "AgentFileUploadRequestPayload",
    "AgentFileUploadRequestResponse",
]
