"""Job identity and ownership rules of website crawl jobs."""

import pytest

from domain.website_crawl.errors import (
    CrawlJobNotFoundError,
    CrawlJobUnclaimableError,
    InvalidCrawlJobIdError,
    InvalidCrawlProviderError,
    InvalidProviderInstanceError,
    ProviderEndpointChangedError,
    StoredWebsiteSourceError,
)
from domain.website_crawl.job_ref import (
    ClaimDecision,
    JobEvidence,
    StoredSourceIdentity,
    StoredWebsiteSource,
    WebsiteJobRef,
    decide_claim,
    parse_job_id,
    parse_lookup_job_id,
    parse_stored_source_identity,
    require_usable_ref,
    resolve_stored_ref_without_instance,
    single_page_ref,
)
from domain.website_crawl.provider import WebsiteCrawlProvider

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
INSTANCE = FIRECRAWL.instance_id()
OTHER_INSTANCE = FIRECRAWL.instance_id("http://fc.internal:3002")


def _ref(provider: WebsiteCrawlProvider = FIRECRAWL, job_id: str = "job_123") -> WebsiteJobRef:
    return WebsiteJobRef(
        tenant_id="tenant-1", provider=provider, provider_instance_id=provider.instance_id(), job_id=job_id
    )


class TestWebsiteJobRef:
    def test_rejects_a_malformed_provider_instance(self) -> None:
        with pytest.raises(InvalidProviderInstanceError, match="Invalid provider instance ID"):
            WebsiteJobRef(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id="not-a-hash", job_id="job")

    def test_same_job_id_on_another_endpoint_is_another_job(self) -> None:
        first = WebsiteJobRef(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE, job_id="job")
        second = WebsiteJobRef(
            tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=OTHER_INSTANCE, job_id="job"
        )

        assert first != second


class TestDecideClaim:
    @pytest.mark.parametrize("provider", list(WebsiteCrawlProvider))
    def test_a_receipt_is_a_claim(self, provider: WebsiteCrawlProvider) -> None:
        assert decide_claim(provider, JobEvidence.RECEIPT) is ClaimDecision.CLAIMED

    @pytest.mark.parametrize("evidence", [JobEvidence.START_MARKER, JobEvidence.RETAINED_RESULTS])
    @pytest.mark.parametrize("provider", list(WebsiteCrawlProvider))
    def test_weaker_evidence_claims_once_and_asks_for_a_receipt(
        self, provider: WebsiteCrawlProvider, evidence: JobEvidence
    ) -> None:
        assert decide_claim(provider, evidence) is ClaimDecision.CLAIMED_RECORD_RECEIPT

    @pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
    def test_no_evidence_needs_the_provider_to_confirm(self, provider: WebsiteCrawlProvider) -> None:
        assert decide_claim(provider, None) is ClaimDecision.NEEDS_REMOTE_PROOF

    def test_no_evidence_is_refused_when_the_provider_cannot_confirm(self) -> None:
        with pytest.raises(CrawlJobUnclaimableError, match="Crawl job provider instance is not recorded"):
            decide_claim(JINA, None)


class TestJobIds:
    @pytest.mark.parametrize("job_id", ["job_123", "a", "A-b_9", "x" * 255])
    def test_accepts_safe_identifiers(self, job_id: str) -> None:
        assert parse_job_id(job_id) == job_id

    @pytest.mark.parametrize("job_id", ["", "x" * 256, "a/b", "a b", "../etc", "job\n", None, 12])
    def test_rejects_unsafe_identifiers(self, job_id: object) -> None:
        with pytest.raises(InvalidCrawlJobIdError, match="Invalid crawl job ID"):
            parse_job_id(job_id)

    def test_lookup_reports_an_empty_identifier_as_not_found(self) -> None:
        with pytest.raises(CrawlJobNotFoundError, match="Crawl job not found"):
            parse_lookup_job_id("")

    def test_lookup_rejects_an_unsafe_identifier(self) -> None:
        with pytest.raises(InvalidCrawlJobIdError):
            parse_lookup_job_id("a/b")


class TestSinglePageRef:
    def test_jina_page_without_a_job_has_the_fixed_instance(self) -> None:
        ref = single_page_ref(tenant_id="tenant-1", provider=JINA, job_id="")

        assert ref == WebsiteJobRef(
            tenant_id="tenant-1", provider=JINA, provider_instance_id=JINA.instance_id(), job_id=""
        )

    @pytest.mark.parametrize(("provider", "job_id"), [(JINA, "job"), (FIRECRAWL, ""), (WATERCRAWL, "")])
    def test_other_sources_are_not_single_pages(self, provider: WebsiteCrawlProvider, job_id: str) -> None:
        assert single_page_ref(tenant_id="tenant-1", provider=provider, job_id=job_id) is None


