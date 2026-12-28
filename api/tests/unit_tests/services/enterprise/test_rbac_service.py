"""Unit tests for services.enterprise.rbac_service.

The tests replace the Enterprise transport and compare the whole request: method, endpoint, tenant, acting
account, body, query and timeout. Local membership tests live at the application service boundary.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple
from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue

from services.enterprise import rbac_service as svc
from services.enterprise.base import EnterpriseRequest
from services.knowledge_fs import membership_changes
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.rbac_fakes import RBACTransport, RecordedRequest

TIMEOUT = 17
SYNC_ENDPOINT = "/rbac/access-policies/creator-member-bindings"


def _request(
    method: str,
    endpoint: str,
    *,
    tenant_id: str = "tenant-1",
    account_id: str | None = "acct-1",
    json: dict[str, object] | None = None,
    params: dict[str, object] | None = None,
) -> RecordedRequest:
    return RecordedRequest(method, endpoint, tenant_id, account_id, json, params, TIMEOUT)


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> RBACTransport:
    config_overrides(ENTERPRISE_RBAC_REQUEST_TIMEOUT=TIMEOUT)
    transport = RBACTransport()
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
    return transport


type _AccessClient = (
    svc._ResourceAccessClient[rbac_contracts.AppAccessMatrix]
    | svc._ResourceAccessClient[rbac_contracts.DatasetAccessMatrix]
    | svc._ResourceAccessClient[rbac_contracts.AgentAccessMatrix]
)


class _Resource(NamedTuple):
    """One resource type with its own workspace and actor, and the route it must use."""

    access: _AccessClient
    workspace_access: svc._WorkspaceAccessClient
    tenant_id: str
    account_id: str
    resource_id: str
    segment: str
    id_param: str


class _Operation(NamedTuple):
    invoke: Callable[[_Resource], object]
    method: str
    path: str
    sends_resource_id: bool = True
    params: dict[str, object] | None = None
    json: dict[str, object] | None = None


_RESOURCES = {
    "app": _Resource(svc._APP_ACCESS, svc._WORKSPACE_APP_ACCESS, "tenant-a", "acct-a", "res-a", "apps", "app_id"),
    "dataset": _Resource(
        svc._DATASET_ACCESS, svc._WORKSPACE_DATASET_ACCESS, "tenant-d", "acct-d", "res-d", "datasets", "dataset_id"
    ),
    "agent": _Resource(
        svc._AGENT_ACCESS, svc._WORKSPACE_AGENT_ACCESS, "tenant-g", "acct-g", "res-g", "agents", "agent_id"
    ),
}

_OPERATIONS = {
    "whitelist_resources": _Operation(
        lambda r: r.access.whitelist_resources(r.tenant_id, r.account_id),
        "GET",
        "/rbac/{segment}/whitelist/resources",
        sends_resource_id=False,
    ),
    "user_access_policies": _Operation(
        lambda r: r.access.user_access_policies(r.tenant_id, r.account_id, resource_id=r.resource_id),
        "GET",
        "/rbac/{segment}/user-access-policies",
    ),
    "whitelist": _Operation(
        lambda r: r.access.whitelist(r.tenant_id, r.account_id, resource_id=r.resource_id),
        "GET",
        "/rbac/{segment}/whitelist",
    ),
    "whitelist_config": _Operation(
        lambda r: r.access.whitelist_config(r.tenant_id, r.account_id, resource_id=r.resource_id),
        "GET",
        "/rbac/{segment}/whitelist",
    ),
    "legacy_whitelist_config": _Operation(
        lambda r: r.access.legacy_whitelist_config(r.tenant_id, r.account_id, resource_id=r.resource_id),
        "GET",
        "/rbac/{segment}/whitelist",
    ),
    "replace_whitelist": _Operation(
        lambda r: r.access.replace_whitelist(
            r.tenant_id,
            r.account_id,
            resource_id=r.resource_id,
            payload=rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=True),
        ),
        "PUT",
        "/rbac/{segment}/whitelist",
        json={"automatic_include_workspace_members": True},
    ),
    "matrix": _Operation(
        lambda r: r.access.matrix(r.tenant_id, r.account_id, resource_id=r.resource_id),
        "GET",
        "/rbac/{segment}/access-policy",
    ),
    "list_role_bindings": _Operation(
        lambda r: r.access.list_role_bindings(
            r.tenant_id, r.account_id, resource_id=r.resource_id, policy_id="policy-1"
        ),
        "GET",
        "/rbac/{segment}/access-policy/role-bindings",
        params={"policy_id": "policy-1"},
    ),
    "list_member_bindings": _Operation(
        lambda r: r.access.list_member_bindings(
            r.tenant_id, r.account_id, resource_id=r.resource_id, policy_id="policy-1"
        ),
        "GET",
        "/rbac/{segment}/access-policy/member-bindings",
        params={"policy_id": "policy-1"},
    ),
    "workspace.matrix": _Operation(
        lambda r: r.workspace_access.matrix(r.tenant_id, r.account_id),
        "GET",
        "/rbac/workspace/{segment}/access-policy",
        sends_resource_id=False,
    ),
    "workspace.list_role_bindings": _Operation(
        lambda r: r.workspace_access.list_role_bindings(r.tenant_id, r.account_id, "policy-1"),
        "GET",
        "/rbac/workspace/{segment}/access-policy/role-bindings",
        sends_resource_id=False,
        params={"policy_id": "policy-1"},
    ),
    "workspace.list_member_bindings": _Operation(
        lambda r: r.workspace_access.list_member_bindings(r.tenant_id, r.account_id, "policy-1"),
        "GET",
        "/rbac/workspace/{segment}/access-policy/member-bindings",
        sends_resource_id=False,
        params={"policy_id": "policy-1"},
    ),
    "workspace.replace_bindings": _Operation(
        lambda r: r.workspace_access.replace_bindings(
            r.tenant_id,
            r.account_id,
            "policy-1",
            rbac_contracts.ReplaceBindings(role_ids=["workspace.editor"], account_ids=["acct-2"]),
        ),
        "PUT",
        "/rbac/workspace/{segment}/access-policy/bindings",
        sends_resource_id=False,
        params={"policy_id": "policy-1"},
        json={"role_ids": ["workspace.editor"], "account_ids": ["acct-2"]},
    ),
}


@pytest.mark.parametrize("resource", _RESOURCES.values(), ids=_RESOURCES.keys())
class TestResourceRequests:
    @pytest.mark.parametrize("operation", _OPERATIONS.values(), ids=_OPERATIONS.keys())
    def test_operation_sends_the_resource_type_route(
        self, transport: RBACTransport, resource: _Resource, operation: _Operation
    ) -> None:
        transport.response = {"automatic_include_workspace_members": True}

        operation.invoke(resource)

        params: dict[str, object] = {resource.id_param: resource.resource_id} if operation.sends_resource_id else {}
        params |= operation.params or {}
        assert transport.only_request == _request(
            operation.method,
            operation.path.format(segment=resource.segment),
            tenant_id=resource.tenant_id,
            account_id=resource.account_id,
            json=operation.json,
            params=params or None,
        )

    @pytest.mark.parametrize("account_ids", [["acct-2", "acct-3"], ["acct-2"]])
    def test_delete_member_bindings(
        self, transport: RBACTransport, resource: _Resource, account_ids: list[str]
    ) -> None:
        resource.access.delete_member_bindings(
            resource.tenant_id,
            resource.account_id,
            resource.resource_id,
            "policy-1",
            rbac_contracts.DeleteMemberBindings(account_ids=list(account_ids)),
        )

        assert transport.only_request == _request(
            "DELETE",
            f"/rbac/{resource.segment}/access-policy/member-bindings",
            tenant_id=resource.tenant_id,
            account_id=resource.account_id,
            json={"account_ids": account_ids},
            params={resource.id_param: resource.resource_id, "policy_id": "policy-1"},
        )


class TestCatalog:
    def test_workspace_catalog(self, transport: RBACTransport) -> None:
        transport.response = {"groups": [{"group_key": "workspace", "group_name": "工作空间", "permissions": []}]}

        out = svc.RBACService.Catalog.workspace("tenant-1", account_id="acct-1")

        assert transport.only_request == _request("GET", "/rbac/role-permissions/catalog")
        assert out.groups == [rbac_contracts.PermissionCatalogGroup(group_key="workspace", group_name="工作空间")]

    @pytest.mark.parametrize("billing_enabled", [False, True])
    def test_workspace_catalog_forwards_billing_enabled(self, transport: RBACTransport, billing_enabled: bool) -> None:
        transport.response = {"groups": []}

        assert (
            svc.RBACService.Catalog.workspace("tenant-1", account_id="acct-1", billing_enabled=billing_enabled).groups
            == []
        )

        assert transport.only_request == _request(
            "GET", "/rbac/role-permissions/catalog", params={"billing_enabled": billing_enabled}
        )

    @pytest.mark.parametrize(
        ("get_catalog", "resource_type", "account_id"),
        [
            (lambda: svc.RBACService.Catalog.app("tenant-1"), "app", None),
            (lambda: svc.RBACService.Catalog.dataset("tenant-1"), "dataset", None),
            (lambda: svc.RBACService.Catalog.agent("tenant-1", account_id="acct-1"), "agent", "acct-1"),
        ],
        ids=["app", "dataset", "agent"],
    )
    def test_resource_catalog(
        self,
        transport: RBACTransport,
        get_catalog: Callable[[], rbac_contracts.PermissionCatalogResponse],
        resource_type: str,
        account_id: str | None,
    ) -> None:
        transport.response = {"groups": []}

        assert get_catalog().groups == []

        assert transport.only_request == _request(
            "GET", f"/rbac/role-permissions/catalog/{resource_type}", account_id=account_id
        )


class TestRoles:
    def test_list_forwards_pagination_options(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "id": "role-1",
                    "tenant_id": "tenant-1",
                    "type": "workspace",
                    "category": "global_custom",
                    "name": "Owner",
                    "permission_keys": ["workspace.member.manage"],
                }
            ],
            "pagination": {"total_count": 51, "per_page": 50, "current_page": 2, "total_pages": 3},
        }

        out = svc.RBACService.Roles.list(
            "tenant-1",
            "acct-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=50, reverse=True),
        )

        assert transport.only_request == _request(
            "GET",
            "/rbac/roles",
            params={
                "dataset_operator_enabled": False,
                "page_number": 2,
                "results_per_page": 50,
                "reverse": "true",
            },
        )
        assert out.data[0].permission_keys == ["workspace.member.manage"]
        assert out.pagination == rbac_contracts.Pagination(total_count=51, per_page=50, current_page=2, total_pages=3)

    def test_list_without_options_coerces_null_permission_keys(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [{"id": "role-1", "type": "workspace", "name": "Owner", "permission_keys": None}],
            "pagination": None,
        }

        out = svc.RBACService.Roles.list("tenant-1")

        assert transport.only_request == _request(
            "GET", "/rbac/roles", account_id=None, params={"dataset_operator_enabled": False}
        )
        assert out.data[0].permission_keys == []
        assert out.pagination is None

    @pytest.mark.parametrize("dataset_operator_enabled", [False, True])
    def test_list_forwards_include_owner(
        self, transport: RBACTransport, config_overrides: Callable[..., None], dataset_operator_enabled: bool
    ) -> None:
        config_overrides(DATASET_OPERATOR_ENABLED=dataset_operator_enabled)
        transport.response = {"data": [], "pagination": None}

        assert svc.RBACService.Roles.list("tenant-1", include_owner=1).data == []

        assert transport.only_request == _request(
            "GET",
            "/rbac/roles",
            account_id=None,
            params={"dataset_operator_enabled": dataset_operator_enabled, "include_owner": 1},
        )

    def test_get_passes_id_query_param(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}

        out = svc.RBACService.Roles.get("tenant-1", "acct-1", "role-1")

        assert out == rbac_contracts.RBACRole(id="role-1", type="workspace", name="Owner")
        assert transport.only_request == _request(
            "GET", "/rbac/roles/item", params={"billing_enabled": True, "id": "role-1"}
        )

    def test_members_forwards_role_id_and_pagination(self, transport: RBACTransport) -> None:
        transport.response = {
            "role_id": "role-1",
            "data": [{"account_id": "acct-2", "account_name": "Alice"}],
            "pagination": {"total_count": 1, "per_page": 20, "current_page": 1, "total_pages": 1},
        }

        out = svc.RBACService.Roles.members(
            "tenant-1",
            "acct-1",
            "role-1",
            options=rbac_contracts.ListOption(page_number=1, results_per_page=20),
        )

        assert transport.only_request == _request(
            "GET", "/rbac/roles/members", params={"page_number": 1, "results_per_page": 20, "role_id": "role-1"}
        )
        assert out.data == [rbac_contracts.RBACRoleAccount(account_id="acct-2", account_name="Alice")]
        assert out.pagination == rbac_contracts.Pagination(total_count=1, per_page=20, current_page=1, total_pages=1)

    def test_create_sends_body(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}
        payload = rbac_contracts.RoleMutation(
            name="Owner", description="full access", permission_keys=["workspace.member.manage"]
        )

        out = svc.RBACService.Roles.create("tenant-1", "acct-1", payload)

        assert out == rbac_contracts.RBACRole(id="role-1", type="workspace", name="Owner")
        assert transport.only_request == _request(
            "POST",
            "/rbac/roles",
            json={
                "name": "Owner",
                "description": "full access",
                "permission_keys": ["workspace.member.manage"],
                "type": "workspace",
            },
        )

    def test_update_sends_id_param_and_body(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}
        payload = rbac_contracts.RoleMutation(name="Owner", permission_keys=["x"])

        out = svc.RBACService.Roles.update("tenant-1", "acct-1", "role-1", payload)

        assert out == rbac_contracts.RBACRole(id="role-1", type="workspace", name="Owner")
        assert transport.only_request == _request(
            "PUT",
            "/rbac/roles/item",
            params={"id": "role-1"},
            json={"name": "Owner", "description": "", "permission_keys": ["x"], "type": "workspace"},
        )

    def test_delete_uses_delete_method(self, transport: RBACTransport) -> None:
        transport.response = {"message": "success"}

        svc.RBACService.Roles.delete("tenant-1", None, "role-1")

        assert transport.only_request == _request(
            "DELETE", "/rbac/roles/item", account_id=None, params={"id": "role-1"}
        )

    def test_copy_sends_post_with_id_param(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1-copy", "type": "workspace", "name": "Owner copy"}

        out = svc.RBACService.Roles.copy("tenant-1", "acct-1", "role-1")

        assert out == rbac_contracts.RBACRole(id="role-1-copy", type="workspace", name="Owner copy")
        assert transport.only_request == _request(
            "POST", "/rbac/roles/copy", params={"id": "role-1"}, json={"copy_member": True}
        )


class TestAccessPolicyBindings:
    @pytest.mark.parametrize(
        ("change_lock", "action", "is_locked"),
        [
            (svc.RBACService.AccessPolicyBindings.lock, "lock", True),
            (svc.RBACService.AccessPolicyBindings.unlock, "unlock", False),
        ],
        ids=["lock", "unlock"],
    )
    def test_lock_change_sends_put_with_binding_id(
        self,
        transport: RBACTransport,
        change_lock: Callable[[str, str | None, str], rbac_contracts.AccessPolicyBindingState],
        action: str,
        is_locked: bool,
    ) -> None:
        transport.response = {"binding_id": "binding-1", "is_locked": is_locked}

        out = change_lock("tenant-1", "acct-1", "binding-1")

        assert transport.only_request == _request(
            "PUT", f"/rbac/access-policy-bindings/{action}", json={"binding_id": "binding-1"}
        )
        assert out == rbac_contracts.AccessPolicyBindingState(binding_id="binding-1", is_locked=is_locked)


class TestAccessPolicies:
    def test_list_filters_by_resource_type(self, transport: RBACTransport) -> None:
        transport.response = {"data": [], "pagination": None}

        out = svc.RBACService.AccessPolicies.list(
            "tenant-1",
            "acct-1",
            resource_type=rbac_contracts.RBACResourceType.APP,
            options=rbac_contracts.ListOption(page_number=1),
        )

        assert out.data == []
        assert transport.only_request == _request(
            "GET", "/rbac/access-policies", params={"page_number": 1, "resource_type": "app"}
        )

    def test_copy_sends_post_with_id_param(self, transport: RBACTransport) -> None:
        transport.response = {"id": "policy-1-copy", "resource_type": "app", "name": "Full access copy"}

        out = svc.RBACService.AccessPolicies.copy("tenant-1", "acct-1", "policy-1")

        assert out == rbac_contracts.AccessPolicy(id="policy-1-copy", resource_type="app", name="Full access copy")
        assert transport.only_request == _request("POST", "/rbac/access-policies/copy", params={"id": "policy-1"})

    def test_create_serialises_resource_type_enum(self, transport: RBACTransport) -> None:
        transport.response = {"id": "policy-1", "resource_type": "dataset", "name": "KB only"}
        payload = rbac_contracts.AccessPolicyCreate(
            name="KB only",
            resource_type=rbac_contracts.RBACResourceType.DATASET,
            permission_keys=["dataset.acl.readonly"],
        )

        out = svc.RBACService.AccessPolicies.create("tenant-1", "acct-1", payload)

        assert out == rbac_contracts.AccessPolicy(id="policy-1", resource_type="dataset", name="KB only")
        assert transport.only_request == _request(
            "POST",
            "/rbac/access-policies",
            json={
                "name": "KB only",
                "resource_type": "dataset",
                "description": "",
                "permission_keys": ["dataset.acl.readonly"],
            },
        )


class TestResourceAccess:
    def test_resource_whitelist_configs_batch_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "resource_type": "app",
                    "resource_id": "app-1",
                    "scope": "all",
                    "automatic_include_workspace_members": True,
                    "account_ids": ["acct-1"],
                },
                {
                    "resource_type": "dataset",
                    "resource_id": "dataset-1",
                    "scope": "specific",
                    "automatic_include_workspace_members": False,
                    "account_ids": None,
                },
            ]
        }

        out = svc.RBACService.ResourceWhitelistConfigs.batch_get(
            "tenant-1",
            "acct-actor",
            [
                rbac_contracts.ResourceWhitelistConfigResource(
                    resource_type=rbac_contracts.RBACResourceType.APP, resource_id="app-1"
                ),
                rbac_contracts.ResourceWhitelistConfigResource(
                    resource_type=rbac_contracts.RBACResourceType.DATASET,
                    resource_id="dataset-1",
                ),
            ],
        )

        assert transport.only_request == _request(
            "POST",
            "/rbac/whitelist/configs",
            account_id="acct-actor",
            json={
                "resources": [
                    {"resource_type": "app", "resource_id": "app-1"},
                    {"resource_type": "dataset", "resource_id": "dataset-1"},
                ]
            },
        )
        assert [(item.resource_type, item.resource_id) for item in out.data] == [
            ("app", "app-1"),
            ("dataset", "dataset-1"),
        ]
        assert [item.automatic_include_workspace_members for item in out.data] == [True, False]
        assert [item.account_ids for item in out.data] == [["acct-1"], []]
        assert [item.rbac_whitelist_scope for item in out.data] == ["all", "specific"]

    def test_whitelist_resources(self, transport: RBACTransport) -> None:
        transport.response = {"unrestricted": True, "resource_ids": ["app-1", "app-2"]}
        apps = svc._APP_ACCESS.whitelist_resources("tenant-1", "acct-1")
        assert apps.unrestricted
        assert apps.resource_ids == ["app-1", "app-2"]

        # Without an explicit flag, access stays restricted to the listed resources.
        transport.response = {"resource_ids": ["dataset-1"]}
        datasets = svc._DATASET_ACCESS.whitelist_resources("tenant-1", "acct-1")
        assert not datasets.unrestricted
        assert datasets.resource_ids == ["dataset-1"]

    def test_app_user_access_policies(self, transport: RBACTransport) -> None:
        transport.response = {
            "scope": "specific",
            "pagination": {"total_count": 1, "per_page": 10, "current_page": 2, "total_pages": 3},
            "data": [
                {
                    "account": {"account_id": "acct-1", "account_name": "Alice"},
                    "roles": [{"id": "role-1", "type": "workspace", "name": "Editor", "permission_keys": []}],
                    "access_policies": [{"id": "policy-1", "resource_type": "app", "name": "Can edit"}],
                }
            ],
        }

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1",
            "acct-1",
            "app-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=10, reverse=False),
        )

        assert transport.only_request == _request(
            "GET",
            "/rbac/apps/user-access-policies",
            params={"page_number": 2, "results_per_page": 10, "reverse": "false", "app_id": "app-1"},
        )
        assert out.data == [
            rbac_contracts.ResourceUserAccessPolicies(
                account=rbac_contracts.RBACRoleAccount(account_id="acct-1", account_name="Alice"),
                roles=[rbac_contracts.RBACRole(id="role-1", type="workspace", name="Editor")],
                access_policies=[rbac_contracts.AccessPolicy(id="policy-1", resource_type="app", name="Can edit")],
            )
        ]
        assert out.pagination == rbac_contracts.Pagination(total_count=1, per_page=10, current_page=2, total_pages=3)
        assert "scope" not in out.model_dump(mode="json")

    def test_dataset_user_access_policies_forwards_pagination(self, transport: RBACTransport) -> None:
        transport.response = {
            "scope": "specific",
            "data": [],
            "pagination": {"total_count": 0, "per_page": 20, "current_page": 1, "total_pages": 0},
        }

        out = svc._DATASET_ACCESS.user_access_policies(
            "tenant-1",
            "acct-1",
            "dataset-1",
            options=rbac_contracts.ListOption(page_number=1, results_per_page=20, reverse=True),
        )

        assert transport.only_request == _request(
            "GET",
            "/rbac/datasets/user-access-policies",
            params={"page_number": 1, "results_per_page": 20, "reverse": "true", "dataset_id": "dataset-1"},
        )
        assert out.data == []
        assert out.pagination == rbac_contracts.Pagination(total_count=0, per_page=20, current_page=1, total_pages=0)

    @pytest.mark.parametrize(
        ("access", "segment", "id_param", "payload", "json"),
        [
            (
                svc._APP_ACCESS,
                "apps",
                "app_id",
                rbac_contracts.ReplaceUserAccessPolicies(access_policy_ids=["policy-1"]),
                {"access_policy_ids": ["policy-1"], "account_ids": list[str]()},
            ),
            (
                svc._DATASET_ACCESS,
                "datasets",
                "dataset_id",
                rbac_contracts.ReplaceUserAccessPolicies(access_policy_ids=["policy-1"]),
                {"access_policy_ids": ["policy-1"]},
            ),
            (
                svc._AGENT_ACCESS,
                "agents",
                "agent_id",
                rbac_contracts.ReplaceUserAccessPolicies(access_policy_ids=["policy-1"], account_ids=["member-1"]),
                {"access_policy_ids": ["policy-1"], "account_ids": ["member-1"]},
            ),
        ],
        ids=["app", "dataset", "agent"],
    )
    def test_replace_user_access_policies(
        self,
        transport: RBACTransport,
        access: _AccessClient,
        segment: str,
        id_param: str,
        payload: rbac_contracts.ReplaceUserAccessPolicies,
        json: dict[str, object],
    ) -> None:
        transport.response = {"access_policies": [{"id": "policy-1", "resource_type": "dataset", "name": "Can edit"}]}

        out = access.replace_user_access_policies("tenant-1", "acct-actor", "res-1", "acct-target", payload)

        assert transport.only_request == _request(
            "PUT",
            f"/rbac/{segment}/user-access-policies",
            account_id="acct-actor",
            params={id_param: "res-1", "account_id": "acct-target"},
            json=json,
        )
        assert out.access_policies[0].id == "policy-1"

    @pytest.mark.parametrize(
        ("access", "segment", "item", "sent_item"),
        [
            (
                svc._APP_ACCESS,
                "apps",
                rbac_contracts.AppendAppWhitelistMembersBatchItem(
                    app_id="app-1", account_ids=["acct-1", "acct-2"], policy_id="policy-1"
                ),
                {"app_id": "app-1", "account_ids": ["acct-1", "acct-2"], "policy_id": "policy-1"},
            ),
            (
                svc._DATASET_ACCESS,
                "datasets",
                rbac_contracts.AppendDatasetWhitelistMembersBatchItem(
                    dataset_id="dataset-1", account_ids=["acct-1", "acct-2"], policy_id="policy-1"
                ),
                {"dataset_id": "dataset-1", "account_ids": ["acct-1", "acct-2"], "policy_id": "policy-1"},
            ),
            (
                svc._AGENT_ACCESS,
                "agents",
                rbac_contracts.AppendAgentWhitelistMembersBatchItem(
                    agent_id="agent-1", account_ids=["member-1"], policy_id="policy-1"
                ),
                {"agent_id": "agent-1", "account_ids": ["member-1"], "policy_id": "policy-1"},
            ),
        ],
        ids=["app", "dataset", "agent"],
    )
    def test_append_whitelist_members_batch(
        self,
        transport: RBACTransport,
        access: _AccessClient,
        segment: str,
        item: rbac_contracts.AppendAppWhitelistMembersBatchItem
        | rbac_contracts.AppendDatasetWhitelistMembersBatchItem
        | rbac_contracts.AppendAgentWhitelistMembersBatchItem,
        sent_item: dict[str, object],
    ) -> None:
        access.append_whitelist_members_batch("tenant-1", "acct-actor", [item])

        assert transport.only_request == _request(
            "POST",
            f"/rbac/{segment}/whitelist/members/batch",
            account_id="acct-actor",
            json={"data": [sent_item]},
        )

    def test_dataset_whitelist(self, transport: RBACTransport) -> None:
        transport.response = {"account_ids": ["acct-2"], "automatic_include_workspace_members": False}

        out = svc._DATASET_ACCESS.whitelist("tenant-1", "acct-1", "dataset-1")

        assert transport.only_request == _request("GET", "/rbac/datasets/whitelist", params={"dataset_id": "dataset-1"})
        assert out.account_ids == ["acct-2"]

    @pytest.mark.parametrize("automatic_include", [True, False])
    @pytest.mark.parametrize("access", [svc._APP_ACCESS, svc._DATASET_ACCESS], ids=["app", "dataset"])
    def test_whitelist_config_exposes_only_the_toggle(
        self, transport: RBACTransport, access: _AccessClient, automatic_include: bool
    ) -> None:
        transport.response = {
            "account_ids": ["acct-1"],
            "automatic_include_workspace_members": automatic_include,
            "scope": "specific",
        }

        out = access.whitelist_config("tenant-1", "acct-1", "res-1")

        assert out.model_dump(mode="json") == {"automatic_include_workspace_members": automatic_include}

    def test_dataset_legacy_whitelist_config_reads_old_scope(self, transport: RBACTransport) -> None:
        transport.response = {
            "account_ids": ["acct-1"],
            "automatic_include_workspace_members": False,
            "scope": "specific",
        }

        out = svc._DATASET_ACCESS.legacy_whitelist_config("tenant-1", "acct-1", "dataset-1")

        assert transport.only_request == _request("GET", "/rbac/datasets/whitelist", params={"dataset_id": "dataset-1"})
        assert out.account_ids == ["acct-1"]
        assert out.rbac_whitelist_scope == "specific"

    def test_matrix_reads_the_resource_id(self, transport: RBACTransport) -> None:
        transport.response = {"resource_id": "app-1", "items": []}
        assert svc._APP_ACCESS.matrix("tenant-1", "acct-1", "app-1").app_id == "app-1"

        transport.response = {"resource_id": "dataset-1", "items": []}
        assert svc._DATASET_ACCESS.matrix("tenant-1", "acct-1", "dataset-1").dataset_id == "dataset-1"

    def test_app_role_bindings_preserve_role_name(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "id": "binding-1",
                    "tenant_id": "tenant-1",
                    "access_policy_id": "policy-1",
                    "resource_type": "app",
                    "resource_id": "app-1",
                    "role_id": "role-1",
                    "role_name": "Owner",
                }
            ]
        }

        out = svc._APP_ACCESS.list_role_bindings("tenant-1", "acct-1", "app-1", "policy-1")

        assert transport.only_request.params == {"app_id": "app-1", "policy_id": "policy-1"}
        assert out.data[0].role_name == "Owner"

    def test_app_member_bindings_preserve_account_name(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "id": "binding-1",
                    "tenant_id": "tenant-1",
                    "access_policy_id": "policy-1",
                    "resource_type": "app",
                    "resource_id": "app-1",
                    "account_id": "acct-1",
                    "account_name": "Alice",
                }
            ]
        }

        out = svc._APP_ACCESS.list_member_bindings("tenant-1", "acct-1", "app-1", "policy-1")

        assert transport.only_request.params == {"app_id": "app-1", "policy_id": "policy-1"}
        assert out.data[0].account_name == "Alice"


class TestWorkspaceAccess:
    def test_app_matrix_forwards_pagination(self, transport: RBACTransport) -> None:
        transport.response = {
            "items": [],
            "pagination": {"total_count": 1, "per_page": 20, "current_page": 2, "total_pages": 1},
        }

        out = svc._WORKSPACE_APP_ACCESS.matrix(
            "tenant-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=20),
        )

        assert transport.only_request == _request(
            "GET",
            "/rbac/workspace/apps/access-policy",
            account_id=None,
            params={"page_number": 2, "results_per_page": 20},
        )
        assert out.items == []
        assert out.pagination == rbac_contracts.Pagination(total_count=1, per_page=20, current_page=2, total_pages=1)

    def test_dataset_matrix_without_account_or_options(self, transport: RBACTransport) -> None:
        transport.response = {"items": []}

        out = svc._WORKSPACE_DATASET_ACCESS.matrix("tenant-1")

        assert out == rbac_contracts.WorkspaceAccessMatrix()
        assert transport.only_request == _request("GET", "/rbac/workspace/datasets/access-policy", account_id=None)

    def test_app_matrix_coerces_null_bindings(self, transport: RBACTransport) -> None:
        transport.response = {
            "items": [
                {
                    "policy": {"id": "policy-1", "resource_type": "app", "name": "Workspace App Access"},
                    "roles": None,
                    "accounts": None,
                }
            ],
            "pagination": None,
        }

        out = svc._WORKSPACE_APP_ACCESS.matrix("tenant-1")

        assert out.items[0].roles == []
        assert out.items[0].accounts == []

    def test_app_matrix_forwards_explicit_language(self, transport: RBACTransport) -> None:
        transport.response = {"items": [], "pagination": None}

        svc._WORKSPACE_APP_ACCESS.matrix("tenant-1", language="en")

        assert transport.only_request == _request(
            "GET", "/rbac/workspace/apps/access-policy", account_id=None, params={"language": "en"}
        )


class TestMyPermissions:
    @pytest.fixture(autouse=True)
    def _rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=True)

    def test_resource_snapshot_maps_defaults_and_overrides(self) -> None:
        snapshot = rbac_contracts.ResourcePermissionSnapshot(
            default_permission_keys=["app.acl.view_layout"],
            overrides=[
                rbac_contracts.ResourcePermissionKeys(
                    resource_id="app-2",
                    permission_keys=["app.acl.view_layout", "app.acl.edit"],
                )
            ],
        )

        assert snapshot.permission_keys_by_resource_ids(["app-1", "app-2"]) == {
            "app-1": ["app.acl.view_layout"],
            "app-2": ["app.acl.view_layout", "app.acl.edit"],
        }

    def test_get_without_resource_reads_workspace_and_app_defaults(self, transport: RBACTransport) -> None:
        transport.response = {
            "workspace": {"permission_keys": ["workspace.member.manage"]},
            "app": {"default_permission_keys": ["app.acl.view_layout", "app.acl.test_and_run"], "overrides": []},
            "dataset": {"default_permission_keys": [], "overrides": []},
        }

        out = svc.RBACService.MyPermissions.get("tenant-1", "acct-1")

        assert transport.only_request == _request("GET", "/rbac/my-permissions")
        assert out == rbac_contracts.MyPermissionsResponse(
            workspace=rbac_contracts.WorkspacePermissionSnapshot(permission_keys=["workspace.member.manage"]),
            app=rbac_contracts.ResourcePermissionSnapshot(
                default_permission_keys=["app.acl.view_layout", "app.acl.test_and_run"]
            ),
        )

    @pytest.mark.parametrize("resource_type", ["app", "dataset", "agent"])
    def test_get_forwards_one_resource_and_parses_its_snapshot(
        self, transport: RBACTransport, resource_type: str
    ) -> None:
        resource_id = f"{resource_type}-1"
        snapshots: dict[str, JsonValue] = {
            "workspace": {"permission_keys": []},
            "app": {"default_permission_keys": [], "overrides": []},
            "dataset": {"default_permission_keys": [], "overrides": []},
        }
        snapshots[resource_type] = {
            "default_permission_keys": [f"{resource_type}.acl.preview"],
            "overrides": [{"resource_id": resource_id, "permission_keys": [f"{resource_type}.acl.edit"]}],
        }
        transport.response = snapshots

        out = svc.RBACService.MyPermissions.get(
            "tenant-1",
            "acct-1",
            app_id=resource_id if resource_type == "app" else None,
            dataset_id=resource_id if resource_type == "dataset" else None,
            agent_id=resource_id if resource_type == "agent" else None,
        )

        assert transport.only_request == _request(
            "GET", "/rbac/my-permissions", params={f"{resource_type}_id": resource_id}
        )
        assert out.workspace.permission_keys == []
        for other_type in rbac_contracts.RBACResourceType:
            snapshot = out.resource_snapshot(other_type)
            if other_type == resource_type:
                assert snapshot.default_permission_keys == [f"{resource_type}.acl.preview"]
                assert snapshot.permission_keys_by_resource_ids([resource_id]) == {
                    resource_id: [f"{resource_type}.acl.edit"]
                }
            else:
                assert snapshot == rbac_contracts.ResourcePermissionSnapshot()


class TestMemberRoles:
    @pytest.fixture(autouse=True)
    def _rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=True)

    def test_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "account_id": "acct-2",
            "roles": [{"id": "role-1", "type": "workspace", "name": "Member"}],
        }

        out = svc.RBACService.MemberRoles.get("tenant-1", "acct-1", "acct-2")

        assert transport.only_request == _request("GET", "/rbac/members/rbac-roles", params={"account_id": "acct-2"})
        assert out == rbac_contracts.MemberRolesResponse(
            account_id="acct-2", roles=[rbac_contracts.RBACRole(id="role-1", type="workspace", name="Member")]
        )

    def test_replace(self, transport: RBACTransport) -> None:
        transport.response = {"account_id": "acct-2", "roles": []}

        out = svc.RBACService.MemberRoles.replace(
            "tenant-1",
            "acct-1",
            "acct-2",
            role_ids=["workspace.owner", "workspace.editor"],
        )

        assert transport.only_request == _request(
            "PUT",
            "/rbac/members/rbac-roles",
            params={"account_id": "acct-2"},
            json={"role_ids": ["workspace.owner", "workspace.editor"]},
        )
        assert out == rbac_contracts.MemberRolesResponse(account_id="acct-2")

    def test_batch_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "acct-2": [
                {"id": "role-1", "name": "Admin", "type": "workspace"},
                {"id": "role-2", "name": "Editor", "type": "workspace"},
            ],
            "acct-3": [],
        }

        out = svc.RBACService.MemberRoles.batch_get("tenant-1", "acct-1", ["acct-2", "acct-3"])

        assert transport.only_request == _request(
            "POST", "/rbac/members/rbac-roles/batch", json={"member_ids": ["acct-2", "acct-3"]}
        )
        assert out == [
            rbac_contracts.MemberRolesResponse(
                account_id="acct-2",
                roles=[
                    rbac_contracts.RBACRole(id="role-1", name="Admin", type="workspace"),
                    rbac_contracts.RBACRole(id="role-2", name="Editor", type="workspace"),
                ],
            ),
            rbac_contracts.MemberRolesResponse(account_id="acct-3", roles=[]),
        ]


class TestResourcePermissions:
    @pytest.fixture(autouse=True)
    def _rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=True)

    def test_app_permissions_batch_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "resource_id": "app-1",
                    "permission_keys": ["app.acl.view_layout", "app.acl.edit", "app.acl.deploy"],
                },
                {"resource_id": "app-2", "permission_keys": []},
            ]
        }

        out = svc.RBACService.AppPermissions.batch_get("tenant-1", "acct-1", ["app-1", "app-2"])

        assert transport.only_request == _request(
            "POST", "/rbac/apps/permission-keys/batch", json={"app_ids": ["app-1", "app-2"]}
        )
        assert out == {
            "app-1": ["app.acl.view_layout", "app.acl.edit", "app.acl.deploy"],
            "app-2": [],
        }

    def test_dataset_permissions_batch_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {"resource_id": "ds-1", "permission_keys": ["dataset.acl.readonly"]},
                {"resource_id": "ds-2", "permission_keys": ["dataset.acl.edit"]},
            ]
        }

        out = svc.RBACService.DatasetPermissions.batch_get("tenant-1", "acct-1", ["ds-1", "ds-2"])

        assert transport.only_request == _request(
            "POST", "/rbac/datasets/permission-keys/batch", json={"dataset_ids": ["ds-1", "ds-2"]}
        )
        assert out == {
            "ds-1": ["dataset.acl.readonly"],
            "ds-2": ["dataset.acl.edit"],
        }


class TestListOption:
    def test_empty_produces_empty_params(self) -> None:
        assert rbac_contracts.ListOption().to_params() == {}

    def test_reverse_serialises_as_lowercase_bool(self) -> None:
        assert rbac_contracts.ListOption(reverse=False).to_params()["reverse"] == "false"
        assert rbac_contracts.ListOption(reverse=True).to_params()["reverse"] == "true"

    def test_extra_overrides_merge(self) -> None:
        assert rbac_contracts.ListOption(page_number=1).to_params({"resource_type": "app", "skip": None}) == {
            "page_number": 1,
            "resource_type": "app",
        }


class _RecordingSession:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def __enter__(self) -> _RecordingSession:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.events.append("close")

    def commit(self) -> None:
        self.events.append("commit")

    def rollback(self) -> None:
        self.events.append("rollback")


class TestKnowledgeFSRoleMutations:
    @pytest.fixture
    def events(self, monkeypatch: pytest.MonkeyPatch, transport: RBACTransport) -> list[str]:
        events: list[str] = []
        forward_to_transport = transport.send

        def record_remote(
            method: str,
            endpoint: str,
            *,
            tenant_id: str,
            account_id: str | None,
            json: dict[str, object] | None,
            params: dict[str, object] | None,
            timeout: float,
        ) -> JsonValue:
            events.append("remote")
            return forward_to_transport(
                method,
                endpoint,
                tenant_id=tenant_id,
                account_id=account_id,
                json=json,
                params=params,
                timeout=timeout,
            )

        monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", record_remote)
        monkeypatch.setattr(svc.session_factory, "create_session", lambda: _RecordingSession(events))
        return events

    def test_replace_member_roles_invalidates_target_after_remote_success(
        self, monkeypatch: pytest.MonkeyPatch, transport: RBACTransport, events: list[str]
    ) -> None:
        transport.response = {"account_id": "acct-2", "roles": []}
        calls: list[dict[str, object]] = []

        def invalidate(**kwargs: object) -> None:
            calls.append(kwargs)
            events.append("invalidate")

        monkeypatch.setattr(membership_changes, "apply_workspace_membership_change", invalidate)

        out = svc.RBACService.KnowledgeFSMemberRoles.replace("tenant-1", "acct-actor", "acct-2", ["role-1"])

        assert out.account_id == "acct-2"
        assert events == ["remote", "invalidate", "commit", "close"]
        assert calls[0]["tenant_id"] == "tenant-1"
        assert calls[0]["actor_account_id"] == "acct-actor"
        assert calls[0]["account_ids"] == ("acct-2",)
        assert calls[0]["change"] == membership_changes.KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED

    @pytest.mark.parametrize("operation", ["update", "delete"])
    def test_role_writes_invalidate_workspace_after_remote_success(
        self, monkeypatch: pytest.MonkeyPatch, transport: RBACTransport, events: list[str], operation: str
    ) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Editors"}
        tenants: list[object] = []

        def invalidate(**kwargs: object) -> None:
            tenants.append(kwargs["tenant_id"])
            events.append("invalidate")

        monkeypatch.setattr(membership_changes, "apply_workspace_rbac_role_change", invalidate)

        if operation == "update":
            payload = rbac_contracts.RoleMutation(name="Editors", permission_keys=["knowledge_space_read"])
            role = svc.RBACService.KnowledgeFSRoles.update("tenant-1", "acct-actor", "role-1", payload)
            assert role.id == "role-1"
        else:
            svc.RBACService.KnowledgeFSRoles.delete("tenant-1", "acct-actor", "role-1")

        assert events == ["remote", "invalidate", "commit", "close"]
        assert tenants == ["tenant-1"]

    def test_remote_failure_does_not_change_local_authorization(
        self, monkeypatch: pytest.MonkeyPatch, transport: RBACTransport, events: list[str]
    ) -> None:
        transport.failure = RuntimeError("enterprise unavailable")
        monkeypatch.setattr(
            membership_changes, "apply_workspace_membership_change", lambda **_kwargs: events.append("invalidate")
        )

        with pytest.raises(RuntimeError, match="enterprise unavailable"):
            svc.RBACService.KnowledgeFSMemberRoles.replace("tenant-1", "acct-actor", "acct-2", ["role-1"])

        assert events == ["remote"]

    def test_local_invalidation_failure_rolls_back_and_propagates(
        self, monkeypatch: pytest.MonkeyPatch, transport: RBACTransport, events: list[str]
    ) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Editors"}

        def fail(**_kwargs: object) -> None:
            raise RuntimeError("local invalidation failed")

        monkeypatch.setattr(membership_changes, "apply_workspace_rbac_role_change", fail)

        with pytest.raises(RuntimeError, match="local invalidation failed"):
            svc.RBACService.KnowledgeFSRoles.update(
                "tenant-1", "acct-actor", "role-1", rbac_contracts.RoleMutation(name="Editors", permission_keys=[])
            )

        assert events == ["remote", "rollback", "close"]


class TestKnowledgeFSPermissions:
    def test_batch_get_returns_empty_without_remote_call(self, transport: RBACTransport) -> None:
        assert svc.RBACService.KnowledgeFSPermissions.batch_get("tenant-1", "acct-1", []) == {}
        assert transport.requests == []

    def test_batch_get_uses_full_legacy_permissions_when_rbac_disabled(
        self, transport: RBACTransport, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=False)
        out = svc.RBACService.KnowledgeFSPermissions.batch_get(
            "tenant-1",
            "acct-1",
            ["control-1", "control-2"],
        )

        assert transport.requests == []
        # KnowledgeFS reuses the legacy dataset permission points.
        expected = [
            "dataset_readonly",
            "dataset_create_and_management",
            "dataset_edit",
            "dataset_delete",
            "dataset_access_config",
            "dataset_retrieval_recall",
        ]
        assert out == {"control-1": expected, "control-2": expected}

    def test_batch_get_uses_control_space_contract(
        self, transport: RBACTransport, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        transport.response = {
            "data": [
                {"control_space_id": "control-1", "permission_keys": ["dataset_readonly"]},
                {"control_space_id": "control-2", "permission_keys": ["dataset_retrieval_recall"]},
            ]
        }

        out = svc.RBACService.KnowledgeFSPermissions.batch_get(
            "tenant-1",
            "acct-1",
            ["control-1", "control-2"],
        )

        call = transport.only_request
        assert call.method == "POST"
        assert call.endpoint == "/rbac/knowledge-fs/permission-keys/batch"
        assert call.json == {"control_space_ids": ["control-1", "control-2"]}
        assert out == {"control-1": ["dataset_readonly"], "control-2": ["dataset_retrieval_recall"]}


@pytest.fixture
def mock_send(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    send = MagicMock()
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", send)
    return send


class TestCreatorAccess:
    @pytest.fixture(autouse=True)
    def _rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=True)

    @staticmethod
    def binding(**overrides: str) -> dict[str, JsonValue]:
        return {
            "id": "binding-1",
            "tenant_id": "tenant-1",
            "access_policy_id": "creator-policy",
            "resource_type": "dataset",
            "resource_id": "dataset-1",
            "account_id": "creator-1",
            **overrides,
        }

    @pytest.mark.parametrize(
        ("resource_type", "resource_id", "segment", "id_param"),
        [
            ("dataset", "dataset-1", "datasets", "dataset_id"),
            ("app", "app-1", "apps", "app_id"),
            (svc.RBACResourceType.AGENT, "agent-1", "agents", "agent_id"),
        ],
    )
    def test_creator_is_appended_with_returned_policy(
        self,
        transport: RBACTransport,
        resource_type: svc.RBACResourceType | str,
        resource_id: str,
        segment: str,
        id_param: str,
    ) -> None:
        transport.responses[SYNC_ENDPOINT] = {
            "data": [self.binding(resource_type=str(resource_type), resource_id=resource_id)]
        }

        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", resource_type, resource_id)

        sync, append = transport.requests
        assert sync == _request(
            "PUT",
            SYNC_ENDPOINT,
            account_id="creator-1",
            params={"resource_type": str(resource_type), id_param: resource_id},
        )
        assert append == _request(
            "POST",
            f"/rbac/{segment}/whitelist/members/batch",
            account_id="creator-1",
            json={"data": [{id_param: resource_id, "account_ids": ["creator-1"], "policy_id": "creator-policy"}]},
        )

    @pytest.mark.parametrize(
        "overrides",
        [
            {"tenant_id": "other"},
            {"resource_id": "other"},
            {"account_id": "other"},
            {"resource_type": "app"},
            {"access_policy_id": ""},
        ],
    )
    def test_mismatched_binding_does_not_grant_access(
        self, transport: RBACTransport, overrides: dict[str, str], caplog: pytest.LogCaptureFixture
    ) -> None:
        transport.response = {"data": [self.binding(**overrides)]}

        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")

        assert transport.only_request.endpoint == SYNC_ENDPOINT
        assert "Failed to sync creator access" in caplog.text

    @pytest.mark.parametrize("resource_type", ["dataset", "agent"])
    def test_empty_response_does_not_guess_a_policy(
        self, transport: RBACTransport, caplog: pytest.LogCaptureFixture, resource_type: str
    ) -> None:
        transport.response = {"data": []}

        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", resource_type, "resource-1")

        assert transport.only_request.endpoint == SYNC_ENDPOINT
        assert "Failed to sync creator access" in caplog.text

    def test_disabled_rbac_makes_no_request(
        self, transport: RBACTransport, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=False)

        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")

        assert not transport.requests

    @pytest.mark.parametrize("failure_stage", ["sync", "append"])
    def test_remote_failures_are_logged_or_propagate(
        self, mock_send: MagicMock, caplog: pytest.LogCaptureFixture, failure_stage: str
    ) -> None:
        error = RuntimeError("RBAC unavailable")
        replies = [error] if failure_stage == "sync" else [{"data": [self.binding()]}, error]

        mock_send.side_effect = replies
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        assert mock_send.call_count == (1 if failure_stage == "sync" else 2)
        assert "Failed to sync creator access" in caplog.text

        mock_send.reset_mock()
        mock_send.side_effect = replies
        with pytest.raises(RuntimeError, match="RBAC unavailable"):
            svc.sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        assert mock_send.call_count == (1 if failure_stage == "sync" else 2)

    def test_only_matching_policies_are_appended_once(self, transport: RBACTransport) -> None:
        transport.responses[SYNC_ENDPOINT] = {
            "data": [
                self.binding(),
                self.binding(),
                self.binding(access_policy_id="another-creator-policy"),
                self.binding(account_id="another-account", access_policy_id="unrelated-policy"),
            ]
        }

        svc.try_sync_creator_access_policy_member_bindings(
            "tenant-1", "creator-1", svc.RBACResourceType.DATASET, "dataset-1"
        )

        _, append = transport.requests
        assert append == _request(
            "POST",
            "/rbac/datasets/whitelist/members/batch",
            account_id="creator-1",
            json={
                "data": [
                    {"dataset_id": "dataset-1", "account_ids": ["creator-1"], "policy_id": policy}
                    for policy in ["another-creator-policy", "creator-policy"]
                ]
            },
        )


class TestCheckAccess:
    @pytest.mark.parametrize(
        ("response", "allowed"), [({"allowed": True}, True), ({"allowed": False}, False), ({"message": "ok"}, False)]
    )
    def test_enterprise_decides_when_rbac_is_enabled(
        self,
        transport: RBACTransport,
        config_overrides: Callable[..., None],
        response: dict[str, JsonValue],
        allowed: bool,
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        transport.response = response

        result = svc.RBACService.CheckAccess.check(
            "tenant-1", "acct-1", scene="app_edit", resource_type="app", resource_id="app-1"
        )

        assert result is allowed
        assert transport.only_request == _request(
            "POST",
            "/rbac/check-access",
            json={
                "account_id": "acct-1",
                "tenant_id": "tenant-1",
                "scene": "app_edit",
                "resource_type": "app",
                "resource_id": "app-1",
            },
        )

    def test_disabled_rbac_allows_without_a_request(
        self, transport: RBACTransport, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=False)

        assert svc.RBACService.CheckAccess.check("tenant-1", "acct-1", scene="app_edit") is True

        assert not transport.requests


class TestResourceAccessReadFacade:
    @staticmethod
    @pytest.mark.parametrize(
        ("facade", "client"),
        [
            (svc.RBACService.AppAccess, svc._APP_ACCESS),
            (svc.RBACService.DatasetAccess, svc._DATASET_ACCESS),
        ],
    )
    def test_user_access_policies_delegates_to_resource_client(
        facade: type, client: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        expected = rbac_contracts.ResourceUserAccessPoliciesResponse()
        options = rbac_contracts.ListOption(page_number=2)
        calls: list[tuple[str, str | None, str, rbac_contracts.ListOption | None]] = []

        def user_access_policies(
            tenant_id: str, account_id: str | None, resource_id: str, *, options: rbac_contracts.ListOption | None
        ) -> rbac_contracts.ResourceUserAccessPoliciesResponse:
            calls.append((tenant_id, account_id, resource_id, options))
            return expected

        monkeypatch.setattr(client, "user_access_policies", user_access_policies)

        assert facade.user_access_policies("tenant-1", "acct-1", "res-1", options=options) is expected
        assert calls == [("tenant-1", "acct-1", "res-1", options)]

    @staticmethod
    @pytest.mark.parametrize(
        ("facade", "client"),
        [
            (svc.RBACService.AppAccess, svc._APP_ACCESS),
            (svc.RBACService.DatasetAccess, svc._DATASET_ACCESS),
        ],
    )
    def test_whitelist_config_delegates_to_resource_client(
        facade: type, client: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        expected = rbac_contracts.ResourceWhitelistConfig(automatic_include_workspace_members=True)
        calls: list[tuple[str, str | None, str]] = []

        def whitelist_config(
            tenant_id: str, account_id: str | None, resource_id: str
        ) -> rbac_contracts.ResourceWhitelistConfig:
            calls.append((tenant_id, account_id, resource_id))
            return expected

        monkeypatch.setattr(client, "whitelist_config", whitelist_config)

        assert facade.whitelist_config("tenant-1", "acct-1", "res-1") is expected
        assert calls == [("tenant-1", "acct-1", "res-1")]
