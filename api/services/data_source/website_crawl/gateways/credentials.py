"""Reads website crawl credentials from the workspace's datasource credentials."""

from collections.abc import Mapping
from typing import Protocol

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.credential_gateway import DatasourceCredentialUnavailableError
from services.data_source.website_crawl.contracts import StoredProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlCredentialError


class DatasourceCredentials(Protocol):
    """The datasource credential lookup this gateway reads through."""

    def get_datasource_credentials(self, tenant_id: str, provider: str, plugin_id: str) -> Mapping[str, object]: ...


class DatasourceCredentialGateway:
    def __init__(self, *, datasource_credentials: DatasourceCredentials) -> None:
        self._datasource_credentials = datasource_credentials

    def read_credential(self, workspace_id: str, provider: WebsiteCrawlProvider) -> StoredProviderCredential:
        try:
            stored = self._datasource_credentials.get_datasource_credentials(
                tenant_id=workspace_id, provider=provider.value, plugin_id=provider.traits.plugin_id
            )
        except DatasourceCredentialUnavailableError as error:
            raise WebsiteCrawlCredentialError(str(error)) from error
        return StoredProviderCredential(
            api_key=_optional_text(stored.get(provider.traits.credential_key)),
            base_url=_optional_text(stored.get("base_url")),
        )


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None
