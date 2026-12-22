"""Inner API endpoints for runtime credential resolution.

Called by Enterprise while resolving AppRunner runtime artifacts. The endpoint
returns decrypted model and tool credentials for in-memory runtime use only.
"""

from typing import Any

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import (
    register_response_schema_models,
    register_schema_model,
)
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import enterprise_inner_api_only
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from services.credentials.runtime_types import (
    InvalidRuntimeCredentialError,
    RuntimeCredentialNotFoundError,
    RuntimeCredentialRequest,
)


class InnerRuntimeCredentialResolveItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_id: str = Field(description="Credential id")
    provider: str = Field(description="Runtime provider identifier, for example langgenius/openai/openai")
    kind: str = Field(description="Credential kind, either 'model' or 'tool'")


class InnerRuntimeCredentialsResolvePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(description="Workspace id")
    credentials: list[InnerRuntimeCredentialResolveItem] = Field(default_factory=list)


class InnerRuntimeCredentialResponse(ResponseModel):
    credential_id: str
    provider: str
    kind: str
    values: dict[str, Any]


class InnerRuntimeCredentialsResolveResponse(ResponseModel):
    credentials: list[InnerRuntimeCredentialResponse] = Field(default_factory=list)


register_schema_model(inner_api_ns, InnerRuntimeCredentialsResolvePayload)
register_response_schema_models(inner_api_ns, InnerRuntimeCredentialResponse, InnerRuntimeCredentialsResolveResponse)


@inner_api_ns.route("/enterprise/credentials/resolve")
class EnterpriseRuntimeCredentialsResolve(Resource):
    @setup_required
    @enterprise_inner_api_only
    @inner_api_ns.doc("enterprise_runtime_credentials_resolve")
    @inner_api_ns.expect(inner_api_ns.models[InnerRuntimeCredentialsResolvePayload.__name__])
    @inner_api_ns.response(
        200, "Credentials resolved", inner_api_ns.models[InnerRuntimeCredentialsResolveResponse.__name__]
    )
    @inner_api_ns.response(
        400, "Invalid request or credential config", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(404, "Provider or credential not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    @model_validate(InnerRuntimeCredentialsResolvePayload)
    def post(self, args: InnerRuntimeCredentialsResolvePayload):
        # Translate a validated Enterprise batch into ordered values or the first legacy message response.
        try:
            resolved = application_services().runtime_credentials.resolve(
                workspace_id=args.tenant_id,
                credentials=[
                    RuntimeCredentialRequest(item.credential_id, item.provider, item.kind) for item in args.credentials
                ],
            )
        except InvalidRuntimeCredentialError as exc:
            return {"message": str(exc)}, 400
        except RuntimeCredentialNotFoundError as exc:
            return {"message": str(exc)}, 404
        return dump_response(InnerRuntimeCredentialsResolveResponse, {"credentials": resolved}), 200
