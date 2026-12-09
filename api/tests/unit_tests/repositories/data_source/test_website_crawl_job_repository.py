"""Crawl job records over object storage and Redis.

Key layouts and stored JSON are a persisted format, so the expected values below are pinned to what earlier
releases wrote.
"""

import datetime
import json
import logging
from hashlib import sha256

import pytest
from redis.exceptions import LockNotOwnedError

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
from services.data_source.website_crawl.contracts import CrawledPage, CrawlProgress
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlStorageError
from tests.helpers.unit.services.website_crawl_fakes import InMemoryKeyValueCache, InMemoryObjectStorage

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
WATERCRAWL = WebsiteCrawlProvider.WATERCRAWL
INSTANCE = "ce9f1d3a249cf1516fed4c4f9d2849f4c11faf1bccfea1b8080d53fecc2e4797"
JOB_DIGEST = "9510d557880fef05055deb11a8c8c4072dbccc5f2d13766a158275d5f6dba862"
PREFIX = f"website_files/tenant-1/firecrawl/{INSTANCE}/"
RESULTS_KEY = f"{PREFIX}{JOB_DIGEST}.json"
RECEIPT_KEY = f"{PREFIX}{JOB_DIGEST}.receipt.json"
MARKER_KEY = f"website_crawl:tenant-1:firecrawl:{INSTANCE}:{JOB_DIGEST}"
CLEANUP_KEY = f"website_crawl_receipt_cleanup:tenant-1:firecrawl:{INSTANCE}"
CREATED_AT = datetime.datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=datetime.UTC)
RECEIPT_JSON = (
    '{"created_at":"2026-01-02T03:04:05.678000Z","job_ref":{"tenant_id":"tenant-1","provider":"firecrawl",'
    f'"provider_instance_id":"{INSTANCE}","job_id":"job_123"}}}}'
)


def _ref(
    job_id: str = "job_123",
    *,
    tenant_id: str = "tenant-1",
    provider: WebsiteCrawlProvider = FIRECRAWL,
    provider_instance_id: str | None = None,
) -> WebsiteJobRef:
    return WebsiteJobRef(
        workspace_id=tenant_id,
        provider=provider,
        provider_instance_id=provider_instance_id or provider.instance_id(),
        job_id=job_id,
    )


@pytest.fixture
def storage() -> InMemoryObjectStorage:
    return InMemoryObjectStorage()


@pytest.fixture
def cache() -> InMemoryKeyValueCache:
    return InMemoryKeyValueCache()


@pytest.fixture
def repository(storage: InMemoryObjectStorage, cache: InMemoryKeyValueCache) -> WebsiteCrawlJobRepository:
    return WebsiteCrawlJobRepository(storage=storage, cache=cache)


