"""Console permissions of a workspace member on one app, read from RBAC or from the workspace role."""

from typing import Protocol, override

from configs import dify_config
from core.rbac import RBACPermission, RBACResourceScope
from models.account import TenantAccountRole
from services.app.run_access import AppTarget, ConsoleAppPermissions
from services.rbac.resource_access import app_resource, may_use_resource
from services.rbac.resource_queries import ResourceQueryService


class ActiveMemberRoles(Protocol):
    def active_member_role(self, workspace_id: str, account_id: str) -> TenantAccountRole | None: ...


class MemberAppPermissions(ConsoleAppPermissions):
    def __init__(self, *, resources: ResourceQueryService, workspaces: ActiveMemberRoles) -> None:
        self._resources = resources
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
        resource = app_resource(app.app_id, self._resources.get_app_agent_binding(app.workspace_id, app.app_id))
        if resource is None:
            return False
        if resource.scope is RBACResourceScope.AGENT:
            scene, owner_id = agent_scene, self._resources.get_agent_creator(app.workspace_id, resource.id)
        else:
            scene, owner_id = app_scene, self._resources.get_app_maintainer(app.workspace_id, resource.id)
        return may_use_resource(app.workspace_id, account_id, scene=scene, resource=resource, owner_id=owner_id)
