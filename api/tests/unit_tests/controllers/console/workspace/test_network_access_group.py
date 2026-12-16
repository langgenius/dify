from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from inspect import unwrap
from unittest.mock import patch
from uuid import UUID

import httpx
import pytest
from flask import Flask, Response
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy.orm import sessionmaker
from werkzeug.exceptions import BadGateway, HTTPException, NotFound, ServiceUnavailable
from werkzeug.test import TestResponse

from controllers.common.rbac import Workspace
from controllers.console.app.error import AppNotFoundError
from controllers.console.workspace import error as console_errors
from controllers.console.workspace.network_access_group import (
    AppNetworkAccessGroupApi,
    AppNetworkAccessGroupStatusApi,
    AppNetworkAccessGroupUpdatePayload,
    CurrentWorkspaceNetworkAccessGroupApi,
    CurrentWorkspaceNetworkAccessGroupCurrentIPApi,
    CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi,
    CurrentWorkspaceNetworkAccessGroupsApi,
    NetworkAccessGroupCreatePayload,
    NetworkAccessGroupCurrentIPResponse,
    NetworkAccessGroupDeleteQuery,
    NetworkAccessGroupUpdatePayload,
    _translate_service_error,
)
from controllers.console.wraps import RBACPermission, validate_request
from core.network_access.client_ip import NetworkAccessClientIPUnavailableError
from enums import AppStatus, DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import DifyLoginManager
from libs.exception import BaseHTTPException
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from models.account import Account, AccountStatus
from repositories.network_access_group_repository import SQLAlchemyNetworkAccessGroupAppRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.billing_client import saas, transport
from services.entities.network_access_group_entities import (
    NetworkAccessAppConfig,
    NetworkAccessAppStatus,
    NetworkAccessBinding,
    NetworkAccessBindingUpdate,
    NetworkAccessCurrentIPCheck,
    NetworkAccessGroup,
    NetworkAccessGroupList,
)
from services.network_access_group_gateway import BillingNetworkAccessGroupEntitlementGateway, NetworkAccessGroupGateway
from services.network_access_group_service import (
    NetworkAccessGroupAccessDeniedError,
    NetworkAccessGroupAppNotFoundError,
    NetworkAccessGroupAppRecord,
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
    NetworkAccessGroupService,
    NetworkAccessGroupUnsupportedAccessPointsError,
    NetworkAccessGroupUnsupportedAppModeError,
    NetworkAccessGroupUpstreamError,
    NetworkAccessGroupVersionConflictError,
)
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks

TENANT_ID = "11111111-1111-4111-8111-111111111111"
ACCOUNT_ID = "22222222-2222-4222-8222-222222222222"
APP_ID = "33333333-3333-4333-8333-333333333333"
GROUP_ID = "44444444-4444-4444-8444-444444444444"
BINDING_ID = "55555555-5555-4555-8555-555555555555"


@pytest.mark.parametrize(
    ("view", "permission"),
    [
        (CurrentWorkspaceNetworkAccessGroupsApi.get, RBACPermission.IP_POLICY_VIEW),
        (CurrentWorkspaceNetworkAccessGroupsApi.post, RBACPermission.IP_POLICY_MANAGE),
        (CurrentWorkspaceNetworkAccessGroupApi.get, RBACPermission.IP_POLICY_VIEW),
        (CurrentWorkspaceNetworkAccessGroupApi.put, RBACPermission.IP_POLICY_MANAGE),
        (CurrentWorkspaceNetworkAccessGroupApi.delete, RBACPermission.IP_POLICY_MANAGE),
        (CurrentWorkspaceNetworkAccessGroupCurrentIPApi.get, RBACPermission.IP_POLICY_VIEW),
        (CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi.get, RBACPermission.IP_POLICY_VIEW),
        (AppNetworkAccessGroupApi.get, RBACPermission.IP_POLICY_VIEW),
        (AppNetworkAccessGroupApi.put, RBACPermission.IP_POLICY_MANAGE),
        (AppNetworkAccessGroupStatusApi.get, RBACPermission.IP_POLICY_VIEW),
    ],
)
def test_all_network_access_group_routes_declare_rbac_permission(
    view: Callable[..., object], permission: RBACPermission
) -> None:
    (check,) = rbac_checks(view)

    assert check.scene is permission
    assert isinstance(check.locator, Workspace)


def _request_context() -> RequestContext:
    return RequestContext(
        request_id="request-id",
        trace_id=None,
        account_id=ACCOUNT_ID,
        active_workspace_id=TENANT_ID,
    )


@contextmanager
def _application_services(services: ApplicationServices) -> Generator[None]:
    with patch(
        "controllers.console.workspace.network_access_group.application_services",
        return_value=services,
    ):
        yield


def _group_payload(*, app_ids: list[str] | None = None) -> NetworkAccessGroup:
    app_ids = app_ids or []
    return NetworkAccessGroup(
        id=GROUP_ID,
        tenant_id=TENANT_ID,
        name="Office network",
        description="Reusable office egress addresses",
        allowed_cidrs=("203.0.113.7/32",),
        used_by_count=len(app_ids),
        enforcing_count=0,
        app_ids=tuple(app_ids),
        version=2,
        updated_by_account_id=ACCOUNT_ID,
        created_at=datetime(2026, 8, 21, tzinfo=UTC),
        updated_at=datetime(2026, 8, 21, tzinfo=UTC),
    )


