from datetime import datetime
from typing import Any, Self
from uuid import UUID

from flask import Response, after_this_request, request
from flask_restx import Resource
from pydantic import AliasChoices, BaseModel, Field, ValidationError, model_validator
from werkzeug.exceptions import BadGateway, ServiceUnavailable

from configs import dify_config
from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import AppNotFoundError
from controllers.console.billing.error import BillingOperationFailedError, BillingUnavailableError
from controllers.console.error import PaidPlanRequiredError
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace import error as console_errors
from controllers.console.wraps import RBACPermission, cloud_edition_billing_paid_plan_required, model_validate
from core.network_access.client_ip import NetworkAccessClientIPUnavailableError, resolve_network_access_client_ip
from enums import DeploymentEdition
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.network_access_group_service import (
    NetworkAccessGroupAccessDeniedError,
    NetworkAccessGroupAppNotFoundError,
    NetworkAccessGroupBoundError,
    NetworkAccessGroupEntitlementUnavailableError,
    NetworkAccessGroupError,
    NetworkAccessGroupForbiddenError,
    NetworkAccessGroupInvalidInputError,
    NetworkAccessGroupInvalidPolicyError,
    NetworkAccessGroupInvalidResponseError,
    NetworkAccessGroupNameConflictError,
    NetworkAccessGroupNotEntitledError,
    NetworkAccessGroupNotFoundError,
    NetworkAccessGroupUnsupportedAccessPointsError,
    NetworkAccessGroupUnsupportedAppModeError,
    NetworkAccessGroupUpstreamError,
    NetworkAccessGroupVersionConflictError,
    NetworkAccessPoint,
)


class NetworkAccessGroupCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    allowed_cidrs: list[str] = Field(min_length=1, max_length=100)


class NetworkAccessGroupUpdatePayload(NetworkAccessGroupCreatePayload):
    expected_version: int = Field(ge=1)


class NetworkAccessGroupDeleteQuery(BaseModel):
    expected_version: int = Field(ge=1, description="Current group version used for optimistic concurrency")


class AppNetworkAccessGroupUpdatePayload(BaseModel):
    enabled: bool
    group_id: UUID | None = Field(
        validation_alias=AliasChoices("group_id", "groupId", "policy_id", "policyId"),
    )
    access_points: list[NetworkAccessPoint] = Field(
        max_length=4,
        validation_alias=AliasChoices("access_points", "accessPoints"),
    )
    expected_version: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_enabled_configuration(self) -> Self:
        if len(set(self.access_points)) != len(self.access_points):
            raise ValueError("access_points must not contain duplicates")
        if self.enabled and self.group_id is None:
            raise ValueError("group_id is required when network access control is enabled")
        if self.enabled and not self.access_points:
            raise ValueError("access_points must not be empty when network access control is enabled")
        return self


class NetworkAccessGroupAppResponse(ResponseModel):
    id: str
    name: str
    icon: str | None = None
    icon_type: str | None = None
    icon_background: str | None = None
    mode: str
    bound_agent_id: str | None = None


class NetworkAccessGroupResponse(ResponseModel):
    id: str
    tenant_id: str
    name: str
    description: str = ""
    allowed_cidrs: list[str] = Field(
        min_length=1,
        max_length=100,
    )
    version: int = Field(ge=1)
    used_by_count: int = Field(ge=0)
    enforcing_count: int = Field(ge=0)
    app_ids: list[str]
    apps: list[NetworkAccessGroupAppResponse]
    updated_by_account_id: str | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_enforcing_count(self) -> Self:
        if self.enforcing_count > self.used_by_count:
            raise ValueError("enforcing_count must not exceed used_by_count")
        return self


class NetworkAccessGroupListResponse(ResponseModel):
    tenant_id: str
    entitled: bool
    groups: list[NetworkAccessGroupResponse]


class NetworkAccessGroupMutationResponse(ResponseModel):
    group: NetworkAccessGroupResponse


class NetworkAccessGroupDeleteResponse(ResponseModel):
    deleted: bool


class NetworkAccessGroupCurrentIPResponse(ResponseModel):
    client_ip: str


class NetworkAccessGroupCurrentIPCheckResponse(ResponseModel):
    client_ip: str
    allowed: bool
    policy_version: int = Field(ge=1)


class AppNetworkAccessGroupBindingResponse(ResponseModel):
    id: str
    tenant_id: str
    app_id: str
    enabled: bool
    group_id: str | None = None
    access_points: list[NetworkAccessPoint] = Field(
        max_length=4,
    )
    version: int = Field(ge=1)
    updated_by_account_id: str | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_enabled_configuration(self) -> Self:
        if len(set(self.access_points)) != len(self.access_points):
            raise ValueError("access_points must not contain duplicates")
        if self.enabled and self.group_id is None:
            raise ValueError("group_id is required when network access control is enabled")
        # A saved enabled binding can have no scopes supported by the App's
        # current mode. Preserve its switch/reference; effective_enabled is false.
        return self


