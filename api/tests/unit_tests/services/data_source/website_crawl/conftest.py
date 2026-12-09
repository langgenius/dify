"""The website crawl use cases wired as in production, over in-memory storage and scripted providers."""

import datetime
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.claiming import WebsiteJobClaimService
from services.data_source.website_crawl.crawling import WebsiteCrawlService
from services.data_source.website_crawl.gateways.jina_reader import JinaReaderGateway
from services.data_source.website_crawl.jina_crawl import JinaCrawlWorker
from services.data_source.website_crawl.pages import WebsitePageService
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService
from services.data_source.website_crawl.stored_sources import WebsiteStoredSourceService
from tests.helpers.unit.services.website_crawl_fakes import (
    InMemoryKeyValueCache,
    InMemoryObjectStorage,
    InMemorySourceReferences,
    MockTransportHttp,
    ScriptedGateway,
    StoredCredentials,
)

NOW = datetime.datetime(2026, 3, 1, 12, 0, 0, tzinfo=datetime.UTC)
TENANT = "tenant-1"


@dataclass
class Clock:
    now: datetime.datetime = NOW

    def __call__(self) -> datetime.datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += datetime.timedelta(**delta)


def _unexpected_jina_request(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Unexpected Jina request: {request.method} {request.url}")


@dataclass
class CrawlWorld:
    storage: InMemoryObjectStorage = field(default_factory=InMemoryObjectStorage)
    cache: InMemoryKeyValueCache = field(default_factory=InMemoryKeyValueCache)
    credentials: StoredCredentials = field(default_factory=StoredCredentials)
    references: InMemorySourceReferences = field(default_factory=InMemorySourceReferences)
    clock: Clock = field(default_factory=Clock)
    jina_handler: Callable[[httpx.Request], httpx.Response] = _unexpected_jina_request
    jina_requests: list[httpx.Request] = field(default_factory=list)
    jina_tasks: list[tuple[WebsiteJobRef, str, int, float]] = field(default_factory=list)
    gateways: dict[WebsiteCrawlProvider, ScriptedGateway] = field(
        default_factory=lambda: {
            WebsiteCrawlProvider.FIRECRAWL: ScriptedGateway(),
            WebsiteCrawlProvider.WATERCRAWL: ScriptedGateway(),
        }
    )

    def __post_init__(self) -> None:
        firecrawl = self.gateways[WebsiteCrawlProvider.FIRECRAWL]
        watercrawl = self.gateways[WebsiteCrawlProvider.WATERCRAWL]
        self.jina_http = MockTransportHttp(self._read_jina)
        self.jina = JinaReaderGateway(
            reader_client=httpx.Client(transport=httpx.MockTransport(self._read_jina)),
            http=self.jina_http,
            clock=self.clock,
        )
        self.job_store = WebsiteCrawlJobRepository(storage=self.storage, cache=self.cache)
        self.access = WebsiteProviderAccess(credentials=self.credentials)
        # Each provider is registered only for what it offers, as in production.
        self.claims = WebsiteJobClaimService(
            access=self.access,
            verifiers={WebsiteCrawlProvider.FIRECRAWL: firecrawl, WebsiteCrawlProvider.WATERCRAWL: watercrawl},
            jobs=self.job_store,
            clock=self.clock,
        )
        self.stored_sources = WebsiteStoredSourceService(access=self.access)
        self.pages = WebsitePageService(
            access=self.access,
            gateways=self.gateways,
            jina=self.jina,
            job_page_readers={
                WebsiteCrawlProvider.WATERCRAWL: watercrawl,
            },
            jobs=self.job_store,
        )
        self.retention = WebsiteCrawlRetentionService(jobs=self.job_store, references=self.references)
        self.crawling = WebsiteCrawlService(
            access=self.access,
            claims=self.claims,
            gateways=self.gateways,
            jina=self.jina,
            enqueue_jina=self._enqueue_jina,
            job_store=self.job_store,
            retention=self.retention,
            clock=self.clock,
        )
        self.jina_worker = JinaCrawlWorker(access=self.access, reader=self.jina, jobs=self.job_store, clock=self.clock)

    def _read_jina(self, request: httpx.Request) -> httpx.Response:
        self.jina_requests.append(request)
        return self.jina_handler(request)

    def _enqueue_jina(self, ref: WebsiteJobRef, url: str, limit: int, expires: float) -> None:
        # The broker boundary may deliver immediately, so ownership must already be durable.
        assert self.job_store.has_receipt(ref)
        self.jina_tasks.append((ref, url, limit, expires))

    def configure(
        self,
        provider: WebsiteCrawlProvider,
        *,
        tenant_id: str = TENANT,
        api_key: str | None = "secret-key",
        base_url: str | None = None,
    ) -> None:
        """Store a workspace credential for a provider, in the shape the datasource plugin keeps it."""
        credential: dict[str, object] = {}
        if api_key is not None:
            credential["firecrawl_api_key" if provider is WebsiteCrawlProvider.FIRECRAWL else "api_key"] = api_key
        if base_url is not None:
            credential["base_url"] = base_url
        self.credentials.by_workspace[(tenant_id, provider.value)] = credential

    def ref(
        self,
        provider: WebsiteCrawlProvider,
        job_id: str,
        *,
        tenant_id: str = TENANT,
        base_url: str | None = None,
    ) -> WebsiteJobRef:
        return WebsiteJobRef(
            workspace_id=tenant_id,
            provider=provider,
            provider_instance_id=provider.instance_id(base_url),
            job_id=job_id,
        )


@pytest.fixture
def world() -> CrawlWorld:
    world = CrawlWorld()
    for provider in WebsiteCrawlProvider:
        world.configure(provider)
    return world


@pytest.fixture
def context() -> RequestContext:
    return RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id=TENANT)
