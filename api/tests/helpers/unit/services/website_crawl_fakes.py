"""In-memory collaborators for website crawl tests.

The storage and cache fakes stand in for object storage and Redis below the real crawl job repository, and
``MockTransportHttp`` routes gateway requests to an ``httpx.MockTransport`` handler, so tests exercise the
production repository and gateways instead of replacing them.
"""

from collections.abc import Callable, Mapping, Set
from dataclasses import dataclass, field
from threading import Lock

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError

from domain.website_crawl.job_ref import StoredWebsiteSource
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
    StoredProviderCredential,
)
from services.data_source.website_crawl.gateways.credentials import DatasourceCredentialGateway


class InMemoryObjectStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_on: dict[str, Exception] = {}
        self.calls: list[tuple[str, str]] = []

    def _maybe_fail(self, operation: str, filename: str) -> None:
        self.calls.append((operation, filename))
        error = self.fail_on.get(operation)
        if error is not None:
            raise error

    def save(self, filename: str, data: bytes) -> None:
        self._maybe_fail("save", filename)
        self.objects[filename] = data

    def load_once(self, filename: str) -> bytes:
        self._maybe_fail("load_once", filename)
        if filename not in self.objects:
            raise FileNotFoundError(filename)
        return self.objects[filename]

    def exists(self, filename: str) -> bool:
        self._maybe_fail("exists", filename)
        return filename in self.objects

    def delete(self, filename: str) -> None:
        self._maybe_fail("delete", filename)
        if filename not in self.objects:
            raise FileNotFoundError(filename)
        del self.objects[filename]

    def scan(self, path: str) -> list[str]:
        self._maybe_fail("scan", path)
        return sorted(key for key in self.objects if key.startswith(path))


class InMemoryKeyValueCache:
    """Stores values as bytes, like a Redis client without response decoding."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.expirations: dict[str, int] = {}
        self.locks: dict[str, Lock] = {}
        self.unavailable = False

    def _maybe_fail(self) -> None:
        if self.unavailable:
            raise RedisConnectionError("cache unavailable")

    def get(self, name: str) -> bytes | None:
        self._maybe_fail()
        return self.values.get(name)

    def setex(self, name: str, time: int, value: str) -> bool:
        self._maybe_fail()
        self.values[name] = value.encode()
        self.expirations[name] = time
        return True

    def set(self, name: str, value: str, *, ex: int, nx: bool) -> bool | None:
        self._maybe_fail()
        if nx and name in self.values:
            return None
        self.values[name] = value.encode()
        self.expirations[name] = ex
        return True

    def lock(self, name: str, *, timeout: float) -> Lock:
        self._maybe_fail()
        return self.locks.setdefault(name, Lock())


@dataclass(frozen=True)
class SentRequest:
    """The transport options one gateway request was sent with."""

    method: str
    url: str
    max_retries: int
    stream_response: bool
    timeout: httpx.Timeout | None
    follow_redirects: object


class MockTransportHttp:
    """Sends gateway requests to a handler, accepting and recording the options the SSRF-safe client takes."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self._client = httpx.Client(transport=httpx.MockTransport(handler))
        self.sent: list[SentRequest] = []

    def get(self, url: str, max_retries: int = -1, **kwargs: object) -> httpx.Response:
        return self._request("GET", url, max_retries, **kwargs)

    def post(self, url: str, max_retries: int = -1, **kwargs: object) -> httpx.Response:
        return self._request("POST", url, max_retries, **kwargs)

    def _request(self, method: str, url: str, max_retries: int, **kwargs: object) -> httpx.Response:
        stream_response = bool(kwargs.pop("stream_response", False))
        timeout = kwargs.get("timeout")
        self.sent.append(
            SentRequest(
                method=method,
                url=url,
                max_retries=max_retries,
                stream_response=stream_response,
                timeout=timeout if isinstance(timeout, httpx.Timeout) else None,
                follow_redirects=kwargs.get("follow_redirects"),
            )
        )
        return self._client.request(method, url, **kwargs)  # type: ignore[arg-type]


@dataclass
class StoredCredentials:
    """Workspace credentials keyed by (tenant, provider); a missing entry means none is configured.

    The stored fields are read through the production credential gateway.
    """

    by_workspace: dict[tuple[str, str], Mapping[str, object]] = field(default_factory=dict)
    calls: list[tuple[str, WebsiteCrawlProvider]] = field(default_factory=list)
    error: Exception | None = None

    def read_credential(self, workspace_id: str, provider: WebsiteCrawlProvider) -> StoredProviderCredential:
        self.calls.append((workspace_id, provider))
        if self.error is not None:
            raise self.error
        return DatasourceCredentialGateway(datasource_credentials=self).read_credential(workspace_id, provider)

    def get_datasource_credentials(self, tenant_id: str, provider: str, plugin_id: str) -> Mapping[str, object]:
        return self.by_workspace.get((tenant_id, provider), {})


