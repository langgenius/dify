"""Which resource an RBAC check is about, and whether an account may use it."""

from dataclasses import dataclass

from core.rbac import RBACPermission, RBACResourceScope
from services.enterprise.rbac_service import RBACService
from services.entities.app_entities import AppAgentBinding


@dataclass(frozen=True)
class ResourceIdentity:
    scope: RBACResourceScope
    id: str


def app_resource(app_id: str, agent: AppAgentBinding | None) -> ResourceIdentity | None:
    """An app that carries an agent is checked as that agent; one that only serves a workflow's agent, never."""
    if agent is None:
        return ResourceIdentity(RBACResourceScope.APP, app_id)
    if agent.workflow_only:
        return None
    return ResourceIdentity(RBACResourceScope.AGENT, agent.id)


def may_use_resource(
    workspace_id: str,
    account_id: str,
    *,
    scene: RBACPermission,
    resource: ResourceIdentity,
    owner_id: str | None,
) -> bool:
    """The owner of a resource keeps every permission on it; RBAC answers for everyone else."""
    if owner_id is not None and owner_id == account_id:
        return True
    is_workspace = resource.scope is RBACResourceScope.WORKSPACE
    return RBACService.CheckAccess.check(
        workspace_id,
        account_id,
        scene=scene,
        resource_type=None if is_workspace else resource.scope,
        resource_id=None if is_workspace else resource.id,
    )
