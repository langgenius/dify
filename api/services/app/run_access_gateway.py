"""Console permissions of a workspace member on one app, read from RBAC or from the workspace role."""

from typing import Protocol, override

from configs import dify_config
from core.rbac import RBACPermission, RBACResourceScope
from models.account import TenantAccountRole
from services.app.run_access import AppTarget, ConsoleAppPermissions
from services.enterprise.rbac_service import RBACService
from services.rbac.resource_queries import AppResourceQueries


class ActiveMemberRoles(Protocol):
    def active_member_role(self, workspace_id: str, account_id: str) -> TenantAccountRole | None: ...


class MemberAppPermissions(ConsoleAppPermissions):
    def __init__(self, *, apps: AppResourceQueries, workspaces: ActiveMemberRoles) -> None:
        self._apps = apps
        self._workspaces = workspaces

    @override
    def may_test(self, account_id: str, app: AppTarget) -> bool:
        if not dify_config.RBAC_ENABLED:
            return TenantAccountRole.is_editing_role(self._workspaces.active_member_role(app.workspace_id, account_id))
        return self._allowed(
            account_id,
            app,
            app_scene=RBACPermission.APP_TEST_AND_RUN,
            agent_scene=RBACPermission.AGENT_TEST_AND_RUN,
        )

    @override
    def may_view(self, account_id: str, app: AppTarget) -> bool:
        """Without RBAC every member sees every app of the workspace."""
        if not dify_config.RBAC_ENABLED:
            return self._workspaces.active_member_role(app.workspace_id, account_id) is not None
        return self._allowed(
            account_id, app, app_scene=RBACPermission.APP_VIEW_LAYOUT, agent_scene=RBACPermission.AGENT_PREVIEW
        )

    def _allowed(
        self, account_id: str, app: AppTarget, *, app_scene: RBACPermission, agent_scene: RBACPermission
    ) -> bool:
        """An app that carries an agent is checked as that agent; the owner of either keeps every permission."""
        agent = self._apps.get_agent_binding(app.workspace_id, app.app_id)
        if agent is None:
            owner = self._apps.get_maintainer_id(app.workspace_id, app.app_id, normal_only=True)
            scene, scope, resource_id = app_scene, RBACResourceScope.APP, app.app_id
        elif agent.workflow_only:
            return False
        else:
            owner = self._apps.get_agent_creator_id(app.workspace_id, agent.id)
            scene, scope, resource_id = agent_scene, RBACResourceScope.AGENT, agent.id
        if owner == account_id:
            return True
        return RBACService.CheckAccess.check(
            app.workspace_id, account_id, scene=scene, resource_type=scope, resource_id=resource_id
        )
