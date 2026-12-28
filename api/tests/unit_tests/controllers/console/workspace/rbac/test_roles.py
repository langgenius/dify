"""RBAC transport tests use real services, SQLite and an explicit Enterprise transport fake."""

import inspect
from collections.abc import Callable
from typing import Protocol, runtime_checkable
from uuid import UUID

import pytest
from flask import Flask
from flask_restx import Resource
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden, ServiceUnavailable

from controllers.common.errors import InvalidArgumentError
from controllers.common.rbac import rbac_language
from controllers.console import flask_admission, wraps
from controllers.console.error import PaidPlanRequiredError
from controllers.console.workspace.rbac import members, policies, resources, roles, schemas
from enums import CloudPlan, DeploymentEdition
from enums.account import TenantAccountRole
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from models.account import Account, AccountStatus, TenantAccountJoin
from services.errors.billing import BillingUpstreamUnavailableError
from services.feature_service import FeatureService
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.model_factories import make_account, make_tenant
from tests.helpers.unit.rbac_fakes import RBACDomain, build_rbac_domain

CONTEXT = RequestContext("request", "trace", "actor", "tenant")
_REAL_GET_WORKSPACE_PLAN = FeatureService.get_workspace_plan


@pytest.fixture
def domain(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
) -> RBACDomain:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, RBAC_ENABLED=True, LOGIN_DISABLED=True)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", lambda _tenant_id: CloudPlan.PROFESSIONAL)
    domain = build_rbac_domain(sqlite_session_factory, monkeypatch)
    for module in (roles, policies, members, resources):
        monkeypatch.setattr(module, "application_services", lambda: domain)
    return domain


class TestPydanticModels:
    """The internal `_…Request` models are the contract between the browser
    and the controllers. We only check non-obvious branches — trivial `str`
    fields are not worth asserting.
    """

    def test_role_upsert_to_mutation_preserves_fields(self) -> None:
        payload = schemas._RoleUpsertRequest.model_validate(
            {
                "name": "Owner",
                "description": "full access",
                "permission_keys": ["workspace.member.manage"],
            }
        )
        mutation = payload.to_mutation()
        assert mutation.description == "full access"
        assert mutation.permission_keys == ["workspace.member.manage"]

    def test_replace_bindings_keeps_role_binding_contract(self) -> None:
        parsed = schemas._ReplaceBindingsRequest.model_validate({"role_ids": None})
        assert parsed.role_ids == []

    def test_replace_member_roles_coerce_null_list(self) -> None:
        parsed = schemas._ReplaceMemberRolesRequest.model_validate({"role_ids": None})
        assert parsed.role_ids == []

    def test_pagination_query_accepts_legacy_inner_names(self) -> None:
        parsed = schemas._PaginationQuery.model_validate({"page_number": 4, "results_per_page": 30, "reverse": False})
        assert parsed.page_number == 4
        assert parsed.results_per_page == 30
        assert parsed.reverse is False


def test_role_query_aliases_and_context_are_forwarded(app: Flask, domain: RBACDomain) -> None:
    domain.transport.response = {"data": []}
    with app.test_request_context("/?page=2&limit=25&reverse=true&include_owner=1&language=ZH"):
        result = inspect.unwrap(roles.RBACRolesApi.get)(roles.RBACRolesApi(), CONTEXT)
    assert result == {"data": [], "pagination": None}
    sent = domain.transport.only_request
    assert (sent.tenant_id, sent.account_id) == ("tenant", "actor")
    assert sent.params == {
        "page_number": 2,
        "results_per_page": 25,
        "reverse": "true",
        "include_owner": 1,
        "language": "zh",
        "billing_enabled": True,
        "dataset_operator_enabled": False,
    }


def test_invalid_pagination_does_not_reach_application(app: Flask, domain: RBACDomain) -> None:
    with app.test_request_context("/?page=0"), pytest.raises(ValidationError):
        inspect.unwrap(roles.RBACRolesApi.get)(roles.RBACRolesApi(), CONTEXT)
    assert not domain.transport.requests


