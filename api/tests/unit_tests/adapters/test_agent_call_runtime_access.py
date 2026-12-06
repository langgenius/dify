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
from services.agent_calls.contracts import (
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
    webapp.is_permission_check_required.side_effect = WebAppAccessQueryService.is_permission_check_required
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
