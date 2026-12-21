import logging

from configs import dify_config
from services.enterprise import rbac_service as enterprise_rbac_service
from services.rbac import contracts as rbac_contracts
from tasks.initialize_created_app_rbac_access_task import initialize_created_app_rbac_access_task

logger = logging.getLogger(__name__)


def initialize_agent_rbac_access(*, tenant_id: str, agent_id: str, creator_account_id: str) -> None:
    if not dify_config.RBAC_ENABLED:
        return

    auto_include = dify_config.RBAC_AGENT_AUTO_INCLUDE_WORKSPACE_MEMBERS
    try:
        if auto_include:
            initialize_created_app_rbac_access_task.delay(tenant_id, creator_account_id, agent_id=agent_id)
            enterprise_rbac_service.RBACService.AccessPolicies.sync_creator_access_policy_member_bindings(
                tenant_id,
                creator_account_id,
                resource_type=rbac_contracts.RBACResourceType.AGENT,
                resource_id=agent_id,
            )
            enterprise_rbac_service.RBACService.AgentAccess.replace_whitelist(
                tenant_id,
                creator_account_id,
                agent_id,
                rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=True),
            )
        else:
            enterprise_rbac_service.RBACService.AgentAccess.replace_whitelist(
                tenant_id,
                creator_account_id,
                agent_id,
                rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=False),
            )
            enterprise_rbac_service.RBACService.AccessPolicies.sync_creator_access_policy_member_bindings(
                tenant_id,
                creator_account_id,
                resource_type=rbac_contracts.RBACResourceType.AGENT,
                resource_id=agent_id,
            )
    except Exception:
        logger.warning(
            "Failed to initialize RBAC access for agent: tenant_id=%s agent_id=%s account_id=%s",
            tenant_id,
            agent_id,
            creator_account_id,
            exc_info=True,
        )
