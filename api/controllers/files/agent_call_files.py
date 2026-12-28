"""Transfer files with short-lived tickets issued to an authorized Call runtime."""

from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from werkzeug.exceptions import BadRequest, Forbidden, Gone, NotFound, RequestEntityTooLarge, UnsupportedMediaType

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.files import files_ns
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from services.agent_calls.files import CallFileError


class AgentCallFileTicketQuery(BaseModel):
    """A transfer ticket stays opaque until the file service verifies its authority."""

    model_config = ConfigDict(hide_input_in_errors=True)
    ticket: str = Field(min_length=1, repr=False)


class AgentCallUploadResponse(ResponseModel):
    id: str
    reference: str
    name: str
    mime_type: str
    size: int
    source_url: str | None


register_schema_models(files_ns, AgentCallFileTicketQuery)
register_response_schema_models(files_ns, AgentCallUploadResponse)


def file_http_error(error: CallFileError) -> Exception:
    """Map a safe file outcome to a different status for expiry, deletion and denial."""
    match str(error):
        case "link_expired":
            return Gone("link_expired")
        case "file_deleted":
            return NotFound("file_deleted")
        case "material_size_exceeded":
            return RequestEntityTooLarge("material_size_exceeded")
        case "material_type_not_supported":
            return UnsupportedMediaType("material_type_not_supported")
        case "invalid_filename" | "invalid_material_reference":
            return BadRequest(str(error))
        case _:
            return Forbidden("permission_denied")


@files_ns.route("/agent-call/upload")
class AgentCallUploadApi(Resource):
    """Consume the original producer's bounded upload ticket."""

    @files_ns.doc(params=query_params_from_model(AgentCallFileTicketQuery))
    @files_ns.response(201, "Stored Agent Call file", files_ns.models[AgentCallUploadResponse.__name__])
    def post(self) -> tuple[dict[str, object], int]:
        """Require a nonempty upload ticket and emit only the admitted stored file fields."""
        try:
            query = AgentCallFileTicketQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError:
            raise BadRequest() from None
        file = request.files.get("file")
        if file is None or not file.filename or not file.mimetype:
            raise BadRequest()
        try:
            reference = application_services().agent_call_files.upload(
                query.ticket, file.stream, name=file.filename, mime_type=file.mimetype
            )
        except CallFileError as exc:
            raise file_http_error(exc) from exc
        return dump_response(AgentCallUploadResponse, reference), 201


@files_ns.route("/agent-call/download")
class AgentCallDownloadApi(Resource):
    """Reauthorize a scoped file link before streaming its content."""

    @files_ns.doc(params=query_params_from_model(AgentCallFileTicketQuery))
    def get(self) -> Response:
        """Require a valid ticket before streaming bytes; missing tickets stay forbidden."""
        try:
            query = AgentCallFileTicketQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError:
            raise Forbidden("permission_denied") from None
        try:
            file, stream = application_services().agent_call_files.download(query.ticket)
        except CallFileError as exc:
            raise file_http_error(exc) from exc
        response = Response(stream, mimetype="application/octet-stream")
        response.headers.set("Content-Disposition", "attachment", filename=file.name)
        response.headers["Content-Length"] = str(file.size)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
