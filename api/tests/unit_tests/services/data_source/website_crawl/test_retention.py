"""Removing crawl records that no knowledge document needs any more."""

import datetime

import pytest

from domain.website_crawl.job_ref import JobEvidence, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
INSTANCE = FIRECRAWL.instance_id()
SELF_HOSTED = "http://fc.internal:3002"
EXPIRED = NOW - datetime.timedelta(hours=48, seconds=1)
PAGES = (CrawledPage(title="A", description=None, source_url="https://example.com/a", markdown="# A"),)


def _record(world: CrawlWorld, ref: WebsiteJobRef, *, created_at: datetime.datetime = EXPIRED) -> WebsiteJobRef:
    world.job_store.save_receipt(ref, created_at=created_at)
    if ref.provider.retains_completed_results:
        world.job_store.save_retained_results(ref, PAGES)
    return ref


def _has_records(world: CrawlWorld, ref: WebsiteJobRef) -> bool:
    return world.job_store.find_evidence(ref) is not None


class TestCleanupExpiredReceipts:
    def _cleanup(self, world: CrawlWorld, **overrides: object) -> int:
        arguments: dict[str, object] = {
            "tenant_id": TENANT,
            "provider": FIRECRAWL,
            "provider_instance_id": INSTANCE,
        } | overrides
        return world.retention.cleanup_expired_receipts(**arguments)  # type: ignore[arg-type]

    def test_deletes_the_records_of_expired_unreferenced_jobs(self, world: CrawlWorld) -> None:
        expired = _record(world, world.ref(FIRECRAWL, "expired"))
        recent = _record(world, world.ref(FIRECRAWL, "recent"), created_at=NOW - datetime.timedelta(hours=47))

        deleted = self._cleanup(world)

        assert deleted == 1
        assert not _has_records(world, expired)
        assert world.job_store.find_evidence(recent) is JobEvidence.RECEIPT
        assert world.job_store.load_retained_results(recent) == PAGES

    def test_keeps_a_job_a_document_still_references(self, world: CrawlWorld) -> None:
        referenced = _record(world, world.ref(FIRECRAWL, "referenced"))
        world.references.add(
            dataset_id="dataset-1", provider=FIRECRAWL, job_id="referenced", provider_instance_id=INSTANCE
        )

        assert self._cleanup(world) == 0
        assert _has_records(world, referenced)

    def test_a_reference_stored_without_its_endpoint_protects_the_job(self, world: CrawlWorld) -> None:
        referenced = _record(world, world.ref(FIRECRAWL, "referenced"))
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="referenced", provider_instance_id=None)

        assert self._cleanup(world) == 0
        assert _has_records(world, referenced)

    @pytest.mark.parametrize(
        ("provider", "instance", "tenant_id"),
        [
            (WATERCRAWL, WATERCRAWL.instance_id(), TENANT),
            (FIRECRAWL, FIRECRAWL.instance_id(SELF_HOSTED), TENANT),
            (FIRECRAWL, INSTANCE, "tenant-2"),
        ],
    )
    def test_a_reference_to_the_same_job_id_elsewhere_does_not_protect_it(
        self, world: CrawlWorld, provider: WebsiteCrawlProvider, instance: str, tenant_id: str
    ) -> None:
        expired = _record(world, world.ref(FIRECRAWL, "job-1"))
        world.references.add(
            tenant_id=tenant_id,
            dataset_id="dataset-1",
            provider=provider,
            job_id="job-1",
            provider_instance_id=instance,
        )

        assert self._cleanup(world) == 1
        assert not _has_records(world, expired)

    def test_leaves_other_workspaces_and_endpoints_untouched(self, world: CrawlWorld) -> None:
        other_tenant = _record(world, world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2"))
        other_endpoint = _record(world, world.ref(FIRECRAWL, "job-1", base_url=SELF_HOSTED))
        other_provider = _record(world, world.ref(WATERCRAWL, "job-1"))

        assert self._cleanup(world) == 0
        assert _has_records(world, other_tenant)
        assert _has_records(world, other_endpoint)
        assert _has_records(world, other_provider)

    def test_deletes_at_most_the_limit(self, world: CrawlWorld) -> None:
        for index in range(3):
            _record(world, world.ref(FIRECRAWL, f"job-{index}"))

        assert self._cleanup(world, limit=2) == 2

    def test_rejects_a_limit_below_one(self, world: CrawlWorld) -> None:
        with pytest.raises(ValueError, match="Receipt cleanup limit must be positive"):
            self._cleanup(world, limit=0)

    def test_rejects_a_naive_time(self, world: CrawlWorld) -> None:
        with pytest.raises(ValueError, match="Receipt cleanup time must be timezone-aware"):
            self._cleanup(world, now=datetime.datetime(2026, 3, 1))

    def test_a_storage_failure_propagates_to_a_direct_caller(self, world: CrawlWorld) -> None:
        _record(world, world.ref(FIRECRAWL, "expired"))
        world.storage.fail_on["delete"] = OSError("storage down")

        with pytest.raises(OSError, match="storage down"):
            self._cleanup(world)


class TestCleanupAfterCrawlStart:
    def test_runs_once_per_cleanup_turn(self, world: CrawlWorld) -> None:
        first = _record(world, world.ref(FIRECRAWL, "first"))
        world.retention.cleanup_after_crawl_start(world.ref(FIRECRAWL, "trigger"), now=NOW)
        second = _record(world, world.ref(FIRECRAWL, "second"))

        world.retention.cleanup_after_crawl_start(world.ref(FIRECRAWL, "trigger"), now=NOW)

        assert not _has_records(world, first)
        assert _has_records(world, second)

    def test_a_storage_failure_is_swallowed(self, world: CrawlWorld) -> None:
        expired = _record(world, world.ref(FIRECRAWL, "expired"))
        world.storage.fail_on["delete"] = OSError("storage down")

        world.retention.cleanup_after_crawl_start(world.ref(FIRECRAWL, "trigger"), now=NOW)

        world.storage.fail_on.clear()
        assert _has_records(world, expired)

    def test_does_nothing_when_the_cleanup_turn_cannot_be_claimed(self, world: CrawlWorld) -> None:
        expired = _record(world, world.ref(FIRECRAWL, "expired"))
        world.cache.unavailable = True

        world.retention.cleanup_after_crawl_start(world.ref(FIRECRAWL, "trigger"), now=NOW)

        world.cache.unavailable = False
        assert _has_records(world, expired)


class TestCleanupDataset:
    def test_deletes_the_records_only_this_dataset_references(self, world: CrawlWorld) -> None:
        only_here = _record(world, world.ref(FIRECRAWL, "only-here"), created_at=NOW)
        shared = _record(world, world.ref(WATERCRAWL, "shared"), created_at=NOW)
        unrelated = _record(world, world.ref(FIRECRAWL, "unrelated"), created_at=NOW)
        world.references.add(
            dataset_id="dataset-1", provider=FIRECRAWL, job_id="only-here", provider_instance_id=INSTANCE
        )
        world.references.add(
            dataset_id="dataset-1", provider=WATERCRAWL, job_id="shared", provider_instance_id=WATERCRAWL.instance_id()
        )
        world.references.add(
            dataset_id="dataset-2", provider=WATERCRAWL, job_id="shared", provider_instance_id=WATERCRAWL.instance_id()
        )

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert not _has_records(world, only_here)
        assert _has_records(world, shared)
        assert _has_records(world, unrelated)

    def test_a_source_stored_without_its_endpoint_keeps_its_records(self, world: CrawlWorld) -> None:
        ambiguous = _record(world, world.ref(FIRECRAWL, "ambiguous"), created_at=NOW)
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="ambiguous", provider_instance_id=None)

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert _has_records(world, ambiguous)

    def test_another_datasets_source_without_an_endpoint_protects_every_matching_job(self, world: CrawlWorld) -> None:
        job = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
        world.references.add(dataset_id="dataset-2", provider=FIRECRAWL, job_id="job-1", provider_instance_id=None)

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert _has_records(world, job)

    def test_the_same_job_id_on_another_endpoint_is_a_different_job(self, world: CrawlWorld) -> None:
        here = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
        elsewhere = _record(world, world.ref(FIRECRAWL, "job-1", base_url=SELF_HOSTED), created_at=NOW)
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
        world.references.add(
            dataset_id="dataset-2",
            provider=FIRECRAWL,
            job_id="job-1",
            provider_instance_id=FIRECRAWL.instance_id(SELF_HOSTED),
        )

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert not _has_records(world, here)
        assert _has_records(world, elsewhere)

    def test_another_workspaces_records_are_untouched(self, world: CrawlWorld) -> None:
        other = _record(world, world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2"), created_at=NOW)
        mine = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert not _has_records(world, mine)
        assert _has_records(world, other)

    def test_a_dataset_without_website_sources_touches_nothing(self, world: CrawlWorld) -> None:
        job = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)

        world.retention.cleanup_dataset(TENANT, "dataset-1")

        assert _has_records(world, job)

    def test_a_storage_failure_propagates_so_the_cleanup_can_be_retried(self, world: CrawlWorld) -> None:
        _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
        world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
        world.storage.fail_on["delete"] = OSError("storage down")

        with pytest.raises(OSError, match="storage down"):
            world.retention.cleanup_dataset(TENANT, "dataset-1")
