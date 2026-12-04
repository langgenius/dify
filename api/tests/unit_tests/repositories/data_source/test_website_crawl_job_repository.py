"""Crawl job records over object storage and Redis.

Key layouts and stored JSON are a persisted format, so the expected values below are pinned to what earlier
releases wrote.
"""

import datetime
import json

import pytest

from domain.website_crawl.job_ref import JobEvidence, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
from services.data_source.website_crawl.contracts import CrawledPage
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
        tenant_id=tenant_id,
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


class TestPersistedFormat:
    def test_receipt_is_written_where_and_how_earlier_releases_wrote_it(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        repository.save_receipt(_ref(), created_at=CREATED_AT)

        assert storage.objects == {RECEIPT_KEY: RECEIPT_JSON.encode()}

    def test_receipt_written_by_an_earlier_release_is_evidence(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RECEIPT_KEY] = RECEIPT_JSON.encode()

        assert repository.find_evidence(_ref()) is JobEvidence.RECEIPT

    def test_start_marker_key_and_lifetime(
        self, repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
    ) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)

        assert cache.values == {MARKER_KEY: str(CREATED_AT.timestamp()).encode()}
        assert cache.expirations == {MARKER_KEY: 24 * 60 * 60}

    def test_retained_results_key_and_content(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        page = CrawledPage(title="T", description=None, source_url="https://e.com", markdown="# T")

        repository.save_retained_results(_ref(), [page])

        assert storage.objects == {
            RESULTS_KEY: b'[{"title": "T", "description": null, "source_url": "https://e.com", "markdown": "# T"}]'
        }

    def test_cleanup_turn_key_and_lifetime(
        self, repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
    ) -> None:
        claimed = repository.claim_cleanup_turn(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)

        assert claimed is True
        assert cache.values == {CLEANUP_KEY: b"1"}
        assert cache.expirations == {CLEANUP_KEY: 60 * 60}


class TestFindEvidence:
    def test_nothing_recorded(self, repository: WebsiteCrawlJobRepository) -> None:
        assert repository.find_evidence(_ref()) is None

    def test_start_marker(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)

        assert repository.find_evidence(_ref()) is JobEvidence.UNRECEIPTED_RECORD

    def test_retained_results_of_a_provider_that_retains_them(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RESULTS_KEY] = b"[]"

        assert repository.find_evidence(_ref()) is JobEvidence.UNRECEIPTED_RECORD

    def test_a_results_file_is_no_evidence_for_a_provider_that_does_not_retain_results(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        ref = _ref(provider=WATERCRAWL)
        storage.objects[f"website_files/tenant-1/watercrawl/{ref.provider_instance_id}/{JOB_DIGEST}.json"] = b"[]"

        assert repository.find_evidence(ref) is None

    def test_receipt_outranks_weaker_evidence(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)
        repository.save_receipt(_ref(), created_at=CREATED_AT)

        assert repository.find_evidence(_ref()) is JobEvidence.RECEIPT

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
        self, repository: WebsiteCrawlJobRepository, other: WebsiteJobRef
    ) -> None:
        repository.save_receipt(_ref(), created_at=CREATED_AT)
        repository.mark_started(_ref(), started_at=CREATED_AT)

        assert repository.find_evidence(other) is None

    def test_an_unreadable_start_marker_is_treated_as_missing(
        self, repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
    ) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)
        cache.unavailable = True

        assert repository.find_evidence(_ref()) is None

    def test_a_corrupt_receipt_is_rejected(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RECEIPT_KEY] = b"{not json"

        with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
            repository.find_evidence(_ref())

    def test_a_receipt_with_unknown_fields_is_rejected(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        receipt = json.loads(RECEIPT_JSON) | {"owner": "someone"}
        storage.objects[RECEIPT_KEY] = json.dumps(receipt).encode()

        with pytest.raises(WebsiteCrawlJobError, match="Invalid crawl job receipt"):
            repository.find_evidence(_ref())

    def test_a_receipt_naming_another_job_is_rejected(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RECEIPT_KEY] = RECEIPT_JSON.replace("job_123", "job_456").encode()

        with pytest.raises(WebsiteCrawlJobError, match="Crawl job receipt does not match requested job"):
            repository.find_evidence(_ref())


class TestStartMarker:
    def test_started_at_reads_back_the_recorded_time(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)

        assert repository.started_at(_ref()) == CREATED_AT.timestamp()

    def test_started_at_is_none_without_a_marker(self, repository: WebsiteCrawlJobRepository) -> None:
        assert repository.started_at(_ref()) is None

    def test_a_marker_that_holds_no_time_is_treated_as_missing(
        self, repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
    ) -> None:
        repository.mark_started(_ref(), started_at=CREATED_AT)
        for key in cache.values:
            cache.values[key] = b"not-a-time"

        assert repository.started_at(_ref()) is None

    def test_cache_failures_never_raise(
        self, repository: WebsiteCrawlJobRepository, cache: InMemoryKeyValueCache
    ) -> None:
        cache.unavailable = True

        repository.mark_started(_ref(), started_at=CREATED_AT)

        assert repository.started_at(_ref()) is None
        assert (
            repository.claim_cleanup_turn(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)
            is False
        )

    def test_cleanup_turn_is_claimed_once(self, repository: WebsiteCrawlJobRepository) -> None:
        first = repository.claim_cleanup_turn(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)
        second = repository.claim_cleanup_turn(tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE)

        assert (first, second) == (True, False)


class TestRetainedResults:
    def test_round_trip(self, repository: WebsiteCrawlJobRepository) -> None:
        pages = [
            CrawledPage(title="A", description="d", source_url="https://e.com/a", markdown="# A"),
            CrawledPage(title=None, description=None, source_url="https://e.com/b", markdown=None),
        ]

        repository.save_retained_results(_ref(), pages)

        assert repository.load_retained_results(_ref()) == tuple(pages)

    def test_results_stored_sparsely_by_an_earlier_release_stay_readable(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RESULTS_KEY] = b'[{"title": null, "source_url": "https://e.com/b"}]'

        assert repository.load_retained_results(_ref()) == (
            CrawledPage(title=None, description=None, source_url="https://e.com/b", markdown=""),
        )

    def test_saving_replaces_earlier_results(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.save_retained_results(_ref(), [_page("old")])
        repository.save_retained_results(_ref(), [_page("new")])

        assert repository.load_retained_results(_ref()) == (_page("new"),)

    def test_saving_no_documents_stores_nothing(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        repository.save_retained_results(_ref(), [])

        assert storage.objects == {}
        assert repository.load_retained_results(_ref()) is None

    def test_an_empty_file_holds_no_documents(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RESULTS_KEY] = b""

        assert repository.load_retained_results(_ref()) == ()

    def test_a_storage_failure_while_saving_is_reported(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.fail_on["save"] = OSError("disk full")

        with pytest.raises(WebsiteCrawlStorageError, match="Error saving crawl data: disk full"):
            repository.save_retained_results(_ref(), [_page("A")])

    @pytest.mark.parametrize(
        ("stored", "message"),
        [
            (b'{"title": "A"}', "Invalid crawl cache data"),
            (b'["page"]', "Invalid Firecrawl crawl cache document"),
            (b"{not json", "Invalid crawl cache data"),
            (b"\xff\xfe", "Invalid crawl cache data"),
            (b'[{"title": 5, "source_url": "u"}]', "Invalid Firecrawl crawl cache field: title"),
            (b'[{"title": "A", "source_url": "u", "markdown": 5}]', "Invalid Firecrawl crawl cache field: markdown"),
        ],
    )
    def test_corrupt_results_are_rejected(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage, stored: bytes, message: str
    ) -> None:
        storage.objects[RESULTS_KEY] = stored

        with pytest.raises(WebsiteCrawlStorageError, match=message):
            repository.load_retained_results(_ref())


class TestListReceiptsCreatedBefore:
    CUTOFF = datetime.datetime(2026, 1, 3, tzinfo=datetime.UTC)

    def _list(self, repository: WebsiteCrawlJobRepository, *, limit: int = 100) -> tuple[WebsiteJobRef, ...]:
        return repository.list_receipts_created_before(
            tenant_id="tenant-1", provider=FIRECRAWL, provider_instance_id=INSTANCE, cutoff=self.CUTOFF, limit=limit
        )

    def test_returns_only_receipts_older_than_the_cutoff(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.save_receipt(_ref("old"), created_at=self.CUTOFF - datetime.timedelta(seconds=1))
        repository.save_receipt(_ref("at-cutoff"), created_at=self.CUTOFF)
        repository.save_receipt(_ref("new"), created_at=self.CUTOFF + datetime.timedelta(seconds=1))

        assert set(self._list(repository)) == {_ref("old"), _ref("at-cutoff")}

    def test_stays_within_one_workspace_and_provider_instance(self, repository: WebsiteCrawlJobRepository) -> None:
        old = self.CUTOFF - datetime.timedelta(days=1)
        repository.save_receipt(_ref("mine"), created_at=old)
        repository.save_receipt(_ref("other-tenant", tenant_id="tenant-2"), created_at=old)
        repository.save_receipt(
            _ref("other-instance", provider_instance_id=FIRECRAWL.instance_id("http://fc.internal:3002")),
            created_at=old,
        )
        repository.save_receipt(_ref("other-provider", provider=WATERCRAWL), created_at=old)

        assert self._list(repository) == (_ref("mine"),)

    def test_stops_at_the_limit(self, repository: WebsiteCrawlJobRepository) -> None:
        old = self.CUTOFF - datetime.timedelta(days=1)
        for index in range(5):
            repository.save_receipt(_ref(f"job_{index}"), created_at=old)

        assert len(self._list(repository, limit=2)) == 2

    def test_ignores_results_files_and_unreadable_receipts(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        old = self.CUTOFF - datetime.timedelta(days=1)
        repository.save_receipt(_ref("good"), created_at=old)
        repository.save_retained_results(_ref("good"), [_page("A")])
        storage.objects[f"{PREFIX}corrupt.receipt.json"] = b"{not json"

        assert self._list(repository) == (_ref("good"),)

    def test_ignores_a_receipt_stored_under_a_key_that_is_not_its_own(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[f"{PREFIX}{'0' * 64}.receipt.json"] = RECEIPT_JSON.encode()

        assert self._list(repository) == ()

    def test_ignores_a_receipt_that_names_another_workspace(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.objects[RECEIPT_KEY] = RECEIPT_JSON.replace("tenant-1", "tenant-2").encode()

        assert self._list(repository) == ()

    def test_a_missing_prefix_holds_no_receipts(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        storage.fail_on["scan"] = FileNotFoundError(PREFIX)

        assert self._list(repository) == ()


class TestDeleteJobRecords:
    def test_deletes_the_receipt_and_retained_results(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        repository.save_receipt(_ref(), created_at=CREATED_AT)
        repository.save_retained_results(_ref(), [_page("A")])
        repository.save_receipt(_ref("job_456"), created_at=CREATED_AT)

        repository.delete_job_records(_ref())

        assert list(storage.objects) == [f"{PREFIX}{_digest('job_456')}.receipt.json"]

    def test_missing_records_are_ignored(self, repository: WebsiteCrawlJobRepository) -> None:
        repository.delete_job_records(_ref())

    def test_other_storage_failures_propagate(
        self, repository: WebsiteCrawlJobRepository, storage: InMemoryObjectStorage
    ) -> None:
        repository.save_receipt(_ref(), created_at=CREATED_AT)
        storage.fail_on["delete"] = OSError("storage down")

        with pytest.raises(OSError, match="storage down"):
            repository.delete_job_records(_ref())


@pytest.mark.parametrize("tenant_id", ["", "a/b", "a\\b", "a\x00b"])
def test_a_workspace_id_that_could_escape_its_prefix_is_rejected(
    repository: WebsiteCrawlJobRepository, tenant_id: str
) -> None:
    with pytest.raises(ValueError, match="Invalid tenant ID"):
        repository.save_receipt(_ref(tenant_id=tenant_id), created_at=CREATED_AT)


def test_a_naive_receipt_time_is_rejected(repository: WebsiteCrawlJobRepository) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        repository.save_receipt(_ref(), created_at=datetime.datetime(2026, 1, 2, 3, 4, 5))


def _page(title: str) -> CrawledPage:
    return CrawledPage(title=title, description=None, source_url=f"https://e.com/{title}", markdown=f"# {title}")


def _digest(job_id: str) -> str:
    from hashlib import sha256

    return sha256(job_id.encode()).hexdigest()
