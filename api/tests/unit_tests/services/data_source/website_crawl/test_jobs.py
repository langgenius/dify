"""Use cases over existing crawl jobs: claiming them, validating stored sources, and reading their pages."""

import pytest

from domain.website_crawl.job_ref import JobEvidence, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    ProviderCrawlProgress,
    ProviderCredential,
    StoredSourceIdentity,
    WebsiteJobSelection,
    WebsiteSourceMode,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderError,
    WebsiteCrawlStorageError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
SELF_HOSTED = "http://fc.internal:3002"
PAGES = (
    CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A"),
    CrawledPage(title="B", description=None, source_url="https://example.com/b", markdown="# B"),
)


def _resolve(world: CrawlWorld, provider: str, job_id: str) -> WebsiteJobRef:
    return world.jobs.resolve_job_ref(tenant_id=TENANT, selection=WebsiteJobSelection(provider=provider, job_id=job_id))


class TestCredentialFor:
    def test_reads_the_api_key_from_the_providers_credential_field(self, world: CrawlWorld) -> None:
        world.credentials.by_workspace[(TENANT, "firecrawl")] = {
            "firecrawl_api_key": "fc-key",
            "api_key": "not-this-one",
            "base_url": SELF_HOSTED,
        }

        credential = world.jobs.credential_for(TENANT, FIRECRAWL)

        assert credential == ProviderCredential(
            provider=FIRECRAWL, api_key="fc-key", base_url=SELF_HOSTED, instance_id=FIRECRAWL.instance_id(SELF_HOSTED)
        )

    def test_a_workspace_without_a_credential_points_at_the_default_endpoint(self, world: CrawlWorld) -> None:
        world.credentials.by_workspace.clear()

        credential = world.jobs.credential_for(TENANT, WATERCRAWL)

        assert credential == ProviderCredential(
            provider=WATERCRAWL, api_key=None, base_url=None, instance_id=WATERCRAWL.instance_id()
        )

    def test_a_credential_that_cannot_be_refreshed_is_a_crawl_failure(self, world: CrawlWorld) -> None:
        world.credentials.error = WebsiteCrawlCredentialError(
            "Failed to refresh datasource credentials for provider firecrawl"
        )

        with pytest.raises(WebsiteCrawlCredentialError, match="Failed to refresh datasource credentials"):
            world.jobs.credential_for(TENANT, FIRECRAWL)


