"""The consent page of every MCP server's OAuth sign-in.

The agent sends the member's browser to the consent page with its authorization request. The page
describes the request (GET) and sends back the member's answer (POST), which returns the URL the
browser goes to next. Each MCP server's own fields on the page are its consent sections.
"""

from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from constants.oauth_bearer import GrantScope
from controllers.common.authorization_server import relayed_access_errors
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import RelayedHTTPError
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.authorization_server.contracts import (
    AuthorizationRequest,
    ClientKind,
    ConsentAnswer,
    ConsentSection,
    Reach,
)


class McpAuthorizationResourceResponse(ResponseModel):
    path: str
    name: str
    scopes: list[GrantScope] = Field(description="From least to most access")


class McpConsentFormResponse(ResponseModel):
    reaches: list[Reach] = Field(description="The first is the default; one alone is not a choice")
    sections: list[ConsentSection] = Field(description="The server's own fields, in page order")


class McpAuthorizationClientResponse(ResponseModel):
    kind: ClientKind
    name: str
    redirect_host: str


class McpAuthorizationWorkspaceResponse(ResponseModel):
    id: str
    name: str


# The knowledge server's consent section: what it shows, and the member's answer to it.
class KnowledgeBasesConsentResponse(ResponseModel):
    agent_access_enabled: bool = Field(description="The workspace switch")
    blocked_knowledge_base_ids: list[str] = Field(description="Bases the member can read but agents may not")


class KnowledgeBasesConsentAnswer(BaseModel):
    knowledge_base_ids: list[str] = Field(max_length=100)


class McpAuthorizationResponse(ResponseModel):
    resource: McpAuthorizationResourceResponse = Field(description="The MCP server the agent asks to connect to")
    form: McpConsentFormResponse
    client: McpAuthorizationClientResponse
    scopes: list[GrantScope] = Field(description="The scopes the agent asked for")
    workspace: McpAuthorizationWorkspaceResponse
    sections: dict[ConsentSection, KnowledgeBasesConsentResponse] = Field(
        description="What each section of the form shows, keyed by section"
    )


class McpAuthorizationDecisionResponse(ResponseModel):
    redirect_to: str


class McpAuthorizationQuery(BaseModel):
    """The OAuth authorization request the agent opened the consent page with."""

    response_type: str | None = None
    client_id: str | None = Field(default=None, max_length=2048)
    redirect_uri: str | None = Field(default=None, max_length=2048)
    code_challenge: str | None = Field(default=None, max_length=128)
    code_challenge_method: str | None = Field(default=None, max_length=16)
    state: str | None = Field(default=None, max_length=1024)
    scope: str | None = Field(default=None, max_length=512)
    resource: str | None = Field(default=None, max_length=2048)

    model_config = ConfigDict(extra="ignore")

    def authorization_request(self) -> AuthorizationRequest:
        return AuthorizationRequest(
            response_type=self.response_type,
            client_id=self.client_id,
            redirect_uri=self.redirect_uri,
            code_challenge=self.code_challenge,
            code_challenge_method=self.code_challenge_method,
            state=self.state,
            scope=self.scope,
            resource=self.resource,
        )


class McpAuthorizationPayload(McpAuthorizationQuery):
    approve: bool
    workspace_id: str = Field(description="The workspace the page showed; refused unless it is still the active one")
    reach: Reach | None = Field(default=None, description="Absent: this workspace")
    scopes: list[str] | None = Field(default=None, max_length=16, description="Absent: the server's least access")
    sections: dict[ConsentSection, KnowledgeBasesConsentAnswer] = Field(
        default_factory=dict, description="The answer to each section of the form"
    )

    def consent_answer(self) -> ConsentAnswer:
        return ConsentAnswer(
            approve=self.approve,
            workspace_id=self.workspace_id,
            reach=self.reach,
            scopes=None if self.scopes is None else tuple(self.scopes),
            sections={section: answer.model_dump(mode="json") for section, answer in self.sections.items()},
        )


register_schema_models(console_ns, McpAuthorizationQuery, McpAuthorizationPayload)
register_response_schema_models(console_ns, McpAuthorizationResponse, McpAuthorizationDecisionResponse)


@console_ns.route("/mcp/authorize")
class McpAuthorizeApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.doc(params=query_params_from_model(McpAuthorizationQuery))
    @console_ns.response(HTTPStatus.OK, "Authorization request", console_ns.models[McpAuthorizationResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """Validate an agent's authorization request for the consent page."""
        query = McpAuthorizationQuery.model_validate(request.args.to_dict())
        with relayed_access_errors():
            authorization_server = application_services().authorization_server
            described = authorization_server.server.describe(
                request_context,
                query.authorization_request(),
                urls=authorization_server.urls.for_request(request.host_url),
            )
        return dump_response(McpAuthorizationResponse, described)

    @error_responses(RelayedHTTPError)
    @console_ns.expect(console_ns.models[McpAuthorizationPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK, "Where the browser goes next", console_ns.models[McpAuthorizationDecisionResponse.__name__]
    )
    @console_account_admission()
    def post(self, request_context: RequestContext):
        """Approve with the member's answers, or deny; returns the agent's redirect URI."""
        payload = McpAuthorizationPayload.model_validate(console_ns.payload or {})
        with relayed_access_errors():
            authorization_server = application_services().authorization_server
            redirect_to = authorization_server.server.decide(
                request_context,
                payload.authorization_request(),
                payload.consent_answer(),
                urls=authorization_server.urls.for_request(request.host_url),
            )
        return dump_response(McpAuthorizationDecisionResponse, {"redirect_to": redirect_to})
