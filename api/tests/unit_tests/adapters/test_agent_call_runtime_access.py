"""Prove the execution principal cannot acquire the Parent creator's permissions."""

from typing import NamedTuple
from unittest.mock import Mock, create_autospec

import pytest

from adapters.agent_call_runtime_access import RuntimeAgentCallAccess
from core.rbac import RBACPermission, RBACResourceScope
from enums.account import TenantAccountRole
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind, Target, TargetKind
from services.app_scoped_end_user_query_service import AppScopedEndUserQuery
from services.enterprise.rbac_service import RBACService
from services.rbac.resource_queries import ResourceQueryService


class _AccessHarness(NamedTuple):
    access: RuntimeAgentCallAccess
    parents: Mock
    apps: Mock
    workspaces: Mock
    end_users: Mock
    resources: Mock
    rbac: Mock


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> _AccessHarness:
    parents = create_autospec(SqlAlchemyAgentCallRepository, instance=True)
    apps = create_autospec(ConsoleAppRepository, instance=True)
    workspaces = create_autospec(WorkspaceRepository, instance=True)
    end_users = create_autospec(AppScopedEndUserQuery, instance=True)
    resources = create_autospec(ResourceQueryService, instance=True)
    check_access = create_autospec(RBACService.CheckAccess.check, return_value=False)
    monkeypatch.setattr(RBACService.CheckAccess, "check", check_access)
    apps.has_active_app.return_value = True
    resources.get_agent_creator.return_value = "creator"
    resources.get_app_maintainer.return_value = "maintainer"
    workspaces.get_active_account_role.return_value = TenantAccountRole.EDITOR
    access = RuntimeAgentCallAccess(
        parents=parents,
        apps=apps,
        workspaces=workspaces,
        end_users=end_users,
        resources=resources,
        rbac_enabled=True,
        external_enabled=True,
    )
    return _AccessHarness(access, parents, apps, workspaces, end_users, resources, check_access)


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


def test_descendant_end_user_is_revalidated_in_root_app_without_console_grants(harness: _AccessHarness) -> None:
    scope = ParentScope(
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
    harness.parents.get_root_principal_app_id.return_value = "original-app"

    assert harness.access.can_run_parent(scope)
    harness.end_users.find_by_id.assert_called_once_with(
        tenant_id="tenant", app_id="original-app", end_user_id="original-end-user"
    )
    harness.end_users.find_by_id.return_value = None
    assert not harness.access.can_use(scope, Target(TargetKind.DIFY, "another-agent"))
    harness.rbac.assert_not_called()
    harness.workspaces.get_active_account_role.assert_not_called()
