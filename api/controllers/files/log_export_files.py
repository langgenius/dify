"""Cookie-free, HMAC-signed streaming delivery for self-hosted log export CSVs."""

from itertools import chain
from uuid import UUID

from flask import Response
from flask_restx import Resource
from pydantic import BaseModel, Field
from werkzeug.exceptions import Forbidden, NotFound

from controllers.common.schema import query_params_from_model, register_schema_models
from controllers.console.wraps import model_validate
from controllers.files import files_ns
from extensions.ext_application_services import application_services
from services.retention.log_export_storage import verify_log_export_file_signature
from services.retention.log_export_task import (
    LogExportFileNotFoundError,
    LogExportKind,
    LogExportTaskNotFoundError,
    LogExportTaskNotReadyError,
)


class LogExportFileDownloadQuery(BaseModel):
    workspace_id: UUID = Field(..., description="Workspace ID of the export")
    app_id: UUID = Field(..., description="Target application or agent ID")
    expires: str = Field(..., min_length=1, description="Unix expiry timestamp in seconds")
    nonce: str = Field(..., min_length=1, description="Random signing nonce")
    sign: str = Field(..., min_length=1, description="HMAC-SHA256 signature")


register_schema_models(files_ns, LogExportFileDownloadQuery)


@files_ns.route("/log-exports/<string:export_kind>/<uuid:task_id>")
class LogExportFileDownloadApi(Resource):
    @files_ns.doc("download_signed_log_export_file")
    @files_ns.doc(description="Stream a completed self-hosted log export CSV using a signed URL")
    @files_ns.doc(
        params={
            "export_kind": "Log export kind (conversation, workflow, or agent)",
            "task_id": "Export task ID",
            **query_params_from_model(LogExportFileDownloadQuery),
        }
    )
    @files_ns.doc(
        responses={
            200: "CSV attachment stream",
            403: "Invalid or expired download signature",
            404: "Export task or file not found",
            422: "Missing or invalid query parameters",
        }
    )
    @model_validate(LogExportFileDownloadQuery)
    def get(self, args: LogExportFileDownloadQuery, export_kind: str, task_id: UUID) -> Response:
        """Verify the HMAC signature, re-check live task state, and stream the CSV attachment."""
        try:
            kind = LogExportKind(export_kind)
        except ValueError as exc:
            raise NotFound("Log export file not found.") from exc

        workspace_id = str(args.workspace_id)
        app_id = str(args.app_id)
        task_id_str = str(task_id)

        if not verify_log_export_file_signature(
            workspace_id=workspace_id,
            export_kind=kind,
            app_id=app_id,
            task_id=task_id_str,
            expires=args.expires,
            nonce=args.nonce,
            sign=args.sign,
        ):
            raise Forbidden("Invalid request.")

        services = application_services()
        match kind:
            case LogExportKind.CONVERSATION:
                export_service = services.conversation_log_exports
            case LogExportKind.WORKFLOW:
                export_service = services.workflow_log_exports
            case LogExportKind.AGENT:
                export_service = services.agent_log_exports

        try:
            first_chunk, stream = export_service.open_signed_csv(
                tenant_id=workspace_id,
                app_id=app_id,
                task_id=task_id_str,
            )
        except (LogExportTaskNotFoundError, LogExportTaskNotReadyError, LogExportFileNotFoundError) as exc:
            raise NotFound("Log export file not found.") from exc

        filename = f"{kind.value}-logs-{task_id_str}.csv"
        response = Response(chain((first_chunk,), stream), mimetype="text/csv")
        response.headers.set("Content-Disposition", "attachment", filename=filename)
        response.cache_control.no_store = True
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.call_on_close(stream.close)
        return response