class TestResolveJobRef:
    def test_a_recorded_job_is_claimed_without_asking_the_provider(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_receipt(ref, created_at=NOW)

        assert _resolve(world, "firecrawl", "job-1") == ref
        assert world.gateways[FIRECRAWL].verify_calls == []

    def test_a_start_marker_claims_the_job_and_is_made_durable(self, world: CrawlWorld) -> None:
        ref = world.ref(WATERCRAWL, "job-1")
        world.job_store.mark_started(ref, started_at=NOW)

        assert _resolve(world, "watercrawl", "job-1") == ref
        assert world.job_store.find_evidence(ref) is JobEvidence.RECEIPT
        assert world.gateways[WATERCRAWL].verify_calls == []

    def test_retained_results_claim_the_job_and_are_made_durable(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_retained_results(ref, PAGES)

        assert _resolve(world, "firecrawl", "job-1") == ref
        assert world.job_store.find_evidence(ref) is JobEvidence.RECEIPT

    @pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
    def test_an_unrecorded_job_is_claimed_once_the_provider_confirms_access(
        self, world: CrawlWorld, provider: WebsiteCrawlProvider
    ) -> None:
        ref = _resolve(world, provider.value, "job-1")

        assert ref == world.ref(provider, "job-1")
        [(credential, job_id)] = world.gateways[provider].verify_calls
        assert (credential.api_key, job_id) == ("secret-key", "job-1")
        assert world.job_store.find_evidence(ref) is JobEvidence.RECEIPT

    def test_an_unrecorded_job_the_provider_does_not_confirm_stays_unclaimed(self, world: CrawlWorld) -> None:
        world.gateways[WATERCRAWL].verify_error = WebsiteCrawlJobError(
            "Crawl job response does not match requested job"
        )

        with pytest.raises(WebsiteCrawlJobError, match="does not match requested job"):
            _resolve(world, "watercrawl", "job-1")

        assert world.storage.objects == {}

    @pytest.mark.parametrize("api_key", [None, ""])
    def test_an_unrecorded_job_cannot_be_confirmed_without_an_api_key(
        self, world: CrawlWorld, api_key: str | None
    ) -> None:
        world.configure(FIRECRAWL, api_key=api_key)

        with pytest.raises(WebsiteCrawlJobError, match="Provider credential cannot verify crawl job ownership"):
            _resolve(world, "firecrawl", "job-1")

        assert world.gateways[FIRECRAWL].verify_calls == []

    def test_a_job_recorded_on_another_endpoint_is_not_evidence(self, world: CrawlWorld) -> None:
        world.job_store.save_receipt(world.ref(FIRECRAWL, "job-1"), created_at=NOW)
        world.configure(FIRECRAWL, base_url=SELF_HOSTED)

        ref = _resolve(world, "firecrawl", "job-1")

        assert ref == world.ref(FIRECRAWL, "job-1", base_url=SELF_HOSTED)
        assert len(world.gateways[FIRECRAWL].verify_calls) == 1

    def test_an_unrecorded_jina_job_is_refused(self, world: CrawlWorld) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Crawl job provider instance is not recorded"):
            _resolve(world, "jinareader", "task-1")

    def test_a_recorded_jina_job_is_claimed(self, world: CrawlWorld) -> None:
        ref = world.ref(JINA, "task-1")
        world.job_store.save_receipt(ref, created_at=NOW)

        assert _resolve(world, "jinareader", "task-1") == ref

    def test_a_jina_single_page_needs_no_job(self, world: CrawlWorld) -> None:
        assert _resolve(world, "jinareader", "") == world.ref(JINA, "")
        assert world.storage.objects == {}

    def test_an_unknown_provider_is_an_input_error(self, world: CrawlWorld) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
            _resolve(world, "notion", "job-1")

    @pytest.mark.parametrize(("job_id", "message"), [("", "Crawl job not found"), ("../job", "Invalid crawl job ID")])
    def test_a_missing_or_malformed_job_id_is_refused(self, world: CrawlWorld, job_id: str, message: str) -> None:
        with pytest.raises(WebsiteCrawlJobError, match=message):
            _resolve(world, "firecrawl", job_id)

    def test_a_corrupt_receipt_is_refused(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_receipt(ref, created_at=NOW)
        [key] = world.storage.objects
        world.storage.objects[key] = b"{not json"

        with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
            _resolve(world, "firecrawl", "job-1")


class TestUsableCredential:
    @pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
    def test_a_missing_job_is_not_found_for_providers_that_always_create_one(
        self, world: CrawlWorld, provider: WebsiteCrawlProvider
    ) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Crawl job not found"):
            world.jobs.usable_credential(world.ref(provider, ""))

    def test_a_jina_single_page_needs_no_job(self, world: CrawlWorld) -> None:
        credential = world.jobs.usable_credential(world.ref(JINA, ""))

        assert credential.instance_id == JINA.instance_id()


class TestStoredJobRef:
    def test_rebuilds_the_reference_a_source_recorded(self, world: CrawlWorld) -> None:
        instance = FIRECRAWL.instance_id(SELF_HOSTED)

        ref = world.jobs.stored_job_ref(
            tenant_id=TENANT, provider="firecrawl", job_id="job-1", provider_instance_id=instance
        )

        assert ref == WebsiteJobRef(tenant_id=TENANT, provider=FIRECRAWL, provider_instance_id=instance, job_id="job-1")

    def test_a_malformed_recorded_instance_is_refused(self, world: CrawlWorld) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Invalid provider instance ID"):
            world.jobs.stored_job_ref(
                tenant_id=TENANT, provider="firecrawl", job_id="job-1", provider_instance_id="not-a-hash"
            )

    def test_a_jina_single_page_stored_without_its_endpoint_resolves(self, world: CrawlWorld) -> None:
        ref = world.jobs.stored_job_ref(tenant_id=TENANT, provider="jinareader", job_id="", provider_instance_id=None)

        assert ref == world.ref(JINA, "")

    @pytest.mark.parametrize("provider", ["firecrawl", "watercrawl", "jinareader"])
    def test_a_job_stored_without_its_endpoint_fails_closed(self, world: CrawlWorld, provider: str) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="crawl the source again"):
            world.jobs.stored_job_ref(tenant_id=TENANT, provider=provider, job_id="job-1", provider_instance_id=None)

    def test_a_missing_job_is_reported_before_the_missing_endpoint(self, world: CrawlWorld) -> None:
        with pytest.raises(WebsiteCrawlJobError, match="Crawl job not found"):
            world.jobs.stored_job_ref(tenant_id=TENANT, provider="firecrawl", job_id="", provider_instance_id=None)

    @pytest.mark.parametrize("instance", [FIRECRAWL.instance_id(), None])
    def test_an_unknown_provider_is_an_input_error(self, world: CrawlWorld, instance: str | None) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
            world.jobs.stored_job_ref(
                tenant_id=TENANT, provider="notion", job_id="job-1", provider_instance_id=instance
            )


class TestValidateStoredSource:
    @staticmethod
    def _source(**overrides: object) -> dict[str, object]:
        return {
            "provider": "firecrawl",
            "job_id": "job-1",
            "provider_instance_id": FIRECRAWL.instance_id(),
            "url": "https://example.com/a",
        } | overrides

    def test_accepts_a_source_on_the_current_endpoint_without_fetching_it(self, world: CrawlWorld) -> None:
        ref = world.jobs.validate_stored_source(tenant_id=TENANT, source_info=self._source())

        assert ref == world.ref(FIRECRAWL, "job-1")
        assert world.gateways[FIRECRAWL].progress_calls == []
        assert world.gateways[FIRECRAWL].verify_calls == []
        assert world.storage.objects == {}

    def test_rejects_a_source_recorded_on_another_endpoint(self, world: CrawlWorld) -> None:
        world.configure(FIRECRAWL, base_url=SELF_HOSTED)

        with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
            world.jobs.validate_stored_source(tenant_id=TENANT, source_info=self._source())

    def test_accepts_a_jina_single_page_stored_without_its_endpoint(self, world: CrawlWorld) -> None:
        ref = world.jobs.validate_stored_source(
            tenant_id=TENANT, source_info={"provider": "jinareader", "job_id": "", "url": "https://example.com"}
        )

        assert ref == world.ref(JINA, "")

    def test_a_job_stored_without_its_endpoint_fails_closed(self, world: CrawlWorld) -> None:
        source = self._source()
        del source["provider_instance_id"]

        with pytest.raises(WebsiteCrawlJobError, match="crawl the source again"):
            world.jobs.validate_stored_source(tenant_id=TENANT, source_info=source)

    def test_a_source_that_names_no_job_or_endpoint_reads_as_empty(self) -> None:
        identity = StoredSourceIdentity.from_source_info({"provider": "jinareader"})

        assert identity == StoredSourceIdentity(provider="jinareader", job_id="", provider_instance_id=None)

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
    def test_rejects_a_malformed_source(self, world: CrawlWorld, overrides: dict[str, object], message: str) -> None:
        with pytest.raises(WebsiteCrawlJobError, match=message):
            world.jobs.validate_stored_source(tenant_id=TENANT, source_info=self._source(**overrides))

    def test_an_unknown_provider_is_an_input_error(self, world: CrawlWorld) -> None:
        with pytest.raises(WebsiteCrawlInputError, match="Invalid provider"):
            world.jobs.validate_stored_source(tenant_id=TENANT, source_info=self._source(provider="notion"))

    def test_a_malformed_instance_is_reported_before_an_unknown_provider(self, world: CrawlWorld) -> None:
        source = self._source(provider="notion", provider_instance_id="not-a-hash")

        with pytest.raises(WebsiteCrawlJobError, match="Website source provider instance is invalid"):
            world.jobs.validate_stored_source(tenant_id=TENANT, source_info=source)


class TestReadSourcePageFromItsJob:
    def test_firecrawl_pages_come_from_the_retained_results(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_retained_results(ref, PAGES)

        page = _read(world, ref, "https://example.com/a")

        assert page == CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A")
        assert world.gateways[FIRECRAWL].progress_calls == []

    def test_a_retained_page_stored_without_markdown_has_empty_content(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_retained_results(ref, PAGES)
        [key] = world.storage.objects
        world.storage.objects[key] = b'[{"title": "B", "source_url": "https://example.com/b"}]'

        page = _read(world, ref, "https://example.com/b")

        assert page == CrawledPage(title="B", description=None, source_url="https://example.com/b", markdown="")

    def test_a_page_the_job_does_not_contain_is_none(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_retained_results(ref, PAGES)

        assert _read(world, ref, "https://example.com/missing") is None

    def test_firecrawl_results_not_yet_retained_are_fetched_once_and_kept(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="completed", total=2, current=2, pages=PAGES)

        first = _read(world, ref, "https://example.com/a")
        second = _read(world, ref, "https://example.com/a")

        assert first == second
        assert first is not None
        assert first.markdown == "# A"
        assert len(world.gateways[FIRECRAWL].progress_calls) == 1
        assert world.job_store.load_retained_results(ref) == PAGES

    def test_an_unfinished_firecrawl_job_has_no_pages_yet(self, world: CrawlWorld) -> None:
        world.gateways[FIRECRAWL].progress = ProviderCrawlProgress(status="scraping", total=2, current=1, pages=())

        with pytest.raises(WebsiteCrawlJobError, match="Crawl job is not completed"):
            _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a")

    def test_corrupt_retained_results_are_reported(self, world: CrawlWorld) -> None:
        ref = world.ref(FIRECRAWL, "job-1")
        world.job_store.save_retained_results(ref, PAGES)
        [key] = world.storage.objects
        world.storage.objects[key] = b'{"not": "a list"}'

        with pytest.raises(WebsiteCrawlStorageError, match="Invalid crawl cache data"):
            _read(world, ref, "https://example.com/a")

    @pytest.mark.parametrize("provider", [WATERCRAWL, JINA])
    def test_other_providers_serve_the_jobs_page_on_request(
        self, world: CrawlWorld, provider: WebsiteCrawlProvider
    ) -> None:
        page = CrawledPage(title="A", description=None, source_url="https://example.com/a", markdown="# A")
        world.gateways[provider].pages[("job-1", "https://example.com/a")] = page

        assert _read(world, world.ref(provider, "job-1"), "https://example.com/a") == page
        assert _read(world, world.ref(provider, "job-1"), "https://example.com/missing") is None
        assert world.storage.objects == {}

    @pytest.mark.parametrize("provider", list(WebsiteCrawlProvider))
    def test_a_job_recorded_on_another_endpoint_is_not_read(
        self, world: CrawlWorld, provider: WebsiteCrawlProvider
    ) -> None:
        ref = WebsiteJobRef(
            tenant_id=TENANT,
            provider=provider,
            provider_instance_id=FIRECRAWL.instance_id("https://elsewhere.example.com"),
            job_id="job-1",
        )

        with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
            _read(world, ref, "https://example.com/a")

        assert world.gateways[provider].read_page_calls == []
        assert world.gateways[provider].progress_calls == []


class TestReadSourcePageAfresh:
    @pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
    def test_scrapes_through_the_workspaces_credential(self, world: CrawlWorld, provider: WebsiteCrawlProvider) -> None:
        page = CrawledPage(title="A", description=None, source_url="https://example.com/a", markdown="# A")
        world.gateways[provider].scraped = page

        result = _read(world, world.ref(provider, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)

        assert result == page
        [(credential, url, only_main_content)] = world.gateways[provider].scrape_calls
        assert (credential.api_key, url, only_main_content) == ("secret-key", "https://example.com/a", True)
        assert world.gateways[provider].read_page_calls == []
        assert world.gateways[provider].progress_calls == []

    def test_jina_reads_the_page_itself_instead_of_the_job(self, world: CrawlWorld) -> None:
        page = CrawledPage(title="Fresh", description=None, source_url="https://example.com/a", markdown="# Fresh")
        world.gateways[JINA].pages[("", "https://example.com/a")] = page

        result = _read(world, world.ref(JINA, "task-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)

        assert result == page
        assert world.gateways[JINA].scrape_calls == []

    def test_a_job_recorded_on_another_endpoint_is_not_scraped(self, world: CrawlWorld) -> None:
        world.configure(FIRECRAWL, base_url=SELF_HOSTED)

        with pytest.raises(WebsiteCrawlJobError, match="Website provider endpoint has changed"):
            _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)

        assert world.gateways[FIRECRAWL].scrape_calls == []

    def test_a_provider_failure_is_reported(self, world: CrawlWorld) -> None:
        world.gateways[FIRECRAWL].scraped = WebsiteCrawlProviderError("Failed to scrape URL. Status code: 418")

        with pytest.raises(WebsiteCrawlProviderError, match="Status code: 418"):
            _read(world, world.ref(FIRECRAWL, "job-1"), "https://example.com/a", WebsiteSourceMode.SCRAPE)


def _read(
    world: CrawlWorld, ref: WebsiteJobRef, url: str, mode: WebsiteSourceMode = WebsiteSourceMode.CRAWL
) -> CrawledPage | None:
    return world.jobs.read_source_page(ref, url, mode=mode, only_main_content=True)