class TestResolveStoredRefWithoutInstance:
    def test_resolves_a_jina_single_page(self) -> None:
        ref = resolve_stored_ref_without_instance(tenant_id="tenant-1", provider="jinareader", job_id="")

        assert ref.provider is JINA
        assert ref.job_id == ""

    @pytest.mark.parametrize("provider", ["firecrawl", "watercrawl", "jinareader"])
    def test_fails_closed_for_a_job_recorded_without_its_endpoint(self, provider: str) -> None:
        with pytest.raises(StoredWebsiteSourceError, match="crawl the source again"):
            resolve_stored_ref_without_instance(tenant_id="tenant-1", provider=provider, job_id="job")

    def test_rejects_an_unknown_provider(self) -> None:
        with pytest.raises(InvalidCrawlProviderError):
            resolve_stored_ref_without_instance(tenant_id="tenant-1", provider="notion", job_id="job")

    def test_reports_a_missing_job_before_the_missing_endpoint(self) -> None:
        with pytest.raises(CrawlJobNotFoundError):
            resolve_stored_ref_without_instance(tenant_id="tenant-1", provider="firecrawl", job_id="")


class TestParseStoredSourceIdentity:
    def test_reads_the_identity_fields(self) -> None:
        identity = parse_stored_source_identity(
            {"provider": "firecrawl", "job_id": "job", "provider_instance_id": INSTANCE, "url": "https://e.com"}
        )

        assert identity == StoredSourceIdentity(provider="firecrawl", job_id="job", provider_instance_id=INSTANCE)

    def test_defaults_a_missing_job_and_instance(self) -> None:
        identity = parse_stored_source_identity({"provider": "jinareader"})

        assert identity == StoredSourceIdentity(provider="jinareader", job_id="", provider_instance_id=None)

    @pytest.mark.parametrize(
        ("source_info", "message"),
        [
            ({"job_id": "job"}, "Website source provider is not recorded"),
            ({"provider": "firecrawl", "job_id": 5}, "Website source job ID is invalid"),
            (
                {"provider": "firecrawl", "job_id": "job", "provider_instance_id": 5},
                "Website source provider instance is invalid",
            ),
        ],
    )
    def test_rejects_wrongly_typed_fields(self, source_info: dict[str, object], message: str) -> None:
        with pytest.raises(StoredWebsiteSourceError, match=message):
            parse_stored_source_identity(source_info)


class TestRequireUsableRef:
    def test_accepts_a_job_on_the_current_endpoint(self) -> None:
        require_usable_ref(_ref(), current_instance_id=INSTANCE)

    def test_rejects_a_job_recorded_on_another_endpoint(self) -> None:
        with pytest.raises(ProviderEndpointChangedError, match="Website provider endpoint has changed"):
            require_usable_ref(_ref(), current_instance_id=OTHER_INSTANCE)

    @pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
    def test_rejects_a_missing_job_for_providers_that_always_create_one(self, provider: WebsiteCrawlProvider) -> None:
        with pytest.raises(CrawlJobNotFoundError):
            require_usable_ref(_ref(provider, job_id=""), current_instance_id=provider.instance_id())

    def test_accepts_a_jina_single_page(self) -> None:
        require_usable_ref(_ref(JINA, job_id=""), current_instance_id=JINA.instance_id())


class TestStoredWebsiteSource:
    def test_parses_a_recorded_reference(self) -> None:
        source = StoredWebsiteSource.parse({"provider": "firecrawl", "job_id": "job", "provider_instance_id": INSTANCE})

        assert source == StoredWebsiteSource(provider=FIRECRAWL, job_id="job", provider_instance_id=INSTANCE)

    def test_parses_a_reference_stored_before_instances_were_recorded(self) -> None:
        source = StoredWebsiteSource.parse({"provider": "watercrawl", "job_id": "job"})

        assert source == StoredWebsiteSource(provider=WATERCRAWL, job_id="job", provider_instance_id=None)

    def test_accepts_a_stored_job_id_the_claim_format_would_reject(self) -> None:
        source = StoredWebsiteSource.parse({"provider": "firecrawl", "job_id": "job with spaces"})

        assert source is not None
        assert source.job_id == "job with spaces"

    @pytest.mark.parametrize(
        "source_info",
        [
            None,
            "firecrawl",
            {"provider": "notion", "job_id": "job"},
            {"provider": "firecrawl"},
            {"provider": "firecrawl", "job_id": ""},
            {"provider": "firecrawl", "job_id": "a/b"},
            {"provider": "firecrawl", "job_id": "a\\b"},
            {"provider": "firecrawl", "job_id": "a\x00b"},
            {"provider": "firecrawl", "job_id": "job", "provider_instance_id": "not-a-hash"},
        ],
    )
    def test_ignores_sources_that_do_not_name_a_job(self, source_info: object) -> None:
        assert StoredWebsiteSource.parse(source_info) is None
