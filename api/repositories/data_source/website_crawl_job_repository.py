"""Object-storage and Redis records for website crawl jobs.

Every key is scoped by workspace, provider, and provider instance, and embeds a digest of the provider's
job identifier instead of the identifier itself. Key layouts and stored JSON are a persisted format:
records written by earlier releases must stay readable.
"""

import datetime
import json
import logging
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from itertools import islice
from typing import Protocol

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError, field_validator
from redis.exceptions import RedisError

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id
from services.data_source.website_crawl.contracts import CrawledPage, CrawlProgress, CrawlStatus
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlStorageError

logger = logging.getLogger(__name__)

_STORAGE_PREFIX = "website_files/"
_RECEIPT_SUFFIX = ".receipt.json"
# A workspace identifier containing one of these could escape the path segment it is written into.
_PATH_UNSAFE_CHARACTERS = "/\\\x00"
_START_MARKER_TTL_SECONDS = 24 * 60 * 60
_CLEANUP_TURN_SECONDS = 60 * 60
_JINA_PROGRESS = TypeAdapter(CrawlProgress)


class ObjectStorage(Protocol):
    def save(self, filename: str, data: bytes) -> object: ...

    def load_once(self, filename: str) -> bytes: ...

    def exists(self, filename: str) -> bool: ...

    def delete(self, filename: str) -> object: ...

    def scan(self, path: str) -> list[str]: ...


class KeyValueCache(Protocol):
    def get(self, name: str) -> object: ...

    def setex(self, name: str, time: int, value: str) -> object: ...

    def set(self, name: str, value: str, *, ex: int, nx: bool) -> object: ...

    def lock(self, name: str, *, timeout: float) -> "CrawlWorkerLock": ...


class CrawlWorkerLock(Protocol):
    def acquire(self, blocking: bool = ...) -> bool: ...

    def release(self) -> None: ...


class _StoredJobRef(BaseModel):
    tenant_id: str
    provider: str
    provider_instance_id: str
    job_id: str

    @field_validator("provider_instance_id")
    @classmethod
    def require_provider_instance_id(cls, value: str) -> str:
        if not is_provider_instance_id(value):
            raise ValueError("Invalid provider instance ID")
        return value


class _StoredReceipt(BaseModel):
    """Durable, non-secret evidence that a workspace created a scoped crawl job."""

    model_config = ConfigDict(extra="forbid")

    created_at: datetime.datetime
    job_ref: _StoredJobRef

    @field_validator("created_at")
    @classmethod
    def normalize_created_at(cls, value: datetime.datetime) -> datetime.datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Crawl receipt creation time must be timezone-aware")
        return value.astimezone(datetime.UTC)

    def names(self, ref: WebsiteJobRef) -> bool:
        stored = self.job_ref
        return (
            stored.tenant_id == ref.workspace_id
            and stored.provider == ref.provider.value
            and stored.provider_instance_id == ref.provider_instance_id
            and stored.job_id == ref.job_id
        )


