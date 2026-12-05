import json
from collections.abc import Iterator
from unittest.mock import Mock, call

import click
import pytest
from click.testing import CliRunner
from sqlalchemy.orm import Session, sessionmaker

from commands import rbac
from enums.account import TenantAccountRole
from models import DatasetPermission, DatasetPermissionEnum, TenantAccountJoin
from models.agent import Agent, AgentScope, AgentSource
from services.rbac.contracts import (
    MemberRolesResponse,
    Pagination,
    RBACRole,
    ReplaceMemberBindings,
    ReplaceUserAccessPolicies,
    ResourceUserAccessPoliciesResponse,
    ResourceWhitelistConfig,
    _ResourceWhitelistConfigSnapshot,
)
from tests.helpers.unit.model_factories import make_app, make_dataset, make_tenant
from tests.helpers.unit.rbac_fakes import RBACDomain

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


def _policy_page(policies: dict[str, list[str]], *, total_pages: int = 1) -> ResourceUserAccessPoliciesResponse:
    return ResourceUserAccessPoliciesResponse.model_validate(
        {
            "data": [
                {
                    "account": {"account_id": account_id},
                    "access_policies": [
                        {"id": policy_id, "resource_type": "app", "name": policy_id} for policy_id in policy_ids
                    ],
                }
                for account_id, policy_ids in policies.items()
            ],
            "pagination": {"total_pages": total_pages},
        }
    )


