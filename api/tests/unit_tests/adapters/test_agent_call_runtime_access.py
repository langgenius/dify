"""Prove the execution principal cannot acquire the Parent creator's permissions."""

from dataclasses import replace
from typing import NamedTuple
from unittest.mock import Mock, create_autospec

import pytest

from adapters.agent_call_runtime_access import RuntimeAgentCallAccess
from core.rbac import RBACPermission, RBACResourceScope
from enums import WebAppAccessMode
from enums.account import TenantAccountRole
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app_scoped_end_user_repository import AppScopedEndUserRepo, EndUserRunAccess
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent_call_targets.contracts import TargetAccessUnavailableError
from services.agent_calls.contracts import (
    CallPolicyUnavailableError,
    ParentEntryPoint,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
)
from services.enterprise.rbac_service import RBACService
from services.entities.app_entities import AppAgentBinding
from services.rbac.resource_queries import ResourceQueryService
from services.webapp_access_query_service import WebAppAccessAppNotFoundError, WebAppAccessQueryService


class _AccessHarness(NamedTuple):
    access: RuntimeAgentCallAccess
    parents: Mock
    apps: Mock
    workspaces: Mock
    end_users: Mock
    webapp: Mock
    resources: Mock
    rbac: Mock


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> _AccessHarness:
    parents = create_autospec(SqlAlchemyAgentCallRepository, instance=True)
    apps = create_autospec(ConsoleAppRepository, instance=True)
    workspaces = create_autospec(WorkspaceRepository, instance=True)
    end_users = create_autospec(AppScopedEndUserRepo, instance=True)
    webapp = create_autospec(WebAppAccessQueryService, instance=True)
    resources = create_autospec(ResourceQueryService, instance=True)
    check_access = create_autospec(RBACService.CheckAccess.check, return_value=False)
    monkeypatch.setattr(RBACService.CheckAccess, "check", check_access)
    apps.has_active_app.return_value = True
    resources.get_agent_creator.return_value = "creator"
    resources.get_app_maintainer.return_value = "maintainer"
    workspaces.get_active_account_role.return_value = TenantAccountRole.EDITOR
    end_users.get_run_access.return_value = EndUserRunAccess(True, None, False)
    access = RuntimeAgentCallAccess(
        parents=parents,
        apps=apps,
        workspaces=workspaces,
        end_users=end_users,
        webapp_access=webapp,
        resources=resources,
        rbac_enabled=True,
        external_enabled=True,
    )
    return _AccessHarness(access, parents, apps, workspaces, end_users, webapp, resources, check_access)


def test_workflow_account_and_delegated_target_use_separate_run_grants(harness: _AccessHarness) -> None:
    scope = ParentScope(
        "tenant",
        "workflow-app",
        "workflow-run",
        "parent-execution",
        "inline-agent",
        PrincipalKind.ACCOUNT,
        "running-account",
        ParentSurface.WORKFLOW,
        workflow_run_id="workflow-run",
        parent_node_execution_id="node-execution",
    )
    harness.rbac.side_effect = lambda *_, scene, **__: scene == RBACPermission.APP_TEST_AND_RUN

    assert harness.access.can_run_parent(scope)
    assert not harness.access.can_use(scope, Target(TargetKind.DIFY, "child-agent"))
    assert [call.args[:2] for call in harness.rbac.call_args_list] == [
        ("tenant", "running-account"),
        ("tenant", "running-account"),
    ]
    assert harness.rbac.call_args.kwargs == {
        "scene": RBACPermission.AGENT_TEST_AND_RUN,
        "resource_type": RBACResourceScope.AGENT,
        "resource_id": "child-agent",
    }
    harness.workspaces.get_active_account_role.return_value = None
    assert not harness.access.can_run_parent(scope)
    assert not harness.access.can_use(scope, Target(TargetKind.DIFY, "child-agent"))
    assert harness.rbac.call_count == 2


