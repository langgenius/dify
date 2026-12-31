"""Console permissions of a member on one app: the RBAC scenes with RBAC on, the workspace role with it off."""

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest

from core.rbac import RBACPermission, RBACResourceScope
from models.account import TenantAccountRole
from services.app.run_access import AppTarget, ConsoleAccessUnavailableError
from services.app.run_access_gateway import MemberAppPermissions
from services.enterprise.rbac_service import RBACService
from services.entities.app_entities import AppAgentBinding
from services.errors.enterprise import EnterpriseServiceError
from services.rbac.resource_queries import ResourceQueryService

APP = AppTarget(workspace_id="workspace-1", app_id="app-1")
ACCOUNT = "account-1"


@dataclass
class Apps:
    agent: AppAgentBinding | None = None
    maintainer: str | None = "someone-else"
    agent_creator: str | None = "someone-else"

    def get_agent_binding(self, workspace_id: str, app_id: str) -> AppAgentBinding | None:
        return self.agent if (workspace_id, app_id) == ("workspace-1", "app-1") else None

    def get_agent_creator_id(self, workspace_id: str, agent_id: str) -> str | None:
        return self.agent_creator if (workspace_id, agent_id) == ("workspace-1", "agent-1") else None

    def get_maintainer_id(self, workspace_id: str, resource_id: str, *, normal_only: bool = False) -> str | None:
        return self.maintainer if (workspace_id, resource_id, normal_only) == ("workspace-1", "app-1", True) else None


class NoDatasets:
    def get_maintainer_id(self, workspace_id: str, resource_id: str) -> str | None:
        pytest.fail(f"App permissions never read a Knowledge Base: {workspace_id}, {resource_id}")

    def get_dataset_id_by_document(self, workspace_id: str, document_id: str) -> str | None:
        pytest.fail(f"App permissions never read a Knowledge Base: {workspace_id}, {document_id}")

    def get_dataset_id_by_pipeline(self, workspace_id: str, pipeline_id: str) -> str | None:
        pytest.fail(f"App permissions never read a Knowledge Base: {workspace_id}, {pipeline_id}")


class NoSkills:
    def get_skill_creator_id(self, workspace_id: str, skill_id: str) -> str | None:
        pytest.fail(f"App permissions never read a Skill: {workspace_id}, {skill_id}")


@dataclass
class Workspaces:
    role: TenantAccountRole | None = None

    def active_member_role(self, workspace_id: str, account_id: str) -> TenantAccountRole | None:
        return self.role if (workspace_id, account_id) == ("workspace-1", ACCOUNT) else None


def _permissions(apps: Apps, workspaces: Workspaces) -> MemberAppPermissions:
    return MemberAppPermissions(
        resources=ResourceQueryService(apps=apps, datasets=NoDatasets(), skills=NoSkills()), workspaces=workspaces
    )


@dataclass
class CheckAccess:
    allowed: bool
    asked: list[tuple[str, str | None, str | None]] = field(default_factory=list)

    def __call__(
        self,
        tenant_id: str,
        account_id: str | None,
        *,
        scene: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
    ) -> bool:
        self.asked.append((scene, resource_type, resource_id))
        return self.allowed and (tenant_id, account_id) == ("workspace-1", ACCOUNT)


@pytest.mark.parametrize("role", [*TenantAccountRole, None])
def test_without_rbac_editors_test_and_manage_access_and_every_member_views(
    config_overrides: Callable[..., None], role: TenantAccountRole | None
) -> None:
    config_overrides(RBAC_ENABLED=False)
    permissions = _permissions(Apps(), Workspaces(role))
    editors = {TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR}

    assert permissions.may_test(ACCOUNT, APP) is (role in editors)
    assert permissions.may_view_access_point(ACCOUNT, APP) is (role in editors)
    assert permissions.may_manage_access_point(ACCOUNT, APP) is (role in editors)
    assert permissions.may_view(ACCOUNT, APP) is (role is not None)