def _binding_payload(
    *,
    enabled: bool = True,
    group_id: str | None = GROUP_ID,
    access_points: list[str] | None = None,
) -> NetworkAccessBinding:
    return NetworkAccessBinding(
        id=BINDING_ID,
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        enabled=enabled,
        group_id=group_id,
        access_points=("webapp", "service_api") if access_points is None else tuple(access_points),
        version=3,
        updated_by_account_id=ACCOUNT_ID,
        created_at=datetime(2026, 8, 21, tzinfo=UTC),
        updated_at=datetime(2026, 8, 21, tzinfo=UTC),
    )


def test_list_forwards_request_context_and_serializes_response(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mock_list_groups = mocker.patch.object(
        service, "list_groups", return_value=NetworkAccessGroupList(TENANT_ID, True, (_group_payload(),))
    )
    api = CurrentWorkspaceNetworkAccessGroupsApi()

    with _application_services(account_application_services):
        result = unwrap(api.get)(api, request_context=_request_context())

    mock_list_groups.assert_called_once_with(_request_context())
    assert result["tenant_id"] == TENANT_ID
    assert result["groups"][0]["version"] == 2
    assert result["groups"][0]["updated_at"] == "2026-08-21T00:00:00Z"


def test_group_responses_serialize_bound_app_statuses(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    disabled_app_id = "66666666-6666-4666-8666-666666666666"
    group = replace(
        _group_payload(app_ids=[APP_ID, disabled_app_id]),
        apps=(
            NetworkAccessGroupAppRecord(
                id=APP_ID,
                mode="workflow",
                name="Active Workflow",
                icon="robot",
                icon_type="emoji",
                icon_background="#ffffff",
                status=AppStatus.NORMAL,
            ),
            NetworkAccessGroupAppRecord(
                id=disabled_app_id,
                mode="workflow",
                name="Disabled Workflow",
                icon="robot",
                icon_type="emoji",
                icon_background="#ffffff",
                status=AppStatus.DISABLED,
            ),
        ),
    )
    service = account_application_services.network_access_groups
    mocker.patch.object(service, "list_groups", return_value=NetworkAccessGroupList(TENANT_ID, True, (group,)))
    mocker.patch.object(service, "get_group", return_value=group)
    list_api = CurrentWorkspaceNetworkAccessGroupsApi()
    detail_api = CurrentWorkspaceNetworkAccessGroupApi()

    with _application_services(account_application_services):
        list_result = unwrap(list_api.get)(list_api, request_context=_request_context())
        detail_result = unwrap(detail_api.get)(detail_api, request_context=_request_context(), group_id=UUID(GROUP_ID))

    expected_statuses = {APP_ID: "normal", disabled_app_id: "disabled"}
    assert {app["id"]: app["status"] for app in list_result["groups"][0]["apps"]} == expected_statuses
    assert {app["id"]: app["status"] for app in detail_result["group"]["apps"]} == expected_statuses


def test_create_forwards_payload_and_returns_201(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mock_create_group = mocker.patch.object(service, "create_group", return_value=_group_payload())
    request_payload = NetworkAccessGroupCreatePayload(
        name="Office network",
        description="Reusable office egress addresses",
        allowed_cidrs=["203.0.113.7/32"],
    )
    api = CurrentWorkspaceNetworkAccessGroupsApi()

    with _application_services(account_application_services):
        body, status = unwrap(api.post)(
            api,
            req_data=request_payload,
            request_context=_request_context(),
        )

    mock_create_group.assert_called_once_with(
        _request_context(),
        name="Office network",
        description="Reusable office egress addresses",
        allowed_cidrs=["203.0.113.7/32"],
    )
    assert status == 201
    assert body["group"]["id"] == GROUP_ID


def test_group_detail_update_and_delete_forward_path_and_query_values(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mock_get_group = mocker.patch.object(service, "get_group", return_value=_group_payload())
    mock_update_group = mocker.patch.object(service, "update_group", return_value=_group_payload())
    mock_delete_group = mocker.patch.object(service, "delete_group", return_value=True)
    update_payload = NetworkAccessGroupUpdatePayload(
        name="Office network",
        description="Updated",
        allowed_cidrs=["203.0.113.0/24"],
        expected_version=1,
    )
    api = CurrentWorkspaceNetworkAccessGroupApi()

    with _application_services(account_application_services):
        get_result = unwrap(api.get)(api, request_context=_request_context(), group_id=UUID(GROUP_ID))
        update_result = unwrap(api.put)(
            api,
            req_data=update_payload,
            request_context=_request_context(),
            group_id=UUID(GROUP_ID),
        )
        delete_result = unwrap(api.delete)(
            api,
            req_data=NetworkAccessGroupDeleteQuery(expected_version=2),
            request_context=_request_context(),
            group_id=UUID(GROUP_ID),
        )

    mock_get_group.assert_called_once_with(_request_context(), group_id=GROUP_ID)
    mock_update_group.assert_called_once_with(
        _request_context(),
        group_id=GROUP_ID,
        name="Office network",
        description="Updated",
        allowed_cidrs=["203.0.113.0/24"],
        expected_version=1,
    )
    mock_delete_group.assert_called_once_with(_request_context(), group_id=GROUP_ID, expected_version=2)
    assert get_result["group"]["id"] == GROUP_ID
    assert update_result["group"]["version"] == 2
    assert delete_result == {"deleted": True}


def test_app_get_and_put_forward_app_id_without_orm_models(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mock_get_app_binding = mocker.patch.object(
        service,
        "get_app_binding",
        return_value=NetworkAccessAppConfig(
            TENANT_ID,
            APP_ID,
            True,
            False,
            None,
            ("webapp", "service_api", "mcp"),
        ),
    )
    mock_update_app_binding = mocker.patch.object(
        service,
        "update_app_binding",
        return_value=NetworkAccessBindingUpdate(
            _binding_payload(),
            True,
            ("webapp", "service_api", "mcp"),
        ),
    )
    request_payload = AppNetworkAccessGroupUpdatePayload(
        enabled=True,
        group_id=GROUP_ID,
        access_points=["webapp", "service_api"],
        expected_version=2,
    )
    api = AppNetworkAccessGroupApi()

    with _application_services(account_application_services):
        get_result = unwrap(api.get)(api, request_context=_request_context(), app_id=UUID(APP_ID))
        put_result = unwrap(api.put)(
            api,
            req_data=request_payload,
            request_context=_request_context(),
            app_id=UUID(APP_ID),
        )

    mock_get_app_binding.assert_called_once_with(_request_context(), app_id=APP_ID)
    mock_update_app_binding.assert_called_once_with(
        _request_context(),
        app_id=APP_ID,
        enabled=True,
        group_id=GROUP_ID,
        access_points=["webapp", "service_api"],
        expected_version=2,
    )
    assert get_result["binding"] is None
    assert get_result["effective_enabled"] is False
    assert put_result["binding"]["version"] == 3
    assert put_result["effective_enabled"] is True


def test_app_status_serializes_only_entry_state(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mock_get_app_status = mocker.patch.object(
        service, "get_app_status", return_value=NetworkAccessAppStatus(True, True, True, 2, 4)
    )
    api = AppNetworkAccessGroupStatusApi()

    with _application_services(account_application_services):
        result = unwrap(api.get)(api, request_context=_request_context(), app_id=UUID(APP_ID))

    assert result == {
        "entitled": True,
        "configured": True,
        "enabled": True,
        "covered_count": 2,
        "available_count": 4,
    }
    mock_get_app_status.assert_called_once_with(_request_context(), app_id=APP_ID)


@pytest.mark.parametrize("role", ["normal", "owner", "admin", "editor"])
@pytest.mark.parametrize(
    ("app_mode", "covered_count", "available_count"),
    [
        ("workflow", 3, 4),
        ("advanced-chat", 2, 3),
        ("chat", 2, 3),
        ("completion", 2, 3),
        ("agent-chat", 2, 3),
        ("agent", 1, 2),
    ],
)
def test_app_status_uses_minimal_upstream_route_and_filters_scopes_for_current_mode(
    account_application_services: ApplicationServices,
    role: str,
    app_mode: str,
    covered_count: int,
    available_count: int,
) -> None:
    response, requests = _typed_status_http_response(
        account_application_services,
        {
            "entitled": True,
            "configured": True,
            "enabled": True,
            "accessPoints": ["webapp", "mcp", "trigger", "future_scope", "webapp"],
            "group_id": GROUP_ID,
            "allowed_cidrs": ["203.0.113.7/32"],
        },
        role=role,
        app_mode=app_mode,
    )

    assert response.status_code == 200
    assert response.get_json() == {
        "entitled": True,
        "configured": True,
        "enabled": True,
        "covered_count": covered_count,
        "available_count": available_count,
    }
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].url.path == f"/tenants/{TENANT_ID}/apps/{APP_ID}/network-access-group/status"
    assert dict(requests[0].url.params) == {"actorAccountId": ACCOUNT_ID}
    assert requests[0].headers["Billing-Api-Secret-Key"] == "synthetic"


def _status_wire(**overrides: object) -> dict[str, object]:
    reply = saas.GetAppNetworkAccessGroupStatusReply(entitled=False, configured=False, enabled=False, access_points=[])
    return {**reply.model_dump(mode="json"), **overrides}


@pytest.mark.parametrize(
    ("wire", "paid", "expected"),
    [
        ({}, True, {"entitled": False, "configured": False, "enabled": False, "covered_count": 0}),
        ({"entitled": True}, True, {"entitled": True, "configured": False, "enabled": False, "covered_count": 0}),
        (
            {"entitled": True, "configured": True, "accessPoints": ["webapp"]},
            True,
            {"entitled": True, "configured": True, "enabled": False, "covered_count": 1},
        ),
        (
            {"entitled": True, "configured": True, "enabled": True, "accessPoints": ["webapp"]},
            False,
            {"entitled": False, "configured": True, "enabled": True, "covered_count": 1},
        ),
    ],
)
def test_app_status_preserves_saved_state_and_applies_local_entitlement(
    account_application_services: ApplicationServices,
    wire: Mapping[str, object],
    paid: bool,
    expected: dict[str, object],
) -> None:
    response, _requests = _typed_status_http_response(account_application_services, _status_wire(**wire), paid=paid)

    assert response.status_code == 200
    assert response.get_json() == {**expected, "available_count": 4}


@pytest.mark.parametrize("role", ["dataset_operator", "unknown", None])
def test_app_status_rejects_disallowed_roles_before_upstream_read(
    account_application_services: ApplicationServices, role: str | None
) -> None:
    response, requests = _typed_status_http_response(account_application_services, {}, role=role)

    assert response.status_code == 403
    assert requests == []


@pytest.mark.parametrize(("upstream_status", "reason"), [(403, "NETWORK_ACCESS_NOT_ENTITLED"), (404, "APP_NOT_FOUND")])
def test_app_status_does_not_fall_back_to_full_binding_after_upstream_error(
    account_application_services: ApplicationServices, upstream_status: int, reason: str
) -> None:
    response, requests = _typed_status_http_response(
        account_application_services, {"code": upstream_status, "reason": reason}, upstream_status=upstream_status
    )

    assert response.status_code == upstream_status
    assert len(requests) == 1
    assert requests[0].url.path.endswith("/network-access-group/status")


@pytest.mark.parametrize("field", ["entitled", "configured", "enabled"])
@pytest.mark.parametrize("value", ["maybe", 2, None])
def test_app_status_rejects_non_boolean_flags(
    account_application_services: ApplicationServices, field: str, value: object
) -> None:
    response, _requests = _typed_status_http_response(account_application_services, _status_wire(**{field: value}))

    assert response.status_code == 502


@pytest.mark.parametrize(
    "wire",
    [
        {"accessPoints": "webapp"},
        {"accessPoints": [1]},
        {"accessPoints": None},
    ],
)
def test_app_status_rejects_malformed_scopes(
    account_application_services: ApplicationServices, wire: Mapping[str, object]
) -> None:
    response, _requests = _typed_status_http_response(account_application_services, _status_wire(**wire))

    assert response.status_code == 502


@pytest.mark.parametrize(
    ("service_error", "expected_code", "expected_status"),
    [
        (NetworkAccessGroupUpstreamError(unavailable=True), "billing_unavailable", 503),
        (NetworkAccessGroupUpstreamError(unavailable=False), "billing_operation_failed", 502),
        (NetworkAccessGroupInvalidInputError(), "network_access_invalid_input", 400),
        (NetworkAccessGroupForbiddenError(), "network_access_forbidden", 403),
        (NetworkAccessGroupNotEntitledError(), "network_access_not_entitled", 403),
        (NetworkAccessGroupNotFoundError(), "network_access_group_not_found", 404),
        (NetworkAccessGroupVersionConflictError(), "network_access_version_conflict", 409),
        (NetworkAccessGroupNameConflictError(), "network_access_group_name_conflict", 409),
        (NetworkAccessGroupBoundError(), "network_access_group_bound", 409),
        (NetworkAccessGroupAppNotFoundError(), "app_not_found", 404),
        (NetworkAccessGroupAccessDeniedError(), "network_access_role_denied", 403),
        (NetworkAccessGroupUnsupportedAppModeError("channel"), "network_access_unsupported_app_mode", 400),
        (NetworkAccessGroupUnsupportedAccessPointsError(["trigger"]), "network_access_unsupported_access_points", 400),
    ],
)
def test_control_plane_error_maps_to_console_error_code(
    service_error: NetworkAccessGroupError, expected_code: str, expected_status: int
) -> None:
    error = _translate_service_error(service_error)

    assert isinstance(error, BaseHTTPException)
    assert error.error_code == expected_code
    assert error.code == expected_status


@pytest.mark.parametrize("mutation", ["create", "update"])
def test_duplicate_policy_name_mutations_preserve_conflict_and_public_message(
    account_application_services: ApplicationServices, mocker: MockerFixture, mutation: str
) -> None:
    service = account_application_services.network_access_groups
    upstream_error = NetworkAccessGroupNameConflictError()
    mock_create_group = mocker.patch.object(service, "create_group", side_effect=upstream_error)
    mock_update_group = mocker.patch.object(service, "update_group", side_effect=upstream_error)

    def invoke_mutation() -> None:
        if mutation == "create":
            api = CurrentWorkspaceNetworkAccessGroupsApi()
            unwrap(api.post)(
                api,
                req_data=NetworkAccessGroupCreatePayload(name="Office", allowed_cidrs=["203.0.113.7"]),
                request_context=_request_context(),
            )
        else:
            detail_api = CurrentWorkspaceNetworkAccessGroupApi()
            unwrap(detail_api.put)(
                detail_api,
                req_data=NetworkAccessGroupUpdatePayload(
                    name="Office", allowed_cidrs=["203.0.113.7"], expected_version=2
                ),
                request_context=_request_context(),
                group_id=UUID(GROUP_ID),
            )

    with (
        _application_services(account_application_services),
        pytest.raises(console_errors.NetworkAccessGroupNameConflictError) as exc_info,
    ):
        invoke_mutation()

    assert exc_info.value.code == 409
    assert exc_info.value.description == "An IP policy with this name already exists."
    assert exc_info.value.__cause__ is upstream_error
    assert mock_create_group.call_count == (1 if mutation == "create" else 0)
    assert mock_update_group.call_count == (1 if mutation == "update" else 0)


@pytest.mark.parametrize(
    ("service_error", "expected_exception", "expected_message"),
    [
        (NetworkAccessGroupAccessDeniedError(), console_errors.NetworkAccessRoleDeniedError, "workspace role"),
        (NetworkAccessGroupEntitlementUnavailableError(), ServiceUnavailable, "temporarily unavailable"),
        (NetworkAccessGroupAppNotFoundError(), AppNotFoundError, "not found"),
        (
            NetworkAccessGroupUnsupportedAppModeError("channel"),
            console_errors.NetworkAccessUnsupportedAppModeError,
            "channel",
        ),
        (
            NetworkAccessGroupUnsupportedAccessPointsError(["trigger"]),
            console_errors.NetworkAccessUnsupportedAccessPointsError,
            "trigger",
        ),
        (NetworkAccessGroupInvalidPolicyError(), ServiceUnavailable, "cannot be evaluated"),
        (NetworkAccessGroupInvalidResponseError(), BadGateway, "invalid response"),
    ],
)
def test_application_error_mapping(
    service_error: NetworkAccessGroupError,
    expected_exception: type[HTTPException],
    expected_message: str,
) -> None:
    error = _translate_service_error(service_error)
    assert isinstance(error, expected_exception)
    assert error.description is not None
    assert expected_message in error.description.lower()


@pytest.mark.parametrize(
    "mutation",
    [
        CurrentWorkspaceNetworkAccessGroupsApi.post,
        CurrentWorkspaceNetworkAccessGroupApi.put,
        CurrentWorkspaceNetworkAccessGroupApi.delete,
        AppNetworkAccessGroupApi.put,
    ],
)
@pytest.mark.parametrize("paid", [False, True], ids=["unpaid", "paid"])
def test_mutation_paid_plan_admission_precedes_payload_validation(
    account_application_services: ApplicationServices,
    mutation: Callable[..., object],
    paid: bool,
    config_overrides: Callable[..., None],
) -> None:
    app = Flask(__name__)
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=False)
    account = Account(name="Policy editor", email="editor@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    identity = AccountWithTenant(account, TENANT_ID)
    method = mutation.__name__.upper()

    def mutation_route(**path_args: UUID) -> Response:
        mutation(object(), **path_args)
        raise AssertionError("An invalid payload must not reach the mutation body")

    app.extensions["application_services"] = account_application_services
    app_target = mutation is AppNetworkAccessGroupApi.put
    app.add_url_rule(
        "/mutation/<uuid:app_id>" if app_target else "/mutation", view_func=mutation_route, methods=[method]
    )

    with (
        patch(
            "controllers.console.workspace.network_access_group.application_services",
            return_value=account_application_services,
        ) as service_provider,
        patch("libs.login._resolve_current_user", return_value=account),
        patch("libs.login.check_csrf_token") as csrf_check,
        patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
        patch("controllers.console.flask_admission.current_account_with_tenant", return_value=identity),
        patch("controllers.console.wraps.validate_request", wraps=validate_request) as validate_payload,
        patch(
            "controllers.console.wraps.is_cloud_edition_billing_paid_plan",
            return_value=paid,
        ) as is_paid_plan,
    ):
        response = app.test_client().open(
            f"/mutation/{APP_ID}" if app_target else "/mutation",
            method=method,
            json={"name": "", "description": "", "allowed_cidrs": []},
        )

    assert response.status_code == (422 if paid else 403)
    is_paid_plan.assert_called_once_with(TENANT_ID)
    csrf_check.assert_called_once()
    service_provider.assert_not_called()
    if paid:
        validate_payload.assert_called_once()
    else:
        assert b"This feature requires a paid plan." in response.data
        validate_payload.assert_not_called()


def test_controller_maps_service_error_before_serialization(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mocker.patch.object(service, "list_groups", side_effect=NetworkAccessGroupAccessDeniedError)

    with (
        _application_services(account_application_services),
        pytest.raises(console_errors.NetworkAccessRoleDeniedError, match="workspace role"),
    ):
        unwrap(CurrentWorkspaceNetworkAccessGroupsApi().get)(
            CurrentWorkspaceNetworkAccessGroupsApi(),
            request_context=_request_context(),
        )


def test_invalid_service_response_is_bad_gateway(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    mocker.patch.object(
        service,
        "list_groups",
        return_value={
            "tenant_id": TENANT_ID,
            "entitled": True,
            "groups": [{"allowed_cidrs": list[str]()}],
        },
    )

    with _application_services(account_application_services), pytest.raises(BadGateway):
        unwrap(CurrentWorkspaceNetworkAccessGroupsApi().get)(
            CurrentWorkspaceNetworkAccessGroupsApi(),
            request_context=_request_context(),
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "description": "", "allowed_cidrs": []},
        {"name": "group", "description": "", "allowed_cidrs": []},
        {"name": "group", "description": "", "allowed_cidrs": ["127.0.0.1"] * 101},
    ],
)
def test_create_payload_contract_rejects_invalid_shapes(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        NetworkAccessGroupCreatePayload.model_validate(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"enabled": True, "group_id": None, "access_points": ["webapp"], "expected_version": 0},
        {"enabled": True, "group_id": GROUP_ID, "access_points": [], "expected_version": 0},
        {
            "enabled": True,
            "group_id": GROUP_ID,
            "access_points": ["webapp", "webapp"],
            "expected_version": 0,
        },
        {"enabled": True, "group_id": GROUP_ID, "access_points": ["unknown"], "expected_version": 0},
    ],
)
def test_enabled_app_config_rejects_incomplete_or_invalid_access_points(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AppNetworkAccessGroupUpdatePayload.model_validate(payload)


def test_app_config_accepts_policy_id_alias_and_disabled_draft() -> None:
    payload = AppNetworkAccessGroupUpdatePayload.model_validate(
        {
            "enabled": False,
            "policy_id": GROUP_ID,
            "accessPoints": ["webapp", "service_api"],
            "expected_version": 3,
        }
    )

    assert str(payload.group_id) == GROUP_ID
    assert payload.access_points == ["webapp", "service_api"]


def test_current_ip_check_uses_trusted_resolver_after_service_admission_and_disables_caching(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    config_overrides(NETWORK_ACCESS_TRUSTED_PROXY_CIDRS="172.18.0.0/16")

    def check_current_ip(
        _context: RequestContext,
        *,
        group_id: str,
        client_ip_supplier: Callable[[], str],
    ) -> NetworkAccessCurrentIPCheck:
        assert group_id == GROUP_ID
        return NetworkAccessCurrentIPCheck(client_ip_supplier(), True, 4)

    mocker.patch.object(service, "check_current_ip", side_effect=check_current_ip)
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi()

    with (
        app.test_request_context(
            headers={"X-Forwarded-For": "203.0.113.7"},
            environ_base={"REMOTE_ADDR": "172.18.0.3"},
        ),
        _application_services(account_application_services),
        patch(
            "controllers.console.workspace.network_access_group.resolve_network_access_client_ip",
            return_value="203.0.113.7",
        ) as resolve_client_ip,
    ):
        result = unwrap(api.get)(api, request_context=_request_context(), group_id=UUID(GROUP_ID))
        response = app.process_response(app.make_response(result))

    assert result == {"client_ip": "203.0.113.7", "allowed": True, "policy_version": 4}
    assert response.headers["Cache-Control"] == "no-store"
    assert resolve_client_ip.call_args.args[1] == "172.18.0.0/16"


def test_current_ip_check_maps_unavailable_client_ip_to_503(
    account_application_services: ApplicationServices, mocker: MockerFixture, config_overrides: Callable[..., None]
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    config_overrides(NETWORK_ACCESS_TRUSTED_PROXY_CIDRS="172.18.0.0/16")
    mocker.patch.object(
        service,
        "check_current_ip",
        side_effect=lambda _context, *, group_id, client_ip_supplier: (
            client_ip_supplier() if group_id == GROUP_ID else None
        ),
    )
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi()

    with (
        app.test_request_context(environ_base={"REMOTE_ADDR": "172.18.0.3"}),
        _application_services(account_application_services),
        patch(
            "controllers.console.workspace.network_access_group.resolve_network_access_client_ip",
            side_effect=NetworkAccessClientIPUnavailableError,
        ),
        pytest.raises(ServiceUnavailable, match="Current client IP is unavailable"),
    ):
        unwrap(api.get)(api, request_context=_request_context(), group_id=UUID(GROUP_ID))


def test_current_ip_check_fails_closed_when_trusted_proxy_config_is_empty(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    config_overrides(NETWORK_ACCESS_TRUSTED_PROXY_CIDRS="")
    mocker.patch.object(
        service,
        "check_current_ip",
        side_effect=lambda _context, *, group_id, client_ip_supplier: (
            client_ip_supplier() if group_id == GROUP_ID else None
        ),
    )
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPCheckApi()

    with (
        app.test_request_context(environ_base={"REMOTE_ADDR": "172.18.0.3"}),
        _application_services(account_application_services),
        patch(
            "controllers.console.workspace.network_access_group.resolve_network_access_client_ip"
        ) as resolve_client_ip,
        pytest.raises(ServiceUnavailable, match="Current client IP is unavailable"),
    ):
        unwrap(api.get)(api, request_context=_request_context(), group_id=UUID(GROUP_ID))

    resolve_client_ip.assert_not_called()


def test_group_response_rejects_enforcing_count_greater_than_used_by_count(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    service = account_application_services.network_access_groups
    group = replace(_group_payload(app_ids=[APP_ID]), enforcing_count=2)
    mocker.patch.object(service, "list_groups", return_value=NetworkAccessGroupList(TENANT_ID, True, (group,)))

    with _application_services(account_application_services), pytest.raises(BadGateway, match="Invalid response"):
        unwrap(CurrentWorkspaceNetworkAccessGroupsApi().get)(
            CurrentWorkspaceNetworkAccessGroupsApi(),
            request_context=_request_context(),
        )


@pytest.mark.parametrize(
    ("peer", "forwarded", "expected"),
    [
        ("172.18.0.3", "203.0.113.7", "203.0.113.7"),
        ("172.18.0.3", "2001:db8::42", "2001:db8::42"),
        ("172.18.0.3", "::ffff:203.0.113.7", "203.0.113.7"),
        ("203.0.113.7", "192.0.2.1", "203.0.113.7"),
        ("172.18.0.3", "192.0.2.1, 203.0.113.7, 172.18.0.4", "203.0.113.7"),
    ],
    ids=["ipv4", "ipv6", "mapped-ipv6", "untrusted-peer-spoof", "trusted-proxy-appended-peer"],
)
def test_current_ip_read_uses_trusted_resolver_and_ignores_client_supplied_ip(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
    peer: str,
    forwarded: str,
    expected: str,
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    mock_get_group = mocker.patch.object(service, "get_group")
    config_overrides(NETWORK_ACCESS_TRUSTED_PROXY_CIDRS="172.18.0.0/16")
    mock_get_current_ip = mocker.patch.object(
        service, "get_current_ip", side_effect=lambda _context, *, client_ip_supplier: client_ip_supplier()
    )
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPApi()

    with (
        app.test_request_context(
            "/workspaces/current/network-access-groups/current-ip?client_ip=192.0.2.1&group_id=ignored",
            headers={
                "X-Forwarded-For": forwarded,
                "CF-Connecting-IP": "192.0.2.1",
                "X-Real-IP": "192.0.2.1",
                "Forwarded": "for=192.0.2.1",
            },
            json={"client_ip": "192.0.2.1"},
            environ_base={"REMOTE_ADDR": peer},
        ),
        _application_services(account_application_services),
    ):
        result = unwrap(api.get)(api, request_context=_request_context())
        response = app.process_response(app.make_response(result))

    assert result == {"client_ip": expected}
    assert response.headers["Cache-Control"] == "no-store"
    assert mock_get_current_ip.call_args.args == (_request_context(),)
    assert set(mock_get_current_ip.call_args.kwargs) == {"client_ip_supplier"}
    mock_get_group.assert_not_called()


@pytest.mark.parametrize(
    ("trusted_proxies", "forwarded"),
    [
        ("", "203.0.113.7"),
        ("not-a-cidr", "203.0.113.7"),
        ("172.18.0.0/16", None),
        ("172.18.0.0/16", "malformed"),
        ("172.18.0.0/16", "172.18.0.4"),
    ],
    ids=["missing-proxy-config", "invalid-proxy-config", "missing-xff", "invalid-xff", "all-trusted-hops"],
)
def test_current_ip_read_fails_closed_with_no_store_on_503(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
    trusted_proxies: str,
    forwarded: str | None,
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    config_overrides(NETWORK_ACCESS_TRUSTED_PROXY_CIDRS=trusted_proxies)
    mocker.patch.object(
        service, "get_current_ip", side_effect=lambda _context, *, client_ip_supplier: client_ip_supplier()
    )
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPApi()

    with (
        app.test_request_context(
            headers={"X-Forwarded-For": forwarded} if forwarded is not None else {},
            environ_base={"REMOTE_ADDR": "172.18.0.3"},
        ),
        _application_services(account_application_services),
    ):
        with pytest.raises(ServiceUnavailable, match="Current client IP is unavailable") as exc_info:
            unwrap(api.get)(api, request_context=_request_context())
        response = app.process_response(app.make_response(exc_info.value.get_response()))

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"


def test_current_ip_read_maps_role_denial_without_resolving_ip(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    mocker.patch.object(service, "get_current_ip", side_effect=NetworkAccessGroupAccessDeniedError)
    api = CurrentWorkspaceNetworkAccessGroupCurrentIPApi()

    with (
        app.test_request_context(),
        _application_services(account_application_services),
        patch(
            "controllers.console.workspace.network_access_group.resolve_network_access_client_ip"
        ) as resolve_client_ip,
    ):
        with pytest.raises(console_errors.NetworkAccessRoleDeniedError, match="workspace role") as exc_info:
            unwrap(api.get)(api, request_context=_request_context())
        response = app.process_response(app.make_response(exc_info.value.get_response()))

    resolve_client_ip.assert_not_called()
    assert response.status_code == 403
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
def test_current_ip_read_is_cloud_only(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    mock_get_current_ip = mocker.patch.object(service, "get_current_ip")
    config_overrides(DEPLOYMENT_EDITION=edition, LOGIN_DISABLED=False)
    account = Account(name="Policy editor", email="editor@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID

    with (
        app.test_request_context(),
        _application_services(account_application_services),
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        patch("libs.login._resolve_current_user", return_value=account),
        patch("libs.login.check_csrf_token") as csrf_check,
        patch(
            "controllers.console.wraps.current_account_with_tenant", return_value=AccountWithTenant(account, TENANT_ID)
        ),
        pytest.raises(NotFound),
    ):
        CurrentWorkspaceNetworkAccessGroupCurrentIPApi().get()

    csrf_check.assert_called_once()
    mock_get_current_ip.assert_not_called()


def test_current_ip_read_requires_authenticated_account(
    account_application_services: ApplicationServices, mocker: MockerFixture, config_overrides: Callable[..., None]
) -> None:
    app = Flask(__name__)
    service = account_application_services.network_access_groups
    mock_get_current_ip = mocker.patch.object(service, "get_current_ip")
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=False)
    login_manager = DifyLoginManager()
    login_manager.unauthorized_handler(lambda: Response(status=401))

    with (
        app.test_request_context(),
        _application_services(account_application_services),
        patch("libs.login._resolve_current_user", return_value=None),
        patch("libs.login._get_login_manager", return_value=login_manager),
    ):
        response = CurrentWorkspaceNetworkAccessGroupCurrentIPApi().get()

    assert isinstance(response, Response)
    assert response.status_code == 401
    mock_get_current_ip.assert_not_called()


def test_current_ip_read_response_schema_exposes_only_client_ip() -> None:
    schema = NetworkAccessGroupCurrentIPResponse.model_json_schema(mode="serialization")

    assert schema["required"] == ["client_ip"]
    assert set(schema["properties"]) == {"client_ip"}
    assert schema["properties"]["client_ip"]["type"] == "string"


@pytest.mark.parametrize("group_field", ["group_id", "groupId"])
@pytest.mark.parametrize("stale_only", [False, True])
def test_typed_gateway_service_controller_pipeline_preserves_binding_configuration(
    account_application_services: ApplicationServices, group_field: str, stale_only: bool
) -> None:
    wire = {
        "tenantId": TENANT_ID,
        "appId": APP_ID,
        "entitled": True,
        "effectiveEnabled": True,
        "binding": {
            "id": BINDING_ID,
            "tenantId": TENANT_ID,
            "appId": APP_ID,
            "enabled": True,
            group_field: GROUP_ID,
            "accessPoints": ["future_scope"] if stale_only else ["webapp"],
            "version": "3",
            "updatedByAccountId": "",
            "createdAt": "2026-08-21T00:00:00Z",
            "updatedAt": "2026-08-21T00:00:00Z",
        },
    }
    response = _typed_binding_http_response(account_application_services, wire)
    assert response.status_code == 200
    body = response.get_json()
    assert body["binding"]["enabled"] is True
    assert body["binding"]["group_id"] == GROUP_ID
    assert body["binding"]["version"] == 3
    assert body["binding"]["access_points"] == ([] if stale_only else ["webapp"])
    assert body["effective_enabled"] is not stale_only
    assert wire["binding"]["accessPoints"] == (["future_scope"] if stale_only else ["webapp"])


def test_malformed_upstream_response_maps_to_http_502_before_business_truthiness(
    account_application_services: ApplicationServices,
) -> None:
    response = _typed_binding_http_response(
        account_application_services,
        {
            "tenantId": TENANT_ID,
            "appId": APP_ID,
            "entitled": "maybe",
            "binding": None,
            "effectiveEnabled": False,
        },
    )
    assert response.status_code == 502


def _typed_binding_http_response(services: ApplicationServices, wire: Mapping[str, object]) -> TestResponse:
    app = Flask(__name__)
    app.testing = True
    apps = SQLAlchemyNetworkAccessGroupAppRepository(session_factory=sessionmaker())
    memberships = WorkspaceRepository(session_factory=sessionmaker())
    entitlement = BillingNetworkAccessGroupEntitlementGateway()
    with (
        httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=wire))) as client,
        patch.object(transport, "_http_client", client),
        config_overrides_context(NETWORK_ACCESS_API_URL="https://test.invalid"),
    ):
        gateway = NetworkAccessGroupGateway()
        service = NetworkAccessGroupService(
            control_plane=gateway,
            apps=apps,
            memberships=memberships,
            entitlement=entitlement,
            rbac_enabled=lambda: False,
        )
        api = AppNetworkAccessGroupApi()

        @app.get("/binding")
        def binding() -> dict[str, object]:
            return unwrap(api.get)(api, request_context=_request_context(), app_id=UUID(APP_ID))

        with (
            _application_services(replace(services, network_access_groups=service)),
            patch.object(
                apps,
                "get_manageable_app",
                return_value=NetworkAccessGroupAppRecord(APP_ID, "workflow", "Test", None, None, None),
            ),
            patch.object(memberships, "get_account_role", return_value="owner"),
            patch.object(entitlement, "is_paid_plan", return_value=True),
        ):
            return app.test_client().get("/binding")


def _typed_status_http_response(
    services: ApplicationServices,
    wire: Mapping[str, object],
    *,
    role: str | None = "normal",
    app_mode: str = "workflow",
    paid: bool = True,
    upstream_status: int = 200,
) -> tuple[TestResponse, list[httpx.Request]]:
    app = Flask(__name__)
    app.testing = True
    apps = SQLAlchemyNetworkAccessGroupAppRepository(session_factory=sessionmaker())
    memberships = WorkspaceRepository(session_factory=sessionmaker())
    entitlement = BillingNetworkAccessGroupEntitlementGateway()
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path != f"/tenants/{TENANT_ID}/apps/{APP_ID}/network-access-group/status":
            return httpx.Response(403, json={"reason": "FORBIDDEN"})
        return httpx.Response(upstream_status, json=wire)

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as client,
        patch.object(transport, "_http_client", client),
        config_overrides_context(NETWORK_ACCESS_API_URL="https://test.invalid", BILLING_API_SECRET_KEY="synthetic"),
    ):
        gateway = NetworkAccessGroupGateway()
        service = NetworkAccessGroupService(
            control_plane=gateway,
            apps=apps,
            memberships=memberships,
            entitlement=entitlement,
            rbac_enabled=lambda: False,
        )
        api = AppNetworkAccessGroupStatusApi()

        @app.get("/status")
        def status() -> dict[str, object]:
            return unwrap(api.get)(api, request_context=_request_context(), app_id=UUID(APP_ID))

        with (
            _application_services(replace(services, network_access_groups=service)),
            patch.object(
                apps,
                "get_manageable_app",
                return_value=NetworkAccessGroupAppRecord(APP_ID, app_mode, "Test", None, None, None),
            ),
            patch.object(memberships, "get_account_role", return_value=role),
            patch.object(entitlement, "is_paid_plan", return_value=paid),
        ):
            return app.test_client().get("/status"), requests