@pytest.mark.parametrize(
    ("member_id", "role_ids", "message"),
    [
        ("missing", ["editor"], "Member not in tenant."),
        ("foreign", ["editor"], "Member not in tenant."),
        ("member", [], "Workspace member role update requires exactly one role."),
        ("member", ["unknown"], ""),
        ("member", ["dataset_operator"], ""),
        ("actor", ["owner"], "Cannot operate self."),
        ("member", ["normal"], "The provided role is already assigned to the member."),
    ],
)
def test_member_role_errors_keep_invalid_param_contract(
    domain: RBACDomain,
    config_overrides: Callable[..., None],
    member_id: str,
    role_ids: list[str],
    message: str,
) -> None:
    config_overrides(RBAC_ENABLED=False, DATASET_OPERATOR_ENABLED=False)
    with domain.sessions.begin() as session:
        session.add(make_tenant(tenant_id="tenant"))
        for account_id in ("actor", "member", "foreign"):
            session.add(make_account(account_id=account_id, email=f"{account_id}@example.com"))
        session.add_all(
            [
                TenantAccountJoin(tenant_id="tenant", account_id="actor", role=TenantAccountRole.OWNER),
                TenantAccountJoin(tenant_id="tenant", account_id="member", role=TenantAccountRole.NORMAL),
            ]
        )
    error_app = Flask(__name__)
    api = ExternalApi(error_app)

    class MemberRoleEndpoint(Resource):
        def put(self, member_id: str) -> dict[str, object]:
            return inspect.unwrap(members.RBACMemberRolesApi.put)(members.RBACMemberRolesApi(), CONTEXT, member_id)

    api.add_resource(MemberRoleEndpoint, "/members/<member_id>/rbac-roles")
    response = error_app.test_client().put(f"/members/{member_id}/rbac-roles", json={"role_ids": role_ids})
    assert response.status_code == 400
    assert response.get_json() == {"code": "invalid_param", "message": message, "status": 400}
    assert not domain.transport.requests


@pytest.mark.parametrize(
    ("member_id", "role", "error"),
    [("actor", "owner", InvalidArgumentError), ("member", "owner", Forbidden), ("owner", "normal", Forbidden)],
)
def test_member_role_endpoint_rejects_privilege_escalation(
    app: Flask,
    domain: RBACDomain,
    config_overrides: Callable[..., None],
    member_id: str,
    role: str,
    error: type[Exception],
) -> None:
    config_overrides(RBAC_ENABLED=False)
    original = {"actor": TenantAccountRole.NORMAL, "owner": TenantAccountRole.OWNER, "member": TenantAccountRole.NORMAL}
    with domain.sessions.begin() as session:
        session.add(make_tenant(tenant_id="tenant"))
        for account_id, assigned_role in original.items():
            session.add(make_account(account_id=account_id, email=f"{account_id}@example.com"))
            session.add(TenantAccountJoin(tenant_id="tenant", account_id=account_id, role=assigned_role))
    with app.test_request_context("/", method="PUT", json={"role_ids": [role]}), pytest.raises(error):
        inspect.unwrap(members.RBACMemberRolesApi.put)(members.RBACMemberRolesApi(), CONTEXT, member_id)
    with domain.sessions() as session:
        assigned = dict(session.execute(select(TenantAccountJoin.account_id, TenantAccountJoin.role)).tuples().all())
    assert assigned == original
    assert not domain.transport.requests


def test_role_copy_normalizes_uuid_and_applies_payload_default(app: Flask, domain: RBACDomain) -> None:
    role_id = UUID("00000000-0000-0000-0000-000000000001")
    domain.transport.response = {"id": "copy", "type": "workspace", "name": "Copy"}
    with app.test_request_context("/", method="POST", json={}):
        result, status = inspect.unwrap(roles.RBACRoleCopyApi.post)(roles.RBACRoleCopyApi(), CONTEXT, role_id)
    assert status == 201
    assert result["id"] == "copy"
    assert domain.transport.only_request.params == {"id": str(role_id)}
    assert domain.transport.only_request.json == {"copy_member": True}


