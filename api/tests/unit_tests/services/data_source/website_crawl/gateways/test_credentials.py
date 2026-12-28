"""The credential gateway: which datasource credential it reads and how a failure is reported."""

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.credentials.refresh import CredentialRefreshUnavailableError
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
    ("provider", "plugin_id", "api_key_field"),
    [
        (WebsiteCrawlProvider.FIRECRAWL, "langgenius/firecrawl_datasource", "firecrawl_api_key"),
        (WebsiteCrawlProvider.WATERCRAWL, "watercrawl/watercrawl_datasource", "api_key"),
        (WebsiteCrawlProvider.JINA_READER, "langgenius/jina_datasource", "api_key"),
    ],
)
def test_reads_the_credential_of_the_providers_datasource_plugin(
    provider: WebsiteCrawlProvider, plugin_id: str, api_key_field: str
) -> None:
    datasource_credentials = _DatasourceCredentials(
        stored={api_key_field: "secret-key", "base_url": "https://crawl.example.com"}
    )

    credential = DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
        "tenant-1", provider
    )

    assert credential == StoredProviderCredential(api_key="secret-key", base_url="https://crawl.example.com")
    assert datasource_credentials.calls == [("tenant-1", provider.value, plugin_id)]


def test_a_credential_without_an_endpoint_reads_as_no_endpoint() -> None:
    datasource_credentials = _DatasourceCredentials(stored={"firecrawl_api_key": "secret-key"})

    credential = DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
        "tenant-1", WebsiteCrawlProvider.FIRECRAWL
    )

    assert credential == StoredProviderCredential(api_key="secret-key", base_url=None)


@pytest.mark.parametrize("base_url", [3002, ["http://fc.internal:3002"], {"url": "http://fc.internal:3002"}, False])
def test_a_configured_endpoint_that_is_not_text_is_refused_instead_of_falling_back(base_url: object) -> None:
    datasource_credentials = _DatasourceCredentials(stored={"firecrawl_api_key": "secret-key", "base_url": base_url})

    with pytest.raises(WebsiteCrawlCredentialError, match="Invalid provider base URL"):
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )


@pytest.mark.parametrize("api_key", [42, ["secret-key"], {"key": "secret-key"}, False])
def test_an_api_key_that_is_not_text_is_refused_instead_of_read_as_missing(api_key: object) -> None:
    datasource_credentials = _DatasourceCredentials(stored={"firecrawl_api_key": api_key})

    with pytest.raises(WebsiteCrawlCredentialError, match="Invalid provider API key"):
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )


def test_a_credential_that_cannot_be_refreshed_is_a_credential_error_with_its_message() -> None:
    datasource_credentials = _DatasourceCredentials(
        error=DatasourceCredentialUnavailableError("Failed to refresh datasource credentials for provider firecrawl")
    )

    with pytest.raises(WebsiteCrawlCredentialError, match="Failed to refresh datasource credentials"):
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )


def test_a_temporarily_unavailable_refresh_passes_through_for_the_caller_to_retry() -> None:
    failure = CredentialRefreshUnavailableError()
    datasource_credentials = _DatasourceCredentials(error=failure)

    with pytest.raises(CredentialRefreshUnavailableError) as raised:
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )

    assert raised.value is failure


def test_an_unrelated_failure_is_not_reported_as_a_credential_error() -> None:
    datasource_credentials = _DatasourceCredentials(error=ValueError("unrelated"))

    with pytest.raises(ValueError, match="unrelated") as raised:
        DatasourceCredentialGateway(datasource_credentials=datasource_credentials).read_credential(
            "tenant-1", WebsiteCrawlProvider.FIRECRAWL
        )

    assert not isinstance(raised.value, WebsiteCrawlCredentialError)
