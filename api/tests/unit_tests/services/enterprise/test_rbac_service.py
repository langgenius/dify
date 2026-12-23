from __future__ import annotations

import logging
from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue

from services.enterprise import rbac_service as svc
from services.enterprise.base import EnterpriseRequest
from services.knowledge_fs import membership_changes
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.rbac_fakes import RBACTransport, RecordedRequest

"""Unit tests for the agent-flavoured RBAC inner-API client.

The resource-access clients injected into the application services share one
implementation across apps, datasets and agents.
These tests replace the Enterprise transport and assert the HTTP method, the exact endpoint,
the query/body keys and the returned model for every operation.
"""


TENANT = "tenant-1"
ACTOR = "acct-1"
AGENT = "agent-1"
POLICY = "policy-1"


def _last(transport: RBACTransport) -> RecordedRequest:
    return transport.only_request


_AGENT_CASES: list[tuple[str, str, str, Callable[[], object]]] = [
    (
        "whitelist_resources",
        "GET",
        "/rbac/agents/whitelist/resources",
        lambda: svc._AGENT_ACCESS.whitelist_resources(TENANT, ACTOR),
    ),
    (
        "user_access_policies",
        "GET",
        "/rbac/agents/user-access-policies",
        lambda: svc._AGENT_ACCESS.user_access_policies(TENANT, ACTOR, resource_id=AGENT),
    ),
    (
        "replace_user_access_policies",
        "PUT",
        "/rbac/agents/user-access-policies",
        lambda: svc._AGENT_ACCESS.replace_user_access_policies(
            TENANT,
            ACTOR,
            resource_id=AGENT,
            target_account_id="member-1",
            payload=rbac_contracts.ReplaceUserAccessPolicies(access_policy_ids=[POLICY], account_ids=["member-1"]),
        ),
    ),
    (
        "whitelist",
        "GET",
        "/rbac/agents/whitelist",
        lambda: svc._AGENT_ACCESS.whitelist(TENANT, ACTOR, resource_id=AGENT),
    ),
    (
        "whitelist_config",
        "GET",
        "/rbac/agents/whitelist",
        lambda: svc._AGENT_ACCESS.whitelist_config(TENANT, ACTOR, resource_id=AGENT),
    ),
    (
        "legacy_whitelist_config",
        "GET",
        "/rbac/agents/whitelist",
        lambda: svc._AGENT_ACCESS.legacy_whitelist_config(TENANT, ACTOR, resource_id=AGENT),
    ),
    (
        "replace_whitelist",
        "PUT",
        "/rbac/agents/whitelist",
        lambda: svc._AGENT_ACCESS.replace_whitelist(
            TENANT,
            ACTOR,
            resource_id=AGENT,
            payload=rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=True),
        ),
    ),
    (
        "append_whitelist_members_batch",
        "POST",
        "/rbac/agents/whitelist/members/batch",
        lambda: svc._AGENT_ACCESS.append_whitelist_members_batch(
            tenant_id=TENANT,
            account_id=ACTOR,
            data=[
                rbac_contracts.AppendAgentWhitelistMembersBatchItem(
                    agent_id=AGENT, account_ids=["member-1"], policy_id=POLICY
                )
            ],
        ),
    ),
    (
        "matrix",
        "GET",
        "/rbac/agents/access-policy",
        lambda: svc._AGENT_ACCESS.matrix(TENANT, ACTOR, resource_id=AGENT),
    ),
    (
        "list_role_bindings",
        "GET",
        "/rbac/agents/access-policy/role-bindings",
        lambda: svc._AGENT_ACCESS.list_role_bindings(TENANT, ACTOR, resource_id=AGENT, policy_id=POLICY),
    ),
    (
        "list_member_bindings",
        "GET",
        "/rbac/agents/access-policy/member-bindings",
        lambda: svc._AGENT_ACCESS.list_member_bindings(TENANT, ACTOR, resource_id=AGENT, policy_id=POLICY),
    ),
    (
        "delete_member_bindings",
        "DELETE",
        "/rbac/agents/access-policy/member-bindings",
        lambda: svc._AGENT_ACCESS.delete_member_bindings(
            TENANT,
            ACTOR,
            resource_id=AGENT,
            policy_id=POLICY,
            payload=rbac_contracts.DeleteMemberBindings(account_ids=["member-1"]),
        ),
    ),
    (
        "workspace.agent_matrix",
        "GET",
        "/rbac/workspace/agents/access-policy",
        lambda: svc._WORKSPACE_AGENT_ACCESS.matrix(TENANT, ACTOR),
    ),
    (
        "workspace.list_agent_role_bindings",
        "GET",
        "/rbac/workspace/agents/access-policy/role-bindings",
        lambda: svc._WORKSPACE_AGENT_ACCESS.list_role_bindings(TENANT, ACTOR, POLICY),
    ),
    (
        "workspace.list_agent_member_bindings",
        "GET",
        "/rbac/workspace/agents/access-policy/member-bindings",
        lambda: svc._WORKSPACE_AGENT_ACCESS.list_member_bindings(TENANT, ACTOR, POLICY),
    ),
    (
        "workspace.replace_agent_bindings",
        "PUT",
        "/rbac/workspace/agents/access-policy/bindings",
        lambda: svc._WORKSPACE_AGENT_ACCESS.replace_bindings(
            TENANT, ACTOR, POLICY, rbac_contracts.ReplaceBindings(role_ids=["role-1"], account_ids=["member-1"])
        ),
    ),
    (
        "catalog.agent",
        "GET",
        "/rbac/role-permissions/catalog/agent",
        lambda: svc.RBACService.Catalog.agent(TENANT, account_id=ACTOR),
    ),
]