def test_policy_query_and_permissions_keep_resource_selectors(app: Flask, domain: RBACDomain) -> None:
    domain.transport.response = {"data": []}
    with app.test_request_context("/?resource_type=agent&page=3&limit=25&reverse=false"):
        inspect.unwrap(policies.RBACAccessPoliciesApi.get)(policies.RBACAccessPoliciesApi(), CONTEXT)
    assert domain.transport.only_request.params == {
        "resource_type": "agent",
        "page_number": 3,
        "results_per_page": 25,
        "reverse": "false",
    }
    domain.transport.requests.clear()
    domain.transport.response = {"agent": {"default_permission_keys": ["agent.acl.preview"]}}
    with app.test_request_context("/?agent_id=agent-1"):
        result = inspect.unwrap(members.RBACMyPermissionsApi.get)(members.RBACMyPermissionsApi(), CONTEXT)
    assert result["agent"]["default_permission_keys"] == ["agent.acl.preview"]
    assert domain.transport.only_request.params == {"agent_id": "agent-1"}


@pytest.mark.parametrize(
    "controller", [policies.RBACAccessPolicyBindingLockApi, policies.RBACAccessPolicyBindingUnlockApi]
)
def test_policy_binding_state_serialization(
    app: Flask,
    domain: RBACDomain,
    controller: type[policies.RBACAccessPolicyBindingLockApi] | type[policies.RBACAccessPolicyBindingUnlockApi],
) -> None:
    locked = controller is policies.RBACAccessPolicyBindingLockApi
    domain.transport.response = {"binding_id": "binding", "is_locked": locked}
    with app.test_request_context("/", method="PUT"):
        result = inspect.unwrap(controller.put)(controller(), CONTEXT, "binding")
    assert result == {"binding_id": "binding", "is_locked": locked}
    assert domain.transport.only_request.json == {"binding_id": "binding"}


