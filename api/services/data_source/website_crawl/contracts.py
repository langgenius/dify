"""Records and ports of the website crawl slice.

Records are immutable values that cross the slice boundary. Ports are owned by the use cases in this
package; the provider gateways and the crawl job repository implement them.
"""

import datetime
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from domain.website_crawl.job_ref import JobEvidence, StoredWebsiteSource, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.errors import WebsiteCrawlInputError


@dataclass(frozen=True, slots=True)
class CrawlOptions:
    """How far a crawl reaches. Providers ignore the options they do not support.

    Callers send these options as loosely typed JSON. Except for the path patterns, each value is
    forwarded to the provider as sent, so it is typed as what it is: an unvalidated value.
    """

    limit: object = 1
    crawl_sub_pages: object = False
    only_main_content: object = False
    include_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()
    prompt: object = None
    max_depth: object = None
    use_sitemap: object = True

    @classmethod
    def from_mapping(cls, options: Mapping[str, object]) -> "CrawlOptions":
        """Read the loosely typed option mapping callers send.

        ``includes`` and ``excludes`` are comma-separated path patterns.
        Raises ``WebsiteCrawlInputError`` when no option is given.
        """
        if not options:
            raise WebsiteCrawlInputError("Options are required")
        includes = options.get("includes")
        excludes = options.get("excludes")
        return cls(
            limit=options.get("limit", 1),
            crawl_sub_pages=options.get("crawl_sub_pages", False),
            only_main_content=options.get("only_main_content", False),
            include_paths=tuple(includes.split(",")) if isinstance(includes, str) and includes else (),
            exclude_paths=tuple(excludes.split(",")) if isinstance(excludes, str) and excludes else (),
            prompt=options.get("prompt"),
            max_depth=options.get("max_depth"),
            use_sitemap=options.get("use_sitemap", True),
        )


@dataclass(frozen=True, slots=True)
class StartCrawlCommand:
    provider: WebsiteCrawlProvider
    url: str
    options: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class WebsiteJobSelection:
    """A job a caller selected, before the workspace's claim on it is checked."""

    provider: str
    job_id: str


@dataclass(frozen=True, slots=True)
class CrawledPage:
    title: str | None
    description: str | None
    source_url: str | None
    markdown: str | None


@dataclass(frozen=True, slots=True)
class CrawlStarted:
    status: str
    job_id: str


@dataclass(frozen=True, slots=True)
class PageCrawled:
    """A single page a provider returned immediately, with the provider's fields kept as sent."""

    status: str
    data: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class CrawlProgress:
    """Progress of a job. ``time_consuming`` is None when neither the provider nor a start marker gives it."""

    status: str
    job_id: str
    total: int
    current: int
    data: tuple[CrawledPage, ...]
    time_consuming: str | float | None = None


@dataclass(frozen=True, slots=True)
class ProviderPage:
    """One crawled or scraped page in provider-neutral form."""

    title: str | None
    description: str | None
    source_url: str | None
    content: str | None


@dataclass(frozen=True, slots=True)
class ProviderCredential:
    """A workspace's credential for one provider endpoint. ``api_key`` is None when none is configured."""

    provider: WebsiteCrawlProvider
    api_key: str | None
    base_url: str | None
    instance_id: str


@dataclass(frozen=True, slots=True)
class ProviderCrawlStart:
    """A provider's answer to a crawl request: a job, or one page when no job was created."""

    status: str
    job_id: object = None
    page: object = None


# One completed page as a provider reported it. Kept sparse so retained results stay byte-compatible.
RetainedDocument = Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class ProviderCrawlProgress:
    """A provider's view of a job.

    ``elapsed_seconds`` is None when the provider does not report a duration. ``retained_documents`` holds
    the provider's completed pages in the form worth keeping for later imports; it is empty for providers
    whose results are not retained.
    """

    status: str
    total: int
    current: int
    pages: tuple[CrawledPage, ...]
    elapsed_seconds: float | None = None
    retained_documents: tuple[RetainedDocument, ...] = ()


