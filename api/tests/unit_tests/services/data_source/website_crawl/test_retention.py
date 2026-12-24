"""Removing crawl records that no knowledge document needs any more."""

import datetime

import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import CrawledPage, CrawlProgress
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
JINA = WebsiteCrawlProvider.JINA_READER
INSTANCE = FIRECRAWL.instance_id()
SELF_HOSTED = "http://fc.internal:3002"
EXPIRED = NOW - datetime.timedelta(hours=48, seconds=1)
PAGES = (CrawledPage(title="A", description=None, source_url="https://example.com/a", markdown="# A"),)


def _record(world: CrawlWorld, ref: WebsiteJobRef, *, created_at: datetime.datetime = EXPIRED) -> WebsiteJobRef:
    world.job_store.save_receipt(ref, created_at=created_at)
    if ref.provider is JINA:
        world.job_store.save_jina_progress(
            ref, CrawlProgress(status="completed", job_id=ref.job_id, total=1, current=1, data=PAGES)
        )
    elif ref.provider.traits.retains_completed_results:
        world.job_store.save_retained_results(ref, PAGES)
    return ref


def _has_records(world: CrawlWorld, ref: WebsiteJobRef) -> bool:
    return world.job_store.has_receipt(ref) or world.job_store.has_retained_results(ref)


def _cleanup(world: CrawlWorld) -> None:
    world.retention.cleanup_after_crawl_start(world.ref(FIRECRAWL, "trigger"), now=NOW)


def test_deletes_the_records_of_expired_unreferenced_jobs(world: CrawlWorld) -> None:
    expired = _record(world, world.ref(FIRECRAWL, "expired"))
    recent = _record(world, world.ref(FIRECRAWL, "recent"), created_at=NOW - datetime.timedelta(hours=47))

    _cleanup(world)

    assert not _has_records(world, expired)
    assert world.job_store.has_receipt(recent)
    assert world.job_store.load_retained_results(recent) == PAGES


def test_keeps_a_job_a_document_still_references(world: CrawlWorld) -> None:
    referenced = _record(world, world.ref(FIRECRAWL, "referenced"))
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="referenced", provider_instance_id=INSTANCE)

    _cleanup(world)

    assert _has_records(world, referenced)


def test_a_reference_stored_without_its_endpoint_protects_the_job(world: CrawlWorld) -> None:
    referenced = _record(world, world.ref(FIRECRAWL, "referenced"))
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="referenced", provider_instance_id=None)

    _cleanup(world)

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
    world: CrawlWorld, provider: WebsiteCrawlProvider, instance: str, tenant_id: str
) -> None:
    expired = _record(world, world.ref(FIRECRAWL, "job-1"))
    world.references.add(
        tenant_id=tenant_id,
        dataset_id="dataset-1",
        provider=provider,
        job_id="job-1",
        provider_instance_id=instance,
    )

    _cleanup(world)

    assert not _has_records(world, expired)


