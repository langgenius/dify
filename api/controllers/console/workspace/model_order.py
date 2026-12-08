from flask_restx import Resource
from pydantic import BaseModel, Field

from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace.error import CustomModelOrderConflictError, CustomModelOrderInvalidError
from controllers.console.wraps import RBACPermission, model_validate
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from graphon.model_runtime.entities.model_entities import ModelType
from libs.external_api import error_responses
from machinery.context import RequestContext
from services.model_provider.custom_model_order_service import (
    CustomModelOrder,
    CustomModelOrderDuplicateModelError,
    CustomModelOrderError,
)


class ModelOrderPayload(BaseModel):
    model_type: ModelType
    models: list[str] = Field(
        min_length=1,
        description="Custom models of the provider and type, first-displayed first. Omitted models become unranked.",
    )


register_schema_models(console_ns, ModelOrderPayload)
register_response_schema_models(console_ns, SimpleResultResponse)


@console_ns.route(
    "/workspaces/current/model-providers/<path:provider>/models/order", endpoint="model-provider-model-order"
)
class ModelProviderModelOrderApi(Resource):
    @error_responses(CustomModelOrderInvalidError, CustomModelOrderConflictError)
    @console_ns.expect(console_ns.models[ModelOrderPayload.__name__])
    @console_ns.response(200, "Model order updated successfully", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN}),
        rbac_checks=[RBACCheck(RBACPermission.PLUGIN_MODEL_CONFIG, Workspace())],
    )
    @model_validate(ModelOrderPayload)
    def patch(self, req_data: ModelOrderPayload, request_context: RequestContext, provider: str) -> dict[str, str]:
        """Replace the display order of a provider's custom models of one type."""
        order = CustomModelOrder(
            provider=provider,
            model_type=req_data.model_type,
            model_names=tuple(req_data.models),
        )
        try:
            application_services().custom_model_orders.reorder(request_context, order)
        except CustomModelOrderDuplicateModelError as exc:
            raise CustomModelOrderInvalidError() from exc
        except CustomModelOrderError as exc:
            raise CustomModelOrderConflictError() from exc

        return SimpleResultResponse(result="success").model_dump(mode="json")
