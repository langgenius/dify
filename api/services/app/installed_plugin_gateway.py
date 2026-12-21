"""Ask the plugin daemon which plugins a workspace has."""

from __future__ import annotations

from collections.abc import Collection
from typing import override

from core.plugin.impl.exc import PluginDaemonError
from core.plugin.plugin_service import PluginService
from core.tools.tool_manager import ToolManager
from machinery.context import RequestContext
from services.app.package_folder_plugins import InstalledPlugins
from services.plugin.dependencies_analysis import DependenciesAnalysisService


class InstalledPluginGateway(InstalledPlugins):
    @override
    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str] | None:
        """Postcondition: a tool Dify ships itself, such as ``time``, is never missing."""
        shipped = {
            DependenciesAnalysisService.analyze_tool_dependency(provider.entity.identity.name)
            for provider in ToolManager.list_hardcoded_providers()
        }
        asked = sorted({*plugin_ids} - shipped)
        if not asked:
            return frozenset()
        try:
            installed = PluginService.list_installations_from_ids(context.active_workspace_id, asked)
        except PluginDaemonError:
            return None
        return frozenset(asked) - {plugin.plugin_id for plugin in installed}
