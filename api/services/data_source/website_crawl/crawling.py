"""Console use cases: start a website crawl and follow its progress."""

import datetime
from collections.abc import Callable, Mapping

from domain.website_crawl.job_ref import WebsiteJobRef, parse_job_id
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.data_source.website_crawl.contracts import (
    CrawlOptions,
    CrawlProgress,
    CrawlStarted,
    PageCrawled,
    StartCrawlCommand,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
    WebsiteJobSelection,
)
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlProviderError
from services.data_source.website_crawl.jobs import WebsiteJobService, domain_rules
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService

_PAGE_TEXT_FIELDS = ("title", "description", "url", "content")


class WebsiteCrawlService:
    def __init__(
        self,
        *,
        jobs: WebsiteJobService,
        gateways: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway],
        job_store: WebsiteCrawlJobStore,
        retention: WebsiteCrawlRetentionService,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._jobs = jobs
        self._gateways = gateways
        self._job_store = job_store
        self._retention = retention
        self._clock = clock

    def start_crawl(self, context: RequestContext, command: StartCrawlCommand) -> CrawlStarted | PageCrawled:
        """Start a crawl with the active workspace's provider credential.

        Returns the job handle, after recording that the workspace started the job, or the page itself
        when the provider read a single page without creating a job. Nothing is recorded when the
        provider rejects the request.
        """
        if not command.url:
            raise WebsiteCrawlInputError("URL is required")
        options = CrawlOptions.from_mapping(command.options)
        tenant_id = context.active_workspace_id
        provider = command.provider
        credential = self._jobs.credential_for(tenant_id, provider)
        started = self._gateways[provider].start_crawl(credential, command.url, options)

        if started.job_id is None and provider.reads_single_page_without_job and not options.crawl_sub_pages:
            return PageCrawled(status=started.status, data=_single_page(started.page))

        with domain_rules():
            job_id = parse_job_id(started.job_id)
            ref = WebsiteJobRef(
                tenant_id=tenant_id,
                provider=provider,
                provider_instance_id=credential.instance_id,
                job_id=job_id,
            )
        now = self._clock()
        # The receipt is the durable ownership record; the start marker only feeds the elapsed time.
        self._job_store.save_receipt(ref, created_at=now)
        self._job_store.mark_started(ref, started_at=now)
        self._retention.cleanup_after_crawl_start(ref, now=now)
        return CrawlStarted(status=started.status, job_id=job_id)

    def get_crawl_status(
        self, context: RequestContext, *, provider: WebsiteCrawlProvider, job_id: str
    ) -> CrawlProgress:
        """Report a job's progress once the active workspace's claim on it holds.

        When a provider whose results are retained reports completion, its pages are stored so a later
        import does not depend on the provider returning them again.
        """
        ref = self._jobs.resolve_job_ref(
            tenant_id=context.active_workspace_id,
            selection=WebsiteJobSelection(provider=provider.value, job_id=job_id),
        )
        credential = self._jobs.usable_credential(ref)
        progress = self._gateways[provider].get_progress(credential, job_id)

        time_consuming: str | float | None = progress.elapsed_seconds
        if provider.retains_completed_results and progress.status == "completed":
            self._job_store.save_retained_results(ref, progress.retained_documents)
            started_at = self._job_store.started_at(ref)
            if started_at:
                time_consuming = f"{abs(self._clock().timestamp() - started_at):.2f}"
        return CrawlProgress(
            status=progress.status,
            job_id=ref.job_id,
            total=progress.total,
            current=progress.current,
            data=progress.pages,
            time_consuming=time_consuming,
        )


def _single_page(page: object) -> Mapping[str, object]:
    """Accept a provider's single page, keeping the extra fields the provider sent."""
    if not isinstance(page, Mapping):
        raise WebsiteCrawlProviderError("Invalid crawled page")
    for field in _PAGE_TEXT_FIELDS:
        value = page.get(field)
        if value is not None and not isinstance(value, str):
            raise WebsiteCrawlProviderError("Invalid crawled page")
    return dict(page)
