import logging
from http import HTTPStatus
from typing import Any, Literal

from flask import make_response, redirect, request
from flask_restx import Resource
from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from configs import dify_config
from controllers.common.errors import ForbiddenError, NotFoundError
from controllers.common.fields import SimpleResultResponse
from controllers.common.plugin_oauth import (
    callback_attempt,
    clear_attempt_cookie,
    oauth_restart_response,
    set_attempt_cookie,
)
from controllers.common.rbac import RBACCheck, Workspace, enforce_rbac_checks
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission, console_setup_admission
from controllers.console.wraps import model_validate
from core.entities.provider_entities import ProviderConfig
from core.plugin.entities.plugin_daemon import PluginOAuthAuthorizationUrlResponse
from core.rbac import RBACPermission
from core.tools.entities.common_entities import I18nObject
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.uuid_utils import UUIDStr
from machinery.context import RequestContext
from services.credentials.management_access import datasource_oauth_permission
from services.data_source.entities.provider_auth import (
    DatasourceCredentialRateLimitedError,
    DatasourceCredentialRejectedError,
    DatasourceCredentialValidationError,
    DatasourceOAuthClientMissingError,
    DatasourceOAuthPermissionError,
    datasource_oauth_callback_url,
)
from services.plugin.oauth_state import OAuthStateError

logger = logging.getLogger(__name__)


class DatasourceCredentialValidationDetails(BaseModel):
    request_id: str | SkipJsonSchema[None] = None


class DatasourceCredentialRejectionDetails(DatasourceCredentialValidationDetails):
    provider_message: str | SkipJsonSchema[None] = None


class _DatasourceCredentialValidationHTTPError(BaseHTTPException):
    details_model: type[DatasourceCredentialValidationDetails] = DatasourceCredentialValidationDetails

    def __init__(self, details: DatasourceCredentialValidationDetails) -> None:
        """Attach available diagnostics to the fixed public response."""
        super().__init__()
        if body := details.model_dump(exclude_none=True):
            assert self.data is not None
            self.data["details"] = body


class DatasourceCredentialRejectedHTTPError(_DatasourceCredentialValidationHTTPError):
    code = HTTPStatus.BAD_REQUEST
    error_code = "data_source_credential_validation_failed"
    description = "Failed to validate credentials. Check the credentials and try again."
    details_model = DatasourceCredentialRejectionDetails


class DatasourceCredentialRateLimitedHTTPError(_DatasourceCredentialValidationHTTPError):
    code = HTTPStatus.TOO_MANY_REQUESTS
    error_code = "data_source_credential_validation_rate_limited"
    description = "The provider rate limited credential validation. Try again later."


class DatasourceCredentialValidationUnavailableHTTPError(_DatasourceCredentialValidationHTTPError):
    code = HTTPStatus.BAD_GATEWAY
    error_code = "data_source_credential_validation_unavailable"
    description = "Credential validation is temporarily unavailable. Try again later."


def _credential_validation_http_error(
    error: DatasourceCredentialValidationError,
    request_id: str | None,
) -> _DatasourceCredentialValidationHTTPError:
    """Translate a credential validation outcome into a stable Console error."""
    logger.warning("Datasource credential validation failed", exc_info=error)
    if isinstance(error, DatasourceCredentialRejectedError):
        return DatasourceCredentialRejectedHTTPError(
            DatasourceCredentialRejectionDetails(request_id=request_id, provider_message=error.provider_message)
        )
    details = DatasourceCredentialValidationDetails(request_id=request_id)
    if isinstance(error, DatasourceCredentialRateLimitedError):
        return DatasourceCredentialRateLimitedHTTPError(details)
    return DatasourceCredentialValidationUnavailableHTTPError(details)


class DatasourceCredentialPayload(BaseModel):
    visibility: Literal["all_team_members"] = "all_team_members"
    name: str | None = Field(default=None, max_length=100)
    credentials: dict[str, Any] = Field(
        description="Plugin-defined credential parameters. The schema is declared by the datasource provider."
    )