@pytest.fixture
def descendant_scope() -> ParentScope:
    return ParentScope(
        "tenant",
        "native-child-app",
        "root",
        "child-execution",
        "native-child",
        PrincipalKind.END_USER,
        "original-end-user",
        ParentSurface.AGENT_APP,
        conversation_id="child-conversation",
        parent_call_id="ancestor-call",
    )


def test_descendant_end_user_is_revalidated_in_root_app_without_console_grants(
    harness: _AccessHarness, descendant_scope: ParentScope
) -> None:
    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.SERVICE_API)
    assert harness.access.can_run_parent(descendant_scope)
    harness.end_users.get_run_access.assert_called_once_with(
        tenant_id="tenant", app_id="original-app", end_user_id="original-end-user"
    )
    harness.end_users.get_run_access.return_value = EndUserRunAccess(False, None, False)
    assert not harness.access.can_use(descendant_scope, Target(TargetKind.DIFY, "another-agent"))
    harness.rbac.assert_not_called()
    harness.workspaces.get_active_account_role.assert_not_called()


def test_mcp_descendant_requires_active_mcp_instead_of_service_api(
    harness: _AccessHarness, descendant_scope: ParentScope
) -> None:
    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.MCP)
    harness.end_users.get_run_access.return_value = EndUserRunAccess(False, None, False, mcp_enabled=True)
    assert harness.access.can_run_parent(descendant_scope)
    harness.end_users.get_run_access.return_value = EndUserRunAccess(True, None, False, mcp_enabled=False)
    assert not harness.access.can_run_parent(descendant_scope)


def test_direct_agent_app_actor_cannot_use_another_agents_configuration(
    harness: _AccessHarness, descendant_scope: ParentScope
) -> None:
    scope = replace(descendant_scope, parent_call_id=None)
    harness.resources.get_app_agent_binding.return_value = AppAgentBinding("different-agent", False)
    assert not harness.access.can_run_parent(scope)
    harness.parents.get_root_principal_entry.assert_not_called()

    harness.resources.get_app_agent_binding.return_value = AppAgentBinding(scope.parent_agent_id, False)
    harness.parents.get_root_principal_entry.return_value = (scope.app_id, ParentEntryPoint.SERVICE_API)
    assert harness.access.can_run_parent(scope)


def test_private_browser_runtime_rechecks_live_account_grant(
    harness: _AccessHarness, descendant_scope: ParentScope
) -> None:
    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.WEB_APP)
    harness.end_users.get_run_access.return_value = EndUserRunAccess(False, "web-account", True)
    harness.webapp.get_access_mode.return_value = WebAppAccessMode.PRIVATE
    harness.webapp.is_user_allowed.side_effect = [True, False]

    assert harness.access.can_run_parent(descendant_scope)
    assert not harness.access.can_run_parent(descendant_scope)
    harness.webapp.is_user_allowed.assert_called_with(user_id="web-account", app_id="original-app")


def test_browser_runtime_denies_removed_public_site_and_missing_recheckable_sso_grant(
    harness: _AccessHarness, descendant_scope: ParentScope
) -> None:
    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.WEB_APP)
    harness.end_users.get_run_access.return_value = EndUserRunAccess(False, "web-account", True)
    harness.webapp.get_access_mode.return_value = WebAppAccessMode.SSO_VERIFIED
    assert not harness.access.can_run_parent(descendant_scope)
    harness.webapp.get_access_mode.side_effect = WebAppAccessAppNotFoundError
    assert not harness.access.can_run_parent(descendant_scope)
    harness.webapp.is_user_allowed.assert_not_called()


