"""Look up the defaults of the tools an app folder's steps call."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, Final, override

from core.plugin.impl.exc import PluginDaemonError
from core.tools.entities.api_entities import ToolProviderApiEntity
from machinery.context import RequestContext
from services.app.package_folder_service import StepToolDefaults, StepTools
from services.tools.workflow_tool_lookup import ToolSource, default_inputs, find_step_tool, list_tool_providers
from services.workflow.graph_completion import ToolDefaults

# The daemon client raises a plain ValueError when it cannot connect or cannot read the answer.
DAEMON_UNAVAILABLE: Final = (PluginDaemonError, ValueError)


class StepToolGateway(StepTools):
    @override
    def defaults(self, context: RequestContext) -> StepToolDefaults:
        return _ListedDefaults(context)


class _ListedDefaults(StepToolDefaults):
    """Lists the providers of a source once, answered or not, and only when a step asks about one of its tools."""

    def __init__(self, context: RequestContext) -> None:
        self._context = context
        self._providers: dict[ToolSource, list[ToolProviderApiEntity] | None] = {}

    @property
    @override
    def unavailable(self) -> Collection[str]:
        return [source for source, providers in self._providers.items() if providers is None]

    @override
    def of(self, data: Mapping[str, Any]) -> ToolDefaults:
        if data.get("provider_type") not in list(ToolSource):
            return {}
        source = ToolSource(data["provider_type"])
        if source not in self._providers:
            self._providers[source] = self._listed(source)
        tool = find_step_tool(self._providers[source] or [], data)
        return default_inputs(tool) if tool else {}

    def _listed(self, source: ToolSource) -> list[ToolProviderApiEntity] | None:
        try:
            return list_tool_providers(
                account_id=self._context.account_id, workspace_id=self._context.active_workspace_id, sources=[source]
            )
        except DAEMON_UNAVAILABLE:
            return None
