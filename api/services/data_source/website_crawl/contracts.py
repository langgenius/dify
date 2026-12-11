"""Records and ports of the website crawl slice.

Records are immutable values that cross the slice boundary. Ports are owned by the use cases in this
package; the provider gateways and the crawl job repository implement them. Every name here is defined
here: crawl domain types are imported from ``domain.website_crawl``.
"""

import datetime
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import BeforeValidator, StrictBool, StrictInt, StrictStr

from domain.website_crawl.job_ref import StoredWebsiteSource, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider

__all__ = [
    "ClaimedJob",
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
    "WebsiteCrawlCredentialReader",
    "WebsiteCrawlGateway",
    "WebsiteCrawlJobStore",
    "WebsiteJobKey",
    "WebsiteJobPageReader",
    "WebsiteJobVerifier",
    "WebsiteSourceMode",
    "WebsiteSourceReferenceQuery",
]

# A provider and one of its job identifiers, without the endpoint the job ran on.
type WebsiteJobKey = tuple[WebsiteCrawlProvider, str]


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


def _blank_as_unset(value: object) -> object:
    """Read an empty string as an unset value; return every other value unchanged for type validation."""
    return None if value == "" else value


@dataclass(frozen=True, slots=True)
class CrawlOptions:
    """How far a crawl reaches. Providers ignore the options they do not support.

    Validated at the request boundary, so a value of the wrong type never reaches a provider. ``includes``
    and ``excludes`` are comma-separated path patterns; a provider that filters by path reads them through
    ``include_paths`` and ``exclude_paths``.
    """

    limit: StrictInt = 1
    crawl_sub_pages: StrictBool = False
    only_main_content: StrictBool = False
    includes: StrictStr | None = None
    excludes: StrictStr | None = None
    prompt: StrictStr | None = None
    # The console sends an empty string for a depth the user left blank.
    max_depth: Annotated[StrictInt | None, BeforeValidator(_blank_as_unset)] = None
    use_sitemap: StrictBool = True

    def include_paths(self) -> list[str]:
        return self.includes.split(",") if self.includes else []

    def exclude_paths(self) -> list[str]:
        return self.excludes.split(",") if self.excludes else []


@dataclass(frozen=True, slots=True)
class StartCrawlCommand:
    """A crawl request validated at the request boundary: ``url`` is an absolute http or https address."""

    provider: WebsiteCrawlProvider
    url: str
    options: CrawlOptions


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
class ClaimedJob:
    """A job a workspace may use, with the workspace's credential for the endpoint the job runs on."""

    ref: WebsiteJobRef
    credential: ProviderCredential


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

    def read_credential(self, workspace_id: str, provider: WebsiteCrawlProvider) -> StoredProviderCredential:
        """Return the workspace's decrypted credential for a provider.

        Raises ``WebsiteCrawlCredentialError`` with a user-facing message when the stored credential
        cannot be read. A refresh that is temporarily unavailable propagates as the shared
        ``CredentialRefreshUnavailableError``.
        """
        ...


class WebsiteCrawlGateway(Protocol):
    """What every crawl provider offers: crawls, their progress, and a fresh read of one page.

    Every method raises ``WebsiteCrawlProviderError`` when the provider or the network fails or refuses
    the request, and ``WebsiteCrawlProviderAnswerError`` when the provider's answer cannot be used.
    """

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart: ...

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress: ...

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        """Read one page afresh, without a job. A provider with no main-content switch ignores it."""
        ...


class WebsiteJobPageReader(Protocol):
    """A provider that serves a completed job's pages on request, so its results need not be retained.

    Raises the same errors as ``WebsiteCrawlGateway``.
    """

    def read_job_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        """Return the job's copy of a page, or None when the job does not contain it.

        Raises ``WebsiteCrawlJobError`` when the job has not completed.
        """
        ...


