"""The workspace credential the crawl use cases work with."""

import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.data_source.website_crawl.contracts import ProviderCredential
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlJobError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
SELF_HOSTED = "http://fc.internal:3002"


def test_reads_the_api_key_from_the_providers_credential_field(world: CrawlWorld) -> None:
    world.credentials.by_workspace[(TENANT, "firecrawl")] = {
        "firecrawl_api_key": "fc-key",
        "api_key": "not-this-one",
        "base_url": SELF_HOSTED,
    }

    credential = world.access.credential_for(TENANT, FIRECRAWL)

    assert credential == ProviderCredential(
        provider=FIRECRAWL, api_key="fc-key", base_url=SELF_HOSTED, instance_id=FIRECRAWL.instance_id(SELF_HOSTED)
    )


def test_a_workspace_without_a_credential_points_at_the_default_endpoint(world: CrawlWorld) -> None:
    world.credentials.by_workspace.clear()

    credential = world.access.credential_for(TENANT, WATERCRAWL)

    assert credential == ProviderCredential(
        provider=WATERCRAWL, api_key=None, base_url=None, instance_id=WATERCRAWL.instance_id()
    )


@pytest.mark.parametrize(
    "error",
    [
        WebsiteCrawlCredentialError("Failed to refresh datasource credentials for provider firecrawl"),
        CredentialRefreshUnavailableError(),
    ],
)
def test_an_unreadable_credential_is_reported_as_the_reader_raised_it(world: CrawlWorld, error: Exception) -> None:
    world.credentials.error = error

    with pytest.raises(type(error), match=str(error)):
        world.access.credential_for(TENANT, FIRECRAWL)


def test_an_unusable_endpoint_is_refused(world: CrawlWorld) -> None:
    world.configure(FIRECRAWL, base_url="ftp://fc.internal")

    with pytest.raises(WebsiteCrawlJobError, match="Invalid provider base URL"):
        world.access.credential_for(TENANT, FIRECRAWL)


def test_a_credential_on_the_jobs_endpoint_is_usable(world: CrawlWorld) -> None:
    credential = world.access.usable_credential(world.ref(FIRECRAWL, "job-1"))

    assert credential.api_key == "secret-key"


def test_a_credential_that_moved_to_another_endpoint_is_not_usable(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.configure(FIRECRAWL, base_url=SELF_HOSTED)

    with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
        world.access.usable_credential(ref)


@pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
def test_a_missing_job_is_not_found_for_providers_that_always_create_one(
    world: CrawlWorld, provider: WebsiteCrawlProvider
) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Crawl job not found"):
        world.access.usable_credential(world.ref(provider, ""))


def test_a_jina_single_page_needs_no_job(world: CrawlWorld) -> None:
    credential = world.access.usable_credential(world.ref(JINA, ""))

    assert credential.instance_id == JINA.instance_id()
