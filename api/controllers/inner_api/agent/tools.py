"""Inner API endpoint for Agent core tool invocation."""

from contextlib import AbstractContextManager, nullcontext

from flask_restx import Resource
from pydantic import ValidationError
from sqlalchemy.orm import Session

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.app.wraps import with_session
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import agent_inner_api_only
from core.tools.tool_file_manager import bind_agent_tool_file_producer
from extensions.ext_application_services import application_services
from libs.exception import BaseHTTPException
from services.agent_calls.files import CallFileError
from services.entities.agent_tool_inner import AgentToolInvokeRequest, AgentToolInvokeResponse
from services.errors.agent_tool_inner import AgentToolInnerServiceError


class AgentToolInvokeHttpError(BaseHTTPException):
    error_code = "agent_tool_invoke_failed"
    description = "Agent tool invocation failed."
    code = 500

    def __init__(
        self,
        *,
        error_code: str | None = None,
        description: str | None = None,
        status_code: int | None = None,
    ) -> None:
        if error_code is not None:
            self.error_code = error_code
        if description is not None:
            self.description = description
        if status_code is not None:
            self.code = status_code
        super().__init__(self.description)


register_schema_models(inner_api_ns, AgentToolInvokeRequest)
register_response_schema_models(inner_api_ns, AgentToolInvokeResponse)


@inner_api_ns.route("/agent/tools/invoke")
class AgentToolInvokeApi(Resource):
    """Invoke one Agent tool through the API-owned core tool runtime path."""

    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_tool_invoke")
    @inner_api_ns.expect(inner_api_ns.models[AgentToolInvokeRequest.__name__])
    @inner_api_ns.response(200, "Tool invoked successfully", inner_api_ns.models[AgentToolInvokeResponse.__name__])
    @with_session
    def post(self, session: Session) -> dict[str, object]:
        try:
            payload = AgentToolInvokeRequest.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise AgentToolInvokeHttpError(
                error_code="invalid_request",
                description="Invalid Agent tool request.",
                status_code=400,
            ) from exc

        services = application_services()
        try:
            producer: AbstractContextManager[None] = nullcontext()
            authority = payload.caller.agent_call_authority
            if authority is not None:
                owner = services.agent_call_files.open(authority.claims())
                if (owner.scope.tenant_id, owner.scope.principal_id) != (
                    payload.caller.tenant_id,
                    payload.caller.user_id,
                ):
                    raise CallFileError("permission_denied")
                producer = bind_agent_tool_file_producer(owner.scope.tenant_id, owner.scope.principal_id, owner.run_id)
            with producer:
                response = services.agent_tools.invoke(session=session, request=payload)
        except CallFileError as exc:
            raise AgentToolInvokeHttpError(
                error_code="file_permission_denied", description="File permission denied.", status_code=403
            ) from exc
        except AgentToolInnerServiceError as exc:
            raise AgentToolInvokeHttpError(
                error_code=exc.error_code,
                description=exc.description,
                status_code=exc.status_code,
            ) from exc

        return response.model_dump(mode="json")