def test_leaves_other_workspaces_and_endpoints_untouched(world: CrawlWorld) -> None:
    other_tenant = _record(world, world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2"))
    other_endpoint = _record(world, world.ref(FIRECRAWL, "job-1", base_url=SELF_HOSTED))
    other_provider = _record(world, world.ref(WATERCRAWL, "job-1"))

    _cleanup(world)

    assert _has_records(world, other_tenant)
    assert _has_records(world, other_endpoint)
    assert _has_records(world, other_provider)


def test_deletes_at_most_one_batch_per_turn(world: CrawlWorld) -> None:
    jobs = [_record(world, world.ref(FIRECRAWL, f"job-{index}")) for index in range(101)]

    _cleanup(world)

    assert sum(_has_records(world, job) for job in jobs) == 1


def test_runs_once_per_cleanup_turn(world: CrawlWorld) -> None:
    first = _record(world, world.ref(FIRECRAWL, "first"))
    _cleanup(world)
    second = _record(world, world.ref(FIRECRAWL, "second"))

    _cleanup(world)

    assert not _has_records(world, first)
    assert _has_records(world, second)


def test_a_storage_failure_is_swallowed(world: CrawlWorld) -> None:
    expired = _record(world, world.ref(FIRECRAWL, "expired"))
    world.storage.fail_on["delete"] = OSError("storage down")

    _cleanup(world)

    world.storage.fail_on.clear()
    assert _has_records(world, expired)


def test_does_nothing_when_the_cleanup_turn_cannot_be_claimed(world: CrawlWorld) -> None:
    expired = _record(world, world.ref(FIRECRAWL, "expired"))
    world.cache.unavailable = True

    _cleanup(world)

    world.cache.unavailable = False
    assert _has_records(world, expired)


def test_deletes_the_records_only_this_dataset_references(world: CrawlWorld) -> None:
    only_here = _record(world, world.ref(FIRECRAWL, "only-here"), created_at=NOW)
    shared = _record(world, world.ref(WATERCRAWL, "shared"), created_at=NOW)
    unrelated = _record(world, world.ref(FIRECRAWL, "unrelated"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="only-here", provider_instance_id=INSTANCE)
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


def test_a_source_stored_without_its_endpoint_keeps_its_records(world: CrawlWorld) -> None:
    ambiguous = _record(world, world.ref(FIRECRAWL, "ambiguous"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="ambiguous", provider_instance_id=None)

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    assert _has_records(world, ambiguous)


def test_another_datasets_source_without_an_endpoint_protects_every_matching_job(world: CrawlWorld) -> None:
    job = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
    world.references.add(dataset_id="dataset-2", provider=FIRECRAWL, job_id="job-1", provider_instance_id=None)

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    assert _has_records(world, job)


def test_the_same_job_id_on_another_endpoint_is_a_different_job(world: CrawlWorld) -> None:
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


def test_another_workspaces_records_are_untouched(world: CrawlWorld) -> None:
    other = _record(world, world.ref(FIRECRAWL, "job-1", tenant_id="tenant-2"), created_at=NOW)
    mine = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    assert not _has_records(world, mine)
    assert _has_records(world, other)


def test_a_dataset_without_website_sources_touches_nothing(world: CrawlWorld) -> None:
    job = _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    assert _has_records(world, job)


def test_a_storage_failure_propagates_so_the_cleanup_can_be_retried(world: CrawlWorld) -> None:
    _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
    world.storage.fail_on["delete"] = OSError("storage down")

    with pytest.raises(OSError, match="storage down"):
        world.retention.cleanup_dataset(TENANT, "dataset-1")


def test_a_provider_that_keeps_no_results_has_only_its_receipt_deleted(world: CrawlWorld) -> None:
    job = _record(world, world.ref(WATERCRAWL, "job-1"), created_at=NOW)
    world.references.add(
        dataset_id="dataset-1", provider=WATERCRAWL, job_id="job-1", provider_instance_id=WATERCRAWL.instance_id()
    )
    world.storage.calls.clear()

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    deleted = [filename for operation, filename in world.storage.calls if operation == "delete"]
    assert len(deleted) == 1
    assert not world.job_store.has_receipt(job)


def test_a_provider_that_keeps_results_has_them_deleted_with_its_receipt(world: CrawlWorld) -> None:
    _record(world, world.ref(FIRECRAWL, "job-1"), created_at=NOW)
    world.references.add(dataset_id="dataset-1", provider=FIRECRAWL, job_id="job-1", provider_instance_id=INSTANCE)
    world.storage.calls.clear()

    world.retention.cleanup_dataset(TENANT, "dataset-1")

    assert len([filename for operation, filename in world.storage.calls if operation == "delete"]) == 2
    assert world.storage.objects == {}


@pytest.mark.parametrize("provider", [WATERCRAWL, JINA])
def test_cleanup_removes_only_expired_unreferenced_provider_artifacts(
    world: CrawlWorld, provider: WebsiteCrawlProvider
) -> None:
    expired = _record(world, world.ref(provider, "jina-" + "1" * 32))
    recent = _record(world, world.ref(provider, "jina-" + "2" * 32), created_at=NOW - datetime.timedelta(hours=24))
    referenced = _record(world, world.ref(provider, "jina-" + "3" * 32))
    other = _record(world, world.ref(provider, expired.job_id, tenant_id="tenant-2"))
    world.references.add(
        dataset_id="dataset-1",
        provider=provider,
        job_id=referenced.job_id,
        provider_instance_id=referenced.provider_instance_id,
    )

    world.retention.cleanup_after_crawl_start(world.ref(provider, "trigger"), now=NOW)

    assert not _has_records(world, expired)
    assert all(world.job_store.has_receipt(ref) for ref in (recent, referenced, other))
    if provider is JINA:
        assert all(world.job_store.load_jina_progress(ref) is not None for ref in (recent, referenced, other))


def test_jina_results_retained_until_the_last_referencing_dataset_is_deleted(world: CrawlWorld) -> None:
    ref = _record(world, world.ref(JINA, "jina-" + "1" * 32), created_at=NOW)
    for dataset_id in ("dataset-1", "dataset-2"):
        world.references.add(
            dataset_id=dataset_id, provider=JINA, job_id=ref.job_id, provider_instance_id=ref.provider_instance_id
        )
    world.retention.cleanup_dataset(TENANT, "dataset-1")
    assert world.job_store.has_receipt(ref)
    assert world.job_store.load_jina_progress(ref) is not None
    # The first dataset's deletion commits before the last source is deleted.
    world.references.by_tenant[TENANT] = [
        document for document in world.references.by_tenant[TENANT] if document.dataset_id != "dataset-1"
    ]
    world.retention.cleanup_dataset(TENANT, "dataset-2")
    assert not _has_records(world, ref)