class AppNetworkAccessGroupResponse(ResponseModel):
    tenant_id: str
    app_id: str
    entitled: bool
    effective_enabled: bool
    available_access_points: list[NetworkAccessPoint]
    binding: AppNetworkAccessGroupBindingResponse | None


class AppNetworkAccessGroupStatusResponse(ResponseModel):
    entitled: bool
    configured: bool
    enabled: bool
    covered_count: int = Field(ge=0)
    available_count: int = Field(ge=0)


class AppNetworkAccessGroupMutationResponse(ResponseModel):
    binding: AppNetworkAccessGroupBindingResponse
    effective_enabled: bool
    available_access_points: list[NetworkAccessPoint]


register_schema_models(
    console_ns,
    NetworkAccessGroupCreatePayload,
    NetworkAccessGroupUpdatePayload,
    AppNetworkAccessGroupUpdatePayload,
)
register_response_schema_models(
    console_ns,
    NetworkAccessGroupAppResponse,
    NetworkAccessGroupResponse,
    NetworkAccessGroupListResponse,
    NetworkAccessGroupMutationResponse,
    NetworkAccessGroupDeleteResponse,
    NetworkAccessGroupCurrentIPResponse,
    NetworkAccessGroupCurrentIPCheckResponse,
    AppNetworkAccessGroupBindingResponse,
    AppNetworkAccessGroupResponse,
    AppNetworkAccessGroupStatusResponse,
    AppNetworkAccessGroupMutationResponse,
)


_CONTROL_PLANE_ERRORS = (
    BillingOperationFailedError,
    BillingUnavailableError,
    console_errors.NetworkAccessForbiddenError,
    console_errors.NetworkAccessNotEntitledError,
    console_errors.NetworkAccessRoleDeniedError,
)


def _translate_service_error(exc: NetworkAccessGroupError) -> Exception:
    if isinstance(exc, NetworkAccessGroupInvalidResponseError):
        return BadGateway("Invalid response from the network access group service.")
    if isinstance(exc, NetworkAccessGroupUpstreamError):
        return BillingUnavailableError() if exc.unavailable else BillingOperationFailedError()
    if isinstance(exc, NetworkAccessGroupInvalidInputError):
        return console_errors.NetworkAccessInvalidInputError()
    if isinstance(exc, NetworkAccessGroupForbiddenError):
        return console_errors.NetworkAccessForbiddenError()
    if isinstance(exc, NetworkAccessGroupNotEntitledError):
        return console_errors.NetworkAccessNotEntitledError()
    if isinstance(exc, NetworkAccessGroupNotFoundError):
        return console_errors.NetworkAccessGroupNotFoundError()
    if isinstance(exc, NetworkAccessGroupVersionConflictError):
        return console_errors.NetworkAccessVersionConflictError()
    if isinstance(exc, NetworkAccessGroupNameConflictError):
        return console_errors.NetworkAccessGroupNameConflictError()
    if isinstance(exc, NetworkAccessGroupBoundError):
        return console_errors.NetworkAccessGroupBoundError()
    if isinstance(exc, NetworkAccessGroupAccessDeniedError):
        return console_errors.NetworkAccessRoleDeniedError()
    if isinstance(exc, NetworkAccessGroupEntitlementUnavailableError):
        return ServiceUnavailable("Billing entitlement is temporarily unavailable.")
    if isinstance(exc, NetworkAccessGroupAppNotFoundError):
        return AppNotFoundError()
    if isinstance(exc, NetworkAccessGroupUnsupportedAppModeError):
        return console_errors.NetworkAccessUnsupportedAppModeError(
            f"Network access control is not supported for app mode '{exc.app_mode}'."
        )
    if isinstance(exc, NetworkAccessGroupUnsupportedAccessPointsError):
        return console_errors.NetworkAccessUnsupportedAccessPointsError(
            f"Unsupported access points for this app: {', '.join(exc.access_points)}."
        )
    if isinstance(exc, NetworkAccessGroupInvalidPolicyError):
        return ServiceUnavailable("Network access policy cannot be evaluated.")
    raise TypeError(f"Unsupported network access group error: {type(exc).__name__}")


def _serialize_response(response_model: type[ResponseModel], payload: object) -> dict[str, Any]:
    try:
        return dump_response(response_model, payload)
    except ValidationError as exc:
        raise BadGateway("Invalid response from the network access group service.") from exc


