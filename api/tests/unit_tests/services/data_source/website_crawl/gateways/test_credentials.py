"""The credential gateway: which datasource credential it reads and how a failure is reported."""

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.credential_gateway import DatasourceCredentialUnavailableError
from services.data_source.website_crawl.contracts import StoredProviderCredential
from services.data_source.website_crawl.errors import WebsiteCrawlCredentialError
from services.data_source.website_crawl.gateways.credentials import DatasourceCredentialGateway


@dataclass
class _DatasourceCredentials:
    stored: Mapping[str, object] = field(default_factory=dict)
    error: Exception | None = None
    calls: list[tuple[str, str, str]] = field(default_factory=list)

    def get_datasource_credentials(self, tenant_id: str, provider: str, plugin_id: str) -> Mapping[str, object]:
        self.calls.append((tenant_id, provider, plugin_id))
        if self.error is not None:
            raise self.error
        return self.stored


@pytest.mark.parametrize(
    ("provider", "plugin_id"),
    [
        (WebsiteCrawlProvider.FIRECRAWL, "langgenius/firecrawl_datasource"),
        (WebsiteCrawlProvider.WATERCRAWL, "watercrawl/watercrawl_datasource"),
        (WebsiteCrawlProvider.JINA_READER, "langgenius/jina_datasource"),
    ],
)
def test_reads_the_credential_of_the_providers_datasource_plugin(
    provider: WebsiteCrawlProvider, plugin_id: str
) -> None:
    datasource_credentials = _DatasourceCredentials(
        stored={provider.traits.credential_key: "secret-key", "base_url": "https://crawl.example.com"}
    )

    credential = DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
        "tenant-1", provider
    )

    assert credential == StoredProviderCredential(api_key="secret-key", base_url="https://crawl.example.com")
    assert datasource_credentials.calls == [("tenant-1", provider.value, plugin_id)]


def test_a_credential_that_cannot_be_refreshed_is_a_credential_error_with_its_message() -> None:
    datasource_credentials = _DatasourceCredentials(
        error=DatasourceCredentialUnavailableError("Failed to refresh datasource credentials for provider firecrawl")
    )

    with pytest.raises(WebsiteCrawlCredentialError, match="Failed to refresh datasource credentials"):
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )


def test_an_unrelated_failure_is_not_reported_as_a_credential_error() -> None:
    datasource_credentials = _DatasourceCredentials(error=ValueError("unrelated"))

    with pytest.raises(ValueError, match="unrelated") as raised:
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )

    assert not isinstance(raised.value, WebsiteCrawlCredentialError)
