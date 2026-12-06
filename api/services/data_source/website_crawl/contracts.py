"""Records and ports of the website crawl slice.

Records are immutable values that cross the slice boundary. Ports are owned by the use cases in this
package; the provider gateways and the crawl job repository implement them. Every name here is defined
here: crawl domain types are imported from ``domain.website_crawl``.
"""

import datetime
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from domain.website_crawl.job_ref import JobEvidence, StoredWebsiteSource, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id
from services.data_source.website_crawl.errors import WebsiteCrawlInputError, WebsiteCrawlJobError

__all__ = [
    "CrawlOptions",
    "CrawlProgress",
    "CrawlStarted",
    "CrawlStatus",
    "CrawledPage",
    "PageCrawled",
    "ProviderCrawlProgress",
    "ProviderCrawlStart",
    "ProviderCredential",
    "StartCrawlCommand",
    "StoredProviderCredential",
    "StoredSourceIdentity",
    "WebsiteCrawlCredentialReader",
    "WebsiteCrawlGateway",
    "WebsiteCrawlJobStore",
    "WebsiteJobSelection",
    "WebsiteSourceMode",
    "WebsiteSourceReferenceQuery",
]


class CrawlStatus(StrEnum):
    """The crawl states the slice itself reports and acts on.

    A provider's other states are passed through to callers in the provider's own words.
    """

    ACTIVE = "active"
    COMPLETED = "completed"
    ERROR = "error"


class WebsiteSourceMode(StrEnum):
    """How a knowledge source reads its page: from the crawl job that found it, or afresh."""

    CRAWL = "crawl"
    SCRAPE = "scrape"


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
    options: CrawlOptions


@dataclass(frozen=True, slots=True)
class WebsiteJobSelection:
    """A job a caller selected, before the workspace's claim on it is checked."""

    provider: str
    job_id: str


@dataclass(frozen=True, slots=True)
class StoredSourceIdentity:
    """The identity a knowledge document stored for its website source, type-checked but not yet resolved.

    ``provider_instance_id`` is None for sources stored before provider instances were recorded.
    """

    provider: str
    job_id: str
    provider_instance_id: str | None

    @classmethod
    def from_source_info(cls, source_info: Mapping[str, object]) -> "StoredSourceIdentity":
        """Read the identity fields of a document's stored source.

        Raises ``WebsiteCrawlJobError`` when a field has the wrong type or the provider instance is malformed.
        """
        provider = source_info.get("provider")
        job_id = source_info.get("job_id", "")
        provider_instance_id = source_info.get("provider_instance_id")
        if not isinstance(provider, str):
            raise WebsiteCrawlJobError("Website source provider is not recorded")
        if not isinstance(job_id, str):
            raise WebsiteCrawlJobError("Website source job ID is invalid")
        if provider_instance_id is None:
            return cls(provider=provider, job_id=job_id, provider_instance_id=None)
        if not isinstance(provider_instance_id, str) or not is_provider_instance_id(provider_instance_id):
            raise WebsiteCrawlJobError("Website source provider instance is invalid")
        return cls(provider=provider, job_id=job_id, provider_instance_id=provider_instance_id)


@dataclass(frozen=True, slots=True)
class CrawledPage:
    """One crawled or scraped page in provider-neutral form. ``markdown`` is None when the provider sent none."""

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
class StoredProviderCredential:
    """What a workspace stored for a provider. Both fields are None when nothing is configured."""

    api_key: str | None
    base_url: str | None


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
    page: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class ProviderCrawlProgress:
    """A provider's view of a job.

    ``pages`` holds the completed pages and is empty until the job completes. ``elapsed_seconds`` is None
    when the provider does not report a duration.
    """

    status: str
    total: int
    current: int
    pages: tuple[CrawledPage, ...]
    elapsed_seconds: float | None = None


class WebsiteCrawlCredentialReader(Protocol):
    """Reads the credential a workspace stored for a crawl provider."""

    def read_credential(self, tenant_id: str, provider: WebsiteCrawlProvider) -> StoredProviderCredential:
        """Return the workspace's decrypted credential for a provider.

        Raises ``WebsiteCrawlCredentialError`` with a user-facing message when the stored credential
        cannot be read or refreshed.
        """
        ...


class WebsiteCrawlGateway(Protocol):
    """One crawl provider's API.

    Every method raises ``WebsiteCrawlProviderError`` for provider, network, and payload failures, and
    ``WebsiteCrawlInputError("Invalid provider")`` for an operation the provider does not offer.
    """

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart: ...

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress: ...

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage: ...

    def read_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        """Return one page of a completed job, or the page itself when ``job_id`` is empty.

        Offered by providers that serve a job's pages on request, so their results need not be retained.
        """
        ...

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        """Confirm the credential's account can access the job; raise ``WebsiteCrawlJobError`` otherwise."""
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

    def save_retained_results(self, ref: WebsiteJobRef, pages: Sequence[CrawledPage]) -> None:
        """Replace the job's retained results. Raises ``WebsiteCrawlStorageError`` when storing fails."""
        ...

    def load_retained_results(self, ref: WebsiteJobRef) -> tuple[CrawledPage, ...] | None:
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
    ) -> frozenset[StoredWebsiteSource]:
        """Return the distinct job references of the workspace's website documents.

        Optionally limited to one dataset, or to every dataset but one.
        """
        ...
