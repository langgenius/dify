"""Plugin and enterprise inner API endpoints for tenant-scoped knowledge retrieval.

This controller adapts admission, input parsing, and response serialization to
the knowledge retrieval application service.
The original route uses the plugin inner API key because dify-agent calls it through
the same trusted Dify API bridge as other agent/plugin inner calls; tenant-scoped
app/dataset validation remains in the service layer.
"""

from flask import request
from flask_restx import Resource
from pydantic import ConfigDict, ValidationError

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import InnerApiUnauthorizedError, enterprise_inner_api_only, plugin_inner_api_admission
from core.logging.context import get_request_id, get_trace_id
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.token import extract_bearer_token
from machinery.context import RequestContext
from services.auth.resource_access_token_contracts import (
    ResourceAccessTokenForbiddenError,
    ResourceAccessTokenInvalidError,
)
from services.errors.knowledge_retrieval import InnerKnowledgeRetrievalServiceError
from services.knowledge.entities.inner_retrieval import InnerKnowledgeRetrieveRequest, InnerKnowledgeRetrieveUsage
from services.knowledge.entities.retrieval import Source


class InnerKnowledgeRetrieveResponse(ResponseModel):
    """Workflow-style retrieval results plus accumulated usage."""

    model_config = ConfigDict(extra="forbid")

    results: list[Source]
    usage: InnerKnowledgeRetrieveUsage


class InnerKnowledgeRetrievalHttpError(BaseHTTPException):
    error_code = "knowledge_retrieve_failed"
    description = "Knowledge retrieval failed."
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


register_schema_models(inner_api_ns, InnerKnowledgeRetrieveRequest)
register_response_schema_models(inner_api_ns, InnerKnowledgeRetrieveResponse)


@inner_api_ns.route("/knowledge/retrieve")
class InnerKnowledgeRetrieveApi(Resource):
    """Retrieve knowledge from one or more datasets within the caller tenant."""

    @plugin_inner_api_admission
    @inner_api_ns.doc("inner_knowledge_retrieve")
    @inner_api_ns.doc(description="Retrieve knowledge for trusted internal callers")
    @inner_api_ns.expect(inner_api_ns.models[InnerKnowledgeRetrieveRequest.__name__])
    @inner_api_ns.response(
        200,
        "Knowledge retrieved successfully",
        inner_api_ns.models[InnerKnowledgeRetrieveResponse.__name__],
    )
    @inner_api_ns.doc(
        responses={
            400: "Invalid request body",
            403: "Caller tenant does not own the requested resource",
            404: "Invalid plugin inner API key, app not found, or dataset not found",
            422: "Invalid retrieval configuration",
            429: "Knowledge retrieval rate limited",
            502: "External knowledge retrieval failed",
            500: "Unexpected knowledge retrieval failure",
        }
    )
    def post(self, request_context: RequestContext) -> dict[str, object]:
        """Validate the payload, run retrieval, and return workflow-style sources."""
        return _retrieve(request_context, _payload())


class AppDeployKnowledgeForbiddenError(BaseHTTPException):
    error_code = "resource_not_authorized"
    description = "The deployment is not authorized to retrieve from these knowledge bases."
    code = 403


@inner_api_ns.route("/enterprise/knowledge/retrieve")
class EnterpriseKnowledgeRetrieveApi(Resource):
    @enterprise_inner_api_only
    @error_responses(InnerApiUnauthorizedError, AppDeployKnowledgeForbiddenError)
    @inner_api_ns.doc(
        "enterprise_knowledge_retrieve",
        security={"InnerApiKey": [], "AppDeployBearer": []},
        responses={
            400: "Invalid request body",
            404: "App or dataset not found",
            422: "Invalid retrieval configuration",
            429: "Knowledge retrieval rate limited",
            502: "External knowledge retrieval failed",
            500: "Unexpected knowledge retrieval failure",
        },
    )
    @inner_api_ns.expect(inner_api_ns.models[InnerKnowledgeRetrieveRequest.__name__])
    @inner_api_ns.response(
        200, "Knowledge retrieved successfully", inner_api_ns.models[InnerKnowledgeRetrieveResponse.__name__]
    )
    def post(self) -> dict[str, object]:
        """After EE admission, authorize the validated tenant and all datasets before native retrieval."""
        token = extract_bearer_token(request)
        if not token:
            raise InnerApiUnauthorizedError()
        payload = _payload()
        try:
            application_services().resource_access_tokens.authorize_appdeploy_knowledge(
                token=token, tenant_id=payload.caller.tenant_id, dataset_ids=payload.dataset_ids
            )
        except ResourceAccessTokenInvalidError as exc:
            raise InnerApiUnauthorizedError() from exc
        except ResourceAccessTokenForbiddenError as exc:
            raise AppDeployKnowledgeForbiddenError() from exc
        context = RequestContext(
            request_id=get_request_id(),
            trace_id=get_trace_id() or request.headers.get("X-Trace-Id"),
            account_id="",
            active_workspace_id=payload.caller.tenant_id,
            remote_ip=request.remote_addr,
        )
        return _retrieve(context, payload)


def _payload() -> InnerKnowledgeRetrieveRequest:
    """Validate the full inner payload or return the native invalid-request error."""
    try:
        return InnerKnowledgeRetrieveRequest.model_validate(inner_api_ns.payload or {})
    except ValidationError as exc:
        raise InnerKnowledgeRetrievalHttpError(
            error_code="invalid_request", description=str(exc), status_code=400
        ) from exc


def _retrieve(request_context: RequestContext, payload: InnerKnowledgeRetrieveRequest) -> dict[str, object]:
    """Run an admitted request, preserving native source aliases, usage and retrieval failures."""
    try:
        response = application_services().knowledge.inner_retrieval.retrieve(request_context, payload)
    except InnerKnowledgeRetrievalServiceError as exc:
        raise InnerKnowledgeRetrievalHttpError(
            error_code=exc.error_code, description=exc.description, status_code=exc.status_code
        ) from exc
    return dump_response(InnerKnowledgeRetrieveResponse, response, by_alias=True)
