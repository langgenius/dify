from collections.abc import Callable

from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity


class RagPipelineManageService:
    def __init__(
        self,
        providers: Callable[[str], list[PluginDatasourceProviderEntity]],
        authorized_provider_keys: Callable[[str, str], set[tuple[str, str]]],
    ) -> None:
        self._providers = providers
        self._authorized_provider_keys = authorized_provider_keys

    def list_rag_pipeline_datasources(self, workspace_id: str, actor_id: str) -> list[PluginDatasourceProviderEntity]:
        """Mark providers usable with no credentials or with a grant visible to the requesting member."""
        providers = self._providers(workspace_id)
        authorized = self._authorized_provider_keys(workspace_id, actor_id)
        result = []
        for provider in providers:
            requires_auth = bool(provider.declaration.credentials_schema or provider.declaration.oauth_schema)
            visible = (provider.plugin_id, provider.provider) in authorized
            result.append(provider.model_copy(update={"is_authorized": not requires_auth or visible}))
        return result
