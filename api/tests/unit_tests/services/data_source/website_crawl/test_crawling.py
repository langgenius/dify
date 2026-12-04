"""Console use cases: starting a crawl and following its progress."""

import datetime

import pytest

from domain.website_crawl.job_ref import JobEvidence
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
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
PAGE = CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A")


def _command(provider: WebsiteCrawlProvider = FIRECRAWL, **options: object) -> StartCrawlCommand:
    return StartCrawlCommand(
        provider=provider, url="https://example.com", options=CrawlOptions.from_mapping(options or {"limit": 1})
    )


class TestStartCrawl:
    def test_returns_the_job_and_records_that_the_workspace_started_it(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

        result = world.crawling.start_crawl(context, _command())

        assert result == CrawlStarted(status="active", job_id="job-1")
        ref = world.ref(FIRECRAWL, "job-1")
        assert world.job_store.find_evidence(ref) is JobEvidence.RECEIPT
        assert world.job_store.started_at(ref) == NOW.timestamp()

    def test_calls_the_provider_with_the_workspaces_credential_and_parsed_options(
        self, world: CrawlWorld, context: RequestContext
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
                    include_paths=("blog/*", "docs/*"),
                    exclude_paths=("admin/*",),
                    prompt="only docs",
                    max_depth=2,
                    use_sitemap=False,
                ),
            )
        ]
        assert world.credentials.calls == [("tenant-1", "firecrawl", "langgenius/firecrawl_datasource")]

    def test_the_job_belongs_to_the_endpoint_the_credential_points_to(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        world.configure(FIRECRAWL, base_url="http://fc.internal:3002")
        world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

        world.crawling.start_crawl(context, _command())

        assert world.job_store.find_evidence(world.ref(FIRECRAWL, "job-1")) is None
        assert (
            world.job_store.find_evidence(world.ref(FIRECRAWL, "job-1", base_url="http://fc.internal:3002"))
            is JobEvidence.RECEIPT
        )

    def test_a_jina_single_page_is_returned_as_sent_and_records_no_job(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        page = {"title": None, "url": "https://example.com", "content": "# Body", "usage": {"tokens": 3}}
        world.gateways[JINA].start = ProviderCrawlStart(status="active", page=page)

        result = world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=False))

        assert result == PageCrawled(status="active", data=page)
        assert world.storage.objects == {}
        assert world.cache.values == {}

    @pytest.mark.parametrize("page", [None, "text", {"title": 5}, {"content": ["not", "text"]}])
    def test_an_unusable_jina_single_page_is_a_provider_failure(
        self, world: CrawlWorld, context: RequestContext, page: object
    ) -> None:
        world.gateways[JINA].start = ProviderCrawlStart(status="active", page=page)

        with pytest.raises(WebsiteCrawlProviderError, match="Invalid crawled page"):
            world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=False))

    def test_a_jina_sub_page_crawl_records_its_job(self, world: CrawlWorld, context: RequestContext) -> None:
        world.gateways[JINA].start = ProviderCrawlStart(status="active", job_id="task-1")

        result = world.crawling.start_crawl(context, _command(JINA, crawl_sub_pages=True))

        assert result == CrawlStarted(status="active", job_id="task-1")
        assert world.job_store.find_evidence(world.ref(JINA, "task-1")) is JobEvidence.RECEIPT

    def test_requires_a_url(self, world: CrawlWorld, context: RequestContext) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="URL is required"):
            world.crawling.start_crawl(
                context, StartCrawlCommand(provider=FIRECRAWL, url="", options=CrawlOptions(limit=1))
            )

        assert world.gateways[FIRECRAWL].start_calls == []

    def test_an_unknown_provider_is_an_input_error(self, world: CrawlWorld, context: RequestContext) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
            world.crawling.start_crawl(
                context, StartCrawlCommand(provider="unknown", url="https://example.com", options=CrawlOptions())
            )

    def test_options_are_required(self) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="Options are required"):
            CrawlOptions.from_mapping({})

    def test_records_nothing_when_the_provider_rejects_the_request(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        world.gateways[FIRECRAWL].start = WebsiteCrawlProviderError("Failed to start crawl job. Status code: 402")

        with pytest.raises(WebsiteCrawlProviderError, match="Status code: 402"):
            world.crawling.start_crawl(context, _command())

        assert world.storage.objects == {}
        assert world.cache.values == {}

    @pytest.mark.parametrize("job_id", [None, "", "a/b", 17, "x" * 256])
    def test_records_nothing_for_a_job_id_that_is_unsafe_to_record(
        self, world: CrawlWorld, context: RequestContext, job_id: object
    ) -> None:
        world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id=job_id)

        with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job ID"):
            world.crawling.start_crawl(context, _command())

        assert world.storage.objects == {}

    def test_an_unusable_configured_endpoint_is_reported(self, world: CrawlWorld, context: RequestContext) -> None:
        world.configure(FIRECRAWL, base_url="ftp://fc.internal")

        with pytest.raises(WebsiteCrawlJobError, match="Invalid provider base URL"):
            world.crawling.start_crawl(context, _command())

        assert world.gateways[FIRECRAWL].start_calls == []

    def test_a_lost_start_marker_does_not_fail_the_crawl(self, world: CrawlWorld, context: RequestContext) -> None:
        world.cache.unavailable = True
        world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

        result = world.crawling.start_crawl(context, _command())

        assert result == CrawlStarted(status="active", job_id="job-1")
        world.cache.unavailable = False
        assert world.job_store.find_evidence(world.ref(FIRECRAWL, "job-1")) is JobEvidence.RECEIPT

    def test_starting_a_crawl_removes_expired_unreferenced_records_of_the_same_endpoint(
        self, world: CrawlWorld, context: RequestContext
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

        assert world.job_store.find_evidence(expired) is None
        assert world.job_store.find_evidence(referenced) is JobEvidence.RECEIPT
        assert world.job_store.find_evidence(recent) is JobEvidence.RECEIPT

    def test_a_failing_cleanup_does_not_fail_the_crawl(self, world: CrawlWorld, context: RequestContext) -> None:
        world.storage.fail_on["scan"] = OSError("storage listing unavailable")
        world.gateways[FIRECRAWL].start = ProviderCrawlStart(status="active", job_id="job-1")

        result = world.crawling.start_crawl(context, _command())

        assert result == CrawlStarted(status="active", job_id="job-1")


class TestGetCrawlStatus:
    def _start(self, world: CrawlWorld, context: RequestContext, provider: WebsiteCrawlProvider, job_id: str) -> None:
        world.gateways[provider].start = ProviderCrawlStart(status="active", job_id=job_id)
        world.crawling.start_crawl(context, _command(provider, crawl_sub_pages=True))

    def test_reports_the_progress_of_a_job_the_workspace_started(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        self._start(world, context, FIRECRAWL, "job-1")
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="scraping", total=4, current=1, pages=())

        progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

        assert progress == CrawlProgress(status="scraping", job_id="job-1", total=4, current=1, data=())
        assert world.gateways[FIRECRAWL].verify_calls == []
        assert world.gateways[FIRECRAWL].progress_calls[0][1] == "job-1"

    def test_completed_firecrawl_results_are_retained_and_timed_from_the_start_marker(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        self._start(world, context, FIRECRAWL, "job-1")
        world.clock.advance(seconds=12.345)
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(
            status="completed", total=1, current=1, pages=(PAGE,)
        )

        progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

        assert progress == CrawlProgress(
            status="completed", job_id="job-1", total=1, current=1, data=(PAGE,), time_consuming="12.35"
        )
        assert world.job_store.load_retained_results(world.ref(FIRECRAWL, "job-1")) == (PAGE,)

    def test_completed_firecrawl_job_without_a_start_marker_reports_no_duration(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        self._start(world, context, FIRECRAWL, "job-1")
        world.cache.values.clear()
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(
            status="completed", total=1, current=1, pages=(PAGE,)
        )

        progress = world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

        assert progress.time_consuming is None

    @pytest.mark.parametrize("provider", [WATERCRAWL, JINA])
    def test_other_providers_report_their_own_duration_and_retain_nothing(
        self, world: CrawlWorld, context: RequestContext, provider: WebsiteCrawlProvider
    ) -> None:
        self._start(world, context, provider, "job-1")
        stored_before = dict(world.storage.objects)
        world.gateways[provider].progress = ProviderCrawlProgress(
            status="completed", total=1, current=1, pages=(PAGE,), elapsed_seconds=62.5
        )

        progress = world.crawling.get_crawl_status(context, provider=provider, job_id="job-1")

        assert progress.time_consuming == 62.5
        assert progress.data == (PAGE,)
        assert world.storage.objects == stored_before

    def test_a_storage_failure_while_retaining_results_is_reported(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        self._start(world, context, FIRECRAWL, "job-1")
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(
            status="completed", total=1, current=1, pages=(PAGE,)
        )
        world.storage.fail_on["save"] = OSError("disk full")

        with pytest.raises(WebsiteCrawlStorageError, match="Error saving crawl data: disk full"):
            world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id="job-1")

    def test_a_job_of_another_workspace_needs_the_provider_to_confirm_access(
        self, world: CrawlWorld, context: RequestContext
    ) -> None:
        other = RequestContext(
            request_id="request-2", trace_id=None, account_id="account-2", active_workspace_id="tenant-2"
        )
        world.configure(FIRECRAWL, tenant_id="tenant-2", api_key="other-key")
        self._start(world, context, FIRECRAWL, "job-1")
        world.gateways[FIRECRAWL].verify_error = WebsiteCrawlProviderError(
            "Failed to check crawl status. Status code: 404. Error: Job not found"
        )

        with pytest.raises(WebsiteCrawlProviderError, match="Job not found"):
            world.crawling.get_crawl_status(other, provider=FIRECRAWL, job_id="job-1")

        [(credential, job_id)] = world.gateways[FIRECRAWL].verify_calls
        assert (credential.api_key, job_id) == ("other-key", "job-1")
        assert world.gateways[FIRECRAWL].progress_calls == []
        assert world.job_store.find_evidence(world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2")) is None

    def test_an_unknown_jina_job_is_refused(self, world: CrawlWorld, context: RequestContext) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Crawl job provider instance is not recorded"):
            world.crawling.get_crawl_status(context, provider=JINA, job_id="task-unknown")

        assert world.gateways[JINA].progress_calls == []

    @pytest.mark.parametrize(
        ("job_id", "message"), [("a/b", "Invalid crawl job ID"), ("x" * 256, "Invalid crawl job ID")]
    )
    def test_a_malformed_job_id_is_refused(
        self, world: CrawlWorld, context: RequestContext, job_id: str, message: str
    ) -> None:
        with pytest.raises(WebsiteCrawlJobError, match=message):
            world.crawling.get_crawl_status(context, provider=FIRECRAWL, job_id=job_id)

        assert world.gateways[FIRECRAWL].progress_calls == []

    def test_a_provider_failure_is_reported(self, world: CrawlWorld, context: RequestContext) -> None:
        self._start(world, context, WATERCRAWL, "job-1")
        world.gateways[WATERCRAWL].progress = WebsiteCrawlProviderError("Unknown WaterCrawl status: 'paused'")

        with pytest.raises(WebsiteCrawlProviderError, match="Unknown WaterCrawl status"):
            world.crawling.get_crawl_status(context, provider=WATERCRAWL, job_id="job-1")
