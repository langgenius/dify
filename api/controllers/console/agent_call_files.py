"""Download one Agent Call file through the owning application's Console logs."""

from collections.abc import Generator, Iterator
from itertools import chain
from urllib.parse import quote
from uuid import UUID

from flask import Response
from flask_restx import Resource
from werkzeug.exceptions import Forbidden, HTTPException, NotFound

from controllers.common.fields import BinaryFileResponse
from controllers.common.rbac import AgentId, PlainApp, RBACCheck, RBACPermission
from controllers.common.schema import register_response_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import LOG_READER_ROLES, console_account_admission
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent_calls.contracts import CallNotFoundError
from services.agent_calls.files import CallFile, CallFileError
from services.app.console_service import ConsoleAppNotFoundError

AGENT_LOG_CALL_FILE_ENDPOINT = "agent_log_call_file_api"
WORKFLOW_LOG_CALL_FILE_ENDPOINT = "workflow_log_call_file_api"
WORKFLOW_LAST_RUN_CALL_FILE_ENDPOINT = "workflow_last_run_call_file_api"
NATIVE_LOG_CALL_FILE_ENDPOINT = "native_target_call_file_api"

register_response_schema_models(console_ns, BinaryFileResponse)


def _file_response(file: CallFile, stream: Iterator[bytes]) -> Response:
    """Start lazy storage reads before committing the HTTP status and stream the remaining bytes unchanged."""
    try:
        first = next(stream, None)
    except FileNotFoundError as exc:
        raise NotFound("file_deleted") from exc
    except PermissionError as exc:
        raise Forbidden("permission_denied") from exc
    response = Response(chain((first,), stream) if first is not None else stream, mimetype="application/octet-stream")
    if isinstance(stream, Generator):
        response.call_on_close(stream.close)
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
    "/agent-calls/<uuid:call_id>/files/<uuid:file_id>",
    endpoint=AGENT_LOG_CALL_FILE_ENDPOINT,
)
class AgentLogCallFileApi(Resource):
    @console_ns.doc("download_agent_log_call_file")
    @console_ns.produces(["application/octet-stream"])
    @console_ns.response(200, "Delivered Agent Call file", console_ns.models[BinaryFileResponse.__name__])
    @console_ns.response(403, "Insufficient permission or file outside the requested log")
    @console_ns.response(404, "Delivered file deleted")
    @console_account_admission(
        allowed_roles=LOG_READER_ROLES, rbac_checks=(RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),)
    )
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
    "/apps/<uuid:app_id>/workflow-app-logs/<uuid:workflow_run_id>/agent-calls/<uuid:call_id>/files/<uuid:file_id>",
    endpoint=WORKFLOW_LOG_CALL_FILE_ENDPOINT,
)
class WorkflowLogCallFileApi(Resource):
    @console_ns.doc("download_workflow_log_call_file")
    @console_ns.doc(description="Download a delivered Call file from a Workflow log or a published Chatflow turn")
    @console_ns.produces(["application/octet-stream"])
    @console_ns.response(200, "Delivered Agent Call file", console_ns.models[BinaryFileResponse.__name__])
    @console_ns.response(403, "Insufficient permission or file outside the requested log")
    @console_ns.response(404, "Delivered file deleted")
    @console_account_admission(
        allowed_roles=LOG_READER_ROLES, rbac_checks=(RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),)
    )
    def get(
        self, context: RequestContext, app_id: UUID, workflow_run_id: UUID, call_id: UUID, file_id: UUID
    ) -> Response:
        try:
            file, stream = application_services().agent_call_files.download_workflow_log_file(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                app_id=str(app_id),
                workflow_run_id=str(workflow_run_id),
                call_id=str(call_id),
                file_id=str(file_id),
            )
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)


@console_ns.route(
    "/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/last-run/<uuid:node_execution_id>"
    "/agent-calls/<uuid:call_id>/files/<uuid:file_id>",
    endpoint=WORKFLOW_LAST_RUN_CALL_FILE_ENDPOINT,
)
class WorkflowLastRunCallFileApi(Resource):
    @console_ns.doc("download_workflow_last_run_call_log_file")
    @console_ns.produces(["application/octet-stream"])
    @console_ns.response(
        200, "Delivered file from the admitted draft node execution", console_ns.models[BinaryFileResponse.__name__]
    )
    @console_ns.response(403, "Insufficient layout or independent file permission")
    @console_ns.response(404, "Draft execution unavailable or delivered file deleted")
    @console_account_admission(
        allowed_roles=LOG_READER_ROLES, rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),)
    )
    def get(
        self,
        context: RequestContext,
        app_id: UUID,
        node_id: str,
        node_execution_id: UUID,
        call_id: UUID,
        file_id: UUID,
    ) -> Response:
        """Download a file from the exact direct Call retained for this admitted draft node."""
        services = application_services()
        try:
            owner = services.workflow_app_logs.get_log_scope(context, str(app_id))
            scopes = services.agent_call_log_sources.draft_node(
                tenant_id=owner.tenant_id, app_id=owner.app_id, node_id=node_id, execution_id=str(node_execution_id)
            )
            scope = services.agent_call_log_sources.call_owner(scopes, str(call_id))
            file, stream = services.agent_call_files.download_scoped_log_file(
                scope, account_id=context.account_id, call_id=str(call_id), file_id=str(file_id)
            )
        except (ConsoleAppNotFoundError, CallNotFoundError) as exc:
            raise NotFound() from exc
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)


@console_ns.route(
    "/agent/<uuid:agent_id>/logs/agent-calls/<uuid:source_call_id>/children/<uuid:call_id>/files/<uuid:file_id>",
    endpoint=NATIVE_LOG_CALL_FILE_ENDPOINT,
)
class NativeTargetCallFileApi(Resource):
    @console_ns.doc("download_native_target_call_log_file")
    @console_ns.produces(["application/octet-stream"])
    @console_ns.response(
        200, "Delivered file from an admitted target's direct Call", console_ns.models[BinaryFileResponse.__name__]
    )
    @console_ns.response(403, "Insufficient log or independent file permission")
    @console_ns.response(404, "Target execution unavailable or delivered file deleted")
    @console_account_admission(
        allowed_roles=LOG_READER_ROLES, rbac_checks=(RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),)
    )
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
            file, stream = services.agent_call_files.download_scoped_log_file(
                target.scope, account_id=context.account_id, call_id=str(call_id), file_id=str(file_id)
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        except CallFileError as exc:
            raise _file_error(exc) from exc
        return _file_response(file, stream)