def test_receipt_is_written_where_and_how_earlier_releases_wrote_it(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    repository.save_receipt(_ref(), created_at=CREATED_AT)

    assert storage.objects == {RECEIPT_KEY: RECEIPT_JSON.encode()}


def test_receipt_written_by_an_earlier_release_is_found(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[RECEIPT_KEY] = RECEIPT_JSON.encode()

    assert repository.has_receipt(_ref())
    assert repository.receipt_created_at(_ref()) == CREATED_AT


def test_start_marker_key_and_lifetime(repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache) -> None:
    repository.mark_started(_ref(), started_at=CREATED_AT)

    assert cache.values == {MARKER_KEY: str(CREATED_AT.timestamp()).encode()}
    assert cache.expirations == {MARKER_KEY: 24 * 60 * 60}


def test_retained_results_key_and_content(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    page = CrawledPage(title="T", description=None, source_url="https://e.com", markdown="# T")

    repository.save_retained_results(_ref(), [page])

    assert storage.objects == {
        RESULTS_KEY: b'[{"title": "T", "description": null, "source_url": "https://e.com", "markdown": "# T"}]'
    }


def test_jina_snapshot_uses_the_existing_scoped_key_and_progress_format(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    jina = WebsiteCrawlProvider.JINA_READER
    ref = _ref("jina-" + "1" * 32, provider=jina)
    digest = sha256(ref.job_id.encode()).hexdigest()
    key = f"website_files/tenant-1/jinareader/{jina.instance_id()}/{digest}.json"
    page = CrawledPage(title="T", description=None, source_url="https://e.com", markdown="# T")
    progress = CrawlProgress(
        status="completed", job_id=ref.job_id, total=2, current=2, data=(page,), time_consuming=1.5
    )
    # The pre-refactor local implementation wrote the full progress object at this key.
    expected = {
        "status": "completed",
        "job_id": ref.job_id,
        "total": 2,
        "current": 2,
        "data": [{"title": "T", "description": None, "source_url": "https://e.com", "markdown": "# T"}],
        "time_consuming": 1.5,
    }
    storage.objects[key] = json.dumps(expected).encode()
    assert repository.load_jina_progress(ref) == progress
    repository.save_jina_progress(ref, progress)
    assert set(storage.objects) == {key}
    assert json.loads(storage.objects[key]) == expected
    assert repository.load_jina_progress(_ref(ref.job_id, tenant_id="tenant-2", provider=jina)) is None

    storage.objects[key] = json.dumps(expected | {"job_id": "jina-" + "2" * 32}).encode()
    with pytest.raises(WebsiteCrawlJobError, match="Invalid Jina Reader crawl result"):
        repository.load_jina_progress(ref)
    storage.objects[key] = json.dumps(expected | {"status": "active"}).encode()
    with pytest.raises(WebsiteCrawlJobError, match="Invalid Jina Reader crawl result"):
        repository.load_jina_progress(ref)


def test_jina_snapshot_distinguishes_missing_objects_from_storage_failures(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    ref = _ref("jina-" + "1" * 32, provider=WebsiteCrawlProvider.JINA_READER)
    progress = CrawlProgress(status="failed", job_id=ref.job_id, total=1, current=1, data=())
    repository.save_jina_progress(ref, progress)

    storage.fail_on["load_once"] = FileNotFoundError("snapshot disappeared")
    assert repository.load_jina_progress(ref) is None

    storage.fail_on["load_once"] = OSError("storage down")
    with pytest.raises(WebsiteCrawlStorageError, match="storage down"):
        repository.load_jina_progress(ref)

    storage.fail_on["save"] = OSError("disk full")
    with pytest.raises(WebsiteCrawlStorageError, match="disk full"):
        repository.save_jina_progress(ref, progress)


def test_jina_worker_lock_logs_warning_when_release_raises_lock_not_owned_error(
    repository: WebsiteCrawlJobRepository,
    cache: InMemoryKeyValueCache,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ref = _ref("jina-" + "1" * 32, provider=WebsiteCrawlProvider.JINA_READER)

    class _ExpiredLock:
        def __init__(self) -> None:
            self.blocking: bool | None = None
            self.released = False

        def acquire(self, blocking: bool = False) -> bool:
            self.blocking = blocking
            return True

        def release(self) -> None:
            self.released = True
            raise LockNotOwnedError("Cannot release a lock that's no longer owned")

    expired_lock = _ExpiredLock()
    lock_timeouts: list[float] = []

    def _lock(_name: str, *, timeout: float) -> _ExpiredLock:
        lock_timeouts.append(timeout)
        return expired_lock

    monkeypatch.setattr(cache, "lock", _lock)

    with caplog.at_level(logging.WARNING):
        with repository.hold_jina_worker_lock(ref, timeout=600) as acquired:
            assert acquired is True

    assert lock_timeouts == [600]
    assert expired_lock.blocking is False
    assert expired_lock.released is True
    assert any(
        record.levelno == logging.WARNING
        and f"tenant={ref.workspace_id}" in record.message
        and ref.job_id in record.message
        for record in caplog.records
    )


def test_cleanup_turn_key_and_lifetime(repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache) -> None:
    claimed = repository.claim_cleanup_turn(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)

    assert claimed is True
    assert cache.values == {CLEANUP_KEY: b"1"}
    assert cache.expirations == {CLEANUP_KEY: 60 * 60}


def test_nothing_recorded(repository: WebsiteCrawlJobRepository) -> None:
    assert not repository.has_receipt(_ref())
    assert not repository.has_start_marker(_ref())
    assert not repository.has_retained_results(_ref())


def test_each_kind_of_record_is_found_on_its_own(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    repository.mark_started(_ref("marked"), started_at=CREATED_AT)
    repository.save_receipt(_ref("received"), created_at=CREATED_AT)
    storage.objects[RESULTS_KEY] = b"[]"

    assert repository.has_start_marker(_ref("marked"))
    assert not repository.has_receipt(_ref("marked"))
    assert repository.has_receipt(_ref("received"))
    assert not repository.has_start_marker(_ref("received"))
    assert repository.has_retained_results(_ref())
    assert not repository.has_receipt(_ref())


@pytest.mark.parametrize(
    "other",
    [
        _ref(tenant_id="tenant-2"),
        _ref(provider_instance_id=FIRECRAWL.instance_id("http://fc.internal:3002")),
        _ref(provider=WATERCRAWL),
        _ref("job_456"),
    ],
)
def test_records_are_scoped_to_workspace_provider_instance_and_job(
    repository: WebsiteCrawlJobRepository, other: WebsiteJobRef
) -> None:
    repository.save_receipt(_ref(), created_at=CREATED_AT)
    repository.mark_started(_ref(), started_at=CREATED_AT)
    repository.save_retained_results(_ref(), [_page("A")])

    assert not repository.has_receipt(other)
    assert not repository.has_start_marker(other)
    assert not repository.has_retained_results(other)


def test_an_unreadable_start_marker_is_treated_as_missing(
    repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
) -> None:
    repository.mark_started(_ref(), started_at=CREATED_AT)
    cache.unavailable = True

    assert not repository.has_start_marker(_ref())


def test_a_corrupt_receipt_is_rejected(repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage) -> None:
    storage.objects[RECEIPT_KEY] = b"{not json"

    with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
        repository.has_receipt(_ref())


def test_a_receipt_with_unknown_fields_is_rejected(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    receipt = json.loads(RECEIPT_JSON) | {"owner": "someone"}
    storage.objects[RECEIPT_KEY] = json.dumps(receipt).encode()

    with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
        repository.has_receipt(_ref())


def test_a_receipt_naming_another_job_is_rejected(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[RECEIPT_KEY] = RECEIPT_JSON.replace("job_123", "job_456").encode()

    with pytest.raises(WebsiteCrawlJobError, match="Crawl job receipt does not match requested job"):
        repository.has_receipt(_ref())


@pytest.mark.parametrize("operation", ["exists", "load_once"])
def test_a_storage_failure_while_reading_a_receipt_is_a_storage_error(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage, operation: str
) -> None:
    repository.save_receipt(_ref(), created_at=CREATED_AT)
    storage.fail_on[operation] = OSError("storage down")

    with pytest.raises(WebsiteCrawlStorageError, match="storage down"):
        repository.has_receipt(_ref())


def test_a_storage_failure_while_looking_for_results_is_a_storage_error(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.fail_on["exists"] = OSError("storage down")

    with pytest.raises(WebsiteCrawlStorageError, match="storage down"):
        repository.has_retained_results(_ref())


def test_a_storage_failure_while_saving_a_receipt_is_a_storage_error(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.fail_on["save"] = OSError("disk full")

    with pytest.raises(WebsiteCrawlStorageError, match="disk full"):
        repository.save_receipt(_ref(), created_at=CREATED_AT)


def test_started_at_reads_back_the_recorded_time(repository: WebsiteCrawlJobRepository) -> None:
    repository.mark_started(_ref(), started_at=CREATED_AT)

    assert repository.started_at(_ref()) == CREATED_AT.timestamp()


def test_started_at_is_none_without_a_marker(repository: WebsiteCrawlJobRepository) -> None:
    assert repository.started_at(_ref()) is None


def test_a_marker_that_holds_no_time_fails_with_the_parser_text(
    repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
) -> None:
    repository.mark_started(_ref(), started_at=CREATED_AT)
    cache.values[MARKER_KEY] = b"not-a-time"

    with pytest.raises(WebsiteCrawlStorageError, match="could not convert string to float: b'not-a-time'"):
        repository.started_at(_ref())


def test_cache_failures_never_raise(repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache) -> None:
    cache.unavailable = True

    repository.mark_started(_ref(), started_at=CREATED_AT)

    assert repository.started_at(_ref()) is None
    assert (
        repository.claim_cleanup_turn(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)
        is False
    )


def test_cleanup_turn_is_claimed_once(repository: WebsiteCrawlJobRepository) -> None:
    first = repository.claim_cleanup_turn(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)
    second = repository.claim_cleanup_turn(workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)

    assert (first, second) == (True, False)


def test_round_trip(repository: WebsiteCrawlJobRepository) -> None:
    pages = [
        CrawledPage(title="A", description="d", source_url="https://e.com/a", markdown="# A"),
        CrawledPage(title=None, description=None, source_url="https://e.com/b", markdown=None),
    ]

    repository.save_retained_results(_ref(), pages)

    assert repository.load_retained_results(_ref()) == tuple(pages)


def test_results_stored_sparsely_by_an_earlier_release_stay_readable(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[RESULTS_KEY] = b'[{"title": null, "source_url": "https://e.com/b"}]'

    assert repository.load_retained_results(_ref()) == (
        CrawledPage(title=None, description=None, source_url="https://e.com/b", markdown=""),
    )


def test_saving_replaces_earlier_results(repository: WebsiteCrawlJobRepository) -> None:
    repository.save_retained_results(_ref(), [_page("old")])
    repository.save_retained_results(_ref(), [_page("new")])

    assert repository.load_retained_results(_ref()) == (_page("new"),)


def test_saving_no_documents_stores_nothing(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    repository.save_retained_results(_ref(), [])

    assert storage.objects == {}
    assert repository.load_retained_results(_ref()) is None


def test_an_empty_file_holds_no_documents(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[RESULTS_KEY] = b""

    assert repository.load_retained_results(_ref()) == ()


def test_a_storage_failure_while_saving_is_reported(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.fail_on["save"] = OSError("disk full")

    with pytest.raises(WebsiteCrawlStorageError, match="Error saving crawl data: disk full"):
        repository.save_retained_results(_ref(), [_page("A")])


@pytest.mark.parametrize(
    ("stored", "message"),
    [
        (b'{"title": "A"}', "Invalid crawl cache data"),
        (b'["page"]', "Invalid Firecrawl crawl cache document"),
        (b"{not json", "Expecting property name enclosed in double quotes"),
        (b"\xff\xfe", "'utf-8' codec can't decode byte 0xff"),
        (b'[{"title": 5, "source_url": "u"}]', "Invalid Firecrawl crawl cache field: title"),
        (b'[{"title": "A", "source_url": "u", "markdown": 5}]', "Invalid Firecrawl crawl cache field: markdown"),
    ],
)
def test_corrupt_results_are_rejected(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage, stored: bytes, message: str
) -> None:
    storage.objects[RESULTS_KEY] = stored

    with pytest.raises(WebsiteCrawlStorageError, match=message):
        repository.load_retained_results(_ref())


CUTOFF = datetime.datetime(2026, 1, 3, tzinfo=datetime.UTC)


def _list(repository: WebsiteCrawlJobRepository, *, limit: int = 100) -> tuple[WebsiteJobRef, ...]:
    return repository.list_receipts_created_before(
        workspace_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE, cutoff=CUTOFF, limit=limit
    )


def test_returns_only_receipts_older_than_the_cutoff(repository: WebsiteCrawlJobRepository) -> None:
    repository.save_receipt(_ref("old"), created_at=CUTOFF - datetime.timedelta(seconds=1))
    repository.save_receipt(_ref("at-cutoff"), created_at=CUTOFF)
    repository.save_receipt(_ref("new"), created_at=CUTOFF + datetime.timedelta(seconds=1))

    assert set(_list(repository)) == {_ref("old"), _ref("at-cutoff")}


def test_stays_within_one_workspace_and_provider_instance(repository: WebsiteCrawlJobRepository) -> None:
    old = CUTOFF - datetime.timedelta(days=1)
    repository.save_receipt(_ref("mine"), created_at=old)
    repository.save_receipt(_ref("other-tenant", tenant_id="tenant-2"), created_at=old)
    repository.save_receipt(
        _ref("other-instance", provider_instance_id=FIRECRAWL.instance_id("http://fc.internal:3002")),
        created_at=old,
    )
    repository.save_receipt(_ref("other-provider", provider=WATERCRAWL), created_at=old)

    assert _list(repository) == (_ref("mine"),)


def test_stops_at_the_limit(repository: WebsiteCrawlJobRepository) -> None:
    old = CUTOFF - datetime.timedelta(days=1)
    for index in range(5):
        repository.save_receipt(_ref(f"job_{index}"), created_at=old)

    assert len(_list(repository, limit=2)) == 2


def test_ignores_results_files_and_unreadable_receipts(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    old = CUTOFF - datetime.timedelta(days=1)
    repository.save_receipt(_ref("good"), created_at=old)
    repository.save_retained_results(_ref("good"), [_page("A")])
    storage.objects[f"{PREFIX}corrupt.receipt.json"] = b"{not json"

    assert _list(repository) == (_ref("good"),)


def test_ignores_a_receipt_stored_under_a_key_that_is_not_its_own(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[f"{PREFIX}{'0' * 64}.receipt.json"] = RECEIPT_JSON.encode()

    assert _list(repository) == ()


def test_ignores_a_receipt_that_names_another_workspace(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.objects[RECEIPT_KEY] = RECEIPT_JSON.replace("tenant-1", "tenant-2").encode()

    assert _list(repository) == ()


def test_a_missing_prefix_holds_no_receipts(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    storage.fail_on["scan"] = FileNotFoundError(PREFIX)

    assert _list(repository) == ()


def test_the_receipt_and_the_retained_results_are_deleted_separately(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
) -> None:
    repository.save_receipt(_ref(), created_at=CREATED_AT)
    repository.save_retained_results(_ref(), [_page("A")])

    repository.delete_receipt(_ref(), dataset_label="dataset-1")

    assert list(storage.objects) == [RESULTS_KEY]

    repository.delete_retained_results(_ref(), dataset_label="dataset-1")

    assert storage.objects == {}


def test_missing_records_are_ignored(repository: WebsiteCrawlJobRepository) -> None:
    repository.delete_receipt(_ref(), dataset_label="dataset-1")
    repository.delete_retained_results(_ref(), dataset_label="dataset-1")


def test_a_failed_delete_is_logged_with_its_dataset_and_propagates(
    repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage, caplog: pytest.LogCaptureFixture
) -> None:
    repository.save_receipt(_ref(), created_at=CREATED_AT)
    storage.fail_on["delete"] = OSError("storage down")

    with caplog.at_level(logging.ERROR), pytest.raises(OSError, match="storage down"):
        repository.delete_receipt(_ref(), dataset_label="dataset-1")

    assert caplog.messages == [
        f"Failed to delete dataset crawl artifact tenant=tenant-1 dataset=dataset-1 key={RECEIPT_KEY}"
    ]


@pytest.mark.parametrize("tenant_id", ["", "a/b", "a\\b", "a\x00b"])
def test_a_workspace_id_that_could_escape_its_prefix_is_rejected(
    repository: WebsiteCrawlJobRepository, tenant_id: str
) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Invalid tenant ID"):
        repository.save_receipt(_ref(tenant_id=tenant_id), created_at=CREATED_AT)


def test_a_record_of_a_source_without_a_job_is_rejected(repository: WebsiteCrawlJobRepository) -> None:
    with pytest.raises(WebsiteCrawlJobError, match="Invalid job ID"):
        repository.has_receipt(_ref(""))
    with pytest.raises(WebsiteCrawlJobError, match="Invalid job ID"):
        repository.has_start_marker(_ref(""))


def test_a_naive_receipt_time_is_rejected(repository: WebsiteCrawlJobRepository) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        repository.save_receipt(_ref(), created_at=datetime.datetime(2026, 1, 2, 3, 4, 5))


def _page(title: str) -> CrawledPage:
    return CrawledPage(title=title, description=None, source_url=f"https://e.com/{title}", markdown=f"# {title}")
