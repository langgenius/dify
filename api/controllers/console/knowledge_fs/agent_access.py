"""Console side of knowledge-agent connections: connections, personal tokens and the workspace switch."""

from datetime import datetime
from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from controllers.common.authorization_server import relayed_access_errors
from controllers.common.schema import register_response_schema_models, register_schema_models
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
from services.authorization_server.contracts import AuthorizationUrls
from services.knowledge_fs.agent_access.contracts import KnowledgeAgentGrantKind, PersonalTokenRequest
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
    KnowledgeAgentTokenPayload,
    KnowledgeAgentGrantUpdatePayload,
    KnowledgeAgentWorkspacePayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeAgentMineResponse,
    KnowledgeAgentWorkspaceResponse,
    KnowledgeAgentTokenCreatedResponse,
    KnowledgeAgentGrantResponse,
)


def _role() -> TenantAccountRole | None:
    """The caller's role in the current workspace, which decides whether they may manage others' connections."""
    return current_account_with_tenant().account.current_role or None


def _urls() -> AuthorizationUrls:
    return authorization_urls(request.host_url)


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
        with relayed_access_errors():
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
        with relayed_access_errors():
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
        with relayed_access_errors():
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
        with relayed_access_errors():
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
        with relayed_access_errors():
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
        with relayed_access_errors():
            settings = application_services().knowledge_fs.agent_connections.update_workspace_settings(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                role=_role(),
                enabled=payload.enabled,
            )
        return dump_response(KnowledgeAgentWorkspaceResponse, settings)