@pytest.mark.parametrize("allowed", [True, False])
@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        (
            None,
            [
                (RBACPermission.APP_TEST_AND_RUN, RBACResourceScope.APP, "app-1"),
                (RBACPermission.APP_VIEW_LAYOUT, RBACResourceScope.APP, "app-1"),
                (RBACPermission.APP_ACCESS_POINT_VIEW, RBACResourceScope.APP, "app-1"),
                (RBACPermission.APP_ACCESS_POINT_MANAGE, RBACResourceScope.APP, "app-1"),
            ],
        ),
        (
            AppAgentBinding(id="agent-1", workflow_only=False),
            [
                (RBACPermission.AGENT_TEST_AND_RUN, RBACResourceScope.AGENT, "agent-1"),
                (RBACPermission.AGENT_PREVIEW, RBACResourceScope.AGENT, "agent-1"),
                (RBACPermission.AGENT_ACCESS_POINT_VIEW, RBACResourceScope.AGENT, "agent-1"),
                (RBACPermission.AGENT_ACCESS_POINT_MANAGE, RBACResourceScope.AGENT, "agent-1"),
            ],
        ),
    ],
    ids=["app", "agent"],
)
def test_with_rbac_only_the_permission_answers_even_for_a_workspace_owner(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    agent: AppAgentBinding | None,
    expected: list[tuple[str, str, str]],
    allowed: bool,
) -> None:
    config_overrides(RBAC_ENABLED=True)
    check = CheckAccess(allowed)
    monkeypatch.setattr(RBACService.CheckAccess, "check", check)
    permissions = _permissions(Apps(agent=agent), Workspaces(TenantAccountRole.OWNER))

    assert permissions.may_test(ACCOUNT, APP) is allowed
    assert permissions.may_view(ACCOUNT, APP) is allowed
    assert permissions.may_view_access_point(ACCOUNT, APP) is allowed
    assert permissions.may_manage_access_point(ACCOUNT, APP) is allowed
    assert check.asked == expected


@pytest.mark.parametrize(
    "apps",
    [
        Apps(maintainer=ACCOUNT),
        Apps(agent=AppAgentBinding(id="agent-1", workflow_only=False), agent_creator=ACCOUNT),
    ],
    ids=["app maintainer", "agent creator"],
)
def test_with_rbac_the_owner_of_the_app_or_agent_keeps_both(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch, apps: Apps
) -> None:
    config_overrides(RBAC_ENABLED=True)
    monkeypatch.setattr(RBACService.CheckAccess, "check", CheckAccess(allowed=False))
    permissions = _permissions(apps, Workspaces())

    assert permissions.may_test(ACCOUNT, APP)
    assert permissions.may_view(ACCOUNT, APP)


def test_with_rbac_an_app_behind_a_workflow_only_agent_opens_to_nobody(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_overrides(RBAC_ENABLED=True)
    check = CheckAccess(allowed=True)
    monkeypatch.setattr(RBACService.CheckAccess, "check", check)
    apps = Apps(agent=AppAgentBinding(id="agent-1", workflow_only=True), maintainer=ACCOUNT)

    assert not _permissions(apps, Workspaces()).may_test(ACCOUNT, APP)
    assert check.asked == []


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), EnterpriseServiceError("down"), ValueError("not json")])
def test_an_rbac_outage_is_not_a_refusal(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], failure: Exception
) -> None:
    def fail(*_args: object, **_kwargs: object) -> bool:
        raise failure

    config_overrides(RBAC_ENABLED=True)
    monkeypatch.setattr(RBACService.CheckAccess, "check", fail)
    permissions = _permissions(Apps(), Workspaces())
    for may in (permissions.may_test, permissions.may_view, permissions.may_manage_access_point):
        with pytest.raises(ConsoleAccessUnavailableError):
            may(ACCOUNT, APP)
