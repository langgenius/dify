"""The website crawl use cases wired as in production, over in-memory storage and scripted providers."""

import datetime
from dataclasses import dataclass, field

import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.claiming import WebsiteJobClaimService
from services.data_source.website_crawl.crawling import WebsiteCrawlService
from services.data_source.website_crawl.pages import WebsitePageService
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService
from services.data_source.website_crawl.stored_sources import WebsiteStoredSourceService
from tests.helpers.unit.services.website_crawl_fakes import (
    InMemoryKeyValueCache,
    InMemoryObjectStorage,
    InMemorySourceReferences,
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


@dataclass
class CrawlWorld:
    storage: InMemoryObjectStorage = field(default_factory=InMemoryObjectStorage)
    cache: InMemoryKeyValueCache = field(default_factory=InMemoryKeyValueCache)
    credentials: StoredCredentials = field(default_factory=StoredCredentials)
    references: InMemorySourceReferences = field(default_factory=InMemorySourceReferences)
    clock: Clock = field(default_factory=Clock)
    gateways: dict[WebsiteCrawlProvider, ScriptedGateway] = field(
        default_factory=lambda: {
            WebsiteCrawlProvider.FIRECRAWL: ScriptedGateway(),
            WebsiteCrawlProvider.WATERCRAWL: ScriptedGateway(),
            WebsiteCrawlProvider.JINA_READER: ScriptedGateway(),
        }
    )

    def __post_init__(self) -> None:
        firecrawl = self.gateways[WebsiteCrawlProvider.FIRECRAWL]
        watercrawl = self.gateways[WebsiteCrawlProvider.WATERCRAWL]
        jina_reader = self.gateways[WebsiteCrawlProvider.JINA_READER]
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
            job_page_readers={
                WebsiteCrawlProvider.WATERCRAWL: watercrawl,
                WebsiteCrawlProvider.JINA_READER: jina_reader,
            },
            jobs=self.job_store,
        )
        self.retention = WebsiteCrawlRetentionService(jobs=self.job_store, references=self.references)
        self.crawling = WebsiteCrawlService(
            access=self.access,
            claims=self.claims,
            gateways=self.gateways,
            job_store=self.job_store,
            retention=self.retention,
            clock=self.clock,
        )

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
