"""Transfer files with short-lived tickets issued to an authorized Call runtime."""

from dataclasses import asdict

from flask import Response, request
from flask_restx import Resource
from werkzeug.exceptions import BadRequest, Forbidden, Gone, NotFound, RequestEntityTooLarge, UnsupportedMediaType

from controllers.files import files_ns
from extensions.ext_application_services import application_services
from services.agent_calls.files import CallFileError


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

    def post(self) -> tuple[dict[str, object], int]:
        ticket = request.args.get("ticket")
        file = request.files.get("file")
        if not ticket or file is None or not file.filename or not file.mimetype:
            raise BadRequest()
        try:
            reference = application_services().agent_call_files.upload(
                ticket, file.stream, name=file.filename, mime_type=file.mimetype
            )
        except CallFileError as exc:
            raise file_http_error(exc) from exc
        return dict(asdict(reference)), 201


@files_ns.route("/agent-call/download")
class AgentCallDownloadApi(Resource):
    """Reauthorize a scoped file link before streaming its content."""

    def get(self) -> Response:
        ticket = request.args.get("ticket")
        if not ticket:
            raise Forbidden("permission_denied")
        try:
            file, stream = application_services().agent_call_files.download(ticket)
        except CallFileError as exc:
            raise file_http_error(exc) from exc
        response = Response(stream, mimetype="application/octet-stream")
        response.headers.set("Content-Disposition", "attachment", filename=file.name)
        response.headers["Content-Length"] = str(file.size)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
