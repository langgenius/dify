"""Use case: rebuild and validate the crawl job identity a knowledge document stored."""

import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.data_source.website_crawl.errors import (
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
JINA = WebsiteCrawlProvider.JINA_READER
SELF_HOSTED = "http://fc.internal:3002"


def _source(**overrides: object) -> dict[str, object]:
    return {
        "provider": "firecrawl",
        "job_id": "job-1",
        "provider_instance_id": FIRECRAWL.instance_id(),
        "url": "https://example.com/a",
    } | overrides


def test_rebuilds_the_reference_a_source_recorded(world: CrawlWorld) -> None:
    instance = FIRECRAWL.instance_id(SELF_HOSTED)

    ref = world.stored_sources.stored_job_ref(
        workspace_id=TENANT, provider="firecrawl", job_id="job-1", provider_instance_id=instance
    )

    assert ref == WebsiteJobRef(workspace_id=TENANT, provider=FIRECRAWL, provider_instance_id=instance, job_id="job-1")
    assert world.credentials.calls == []


def test_a_recorded_reference_is_rebuilt_without_checking_its_job_id(world: CrawlWorld) -> None:
    # The stored identity is trusted; only a caller's selection is checked against the job-id format.
    ref = world.stored_sources.stored_job_ref(
        workspace_id=TENANT, provider="firecrawl", job_id="bad.id", provider_instance_id=FIRECRAWL.instance_id()
    )

    assert ref.job_id == "bad.id"


def test_a_malformed_recorded_instance_is_refused(world: CrawlWorld) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Invalid provider instance ID"):
        world.stored_sources.stored_job_ref(
            workspace_id=TENANT, provider="firecrawl", job_id="job-1", provider_instance_id="not-a-hash"
        )


def test_a_jina_single_page_stored_without_its_endpoint_resolves(world: CrawlWorld) -> None:
    ref = world.stored_sources.stored_job_ref(
        workspace_id=TENANT, provider="jinareader", job_id="", provider_instance_id=None
    )

    assert ref == world.ref(JINA, "")


@pytest.mark.parametrize("provider", ["firecrawl", "watercrawl", "jinareader"])
def test_a_job_stored_without_its_endpoint_fails_closed(world: CrawlWorld, provider: str) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="crawl the source again"):
        world.stored_sources.stored_job_ref(
            workspace_id=TENANT, provider=provider, job_id="job-1", provider_instance_id=None
        )


@pytest.mark.parametrize(("job_id", "message"), [("", "Crawl job not found"), ("../job", "Invalid crawl job ID")])
def test_a_bad_job_id_is_reported_before_the_missing_endpoint(world: CrawlWorld, job_id: str, message: str) -> None:
    with pytest.raises(WebsiteCrawlJobError, match=message):
        world.stored_sources.stored_job_ref(
            workspace_id=TENANT, provider="firecrawl", job_id=job_id, provider_instance_id=None
        )


@pytest.mark.parametrize("instance", [FIRECRAWL.instance_id(), None])
def test_an_unknown_stored_provider_is_an_input_error(world: CrawlWorld, instance: str | None) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
        world.stored_sources.stored_job_ref(
            workspace_id=TENANT, provider="notion", job_id="job-1", provider_instance_id=instance
        )


def test_accepts_a_source_on_the_current_endpoint_without_fetching_it(world: CrawlWorld) -> None:
    ref = world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=_source())

    assert ref == world.ref(FIRECRAWL, "job-1")
    assert world.gateways[FIRECRAWL].progress_calls == []
    assert world.gateways[FIRECRAWL].verify_calls == []
    assert world.storage.objects == {}


def test_rejects_a_source_recorded_on_another_endpoint(world: CrawlWorld) -> None:
    world.configure(FIRECRAWL, base_url=SELF_HOSTED)

    with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=_source())


def test_accepts_a_jina_single_page_stored_without_its_endpoint(world: CrawlWorld) -> None:
    ref = world.stored_sources.validate_stored_source(
        workspace_id=TENANT, source_info={"provider": "jinareader", "job_id": "", "url": "https://example.com"}
    )

    assert ref == world.ref(JINA, "")


def test_a_validated_job_stored_without_its_endpoint_fails_closed(world: CrawlWorld) -> None:
    source = _source()
    del source["provider_instance_id"]

    with pytest.raises(WebsiteCrawlJobError, match="crawl the source again"):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=source)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"provider": None}, "Website source provider is not recorded"),
        ({"job_id": 5}, "Website source job ID is invalid"),
        ({"provider_instance_id": 5}, "Website source provider instance is invalid"),
        ({"provider_instance_id": "not-a-hash"}, "Website source provider instance is invalid"),
        ({"job_id": ""}, "Crawl job not found"),
    ],
)
def test_rejects_a_malformed_source(world: CrawlWorld, overrides: dict[str, object], message: str) -> None:
    with pytest.raises(WebsiteCrawlJobError, match=message):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=_source(**overrides))


def test_an_unknown_provider_is_an_input_error(world: CrawlWorld) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=_source(provider="notion"))


def test_a_malformed_instance_is_reported_before_an_unknown_provider(world: CrawlWorld) -> None:
    source = _source(provider="notion", provider_instance_id="not-a-hash")

    with pytest.raises(WebsiteCrawlJobError, match="Website source provider instance is invalid"):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=source)


def test_a_credential_refresh_failure_is_not_reported_as_a_bad_source(world: CrawlWorld) -> None:
    world.credentials.error = CredentialRefreshUnavailableError()

    with pytest.raises(CredentialRefreshUnavailableError):
        world.stored_sources.validate_stored_source(workspace_id=TENANT, source_info=_source())
