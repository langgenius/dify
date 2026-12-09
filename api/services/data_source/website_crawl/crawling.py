"""Console use cases: start a website crawl and follow its progress."""

import datetime
from collections.abc import Callable, Mapping
from uuid import uuid4

from domain.website_crawl.job_ref import WebsiteJobRef, parse_job_id
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.claiming import WebsiteJobClaimService
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlProgress,
    CrawlStarted,
    CrawlStatus,
    JinaReader,
    PageCrawled,
    StartCrawlCommand,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlInputError,
    WebsiteCrawlProviderAnswerError,
    domain_rules,
)
from services.data_source.website_crawl.jina_crawl import JINA_CRAWL_TIMEOUT, jina_crawl_progress, jina_page_limit
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService


class WebsiteCrawlService:
    def __init__(
        self,
        *,
        access: WebsiteProviderAccess,
        claims: WebsiteJobClaimService,
        gateways: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway],
        jina: JinaReader,
        enqueue_jina: Callable[[WebsiteJobRef, str, int, float], None],
        job_store: WebsiteCrawlJobStore,
        retention: WebsiteCrawlRetentionService,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._access = access
        self._claims = claims
        self._gateways = gateways
        self._jina = jina
        self._enqueue_jina = enqueue_jina
        self._job_store = job_store
        self._retention = retention
        self._clock = clock

    def start_crawl(self, context: RequestContext, command: StartCrawlCommand) -> CrawlStarted | PageCrawled:
        """Start a crawl with the active workspace's provider credential.

        Returns the job handle, after recording that the workspace started the job, or the page itself
        for a Jina single-page read. A local Jina job is recorded before its background reads are
        dispatched; a rejected input or remote start records nothing. Raises ``WebsiteCrawlError`` subtypes.
        """
        if not command.url:
            raise WebsiteCrawlInputError("URL is required")
        if not command.options:
            raise WebsiteCrawlInputError("Options are required")
        provider = command.provider
        workspace_id = context.active_workspace_id
        credential = self._access.credential_for(workspace_id, provider)
        options = _crawl_options(command.options)
        if provider is WebsiteCrawlProvider.JINA_READER:
            if not options.crawl_sub_pages:
                return self._jina.read_single_page(credential, command.url)
            limit = jina_page_limit(options.limit)
            url = self._jina.normalize_site_url(command.url)
            ref = WebsiteJobRef(
                workspace_id=workspace_id,
                provider=provider,
                provider_instance_id=credential.instance_id,
                job_id=f"jina-{uuid4().hex}",
            )
            self._record_start(ref)
            self._enqueue_jina(ref, url, limit, JINA_CRAWL_TIMEOUT.total_seconds())
            return CrawlStarted(status=CrawlStatus.ACTIVE, job_id=ref.job_id)

        started = self._gateways[provider].start_crawl(credential, command.url, options)

        if started.page is not None:
            return PageCrawled(status=started.status, data=started.page)

        with domain_rules():
            job_id = parse_job_id(started.job_id)
            ref = WebsiteJobRef(
                workspace_id=workspace_id,
                provider=provider,
                provider_instance_id=credential.instance_id,
                job_id=job_id,
            )
        self._record_start(ref)
        return CrawlStarted(status=started.status, job_id=job_id)

    def _record_start(self, ref: WebsiteJobRef) -> None:
        """Record durable ownership and a timer for one started job before returning or dispatching it."""
        now = self._clock()
        # The receipt is the durable ownership record; the start marker is best-effort.
        self._job_store.save_receipt(ref, created_at=now)
        self._job_store.mark_started(ref, started_at=now)
        self._retention.cleanup_after_crawl_start(ref, now=now)

    def get_crawl_status(
        self, context: RequestContext, *, provider: WebsiteCrawlProvider, job_id: str
    ) -> CrawlProgress:
        """Report a job's progress once the active workspace's claim on it holds.

        Local Jina jobs report their retained snapshot or receipt-based state. When a remote provider
        whose results are retained reports completion, its pages are stored for later import.
        Raises ``WebsiteCrawlError`` subtypes.
        """
        claimed = self._claims.claim_job(workspace_id=context.active_workspace_id, provider=provider, job_id=job_id)
        ref = claimed.ref
        if provider is WebsiteCrawlProvider.JINA_READER:
            return jina_crawl_progress(self._job_store, ref, now=self._clock())
        progress = self._gateways[provider].get_progress(claimed.credential, ref.job_id)

        time_consuming: str | float | None = progress.elapsed_seconds
        if provider.traits.retains_completed_results and progress.status == CrawlStatus.COMPLETED:
            self._job_store.save_retained_results(ref, progress.pages)
            started_at = self._job_store.started_at(ref)
            if started_at:
                time_consuming = f"{abs(self._clock().timestamp() - started_at):.2f}"
        if not all(_has_text_fields(page) for page in progress.pages):
            raise WebsiteCrawlProviderAnswerError("Invalid crawled page")
        return CrawlProgress(
            status=progress.status,
            job_id=ref.job_id,
            total=progress.total,
            current=progress.current,
            data=progress.pages,
            time_consuming=time_consuming,
        )


def _has_text_fields(page: CrawledPage) -> bool:
    """Whether every field of a reported page is text or absent, which the status response requires."""
    return all(
        value is None or isinstance(value, str)
        for value in (page.title, page.description, page.source_url, page.markdown)
    )


def _crawl_options(options: Mapping[str, object]) -> CrawlOptions:
    return CrawlOptions(
        limit=options.get("limit", 1),
        crawl_sub_pages=options.get("crawl_sub_pages", False),
        only_main_content=options.get("only_main_content", False),
        includes=options.get("includes"),
        excludes=options.get("excludes"),
        prompt=options.get("prompt"),
        max_depth=options.get("max_depth"),
        use_sitemap=options.get("use_sitemap", True),
    )
