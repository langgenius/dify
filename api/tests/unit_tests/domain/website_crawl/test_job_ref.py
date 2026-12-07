"""Job identity and ownership rules of website crawl jobs."""

import pytest

from domain.website_crawl.errors import InvalidCrawlJobIdError, InvalidProviderInstanceError
from domain.website_crawl.job_ref import StoredWebsiteSource, WebsiteJobRef, parse_job_id, single_page_ref
from domain.website_crawl.provider import WebsiteCrawlProvider

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
INSTANCE = FIRECRAWL.instance_id()
OTHER_INSTANCE = FIRECRAWL.instance_id("http://fc.internal:3002")


def _ref(provider: WebsiteCrawlProvider = FIRECRAWL, job_id: str = "job_123") -> WebsiteJobRef:
    return WebsiteJobRef(
        workspace_id="tenant-1", provider=provider, provider_instance_id=provider.instance_id(), job_id=job_id
    )


def test_rejects_a_malformed_provider_instance() -> None:
    with pytest.raises(InvalidProviderInstanceError, match="Invalid provider instance ID"):
        WebsiteJobRef(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id="not-a-hash", job_id="job")


def test_same_job_id_on_another_endpoint_is_another_job() -> None:
    first = WebsiteJobRef(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE, job_id="job")
    second = WebsiteJobRef(
        workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=OTHER_INSTANCE, job_id="job"
    )

    assert first != second


@pytest.mark.parametrize("job_id", ["job_123", "a", "A-b_9", "x" * 255])
def test_accepts_safe_identifiers(job_id: str) -> None:
    assert parse_job_id(job_id) == job_id


@pytest.mark.parametrize("job_id", ["", "x" * 256, "a/b", "a b", "../etc", "job\n", None, 12])
def test_rejects_unsafe_identifiers(job_id: object) -> None:
    with pytest.raises(InvalidCrawlJobIdError, match="Invalid crawl job ID"):
        parse_job_id(job_id)


def test_jina_page_without_a_job_has_the_fixed_instance() -> None:
    ref = single_page_ref(workspace_id="tenant-1", provider=JINA, job_id="")

    assert ref == WebsiteJobRef(
        workspace_id="tenant-1", provider=JINA, provider_instance_id=JINA.instance_id(), job_id=""
    )


@pytest.mark.parametrize(("provider", "job_id"), [(JINA, "job"), (FIRECRAWL, ""), (WATERCRAWL, "")])
def test_other_sources_are_not_single_pages(provider: WebsiteCrawlProvider, job_id: str) -> None:
    assert single_page_ref(workspace_id="tenant-1", provider=provider, job_id=job_id) is None


def test_references_the_job_it_recorded() -> None:
    source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=INSTANCE)

    assert source.may_reference(_ref())


def test_does_not_reference_the_same_job_id_on_another_endpoint() -> None:
    source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=OTHER_INSTANCE)

    assert not source.may_reference(_ref())


def test_a_source_stored_without_its_endpoint_stands_for_the_job_on_every_endpoint() -> None:
    source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=None)
    elsewhere = WebsiteJobRef(
        workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=OTHER_INSTANCE, job_id="job_123"
    )

    assert source.may_reference(_ref())
    assert source.may_reference(elsewhere)


@pytest.mark.parametrize("instance", [INSTANCE, None])
def test_does_not_reference_another_job_or_another_providers_job(instance: str | None) -> None:
    source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=instance)

    assert not source.may_reference(_ref(job_id="job_456"))
    assert not source.may_reference(
        WebsiteJobRef(workspace_id="tenant-1", provider=WATERCRAWL, provider_instance_id=INSTANCE, job_id="job_123")
    )
