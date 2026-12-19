"""Use case: read one page of a knowledge source."""

import httpx
import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlProgress,
    ProviderCrawlProgress,
    WebsiteSourceMode,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlJobError,
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
SELF_HOSTED = "http://fc.internal:3002"
PAGES = (
    CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A"),
    CrawledPage(title="B", description=None, source_url="https://example.com/b", markdown="# B"),
)
FRESH = CrawledPage(title="Fresh", description=None, source_url="https://example.com/a", markdown="# Fresh")


def _read(
    world: CrawlWorld, ref: WebsiteJobRef, url: str, mode: WebsiteSourceMode = WebsiteSourceMode.CRAWL
) -> CrawledPage | None:
    return world.pages.read_source_page(ref, url, mode=mode, only_main_content=True)


def test_firecrawl_pages_come_from_the_retained_results(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)

    page = _read(world, ref, "https://example.com/a")

    assert page == CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A")
    assert world.gateways[FIRECRAWL].progress_calls == []


def test_a_retained_page_stored_without_markdown_has_empty_content(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)
    [key] = world.storage.objects
    world.storage.objects[key] = b'[{"title": "B", "source_url": "https://example.com/b"}]'

    page = _read(world, ref, "https://example.com/b")

    assert page == CrawledPage(title="B", description=None, source_url="https://example.com/b", markdown="")


def test_a_page_the_job_does_not_contain_is_none(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)

    assert _read(world, ref, "https://example.com/missing") is None


def test_firecrawl_results_not_yet_retained_are_fetched_once_and_kept(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=2, current=2, pages=PAGES)

    first = _read(world, ref, "https://example.com/a")
    second = _read(world, ref, "https://example.com/a")

    assert first == second
    assert first is not None
    assert first.markdown == "# A"
    assert len(world.gateways[FIRECRAWL].progress_calls) == 1
    assert world.job_store.load_retained_results(ref) == PAGES


def test_an_unfinished_firecrawl_job_has_no_pages_yet(world: CrawlWorld) -> None:
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="scraping", total=2, current=1, pages=())

    with pytest.raises(WebsiteCrawlJobError, match="Crawl job is not completed"):
        _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a")


def test_corrupt_retained_results_are_reported(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)
    [key] = world.storage.objects
    world.storage.objects[key] = b'{"not": "a list"}'

    with pytest.raises(WebsiteCrawlStorageError, match="Invalid crawl cache data"):
        _read(world, ref, "https://example.com/a")


def test_watercrawl_serves_the_jobs_page_on_request(world: CrawlWorld) -> None:
    page = CrawledPage(title="A", description=None, source_url="https://example.com/a", markdown="# A")
    world.gateways[WATERCRAWL].pages[("job-1", "https://example.com/a")] = page

    assert _read(world, world.ref(WATERCRAWL, "job-1"), "https://example.com/a") == page
    assert _read(world, world.ref(WATERCRAWL, "job-1"), "https://example.com/missing") is None
    assert world.gateways[WATERCRAWL].scrape_calls == []
    assert world.storage.objects == {}


def test_a_jina_job_reads_only_its_retained_pages(world: CrawlWorld) -> None:
    ref = world.ref(JINA, "jina-" + "1" * 32)
    world.job_store.save_jina_progress(
        ref, CrawlProgress(status="completed", job_id=ref.job_id, total=2, current=2, data=PAGES)
    )

    assert _read(world, ref, "https://example.com/a") == PAGES[0]
    assert _read(world, ref, "https://example.com/missing") is None
    assert world.jina_requests == []


def test_a_jina_job_without_completed_results_cannot_be_imported(world: CrawlWorld) -> None:
    ref = world.ref(JINA, "jina-" + "1" * 32)

    with pytest.raises(WebsiteCrawlJobError, match="Crawl job is not completed"):
        _read(world, ref, "https://example.com/a")
    world.job_store.save_jina_progress(
        ref, CrawlProgress(status="failed", job_id=ref.job_id, total=1, current=1, data=())
    )
    with pytest.raises(WebsiteCrawlJobError, match="Crawl job is not completed"):
        _read(world, ref, "https://example.com/a")
    assert world.jina_requests == []


def test_a_retired_jina_job_requires_recrawl_in_crawl_mode(world: CrawlWorld) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="crawl the website again"):
        _read(world, world.ref(JINA, "old-job"), "https://example.com/a")
    assert world.jina_requests == []


@pytest.mark.parametrize("provider", list(WebsiteCrawlProvider))
def test_a_job_recorded_on_another_endpoint_is_not_read(world: CrawlWorld, provider: WebsiteCrawlProvider) -> None:
    ref = WebsiteJobRef(
        workspace_id=TENANT,
        provider=provider,
        provider_instance_id=FIRECRAWL.instance_id("https://elsewhere.example.com"),
        job_id="job-1",
    )

    with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
        _read(world, ref, "https://example.com/a")

    assert all(not gateway.job_page_calls and not gateway.progress_calls for gateway in world.gateways.values())
    assert world.jina_requests == []


@pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
def test_scrape_mode_reads_the_page_afresh_through_the_workspaces_credential(
    world: CrawlWorld, provider: WebsiteCrawlProvider
) -> None:
    world.gateways[provider].scraped = FRESH

    result = _read(world, world.ref(provider, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)

    assert result == FRESH
    [(credential, url, only_main_content)] = world.gateways[provider].scrape_calls
    assert (credential.api_key, url, only_main_content) == ("secret-key", "https://example.com/a", True)
    assert world.gateways[provider].job_page_calls == []
    assert world.gateways[provider].progress_calls == []


@pytest.mark.parametrize(("job_id", "mode"), [("", WebsiteSourceMode.CRAWL), ("old-job", WebsiteSourceMode.SCRAPE)])
def test_a_fresh_jina_read_works_without_a_job_or_with_a_retired_job(
    world: CrawlWorld, job_id: str, mode: WebsiteSourceMode
) -> None:
    world.jina_handler = lambda _: httpx.Response(
        200,
        json={
            "code": 200,
            "data": {
                "title": FRESH.title,
                "description": FRESH.description,
                "url": FRESH.source_url,
                "content": FRESH.markdown,
            },
        },
    )

    assert _read(world, world.ref(JINA, job_id), "https://example.com/a", mode) == FRESH
    [request] = world.jina_requests
    assert (request.method, str(request.url)) == ("GET", "https://r.jina.ai/https://example.com/a")
    assert request.headers["Authorization"] == "Bearer secret-key"


def test_a_job_recorded_on_another_endpoint_is_not_scraped(world: CrawlWorld) -> None:
    world.configure(FIRECRAWL, base_url=SELF_HOSTED)

    with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
        _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)

    assert world.gateways[FIRECRAWL].scrape_calls == []


def test_a_provider_failure_is_reported(world: CrawlWorld) -> None:
    world.gateways[FIRECRAWL].scraped = WebsiteCrawlProviderError("Failed to scrape URL. Status code: 418")

    with pytest.raises(WebsiteCrawlProviderError, match="Status code: 418"):
        _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)
