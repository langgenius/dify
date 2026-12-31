import json
from collections.abc import Callable, Iterator

import click
import pytest
from click.testing import CliRunner
from pydantic import JsonValue
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from commands import rbac
from configs import dify_config
from enums.account import TenantAccountRole
from models import DatasetPermission, DatasetPermissionEnum, TenantAccountJoin
from models.agent import Agent, AgentScope, AgentSource
from services.enterprise.base import EnterpriseRequest
from tests.helpers.unit.model_factories import make_app, make_dataset, make_tenant
from tests.helpers.unit.rbac_fakes import RBACDomain, RBACTransport, RecordedRequest

"""Exercise migration queries against SQLite and the shared RBAC transport fake."""


def _events(output: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


def _at(value: object, *keys: str) -> object:
    for key in keys:
        assert isinstance(value, dict)
        value = value[key]
    return value


def _seed_agent(domain: RBACDomain) -> None:
    with domain.sessions.begin() as session:
        session.add(make_tenant(tenant_id="t1"))
        session.add(
            Agent(
                id="ag1",
                tenant_id="t1",
                name="Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                created_by="c1",
            )
        )
        for index, account_id in enumerate(("owner-1", "m1", "admin-1", "m2", "m3")):
            membership = TenantAccountJoin(tenant_id="t1", account_id=account_id, role=TenantAccountRole.NORMAL)
            membership.id = f"membership-{index}"
            session.add(membership)
        session.add(TenantAccountJoin(tenant_id="other", account_id="foreign", role=TenantAccountRole.NORMAL))
    domain.transport.responses["/rbac/agents/whitelist"] = {"rbac_whitelist_scope": "all"}
    # Remote RBAC bindings protect administrators even when the local role is normal.
    domain.transport.responses["/rbac/members/rbac-roles/batch"] = {
        f"{role_tag}-1": [
            {
                "id": f"role-{role_tag}",
                "type": "workspace",
                "category": "global_system_default",
                "name": role_tag,
                "is_builtin": True,
                "role_tag": role_tag,
            }
        ]
        for role_tag in ("owner", "admin")
    }


class TestRbacAgentMigrationCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def migration_database(monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain) -> None:
        monkeypatch.setattr(rbac.session_factory, "create_session", rbac_domain.sessions)

    @staticmethod
    def test_apply_flag_writes_and_reports_applied(rbac_domain: RBACDomain) -> None:
        with rbac_domain.sessions.begin() as session:
            session.add_all([make_tenant(tenant_id="t1"), make_tenant(tenant_id="t2")])
        rbac_domain.transport.response = {
            "roles": [{"role_id": "r1", "role_name": "ops", "added_keys": ["agent.create"]}]
        }

        result = CliRunner().invoke(rbac.migrate_agent_permissions_to_rbac, ["--apply"])

        assert result.exit_code == 0, result.output
        assert len(rbac_domain.transport.requests) == 2
        for request in rbac_domain.transport.requests:
            assert (request.method, request.endpoint) == ("POST", "/rbac/migrations/agent-manage-roles")
            assert request.json == {"apply": True}
        events = _events(result.output)
        assert [event["event"] for event in events] == ["agent_manage_role_migration_applied"] * 2
        assert {event["tenant_id"] for event in events} == {"t1", "t2"}
        assert "changed" in result.output

    @staticmethod
    def test_agent_bootstrap_apply_writes_whitelist_member_batches_and_creator_sync(rbac_domain: RBACDomain) -> None:
        _seed_agent(rbac_domain)

        result = CliRunner().invoke(rbac.migrate_agent_permissions_to_rbac, ["--apply", "--member-batch-size", "2"])

        assert result.exit_code == 0, result.output
        assert [event["event"] for event in _events(result.output)] == ["agent_access_bootstrap_applied"]
        assert _events(result.output)[0]["dry_run"] is False
        role_queries = [
            request
            for request in rbac_domain.transport.requests
            if request.endpoint == "/rbac/members/rbac-roles/batch"
        ]
        assert [request.json for request in role_queries] == [
            {"member_ids": ["owner-1", "m1"]},
            {"member_ids": ["admin-1", "m2"]},
            {"member_ids": ["m3"]},
        ]
        for request in role_queries:
            assert (request.method, request.tenant_id, request.account_id) == ("POST", "t1", "c1")
        writes = [request for request in rbac_domain.transport.requests if request.method == "PUT"]
        assert [request.endpoint for request in writes] == [
            "/rbac/agents/user-access-policies",
            "/rbac/agents/user-access-policies",
            "/rbac/agents/user-access-policies",
            "/rbac/access-policies/creator-member-bindings",
            "/rbac/agents/whitelist",
        ]
        first, second, third, creator, whitelist = writes
        for request in writes:
            assert (request.tenant_id, request.account_id) == ("t1", "c1")
        for request, account_ids in ((first, ["m1"]), (second, ["m2"]), (third, ["m3"])):
            assert request.params == {"agent_id": "ag1", "account_id": None}
            assert request.json == {"account_ids": account_ids, "access_policy_ids": ["default"]}
        assert creator.params == {"resource_type": "agent", "agent_id": "ag1"}
        assert whitelist.params == {"agent_id": "ag1"}
        assert whitelist.json == {"automatic_include_workspace_members": True}
        assert "1 agent(s) changed, 0 already initialised" in result.output

    @staticmethod
    def test_agent_bootstrap_is_idempotent_on_a_second_apply(rbac_domain: RBACDomain) -> None:
        _seed_agent(rbac_domain)
        first = CliRunner().invoke(rbac.migrate_agent_permissions_to_rbac, ["--apply"])
        assert first.exit_code == 0, first.output
        assert any(request.method == "PUT" for request in rbac_domain.transport.requests)
        rbac_domain.transport.requests.clear()
        rbac_domain.transport.responses["/rbac/migrations/agent-access-state"] = {"configured_agent_ids": ["ag1"]}

        result = CliRunner().invoke(rbac.migrate_agent_permissions_to_rbac, ["--apply"])

        assert result.exit_code == 0, result.output
        events = _events(result.output)
        assert [event["event"] for event in events] == ["agent_access_bootstrap_skipped"]
        assert events[0]["reason"] == "already_initialized"
        assert not any(request.method == "PUT" for request in rbac_domain.transport.requests)
        assert "0 agent(s) changed, 1 already initialised" in result.output


class TestRbacMemberMigrationCases:
    @staticmethod
    @pytest.mark.parametrize("workers", [1, 2])
    def test_member_migration_uses_shared_remote_adapter_without_write_sessions(
        monkeypatch: pytest.MonkeyPatch, rbac_domain: RBACDomain, workers: int
    ) -> None:
        def batches(
            tenant_id: str | None, *, db_batch_size: int, api_batch_size: int
        ) -> Iterator[tuple[str, str, list[tuple[str, str]]]]:
            assert tenant_id is None
            assert db_batch_size > 0
            assert api_batch_size > 0
            yield "workspace", "owner", [("first", "editor"), ("second", "normal")]

        def unexpected_session() -> None:
            raise AssertionError("A remote role replacement must not open a database session")

        monkeypatch.setattr(rbac, "_iter_tenant_member_batches", batches)
        monkeypatch.setattr(
            rbac, "_resolve_builtin_role_ids", lambda *_args: {"editor": "role-editor", "normal": "role-normal"}
        )
        monkeypatch.setattr(rbac.RBACService.MemberRoles, "batch_get", lambda **_kwargs: [])
        monkeypatch.setattr(rbac.session_factory, "create_session", unexpected_session)
        rbac_domain.transport.response = {"account_id": "member", "roles": []}

        result = CliRunner().invoke(rbac.migrate_member_roles_to_rbac, ["--workers", str(workers)])

        assert result.exit_code == 0, result.output
        sent = rbac_domain.transport.requests
        assert len(sent) == 2
        for request in sent:
            assert (request.method, request.endpoint) == ("PUT", "/rbac/members/rbac-roles")
            assert (request.tenant_id, request.account_id) == ("workspace", "owner")
            assert request.params is not None
            expected_role = "role-editor" if request.params["account_id"] == "first" else "role-normal"
            assert request.json == {"role_ids": [expected_role]}
        assert {request.params["account_id"] for request in sent if request.params} == {"first", "second"}


def _policy_page(
    policies: dict[str, list[str]],
    *,
    total_pages: int | None = 1,
    total_count: int | None = None,
    current_page: int | None = None,
    per_page: int | None = None,
) -> dict[str, JsonValue]:
    """Build one RBAC policy page, omitting pagination fields whose values are absent."""
    pagination: dict[str, JsonValue] = {}
    if total_pages is not None:
        pagination["total_pages"] = total_pages
    if total_count is not None:
        pagination["total_count"] = total_count
    if current_page is not None:
        pagination["current_page"] = current_page
    if per_page is not None:
        pagination["per_page"] = per_page
    return {
        "data": [
            {
                "account": {"account_id": account_id},
                "access_policies": [
                    {"id": policy_id, "resource_type": "app", "name": policy_id} for policy_id in policy_ids
                ],
            }
            for account_id, policy_ids in policies.items()
        ],
        "pagination": pagination,
    }


def _responses_in_order(*responses: JsonValue | Exception) -> Callable[[RecordedRequest], JsonValue]:
    """Return or raise each scripted outcome once, failing on an unexpected extra request."""
    pending = iter(responses)

    def respond(_request: RecordedRequest) -> JsonValue:
        response = next(pending)
        if isinstance(response, Exception):
            raise response
        return response

    return respond


def _resource_requests(
    transport: RBACTransport, resource_type: str, operation: str = "", *, method: str | None = None
) -> list[RecordedRequest]:
    """Return resource requests in their original order, optionally filtered by operation and method."""
    prefix = f"/rbac/{resource_type}s/"
    return [
        request
        for request in transport.requests
        if (request.endpoint == prefix + operation if operation else request.endpoint.startswith(prefix))
        and (method is None or request.method == method)
    ]


def _policy_binding(request: RecordedRequest) -> tuple[object, object]:
    """Read the target account and policy IDs from a recorded policy replacement."""
    assert request.params is not None
    assert request.json is not None
    return request.params["account_id"], request.json["access_policy_ids"]


def _whitelist_request(
    resource_type: str, resource_id: str, automatic_include: bool | None, *, operator: str = "creator"
) -> RecordedRequest:
    """Describe the expected whitelist read or replacement by the given operator in workspace t1."""
    return RecordedRequest(
        method="GET" if automatic_include is None else "PUT",
        endpoint=f"/rbac/{resource_type}s/whitelist",
        tenant_id="t1",
        account_id=operator,
        json=None if automatic_include is None else {"automatic_include_workspace_members": automatic_include},
        params={f"{resource_type}_id": resource_id},
        timeout=dify_config.ENTERPRISE_RBAC_REQUEST_TIMEOUT,
    )


def _policy_request(
    resource_type: str, account_id: str, policy_ids: list[str], *, operator: str = "creator"
) -> RecordedRequest:
    """Describe a single-account policy replacement on the fixture resource by the given operator."""
    payload: dict[str, object] = {"access_policy_ids": policy_ids}
    if resource_type == "app":
        no_account_ids: list[str] = []
        payload["account_ids"] = no_account_ids
    return RecordedRequest(
        method="PUT",
        endpoint=f"/rbac/{resource_type}s/user-access-policies",
        tenant_id="t1",
        account_id=operator,
        json=payload,
        params={f"{resource_type}_id": resource_type, "account_id": account_id},
        timeout=dify_config.ENTERPRISE_RBAC_REQUEST_TIMEOUT,
    )


def _workspace_role(account_id: str, name: str, is_builtin: bool, tag: str) -> dict[str, JsonValue]:
    """Build a workspace role response with the requested name, tag and builtin status."""
    return {
        "id": account_id,
        "type": "workspace",
        "category": "global_system_default",
        "name": name,
        "is_builtin": is_builtin,
        "role_tag": tag,
    }


class TestRbacAutomaticIncludeCases:
    @staticmethod
    @pytest.fixture
    def transport(monkeypatch: pytest.MonkeyPatch) -> RBACTransport:
        """Run the real RBAC adapters against recorded responses with no external transport."""
        roles_endpoint = "/rbac/members/rbac-roles/batch"
        transport = RBACTransport(
            responses={
                "/rbac/apps/whitelist": {"automatic_include_workspace_members": False},
                "/rbac/datasets/whitelist": {"automatic_include_workspace_members": False},
                roles_endpoint: {role: [_workspace_role(role, role, True, role)] for role in ("owner", "admin")},
            }
        )

        def get_roles(request: RecordedRequest) -> JsonValue:
            assert request.tenant_id == "t1"
            assert request.account_id
            assert request.json is not None
            member_ids = request.json["member_ids"]
            roles = transport.responses[roles_endpoint]
            assert isinstance(member_ids, list)
            assert isinstance(roles, dict)
            return {member_id: role for member_id, role in roles.items() if member_id in member_ids}

        transport.request_handlers["POST", roles_endpoint] = get_roles
        monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
        monkeypatch.setattr(dify_config, "RBAC_ENABLED", False)
        return transport

    @staticmethod
    @pytest.mark.parametrize(
        ("command", "legacy_scope"),
        [
            (rbac.migrate_only_me_resource_whitelist_scopes_to_automatic_include, "only_me"),
            (rbac.migrate_resource_whitelist_scopes_to_automatic_include, "all"),
        ],
    )
    def test_migration_without_flag_still_enables_inclusion_and_binds_workspace_members(
        command: click.Command,
        legacy_scope: str,
        transport: RBACTransport,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="editor"))
            session.add_all(
                TenantAccountJoin(tenant_id="t1", account_id=account_id, role=TenantAccountRole.NORMAL)
                for account_id in ("member", "owner", "admin")
            )
        transport.responses["/rbac/apps/whitelist"] = {"rbac_whitelist_scope": legacy_scope}

        result = CliRunner().invoke(command, ["--apply", "--resource-type", "app"])

        assert result.exit_code == 0, result.output
        whitelist = _resource_requests(transport, "app", "whitelist", method="PUT")[-1]
        assert whitelist.json == {"automatic_include_workspace_members": True}
        policies = _resource_requests(transport, "app", "user-access-policies", method="PUT")[-1]
        assert policies.json == {"account_ids": ["member"], "access_policy_ids": ["default"]}
        assert not _resource_requests(transport, "app", "user-access-policies", method="GET")

    @staticmethod
    def test_scope_migration_skips_missing_scope_and_empty_binding_write(
        transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """An absent scope skips the app, and an empty specific scope writes only the whitelist."""
        with sqlite_session_factory.begin() as session:
            for app_id in ("a-missing-scope", "b-no-members"):
                session.add(make_app(app_id=app_id, tenant_id="t1", maintainer="creator"))
        transport.request_handlers["GET", "/rbac/apps/whitelist"] = _responses_in_order(
            {"automatic_include_workspace_members": False}, {"rbac_whitelist_scope": "specific"}
        )

        result = CliRunner().invoke(
            rbac.migrate_resource_whitelist_scopes_to_automatic_include, ["--resource-type", "app", "--apply"]
        )

        assert result.exit_code == 0, result.output
        assert transport.requests == [
            _whitelist_request("app", "a-missing-scope", None),
            _whitelist_request("app", "b-no-members", None),
            _whitelist_request("app", "b-no-members", False),
        ]
        skipped, change = _events(result.output)
        assert (skipped["event"], skipped["resource_id"], skipped["reason"]) == (
            "resource_whitelist_scope_migration_skipped",
            "a-missing-scope",
            "missing_legacy_scope",
        )
        no_accounts: list[str] = []
        assert change["resource_id"] == "b-no-members"
        assert _at(change, "after", "default_policy_account_ids") == no_accounts
        assert "Scanned 2 resources, migrated 1, wrote 0 default-policy batches." in result.output

    @staticmethod
    def test_only_me_migration_skips_other_scopes(
        transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """With the keep-off flag absent, applying the only-me migration leaves specific scope untouched."""
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        transport.responses["/rbac/apps/whitelist"] = {"rbac_whitelist_scope": "specific", "account_ids": ["member"]}

        result = CliRunner().invoke(
            rbac.migrate_only_me_resource_whitelist_scopes_to_automatic_include, ["--resource-type", "app", "--apply"]
        )

        assert result.exit_code == 0, result.output
        assert transport.requests == [_whitelist_request("app", "app", None)]
        assert not _events(result.output)
        assert "Scanned 1 resources, migrated 0, wrote 0 default-policy batches." in result.output

    @staticmethod
    @pytest.mark.parametrize(
        "command",
        [
            rbac.migrate_only_me_resource_whitelist_scopes_to_automatic_include,
            rbac.migrate_resource_whitelist_scopes_to_automatic_include,
        ],
    )
    @pytest.mark.parametrize("dry_run", [True, False])
    def test_scope_migration_flag_replays_all_pages_and_keeps_explicit_members(
        command: click.Command, dry_run: bool, transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
            session.add(TenantAccountJoin(tenant_id="t1", account_id="unrelated", role=TenantAccountRole.NORMAL))
        transport.responses["/rbac/apps/whitelist"] = {
            "automatic_include_workspace_members": False,
            "rbac_whitelist_scope": "specific",
            "account_ids": ["explicit", "admin"],
        }
        transport.request_handlers["GET", "/rbac/apps/user-access-policies"] = _responses_in_order(
            _policy_page({"explicit": ["edit"], "owner": ["custom"], "unrelated": []}, total_pages=2),
            _policy_page({"current": ["default"], "admin": ["custom"]}, total_pages=2),
        )
        args = ["--keep-automatic-include-off", "--resource-type", "app"]

        result = CliRunner().invoke(command, args if dry_run else [*args, "--apply"])

        assert result.exit_code == 0, result.output
        expected = {"creator": ["default"], "current": ["default"], "explicit": ["default", "edit"]}
        assert _events(result.output)[0]["after"] == {
            "automatic_include_workspace_members": False,
            "default_policy_member_source": "legacy_specific_members_and_maintainer",
            "default_policy_account_ids": ["creator", "explicit"],
            "user_access_policy_ids": expected,
        }
        reads = _resource_requests(transport, "app", "user-access-policies", method="GET")
        assert [(request.params or {}).get("page_number") for request in reads] == [1, 2]
        if dry_run:
            assert not _resource_requests(transport, "app", method="PUT")
        else:
            assert _resource_requests(transport, "app")[3:] == [
                _whitelist_request("app", "app", None),
                _whitelist_request("app", "app", False),
                *[_policy_request("app", account_id, ids) for account_id, ids in expected.items()],
            ]

    @staticmethod
    def test_keep_off_scope_migration_adds_default_only_for_explicit_members_without_maintainer(
        transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """The workspace owner operates on an app without a maintainer and existing policies are preserved."""
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1"))
            session.add(TenantAccountJoin(tenant_id="t1", account_id="owner", role=TenantAccountRole.OWNER))
        transport.responses["/rbac/apps/whitelist"] = {
            "automatic_include_workspace_members": False,
            "rbac_whitelist_scope": "specific",
            "account_ids": ["explicit"],
        }
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page({"existing": ["edit"]})

        result = CliRunner().invoke(
            rbac.migrate_resource_whitelist_scopes_to_automatic_include,
            ["--keep-automatic-include-off", "--resource-type", "app", "--apply"],
        )

        assert result.exit_code == 0, result.output
        (change,) = _events(result.output)
        assert change["operator_account_id"] == "owner"
        assert _at(change, "after", "default_policy_account_ids") == ["explicit"]
        assert [request for request in transport.requests if request.method == "PUT"] == [
            _whitelist_request("app", "app", False, operator="owner"),
            _policy_request("app", "existing", ["edit"], operator="owner"),
            _policy_request("app", "explicit", ["default"], operator="owner"),
        ]

    @staticmethod
    @pytest.mark.parametrize(
        ("permission", "keep_off", "bindings"),
        [
            (DatasetPermissionEnum.ALL_TEAM, False, {}),
            (DatasetPermissionEnum.ALL_TEAM, True, {"maintainer": ["default"], "custom": ["editor"]}),
            (
                DatasetPermissionEnum.PARTIAL_TEAM,
                True,
                {"maintainer": ["default"], "custom": ["editor"], "partial": ["default"]},
            ),
        ],
    )
    def test_dataset_migration_keep_off_preserves_policies_and_partial_members(
        permission: DatasetPermissionEnum,
        keep_off: bool,
        bindings: dict[str, list[str]],
        transport: RBACTransport,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(
                make_dataset(
                    dataset_id="dataset",
                    tenant_id="t1",
                    created_by="creator",
                    maintainer="maintainer",
                    permission=permission,
                )
            )
            session.add(DatasetPermission(dataset_id="dataset", tenant_id="t1", account_id="partial"))
        transport.responses["/rbac/datasets/user-access-policies"] = _policy_page(
            {"custom": ["editor"], "admin": ["editor"]}
        )
        args = ["--keep-automatic-include-off"] if keep_off else []

        preview = CliRunner().invoke(rbac.migrate_dataset_permissions_to_rbac, args)
        assert preview.exit_code == 0, preview.output
        events = _events(preview.output)
        assert _at(events[0], "call", "kwargs", "payload", "automatic_include_workspace_members") is not keep_off
        assert {
            event["target_account_id"]: _at(event, "after", "rbac_user_access_policy_ids") for event in events[1:]
        } == bindings
        assert not _resource_requests(transport, "dataset", method="PUT")

        result = CliRunner().invoke(rbac.migrate_dataset_permissions_to_rbac, [*args, "--apply"])

        assert result.exit_code == 0, result.output
        assert _resource_requests(transport, "dataset", "whitelist", method="PUT") == [
            _whitelist_request("dataset", "dataset", not keep_off)
        ]
        writes = _resource_requests(transport, "dataset", "user-access-policies", method="PUT")
        assert dict(map(_policy_binding, writes)) == bindings

    @staticmethod
    @pytest.mark.parametrize("scope", ["specific", "all"])
    def test_repair_selects_members_and_dry_run_does_not_write(
        scope: str, transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_dataset(dataset_id="dataset", tenant_id="t1", maintainer="creator"))
            session.add(make_dataset(dataset_id="other", tenant_id="t2", maintainer="creator"))
        transport.responses["/rbac/datasets/whitelist"] = {
            "automatic_include_workspace_members": True,
            "rbac_whitelist_scope": scope,
            "account_ids": ["legacy", "legacy-without-policy", "owner"],
        }
        transport.responses["/rbac/datasets/user-access-policies"] = _policy_page(
            {
                "creator": ["default"],
                "custom": ["default", "edit"],
                "legacy": ["default"],
                "workspace-member": ["default"],
                "admin": ["edit"],
                "owner": ["edit"],
            }
        )
        args = ["--tenant-id", "t1", "--resource-type", "dataset", "--resource-id", "dataset", "--batch-size", "1"]

        result = CliRunner().invoke(rbac.turn_off_automatic_include, args)

        assert result.exit_code == 0, result.output
        assert _resource_requests(transport, "dataset", "whitelist", method="GET") == [
            _whitelist_request("dataset", "dataset", None),
            _whitelist_request("dataset", "dataset", None),
        ]
        assert not _resource_requests(transport, "dataset", method="PUT")
        change, summary = _events(result.output)
        expected = {"creator": ["default"], "custom": ["default", "edit"]}
        if scope == "specific":
            expected.update({"legacy": ["default"], "legacy-without-policy": ["default"]})
        assert _at(change, "after", "user_access_policy_ids") == expected
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (1, 0, 0)

        applied = CliRunner().invoke(rbac.turn_off_automatic_include, [*args, "--apply"])

        assert applied.exit_code == 0, applied.output
        assert _resource_requests(transport, "dataset", "whitelist", method="PUT") == [
            _whitelist_request("dataset", "dataset", False)
        ]
        writes = _resource_requests(transport, "dataset", "user-access-policies", method="PUT")
        assert dict(map(_policy_binding, writes)) == expected

    @staticmethod
    def test_repair_reuses_workspace_owner_for_apps_without_maintainers(
        transport: RBACTransport, sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Two apps without maintainers share one DB owner lookup and need no creator sync."""
        app_ids = ("a-first", "b-second")
        with sqlite_session_factory.begin() as session:
            session.add_all(make_app(app_id=app_id, tenant_id="t1") for app_id in app_ids)
            session.add(TenantAccountJoin(tenant_id="t1", account_id="owner", role=TenantAccountRole.OWNER))
        transport.responses["/rbac/apps/whitelist"] = {
            "automatic_include_workspace_members": True,
            "rbac_whitelist_scope": "all",
        }
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page({"member": ["default"]})
        owner_queries = 0

        def count_owner_query(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
            """Count SELECTs against workspace memberships during the command."""
            nonlocal owner_queries
            if "FROM tenant_account_joins" in statement:
                owner_queries += 1

        event.listen(sqlite_engine, "before_cursor_execute", count_owner_query)
        try:
            result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", count_owner_query)

        assert result.exit_code == 0, result.output
        assert owner_queries == 1
        first, second, summary = _events(result.output)
        for change, app_id in zip((first, second), app_ids, strict=True):
            assert (change["resource_id"], change["operator_account_id"]) == (app_id, "owner")
            assert _at(change, "after", "creator_account_id_to_sync") is None
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (2, 2, 0)
        assert [request for request in transport.requests if request.method == "PUT"] == [
            _whitelist_request("app", app_id, False, operator="owner") for app_id in app_ids
        ]

    @staticmethod
    def test_repair_recovers_failed_binding_write_and_processes_next_resource(
        transport: RBACTransport, monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            for app_id in ("a-first", "b-second", "c-already-off"):
                session.add(make_app(app_id=app_id, tenant_id="t1", maintainer="creator"))
        transport.request_handlers["GET", "/rbac/apps/whitelist"] = _responses_in_order(
            {"automatic_include_workspace_members": True},
            {},  # Legacy whitelist for a-first.
            {"automatic_include_workspace_members": True},
            {},  # Legacy whitelist for b-second.
            {"automatic_include_workspace_members": False},
        )
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page({"custom": ["edit"]})
        transport.request_handlers["PUT", "/rbac/apps/user-access-policies"] = _responses_in_order(
            RuntimeError("write failed"), None, None
        )
        monkeypatch.setattr(dify_config, "RBAC_ENABLED", True)
        creator_endpoint = "/rbac/access-policies/creator-member-bindings"
        transport.responses[creator_endpoint] = {
            "data": [
                {
                    "id": "creator-binding",
                    "tenant_id": "t1",
                    "resource_type": "app",
                    "resource_id": "b-second",
                    "account_id": "creator",
                    "access_policy_id": "default",
                }
            ]
        }

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        assert _resource_requests(transport, "app", "whitelist", method="PUT") == [
            _whitelist_request("app", "a-first", False),
            _whitelist_request("app", "a-first", True),
            _whitelist_request("app", "b-second", False),
        ]
        assert [request for request in transport.requests if request.endpoint == creator_endpoint] == [
            RecordedRequest(
                "PUT",
                creator_endpoint,
                "t1",
                "creator",
                None,
                {"resource_type": "app", "app_id": "b-second"},
                dify_config.ENTERPRISE_RBAC_REQUEST_TIMEOUT,
            )
        ]
        failure, success, summary = _events(result.output)
        assert failure["resource_id"] == "a-first"
        assert failure["error"] == "write failed"
        assert success["resource_id"] == "b-second"
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (2, 1, 1)

    @staticmethod
    def test_repair_attempts_every_account_and_reports_failed_restore(
        transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        transport.responses["/rbac/apps/whitelist"] = {"automatic_include_workspace_members": True}
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page(
            {"first": ["write", "edit"], "second": ["read"]}
        )
        transport.request_handlers["PUT", "/rbac/apps/user-access-policies"] = _responses_in_order(
            RuntimeError("write failed"),
            TimeoutError("restore failed"),
            None,
        )

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        writes = _resource_requests(transport, "app", "user-access-policies", method="PUT")
        assert list(map(_policy_binding, writes)) == [
            ("first", ["edit", "write"]),
            ("first", ["edit", "write"]),
            ("second", ["read"]),
        ]
        restore_failure, failure, _ = _events(result.output)
        assert restore_failure["event"] == "resource_user_access_policy_restore_failed"
        assert restore_failure["resource_id"] == "app"
        assert restore_failure["account_id"] == "first"
        assert restore_failure["policy_ids"] == ["edit", "write"]
        assert restore_failure["error"] == "restore failed"
        assert failure["error"] == "write failed"

    @staticmethod
    @pytest.mark.parametrize(
        "restore_error",
        [
            pytest.param(None, id="restored"),
            pytest.param(TimeoutError("whitelist restore failed"), id="restore-failed"),
        ],
    )
    def test_repair_restores_saved_policies_after_initial_whitelist_timeout(
        restore_error: TimeoutError | None, transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """After an initial timeout, replay saved bindings even if restoring the whitelist also fails."""
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        transport.responses["/rbac/apps/whitelist"] = {"automatic_include_workspace_members": True}
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page({"member": ["default"]})
        transport.request_handlers["PUT", "/rbac/apps/whitelist"] = _responses_in_order(
            TimeoutError("response timed out"), restore_error
        )

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        assert _resource_requests(transport, "app")[-3:] == [
            _whitelist_request("app", "app", False),
            _whitelist_request("app", "app", True),
            _policy_request("app", "member", ["default"]),
        ]
        events = _events(result.output)
        if restore_error is not None:
            restore_failure = events.pop(0)
            assert restore_failure == {
                "event": "resource_whitelist_restore_failed",
                "tenant_id": "t1",
                "operator_account_id": "creator",
                "resource_type": "app",
                "resource_id": "app",
                "automatic_include_workspace_members": True,
                "error": "whitelist restore failed",
            }
        failure, summary = events
        assert failure["event"] == "resource_automatic_include_turn_off_failed"
        assert failure["error"] == "response timed out"
        assert summary["failed_count"] == 1

    @staticmethod
    @pytest.mark.parametrize(
        ("command", "resource_type", "args"),
        [
            (rbac.migrate_resource_whitelist_scopes_to_automatic_include, "app", ["--resource-type", "app"]),
            (rbac.migrate_only_me_resource_whitelist_scopes_to_automatic_include, "app", ["--resource-type", "app"]),
            (rbac.migrate_dataset_permissions_to_rbac, "dataset", []),
        ],
    )
    @pytest.mark.parametrize("automatic_include", [True, False])
    def test_keep_off_migrations_restore_original_inclusion(
        command: click.Command,
        resource_type: str,
        args: list[str],
        automatic_include: bool,
        transport: RBACTransport,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
            session.add(
                make_dataset(
                    dataset_id="dataset",
                    tenant_id="t1",
                    created_by="creator",
                    permission=DatasetPermissionEnum.ALL_TEAM,
                )
            )
        transport.responses[f"/rbac/{resource_type}s/whitelist"] = {
            "automatic_include_workspace_members": automatic_include,
            "rbac_whitelist_scope": "only_me",
        }
        policies_endpoint = f"/rbac/{resource_type}s/user-access-policies"
        transport.responses[policies_endpoint] = _policy_page({"member": ["edit"]})
        error = RuntimeError("write failed")
        transport.request_handlers["PUT", policies_endpoint] = _responses_in_order(error, None)

        result = CliRunner().invoke(command, ["--keep-automatic-include-off", "--apply", *args])

        assert result.exit_code == 1, result.output
        assert result.exception is error
        assert _resource_requests(transport, resource_type)[-5:] == [
            _whitelist_request(resource_type, resource_type, None),
            _whitelist_request(resource_type, resource_type, False),
            _policy_request(resource_type, "creator", ["default"]),
            _whitelist_request(resource_type, resource_type, automatic_include),
            _policy_request(resource_type, "member", ["edit"]),
        ]

    @staticmethod
    def test_keep_off_protects_both_builtin_and_ui_admin_roles(
        transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="owner"))
        transport.responses["/rbac/apps/whitelist"] = {
            "automatic_include_workspace_members": False,
            "rbac_whitelist_scope": "specific",
            "account_ids": ["legacy-admin", "tagged-admin", "custom"],
        }
        transport.responses["/rbac/apps/user-access-policies"] = _policy_page(
            {account_id: ["edit"] for account_id in ("owner", "legacy-admin", "tagged-admin", "custom")}
        )
        transport.responses["/rbac/members/rbac-roles/batch"] = {
            account_id: [_workspace_role(account_id, name, is_builtin, tag)]
            for account_id, name, is_builtin, tag in (
                ("owner", "Owner", True, "owner"),
                ("legacy-admin", "ADMIN", True, ""),
                ("tagged-admin", "Administrator", False, "admin"),
                ("custom", "Admin", False, ""),
            )
        }

        result = CliRunner().invoke(
            rbac.migrate_resource_whitelist_scopes_to_automatic_include,
            ["--keep-automatic-include-off", "--resource-type", "app", "--apply"],
        )

        assert result.exit_code == 0, result.output
        assert _resource_requests(transport, "app", "user-access-policies", method="PUT") == [
            _policy_request("app", "custom", ["default", "edit"], operator="owner")
        ]

    @staticmethod
    @pytest.mark.parametrize(("total_pages", "complete"), [(None, True), (0, True), (0, False)])
    def test_repair_uses_total_count_and_refuses_incomplete_policy_pages(
        total_pages: int | None, complete: bool, transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="owner"))
        transport.responses["/rbac/apps/whitelist"] = {"automatic_include_workspace_members": True}
        total_count = 3 if complete else 4
        transport.request_handlers["GET", "/rbac/apps/user-access-policies"] = _responses_in_order(
            _policy_page({"first": ["edit"], "empty": []}, total_pages=total_pages, total_count=total_count),
            _policy_page({"second": ["read"]}, total_pages=None, total_count=total_count),
        )

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        reads = _resource_requests(transport, "app", "user-access-policies", method="GET")
        assert [(request.params or {}).get("page_number") for request in reads] == [1, 2]
        if complete:
            assert result.exit_code == 0, result.output
            assert [(request.method, request.endpoint) for request in _resource_requests(transport, "app")[-3:]] == [
                ("PUT", "/rbac/apps/whitelist"),
                ("PUT", "/rbac/apps/user-access-policies"),
                ("PUT", "/rbac/apps/user-access-policies"),
            ]
            writes = _resource_requests(transport, "app", "user-access-policies", method="PUT")
            assert dict(map(_policy_binding, writes)) == {"first": ["edit"], "second": ["read"]}
        else:
            assert result.exit_code == 1, result.output
            failure, summary = _events(result.output)
            assert failure["event"] == "resource_automatic_include_turn_off_failed"
            assert failure["resource_id"] == "app"
            assert summary["failed_count"] == 1
            assert not _resource_requests(transport, "app", method="PUT")

    @staticmethod
    @pytest.mark.parametrize(
        "pages",
        [
            pytest.param(({"pagination": None},), id="missing-pagination"),
            pytest.param((_policy_page({"first": ["edit"]}, total_pages=-1),), id="negative-total-pages"),
            pytest.param((_policy_page({"first": ["edit"]}, total_pages=0),), id="zero-pages-without-count"),
            pytest.param((_policy_page({"first": ["edit"]}, current_page=2),), id="wrong-current-page"),
            pytest.param(
                (
                    _policy_page({"first": ["edit"]}, total_pages=2),
                    _policy_page({"second": ["read"]}, total_pages=3),
                ),
                id="changed-total-pages",
            ),
            pytest.param(
                (
                    _policy_page({"first": ["edit"]}, total_pages=2, total_count=3),
                    _policy_page({"second": ["read"]}, total_pages=2, total_count=2),
                ),
                id="changed-total-count",
            ),
            pytest.param((_policy_page({"first": ["edit"]}, total_pages=2, per_page=2),), id="short-intermediate-page"),
            pytest.param(
                (_policy_page({"first": ["edit"]}, total_pages=2), {"pagination": None}), id="empty-second-page"
            ),
            pytest.param(
                (
                    _policy_page({"first": ["edit"]}, total_pages=2),
                    _policy_page({"first": ["read"]}, total_pages=2),
                ),
                id="duplicate-account",
            ),
        ],
    )
    def test_repair_rejects_malformed_policy_pages_without_writing(
        pages: tuple[dict[str, JsonValue], ...], transport: RBACTransport, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """An inconsistent policy snapshot makes apply report failure before any RBAC write."""
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        transport.responses["/rbac/apps/whitelist"] = {"automatic_include_workspace_members": True}
        transport.request_handlers["GET", "/rbac/apps/user-access-policies"] = _responses_in_order(*pages)

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        reads = _resource_requests(transport, "app", "user-access-policies", method="GET")
        assert len(reads) == len(pages)
        for page_number, request in enumerate(reads, start=1):
            assert request.params is not None
            assert request.params["page_number"] == page_number
        assert all(request.method == "GET" for request in transport.requests)
        failure, summary = _events(result.output)
        assert failure["event"] == "resource_automatic_include_turn_off_failed"
        assert failure["error"] == "Could not read all user access policies for app app"
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (1, 0, 1)

    @staticmethod
    @pytest.mark.parametrize(
        ("args", "error"),
        [
            (["--resource-id", "app"], "--resource-id requires --resource-type app or dataset"),
            (["--resource-type", "app", "--resource-id", ""], "--resource-id must be nonempty"),
        ],
    )
    def test_repair_validates_resource_id_filter(args: list[str], error: str, transport: RBACTransport) -> None:
        result = CliRunner().invoke(rbac.turn_off_automatic_include, args)

        assert result.exit_code == 2
        assert error in result.output
        assert transport.requests == []