def test_inactive_app_legacy_roles_and_account_agent_app_grants(harness: _AccessHarness) -> None:
    agent_app_scope = ParentScope(
        "tenant",
        "agent-app",
        "root",
        "parent-exec",
        "agent-1",
        PrincipalKind.ACCOUNT,
        "account-1",
        ParentSurface.AGENT_APP,
        conversation_id="conv-1",
    )
    workflow_scope = ParentScope(
        "tenant",
        "workflow-app",
        "wf-run",
        "parent-exec",
        "inline-agent",
        PrincipalKind.ACCOUNT,
        "account-1",
        ParentSurface.WORKFLOW,
        workflow_run_id="wf-run",
        parent_node_execution_id="node-exec",
    )

    # Inactive app short-circuits before checking bindings or roles
    harness.apps.has_active_app.return_value = False
    assert not harness.access.can_run_parent(agent_app_scope)
    harness.apps.has_active_app.return_value = True

    # Account on Agent App delegates to _account_can_run_agent
    harness.resources.get_app_agent_binding.return_value = AppAgentBinding("agent-1", False)
    harness.resources.get_agent_creator.return_value = "account-1"
    assert harness.access.can_run_parent(agent_app_scope)

    # Legacy (rbac_enabled=False) role checks for both Workflow and Agent App + external disabled
    legacy = RuntimeAgentCallAccess(
        parents=harness.parents,
        apps=harness.apps,
        workspaces=harness.workspaces,
        end_users=harness.end_users,
        webapp_access=harness.webapp,
        resources=harness.resources,
        rbac_enabled=False,
        external_enabled=False,
    )
    harness.workspaces.get_active_account_role.return_value = TenantAccountRole.EDITOR
    assert legacy.can_run_parent(workflow_scope)
    assert legacy.can_run_parent(agent_app_scope)
    harness.workspaces.get_active_account_role.return_value = TenantAccountRole.NORMAL
    assert not legacy.can_run_parent(workflow_scope)
    assert not legacy.can_run_parent(agent_app_scope)

    # Temporary targets and disabled external targets are always denied by can_use
    assert not legacy.can_use(workflow_scope, Target(TargetKind.TEMPORARY, "temp-1"))
    assert not legacy.can_use(workflow_scope, Target(TargetKind.EXTERNAL, "ext-1"))


def test_end_user_edge_branches_and_unavailable_errors(harness: _AccessHarness, descendant_scope: ParentScope) -> None:
    # Missing root entry
    harness.parents.get_root_principal_entry.return_value = None
    assert not harness.access.can_run_parent(descendant_scope)

    # Inactive root app distinct from child app
    harness.parents.get_root_principal_entry.return_value = ("removed-root-app", ParentEntryPoint.TRIGGER)
    harness.apps.has_active_app.side_effect = lambda *, tenant_id, app_id: (
        bool(tenant_id) and app_id != "removed-root-app"
    )
    assert not harness.access.can_run_parent(descendant_scope)
    harness.apps.has_active_app.side_effect = None
    harness.apps.has_active_app.return_value = True

    # Missing or inactive linked account
    harness.end_users.get_run_access.return_value = None
    assert not harness.access.can_run_parent(descendant_scope)
    harness.end_users.get_run_access.return_value = EndUserRunAccess(True, "disabled-acc", False)
    assert not harness.access.can_run_parent(descendant_scope)

    # Trigger entry point and public web app both succeed
    harness.end_users.get_run_access.return_value = EndUserRunAccess(False, None, False)
    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.TRIGGER)
    assert harness.access.can_run_parent(descendant_scope)

    harness.parents.get_root_principal_entry.return_value = ("original-app", ParentEntryPoint.WEB_APP)
    harness.webapp.get_access_mode.return_value = WebAppAccessMode.PUBLIC
    assert harness.access.can_run_parent(descendant_scope)

    # Unexpected entry point denies cleanly
    harness.parents.get_root_principal_entry.return_value = ("original-app", "unsupported")
    assert not harness.access.can_run_parent(descendant_scope)

    # Infrastructure errors wrap into domain unavailable errors
    harness.apps.has_active_app.side_effect = RuntimeError("db down")
    with pytest.raises(CallPolicyUnavailableError, match="parent_access_unavailable"):
        harness.access.can_run_parent(descendant_scope)
    with pytest.raises(TargetAccessUnavailableError, match="target_access_unavailable"):
        harness.access.can_use(descendant_scope, Target(TargetKind.DIFY, "child-1"))
