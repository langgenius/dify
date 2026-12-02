"""Install missing marketplace dependencies for a dataset conversion before opening its write transaction."""

import logging
from typing import Any

from configs import dify_config
from core.helper import marketplace
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.plugin_service import PluginService
from services.plugin.plugin_migration import PluginMigration

logger = logging.getLogger(__name__)


def provision_pipeline_plugins(pipeline_yaml: dict[str, Any], tenant_id: str, *, installer: PluginInstaller) -> None:
    """Install missing dependencies once per plugin, skipping marketplace access when disabled."""
    installed = {plugin.plugin_id for plugin in installer.list_plugins(tenant_id)}
    missing = dict.fromkeys(
        identifier.split(":", 1)[0]
        for dependency in pipeline_yaml.get("dependencies", [])
        if dependency.get("type") == "marketplace"
        and (identifier := dependency.get("value", {}).get("plugin_unique_identifier"))
        and identifier.split(":", 1)[0] not in installed
    )
    if missing and not dify_config.MARKETPLACE_ENABLED:
        logger.warning("Marketplace disabled. Pre-install missing pipeline plugins via Console: %s", list(missing))
        return
    packages = [
        package for plugin_id in missing if (package := PluginMigration._fetch_latest_package_identifier(plugin_id))
    ]
    if packages:
        PluginService.install_from_marketplace_pkg(tenant_id, packages)


def fetch_plugin_manifests(ids: list[str]) -> list[dict[str, Any]]:
    return marketplace.batch_fetch_plugin_by_ids(ids) if dify_config.MARKETPLACE_ENABLED else []