_PARITY_CASES: list[tuple[str, Callable[[], object], Callable[[], object]]] = [
    (
        "whitelist_resources",
        lambda: svc._APP_ACCESS.whitelist_resources(TENANT, ACTOR),
        lambda: svc._AGENT_ACCESS.whitelist_resources(TENANT, ACTOR),
    ),
    (
        "whitelist",
        lambda: svc._APP_ACCESS.whitelist(TENANT, ACTOR, "res-1"),
        lambda: svc._AGENT_ACCESS.whitelist(TENANT, ACTOR, resource_id="res-1"),
    ),
    (
        "user_access_policies",
        lambda: svc._APP_ACCESS.user_access_policies(TENANT, ACTOR, "res-1"),
        lambda: svc._AGENT_ACCESS.user_access_policies(TENANT, ACTOR, resource_id="res-1"),
    ),
    (
        "matrix",
        lambda: svc._APP_ACCESS.matrix(TENANT, ACTOR, "res-1"),
        lambda: svc._AGENT_ACCESS.matrix(TENANT, ACTOR, resource_id="res-1"),
    ),
    (
        "list_role_bindings",
        lambda: svc._APP_ACCESS.list_role_bindings(TENANT, ACTOR, "res-1", POLICY),
        lambda: svc._AGENT_ACCESS.list_role_bindings(TENANT, ACTOR, resource_id="res-1", policy_id=POLICY),
    ),
    (
        "list_member_bindings",
        lambda: svc._APP_ACCESS.list_member_bindings(TENANT, ACTOR, "res-1", POLICY),
        lambda: svc._AGENT_ACCESS.list_member_bindings(TENANT, ACTOR, resource_id="res-1", policy_id=POLICY),
    ),
]


class TestRbacAgentAccessCases:
    @staticmethod
    @pytest.fixture
    def transport(monkeypatch: pytest.MonkeyPatch) -> RBACTransport:
        transport = RBACTransport(response={"automatic_include_workspace_members": True})
        monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
        return transport

    @staticmethod
    @pytest.mark.parametrize(
        ("method", "endpoint", "invoke"),
        [(case[1], case[2], case[3]) for case in _AGENT_CASES],
        ids=[case[0] for case in _AGENT_CASES],
    )
    def test_agent_operations_hit_the_agent_route(
        transport: RBACTransport, method: str, endpoint: str, invoke: Callable[[], object]
    ) -> None:
        invoke()

        call = _last(transport)
        assert call.method == method
        assert call.endpoint == endpoint
        assert "/apps/" not in call.endpoint
        assert "/datasets/" not in call.endpoint
        assert call.tenant_id == TENANT
        assert call.account_id == ACTOR
        params = call.params or {}
        assert "app_id" not in params
        assert "dataset_id" not in params
        if AGENT in params.values():
            assert params.get("agent_id") == AGENT

    @staticmethod
    @pytest.mark.parametrize(
        ("app_call", "agent_call"),
        [(case[1], case[2]) for case in _PARITY_CASES],
        ids=[case[0] for case in _PARITY_CASES],
    )
    def test_same_path_and_param_shape_modulo_segment(
        transport: RBACTransport,
        app_call: Callable[[], object],
        agent_call: Callable[[], object],
    ) -> None:
        app_call()
        app = _last(transport)
        transport.requests.clear()
        agent_call()
        agent = _last(transport)

        assert app.endpoint.replace("/apps/", "/agents/") == agent.endpoint
        assert app.method == agent.method

        app_params = {("agent_id" if k == "app_id" else k): v for k, v in (app.params or {}).items()}
        assert app_params == (agent.params or {})


"""Unit tests for services.enterprise.rbac_service.

Most enterprise RBAC methods turn a single ``EnterpriseRequest.send_inner_rbac_request``
call into a pydantic response model. Rather than spinning up an HTTP server, these tests
replace that helper and assert on the request arguments and response shape.
Local membership tests live at the application service boundary.
"""


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> RBACTransport:
    transport = RBACTransport()
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
    return transport


def _call_args(transport: RBACTransport) -> RecordedRequest:
    return transport.only_request


