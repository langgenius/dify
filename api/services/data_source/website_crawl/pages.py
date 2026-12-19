"""Use case: read one page of a knowledge source for indexing or an indexing estimate."""

from collections.abc import Mapping

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlStatus,
    JinaReader,
    ProviderCredential,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
    WebsiteJobPageReader,
    WebsiteSourceMode,
)
from services.data_source.website_crawl.errors import WebsiteCrawlJobError
from services.data_source.website_crawl.jina_crawl import require_local_jina_job

JOB_NOT_COMPLETED = "Crawl job is not completed"


class WebsitePageService:
    def __init__(
        self,
        *,
        access: WebsiteProviderAccess,
        gateways: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway],
        jina: JinaReader,
        job_page_readers: Mapping[WebsiteCrawlProvider, WebsiteJobPageReader],
        jobs: WebsiteCrawlJobStore,
    ) -> None:
        self._access = access
        self._gateways = gateways
        self._jina = jina
        self._job_page_readers = job_page_readers
        self._jobs = jobs

    def read_source_page(
        self, job_ref: WebsiteJobRef, url: str, *, mode: WebsiteSourceMode, only_main_content: bool
    ) -> CrawledPage | None:
        """Read one page of a knowledge source through the provider instance the source was recorded on.

        Crawl mode returns the job's copy of the page, or None when the job does not contain it. Scrape
        mode, and a source that has no job, read the page afresh; ``only_main_content`` applies to that
        fresh read. Raises ``WebsiteCrawlError`` subtypes.
        """
        credential = self._access.usable_credential(job_ref)
        provider = job_ref.provider
        if provider is WebsiteCrawlProvider.JINA_READER:
            if mode is WebsiteSourceMode.SCRAPE or not job_ref.job_id:
                return self._jina.scrape(credential, url, only_main_content=only_main_content)
            require_local_jina_job(job_ref)
            result = self._jobs.load_jina_progress(job_ref)
            if result is None or result.status != CrawlStatus.COMPLETED:
                raise WebsiteCrawlJobError(JOB_NOT_COMPLETED)
            return next((page for page in result.data if page.source_url == url), None)
        if mode is WebsiteSourceMode.SCRAPE or not job_ref.job_id:
            return self._gateways[provider].scrape(credential, url, only_main_content=only_main_content)
        if provider.traits.retains_completed_results:
            pages = self._retained_pages(job_ref, credential)
            return next((page for page in pages if page.source_url == url), None)
        return self._job_page_readers[provider].read_job_page(credential, job_ref.job_id, url)

    def _retained_pages(self, job_ref: WebsiteJobRef, credential: ProviderCredential) -> tuple[CrawledPage, ...]:
        """Return the job's retained pages, fetching and retaining them when the job completed unobserved."""
        pages = self._jobs.load_retained_results(job_ref)
        if pages is not None:
            return pages
        progress = self._gateways[job_ref.provider].get_progress(credential, job_ref.job_id)
        if progress.status != CrawlStatus.COMPLETED:
            raise WebsiteCrawlJobError(JOB_NOT_COMPLETED)
        self._jobs.save_retained_results(job_ref, progress.pages)
        return progress.pages
