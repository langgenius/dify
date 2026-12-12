"""Console use cases: starting a crawl and following its progress."""

import dataclasses
import datetime

import httpx
import pytest

from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlProgress,
    CrawlStarted,
    PageCrawled,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
    StartCrawlCommand,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
PAGE = CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A")


def _command(provider: WebsiteCrawlProvider = FIRECRAWL, **options: object) -> StartCrawlCommand:
    return StartCrawlCommand(provider=provider, url="https://example.com", options=options or {"limit": 1})


def test_returns_the_job_and_records_that_the_workspace_started_it(world: CrawlWorld, context: RequestContext) -> None:
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    result = world.crawling.start_crawl(context, _command())

    assert result == CrawlStarted(status="active", job_id="job-1")
    ref = world.ref(FIRECRAWL, "job-1")
    assert world.job_store.has_receipt(ref)
    assert world.job_store.started_at(ref) == NOW.timestamp()


def test_calls_the_provider_with_the_workspaces_credential_and_parsed_options(
    world: CrawlWorld, context: RequestContext
) -> None:
    world.configure(FIRECRAWL, api_key="fc-key", base_url="http://fc.internal:3002")
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    world.crawling.start_crawl(
        context,
        _command(
            limit=5,
            crawl_sub_pages=True,
            only_main_content=True,
            includes="blog/*,docs/*",
            excludes="admin/*",
            prompt="only docs",
            max_depth=2,
            use_sitemap=False,
        ),
    )

    assert world.gateways[FIRECRAWL].start_calls == [
        (
            ProviderCredential(
                provider=FIRECRAWL,
                api_key="fc-key",
                base_url="http://fc.internal:3002",
                instance_id=FIRECRAWL.instance_id("http://fc.internal:3002"),
            ),
            "https://example.com",
            CrawlOptions(
                limit=5,
                crawl_sub_pages=True,
                only_main_content=True,
                includes="blog/*,docs/*",
                excludes="admin/*",
                prompt="only docs",
                max_depth=2,
                use_sitemap=False,
            ),
        )
    ]
    assert world.credentials.calls == [("tenant-1", FIRECRAWL)]


def test_the_job_belongs_to_the_endpoint_the_credential_points_to(world: CrawlWorld, context: RequestContext) -> None:
    world.configure(FIRECRAWL, base_url="http://fc.internal:3002")
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    world.crawling.start_crawl(context, _command())

    assert not world.job_store.has_receipt(world.ref(FIRECRAWL, "job-1"))
    assert world.job_store.has_receipt(world.ref(FIRECRAWL, "job-1", base_url="http://fc.internal:3002"))


def test_a_jina_single_page_is_returned_as_sent_and_records_no_job(world: CrawlWorld, context: RequestContext) -> None:
    page = {"title": None, "url": "https://example.com", "content": "# Body", "usage": {"tokens": 3}}
    world.jina_handler = lambda _: httpx.Response(200, json={"code": 200, "data": page})

    result = world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=False))

    assert result == PageCrawled(status="active", data=page)
    assert world.storage.objects == {}
    assert world.cache.values == {}
    assert world.jina_tasks == []


def test_a_jina_sub_page_crawl_records_its_job(world: CrawlWorld, context: RequestContext) -> None:
    result = world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=True))

    assert isinstance(result, CrawlStarted)
    assert result.status == "active"
    assert result.job_id.startswith("jina-")
    ref = world.ref(JINA, result.job_id)
    assert world.job_store.has_receipt(ref)
    assert world.jina_tasks == [(ref, "https://example.com/", 1, 600)]
    assert world.jina_requests == []


@pytest.mark.parametrize("limit", [0, 101, False, "5", 2.5])
def test_a_jina_sub_page_crawl_rejects_invalid_limits(
    world: CrawlWorld, context: RequestContext, limit: object
) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="page limit must be an integer between 1 and 100"):
        world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=True, limit=limit))

    assert world.storage.objects == {}
    assert world.jina_tasks == []
    assert world.jina_requests == []


@pytest.mark.parametrize("options", [{"limit": 1}, {}])
def test_requires_a_url_before_anything_else(
    world: CrawlWorld, context: RequestContext, options: dict[str, object]
) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="URL is required"):
        world.crawling.start_crawl(context, StartCrawlCommand(provider=FIRECRAWL, url="", options=options))

    assert world.credentials.calls == []


def test_requires_options(world: CrawlWorld, context: RequestContext) -> None:
    with pytest.raises(WebsiteCrawlInputError, match="Options are required"):
        world.crawling.start_crawl(
            context, StartCrawlCommand(provider=FIRECRAWL, url="https://example.com", options={})
        )

    assert world.credentials.calls == []


def test_a_storage_failure_while_recording_the_job_is_reported(world: CrawlWorld, context: RequestContext) -> None:
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")
    world.storage.fail_on["save"] = OSError("disk full")

    with pytest.raises(WebsiteCrawlStorageError, match="disk full"):
        world.crawling.start_crawl(context, _command())


