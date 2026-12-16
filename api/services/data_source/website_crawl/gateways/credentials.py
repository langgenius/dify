"""Reads website crawl credentials from the workspace's datasource credentials."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, assert_never

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.credential_gateway import DatasourceCredentialUnavailableError
from services.data_source.website_crawl.contracts import StoredProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlCredentialError


class DatasourceCredentials(Protocol):
    """The datasource credential lookup this gateway reads through."""

    def get_datasource_credentials(self, tenant_id: str, provider: str, plugin_id: str) -> Mapping[str, object]: ...


@dataclass(frozen=True, slots=True)
class _PluginCredential:
    """Where a provider's workspace credential is kept.

    ``plugin_id`` is the datasource plugin that owns the credential; ``api_key_field`` is the credential
    field that holds the API key.
    """

    plugin_id: str
    api_key_field: str


def _plugin_credential(provider: WebsiteCrawlProvider) -> _PluginCredential:
    match provider:
        case WebsiteCrawlProvider.FIRECRAWL:
            return _PluginCredential(plugin_id="langgenius/firecrawl_datasource", api_key_field="firecrawl_api_key")
        case WebsiteCrawlProvider.WATERCRAWL:
            return _PluginCredential(plugin_id="watercrawl/watercrawl_datasource", api_key_field="api_key")
        case WebsiteCrawlProvider.JINA_READER:
            return _PluginCredential(plugin_id="langgenius/jina_datasource", api_key_field="api_key")
        case _:
            assert_never(provider)


class DatasourceCredentialGateway:
    def __init__(self, *, datasource_credentials: DatasourceCredentials) -> None:
        self._datasource_credentials = datasource_credentials

    def read_credential(self, workspace_id: str, provider: WebsiteCrawlProvider) -> StoredProviderCredential:
        """Read the workspace's stored credential for a provider.

        Raises ``WebsiteCrawlCredentialError`` when the credential cannot be read, or when its API key or
        endpoint is stored as something other than text. Reading a wrongly typed endpoint as "none" would
        send the request and the API key to the provider's public endpoint, which the workspace did not choose.
        A refresh that is temporarily unavailable propagates as ``CredentialRefreshUnavailableError``.
        """
        plugin_credential = _plugin_credential(provider)
        try:
            stored = self._datasource_credentials.get_datasource_credentials(
                tenant_id=workspace_id, provider=provider.value, plugin_id=plugin_credential.plugin_id
            )
        except DatasourceCredentialUnavailableError as error:
            raise WebsiteCrawlCredentialError(str(error)) from error
        api_key = stored.get(plugin_credential.api_key_field)
        base_url = stored.get("base_url")
        if api_key is not None and not isinstance(api_key, str):
            raise WebsiteCrawlCredentialError("Invalid provider API key")
        if base_url is not None and not isinstance(base_url, str):
            raise WebsiteCrawlCredentialError("Invalid provider base URL")
        return StoredProviderCredential(api_key=api_key, base_url=base_url)
