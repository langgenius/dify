"""Look up the defaults of the tools an app folder's steps call."""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from typing import Any, override

from core.plugin.impl.exc import PluginDaemonError
from core.tools.entities.api_entities import ToolProviderApiEntity
from machinery.context import RequestContext
from services.app.package_folder_service import StepTools, StepToolsUnavailableError
from services.tools.workflow_tool_lookup import ToolSource, default_inputs, find_step_tool, list_tool_providers
from services.workflow.graph_completion import ToolDefaults, ToolDefaultsOf


class StepToolGateway(StepTools):
    @override
    def defaults_of(self, context: RequestContext) -> ToolDefaultsOf:
        """Postcondition: lists the providers of a source once, and only when a step asks about one of its tools."""

        @cache
        def providers(source: ToolSource) -> list[ToolProviderApiEntity]:
            try:
                return list_tool_providers(
                    account_id=context.account_id, workspace_id=context.active_workspace_id, sources=[source]
                )
            except PluginDaemonError as error:
                raise StepToolsUnavailableError(str(error)) from error

        def defaults(data: Mapping[str, Any]) -> ToolDefaults:
            if data.get("provider_type") not in set(ToolSource):
                return {}
            tool = find_step_tool(providers(ToolSource(data["provider_type"])), data)
            return default_inputs(tool) if tool else {}

        return defaults
