"""Inner API endpoint for Agent core tool invocation."""

from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import ValidationError

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.agent.errors import (
    AgentInnerAppNotFoundHttpError,
    AgentInnerAppTenantMismatchHttpError,
    AgentToolCredentialInvalidHttpError,
    AgentToolDeclarationNotFoundHttpError,
    AgentToolInvocationFailedHttpError,
    AgentToolParametersInvalidHttpError,
    AgentToolUnexpectedHttpError,
    InvalidAgentRequestError,
)
from controllers.inner_api.wraps import agent_inner_api_only
from core.mcp.request_headers import INNER_REQUEST_HEADERS_HEADER, decode_request_headers
from extensions.ext_application_services import application_services
from services.entities.agent_tool_inner import AgentToolInvokeRequest, AgentToolInvokeResponse
from services.errors.agent_inner import (
    AgentInnerAppNotFoundError,
    AgentInnerAppTenantMismatchError,
    AgentToolCredentialInvalidError,
    AgentToolDeclarationNotFoundError,
    AgentToolInvocationFailedError,
    AgentToolParametersInvalidError,
    AgentToolUnexpectedError,
)

register_schema_models(inner_api_ns, AgentToolInvokeRequest)
register_response_schema_models(inner_api_ns, AgentToolInvokeResponse)


@inner_api_ns.route("/agent/tools/invoke")
class AgentToolInvokeApi(Resource):
    """Invoke one Agent tool through the API-owned core tool runtime path."""

    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_tool_invoke")
    @inner_api_ns.expect(inner_api_ns.models[AgentToolInvokeRequest.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Tool invoked successfully", inner_api_ns.models[AgentToolInvokeResponse.__name__]
    )
    def post(self) -> dict[str, object]:
        try:
            payload = AgentToolInvokeRequest.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise InvalidAgentRequestError(description=str(exc)) from exc

        if payload.request_headers is None:
            payload.request_headers = decode_request_headers(request.headers.get(INNER_REQUEST_HEADERS_HEADER))

        try:
            response = application_services().agent_tools.invoke(request=payload)
        except AgentInnerAppNotFoundError as exc:
            raise AgentInnerAppNotFoundHttpError(description=str(exc)) from exc
        except AgentInnerAppTenantMismatchError as exc:
            raise AgentInnerAppTenantMismatchHttpError(description=str(exc)) from exc
        except AgentToolDeclarationNotFoundError as exc:
            raise AgentToolDeclarationNotFoundHttpError(description=str(exc)) from exc
        except AgentToolCredentialInvalidError as exc:
            raise AgentToolCredentialInvalidHttpError(description=str(exc)) from exc
        except AgentToolParametersInvalidError as exc:
            raise AgentToolParametersInvalidHttpError(description=str(exc)) from exc
        except AgentToolInvocationFailedError as exc:
            raise AgentToolInvocationFailedHttpError(description=str(exc)) from exc
        except AgentToolUnexpectedError as exc:
            raise AgentToolUnexpectedHttpError(description=str(exc)) from exc

        return response.model_dump(mode="json")