class WebsiteCrawlJobRepository:
    """Implements the crawl job store over object storage (durable) and Redis (short-lived markers).

    Object storage backends share no error base class, so its failures are caught as ``Exception`` at
    each call and reported with the backend's own text.
    """

    def __init__(self, *, storage: ObjectStorage, cache: KeyValueCache) -> None:
        self._storage = storage
        self._cache = cache

    def has_receipt(self, ref: WebsiteJobRef) -> bool:
        return self.receipt_created_at(ref) is not None

    def receipt_created_at(self, ref: WebsiteJobRef) -> datetime.datetime | None:
        """Return the creation time of a receipt that names this exact job, if present."""
        key = _receipt_key(ref)
        try:
            if not self._storage.exists(key):
                return None
            stored = self._storage.load_once(key)
        except Exception as error:
            raise WebsiteCrawlStorageError(str(error)) from error
        try:
            receipt = _StoredReceipt.model_validate_json(stored)
        except ValidationError as error:
            raise WebsiteCrawlJobError("Invalid crawl job receipt") from error
        if not receipt.names(ref):
            raise WebsiteCrawlJobError("Crawl job receipt does not match requested job")
        return receipt.created_at

    def has_start_marker(self, ref: WebsiteJobRef) -> bool:
        marker_key = _start_marker_key(ref)
        try:
            return self._cache.get(marker_key) is not None
        except RedisError:
            logger.warning("Failed to read website crawl timer key=%s", marker_key, exc_info=True)
            return False

    def has_retained_results(self, ref: WebsiteJobRef) -> bool:
        key = _retained_results_key(ref)
        try:
            return self._storage.exists(key)
        except Exception as error:
            raise WebsiteCrawlStorageError(str(error)) from error

    def save_receipt(self, ref: WebsiteJobRef, *, created_at: datetime.datetime) -> None:
        receipt = _StoredReceipt(
            created_at=created_at,
            job_ref=_StoredJobRef(
                tenant_id=ref.workspace_id,
                provider=ref.provider.value,
                provider_instance_id=ref.provider_instance_id,
                job_id=ref.job_id,
            ),
        )
        key = _receipt_key(ref)
        try:
            self._storage.save(key, receipt.model_dump_json().encode("utf-8"))
        except Exception as error:
            raise WebsiteCrawlStorageError(str(error)) from error

    def mark_started(self, ref: WebsiteJobRef, *, started_at: datetime.datetime) -> None:
        marker_key = _start_marker_key(ref)
        try:
            self._cache.setex(marker_key, _START_MARKER_TTL_SECONDS, str(started_at.timestamp()))
        except RedisError:
            logger.warning("Failed to save website crawl timer key=%s", marker_key, exc_info=True)

    def started_at(self, ref: WebsiteJobRef) -> float | None:
        marker_key = _start_marker_key(ref)
        try:
            value = self._cache.get(marker_key)
        except RedisError:
            logger.warning("Failed to read website crawl timer key=%s", marker_key, exc_info=True)
            return None
        if not value:
            return None
        try:
            return float(value if isinstance(value, str | bytes) else str(value))
        except ValueError as error:
            raise WebsiteCrawlStorageError(str(error)) from error

    def save_retained_results(self, ref: WebsiteJobRef, pages: Sequence[CrawledPage]) -> None:
        if not pages:
            return
        key = _retained_results_key(ref)
        try:
            if self._storage.exists(key):
                self._storage.delete(key)
            self._storage.save(key, json.dumps([_stored_page(page) for page in pages]).encode("utf-8"))
        except Exception as error:
            raise WebsiteCrawlStorageError(f"Error saving crawl data: {error}") from error

    def load_retained_results(self, ref: WebsiteJobRef) -> tuple[CrawledPage, ...] | None:
        key = _retained_results_key(ref)
        if not self._storage.exists(key):
            return None
        stored = self._storage.load_once(key)
        if not stored:
            return ()
        try:
            decoded = json.loads(stored.decode("utf-8"))
        except ValueError as error:
            raise WebsiteCrawlStorageError(str(error)) from error
        if not isinstance(decoded, list):
            raise WebsiteCrawlStorageError("Invalid crawl cache data")
        return tuple(_retained_page(item) for item in decoded)

    def load_jina_progress(self, ref: WebsiteJobRef) -> CrawlProgress | None:
        """Read a terminal Jina snapshot from its existing scoped crawl-result key."""
        key = _retained_results_key(ref)
        try:
            if not self._storage.exists(key):
                return None
            stored = self._storage.load_once(key)
        except FileNotFoundError:
            return None
        except Exception as error:
            raise WebsiteCrawlStorageError(str(error)) from error
        try:
            progress = _JINA_PROGRESS.validate_json(stored)
        except ValidationError:
            # A local storage file can be visible before its write finishes.
            return None
        _validate_jina_progress(ref, progress)
        return progress

    def save_jina_progress(self, ref: WebsiteJobRef, progress: CrawlProgress) -> None:
        """Persist one terminal snapshot without changing the legacy Firecrawl page format."""
        _validate_jina_progress(ref, progress)
        key = _retained_results_key(ref)
        try:
            self._storage.save(key, _JINA_PROGRESS.dump_json(progress))
        except Exception as error:
            raise WebsiteCrawlStorageError(str(error)) from error

    @contextmanager
    def hold_jina_worker_lock(self, ref: WebsiteJobRef, *, timeout: float) -> Generator[bool]:
        """Hold the scoped worker lock if available so duplicate deliveries cannot both read pages."""
        lock_key = f"{_retained_results_key(ref)}:worker"
        lock = self._cache.lock(lock_key, timeout=timeout)
        acquired = lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    lock.release()
                except RedisError:
                    logger.warning(
                        "Failed to release Jina worker lock tenant=%s job=%s key=%s",
                        ref.workspace_id,
                        ref.job_id,
                        lock_key,
                        exc_info=True,
                    )

    def claim_cleanup_turn(
        self, *, workspace_id: str, provider: WebsiteCrawlProvider, provider_instance_id: str
    ) -> bool:
        _validate_owner_scope(workspace_id=workspace_id, provider_instance_id=provider_instance_id)
        key = f"website_crawl_receipt_cleanup:{workspace_id}:{provider.value}:{provider_instance_id}"
        try:
            return bool(self._cache.set(key, "1", ex=_CLEANUP_TURN_SECONDS, nx=True))
        except RedisError:
            logger.warning("Failed to claim website crawl receipt cleanup key=%s", key, exc_info=True)
            return False

    def list_receipts_created_before(
        self,
        *,
        workspace_id: str,
        provider: WebsiteCrawlProvider,
        provider_instance_id: str,
        cutoff: datetime.datetime,
        limit: int,
    ) -> tuple[WebsiteJobRef, ...]:
        prefix = _instance_prefix(
            workspace_id=workspace_id, provider=provider, provider_instance_id=provider_instance_id
        )
        try:
            keys = self._storage.scan(prefix)
        except FileNotFoundError:
            return ()
        owner = WebsiteJobRef(
            workspace_id=workspace_id, provider=provider, provider_instance_id=provider_instance_id, job_id=""
        )
        expired = (
            ref
            for key in keys
            if key.startswith(prefix) and key.endswith(_RECEIPT_SUFFIX)
            if (ref := self._expired_receipt_ref(key, owner=owner, cutoff=cutoff)) is not None
        )
        # Lazy, so receipts past the limit are never loaded.
        return tuple(islice(expired, limit))

    def _expired_receipt_ref(
        self, key: str, *, owner: WebsiteJobRef, cutoff: datetime.datetime
    ) -> WebsiteJobRef | None:
        """Return the job a stored receipt records when it belongs to ``owner`` and is older than ``cutoff``."""
        try:
            receipt = _StoredReceipt.model_validate_json(self._storage.load_once(key))
        except FileNotFoundError:
            return None
        except (ValueError, TypeError):
            logger.warning("Ignoring invalid website crawl receipt key=%s", key, exc_info=True)
            return None
        ref = replace(owner, job_id=receipt.job_ref.job_id)
        if not ref.job_id or not receipt.names(ref) or _receipt_key(ref) != key:
            logger.warning("Ignoring website crawl receipt whose identity does not match key=%s", key)
            return None
        return ref if receipt.created_at <= cutoff else None

    def delete_receipt(self, ref: WebsiteJobRef, *, dataset_label: str) -> None:
        self._delete(_receipt_key(ref), workspace_id=ref.workspace_id, dataset_label=dataset_label)

    def delete_retained_results(self, ref: WebsiteJobRef, *, dataset_label: str) -> None:
        self._delete(_retained_results_key(ref), workspace_id=ref.workspace_id, dataset_label=dataset_label)

    def _delete(self, key: str, *, workspace_id: str, dataset_label: str) -> None:
        try:
            self._storage.delete(key)
        except FileNotFoundError:
            pass
        except Exception:
            logger.exception(
                "Failed to delete dataset crawl artifact tenant=%s dataset=%s key=%s", workspace_id, dataset_label, key
            )
            raise


