"""Console side of knowledge-agent connections: consent page, connections, personal tokens."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import RelayedHTTPError
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import current_account_with_tenant
from machinery.context import RequestContext
from services.authorization_server.contracts import AccessError, AuthorizationUrls
from services.knowledge_fs.agent_access.contracts import (
    AuthorizationAnswer,
    AuthorizationRequest,
    KnowledgeAgentClientKind,
    KnowledgeAgentGrantKind,
    PersonalTokenRequest,
)
from services.mcp_authorization import authorization_urls


class KnowledgeAgentGrantAccountResponse(ResponseModel):
    id: str
    name: str
    email: str


class KnowledgeAgentGrantResponse(ResponseModel):
    id: str
    kind: KnowledgeAgentGrantKind
    name: str
    client_name: str | None = None
    scopes: list[str]
    knowledge_base_ids: list[str]
    created_at: datetime
    expires_at: datetime | None = Field(default=None, description="Absent for a token that never expires")
    token_hint: str | None = Field(default=None, description="Last characters of a personal token")
    last_used_at: datetime | None = None
    account: KnowledgeAgentGrantAccountResponse | None = None


class KnowledgeAgentMineResponse(ResponseModel):
    available: bool = Field(description="Whether this deployment offers agent connections at all")
    agent_access_enabled: bool = Field(description="The workspace switch")
    blocked_knowledge_base_ids: list[str]
    mcp_url: str
    grants: list[KnowledgeAgentGrantResponse]


class KnowledgeAgentWorkspaceResponse(ResponseModel):
    agent_access_enabled: bool
    grants: list[KnowledgeAgentGrantResponse]


class KnowledgeAgentTokenCreatedResponse(ResponseModel):
    grant: KnowledgeAgentGrantResponse
    token: str = Field(description="Shown once; only its SHA-256 digest is stored")


class KnowledgeAgentAuthorizationClientResponse(ResponseModel):
    kind: KnowledgeAgentClientKind
    name: str
    redirect_host: str


class KnowledgeAgentAuthorizationWorkspaceResponse(ResponseModel):
    id: str
    name: str


class KnowledgeAgentAuthorizationResourceResponse(ResponseModel):
    path: str
    name: str


class KnowledgeAgentAuthorizationResponse(ResponseModel):
    agent_access_enabled: bool
    blocked_knowledge_base_ids: list[str]
    client: KnowledgeAgentAuthorizationClientResponse
    resource: KnowledgeAgentAuthorizationResourceResponse = Field(
        description="The MCP server the agent asks to connect to"
    )
    scopes: list[str]
    workspace: KnowledgeAgentAuthorizationWorkspaceResponse


class KnowledgeAgentAuthorizationDecisionResponse(ResponseModel):
    redirect_to: str


class KnowledgeAgentAuthorizationQuery(BaseModel):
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


class KnowledgeAgentAuthorizationPayload(KnowledgeAgentAuthorizationQuery):
    approve: bool
    knowledge_base_ids: list[str] = Field(default_factory=list, max_length=100)


class KnowledgeAgentTokenPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    knowledge_base_ids: list[str] = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(
        default=30, ge=1, le=365, description="Days until the token expires; null for a token that never expires"
    )

    model_config = ConfigDict(extra="forbid")


class KnowledgeAgentGrantUpdatePayload(BaseModel):
    knowledge_base_ids: list[str] = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeAgentWorkspacePayload(BaseModel):
    enabled: bool

    model_config = ConfigDict(extra="forbid")


register_schema_models(
    console_ns,
    KnowledgeAgentAuthorizationQuery,
    KnowledgeAgentAuthorizationPayload,
    KnowledgeAgentTokenPayload,
    KnowledgeAgentGrantUpdatePayload,
    KnowledgeAgentWorkspacePayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeAgentAuthorizationResponse,
    KnowledgeAgentAuthorizationDecisionResponse,
    KnowledgeAgentMineResponse,
    KnowledgeAgentWorkspaceResponse,
    KnowledgeAgentTokenCreatedResponse,
    KnowledgeAgentGrantResponse,
)


@contextmanager
def _agent_errors() -> Generator[None]:
    """Agent connections keep the status and code their own refusals carry."""
    try:
        yield
    except AccessError as error:
        raise RelayedHTTPError(
            status=error.status, error_code=error.code, message=error.message, details=error.details or None
        ) from error


def _role() -> TenantAccountRole | None:
    """The caller's role in the current workspace, which decides whether they may manage others' connections."""
    return current_account_with_tenant().account.current_role or None


def _urls() -> AuthorizationUrls:
    return authorization_urls(request.host_url)


def _authorization_request(query: KnowledgeAgentAuthorizationQuery) -> AuthorizationRequest:
    return AuthorizationRequest(
        response_type=query.response_type,
        client_id=query.client_id,
        redirect_uri=query.redirect_uri,
        code_challenge=query.code_challenge,
        code_challenge_method=query.code_challenge_method,
        state=query.state,
        scope=query.scope,
        resource=query.resource,
    )


@console_ns.route("/knowledge-fs/agent-access")
class KnowledgeAgentMineApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.response(
        HTTPStatus.OK, "Your agent connections", console_ns.models[KnowledgeAgentMineResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext):
        """Your agent connections in the current workspace, the MCP URL and both switches."""
        with _agent_errors():
            connections = application_services().knowledge_fs.agent_connections.list_mine(
                workspace_id=request_context.active_workspace_id, account_id=request_context.account_id, urls=_urls()
            )
        return dump_response(KnowledgeAgentMineResponse, connections)


@console_ns.route("/knowledge-fs/agent-access/tokens")
class KnowledgeAgentTokensApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeAgentTokenPayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED, "Personal token created", console_ns.models[KnowledgeAgentTokenCreatedResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext):
        """Create a personal token for chosen knowledge bases; the token is shown once."""
        # A bad body is a 400 invalid_param here, as the agent connection pages expect.
        payload = KnowledgeAgentTokenPayload.model_validate(console_ns.payload or {})
        with _agent_errors():
            created = application_services().knowledge_fs.agent_connections.create_personal_token(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                request=PersonalTokenRequest(
                    name=payload.name,
                    knowledge_base_ids=tuple(payload.knowledge_base_ids),
                    expires_in_days=payload.expires_in_days,
                ),
            )
        return dump_response(KnowledgeAgentTokenCreatedResponse, created), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/agent-access/grants/<string:grant_id>")
class KnowledgeAgentGrantApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeAgentGrantUpdatePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Connection updated", console_ns.models[KnowledgeAgentGrantResponse.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    def patch(self, request_context: RequestContext, grant_id: str):
        """Change which knowledge bases your connection may read."""
        payload = KnowledgeAgentGrantUpdatePayload.model_validate(console_ns.payload or {})
        with _agent_errors():
            grant = application_services().knowledge_fs.agent_connections.update_grant(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                grant_id=grant_id,
                knowledge_base_ids=tuple(payload.knowledge_base_ids),
            )
        return dump_response(KnowledgeAgentGrantResponse, grant)

    @error_responses(RelayedHTTPError)
    @console_ns.response(HTTPStatus.NO_CONTENT, "Disconnected")
    @console_account_admission()
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, grant_id: str):
        """Disconnect: yours, or any member's for workspace admins. Takes effect at once."""
        with _agent_errors():
            application_services().knowledge_fs.agent_connections.revoke_grant(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                role=_role(),
                grant_id=grant_id,
            )
        return "", HTTPStatus.NO_CONTENT


