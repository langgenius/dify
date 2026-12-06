"""Job identity and ownership rules of website crawl jobs."""

import pytest

from domain.website_crawl.errors import (
    CrawlJobUnclaimableError,
    InvalidCrawlJobIdError,
    InvalidProviderInstanceError,
)
from domain.website_crawl.job_ref import (
    ClaimDecision,
    JobEvidence,
    StoredWebsiteSource,
    WebsiteJobRef,
    decide_claim,
    parse_job_id,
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

    @pytest.mark.parametrize("provider", list(WebsiteCrawlProvider))
    def test_a_start_marker_claims_once_and_asks_for_a_receipt(self, provider: WebsiteCrawlProvider) -> None:
        assert decide_claim(provider, JobEvidence.START_MARKER) is ClaimDecision.CLAIMED_RECORD_RECEIPT

    def test_retained_results_claim_once_for_a_provider_that_retains_them(self) -> None:
        assert decide_claim(FIRECRAWL, JobEvidence.RETAINED_RESULTS) is ClaimDecision.CLAIMED_RECORD_RECEIPT

    def test_retained_results_prove_nothing_for_a_provider_that_does_not_retain_them(self) -> None:
        assert decide_claim(WATERCRAWL, JobEvidence.RETAINED_RESULTS) is ClaimDecision.NEEDS_REMOTE_PROOF
        with pytest.raises(CrawlJobUnclaimableError):
            decide_claim(JINA, JobEvidence.RETAINED_RESULTS)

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


class TestSinglePageRef:
    def test_jina_page_without_a_job_has_the_fixed_instance(self) -> None:
        ref = single_page_ref(tenant_id="tenant-1", provider=JINA, job_id="")

        assert ref == WebsiteJobRef(
            tenant_id="tenant-1", provider=JINA, provider_instance_id=JINA.instance_id(), job_id=""
        )

    @pytest.mark.parametrize(("provider", "job_id"), [(JINA, "job"), (FIRECRAWL, ""), (WATERCRAWL, "")])
    def test_other_sources_are_not_single_pages(self, provider: WebsiteCrawlProvider, job_id: str) -> None:
        assert single_page_ref(tenant_id="tenant-1", provider=provider, job_id=job_id) is None


class TestStoredWebsiteSource:
    def test_references_the_job_it_recorded(self) -> None:
        source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=INSTANCE)

        assert source.may_reference(_ref())

    def test_does_not_reference_the_same_job_id_on_another_endpoint(self) -> None:
        source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=OTHER_INSTANCE)

        assert not source.may_reference(_ref())

    def test_a_source_stored_without_its_endpoint_stands_for_the_job_on_every_endpoint(self) -> None:
        source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=None)
        elsewhere = WebsiteJobRef(
            tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=OTHER_INSTANCE, job_id="job_123"
        )

        assert source.may_reference(_ref())
        assert source.may_reference(elsewhere)

    @pytest.mark.parametrize("instance", [INSTANCE, None])
    def test_does_not_reference_another_job_or_another_providers_job(self, instance: str | None) -> None:
        source = StoredWebsiteSource(provider=FIRECRAWL, job_id="job_123", provider_instance_id=instance)

        assert not source.may_reference(_ref(job_id="job_456"))
        assert not source.may_reference(
            WebsiteJobRef(tenant_id="tenant-1", provider=WATERCRAWL, provider_instance_id=INSTANCE, job_id="job_123")
        )
