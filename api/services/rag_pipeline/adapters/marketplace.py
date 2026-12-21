"""Install missing marketplace dependencies for a dataset conversion before opening its write transaction."""

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.helper import marketplace
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.plugin_service import PluginService
from core.rbac import RBACPermission
from machinery.context import RequestContext
from models.account import TenantPluginInstallPermission
from repositories.knowledge.rag_pipeline.pipeline_query_repository import require_pipeline_actor
from services.enterprise.rbac_service import RBACService
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.plugin.plugin_migration import PluginMigration
from services.plugin.plugin_permission_service import PluginPermissionService, may_install_plugins

logger = logging.getLogger(__name__)


def can_install_pipeline_plugins(context: RequestContext, *, sessions: sessionmaker[Session]) -> bool:
    """Use the workspace installer policy for conversion-triggered installations."""
    if dify_config.RBAC_ENABLED:
        return RBACService.CheckAccess.check(
            context.active_workspace_id, context.account_id, scene=RBACPermission.PLUGIN_INSTALL
        )
    with sessions() as session:
        account = require_pipeline_actor(session, context)
        settings = PluginPermissionService.get_permission(context.active_workspace_id, session=session)
        return may_install_plugins(
            settings.install_permission if settings else TenantPluginInstallPermission.ADMINS,
            is_admin_or_owner=account.is_admin_or_owner,
        )


def provision_pipeline_plugins(
    pipeline_yaml: dict[str, Any],
    context: RequestContext,
    *,
    installer: PluginInstaller,
    can_install: Callable[[RequestContext], bool],
) -> None:
    """Install missing dependencies once per plugin, skipping marketplace access when disabled."""
    tenant_id = context.active_workspace_id
    required = dict.fromkeys(
        identifier.split(":", 1)[0]
        for dependency in pipeline_yaml.get("dependencies", [])
        if dependency.get("type") == "marketplace"
        and (identifier := dependency.get("value", {}).get("plugin_unique_identifier"))
    )
    if not required:
        return
    installed = {plugin.plugin_id for plugin in installer.fetch_plugin_installation_by_ids(tenant_id, list(required))}
    missing = [plugin_id for plugin_id in required if plugin_id not in installed]
    if missing and not dify_config.MARKETPLACE_ENABLED:
        logger.warning("Marketplace disabled. Pre-install missing pipeline plugins via Console: %s", list(missing))
        return
    if missing and not can_install(context):
        raise DatasetAccessDeniedError(f"Plugin installation permission required for: {', '.join(missing)}")
    packages = [
        package for plugin_id in missing if (package := PluginMigration._fetch_latest_package_identifier(plugin_id))
    ]
    if packages:
        PluginService.install_from_marketplace_pkg(tenant_id, packages)


def fetch_plugin_manifests(ids: list[str]) -> list[dict[str, Any]]:
    return marketplace.batch_fetch_plugin_by_ids(ids) if dify_config.MARKETPLACE_ENABLED else []
