"""Local Jina job execution and polling, independent of the queue and storage implementations."""

import datetime
import logging
import re
from collections.abc import Callable

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.contracts import CrawlProgress, CrawlStatus, JinaReader, WebsiteCrawlJobStore
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlJobError

logger = logging.getLogger(__name__)
JINA_CRAWL_TIMEOUT = datetime.timedelta(minutes=10)
_FINISH_BUFFER = datetime.timedelta(seconds=30)


def jina_page_limit(value: object) -> int:
    """Return a validated positive page limit, rejecting non-integer or out-of-range requests."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
        raise WebsiteCrawlInputError("Jina Reader page limit must be an integer between 1 and 100")
    return value


def require_local_jina_job(ref: WebsiteJobRef) -> None:
    """Reject retired remote IDs when a local result is required."""
    if ref.provider is not WebsiteCrawlProvider.JINA_READER or re.fullmatch(r"jina-[0-9a-f]{32}", ref.job_id) is None:
        raise WebsiteCrawlJobError("Jina Reader crawl job is no longer available; crawl the website again")


def jina_crawl_progress(jobs: WebsiteCrawlJobStore, ref: WebsiteJobRef, *, now: datetime.datetime) -> CrawlProgress:
    """Report a claimed job's terminal snapshot or its receipt-based active/expired state without provider I/O."""
    require_local_jina_job(ref)
    result = jobs.load_jina_progress(ref)
    if result is not None:
        return result
    created_at = jobs.receipt_created_at(ref)
    active = created_at is not None and now < created_at + JINA_CRAWL_TIMEOUT
    return CrawlProgress(
        status=CrawlStatus.ACTIVE if active else CrawlStatus.FAILED, job_id=ref.job_id, total=0, current=0, data=()
    )


class JinaCrawlWorker:
    def __init__(
        self,
        *,
        access: WebsiteProviderAccess,
        reader: JinaReader,
        jobs: WebsiteCrawlJobStore,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._access = access
        self._reader = reader
        self._jobs = jobs
        self._clock = clock

    def run(self, workspace_id: str, job_id: str, url: str, limit: int) -> None:
        """Run a recorded job and publish one terminal snapshot for preview and import.

        A valid scoped receipt must exist before any fetch. The worker holds a non-blocking job lock,
        reuses an existing snapshot on redelivery and obtains the workspace's current credential.
        Jobs that expire without a snapshot are reported failed by status polling.
        """
        provider = WebsiteCrawlProvider.JINA_READER
        ref = WebsiteJobRef(
            workspace_id=workspace_id, provider=provider, provider_instance_id=provider.instance_id(), job_id=job_id
        )
        require_local_jina_job(ref)
        created_at = self._jobs.receipt_created_at(ref)
        if created_at is None:
            raise WebsiteCrawlJobError("Jina Reader crawl job not found")
        deadline = created_at + JINA_CRAWL_TIMEOUT
        crawl_deadline = deadline - _FINISH_BUFFER
        if self._clock() >= crawl_deadline:
            return

        with self._jobs.hold_jina_worker_lock(ref, timeout=JINA_CRAWL_TIMEOUT.total_seconds()) as acquired:
            if not acquired or self._jobs.load_jina_progress(ref) is not None or self._clock() >= crawl_deadline:
                return
            try:
                credential = self._access.usable_credential(ref)
                # Leave time for the final Reader request and the terminal storage write.
                attempted, pages = self._reader.crawl_site(credential, url, jina_page_limit(limit), crawl_deadline)
            except Exception:
                # This is the terminal background-job boundary, not a console error exposing exception text.
                logger.exception("Jina Reader crawl failed tenant=%s job=%s", workspace_id, job_id)
                attempted, pages = 0, ()

            finished_at = self._clock()
            if finished_at < deadline:
                result = CrawlProgress(
                    status=CrawlStatus.COMPLETED if pages else CrawlStatus.FAILED,
                    job_id=job_id,
                    total=attempted,
                    current=attempted,
                    data=pages,
                    time_consuming=(finished_at - created_at).total_seconds(),
                )
                self._jobs.save_jina_progress(ref, result)