def test_records_nothing_when_the_provider_rejects_the_request(world: CrawlWorld, context: RequestContext) -> None:
    world.gateways[FIRECRAWL].start = WebsiteCrawlProviderError("Failed to start crawl job. Status code: 402")

    with pytest.raises(WebsiteCrawlProviderError, match="Status code: 402"):
        world.crawling.start_crawl(context, _command())

    assert world.storage.objects == {}
    assert world.cache.values == {}


@pytest.mark.parametrize("job_id", [None, "", "a/b", 17, "x" * 256])
def test_records_nothing_for_a_job_id_that_is_unsafe_to_record(
    world: CrawlWorld, context: RequestContext, job_id: object
) -> None:
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id=job_id)

    with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job ID"):
        world.crawling.start_crawl(context, _command())

    assert world.storage.objects == {}


def test_an_unusable_configured_endpoint_is_reported(world: CrawlWorld, context: RequestContext) -> None:
    world.configure(FIRECRAWL, base_url="ftp://fc.internal")

    with pytest.raises(WebsiteCrawlJobError, match="Invalid provider base URL"):
        world.crawling.start_crawl(context, _command())

    assert world.gateways[FIRECRAWL].start_calls == []


def test_a_lost_start_marker_does_not_fail_the_crawl(world: CrawlWorld, context: RequestContext) -> None:
    world.cache.unavailable = True
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    result = world.crawling.start_crawl(context, _command())

    assert result == CrawlStarted(status="active", job_id="job-1")
    world.cache.unavailable = False
    assert world.job_store.has_receipt(world.ref(FIRECRAWL, "job-1"))


def test_starting_a_crawl_removes_expired_unreferenced_records_of_the_same_endpoint(
    world: CrawlWorld, context: RequestContext
) -> None:
    expired = world.ref(FIRECRAWL, "expired")
    referenced = world.ref(FIRECRAWL, "referenced")
    recent = world.ref(FIRECRAWL, "recent")
    world.job_store.save_receipt(expired, created_at=NOW - datetime.timedelta(hours=49))
    world.job_store.save_receipt(referenced, created_at=NOW - datetime.timedelta(hours=49))
    world.job_store.save_receipt(recent, created_at=NOW - datetime.timedelta(hours=47))
    world.references.add(
        dataset_id="dataset-1",
        provider=FIRECRAWL,
        job_id="referenced",
        provider_instance_id=referenced.provider_instance_id,
    )
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    world.crawling.start_crawl(context, _command())

    assert not world.job_store.has_receipt(expired)
    assert world.job_store.has_receipt(referenced)
    assert world.job_store.has_receipt(recent)


def test_a_failing_cleanup_does_not_fail_the_crawl(world: CrawlWorld, context: RequestContext) -> None:
    world.storage.fail_on["scan"] = OSError("storage listing unavailable")
    world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

    result = world.crawling.start_crawl(context, _command())

    assert result == CrawlStarted(status="active", job_id="job-1")


def _start(world: CrawlWorld, context: RequestContext, provider: WebsiteCrawlProvider, job_id: str) -> None:
    world.gateways[provider].start = ProviderCrawlStart(status="active", job_id=job_id)
    world.crawling.start_crawl(context, _command(provider, crawl_sub_pages=True))


def test_reports_the_progress_of_a_job_the_workspace_started(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="scraping", total=4, current=1, pages=())

    progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

    assert progress == CrawlProgress(status="scraping", job_id="job-1", total=4, current=1, data=())
    assert world.gateways[FIRECRAWL].verify_calls == []
    assert world.gateways[FIRECRAWL].progress_calls[0][1] == "job-1"


def test_completed_firecrawl_results_are_retained_and_timed_from_the_start_marker(
    world: CrawlWorld, context: RequestContext
) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    world.clock.advance(seconds=12.345)
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=1, current=1, pages=(PAGE,))

    progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

    assert progress == CrawlProgress(
        status="completed", job_id="job-1", total=1, current=1, data=(PAGE,), time_consuming="12.35"
    )
    assert world.job_store.load_retained_results(world.ref(FIRECRAWL, "job-1")) == (PAGE,)


def test_a_status_poll_reads_the_credential_once(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    world.credentials.calls.clear()

    world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

    assert world.credentials.calls == [("tenant-1", FIRECRAWL)]


def test_a_start_marker_that_is_not_a_number_fails_the_status_call(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    for key in world.cache.values:
        world.cache.values[key] = b"soon"
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=1, current=1, pages=(PAGE,))

    with pytest.raises(WebsiteCrawlStorageError, match="could not convert string to float: b'soon'"):
        world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")


def test_completed_firecrawl_job_without_a_start_marker_reports_no_duration(
    world: CrawlWorld, context: RequestContext
) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    world.cache.values.clear()
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=1, current=1, pages=(PAGE,))

    progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

    assert progress.time_consuming is None