@dataclass
class ScriptedGateway:
    """A crawl provider with scripted answers that records how it was called."""

    start: ProviderCrawlStart | Exception = field(default_factory=lambda: ProviderCrawlStart(status="active"))
    progress: ProviderCrawlProgress | Exception = field(
        default_factory=lambda: ProviderCrawlProgress(status="active", total=0, current=0, pages=())
    )
    scraped: CrawledPage | Exception = field(
        default_factory=lambda: CrawledPage(title=None, description=None, source_url=None, markdown="")
    )
    pages: dict[tuple[str, str], CrawledPage] = field(default_factory=dict)
    verify_error: Exception | None = None
    start_calls: list[tuple[ProviderCredential, str, CrawlOptions]] = field(default_factory=list)
    progress_calls: list[tuple[ProviderCredential, str]] = field(default_factory=list)
    scrape_calls: list[tuple[ProviderCredential, str, bool]] = field(default_factory=list)
    verify_calls: list[tuple[ProviderCredential, str]] = field(default_factory=list)
    job_page_calls: list[tuple[ProviderCredential, str, str]] = field(default_factory=list)

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        self.start_calls.append((credential, url, options))
        if isinstance(self.start, Exception):
            raise self.start
        return self.start

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        self.progress_calls.append((credential, job_id))
        if isinstance(self.progress, Exception):
            raise self.progress
        return self.progress

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        self.scrape_calls.append((credential, url, only_main_content))
        if isinstance(self.scraped, Exception):
            raise self.scraped
        return self.scraped

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        self.verify_calls.append((credential, job_id))
        if self.verify_error is not None:
            raise self.verify_error

    def read_job_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        self.job_page_calls.append((credential, job_id, url))
        return self.pages.get((job_id, url))


@dataclass(frozen=True)
class DocumentSource:
    dataset_id: str
    source: StoredWebsiteSource


@dataclass
class InMemorySourceReferences:
    """Website sources of knowledge documents, per workspace."""

    by_tenant: dict[str, list[DocumentSource]] = field(default_factory=dict)
    job_queries: list[frozenset[tuple[WebsiteCrawlProvider, str]]] = field(default_factory=list)

    def add(
        self,
        *,
        tenant_id: str = "tenant-1",
        dataset_id: str,
        provider: WebsiteCrawlProvider,
        job_id: str,
        provider_instance_id: str | None,
    ) -> None:
        self.by_tenant.setdefault(tenant_id, []).append(
            DocumentSource(
                dataset_id=dataset_id,
                source=StoredWebsiteSource(provider=provider, job_id=job_id, provider_instance_id=provider_instance_id),
            )
        )

    def list_dataset_website_sources(self, workspace_id: str, dataset_id: str) -> frozenset[StoredWebsiteSource]:
        return frozenset(
            document.source for document in self.by_tenant.get(workspace_id, []) if document.dataset_id == dataset_id
        )

    def list_website_sources_of_jobs(
        self,
        workspace_id: str,
        jobs: Set[tuple[WebsiteCrawlProvider, str]],
        *,
        excluding_dataset_id: str | None = None,
    ) -> frozenset[StoredWebsiteSource]:
        self.job_queries.append(frozenset(jobs))
        return frozenset(
            document.source
            for document in self.by_tenant.get(workspace_id, [])
            if (document.source.provider, document.source.job_id) in jobs
            and (excluding_dataset_id is None or document.dataset_id != excluding_dataset_id)
        )


@dataclass
class RecordingDatasetCrawlCleanup:
    """Stands in for the retention use case where a worker task only needs to trigger it."""

    on_cleanup: Callable[[str, str], object] = lambda workspace_id, dataset_id: None

    def cleanup_dataset(self, workspace_id: str, dataset_id: str) -> None:
        self.on_cleanup(workspace_id, dataset_id)


def worker_crawl_retention(
    on_cleanup: Callable[[str, str], object] = lambda workspace_id, dataset_id: None,
) -> Callable[..., RecordingDatasetCrawlCleanup]:
    """Return a replacement for the worker composition function that records dataset cleanups."""
    retention = RecordingDatasetCrawlCleanup(on_cleanup=on_cleanup)

    def build(*, database_client: object) -> RecordingDatasetCrawlCleanup:
        return retention

    return build
