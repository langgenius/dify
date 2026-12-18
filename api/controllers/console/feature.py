from flask_restx import Resource
from pydantic import Field

from configs import dify_config
from constants.workflow_agent import WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT
from controllers.common.schema import register_response_schema_models
from controllers.console.flask_admission import console_account_admission
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from machinery.context import RequestContext
from services.entities.feature_entities import (
    FeatureModel,
    LicenseModel,
    LimitationModel,
    SystemFeatureModel,
    VectorSpaceLimitationModel,
)

from . import console_ns
from .wraps import cloud_utm_record


class ConsoleFeatureResponse(FeatureModel, ResponseModel):
    """Expose Console feature entry points only after account admission."""

    end_user_auth_enabled: bool = Field(
        description="Whether Console exposes EndUser authentication configuration for workflow tool nodes. "
        "Does not control WebApp login, Guest personal Connections, or runtime authorization."
    )
    webapp_account_login_enabled: bool = Field(
        description="Whether Account login is enabled for Web Apps and the personal Web App portal."
    )
    workflow_agent_text_variable_character_limit: int = Field(
        description="Maximum characters retained from each text variable referenced in a Workflow Agent task.",
    )


class TrialModelsResponse(ResponseModel):
    trial_models: list[str]


class AppDslVersionResponse(ResponseModel):
    app_dsl_version: str


class ConsoleSystemFeatureResponse(SystemFeatureModel):
    """Extend public bootstrap with the Console-only WebApp frontend address."""

    webapp_url: str = Field(
        description=(
            "WebApp frontend base URL, preserving its deployment base path. "
            "Falls back to the Console frontend URL; an empty string means the same-origin root."
        ),
    )


register_response_schema_models(
    console_ns,
    AppDslVersionResponse,
    ConsoleFeatureResponse,
    ConsoleSystemFeatureResponse,
    LicenseModel,
    LimitationModel,
    TrialModelsResponse,
    VectorSpaceLimitationModel,
)


@console_ns.route("/features")
class FeatureApi(Resource):
    @console_ns.doc("get_tenant_features")
    @console_ns.doc(description="Get feature availability and limits for the current workspace")
    @console_ns.response(
        200,
        "Success",
        console_ns.models[ConsoleFeatureResponse.__name__],
    )
    @console_account_admission()
    @cloud_utm_record
    def get(self, request_context: RequestContext):
        """Get workspace features and Console-only limits and settings.

        Preconditions: an admitted Console account has an active workspace, and
        trusted deployment configuration supplies the EndUser feature flags.
        Postconditions: preserve workspace features and report the independent
        workflow tool configuration and Web App Account login gates and the text
        limit enforced by Workflow Agent. Issue no credentials and change no state.
        Feature-query failures propagate unchanged.
        """
        return dump_response(
            ConsoleFeatureResponse,
            {
                **application_services().feature_queries.get_features(request_context).model_dump(mode="json"),
                "end_user_auth_enabled": dify_config.CONSOLE_END_USER_AUTH_ENABLED,
                "webapp_account_login_enabled": dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED,
                "workflow_agent_text_variable_character_limit": WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT,
            },
        )


@console_ns.route("/features/vector-space")
class FeatureVectorSpaceApi(Resource):
    @console_ns.doc("get_tenant_feature_vector_space")
    @console_ns.doc(description="Get vector-space usage and limit for current tenant")
    @console_ns.response(
        200,
        "Success",
        console_ns.models[VectorSpaceLimitationModel.__name__],
    )
    @console_account_admission()
    @cloud_utm_record
    def get(self, request_context: RequestContext):
        """Get vector-space usage and limit for current tenant"""
        return application_services().feature_queries.get_vector_space(request_context).model_dump()


@console_ns.route("/trial-models")
class TrialModelsApi(Resource):
    @console_ns.doc("get_trial_models")
    @console_ns.doc(description="Get hosted credit model provider configuration for the current workspace")
    @console_ns.response(
        200,
        "Success",
        console_ns.models[TrialModelsResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """Get hosted credit provider configuration for the current workspace."""
        return dump_response(
            TrialModelsResponse,
            {"trial_models": application_services().feature_queries.get_trial_models(request_context)},
        )


@console_ns.route("/app-dsl-version")
class AppDslVersionApi(Resource):
    @console_ns.doc("get_app_dsl_version")
    @console_ns.doc(description="Get current app DSL version")
    @console_ns.response(
        200,
        "Success",
        console_ns.models[AppDslVersionResponse.__name__],
    )
    def get(self):
        """Get current app DSL version for workflow clipboard compatibility."""
        return dump_response(
            AppDslVersionResponse,
            {"app_dsl_version": application_services().feature_queries.get_app_dsl_version()},
        )


@console_ns.route("/system-features")
class SystemFeatureApi(Resource):
    @console_ns.doc("get_system_features")
    @console_ns.doc(
        description="Get the non-sensitive bootstrap snapshot exposed before Console or Web authentication. "
        "This is not a general feature registry."
    )
    @console_ns.response(
        200,
        "Success",
        console_ns.models[ConsoleSystemFeatureResponse.__name__],
    )
    def get(self):
        """Get the non-sensitive bootstrap snapshot exposed before authentication.

        Authentication configuration must be available before the authentication flow can be selected.
        Authenticated license detail is served separately by SystemFeatureLicenseApi.

        Preconditions: no Account, workspace, or app identity is required. URL
        settings are trusted deployment configuration, never request headers.
        Postconditions: return the WebApp frontend base URL with its base path
        intact, using the Console URL when APP_WEB_URL is unset. An empty URL
        means the same-origin root. Issue no credentials and change no state;
        feature-query failures propagate unchanged.
        """
        return dump_response(
            ConsoleSystemFeatureResponse,
            {
                **application_services().feature_queries.get_public_system_features().model_dump(mode="json"),
                "webapp_url": (dify_config.APP_WEB_URL or dify_config.CONSOLE_WEB_URL).rstrip("/"),
            },
        )


@console_ns.route("/system-features/license")
class SystemFeatureLicenseApi(Resource):
    @console_ns.doc("get_system_license")
    @console_ns.doc(description="Get license status and usage detail")
    @console_ns.response(
        200,
        "Success",
        console_ns.models[LicenseModel.__name__],
    )
    @console_account_admission()
    def get(self, _request_context: RequestContext):
        """Get full license detail (status, expiry, workspace/seat usage).

        Authenticated counterpart to the license *status* exposed on the public
        system-features endpoint.
        """
        return application_services().feature_queries.get_license().model_dump()