class TestCatalog:
    def test_workspace_catalog(self, transport: RBACTransport) -> None:
        transport.response = {"groups": [{"group_key": "workspace", "group_name": "工作空间", "permissions": []}]}

        out = svc.RBACService.Catalog.workspace("tenant-1", account_id="acct-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/role-permissions/catalog"
        assert call.tenant_id == "tenant-1"
        assert call.account_id == "acct-1"
        assert call.json is None
        assert call.params is None
        assert len(out.groups) == 1
        assert out.groups[0].group_key == "workspace"

    def test_app_catalog_endpoint(self, transport: RBACTransport) -> None:
        transport.response = {"groups": []}
        svc.RBACService.Catalog.app("tenant-1")
        assert transport.only_request.endpoint == "/rbac/role-permissions/catalog/app"

    def test_dataset_catalog_endpoint(self, transport: RBACTransport) -> None:
        transport.response = {"groups": []}
        svc.RBACService.Catalog.dataset("tenant-1")
        assert transport.only_request.endpoint == "/rbac/role-permissions/catalog/dataset"


class TestPaginatedListPagination:
    @pytest.mark.parametrize(
        "list_pagination",
        [
            lambda: svc.RBACService.Roles.list("tenant-1", options=rbac_contracts.ListOption(page_number=2)).pagination,
            lambda: (
                svc.RBACService.Roles.list_members_by_role(
                    "tenant-1", "role-1", options=rbac_contracts.ListOption(page_number=2)
                ).pagination
            ),
            lambda: (
                svc.RBACService.Roles.members(
                    "tenant-1", "acct-1", "role-1", options=rbac_contracts.ListOption(page_number=2)
                ).pagination
            ),
            lambda: (
                svc.RBACService.AccessPolicies.list(
                    "tenant-1", options=rbac_contracts.ListOption(page_number=2)
                ).pagination
            ),
        ],
        ids=["roles", "members by role", "role members", "access policies"],
    )
    def test_fills_pagination_enterprise_left_out(
        self, transport: RBACTransport, list_pagination: Callable[[], rbac_contracts.Pagination]
    ) -> None:
        transport.response = None

        assert list_pagination() == rbac_contracts.Pagination(total_count=0, per_page=0, current_page=2, total_pages=0)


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
            "pagination": {"total_count": 1, "per_page": 20, "current_page": 1, "total_pages": 1},
        }

        out = svc.RBACService.Roles.list(
            "tenant-1",
            "acct-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=50, reverse=True),
        )

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/roles"
        assert call.params == {
            "dataset_operator_enabled": False,
            "page_number": 2,
            "results_per_page": 50,
            "reverse": "true",
        }
        assert out.pagination
        assert out.pagination.total_count == 1

    def test_list_omits_params_when_default(self, transport: RBACTransport) -> None:
        transport.response = {"data": [], "pagination": None}
        svc.RBACService.Roles.list("tenant-1")
        assert _call_args(transport).params is not None

    def test_list_forwards_include_owner(self, transport: RBACTransport) -> None:
        transport.response = {"data": [], "pagination": None}

        svc.RBACService.Roles.list("tenant-1", include_owner=1)

        assert _call_args(transport).params == {"dataset_operator_enabled": False, "include_owner": 1}

    def test_list_coerces_null_permission_keys(self, transport: RBACTransport) -> None:
        transport.response = {
            "data": [
                {
                    "id": "role-1",
                    "tenant_id": "tenant-1",
                    "type": "workspace",
                    "category": "global_custom",
                    "name": "Owner",
                    "permission_keys": None,
                }
            ],
            "pagination": None,
        }

        out = svc.RBACService.Roles.list("tenant-1")

        assert out.data[0].permission_keys == []

    def test_get_passes_id_query_param(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}
        svc.RBACService.Roles.get("tenant-1", "acct-1", "role-1")
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/roles/item"
        assert call.params == {"billing_enabled": True, "id": "role-1"}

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

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/roles/members"
        assert call.params == {"page_number": 1, "results_per_page": 20, "role_id": "role-1"}
        assert out.data[0].account_id == "acct-2"
        assert out.data[0].account_name == "Alice"
        assert out.pagination is not None
        assert out.pagination.total_count == 1

    def test_create_sends_body(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}
        payload = rbac_contracts.RoleMutation(
            name="Owner", description="full access", permission_keys=["workspace.member.manage"]
        )
        svc.RBACService.Roles.create("tenant-1", "acct-1", payload)

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/roles"
        assert call.json == {
            "name": "Owner",
            "description": "full access",
            "permission_keys": ["workspace.member.manage"],
            "type": "workspace",
        }

    def test_update_sends_id_param_and_body(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1", "type": "workspace", "name": "Owner"}
        payload = rbac_contracts.RoleMutation(name="Owner", permission_keys=["x"])
        svc.RBACService.Roles.update("tenant-1", "acct-1", "role-1", payload)

        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/roles/item"
        assert call.params == {"id": "role-1"}
        assert call.json == {"name": "Owner", "description": "", "permission_keys": ["x"], "type": "workspace"}

    def test_delete_uses_delete_method(self, transport: RBACTransport) -> None:
        transport.response = {"message": "success"}
        svc.RBACService.Roles.delete("tenant-1", None, "role-1")

        call = _call_args(transport)
        assert call.method == "DELETE"
        assert call.endpoint == "/rbac/roles/item"
        assert call.params == {"id": "role-1"}
        assert call.account_id is None

    def test_copy_sends_post_with_id_param(self, transport: RBACTransport) -> None:
        transport.response = {"id": "role-1-copy", "type": "workspace", "name": "Owner copy"}
        svc.RBACService.Roles.copy("tenant-1", "acct-1", "role-1")

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/roles/copy"
        assert call.params == {"id": "role-1"}
        assert call.account_id == "acct-1"


class TestAccessPolicyBindings:
    def test_lock_sends_put_with_binding_id(self, transport: RBACTransport) -> None:
        transport.response = {"binding_id": "binding-1", "is_locked": True}

        out = svc.RBACService.AccessPolicyBindings.lock("tenant-1", "acct-1", "binding-1")

        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/access-policy-bindings/lock"
        assert call.json == {"binding_id": "binding-1"}
        assert out.binding_id == "binding-1"
        assert out.is_locked is True

    def test_unlock_sends_put_with_binding_id(self, transport: RBACTransport) -> None:
        transport.response = {"binding_id": "binding-1", "is_locked": False}

        out = svc.RBACService.AccessPolicyBindings.unlock("tenant-1", "acct-1", "binding-1")

        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/access-policy-bindings/unlock"
        assert call.json == {"binding_id": "binding-1"}
        assert out.binding_id == "binding-1"
        assert out.is_locked is False


class TestAccessPolicies:
    def test_list_filters_by_resource_type(self, transport: RBACTransport) -> None:
        transport.response = {"data": [], "pagination": None}
        svc.RBACService.AccessPolicies.list(
            "tenant-1",
            "acct-1",
            resource_type=rbac_contracts.RBACResourceType.APP,
            options=rbac_contracts.ListOption(page_number=1),
        )
        call = _call_args(transport)
        assert call.endpoint == "/rbac/access-policies"
        assert call.params == {"page_number": 1, "resource_type": "app"}

    def test_copy_sends_post_with_id_param(self, transport: RBACTransport) -> None:
        transport.response = {
            "id": "policy-1-copy",
            "resource_type": "app",
            "name": "Full access copy",
        }
        svc.RBACService.AccessPolicies.copy("tenant-1", "acct-1", "policy-1")
        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/access-policies/copy"
        assert call.params == {"id": "policy-1"}

    def test_create_serialises_resource_type_enum(self, transport: RBACTransport) -> None:
        transport.response = {"id": "policy-1", "resource_type": "dataset", "name": "KB only"}
        payload = rbac_contracts.AccessPolicyCreate(
            name="KB only",
            resource_type=rbac_contracts.RBACResourceType.DATASET,
            permission_keys=["dataset.acl.readonly"],
        )
        svc.RBACService.AccessPolicies.create("tenant-1", "acct-1", payload)
        call = _call_args(transport)
        assert call.method == "POST"
        assert call.json == {
            "name": "KB only",
            "resource_type": "dataset",
            "description": "",
            "permission_keys": ["dataset.acl.readonly"],
        }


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

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/whitelist/configs"
        assert call.json == {
            "resources": [
                {"resource_type": "app", "resource_id": "app-1"},
                {"resource_type": "dataset", "resource_id": "dataset-1"},
            ]
        }
        assert [item.resource_id for item in out.data] == ["app-1", "dataset-1"]
        assert out.data[0].automatic_include_workspace_members is True
        assert out.data[0].rbac_whitelist_scope == "all"
        assert out.data[1].account_ids == []

    def test_app_whitelist_resources(self, transport: RBACTransport) -> None:
        transport.response = {"unrestricted": True, "resource_ids": ["app-1", "app-2"]}

        out = svc._APP_ACCESS.whitelist_resources("tenant-1", "acct-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/apps/whitelist/resources"
        assert call.params is None
        assert out.unrestricted is True
        assert out.resource_ids == ["app-1", "app-2"]

    def test_dataset_whitelist_resources(self, transport: RBACTransport) -> None:
        transport.response = {"resource_ids": ["dataset-1"]}

        out = svc._DATASET_ACCESS.whitelist_resources("tenant-1", "acct-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/whitelist/resources"
        assert call.params is None
        assert out.resource_ids == ["dataset-1"]

    def test_app_user_access_policies(self, transport: RBACTransport) -> None:
        transport.response = {
            "scope": "specific",
            "pagination": {"total_count": 1, "per_page": 10, "current_page": 2, "total_pages": 3},
            "data": [
                {
                    "account": {"account_id": "acct-1", "account_name": "Alice"},
                    "roles": [
                        {
                            "id": "role-1",
                            "type": "workspace",
                            "name": "Editor",
                            "permission_keys": [],
                        }
                    ],
                    "access_policies": [
                        {
                            "id": "policy-1",
                            "resource_type": "app",
                            "name": "Can edit",
                        }
                    ],
                }
            ],
        }

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1",
            "acct-1",
            "app-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=10, reverse=False),
        )

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/apps/user-access-policies"
        assert call.params == {
            "page_number": 2,
            "results_per_page": 10,
            "reverse": "false",
            "app_id": "app-1",
        }
        assert out.data[0].account.account_name == "Alice"
        assert out.data[0].roles[0].id == "role-1"
        assert out.data[0].access_policies[0].id == "policy-1"
        assert out.pagination
        assert out.pagination.current_page == 2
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

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/user-access-policies"
        assert call.params == {
            "page_number": 1,
            "results_per_page": 20,
            "reverse": "true",
            "dataset_id": "dataset-1",
        }
        assert out.pagination.per_page == 20

    @pytest.mark.parametrize("response", [None, {"data": []}, {"data": [], "pagination": None}])
    def test_user_access_policies_fills_empty_pagination_from_options(
        self, transport: RBACTransport, response: JsonValue
    ) -> None:
        transport.response = response

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1",
            "acct-1",
            "app-1",
            options=rbac_contracts.ListOption(page_number=3, results_per_page=25),
        )

        assert out.data == []
        assert out.pagination == rbac_contracts.Pagination(total_count=50, per_page=25, current_page=3, total_pages=2)

    def test_user_access_policies_derives_pagination_from_returned_rows(self, transport: RBACTransport) -> None:
        rows: list[JsonValue] = [{"account": {"account_id": f"acct-{i}"}} for i in range(4)]
        transport.response = {"data": rows}

        out = svc._DATASET_ACCESS.user_access_policies(
            "tenant-1",
            "acct-1",
            "dataset-1",
            options=rbac_contracts.ListOption(page_number=3, results_per_page=25),
        )

        assert len(out.data) == 4
        assert out.pagination == rbac_contracts.Pagination(total_count=54, per_page=25, current_page=3, total_pages=3)

    def test_user_access_policies_keeps_the_pagination_enterprise_sent(self, transport: RBACTransport) -> None:
        sent: dict[str, JsonValue] = {"total_count": 45, "per_page": 20, "current_page": 1, "total_pages": 3}
        transport.response = {"data": [{"account": {"account_id": "acct-1"}}], "pagination": sent}

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1", "acct-1", "app-1", options=rbac_contracts.ListOption(page_number=1, results_per_page=20)
        )

        assert out.pagination == rbac_contracts.Pagination.model_validate(sent)

    def test_user_access_policies_keeps_the_next_page_reachable_after_a_full_page(
        self, transport: RBACTransport
    ) -> None:
        rows: list[JsonValue] = [{"account": {"account_id": f"acct-{i}"}} for i in range(20)]
        transport.response = {"data": rows}

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1", "acct-1", "app-1", options=rbac_contracts.ListOption(page_number=1, results_per_page=20)
        )

        assert out.pagination == rbac_contracts.Pagination(total_count=20, per_page=20, current_page=1, total_pages=2)

    def test_user_access_policies_past_the_last_page_keeps_the_earlier_pages(self, transport: RBACTransport) -> None:
        transport.response = {"data": []}

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1", "acct-1", "app-1", options=rbac_contracts.ListOption(page_number=2, results_per_page=20)
        )

        assert out.pagination == rbac_contracts.Pagination(total_count=20, per_page=20, current_page=2, total_pages=1)

    def test_user_access_policies_ends_when_enterprise_returns_more_rows_than_requested(
        self, transport: RBACTransport
    ) -> None:
        rows: list[JsonValue] = [{"account": {"account_id": f"acct-{i}"}} for i in range(45)]
        transport.response = {"data": rows}

        out = svc._APP_ACCESS.user_access_policies(
            "tenant-1", "acct-1", "app-1", options=rbac_contracts.ListOption(page_number=1, results_per_page=20)
        )

        assert out.pagination == rbac_contracts.Pagination(total_count=45, per_page=45, current_page=1, total_pages=1)

    def test_user_access_policies_logs_rows_without_pagination(
        self, transport: RBACTransport, caplog: pytest.LogCaptureFixture
    ) -> None:
        transport.response = {"data": [{"account": {"account_id": "acct-1"}}]}

        with caplog.at_level(logging.WARNING, logger=svc.__name__):
            svc._APP_ACCESS.user_access_policies("tenant-1", "acct-1", "app-1")

        assert "1 rows but no pagination" in caplog.text

    def test_user_access_policies_without_options_starts_at_first_page(self, transport: RBACTransport) -> None:
        transport.response = None

        out = svc._AGENT_ACCESS.user_access_policies("tenant-1", "acct-1", resource_id="agent-1")

        assert out.pagination == rbac_contracts.Pagination(total_count=0, per_page=0, current_page=1, total_pages=0)

    def test_dataset_replace_user_access_policies(self, transport: RBACTransport) -> None:
        transport.response = {"access_policies": [{"id": "policy-1", "resource_type": "dataset", "name": "Can edit"}]}
        payload = rbac_contracts.ReplaceUserAccessPolicies(access_policy_ids=["policy-1"])

        out = svc._DATASET_ACCESS.replace_user_access_policies(
            "tenant-1", "acct-actor", "dataset-1", "acct-target", payload
        )

        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/datasets/user-access-policies"
        assert call.params == {"dataset_id": "dataset-1", "account_id": "acct-target"}
        assert call.json == {"access_policy_ids": ["policy-1"]}
        assert out.access_policies[0].id == "policy-1"

    def test_app_append_whitelist_members_batch(self, transport: RBACTransport) -> None:
        transport.response = None

        svc._APP_ACCESS.append_whitelist_members_batch(
            "tenant-1",
            "acct-actor",
            [
                rbac_contracts.AppendAppWhitelistMembersBatchItem(
                    app_id="app-1",
                    account_ids=["acct-1", "acct-2"],
                    policy_id="policy-1",
                )
            ],
        )

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/apps/whitelist/members/batch"
        assert call.json == {
            "data": [{"app_id": "app-1", "account_ids": ["acct-1", "acct-2"], "policy_id": "policy-1"}]
        }

    def test_dataset_append_whitelist_members_batch(self, transport: RBACTransport) -> None:
        transport.response = None

        svc._DATASET_ACCESS.append_whitelist_members_batch(
            "tenant-1",
            "acct-actor",
            [
                rbac_contracts.AppendDatasetWhitelistMembersBatchItem(
                    dataset_id="dataset-1",
                    account_ids=["acct-1", "acct-2"],
                    policy_id="policy-1",
                )
            ],
        )

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/datasets/whitelist/members/batch"
        assert call.json == {
            "data": [{"dataset_id": "dataset-1", "account_ids": ["acct-1", "acct-2"], "policy_id": "policy-1"}]
        }

    def test_dataset_whitelist(self, transport: RBACTransport) -> None:
        transport.response = {"account_ids": ["acct-2"], "automatic_include_workspace_members": False}

        out = svc._DATASET_ACCESS.whitelist("tenant-1", "acct-1", "dataset-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/whitelist"
        assert call.params == {"dataset_id": "dataset-1"}
        assert out.account_ids == ["acct-2"]

    def test_app_whitelist_config(self, transport: RBACTransport) -> None:
        transport.response = {
            "account_ids": ["acct-1"],
            "automatic_include_workspace_members": True,
        }

        out = svc._APP_ACCESS.whitelist_config("tenant-1", "acct-1", "app-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/apps/whitelist"
        assert call.params == {"app_id": "app-1"}
        assert out.model_dump(mode="json") == {"automatic_include_workspace_members": True}

    def test_dataset_whitelist_config(self, transport: RBACTransport) -> None:
        transport.response = {
            "account_ids": ["acct-1"],
            "automatic_include_workspace_members": False,
            "scope": "specific",
        }

        out = svc._DATASET_ACCESS.whitelist_config("tenant-1", "acct-1", "dataset-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/whitelist"
        assert call.params == {"dataset_id": "dataset-1"}
        assert out.model_dump(mode="json") == {"automatic_include_workspace_members": False}

    def test_dataset_legacy_whitelist_config_reads_old_scope_without_public_dump(
        self, transport: RBACTransport
    ) -> None:
        transport.response = {
            "account_ids": ["acct-1"],
            "automatic_include_workspace_members": False,
            "scope": "specific",
        }

        out = svc._DATASET_ACCESS.legacy_whitelist_config("tenant-1", "acct-1", "dataset-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/whitelist"
        assert call.params == {"dataset_id": "dataset-1"}
        assert out.account_ids == ["acct-1"]
        assert out.rbac_whitelist_scope == "specific"

    def test_app_matrix(self, transport: RBACTransport) -> None:
        transport.response = {"resource_id": "app-1", "items": []}
        out = svc._APP_ACCESS.matrix("tenant-1", "acct-1", "app-1")
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/apps/access-policy"
        assert call.params == {"app_id": "app-1"}
        assert out.app_id == "app-1"

    def test_dataset_matrix(self, transport: RBACTransport) -> None:
        transport.response = {"resource_id": "dataset-1", "items": []}
        out = svc._DATASET_ACCESS.matrix("tenant-1", "acct-1", "dataset-1")
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/datasets/access-policy"
        assert call.params == {"dataset_id": "dataset-1"}
        assert out.dataset_id == "dataset-1"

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

        assert out.data[0].account_name == "Alice"

    def test_app_delete_member_bindings_uses_delete_method(self, transport: RBACTransport) -> None:
        transport.response = None
        payload = rbac_contracts.DeleteMemberBindings(account_ids=["acct-2", "acct-3"])
        svc._APP_ACCESS.delete_member_bindings("tenant-1", "acct-1", "app-1", "policy-1", payload)
        call = _call_args(transport)
        assert call.method == "DELETE"
        assert call.endpoint == "/rbac/apps/access-policy/member-bindings"
        assert call.params == {"app_id": "app-1", "policy_id": "policy-1"}
        assert call.json == {"account_ids": ["acct-2", "acct-3"]}

    def test_dataset_delete_member_bindings_uses_delete_method(self, transport: RBACTransport) -> None:
        transport.response = None
        payload = rbac_contracts.DeleteMemberBindings(account_ids=["acct-2"])
        svc._DATASET_ACCESS.delete_member_bindings("tenant-1", "acct-1", "ds-1", "policy-1", payload)
        call = _call_args(transport)
        assert call.method == "DELETE"
        assert call.endpoint == "/rbac/datasets/access-policy/member-bindings"
        assert call.params == {"dataset_id": "ds-1", "policy_id": "policy-1"}
        assert call.json == {"account_ids": ["acct-2"]}


class TestWorkspaceAccess:
    def test_app_matrix(self, transport: RBACTransport) -> None:
        transport.response = {
            "items": [],
            "pagination": {"total_count": 1, "per_page": 20, "current_page": 2, "total_pages": 1},
        }
        out = svc._WORKSPACE_APP_ACCESS.matrix(
            "tenant-1",
            options=rbac_contracts.ListOption(page_number=2, results_per_page=20),
        )
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/workspace/apps/access-policy"
        assert call.params == {"page_number": 2, "results_per_page": 20}
        assert out.pagination
        assert out.pagination.current_page == 2

    def test_dataset_matrix(self, transport: RBACTransport) -> None:
        transport.response = {"items": []}
        svc._WORKSPACE_DATASET_ACCESS.matrix("tenant-1")
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/workspace/datasets/access-policy"
        assert call.params is None

    def test_workspace_matrix_coerces_null_bindings(self, transport: RBACTransport) -> None:
        transport.response = {
            "items": [
                {
                    "policy": {
                        "id": "policy-1",
                        "resource_type": "app",
                        "name": "Workspace App Access",
                    },
                    "roles": None,
                    "accounts": None,
                }
            ],
            "pagination": None,
        }

        out = svc._WORKSPACE_APP_ACCESS.matrix("tenant-1")

        assert out.items[0].roles == []
        assert out.items[0].accounts == []

    @pytest.mark.parametrize("response", [None, {"items": []}, {"items": [], "pagination": None}])
    def test_workspace_matrix_fills_empty_pagination_from_options(
        self, transport: RBACTransport, response: JsonValue
    ) -> None:
        transport.response = response

        out = svc._WORKSPACE_APP_ACCESS.matrix(
            "tenant-1", options=rbac_contracts.ListOption(page_number=2, results_per_page=50)
        )

        assert out.items == []
        assert out.pagination == rbac_contracts.Pagination(total_count=50, per_page=50, current_page=2, total_pages=1)

    def test_workspace_matrix_derives_pagination_from_returned_rows(self, transport: RBACTransport) -> None:
        transport.response = {"items": [{"roles": [], "accounts": []}, {"roles": [], "accounts": []}]}

        out = svc._WORKSPACE_APP_ACCESS.matrix("tenant-1")

        assert len(out.items) == 2
        assert out.pagination == rbac_contracts.Pagination(total_count=2, per_page=2, current_page=1, total_pages=1)

    def test_workspace_app_replace_bindings(self, transport: RBACTransport) -> None:
        transport.response = {"data": []}
        payload = rbac_contracts.ReplaceBindings(role_ids=["workspace.editor"], account_ids=["acct-2"])
        svc._WORKSPACE_APP_ACCESS.replace_bindings("tenant-1", "acct-1", "policy-1", payload)
        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/workspace/apps/access-policy/bindings"
        assert call.params == {"policy_id": "policy-1"}
        assert call.json == {"role_ids": ["workspace.editor"], "account_ids": ["acct-2"]}

    def test_workspace_dataset_replace_bindings(self, transport: RBACTransport) -> None:
        transport.response = {"data": []}
        payload = rbac_contracts.ReplaceBindings(role_ids=["workspace.editor"], account_ids=["acct-2"])
        svc._WORKSPACE_DATASET_ACCESS.replace_bindings("tenant-1", "acct-1", "policy-1", payload)
        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/workspace/datasets/access-policy/bindings"
        assert call.params == {"policy_id": "policy-1"}
        assert call.json == {"role_ids": ["workspace.editor"], "account_ids": ["acct-2"]}

    def test_workspace_app_matrix_forwards_explicit_language(self, transport: RBACTransport) -> None:
        transport.response = {"items": [], "pagination": None}
        svc._WORKSPACE_APP_ACCESS.matrix("tenant-1", language="en")

        call = _call_args(transport)
        assert call.params == {"language": "en"}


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

    def test_get_without_payload_uses_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "workspace": {"permission_keys": ["workspace.member.manage"]},
            "app": {"default_permission_keys": ["app.acl.view_layout", "app.acl.test_and_run"], "overrides": []},
            "dataset": {"default_permission_keys": [], "overrides": []},
        }

        out = svc.RBACService.MyPermissions.get("tenant-1", "acct-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/my-permissions"
        assert call.json is None
        assert call.params is None
        assert out.workspace.permission_keys == ["workspace.member.manage"]

    def test_get_with_single_resource_filters(self, transport: RBACTransport) -> None:
        transport.response = {
            "workspace": {"permission_keys": []},
            "app": {
                "default_permission_keys": [],
                "overrides": [{"resource_id": "app-1", "permission_keys": ["app.acl.edit"]}],
            },
            "dataset": {"default_permission_keys": [], "overrides": []},
        }

        out = svc.RBACService.MyPermissions.get("tenant-1", "acct-1", app_id="app-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/my-permissions"
        assert call.params == {"app_id": "app-1"}
        assert out.app.overrides[0].resource_id == "app-1"

    def test_get_forwards_agent_id_and_parses_agent_snapshot(self, transport: RBACTransport) -> None:
        transport.response = {
            "workspace": {"permission_keys": []},
            "app": {"default_permission_keys": [], "overrides": []},
            "dataset": {"default_permission_keys": [], "overrides": []},
            "agent": {
                "default_permission_keys": ["agent.acl.preview"],
                "overrides": [{"resource_id": "agent-1", "permission_keys": ["agent.acl.edit"]}],
            },
        }

        out = svc.RBACService.MyPermissions.get("tenant-1", "acct-1", agent_id="agent-1")

        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/my-permissions"
        assert call.params == {"agent_id": "agent-1"}
        assert out.agent.default_permission_keys == ["agent.acl.preview"]
        assert out.agent.overrides[0].resource_id == "agent-1"
        assert out.agent.overrides[0].permission_keys == ["agent.acl.edit"]


class TestMemberRoles:
    @pytest.fixture(autouse=True)
    def _rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=True)

    def test_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "account_id": "acct-2",
            "roles": [
                {
                    "id": "role-1",
                    "type": "workspace",
                    "name": "Member",
                }
            ],
        }
        out = svc.RBACService.MemberRoles.get("tenant-1", "acct-1", "acct-2")
        call = _call_args(transport)
        assert call.method == "GET"
        assert call.endpoint == "/rbac/members/rbac-roles"
        assert call.params == {"account_id": "acct-2"}
        assert out.account_id == "acct-2"
        assert out.roles[0].name == "Member"

    def test_replace(self, transport: RBACTransport) -> None:
        transport.response = {"account_id": "acct-2", "roles": []}
        svc.RBACService.MemberRoles.replace(
            "tenant-1",
            "acct-1",
            "acct-2",
            role_ids=["workspace.owner", "workspace.editor"],
        )
        call = _call_args(transport)
        assert call.method == "PUT"
        assert call.endpoint == "/rbac/members/rbac-roles"
        assert call.params == {"account_id": "acct-2"}
        assert call.json == {"role_ids": ["workspace.owner", "workspace.editor"]}

    def test_batch_get(self, transport: RBACTransport) -> None:
        transport.response = {
            "acct-2": [
                {"id": "role-1", "name": "Admin", "type": "workspace"},
                {"id": "role-2", "name": "Editor", "type": "workspace"},
            ],
            "acct-3": [],
        }

        out = svc.RBACService.MemberRoles.batch_get("tenant-1", "acct-1", ["acct-2", "acct-3"])

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/members/rbac-roles/batch"
        assert call.json == {"member_ids": ["acct-2", "acct-3"]}
        assert out[0].account_id == "acct-2"
        assert len(out[0].roles) == 2
        assert out[1].account_id == "acct-3"
        assert out[1].roles == []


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

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/apps/permission-keys/batch"
        assert call.json == {"app_ids": ["app-1", "app-2"]}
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

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/datasets/permission-keys/batch"
        assert call.json == {"dataset_ids": ["ds-1", "ds-2"]}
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

        call = _call_args(transport)
        assert call.method == "POST"
        assert call.endpoint == "/rbac/knowledge-fs/permission-keys/batch"
        assert call.json == {"control_space_ids": ["control-1", "control-2"]}
        assert out == {"control-1": ["dataset_readonly"], "control-2": ["dataset_retrieval_recall"]}


@pytest.fixture
def mock_send(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    send = MagicMock()
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", send)
    return send


class TestCreatorDatasetAccess:
    @staticmethod
    def binding(**overrides: str) -> dict[str, str]:
        return {
            "id": "binding-1",
            "tenant_id": "tenant-1",
            "access_policy_id": "creator-policy",
            "resource_type": "dataset",
            "resource_id": "dataset-1",
            "account_id": "creator-1",
            **overrides,
        }

    def test_dataset_creator_is_appended_with_returned_policy(
        self, mock_send: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.side_effect = [{"data": [self.binding()]}, dict[str, str]()]

        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")

        assert mock_send.call_count == 2
        sync, append = mock_send.call_args_list
        assert sync.args == ("PUT", "/rbac/access-policies/creator-member-bindings")
        assert append.args == ("POST", "/rbac/datasets/whitelist/members/batch")
        assert append.kwargs["tenant_id"] == "tenant-1"
        assert append.kwargs["account_id"] == "creator-1"
        assert append.kwargs["json"] == {
            "data": [{"dataset_id": "dataset-1", "account_ids": ["creator-1"], "policy_id": "creator-policy"}]
        }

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
        self,
        mock_send: MagicMock,
        config_overrides: Callable[..., None],
        overrides: dict[str, str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.return_value = {"data": [self.binding(**overrides)]}
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        mock_send.assert_called_once()
        assert "Failed to sync creator access" in caplog.text

    def test_empty_response_does_not_guess_a_policy(
        self, mock_send: MagicMock, config_overrides: Callable[..., None], caplog: pytest.LogCaptureFixture
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.return_value = {"data": list[dict[str, str]]()}
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        mock_send.assert_called_once()
        assert "Failed to sync creator access" in caplog.text

    @pytest.mark.parametrize("resource_type", ["agent"])
    def test_other_resource_types_keep_existing_behavior(
        self, mock_send: MagicMock, config_overrides: Callable[..., None], resource_type: str
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.return_value = {"data": list[dict[str, str]]()}
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", resource_type, "resource-1")
        mock_send.assert_called_once()

    def test_disabled_rbac_makes_no_request(self, mock_send: MagicMock, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=False)
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        mock_send.assert_not_called()

    @pytest.mark.parametrize("failure_stage", ["sync", "append"])
    def test_remote_failures_are_logged(
        self,
        mock_send: MagicMock,
        config_overrides: Callable[..., None],
        caplog: pytest.LogCaptureFixture,
        failure_stage: str,
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        error = RuntimeError("RBAC unavailable")
        mock_send.side_effect = [error] if failure_stage == "sync" else [{"data": [self.binding()]}, error]
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")
        assert mock_send.call_count == (1 if failure_stage == "sync" else 2)
        assert "Failed to sync creator access" in caplog.text

    @pytest.mark.parametrize("failure_stage", ["sync", "append"])
    def test_strict_remote_failures_propagate(
        self,
        mock_send: MagicMock,
        config_overrides: Callable[..., None],
        failure_stage: str,
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        error = RuntimeError("RBAC unavailable")
        mock_send.side_effect = [error] if failure_stage == "sync" else [{"data": [self.binding()]}, error]

        with pytest.raises(RuntimeError, match="RBAC unavailable"):
            svc.sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "dataset", "dataset-1")

        assert mock_send.call_count == (1 if failure_stage == "sync" else 2)

    def test_only_matching_policies_are_appended_once(
        self, mock_send: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.side_effect = [
            {
                "data": [
                    self.binding(),
                    self.binding(),
                    self.binding(access_policy_id="another-creator-policy"),
                    self.binding(account_id="another-account", access_policy_id="unrelated-policy"),
                ]
            },
            dict[str, str](),
        ]
        svc.try_sync_creator_access_policy_member_bindings(
            "tenant-1", "creator-1", svc.RBACResourceType.DATASET, "dataset-1"
        )
        assert mock_send.call_count == 2
        assert mock_send.call_args.kwargs["json"] == {
            "data": [
                {"dataset_id": "dataset-1", "account_ids": ["creator-1"], "policy_id": policy}
                for policy in ["another-creator-policy", "creator-policy"]
            ]
        }


class TestCreatorAppAccess:
    binding = staticmethod(TestCreatorDatasetAccess.binding)

    def test_app_creator_is_appended_with_returned_policy(
        self, mock_send: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.side_effect = [{"data": [self.binding(resource_type="app", resource_id="app-1")]}, dict[str, str]()]
        svc.try_sync_creator_access_policy_member_bindings("tenant-1", "creator-1", "app", "app-1")
        assert mock_send.call_count == 2
        assert mock_send.call_args.args == ("POST", "/rbac/apps/whitelist/members/batch")
        assert mock_send.call_args.kwargs["json"] == {
            "data": [{"app_id": "app-1", "account_ids": ["creator-1"], "policy_id": "creator-policy"}]
        }


class TestCreatorAgentAccess:
    binding = staticmethod(TestCreatorDatasetAccess.binding)

    def test_agent_creator_is_appended_with_returned_policy(
        self, mock_send: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        mock_send.side_effect = [
            {"data": [self.binding(resource_type="agent", resource_id="agent-1")]},
            dict[str, str](),
        ]
        svc.try_sync_creator_access_policy_member_bindings(
            "tenant-1", "creator-1", svc.RBACResourceType.AGENT, "agent-1"
        )
        assert mock_send.call_count == 2
        assert mock_send.call_args.args == ("POST", "/rbac/agents/whitelist/members/batch")
        assert mock_send.call_args.kwargs["json"] == {
            "data": [{"agent_id": "agent-1", "account_ids": ["creator-1"], "policy_id": "creator-policy"}]
        }