class WebsiteCrawlCredentialReader(Protocol):
    """Reads a workspace's decrypted datasource credential. An empty mapping means none is configured.

    Raises ``ValueError`` with a user-facing message when a stored credential cannot be refreshed.
    """

    def get_datasource_credentials(self, tenant_id: str, provider: str, plugin_id: str) -> Mapping[str, object]: ...


class WebsiteCrawlGateway(Protocol):
    """One crawl provider's API.

    Every method raises ``WebsiteCrawlProviderError`` for provider, network, and payload failures, and
    ``WebsiteCrawlInputError("Invalid provider")`` for an operation the provider does not offer.
    """

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart: ...

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress: ...

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> ProviderPage: ...

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        """Confirm the credential's account can access the job; raise ``WebsiteCrawlJobError`` otherwise."""
        ...


class WebsitePageSource(Protocol):
    """A provider that serves the pages of a job on request, so its results need not be retained."""

    def read_page(self, credential: ProviderCredential, job_id: str, url: str) -> ProviderPage | None:
        """Return one page of a completed job, or the page itself when ``job_id`` is empty.

        Raises ``WebsiteCrawlProviderError`` for provider, network, and payload failures.
        """
        ...


class WebsiteCrawlJobStore(Protocol):
    """Durable records for crawl jobs, scoped by workspace, provider, and provider instance.

    Receipts are the durable ownership record. The start marker is short-lived and only tolerated to be
    missing: its reads and writes never raise. Retained results exist only for providers that retain them.
    """

    def find_evidence(self, ref: WebsiteJobRef) -> JobEvidence | None:
        """Return the strongest evidence held for a job.

        Raises ``WebsiteCrawlJobError`` when a stored receipt is corrupt or names another job.
        """
        ...

    def save_receipt(self, ref: WebsiteJobRef, *, created_at: datetime.datetime) -> None: ...

    def mark_started(self, ref: WebsiteJobRef, *, started_at: datetime.datetime) -> None: ...

    def started_at(self, ref: WebsiteJobRef) -> float | None:
        """Return the POSIX timestamp recorded when the job started, if the marker is still present."""
        ...

    def save_retained_results(self, ref: WebsiteJobRef, documents: Sequence[RetainedDocument]) -> None:
        """Replace the job's retained results. Raises ``WebsiteCrawlStorageError`` when storing fails."""
        ...

    def load_retained_results(self, ref: WebsiteJobRef) -> tuple[RetainedDocument, ...] | None:
        """Return the job's retained results, or None when none were stored.

        Raises ``WebsiteCrawlStorageError`` when the stored results are corrupt.
        """
        ...

    def claim_cleanup_turn(self, *, tenant_id: str, provider: WebsiteCrawlProvider, provider_instance_id: str) -> bool:
        """Claim the periodic cleanup turn for one provider instance. Never raises."""
        ...

    def list_receipts_created_before(
        self,
        *,
        tenant_id: str,
        provider: WebsiteCrawlProvider,
        provider_instance_id: str,
        cutoff: datetime.datetime,
        limit: int,
    ) -> tuple[WebsiteJobRef, ...]:
        """Return up to ``limit`` jobs of one provider instance whose receipt is older than ``cutoff``."""
        ...

    def delete_job_records(self, ref: WebsiteJobRef) -> None:
        """Delete a job's receipt and retained results. Missing records are ignored; other failures raise."""
        ...


class WebsiteSourceReferenceQuery(Protocol):
    """Reads which crawl jobs a workspace's knowledge documents still reference."""

    def list_website_source_refs(
        self,
        tenant_id: str,
        *,
        dataset_id: str | None = None,
        excluding_dataset_id: str | None = None,
    ) -> tuple[StoredWebsiteSource, ...]:
        """Return the job references of the workspace's website documents, optionally for or outside one dataset."""
        ...
