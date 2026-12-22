"""List configured pipeline providers and recommended plugins for the signed-in account."""

from collections.abc import Callable, Sequence
from typing import Any, Protocol

from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from machinery.context import RequestContext
from services.data_source.credential_gateway import VisibleDatasourceCredentials


class BuiltinProvider(Protocol):
    @property
    def plugin_id(self) -> str | None: ...
    def to_dict(self) -> dict: ...


class BuiltinProviders(Protocol):
    def __call__(self, *, user_id: str, tenant_id: str) -> Sequence[BuiltinProvider]: ...


class RagPipelineManageService:
    def __init__(
        self,
        providers: Callable[[str], list[PluginDatasourceProviderEntity]],
        credentials: VisibleDatasourceCredentials,
        recommended_ids: Callable[[str], list[str]],
        installed: BuiltinProviders,
        manifests: Callable[[list[str]], list[Any]],
    ) -> None:
        self._providers = providers
        self._credentials = credentials
        self._recommended_ids = recommended_ids
        self._installed = installed
        self._manifests = manifests

    def datasources(self, context: RequestContext) -> list[PluginDatasourceProviderEntity]:
        """Discover providers without decrypting credentials or advertising another member's grants."""
        providers = self._providers(context.active_workspace_id)
        for item in providers:
            requires_credentials = bool(item.declaration.credentials_schema or item.declaration.oauth_schema)
            item.is_authorized = (
                not requires_credentials
                or self._credentials.get_visible_preferred(
                    workspace_id=context.active_workspace_id,
                    actor_id=context.account_id,
                    provider=item.provider,
                    plugin_id=item.plugin_id,
                    credential_id=None,
                )
                is not None
            )
        return providers

    def recommended(self, context: RequestContext, category: str) -> dict[str, list]:
        """Preserve recommendation order, omitting unavailable manifests."""
        ids = self._recommended_ids(category)
        installed = (
            {
                p.plugin_id: p.to_dict()
                for p in self._installed(user_id=context.account_id, tenant_id=context.active_workspace_id)
            }
            if ids
            else {}
        )
        missing = [plugin for plugin in ids if plugin not in installed]
        manifests = {m["plugin_id"]: m for m in self._manifests(missing)} if missing else {}
        return {
            "installed_recommended_plugins": [installed[p] for p in ids if p in installed],
            "uninstalled_recommended_plugins": [manifests[p] for p in missing if p in manifests],
        }
