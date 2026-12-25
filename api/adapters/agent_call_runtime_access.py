"""Use the original live execution principal for delegated access checks."""

from core.rbac import RBACPermission, RBACResourceScope
from enums import WebAppAccessMode
from enums.account import TenantAccountRole
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app_scoped_end_user_repository import AppScopedEndUserRepo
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
from services.rbac.resource_queries import ResourceQueryService
from services.web_passport_service import WebAppAuthType, resolve_web_app_auth_type
from services.webapp_access_query_service import WebAppAccessAppNotFoundError, WebAppAccessQueryService

_LEGACY_RUN_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


class RuntimeAgentCallAccess:
    """Recheck current account run permissions or the original App-scoped EndUser."""

    def __init__(
        self,
        *,
        parents: SqlAlchemyAgentCallRepository,
        apps: ConsoleAppRepository,
        workspaces: WorkspaceRepository,
        end_users: AppScopedEndUserRepo,
        webapp_access: WebAppAccessQueryService,
        resources: ResourceQueryService,
        rbac_enabled: bool,
        external_enabled: bool,
    ) -> None:
        """Use the API's authoritative membership, principal and resource owners."""
        self._parents = parents
        self._apps = apps
        self._workspaces = workspaces
        self._end_users = end_users
        self._webapp = webapp_access
        self._resources = resources
        self._rbac_enabled = rbac_enabled
        self._external_enabled = external_enabled

    def can_run_parent(self, scope: ParentScope) -> bool:
        """Validate the current runtime actor and the still-available Parent.

        Account grants follow the Console's run permission. An EndUser identity
        belongs to the original App, including when an admitted native child
        runs under its own App. That identity cannot become a Console Account.
        """
        try:
            if not self._apps.has_active_app(tenant_id=scope.tenant_id, app_id=scope.app_id):
                return False
            if scope.parent_call_id is None and scope.surface == ParentSurface.AGENT_APP:
                binding = self._resources.get_app_agent_binding(scope.tenant_id, scope.app_id)
                if binding is None or binding.workflow_only or binding.id != scope.parent_agent_id:
                    return False
            if scope.principal_kind == PrincipalKind.END_USER:
                return self._end_user_can_run(scope)
            if scope.parent_call_id is not None or scope.surface == ParentSurface.AGENT_APP:
                return self._account_can_run_agent(scope, scope.parent_agent_id)
            role = self._account_role(scope)
            if role is None:
                return False
            if not self._rbac_enabled:
                return role in _LEGACY_RUN_ROLES
            return self._resources.get_app_maintainer(scope.tenant_id, scope.app_id) == scope.principal_id or (
                RBACService.CheckAccess.check(
                    scope.tenant_id,
                    scope.principal_id,
                    scene=RBACPermission.APP_TEST_AND_RUN,
                    resource_type=RBACResourceScope.APP,
                    resource_id=scope.app_id,
                )
            )
        except Exception as exc:
            raise CallPolicyUnavailableError("parent_access_unavailable") from exc

    def _end_user_can_run(self, scope: ParentScope) -> bool:
        """Recheck the original end-user surface and any current browser account grant."""
        root = self._parents.get_root_principal_entry(scope)
        if root is None:
            return False
        root_app_id, entry_point = root
        if root_app_id != scope.app_id and not self._apps.has_active_app(tenant_id=scope.tenant_id, app_id=root_app_id):
            return False
        actor = self._end_users.get_run_access(
            tenant_id=scope.tenant_id, app_id=root_app_id, end_user_id=scope.principal_id
        )
        if actor is None or (actor.linked_account_id is not None and not actor.linked_account_active):
            return False
        match entry_point:
            case ParentEntryPoint.SERVICE_API | ParentEntryPoint.OPENAPI:
                return actor.api_enabled
            case ParentEntryPoint.MCP:
                return actor.mcp_enabled
            case ParentEntryPoint.TRIGGER:
                return True
            case ParentEntryPoint.WEB_APP:
                try:
                    mode = self._webapp.get_access_mode(app_id=root_app_id, app_code=None)
                except WebAppAccessAppNotFoundError:
                    return False
                if mode == WebAppAccessMode.PUBLIC:
                    return True
                # A retained EndUser row is not evidence of an external SSO grant.
                return (
                    resolve_web_app_auth_type(mode) == WebAppAuthType.INTERNAL
                    and actor.linked_account_id is not None
                    and self._webapp.is_user_allowed(user_id=actor.linked_account_id, app_id=root_app_id)
                )
            case _:
                return False

    def can_use(self, scope: ParentScope, target: Target) -> bool:
        """Read a target grant after the caller has proved configured membership.

        An App-scoped EndUser may execute a configured dependency as part of
        that execution. This path never grants an independent login or general
        access to that target. The resolver owns the target lifecycle/version
        checks and the Parent policy owns the separate material check.
        """
        if target.kind == TargetKind.TEMPORARY or target.kind == TargetKind.EXTERNAL and not self._external_enabled:
            return False
        try:
            if scope.principal_kind == PrincipalKind.END_USER:
                return self.can_run_parent(scope)
            return self._account_can_run_agent(scope, target.id)
        except Exception as exc:
            raise TargetAccessUnavailableError("target_access_unavailable") from exc

    def _account_role(self, scope: ParentScope) -> TenantAccountRole | None:
        """Read the active tenant membership for the real Account."""
        return self._workspaces.get_active_account_role(account_id=scope.principal_id, tenant_id=scope.tenant_id)

    def _account_can_run_agent(self, scope: ParentScope, agent_id: str) -> bool:
        """Apply existing Agent run grants, with the Console creator exemption."""
        role = self._account_role(scope)
        if role is None:
            return False
        if not self._rbac_enabled:
            return role in _LEGACY_RUN_ROLES
        return self._resources.get_agent_creator(scope.tenant_id, agent_id) == scope.principal_id or (
            RBACService.CheckAccess.check(
                scope.tenant_id,
                scope.principal_id,
                scene=RBACPermission.AGENT_TEST_AND_RUN,
                resource_type=RBACResourceScope.AGENT,
                resource_id=agent_id,
            )
        )