def _resolve_current_network_access_client_ip() -> str:
    trusted_proxy_cidrs = dify_config.NETWORK_ACCESS_TRUSTED_PROXY_CIDRS
    if not trusted_proxy_cidrs.strip():
        # This Cloud-only UI must never label an internal Docker/ALB socket peer
        # as the user's address when deployment trust configuration is missing.
        raise NetworkAccessClientIPUnavailableError("network access trusted proxies are not configured")
    return resolve_network_access_client_ip(request.environ, trusted_proxy_cidrs)


@console_ns.route("/workspaces/current/network-access-groups")
class CurrentWorkspaceNetworkAccessGroupsApi(Resource):
    @error_responses(*_CONTROL_PLANE_ERRORS)
    @console_ns.response(
        200,
        "Workspace network access groups retrieved successfully",
        console_ns.models[NetworkAccessGroupListResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.list_groups(request_context)
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupListResponse, payload)

    @error_responses(
        *_CONTROL_PLANE_ERRORS,
        console_errors.NetworkAccessGroupNameConflictError,
        console_errors.NetworkAccessInvalidInputError,
        PaidPlanRequiredError,
    )
    @console_ns.expect(console_ns.models[NetworkAccessGroupCreatePayload.__name__])
    @console_ns.response(
        201,
        "Workspace network access group created successfully",
        console_ns.models[NetworkAccessGroupMutationResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_MANAGE, Workspace())],
    )
    @cloud_edition_billing_paid_plan_required
    @model_validate(NetworkAccessGroupCreatePayload)
    def post(
        self,
        req_data: NetworkAccessGroupCreatePayload,
        request_context: RequestContext,
    ) -> tuple[dict[str, Any], int]:
        try:
            payload = application_services().network_access_groups.create_group(
                request_context,
                name=req_data.name,
                description=req_data.description,
                allowed_cidrs=req_data.allowed_cidrs,
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupMutationResponse, {"group": payload}), 201


@console_ns.route("/workspaces/current/network-access-groups/<uuid:group_id>")
class CurrentWorkspaceNetworkAccessGroupApi(Resource):
    @error_responses(*_CONTROL_PLANE_ERRORS, console_errors.NetworkAccessGroupNotFoundError)
    @console_ns.response(
        200,
        "Workspace network access group retrieved successfully",
        console_ns.models[NetworkAccessGroupMutationResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext, group_id: UUID) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.get_group(
                request_context,
                group_id=str(group_id),
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupMutationResponse, {"group": payload})

    @error_responses(
        *_CONTROL_PLANE_ERRORS,
        console_errors.NetworkAccessGroupNameConflictError,
        console_errors.NetworkAccessGroupNotFoundError,
        console_errors.NetworkAccessInvalidInputError,
        console_errors.NetworkAccessVersionConflictError,
        PaidPlanRequiredError,
    )
    @console_ns.expect(console_ns.models[NetworkAccessGroupUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Workspace network access group updated successfully",
        console_ns.models[NetworkAccessGroupMutationResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_MANAGE, Workspace())],
    )
    @cloud_edition_billing_paid_plan_required
    @model_validate(NetworkAccessGroupUpdatePayload)
    def put(
        self,
        req_data: NetworkAccessGroupUpdatePayload,
        request_context: RequestContext,
        group_id: UUID,
    ) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.update_group(
                request_context,
                group_id=str(group_id),
                name=req_data.name,
                description=req_data.description,
                allowed_cidrs=req_data.allowed_cidrs,
                expected_version=req_data.expected_version,
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupMutationResponse, {"group": payload})

    @error_responses(
        *_CONTROL_PLANE_ERRORS,
        console_errors.NetworkAccessGroupBoundError,
        console_errors.NetworkAccessGroupNotFoundError,
        console_errors.NetworkAccessVersionConflictError,
        PaidPlanRequiredError,
    )
    @console_ns.doc(params=query_params_from_model(NetworkAccessGroupDeleteQuery))
    @console_ns.response(
        200,
        "Workspace network access group deleted successfully",
        console_ns.models[NetworkAccessGroupDeleteResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_MANAGE, Workspace())],
    )
    @cloud_edition_billing_paid_plan_required
    @model_validate(NetworkAccessGroupDeleteQuery)
    def delete(
        self,
        req_data: NetworkAccessGroupDeleteQuery,
        request_context: RequestContext,
        group_id: UUID,
    ) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.delete_group(
                request_context,
                group_id=str(group_id),
                expected_version=req_data.expected_version,
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupDeleteResponse, {"deleted": payload})