class DatasourceCredentialDeletePayload(BaseModel):
    credential_id: UUIDStr


class DatasourceCredentialUpdatePayload(BaseModel):
    credential_id: UUIDStr
    name: str | None = Field(default=None, max_length=100)
    credentials: dict[str, Any] | None = Field(
        default=None,
        description="Plugin-defined credential parameters. The schema is declared by the datasource provider.",
    )


class DatasourceCustomClientPayload(BaseModel):
    client_params: dict[str, Any] | None = Field(
        default=None,
        description="Plugin-defined OAuth client parameters. The schema is declared by the datasource provider.",
    )
    enable_oauth_custom_client: bool | None = None


class DatasourceDefaultPayload(BaseModel):
    id: UUIDStr


class DatasourceUpdateNamePayload(BaseModel):
    credential_id: UUIDStr
    name: str = Field(max_length=100)


class DatasourceOAuthAuthorizationQuery(BaseModel):
    credential_id: UUIDStr | None = Field(default=None, description="Credential ID to reauthorize")
    visibility: str | None = Field(
        default=None,
        description=(
            "Visibility for the credential to be created. Accepts 'only_me' or 'all_team_members'; "
            "any other value falls back to 'only_me'. Ignored on reauthorization (credential_id set)."
        ),
    )


class DatasourceOAuthCallbackQuery(BaseModel):
    code: str | None = Field(default=None, description="Authorization code from OAuth provider")
    state: str = Field(description="State issued for this authorization attempt")
    error: str | None = Field(default=None, description="Error message from OAuth provider")


class DatasourceCredentialResponse(ResponseModel):
    credential: dict[str, Any] = Field(
        description="Obfuscated plugin-defined credential parameters from the datasource provider."
    )
    type: str
    name: str
    avatar_url: str | None
    id: str
    is_default: bool
    can_set_default: bool


class DatasourceCredentialListResponse(ResponseModel):
    result: list[DatasourceCredentialResponse]


class DatasourceOAuthSchemaResponse(ResponseModel):
    client_schema: list[ProviderConfig]
    credentials_schema: list[ProviderConfig]
    oauth_custom_client_params: dict[str, Any] | None = Field(
        description="Masked plugin-defined OAuth client parameters, when configured for the tenant."
    )
    is_oauth_custom_client_enabled: bool
    is_system_oauth_params_exists: bool
    redirect_uri: str


class DatasourceProviderAuthResponse(ResponseModel):
    author: str
    provider: str
    plugin_id: str
    plugin_unique_identifier: str
    icon: str
    name: str
    label: I18nObject
    description: I18nObject
    credential_schema: list[ProviderConfig]
    oauth_schema: DatasourceOAuthSchemaResponse | None
    credentials_list: list[DatasourceCredentialResponse]


class DatasourceProviderAuthListResponse(ResponseModel):
    result: list[DatasourceProviderAuthResponse]


register_schema_models(
    console_ns,
    DatasourceOAuthAuthorizationQuery,
    DatasourceOAuthCallbackQuery,
    DatasourceCredentialPayload,
    DatasourceCredentialDeletePayload,
    DatasourceCredentialUpdatePayload,
    DatasourceCustomClientPayload,
    DatasourceDefaultPayload,
    DatasourceUpdateNamePayload,
)
register_response_schema_models(
    console_ns,
    DatasourceCredentialListResponse,
    DatasourceProviderAuthListResponse,
    PluginOAuthAuthorizationUrlResponse,
    SimpleResultResponse,
)


_EDIT_ROLES = frozenset(filter(TenantAccountRole.is_editing_role, TenantAccountRole))