@pytest.mark.parametrize("controller", [roles.RBACRolesApi, policies.RBACAccessPoliciesApi])
def test_role_administration_denied_before_application(
    app: Flask,
    domain: RBACDomain,
    controller: type[roles.RBACRolesApi] | type[policies.RBACAccessPoliciesApi],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = Account(name="User", email="user@example.com", status=AccountStatus.ACTIVE)
    identity = AccountWithTenant(account, "tenant")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    domain.transport.response = {"allowed": False}
    with app.test_request_context("/", method="POST", json={}), pytest.raises(Forbidden):
        controller().post()
    assert domain.transport.only_request.endpoint == "/rbac/check-access"


@pytest.mark.parametrize(("value", "expected"), [(" EN ", "en"), ("ja", "ja"), ("zh", "zh"), ("fr", None), ("", None)])
def test_language_normalization_is_owned_by_transport(app: Flask, value: str, expected: str | None) -> None:
    with app.test_request_context(query_string={"language": value}):
        assert rbac_language() == expected


@runtime_checkable
class _PutResource(Protocol):
    def put(self, **kwargs: object) -> object: ...


@runtime_checkable
class _DeleteResource(Protocol):
    def delete(self, **kwargs: object) -> object: ...


def _invoke_put(resource_cls: type[Resource], **kwargs: object) -> object:
    instance = resource_cls()
    assert isinstance(instance, _PutResource)
    return instance.put(**kwargs)


def _invoke_delete(resource_cls: type[Resource], **kwargs: object) -> object:
    instance = resource_cls()
    assert isinstance(instance, _DeleteResource)
    return instance.delete(**kwargs)


def _build_rbac_mutation_invocations() -> list[tuple[str, str, Callable[[], object]]]:
    item_id = UUID("00000000-0000-0000-0000-000000000001")
    invocations: list[tuple[str, str, Callable[[], object]]] = [
        ("roles-create", "POST", lambda: roles.RBACRolesApi().post()),
        ("roles-update", "PUT", lambda: roles.RBACRoleItemApi().put(role_id=item_id)),
        ("roles-delete", "DELETE", lambda: roles.RBACRoleItemApi().delete(role_id=item_id)),
        ("roles-copy", "POST", lambda: roles.RBACRoleCopyApi().post(role_id=item_id)),
        ("policies-create", "POST", lambda: policies.RBACAccessPoliciesApi().post()),
        ("policies-update", "PUT", lambda: policies.RBACAccessPolicyItemApi().put(policy_id=item_id)),
        ("policies-delete", "DELETE", lambda: policies.RBACAccessPolicyItemApi().delete(policy_id=item_id)),
        ("policies-copy", "POST", lambda: policies.RBACAccessPolicyCopyApi().post(policy_id=item_id)),
        ("binding-lock", "PUT", lambda: policies.RBACAccessPolicyBindingLockApi().put(binding_id=item_id)),
        ("binding-unlock", "PUT", lambda: policies.RBACAccessPolicyBindingUnlockApi().put(binding_id=item_id)),
        ("member-roles-replace", "PUT", lambda: members.RBACMemberRolesApi().put(member_id=item_id)),
    ]
    for kind in (
        rbac_contracts.RBACResourceType.APP,
        rbac_contracts.RBACResourceType.DATASET,
        rbac_contracts.RBACResourceType.AGENT,
    ):
        apis = resources._RESOURCE_ACCESS_APIS[kind]
        id_param = kind.route.id_param
        invocations.extend(
            [
                (
                    f"{kind.value}-whitelist",
                    "PUT",
                    lambda apis=apis, id_param=id_param: _invoke_put(apis.whitelist, **{id_param: item_id}),
                ),
                (
                    f"{kind.value}-user-policy",
                    "PUT",
                    lambda apis=apis, id_param=id_param: _invoke_put(
                        apis.user_access_policy_assignment,
                        target_account_id=item_id,
                        **{id_param: item_id},
                    ),
                ),
                (
                    f"{kind.value}-member-bindings-delete",
                    "DELETE",
                    lambda apis=apis, id_param=id_param: _invoke_delete(
                        apis.member_bindings,
                        policy_id=str(item_id),
                        **{id_param: item_id},
                    ),
                ),
                (
                    f"{kind.value}-workspace-bindings",
                    "PUT",
                    lambda apis=apis: _invoke_put(apis.workspace_bindings, policy_id=item_id),
                ),
            ]
        )
    return invocations


def _stub_authenticated_rbac_actor(monkeypatch: pytest.MonkeyPatch, domain: RBACDomain) -> None:
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    identity = AccountWithTenant(account, "tenant")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    domain.transport.responses["/rbac/check-access"] = {"allowed": True}


@pytest.mark.parametrize(
    ("name", "method", "invoke"),
    _build_rbac_mutation_invocations(),
    ids=[entry[0] for entry in _build_rbac_mutation_invocations()],
)
# spec: workspace-rbac/cloud-sandbox-rejects-rbac-management-mutations-while-allowing-reads
def test_cloud_sandbox_rejects_every_rbac_mutation_before_mutating_state(
    app: Flask,
    domain: RBACDomain,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    method: str,
    invoke: Callable[[], object],
) -> None:
    _stub_authenticated_rbac_actor(monkeypatch, domain)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", lambda _tenant_id: CloudPlan.SANDBOX)

    with app.test_request_context("/", method=method, json={}), pytest.raises(PaidPlanRequiredError):
        invoke()

    mutation_requests = [req for req in domain.transport.requests if req.endpoint != "/rbac/check-access"]
    assert mutation_requests == [], f"{name} reached downstream RBAC transport on Cloud Sandbox"


# spec: workspace-rbac/cloud-sandbox-rejects-rbac-management-mutations-while-allowing-reads
def test_cloud_sandbox_allows_rbac_reads_and_paid_or_enterprise_allows_mutations(
    app: Flask,
    domain: RBACDomain,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_authenticated_rbac_actor(monkeypatch, domain)
    monkeypatch.setattr(FeatureService, "get_workspace_plan", lambda _tenant_id: CloudPlan.SANDBOX)
    empty_items: list[JsonValue] = []
    domain.transport.responses["/rbac/roles"] = {"data": empty_items}
    domain.transport.responses["/rbac/access-policies"] = {"data": empty_items}
    domain.transport.responses["/rbac/my-permissions"] = {"workspace": {"permission_keys": empty_items}}

    with app.test_request_context("/"):
        assert roles.RBACRolesApi().get() == {"data": [], "pagination": None}
        assert policies.RBACAccessPoliciesApi().get() == {"data": [], "pagination": None}
        my_permissions: object = members.RBACMyPermissionsApi().get()
        assert isinstance(my_permissions, dict)
        assert my_permissions["workspace"]["permission_keys"] == []

    domain.transport.requests.clear()
    domain.transport.responses["/rbac/roles"] = {"id": "role-paid", "type": "workspace", "name": "Paid Role"}
    monkeypatch.setattr(FeatureService, "get_workspace_plan", lambda _tenant_id: CloudPlan.PROFESSIONAL)
    with app.test_request_context("/", method="POST", json={"name": "Paid Role"}):
        created_response: object = roles.RBACRolesApi().post()
    assert isinstance(created_response, tuple)
    created, status = created_response
    assert status == 201
    assert isinstance(created, dict)
    assert created["id"] == "role-paid"

    domain.transport.requests.clear()
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, RBAC_ENABLED=True, LOGIN_DISABLED=True)
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    monkeypatch.setattr(
        "services.feature_service.BillingService.get_info",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Enterprise must not consult billing")),
    )
    monkeypatch.setattr(FeatureService, "get_workspace_plan", _REAL_GET_WORKSPACE_PLAN)
    with app.test_request_context("/", method="POST", json={"name": "Enterprise Role"}):
        created_ee_response: object = roles.RBACRolesApi().post()
    assert isinstance(created_ee_response, tuple)
    created_ee, status_ee = created_ee_response
    assert status_ee == 201
    assert isinstance(created_ee, dict)
    assert created_ee["id"] == "role-paid"


def test_cloud_sandbox_member_roles_preserves_legacy_mode_when_rbac_disabled(
    app: Flask,
    domain: RBACDomain,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, RBAC_ENABLED=False, LOGIN_DISABLED=True)
    with domain.sessions.begin() as session:
        session.add(make_tenant(tenant_id="tenant"))
        session.add(make_account(account_id="actor", email="actor@example.com"))
        session.add(make_account(account_id="member", email="member@example.com"))
        session.add_all(
            [
                TenantAccountJoin(tenant_id="tenant", account_id="actor", role=TenantAccountRole.OWNER),
                TenantAccountJoin(tenant_id="tenant", account_id="member", role=TenantAccountRole.NORMAL),
            ]
        )
    owner = Account(name="Owner", email="actor@example.com", status=AccountStatus.ACTIVE)
    owner.id = "actor"
    identity = AccountWithTenant(owner, "tenant")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(
        FeatureService,
        "get_workspace_plan",
        lambda _tenant_id: (_ for _ in ()).throw(AssertionError("billing must not be queried when RBAC is disabled")),
    )

    with app.test_request_context("/", method="PUT", json={"role_ids": ["editor"]}):
        result: object = members.RBACMemberRolesApi().put(member_id="member")
    assert isinstance(result, dict)
    assert result["account_id"] == "member"
    assert [role["role_tag"] for role in result["roles"]] == ["editor"]


# spec: workspace-rbac/cloud-billing-entitlement-failure-fails-closed-on-rbac-management-mutations
def test_cloud_billing_entitlement_failure_fails_closed_on_rbac_mutation(
    app: Flask,
    domain: RBACDomain,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_authenticated_rbac_actor(monkeypatch, domain)
    monkeypatch.setattr(
        FeatureService,
        "get_workspace_plan",
        lambda _tenant_id: (_ for _ in ()).throw(BillingUpstreamUnavailableError("billing unavailable")),
    )

    with app.test_request_context("/", method="POST", json={"name": "Blocked"}), pytest.raises(ServiceUnavailable):
        roles.RBACRolesApi().post()

    mutation_requests = [req for req in domain.transport.requests if req.endpoint != "/rbac/check-access"]
    assert mutation_requests == []
