"""Activate an already saved model credential for an Enterprise workspace."""

from typing import Annotated, Literal
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field
from werkzeug.exceptions import Conflict, NotFound

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_model, register_schema_model
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import enterprise_inner_api_only
from core.errors.error import CredentialActivationConflictError
from fields.base import ResponseModel
from graphon.model_runtime.entities.model_entities import ModelType
from services.errors.app_model_config import ProviderNotFoundError
from services.model_provider.service import ModelProviderService


class ProviderCredentialTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["provider"]


class CustomModelCredentialTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["model"]
    model_type: ModelType
    model: str = Field(min_length=1, max_length=255)


class EnterpriseModelCredentialActivatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    provider: str = Field(min_length=1, max_length=255)
    credential_id: UUID
    target: Annotated[ProviderCredentialTarget | CustomModelCredentialTarget, Field(discriminator="scope")]


class EnterpriseModelCredentialActivateResponse(ResponseModel):
    credential_id: UUID


register_schema_model(inner_api_ns, EnterpriseModelCredentialActivatePayload)
register_response_schema_model(inner_api_ns, EnterpriseModelCredentialActivateResponse)


@inner_api_ns.route("/enterprise/model-credentials/activate")
class EnterpriseModelCredentialActivateApi(Resource):
    @setup_required
    @enterprise_inner_api_only
    @inner_api_ns.doc("enterprise_model_credential_activate")
    @inner_api_ns.expect(inner_api_ns.models[EnterpriseModelCredentialActivatePayload.__name__])
    @inner_api_ns.response(
        200, "Credential activated", inner_api_ns.models[EnterpriseModelCredentialActivateResponse.__name__]
    )
    @inner_api_ns.response(
        404, "Provider, model or credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        409, "Concurrent credential activation. Retry the request.", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(EnterpriseModelCredentialActivatePayload)
    def post(self, args: EnterpriseModelCredentialActivatePayload) -> dict:
        """Select a credential in the authenticated Enterprise request's target workspace.

        A credential stored under another workspace, provider, or model
        fails without changing the requested workspace. Return only the
        selected credential ID after cache invalidation. A competing first
        activation can require the caller to retry.
        """
        service = ModelProviderService()
        try:
            match args.target:
                case ProviderCredentialTarget():
                    service.switch_active_provider_credential(
                        str(args.tenant_id), args.provider, str(args.credential_id), initialize_if_missing=True
                    )
                case CustomModelCredentialTarget(model_type=model_type, model=model):
                    service.switch_active_custom_model_credential(
                        str(args.tenant_id),
                        args.provider,
                        model_type,
                        model,
                        str(args.credential_id),
                        initialize_if_missing=True,
                    )
        except CredentialActivationConflictError as exc:
            raise Conflict("Another request initialized this model credential target. Retry the activation.") from exc
        except (ProviderNotFoundError, ValueError) as exc:
            raise NotFound("Model provider or credential not found in the requested workspace.") from exc
        return EnterpriseModelCredentialActivateResponse(credential_id=args.credential_id).model_dump(mode="json")
