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
    CrawlStatus,
    PageCrawled,
    StartCrawlCommand,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
    WebsiteJobSelection,
)
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, domain_rules
from services.data_source.website_crawl.jobs import WebsiteJobService
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService


def parse_crawl_options(options: Mapping[str, object]) -> CrawlOptions:
    """Read the loosely typed option mapping a caller sends.

    ``includes`` and ``excludes`` are comma-separated path patterns.
    Raises ``WebsiteCrawlInputError`` when no option is given, or when a path filter is not text: starting
    the crawl without a filter the caller sent would crawl pages the caller excluded.
    """
    if not options:
        raise WebsiteCrawlInputError("Options are required")
    return CrawlOptions(
        limit=options.get("limit", 1),
        crawl_sub_pages=options.get("crawl_sub_pages", False),
        only_main_content=options.get("only_main_content", False),
        include_paths=_path_patterns(options, "includes"),
        exclude_paths=_path_patterns(options, "excludes"),
        prompt=options.get("prompt"),
        max_depth=options.get("max_depth"),
        use_sitemap=options.get("use_sitemap", True),
    )


def _path_patterns(options: Mapping[str, object], name: str) -> tuple[str, ...]:
    value = options.get(name)
    if value is None:
        return ()
    if not isinstance(value, str):
        raise WebsiteCrawlInputError(f"{name} must be a comma-separated string")
    return tuple(value.split(",")) if value else ()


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
        provider = command.provider
        options = command.options
        workspace_id = context.active_workspace_id
        credential = self._jobs.credential_for(workspace_id, provider)
        started = self._gateways[provider].start_crawl(credential, command.url, options)

        if started.page is not None:
            return PageCrawled(status=started.status, data=started.page)

        with domain_rules():
            job_id = parse_job_id(started.job_id)
            ref = WebsiteJobRef(
                tenant_id=workspace_id,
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
            workspace_id=context.active_workspace_id,
            selection=WebsiteJobSelection(provider=provider, job_id=job_id),
        )
        credential = self._jobs.usable_credential(ref)
        progress = self._gateways[ref.provider].get_progress(credential, job_id)

        time_consuming: str | float | None = progress.elapsed_seconds
        if ref.provider.traits.retains_completed_results and progress.status == CrawlStatus.COMPLETED:
            self._job_store.save_retained_results(ref, progress.pages)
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
