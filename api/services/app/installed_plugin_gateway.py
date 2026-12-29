"""Ask the plugin daemon which plugins a workspace has."""

from __future__ import annotations

from collections.abc import Collection
from typing import override

from core.plugin.plugin_service import PluginService
from core.tools.tool_manager import ToolManager
from machinery.context import RequestContext
from services.app.package_folder_plugins import InstalledPlugins
from services.app.step_tool_gateway import DAEMON_UNAVAILABLE


class InstalledPluginGateway(InstalledPlugins):
    @override
    def ships(self, tool_provider: str) -> bool:
        return tool_provider in {provider.entity.identity.name for provider in ToolManager.list_hardcoded_providers()}

    @override
    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str] | None:
        asked = sorted(plugin_ids)
        try:
            installed = PluginService.list_installations_from_ids(context.active_workspace_id, asked)
        except DAEMON_UNAVAILABLE:
            return None
        return frozenset(asked) - {plugin.plugin_id for plugin in installed}
