"""Revalidate the originating workspace identity when an OAuth grant is ready to persist."""

from collections.abc import Callable

from configs import dify_config
from core.rbac import RBACPermission
from enums.account import TenantAccountRole
from services.enterprise.rbac_service import RBACService


def datasource_oauth_permission(credential_id: str | None) -> RBACPermission:
    return RBACPermission.CREDENTIAL_MANAGE if credential_id is not None else RBACPermission.CREDENTIAL_CREATE


class CredentialManagementAccess:
    def __init__(
        self,
        active_member_role: Callable[[str, str], TenantAccountRole | None],
        role_allows: Callable[[TenantAccountRole], bool],
    ) -> None:
        self._active_member_role = active_member_role
        self._role_allows = role_allows

    def __call__(self, workspace_id: str, actor_id: str, credential_id: str | None) -> bool:
        """Require active membership and the current RBAC or workspace-role permission to write a grant."""
        role = self._active_member_role(workspace_id, actor_id)
        if role is None:
            return False
        if dify_config.RBAC_ENABLED:
            return RBACService.CheckAccess.check(
                workspace_id, actor_id, scene=datasource_oauth_permission(credential_id)
            )
        return self._role_allows(role)
