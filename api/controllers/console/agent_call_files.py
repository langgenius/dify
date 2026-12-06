"""Download one Agent Call file through the owning application's Console logs."""

from collections.abc import Iterator
from urllib.parse import quote
from uuid import UUID

from flask import Response
from flask_restx import Resource
from werkzeug.exceptions import Forbidden, HTTPException, NotFound

from controllers.common.rbac import AgentId, PlainApp, RBACCheck, RBACPermission
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent_calls.contracts import CallNotFoundError
from services.agent_calls.files import CallFile, CallFileError
from services.app.console_service import ConsoleAppNotFoundError


def _file_response(file: CallFile, stream: Iterator[bytes]) -> Response:
    response = Response(stream, mimetype="application/octet-stream")
    response.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(file.name, safe='')}"
    response.headers["Content-Length"] = str(file.size)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _file_error(error: CallFileError) -> HTTPException:
    if str(error) == "file_deleted":
        return NotFound("file_deleted")
    return Forbidden("permission_denied")


@console_ns.route(
    "/agent/<uuid:agent_id>/logs/<uuid:conversation_id>/messages/<uuid:message_id>"
    "/agent-calls/<uuid:call_id>/files/<uuid:file_id>"
)
class AgentLogCallFileApi(Resource):
    @console_ns.doc("download_agent_log_call_file")
    @console_ns.response(200, "Delivered Agent Call file")
    @console_ns.response(403, "Insufficient permission or file outside the requested log")
    @console_ns.response(404, "Delivered file deleted")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),))
    def get(
        self,
        context: RequestContext,
        agent_id: UUID,
        conversation_id: UUID,
        message_id: UUID,
        call_id: UUID,
        file_id: UUID,
    ) -> Response:
        services = application_services()
        try:
            app_id = services.agent_tracing_configs.resolve_app_id(context, str(agent_id))
            file, stream = services.agent_call_files.download_agent_log_file(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                app_id=app_id,
                agent_id=str(agent_id),
                conversation_id=str(conversation_id),
                message_id=str(message_id),
                call_id=str(call_id),
                file_id=str(file_id),
            )
        except AgentAppNotFoundError as exc:
            raise Forbidden("permission_denied") from exc
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)


@console_ns.route(
    "/apps/<uuid:app_id>/workflow-app-logs/<uuid:workflow_run_id>/agent-calls/<uuid:call_id>/files/<uuid:file_id>"
)
class WorkflowLogCallFileApi(Resource):
    @console_ns.doc("download_workflow_log_call_file")
    @console_ns.response(200, "Delivered Agent Call file")
    @console_ns.response(403, "Insufficient permission or file outside the requested log")
    @console_ns.response(404, "Delivered file deleted")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),))
    def get(
        self, context: RequestContext, app_id: UUID, workflow_run_id: UUID, call_id: UUID, file_id: UUID
    ) -> Response:
        services = application_services()
        try:
            scope = services.workflow_app_logs.get_log_scope(context, str(app_id))
            file, stream = services.agent_call_files.download_workflow_log_file(
                tenant_id=scope.tenant_id,
                account_id=context.account_id,
                app_id=scope.app_id,
                workflow_run_id=str(workflow_run_id),
                call_id=str(call_id),
                file_id=str(file_id),
            )
        except ConsoleAppNotFoundError as exc:
            raise Forbidden("permission_denied") from exc
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)


@console_ns.route(
    "/agent/<uuid:agent_id>/logs/agent-calls/<uuid:source_call_id>/children/<uuid:call_id>/files/<uuid:file_id>"
)
class NativeTargetCallFileApi(Resource):
    @console_ns.doc("download_native_target_call_log_file")
    @console_ns.response(200, "Delivered file from an admitted target's direct Call")
    @console_ns.response(403, "Insufficient log or independent file permission")
    @console_ns.response(404, "Target execution unavailable or delivered file deleted")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),))
    def get(
        self, context: RequestContext, agent_id: UUID, source_call_id: UUID, call_id: UUID, file_id: UUID
    ) -> Response:
        services = application_services()
        try:
            target = services.agent_call_log_sources.native_target(
                tenant_id=context.active_workspace_id, agent_id=str(agent_id), call_id=str(source_call_id)
            )
            if target.scope is None:
                raise NotFound()
            file, stream = services.agent_call_files.download_native_log_file(
                target.scope, account_id=context.account_id, call_id=str(call_id), file_id=str(file_id)
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)