@console_ns.route("/oauth/plugin/<path:provider_id>/datasource/get-authorization-url")
class DatasourcePluginOAuthAuthorizationUrl(Resource):
    @console_ns.doc(params=query_params_from_model(DatasourceOAuthAuthorizationQuery))
    @console_ns.response(
        200,
        "Datasource OAuth authorization URL generated successfully",
        console_ns.models[PluginOAuthAuthorizationUrlResponse.__name__],
    )
    @console_account_admission(allowed_roles=_EDIT_ROLES)
    @model_validate(DatasourceOAuthAuthorizationQuery)
    def get(self, query: DatasourceOAuthAuthorizationQuery, request_context: RequestContext, provider_id: str):
        """Start the admitted account's flow and set the expiring callback cookie."""
        enforce_rbac_checks(
            tenant_id=request_context.active_workspace_id,
            account_id=request_context.account_id,
            checks=(RBACCheck(datasource_oauth_permission(query.credential_id), Workspace()),),
        )
        authorization = application_services().data_sources.auth.authorize(
            request_context, provider_id, credential_id=query.credential_id, visibility=query.visibility
        )
        # response-contract:ignore cookie-bearing Flask response
        response = make_response(dump_response(PluginOAuthAuthorizationUrlResponse, authorization))
        return set_attempt_cookie(
            response,
            "datasource",
            authorization.state_digest,
            authorization.context_id,
            authorization.max_age,
            datasource_oauth_callback_url(dify_config.CONSOLE_API_URL, provider_id),
        )


@console_ns.route("/oauth/plugin/<path:provider_id>/datasource/callback")
class DatasourceOAuthCallback(Resource):
    @console_ns.doc(params=query_params_from_model(DatasourceOAuthCallbackQuery))
    # response-contract:ignore redirect response
    @console_ns.response(302, "Redirect to OAuth callback page")
    @console_setup_admission
    def get(self, provider_id: str):
        """Complete the one-use callback and redirect the browser after persistence succeeds."""
        try:
            digest, context_id = callback_attempt("datasource", provider_id)
            application_services().data_sources.auth.callback(provider_id, context_id, request.query_string)
        except OAuthStateError as error:
            return oauth_restart_response("data-source", ForbiddenError(str(error)))
        except DatasourceOAuthPermissionError as error:
            raise ForbiddenError(str(error)) from error
        except DatasourceOAuthClientMissingError as error:
            raise NotFoundError(
                "The requested URL was not found on the server. If you entered"
                " the URL manually please check your spelling and try again."
            ) from error
        response = redirect(f"{dify_config.CONSOLE_WEB_URL}/oauth-callback")
        return clear_attempt_cookie(
            response, "datasource", digest, datasource_oauth_callback_url(dify_config.CONSOLE_API_URL, provider_id)
        )


