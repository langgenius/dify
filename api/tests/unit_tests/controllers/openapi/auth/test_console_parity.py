"""A building operation asks for the rights the console asks for the same act: no more ways in than the console has."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

import pytest

from controllers.common.rbac import RBAC_CHECKS_ATTR, RBACPermission
from controllers.console.agent import roster
from controllers.console.app import workflow_trigger
from controllers.console.workspace import plugin
from controllers.openapi.app_triggers import AppTriggerApi, AppTriggersApi, AppWebhookApi
from controllers.openapi.auth.requirements import (
    EDITOR_ROLES,
    CheckPluginInstallSetting,
    CheckPluginPackagePlan,
    CheckRBACPermission,
    CheckSubject,
    CheckWorkspaceMember,
    CheckWorkspaceRole,
    Requirement,
)
from controllers.openapi.auth.spec import spec_of
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.plugins import PluginGithubInstallApi, PluginInstallApi, PluginPackageInstallApi
from controllers.openapi.roster_agent_skills import RosterAgentSkillsApi
from controllers.openapi.roster_agents import RosterAgentVersionRestoreApi, RosterAgentVersionsApi
from models.account import TenantAccountRole

type View = Callable[..., object]
type Roles = frozenset[TenantAccountRole] | None


def _guards(operation: View) -> tuple[Requirement, ...]:
    spec = spec_of(operation)
    assert spec is not None
    return tuple(spec.requirements)


def _rights(operation: View) -> list[list[RBACPermission]]:
    """The rights asked for: every inner list is one guard, which admits whoever holds any of its rights."""
    return [
        [check.scene for check in guard.checks]
        for guard in _guards(operation)
        if isinstance(guard, CheckRBACPermission)
    ]


def _roles(operation: View) -> Roles:
    asked = [guard.allowed_roles for guard in _guards(operation) if isinstance(guard, CheckWorkspaceRole)]
    return asked[0] if asked else None


# The console's role gate is not readable from its view, so it is written here as the view has it.
TWINS: Final[dict[str, tuple[View, View, Roles]]] = {
    "install.plugin": (PluginInstallApi.post, plugin.PluginInstallFromMarketplaceApi.post, None),
    "install.plugin.package": (PluginPackageInstallApi.post, plugin.PluginInstallFromPkgApi.post, None),
    "install.plugin.github": (PluginGithubInstallApi.post, plugin.PluginInstallFromGithubApi.post, None),
    "get.console_app.trigger": (AppTriggersApi.get, workflow_trigger.AppTriggersApi.get, None),
    "set.console_app.trigger": (AppTriggerApi.patch, workflow_trigger.AppTriggerEnableApi.post, EDITOR_ROLES),
    "describe.console_app.webhook": (AppWebhookApi.get, workflow_trigger.WebhookTriggerApi.get, None),
    "get.roster_agent.version": (RosterAgentVersionsApi.get, roster.AgentRosterVersionsApi.get, None),
    "restore.roster_agent.version": (
        RosterAgentVersionRestoreApi.post,
        roster.AgentRosterVersionRestoreApi.post,
        EDITOR_ROLES,
    ),
}


@pytest.mark.parametrize(("operation", "console_view", "console_roles"), TWINS.values(), ids=TWINS.keys())
def test_an_operation_asks_for_what_its_console_twin_asks_for(
    operation: View, console_view: View, console_roles: Roles
) -> None:
    assert _rights(operation) == [[check.scene] for check in vars(console_view)[RBAC_CHECKS_ATTR]]
    assert _roles(operation) == console_roles


@pytest.mark.parametrize("operation", [twin[0] for twin in TWINS.values()], ids=TWINS.keys())
def test_an_operation_is_only_for_an_account_that_is_a_member(operation: View) -> None:
    guards = _guards(operation)

    assert [guard.allowed for guard in guards if isinstance(guard, CheckSubject)] == [(AccountSubject,)]
    assert any(isinstance(guard, CheckWorkspaceMember) for guard in guards)


def test_a_plugin_from_outside_the_marketplace_also_needs_the_install_setting_and_a_paid_plan() -> None:
    for operation in (PluginPackageInstallApi.post, PluginGithubInstallApi.post):
        asked = [type(guard) for guard in _guards(operation)]
        assert CheckPluginInstallSetting in asked
        assert CheckPluginPackagePlan in asked


def test_choosing_an_agents_shared_skills_needs_the_right_to_edit_it() -> None:
    """The console asks only for the editor role here, which RBAC switches off, so this one is stricter on purpose."""
    assert _rights(RosterAgentSkillsApi.put) == [[RBACPermission.AGENT_EDIT]]
    assert _roles(RosterAgentSkillsApi.put) == EDITOR_ROLES
