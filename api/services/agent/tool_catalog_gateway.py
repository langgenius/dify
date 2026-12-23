"""Adapter for trusted workspace declarations, independent of tool execution and OAuth."""

from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.tool_entities import ToolProviderType
from core.tools.errors import ToolProviderNotFoundError
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from models.agent_config_entities import AgentSoulConfig
from services.agent.errors import InvalidComposerConfigError
from services.agent.tool_validation import ToolCatalogStore, ToolDeclarations


class AgentToolCatalog:
    def __init__(self, store: ToolCatalogStore) -> None:
        self._store = store

    def require_app_access(self, tenant_id: str, soul: AgentSoulConfig) -> None:
        """A selector may reference only an app in this workspace, including during draft saves."""
        app_ids = {
            app_id
            for tool in soul.tools.dify_tools
            for value in tool.runtime_parameters.values()
            if isinstance(value, dict) and isinstance(app_id := value.get("app_id"), str) and app_id
        }
        if app_ids and not self._store.contains_apps(tenant_id, app_ids):
            raise InvalidComposerConfigError("Selected tool app is unavailable in this workspace.")

    def __call__(self, tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations | None:
        if kind not in {ToolProviderType.PLUGIN, ToolProviderType.BUILT_IN}:
            return self._store.read(tenant_id, kind, provider_id)
        try:
            provider = (
                ToolManager.get_plugin_provider(provider_id, tenant_id)
                if kind == ToolProviderType.PLUGIN
                else ToolManager.get_builtin_provider(provider_id, tenant_id)
            )
        except ToolProviderNotFoundError:
            return None

        # Do not request credential-dependent runtime parameters from the daemon.
        if isinstance(provider, PluginToolProviderController):
            return {tool.identity.name: tool.parameters for tool in provider.entity.tools}
        declarations: ToolDeclarations = {}
        for tool in provider.get_tools():
            name = tool.entity.identity.name
            if provider_id == "audio" and name in {"asr", "tts"}:
                # Only these built-ins need workspace model metadata absent from the static schema.
                audio = tool.fork_tool_runtime(runtime=ToolRuntime(tenant_id=tenant_id))
                declarations[name] = audio.get_merged_runtime_parameters()
            else:
                declarations[name] = tool.entity.parameters
        return declarations