class TestRbacAutomaticIncludeCases:
    @staticmethod
    @pytest.fixture
    def service(monkeypatch: pytest.MonkeyPatch) -> Mock:
        rbac_service = Mock(spec=rbac.RBACService)
        rbac_service.AppAccess = Mock(spec=rbac.RBACService.AppAccess)
        rbac_service.DatasetAccess = Mock(spec=rbac.RBACService.DatasetAccess)
        rbac_service.MemberRoles = Mock(spec=rbac.RBACService.MemberRoles)
        for access in (rbac_service.AppAccess, rbac_service.DatasetAccess):
            access.whitelist_config.return_value = ResourceWhitelistConfig(automatic_include_workspace_members=False)

        def get_roles(*, tenant_id: str, account_id: str, member_account_ids: list[str]) -> list[MemberRolesResponse]:
            assert tenant_id == "t1"
            assert account_id
            return [
                MemberRolesResponse(
                    account_id=member_id,
                    roles=[
                        RBACRole(
                            id=member_id,
                            type="workspace",
                            category="global_system_default",
                            name=member_id,
                            is_builtin=True,
                            role_tag=member_id,
                        )
                    ],
                )
                for member_id in member_account_ids
                if member_id in {"owner", "admin"}
            ]

        rbac_service.MemberRoles.batch_get.side_effect = get_roles
        monkeypatch.setattr(rbac, "RBACService", rbac_service)
        return rbac_service

    @staticmethod
    @pytest.mark.parametrize(
        ("command", "legacy_scope"),
        [
            (rbac.migrate_only_me_resource_whitelist_scopes_to_automatic_include, "only_me"),
            (rbac.migrate_resource_whitelist_scopes_to_automatic_include, "all"),
        ],
    )
    def test_migration_without_flag_still_enables_inclusion_and_binds_workspace_members(
        command: click.Command, legacy_scope: str, service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="editor"))
            session.add_all(
                TenantAccountJoin(tenant_id="t1", account_id=account_id, role=TenantAccountRole.NORMAL)
                for account_id in ("member", "owner", "admin")
            )
        access = service.AppAccess
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot(
            rbac_whitelist_scope=legacy_scope
        )

        result = CliRunner().invoke(command, ["--apply", "--resource-type", "app"])

        assert result.exit_code == 0, result.output
        assert access.replace_whitelist.call_args.kwargs["payload"].automatic_include_workspace_members is True
        assert access.replace_user_access_policies.call_args.kwargs["payload"] == ReplaceUserAccessPolicies(
            account_ids=["member"], access_policy_ids=["default"]
        )
        access.user_access_policies.assert_not_called()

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
        command: click.Command, dry_run: bool, service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
            session.add(TenantAccountJoin(tenant_id="t1", account_id="unrelated", role=TenantAccountRole.NORMAL))
        access = service.AppAccess
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot(
            rbac_whitelist_scope="specific", account_ids=["explicit", "admin"]
        )
        access.user_access_policies.side_effect = [
            _policy_page({"explicit": ["edit"], "owner": ["custom"], "unrelated": []}, total_pages=2),
            _policy_page({"current": ["default"], "admin": ["custom"]}, total_pages=2),
        ]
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
        reads = [call_arg.kwargs["options"].page_number for call_arg in access.user_access_policies.call_args_list]
        assert reads == [1, 2]
        if dry_run:
            access.replace_whitelist.assert_not_called()
            access.replace_user_access_policies.assert_not_called()
        else:
            assert access.mock_calls[3:] == [
                call.whitelist_config("t1", "creator", "app"),
                call.replace_whitelist(
                    "t1", "creator", "app", ReplaceMemberBindings(automatic_include_workspace_members=False)
                ),
                *[
                    call.replace_user_access_policies(
                        "t1", "creator", "app", account_id, ReplaceUserAccessPolicies(access_policy_ids=ids)
                    )
                    for account_id, ids in expected.items()
                ],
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
        service: Mock,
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
        access = service.DatasetAccess
        access.user_access_policies.return_value = _policy_page({"custom": ["editor"], "admin": ["editor"]})
        args = ["--keep-automatic-include-off"] if keep_off else []

        preview = CliRunner().invoke(rbac.migrate_dataset_permissions_to_rbac, args)
        assert preview.exit_code == 0, preview.output
        events = _events(preview.output)
        assert _at(events[0], "call", "kwargs", "payload", "automatic_include_workspace_members") is not keep_off
        assert {
            event["target_account_id"]: _at(event, "after", "rbac_user_access_policy_ids") for event in events[1:]
        } == bindings
        access.replace_whitelist.assert_not_called()
        access.replace_user_access_policies.assert_not_called()

        result = CliRunner().invoke(rbac.migrate_dataset_permissions_to_rbac, [*args, "--apply"])

        assert result.exit_code == 0, result.output
        access.replace_whitelist.assert_called_once()
        replace_call = access.replace_whitelist.call_args
        assert (
            replace_call.args[-1] if keep_off else replace_call.kwargs["payload"]
        ).automatic_include_workspace_members is not keep_off
        assert {
            item.args[3]: item.args[4].access_policy_ids for item in access.replace_user_access_policies.call_args_list
        } == bindings

    @staticmethod
    @pytest.mark.parametrize("scope", ["specific", "all"])
    def test_repair_selects_members_and_dry_run_does_not_write(
        scope: str, service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_dataset(dataset_id="dataset", tenant_id="t1", maintainer="creator"))
            session.add(make_dataset(dataset_id="other", tenant_id="t2", maintainer="creator"))
        access = service.DatasetAccess
        access.whitelist_config.return_value = ResourceWhitelistConfig(automatic_include_workspace_members=True)
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot(
            rbac_whitelist_scope=scope, account_ids=["legacy", "legacy-without-policy", "owner"]
        )
        access.user_access_policies.return_value = _policy_page(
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
        access.whitelist_config.assert_called_once_with("t1", "creator", "dataset")
        access.replace_whitelist.assert_not_called()
        access.replace_user_access_policies.assert_not_called()
        change, summary = _events(result.output)
        expected = {"creator": ["default"], "custom": ["default", "edit"]}
        if scope == "specific":
            expected.update({"legacy": ["default"], "legacy-without-policy": ["default"]})
        assert _at(change, "after", "user_access_policy_ids") == expected
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (1, 0, 0)

        applied = CliRunner().invoke(rbac.turn_off_automatic_include, [*args, "--apply"])

        assert applied.exit_code == 0, applied.output
        access.replace_whitelist.assert_called_once_with(
            "t1", "creator", "dataset", ReplaceMemberBindings(automatic_include_workspace_members=False)
        )
        assert {
            item.args[3]: item.args[4].access_policy_ids for item in access.replace_user_access_policies.call_args_list
        } == expected

    @staticmethod
    def test_repair_recovers_failed_binding_write_and_processes_next_resource(
        service: Mock, monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            for app_id in ("a-first", "b-second", "c-already-off"):
                session.add(make_app(app_id=app_id, tenant_id="t1", maintainer="creator"))
        access = service.AppAccess
        access.whitelist_config.side_effect = [
            ResourceWhitelistConfig(automatic_include_workspace_members=flag) for flag in (True, True, False)
        ]
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot()
        access.user_access_policies.return_value = _policy_page({"custom": ["edit"]})
        access.replace_user_access_policies.side_effect = [RuntimeError("write failed"), None, None]
        creator_sync = Mock()
        monkeypatch.setattr(rbac, "sync_creator_access_policy_member_bindings", creator_sync)

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        assert [
            (item.args[2], item.args[3].automatic_include_workspace_members)
            for item in access.replace_whitelist.call_args_list
        ] == [("a-first", False), ("a-first", True), ("b-second", False)]
        creator_sync.assert_called_once_with("t1", "creator", "app", "b-second")
        failure, success, summary = _events(result.output)
        assert failure["resource_id"] == "a-first"
        assert failure["error"] == "write failed"
        assert success["resource_id"] == "b-second"
        assert (summary["target_count"], summary["changed_count"], summary["failed_count"]) == (2, 1, 1)

    @staticmethod
    def test_repair_attempts_every_account_and_reports_failed_restore(
        service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        access = service.AppAccess
        access.whitelist_config.return_value = ResourceWhitelistConfig(automatic_include_workspace_members=True)
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot()
        access.user_access_policies.return_value = _policy_page({"first": ["write", "edit"], "second": ["read"]})
        access.replace_user_access_policies.side_effect = [
            RuntimeError("write failed"),
            TimeoutError("restore failed"),
            None,
        ]

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        assert [
            (item.args[3], item.args[4].access_policy_ids)
            for item in access.replace_user_access_policies.call_args_list
        ] == [("first", ["edit", "write"]), ("first", ["edit", "write"]), ("second", ["read"])]
        restore_failure, failure, _ = _events(result.output)
        assert restore_failure["event"] == "resource_user_access_policy_restore_failed"
        assert restore_failure["resource_id"] == "app"
        assert restore_failure["account_id"] == "first"
        assert restore_failure["policy_ids"] == ["edit", "write"]
        assert restore_failure["error"] == "restore failed"
        assert failure["error"] == "write failed"

    @staticmethod
    def test_repair_restores_saved_policies_after_initial_whitelist_timeout(
        service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="creator"))
        access = service.AppAccess
        access.whitelist_config.return_value = ResourceWhitelistConfig(automatic_include_workspace_members=True)
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot()
        access.user_access_policies.return_value = _policy_page({"member": ["default"]})
        access.replace_whitelist.side_effect = [TimeoutError("response timed out"), None]

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert result.exit_code == 1, result.output
        assert access.mock_calls[-3:] == [
            call.replace_whitelist(
                "t1", "creator", "app", ReplaceMemberBindings(automatic_include_workspace_members=False)
            ),
            call.replace_whitelist(
                "t1", "creator", "app", ReplaceMemberBindings(automatic_include_workspace_members=True)
            ),
            call.replace_user_access_policies(
                "t1", "creator", "app", "member", ReplaceUserAccessPolicies(access_policy_ids=["default"])
            ),
        ]
        assert _events(result.output)[0]["error"] == "response timed out"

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
        service: Mock,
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
        access = service.AppAccess if resource_type == "app" else service.DatasetAccess
        access.whitelist_config.return_value = ResourceWhitelistConfig(
            automatic_include_workspace_members=automatic_include
        )
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot(rbac_whitelist_scope="only_me")
        access.user_access_policies.return_value = _policy_page({"member": ["edit"]})
        error = RuntimeError("write failed")
        access.replace_user_access_policies.side_effect = [error, None]

        result = CliRunner().invoke(command, ["--keep-automatic-include-off", "--apply", *args])

        assert result.exit_code == 1, result.output
        assert result.exception is error
        assert access.mock_calls[-5:] == [
            call.whitelist_config("t1", "creator", resource_type),
            call.replace_whitelist(
                "t1", "creator", resource_type, ReplaceMemberBindings(automatic_include_workspace_members=False)
            ),
            call.replace_user_access_policies(
                "t1", "creator", resource_type, "creator", ReplaceUserAccessPolicies(access_policy_ids=["default"])
            ),
            call.replace_whitelist(
                "t1",
                "creator",
                resource_type,
                ReplaceMemberBindings(automatic_include_workspace_members=automatic_include),
            ),
            call.replace_user_access_policies(
                "t1", "creator", resource_type, "member", ReplaceUserAccessPolicies(access_policy_ids=["edit"])
            ),
        ]

    @staticmethod
    def test_keep_off_protects_both_builtin_and_ui_admin_roles(
        service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="owner"))
        access = service.AppAccess
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot(
            rbac_whitelist_scope="specific", account_ids=["legacy-admin", "tagged-admin", "custom"]
        )
        access.user_access_policies.return_value = _policy_page(
            {account_id: ["edit"] for account_id in ("owner", "legacy-admin", "tagged-admin", "custom")}
        )
        service.MemberRoles.batch_get.side_effect = None
        service.MemberRoles.batch_get.return_value = [
            MemberRolesResponse(
                account_id=account_id,
                roles=[
                    RBACRole(
                        id=account_id,
                        type="workspace",
                        category="global_system_default",
                        name=name,
                        is_builtin=is_builtin,
                        role_tag=tag,
                    )
                ],
            )
            for account_id, name, is_builtin, tag in (
                ("owner", "Owner", True, "owner"),
                ("legacy-admin", "ADMIN", True, ""),
                ("tagged-admin", "Administrator", False, "admin"),
                ("custom", "Admin", False, ""),
            )
        ]

        result = CliRunner().invoke(
            rbac.migrate_resource_whitelist_scopes_to_automatic_include,
            ["--keep-automatic-include-off", "--resource-type", "app", "--apply"],
        )

        assert result.exit_code == 0, result.output
        access.replace_user_access_policies.assert_called_once_with(
            "t1", "owner", "app", "custom", ReplaceUserAccessPolicies(access_policy_ids=["default", "edit"])
        )

    @staticmethod
    @pytest.mark.parametrize(("total_pages", "complete"), [(None, True), (0, True), (0, False)])
    def test_repair_uses_total_count_and_refuses_incomplete_policy_pages(
        total_pages: int | None, complete: bool, service: Mock, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id="app", tenant_id="t1", maintainer="owner"))
        access = service.AppAccess
        access.whitelist_config.return_value = ResourceWhitelistConfig(automatic_include_workspace_members=True)
        access.legacy_whitelist_config.return_value = _ResourceWhitelistConfigSnapshot()
        total_count = 3 if complete else 4
        first = _policy_page({"first": ["edit"], "empty": []})
        first.pagination = Pagination(
            total_count=total_count, **({"total_pages": total_pages} if total_pages is not None else {})
        )
        second = _policy_page({"second": ["read"]})
        second.pagination = Pagination(total_count=total_count)
        access.user_access_policies.side_effect = [first, second]

        result = CliRunner().invoke(rbac.turn_off_automatic_include, ["--resource-type", "app", "--apply"])

        assert [item.kwargs["options"].page_number for item in access.user_access_policies.call_args_list] == [1, 2]
        if complete:
            assert result.exit_code == 0, result.output
            assert [item[0] for item in access.mock_calls[-3:]] == [
                "replace_whitelist",
                "replace_user_access_policies",
                "replace_user_access_policies",
            ]
            assert {
                item.args[3]: item.args[4].access_policy_ids
                for item in access.replace_user_access_policies.call_args_list
            } == {"first": ["edit"], "second": ["read"]}
        else:
            assert result.exit_code == 1, result.output
            failure, summary = _events(result.output)
            assert failure["event"] == "resource_automatic_include_turn_off_failed"
            assert failure["resource_id"] == "app"
            assert summary["failed_count"] == 1
            access.replace_whitelist.assert_not_called()
            access.replace_user_access_policies.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize(
        ("args", "error"),
        [
            (["--resource-id", "app"], "--resource-id requires --resource-type app or dataset"),
            (["--resource-type", "app", "--resource-id", ""], "--resource-id must be nonempty"),
        ],
    )
    def test_repair_validates_resource_id_filter(args: list[str], error: str, service: Mock) -> None:
        result = CliRunner().invoke(rbac.turn_off_automatic_include, args)

        assert result.exit_code == 2
        assert error in result.output
        assert service.mock_calls == []