class WebsiteJobVerifier(Protocol):
    """A provider whose job lookup is authenticated per account, so it can prove who owns a job.

    Raises the same errors as ``WebsiteCrawlGateway``.
    """

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        """Confirm the credential's account can access the job; raise ``WebsiteCrawlJobError`` otherwise."""
        ...


class WebsiteCrawlJobStore(Protocol):
    """Durable records for crawl jobs, scoped by workspace, provider, and provider instance.

    Receipts are the durable ownership record. The start marker is short-lived and only tolerated to be
    missing: checking and writing it never raise. Retained results exist only for providers that retain
    them, and only the use cases decide when they are consulted.

    The methods a crawl request calls raise ``WebsiteCrawlStorageError`` when object storage fails, and
    ``WebsiteCrawlJobError`` for a reference that cannot be turned into a storage key. Listing and
    deleting serve cleanup, which handles failures itself, so they raise the storage's own error.
    """

    def has_receipt(self, ref: WebsiteJobRef) -> bool:
        """Whether the workspace holds a receipt for the job.

        Raises ``WebsiteCrawlJobError`` when the stored receipt is corrupt or names another job.
        """
        ...

    def has_start_marker(self, ref: WebsiteJobRef) -> bool: ...

    def has_retained_results(self, ref: WebsiteJobRef) -> bool: ...

    def save_receipt(self, ref: WebsiteJobRef, *, created_at: datetime.datetime) -> None: ...

    def mark_started(self, ref: WebsiteJobRef, *, started_at: datetime.datetime) -> None: ...

    def started_at(self, ref: WebsiteJobRef) -> float | None:
        """Return the POSIX timestamp recorded when the job started, if the marker is still present.

        Raises ``WebsiteCrawlStorageError`` when the marker does not hold a number.
        """
        ...

    def save_retained_results(self, ref: WebsiteJobRef, pages: Sequence[CrawledPage]) -> None:
        """Replace the job's retained results."""
        ...

    def load_retained_results(self, ref: WebsiteJobRef) -> tuple[CrawledPage, ...] | None:
        """Return the job's retained results, or None when none were stored.

        Raises ``WebsiteCrawlStorageError`` when the stored results are corrupt; a failing storage raises
        its own error.
        """
        ...

    def claim_cleanup_turn(
        self, *, workspace_id: str, provider: WebsiteCrawlProvider, provider_instance_id: str
    ) -> bool:
        """Claim the periodic cleanup turn for one provider instance. Never raises for a failing cache."""
        ...

    def list_receipts_created_before(
        self,
        *,
        workspace_id: str,
        provider: WebsiteCrawlProvider,
        provider_instance_id: str,
        cutoff: datetime.datetime,
        limit: int,
    ) -> tuple[WebsiteJobRef, ...]:
        """Return up to ``limit`` jobs of one provider instance whose receipt is older than ``cutoff``."""
        ...

    def delete_receipt(self, ref: WebsiteJobRef, *, dataset_label: str) -> None:
        """Delete a job's receipt. A missing receipt is ignored.

        ``dataset_label`` names the dataset the cleanup runs for and is only written to the failure log.
        """
        ...

    def delete_retained_results(self, ref: WebsiteJobRef, *, dataset_label: str) -> None:
        """Delete a job's retained results. Missing results are ignored. ``dataset_label`` is only logged."""
        ...


class WebsiteSourceReferenceQuery(Protocol):
    """Reads which crawl jobs a workspace's knowledge documents still reference."""

    def list_dataset_website_sources(self, workspace_id: str, dataset_id: str) -> frozenset[StoredWebsiteSource]:
        """Return the distinct job references of one dataset's website documents."""
        ...

    def list_website_sources_of_jobs(
        self,
        workspace_id: str,
        jobs: Set[WebsiteJobKey],
        *,
        excluding_dataset_id: str | None = None,
    ) -> frozenset[StoredWebsiteSource]:
        """Return the workspace's distinct job references that name one of ``jobs``.

        Optionally leaves out one dataset's documents. The result is bounded by ``jobs``, not by how
        many website documents the workspace holds.
        """
        ...
