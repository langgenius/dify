"""Reuse Console Agent selection, edit and External connection permissions."""

from configs import dify_config
from core.rbac import RBACPermission, RBACResourceScope
from machinery.context import RequestContext
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent_call_targets.contracts import CandidateVisibility, TargetAccessUnavailableError
from services.agent_calls.contracts import Target, TargetKind
from services.enterprise.rbac_service import RBACService
from services.rbac.agent_list_gateway import AgentListVisibilityGateway
from services.rbac.resource_queries import ResourceQueryService

_MEMBER_ROLES = frozenset({"owner", "admin", "editor", "normal", "dataset_operator"})
_EDITOR_ROLES = frozenset({"owner", "admin", "editor"})
_MANAGER_ROLES = frozenset({"owner", "admin"})


class ConsoleAgentCallTargetAccess:
    """Project permissions for admitted Console accounts, never runtime principals.

    Target records must already be tenant-scoped and lifecycle-checked by the
    caller. Visibility follows existing invite and External selection policy;
    it does not grant edit or Connect. Permission-source failures propagate as
    an explicit unavailable result rather than opening the candidate cohort.
    """

    def __init__(
        self,
        *,
        workspaces: WorkspaceRepository,
        visibility: AgentListVisibilityGateway,
        queries: ResourceQueryService,
        external_enabled: bool,
    ) -> None:
        """Use existing tenant membership, preview visibility and resource authorization owners."""
        self._workspaces = workspaces
        self._visibility = visibility
        self._queries = queries
        self._external_enabled = external_enabled

    def _role(self, context: RequestContext) -> str | None:
        """Read current membership, or deny anonymous/missing workspace contexts without I/O."""
        if not context.account_id or not context.active_workspace_id:
            return None
        return self._workspaces.get_account_role(account_id=context.account_id, tenant_id=context.active_workspace_id)

    def visibility(self, context: RequestContext) -> CandidateVisibility:
        """Return authoritative preview cohorts before candidate filtering and pagination.

        Native candidates retain invite-options semantics. External selection
        additionally requires its existing editor role and deployment feature.
        A revoked membership returns empty cohorts; ACL read failure raises and
        cannot be mistaken for unrestricted visibility or target deletion.
        """
        try:
            role = self._role(context)
            if role not in _MEMBER_ROLES:
                return CandidateVisibility(dify_ids=(), external_ids=())
            visible = self._visibility.visible_ids(context)
        except Exception as exc:
            raise TargetAccessUnavailableError("target_access_unavailable") from exc
        cohort = tuple(sorted(visible)) if visible is not None else None
        return CandidateVisibility(
            dify_ids=cohort,
            external_ids=cohort if self._external_enabled and role in _EDITOR_ROLES else (),
        )

    def can_edit(self, context: RequestContext, target: Target) -> bool:
        """Check edit capability for an already admitted tenant-owned target.

        Native edits reuse the Console's legacy role or Enterprise AGENT_EDIT
        scene and creator bypass. External management keeps its separate
        owner/admin role gate; Agent ACL projection never widens that gate.
        Errors raise without granting a capability.
        """
        try:
            role = self._role(context)
            if role not in _MEMBER_ROLES:
                return False
            if target.kind == TargetKind.EXTERNAL:
                return role in _MANAGER_ROLES
            if target.kind != TargetKind.DIFY:
                return False
            if not dify_config.RBAC_ENABLED:
                return role in _EDITOR_ROLES
            creator = self._queries.get_agent_creator(context.active_workspace_id, target.id)
            if creator == context.account_id:
                return True
            return RBACService.CheckAccess.check(
                context.active_workspace_id,
                context.account_id,
                scene=RBACPermission.AGENT_EDIT,
                resource_type=RBACResourceScope.AGENT,
                resource_id=target.id,
            )
        except Exception as exc:
            raise TargetAccessUnavailableError("target_access_unavailable") from exc

    def can_connect_external(self, context: RequestContext) -> bool:
        """Mirror existing Verify/Create deployment and manager gates without verifying or creating.

        Resource edit/preview ACLs and creator ownership do not authorize a new
        connection. Existing services still perform their own transactional role
        checks; this read-only capability never substitutes for those checks.
        """
        if not self._external_enabled:
            return False
        try:
            return self._role(context) in _MANAGER_ROLES
        except Exception as exc:
            raise TargetAccessUnavailableError("target_access_unavailable") from exc
