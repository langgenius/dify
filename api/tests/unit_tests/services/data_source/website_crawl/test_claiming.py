"""Use case: claim a crawl job a caller selected."""

import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import ClaimedJob, CrawledPage
from services.data_source.website_crawl.errors import (
    WebsiteCrawlJobError,
    WebsiteCrawlProviderError,
    WebsiteCrawlRejectedError,
    WebsiteCrawlStorageError,
)
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
SELF_HOSTED = "http://fc.internal:3002"
PAGES = (CrawledPage(title="A", description="d", source_url="https://example.com/a", markdown="# A"),)


def _resolve(world: CrawlWorld, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef:
    return world.claims.resolve_job_ref(workspace_id=TENANT, provider=provider, job_id=job_id)


def test_a_recorded_job_is_claimed_without_asking_the_provider(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_receipt(ref, created_at=NOW)

    assert _resolve(world, FIRECRAWL, "job-1") == ref
    assert world.gateways[FIRECRAWL].verify_calls == []


def test_a_claim_returns_the_credential_that_reaches_the_job_after_one_read(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_receipt(ref, created_at=NOW)

    claimed = world.claims.claim_job(workspace_id=TENANT, provider=FIRECRAWL, job_id="job-1")

    assert claimed == ClaimedJob(ref=ref, credential=world.access.credential_for(TENANT, FIRECRAWL))
    assert world.credentials.calls[:-1] == [(TENANT, FIRECRAWL)]


def test_a_start_marker_claims_the_job_and_is_made_durable(world: CrawlWorld) -> None:
    ref = world.ref(WATERCRAWL, "job-1")
    world.job_store.mark_started(ref, started_at=NOW)

    assert _resolve(world, WATERCRAWL, "job-1") == ref
    assert world.job_store.has_receipt(ref)
    assert world.gateways[WATERCRAWL].verify_calls == []


def test_retained_results_claim_the_job_and_are_made_durable(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)

    assert _resolve(world, FIRECRAWL, "job-1") == ref
    assert world.job_store.has_receipt(ref)
    assert world.gateways[FIRECRAWL].verify_calls == []


def test_results_left_under_a_provider_that_retains_none_are_neither_looked_up_nor_evidence(
    world: CrawlWorld,
) -> None:
    ref = world.ref(WATERCRAWL, "job-1")
    world.job_store.save_retained_results(ref, PAGES)
    world.storage.calls.clear()

    assert _resolve(world, WATERCRAWL, "job-1") == ref

    assert len(world.gateways[WATERCRAWL].verify_calls) == 1
    # One lookup for the receipt, none for the results.
    assert [operation for operation, _ in world.storage.calls] == ["exists", "save"]


@pytest.mark.parametrize("provider", [FIRECRAWL, WATERCRAWL])
def test_an_unrecorded_job_is_claimed_once_the_provider_confirms_access(
    world: CrawlWorld, provider: WebsiteCrawlProvider
) -> None:
    ref = _resolve(world, provider, "job-1")

    assert ref == world.ref(provider, "job-1")
    [(credential, job_id)] = world.gateways[provider].verify_calls
    assert (credential.api_key, job_id) == ("secret-key", "job-1")
    assert world.job_store.has_receipt(ref)


def test_an_unrecorded_job_the_provider_does_not_confirm_stays_unclaimed(world: CrawlWorld) -> None:
    world.gateways[WATERCRAWL].verify_error = WebsiteCrawlJobError("Crawl job response does not match requested job")

    with pytest.raises(WebsiteCrawlJobError, match="does not match requested job"):
        _resolve(world, WATERCRAWL, "job-1")

    assert world.storage.objects == {}


def test_a_provider_failure_during_the_proof_is_not_a_rejection(world: CrawlWorld) -> None:
    world.gateways[FIRECRAWL].verify_error = WebsiteCrawlProviderError("Failed to check crawl status. Status code: 500")

    with pytest.raises(WebsiteCrawlProviderError) as raised:
        _resolve(world, FIRECRAWL, "job-1")

    assert not isinstance(raised.value, WebsiteCrawlRejectedError)
    assert world.storage.objects == {}


@pytest.mark.parametrize("operation", ["exists", "load_once", "save"])
def test_a_storage_failure_is_reported_with_the_storage_text_and_is_not_a_rejection(
    world: CrawlWorld, operation: str
) -> None:
    if operation == "load_once":
        world.job_store.save_receipt(world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.storage.fail_on[operation] = OSError("bucket unreachable")

    with pytest.raises(WebsiteCrawlStorageError, match="bucket unreachable") as raised:
        _resolve(world, FIRECRAWL, "job-1")

    assert not isinstance(raised.value, WebsiteCrawlRejectedError)


@pytest.mark.parametrize("api_key", [None, ""])
def test_an_unrecorded_job_cannot_be_confirmed_without_an_api_key(world: CrawlWorld, api_key: str | None) -> None:
    world.configure(FIRECRAWL, api_key=api_key)

    with pytest.raises(WebsiteCrawlJobError, match="Provider credential cannot verify crawl job ownership"):
        _resolve(world, FIRECRAWL, "job-1")

    assert world.gateways[FIRECRAWL].verify_calls == []


def test_a_job_recorded_on_another_endpoint_is_not_evidence(world: CrawlWorld) -> None:
    world.job_store.save_receipt(world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.configure(FIRECRAWL, base_url=SELF_HOSTED)

    ref = _resolve(world, FIRECRAWL, "job-1")

    assert ref == world.ref(FIRECRAWL, "job-1", base_url=SELF_HOSTED)
    assert len(world.gateways[FIRECRAWL].verify_calls) == 1


def test_an_unrecorded_jina_job_is_refused(world: CrawlWorld) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Crawl job provider instance is not recorded"):
        _resolve(world, JINA, "task-1")


def test_a_recorded_jina_job_is_claimed(world: CrawlWorld) -> None:
    ref = world.ref(JINA, "task-1")
    world.job_store.save_receipt(ref, created_at=NOW)

    assert _resolve(world, JINA, "task-1") == ref


def test_a_jina_single_page_needs_no_job_and_no_credential(world: CrawlWorld) -> None:
    assert _resolve(world, JINA, "") == world.ref(JINA, "")
    assert world.storage.objects == {}
    assert world.credentials.calls == []


@pytest.mark.parametrize(("job_id", "message"), [("", "Crawl job not found"), ("../job", "Invalid crawl job ID")])
def test_a_missing_or_malformed_job_id_is_refused_before_the_credential_is_read(
    world: CrawlWorld, job_id: str, message: str
) -> None:
    with pytest.raises(WebsiteCrawlJobError, match=message):
        _resolve(world, FIRECRAWL, job_id)

    assert world.credentials.calls == []


def test_a_corrupt_receipt_is_refused(world: CrawlWorld) -> None:
    ref = world.ref(FIRECRAWL, "job-1")
    world.job_store.save_receipt(ref, created_at=NOW)
    [key] = world.storage.objects
    world.storage.objects[key] = b"{not json"

    with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
        _resolve(world, FIRECRAWL, "job-1")