def _stored_page(page: CrawledPage) -> dict[str, str | None]:
    """The stored form of one page. Field names and order are a persisted format."""
    return {
        "title": page.title,
        "description": page.description,
        "source_url": page.source_url,
        "markdown": page.markdown,
    }


def _validate_jina_progress(ref: WebsiteJobRef, progress: CrawlProgress) -> None:
    """Only a terminal snapshot naming the requested local job may be reused."""
    if (
        ref.provider is not WebsiteCrawlProvider.JINA_READER
        or progress.job_id != ref.job_id
        or progress.status not in {CrawlStatus.COMPLETED, CrawlStatus.FAILED}
    ):
        raise WebsiteCrawlJobError("Invalid Jina Reader crawl result")


def _retained_page(value: object) -> CrawledPage:
    """Validate one stored page without trusting decoded JSON types.

    Earlier releases stored some pages without ``markdown``; such a page reads as empty, not as missing.
    """
    if not isinstance(value, dict):
        raise WebsiteCrawlStorageError("Invalid Firecrawl crawl cache document")
    return CrawledPage(
        title=_optional_string(value, "title"),
        description=_optional_string(value, "description"),
        source_url=_optional_string(value, "source_url"),
        markdown=_optional_string(value, "markdown") if "markdown" in value else "",
    )


