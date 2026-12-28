from flask_restx import Api, Resource
from pydantic import BaseModel
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.wraps import (
    account_initialization_required,
    model_validate,
    setup_required,
    with_current_tenant_id,
    with_current_user,
)
from fields.base import ResponseModel
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from libs.login import login_required
from models import Account, TenantAccountRole
from services.model_load_balancing_service import ModelLoadBalancingService


class LoadBalancingCredentialPayload(BaseModel):
    model: str
    model_type: ModelType
    credentials: dict[str, str | bool]


class LoadBalancingCredentialValidateResponse(ResponseModel):
    result: str
    error: str | None = None


register_schema_models(console_ns, LoadBalancingCredentialPayload)
register_response_schema_models(console_ns, LoadBalancingCredentialValidateResponse)


@console_ns.route(
    "/workspaces/current/model-providers/<path:provider>/models/load-balancing-configs/credentials-validate"
)
class LoadBalancingCredentialsValidateApi(Resource):
    @console_ns.expect(console_ns.models[LoadBalancingCredentialPayload.__name__])
    @console_ns.response(
        200,
        "Credential validation result",
        console_ns.models[LoadBalancingCredentialValidateResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @with_current_tenant_id
    @model_validate(LoadBalancingCredentialPayload)
    @with_session(write=False)
    def post(
        self,
        session: Session,
        req_data: LoadBalancingCredentialPayload,
        current_tenant_id: str,
        current_user: Account,
        provider: str,
    ):
        if not TenantAccountRole.is_privileged_role(current_user.current_role):
            raise Forbidden()

        tenant_id = current_tenant_id

        # validate model load balancing credentials
        model_load_balancing_service = ModelLoadBalancingService()

        result = True
        error = ""

        try:
            model_load_balancing_service.validate_load_balancing_credentials(
                tenant_id=tenant_id,
                provider=provider,
                model=req_data.model,
                model_type=req_data.model_type,
                credentials=req_data.credentials,
                session=session,
            )
        except CredentialsValidateFailedError as ex:
            result = False
            error = str(ex)

        response = {"result": "success" if result else "error"}

        if not result:
            response["error"] = error

        return response


@console_ns.route(
    "/workspaces/current/model-providers/<path:provider>/models/load-balancing-configs/<string:config_id>/credentials-validate"
)
class LoadBalancingConfigCredentialsValidateApi(Resource):
    def __init__(
        self,
        api: Api | None = None,
        *,
        model_load_balancing_service: ModelLoadBalancingService | None = None,
    ) -> None:
        super().__init__(api=api)
        self._model_load_balancing_service = model_load_balancing_service

    @console_ns.expect(console_ns.models[LoadBalancingCredentialPayload.__name__])
    @console_ns.response(
        200,
        "Credential validation result",
        console_ns.models[LoadBalancingCredentialValidateResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @with_current_tenant_id
    @model_validate(LoadBalancingCredentialPayload)
    @with_session(write=False)
    def post(
        self,
        session: Session,
        req_data: LoadBalancingCredentialPayload,
        current_tenant_id: str,
        current_user: Account,
        provider: str,
        config_id: str,
    ):
        if not TenantAccountRole.is_privileged_role(current_user.current_role):
            raise Forbidden()

        tenant_id = current_tenant_id

        # validate model load balancing config credentials
        model_load_balancing_service = self._model_load_balancing_service or ModelLoadBalancingService()

        result = True
        error = ""

        try:
            model_load_balancing_service.validate_load_balancing_credentials(
                tenant_id=tenant_id,
                provider=provider,
                model=req_data.model,
                model_type=req_data.model_type,
                credentials=req_data.credentials,
                session=session,
                config_id=config_id,
            )
        except CredentialsValidateFailedError as ex:
            result = False
            error = str(ex)

        response = {"result": "success" if result else "error"}

        if not result:
            response["error"] = error

        return response