def test_watercrawl_reports_its_own_duration_and_retains_nothing(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, WATERCRAWL, "job-1")
    stored_before = dict(world.storage.objects)
    world.gateways[WATERCRAWL].progress = ProviderCrawlProgress(
        status="completed", total=1, current=1, pages=(PAGE,), elapsed_seconds=62.5
    )

    progress = world.crawling.get_crawl_status(context, provider=WATERCRAWL, job_id="job-1")

    assert progress.time_consuming == 62.5
    assert progress.data == (PAGE,)
    assert world.storage.objects == stored_before


def _page_with_a_number_in(field: str) -> CrawledPage:
    """A page as a gateway would hand it over had the provider sent a number where text belongs."""
    page = dataclasses.replace(PAGE)
    object.__setattr__(page, field, 7)
    return page


@pytest.mark.parametrize("field", ["title", "description", "source_url", "markdown"])
def test_a_reported_page_field_that_is_not_text_fails_the_status_call(
    world: CrawlWorld, context: RequestContext, field: str
) -> None:
    _start(world, context, WATERCRAWL, "job-1")
    page = _page_with_a_number_in(field)
    world.gateways[WATERCRAWL].progress = ProviderCrawlProgress(status="running", total=1, current=1, pages=(page,))

    with pytest.raises(WebsiteCrawlProviderAnswerError, match="Invalid crawled page"):
        world.crawling.get_crawl_status(context, provider=WATERCRAWL, job_id="job-1")


def test_an_unparseable_configured_endpoint_is_reported(world: CrawlWorld, context: RequestContext) -> None:
    world.configure(FIRECRAWL, base_url="https://[fc.internal")

    with pytest.raises(WebsiteCrawlJobError, match="Invalid provider base URL"):
        world.crawling.start_crawl(context, _command())


def test_a_storage_failure_while_retaining_results_is_reported(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, FIRECRAWL, "job-1")
    world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=1, current=1, pages=(PAGE,))
    world.storage.fail_on["save"] = OSError("disk full")

    with pytest.raises(WebsiteCrawlStorageError, match="Error saving crawl data: disk full"):
        world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")


def test_a_job_of_another_workspace_needs_the_provider_to_confirm_access(
    world: CrawlWorld, context: RequestContext
) -> None:
    other = RequestContext(
        request_id="request-2", trace_id=None, account_id="account-2", active_workspace_id="tenant-2"
    )
    world.configure(FIRECRAWL, tenant_id="tenant-2", api_key="other-key")
    _start(world, context, FIRECRAWL, "job-1")
    world.gateways[FIRECRAWL].verify_error = WebsiteCrawlProviderError(
        "Failed to check crawl status. Status code: 404. Error: Job not found"
    )

    with pytest.raises(WebsiteCrawlProviderError, match="Job not found"):
        world.crawling.get_crawl_status(other, provider=FIRECRAWL, job_id="job-1")

    [(credential, job_id)] = world.gateways[FIRECRAWL].verify_calls
    assert (credential.api_key, job_id) == ("other-key", "job-1")
    assert world.gateways[FIRECRAWL].progress_calls == []
    assert not world.job_store.has_receipt(world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2"))


def test_an_unknown_jina_job_is_refused(world: CrawlWorld, context: RequestContext) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Crawl job provider instance is not recorded"):
        world.crawling.get_crawl_status(context, provider=JINA, job_id="task-unknown")

    assert world.jina_requests == []


def test_a_recorded_retired_jina_job_requires_recrawl(world: CrawlWorld, context: RequestContext) -> None:
    world.job_store.save_receipt(world.ref(JINA, "legacy-job"), created_at=NOW)

    with pytest.raises(WebsiteCrawlJobError, match="crawl the website again"):
        world.crawling.get_crawl_status(context, provider=JINA, job_id="legacy-job")

    assert world.jina_requests == []


@pytest.mark.parametrize(("job_id", "message"), [("a/b", "Invalid crawl job ID"), ("x" * 256, "Invalid crawl job ID")])
def test_a_malformed_job_id_is_refused(world: CrawlWorld, context: RequestContext, job_id: str, message: str) -> None:
    with pytest.raises(WebsiteCrawlJobError, match=message):
        world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id=job_id)

    assert world.gateways[FIRECRAWL].progress_calls == []


def test_a_provider_failure_is_reported(world: CrawlWorld, context: RequestContext) -> None:
    _start(world, context, WATERCRAWL, "job-1")
    world.gateways[WATERCRAWL].progress = WebsiteCrawlProviderError("WaterCrawl API key is invalid or expired.")

    with pytest.raises(WebsiteCrawlProviderError, match="API key is invalid or expired"):
        world.crawling.get_crawl_status(context, provider=WATERCRAWL, job_id="job-1")