@console_ns.route("/knowledge-fs/agent-access/workspace")
class KnowledgeAgentWorkspaceApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.response(
        HTTPStatus.OK, "Workspace agent access", console_ns.models[KnowledgeAgentWorkspaceResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext):
        """The workspace switch and every member's connections (workspace admins)."""
        with _agent_errors():
            settings = application_services().knowledge_fs.agent_connections.workspace_settings(
                workspace_id=request_context.active_workspace_id, role=_role()
            )
        return dump_response(KnowledgeAgentWorkspaceResponse, settings)

    @error_responses(RelayedHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeAgentWorkspacePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK, "Workspace agent access updated", console_ns.models[KnowledgeAgentWorkspaceResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def patch(self, request_context: RequestContext):
        """Turn personal agents on or off for the whole workspace (workspace admins)."""
        payload = KnowledgeAgentWorkspacePayload.model_validate(console_ns.payload or {})
        with _agent_errors():
            settings = application_services().knowledge_fs.agent_connections.update_workspace_settings(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                role=_role(),
                enabled=payload.enabled,
            )
        return dump_response(KnowledgeAgentWorkspaceResponse, settings)


@console_ns.route("/knowledge-fs/agent-access/authorize")
class KnowledgeAgentAuthorizeApi(Resource):
    @error_responses(RelayedHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeAgentAuthorizationQuery))
    @console_ns.response(
        HTTPStatus.OK, "Authorization request", console_ns.models[KnowledgeAgentAuthorizationResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext):
        """Validate an agent's authorization request for the consent page."""
        query = KnowledgeAgentAuthorizationQuery.model_validate(request.args.to_dict())
        with _agent_errors():
            consent = application_services().knowledge_fs.agent_consent.describe(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                request=_authorization_request(query),
                urls=_urls(),
            )
        return dump_response(KnowledgeAgentAuthorizationResponse, consent)

    @error_responses(RelayedHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeAgentAuthorizationPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Where the browser goes next",
        console_ns.models[KnowledgeAgentAuthorizationDecisionResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext):
        """Approve (with chosen knowledge bases) or deny; returns the agent's redirect URI."""
        payload = KnowledgeAgentAuthorizationPayload.model_validate(console_ns.payload or {})
        with _agent_errors():
            decision = application_services().knowledge_fs.agent_consent.decide(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                answer=AuthorizationAnswer(
                    request=_authorization_request(payload),
                    approve=payload.approve,
                    knowledge_base_ids=tuple(payload.knowledge_base_ids),
                ),
                urls=_urls(),
            )
        return dump_response(KnowledgeAgentAuthorizationDecisionResponse, decision)