def _optional_string(document: dict[object, object], field: str) -> str | None:
    field_value = document.get(field)
    if field_value is not None and not isinstance(field_value, str):
        raise WebsiteCrawlStorageError(f"Invalid Firecrawl crawl cache field: {field}")
    return field_value


def _job_prefix(ref: WebsiteJobRef) -> str:
    if not ref.job_id:
        raise WebsiteCrawlJobError("Invalid job ID")
    prefix = _instance_prefix(
        workspace_id=ref.workspace_id, provider=ref.provider, provider_instance_id=ref.provider_instance_id
    )
    return f"{prefix}{sha256(ref.job_id.encode('utf-8')).hexdigest()}"


def _retained_results_key(ref: WebsiteJobRef) -> str:
    return f"{_job_prefix(ref)}.json"


def _receipt_key(ref: WebsiteJobRef) -> str:
    return f"{_job_prefix(ref)}{_RECEIPT_SUFFIX}"


def _start_marker_key(ref: WebsiteJobRef) -> str:
    if not ref.job_id:
        raise WebsiteCrawlJobError("Invalid job ID")
    _validate_owner_scope(workspace_id=ref.workspace_id, provider_instance_id=ref.provider_instance_id)
    job_digest = sha256(ref.job_id.encode("utf-8")).hexdigest()
    return f"website_crawl:{ref.workspace_id}:{ref.provider.value}:{ref.provider_instance_id}:{job_digest}"


def _instance_prefix(*, workspace_id: str, provider: WebsiteCrawlProvider, provider_instance_id: str) -> str:
    _validate_owner_scope(workspace_id=workspace_id, provider_instance_id=provider_instance_id)
    return f"{_STORAGE_PREFIX}{workspace_id}/{provider.value}/{provider_instance_id}/"


def _validate_owner_scope(*, workspace_id: str, provider_instance_id: str) -> None:
    if not workspace_id or any(char in workspace_id for char in _PATH_UNSAFE_CHARACTERS):
        raise WebsiteCrawlJobError("Invalid tenant ID")
    if not is_provider_instance_id(provider_instance_id):
        raise WebsiteCrawlJobError("Invalid provider instance ID")