@console_ns.route("/auth/plugin/datasource/<path:provider_id>")
class DatasourceAuth(Resource):
    @error_responses(
        DatasourceCredentialRejectedHTTPError,
        DatasourceCredentialRateLimitedHTTPError,
        DatasourceCredentialValidationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[DatasourceCredentialPayload.__name__])
    @console_ns.response(
        200, "Datasource credential created successfully", console_ns.models[SimpleResultResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_CREATE, Workspace()),)
    )
    @model_validate(DatasourceCredentialPayload)
    def post(self, req_data: DatasourceCredentialPayload, request_context: RequestContext, provider_id: str):
        """Validate the payload and create a provider API key."""
        try:
            application_services().data_sources.auth.create_api_key(
                request_context, provider_id, req_data.credentials, req_data.name
            )
        except DatasourceCredentialValidationError as error:
            raise _credential_validation_http_error(error, request_context.request_id or None) from error
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200

    @console_ns.response(
        200,
        "Datasource credentials retrieved successfully",
        console_ns.models[DatasourceCredentialListResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    def get(self, request_context: RequestContext, provider_id: str):
        """List the admitted actor's visible credentials."""
        datasources = application_services().data_sources.auth.list_credentials(request_context, provider_id)
        return dump_response(DatasourceCredentialListResponse, {"result": datasources}), 200


@console_ns.route("/auth/plugin/datasource/<path:provider_id>/delete")
class DatasourceAuthDeleteApi(Resource):
    @console_ns.expect(console_ns.models[DatasourceCredentialDeletePayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    @model_validate(DatasourceCredentialDeletePayload)
    def post(self, req_data: DatasourceCredentialDeletePayload, request_context: RequestContext, provider_id: str):
        """Delete one provider credential."""
        application_services().data_sources.auth.delete(request_context, provider_id, req_data.credential_id)
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route("/auth/plugin/datasource/<path:provider_id>/update")
class DatasourceAuthUpdateApi(Resource):
    @error_responses(
        DatasourceCredentialRejectedHTTPError,
        DatasourceCredentialRateLimitedHTTPError,
        DatasourceCredentialValidationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[DatasourceCredentialUpdatePayload.__name__])
    @console_ns.response(
        201, "Datasource credential updated successfully", console_ns.models[SimpleResultResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    @model_validate(DatasourceCredentialUpdatePayload)
    def post(self, req_data: DatasourceCredentialUpdatePayload, request_context: RequestContext, provider_id: str):
        """Apply the parsed changes to one credential."""
        try:
            application_services().data_sources.auth.update(
                request_context,
                provider_id,
                req_data.credential_id,
                credentials=req_data.credentials,
                name=req_data.name,
            )
        except DatasourceCredentialValidationError as error:
            raise _credential_validation_http_error(error, request_context.request_id or None) from error
        return SimpleResultResponse(result="success").model_dump(mode="json"), 201


@console_ns.route("/auth/plugin/datasource/list")
class DatasourceAuthListApi(Resource):
    @console_ns.response(
        200,
        "Datasource credentials retrieved successfully",
        console_ns.models[DatasourceProviderAuthListResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """List credentials for all installed providers."""
        datasources = application_services().data_sources.auth.list_providers(request_context, defaults_only=False)
        return dump_response(DatasourceProviderAuthListResponse, {"result": datasources}), 200


@console_ns.route("/auth/plugin/datasource/default-list")
class DatasourceHardCodeAuthListApi(Resource):
    @console_ns.response(
        200,
        "Default datasource credentials retrieved successfully",
        console_ns.models[DatasourceProviderAuthListResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """List credentials for the default datasource providers."""
        datasources = application_services().data_sources.auth.list_providers(request_context, defaults_only=True)
        return dump_response(DatasourceProviderAuthListResponse, {"result": datasources}), 200


@console_ns.route("/auth/plugin/datasource/<path:provider_id>/custom-client")
class DatasourceAuthOauthCustomClient(Resource):
    @console_ns.expect(console_ns.models[DatasourceCustomClientPayload.__name__])
    @console_ns.response(
        200, "Datasource OAuth custom client saved successfully", console_ns.models[SimpleResultResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    @model_validate(DatasourceCustomClientPayload)
    def post(self, req_data: DatasourceCustomClientPayload, request_context: RequestContext, provider_id: str):
        """Save the submitted custom OAuth client settings."""
        application_services().data_sources.auth.save_client(
            request_context, provider_id, req_data.client_params, req_data.enable_oauth_custom_client
        )
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200

    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    def delete(self, request_context: RequestContext, provider_id: str):
        """Remove the workspace OAuth client settings."""
        application_services().data_sources.auth.remove_client(request_context, provider_id)
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route("/auth/plugin/datasource/<path:provider_id>/default")
class DatasourceAuthDefaultApi(Resource):
    @console_ns.expect(console_ns.models[DatasourceDefaultPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    @model_validate(DatasourceDefaultPayload)
    def post(self, req_data: DatasourceDefaultPayload, request_context: RequestContext, provider_id: str):
        """Select the requested provider default."""
        application_services().data_sources.auth.set_default(request_context, provider_id, req_data.id)
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route("/auth/plugin/datasource/<path:provider_id>/update-name")
class DatasourceUpdateProviderNameApi(Resource):
    @console_ns.expect(console_ns.models[DatasourceUpdateNamePayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),)
    )
    @model_validate(DatasourceUpdateNamePayload)
    def post(self, req_data: DatasourceUpdateNamePayload, request_context: RequestContext, provider_id: str):
        """Rename the selected provider credential."""
        application_services().data_sources.auth.rename(
            request_context, provider_id, req_data.credential_id, req_data.name
        )
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200