@console_ns.route("/workspaces/current/network-access-groups/current-ip")
class CurrentWorkspaceNetworkAccessGroupCurrentIPApi(Resource):
    @error_responses(console_errors.NetworkAccessRoleDeniedError)
    @console_ns.response(
        200,
        "Trusted current client IP retrieved without requiring an existing network access group",
        console_ns.models[NetworkAccessGroupCurrentIPResponse.__name__],
    )
    @console_ns.response(403, "The workspace role does not allow network access policy reads")
    @console_ns.response(503, "A trusted current client IP is unavailable")
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext) -> dict[str, Any]:
        @after_this_request
        def disable_client_ip_response_cache(response: Response) -> Response:
            response.headers["Cache-Control"] = "no-store"
            return response

        try:
            payload = application_services().network_access_groups.get_current_ip(
                request_context,
                client_ip_supplier=_resolve_current_network_access_client_ip,
            )
        except NetworkAccessClientIPUnavailableError as exc:
            raise ServiceUnavailable("Current client IP is unavailable.") from exc
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupCurrentIPResponse, {"client_ip": payload})


@console_ns.route("/workspaces/current/network-access-groups/<uuid:group_id>/check-current-ip")
class CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi(Resource):
    @error_responses(*_CONTROL_PLANE_ERRORS, console_errors.NetworkAccessGroupNotFoundError)
    @console_ns.response(
        200,
        "Current client IP checked against the workspace network access group",
        console_ns.models[NetworkAccessGroupCurrentIPCheckResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext, group_id: UUID) -> dict[str, Any]:
        @after_this_request
        def disable_client_ip_response_cache(response: Response) -> Response:
            response.headers["Cache-Control"] = "no-store"
            return response

        try:
            payload = application_services().network_access_groups.check_current_ip(
                request_context,
                group_id=str(group_id),
                client_ip_supplier=_resolve_current_network_access_client_ip,
            )
        except NetworkAccessClientIPUnavailableError as exc:
            raise ServiceUnavailable("Current client IP is unavailable.") from exc
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(NetworkAccessGroupCurrentIPCheckResponse, payload)


@console_ns.route("/apps/<uuid:app_id>/network-access-group")
class AppNetworkAccessGroupApi(Resource):
    @error_responses(AppNotFoundError, *_CONTROL_PLANE_ERRORS, console_errors.NetworkAccessUnsupportedAppModeError)
    @console_ns.response(
        200,
        "App network access group binding retrieved successfully",
        console_ns.models[AppNetworkAccessGroupResponse.__name__],
    )
    @console_account_admission(
        workspace_quota_target="app_id",
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.get_app_binding(
                request_context,
                app_id=str(app_id),
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(AppNetworkAccessGroupResponse, payload)

    @error_responses(
        AppNotFoundError,
        *_CONTROL_PLANE_ERRORS,
        console_errors.NetworkAccessGroupNotFoundError,
        console_errors.NetworkAccessInvalidInputError,
        console_errors.NetworkAccessUnsupportedAccessPointsError,
        console_errors.NetworkAccessUnsupportedAppModeError,
        console_errors.NetworkAccessVersionConflictError,
        PaidPlanRequiredError,
    )
    @console_ns.expect(console_ns.models[AppNetworkAccessGroupUpdatePayload.__name__])
    @console_ns.response(
        200,
        "App network access group binding updated successfully",
        console_ns.models[AppNetworkAccessGroupMutationResponse.__name__],
    )
    @console_account_admission(
        workspace_quota_target="app_id",
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_MANAGE, Workspace())],
    )
    @cloud_edition_billing_paid_plan_required
    @model_validate(AppNetworkAccessGroupUpdatePayload)
    def put(
        self,
        req_data: AppNetworkAccessGroupUpdatePayload,
        request_context: RequestContext,
        app_id: UUID,
    ) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.update_app_binding(
                request_context,
                app_id=str(app_id),
                enabled=req_data.enabled,
                group_id=str(req_data.group_id) if req_data.group_id is not None else None,
                access_points=list(req_data.access_points),
                expected_version=req_data.expected_version,
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(AppNetworkAccessGroupMutationResponse, payload)


@console_ns.route("/apps/<uuid:app_id>/network-access-group/status")
class AppNetworkAccessGroupStatusApi(Resource):
    @error_responses(AppNotFoundError, *_CONTROL_PLANE_ERRORS, console_errors.NetworkAccessUnsupportedAppModeError)
    @console_ns.response(
        200,
        "App network access control entry status retrieved successfully",
        console_ns.models[AppNetworkAccessGroupStatusResponse.__name__],
    )
    @console_account_admission(
        workspace_quota_target="app_id",
        editions=frozenset({DeploymentEdition.CLOUD}),
        rbac_checks=[RBACCheck(RBACPermission.IP_POLICY_VIEW, Workspace())],
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, Any]:
        try:
            payload = application_services().network_access_groups.get_app_status(
                request_context,
                app_id=str(app_id),
            )
        except NetworkAccessGroupError as exc:
            raise _translate_service_error(exc) from exc
        return _serialize_response(AppNetworkAccessGroupStatusResponse, payload)
