"""Identity and ownership rules for website crawl jobs.

A crawl job is identified by the workspace that started it, the provider, the provider endpoint the workspace's
credential pointed to (the provider instance), and the provider's job identifier. The same job identifier on a
different endpoint is a different job.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto

from domain.website_crawl.errors import (
    CrawlJobNotFoundError,
    CrawlJobUnclaimableError,
    InvalidCrawlJobIdError,
    InvalidProviderInstanceError,
    ProviderEndpointChangedError,
    StoredWebsiteSourceError,
    WebsiteCrawlDomainError,
)
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id, parse_provider

_JOB_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,255}")
_PATH_UNSAFE_CHARACTERS = "/\\\x00"


@dataclass(frozen=True, slots=True)
class WebsiteJobRef:
    """Stable ownership and provider-instance identity of one crawl job.

    ``job_id`` is empty only for a Jina Reader single-page source, which has no job.
    """

    tenant_id: str
    provider: WebsiteCrawlProvider
    provider_instance_id: str
    job_id: str

    def __post_init__(self) -> None:
        if not is_provider_instance_id(self.provider_instance_id):
            raise InvalidProviderInstanceError
        object.__setattr__(self, "provider", parse_provider(self.provider))


class JobEvidence(Enum):
    """What a workspace holds that ties it to a job, strongest first."""

    RECEIPT = auto()
    # A start marker or retained results: proof the workspace started the job, but not a durable record.
    UNRECEIPTED_RECORD = auto()


class ClaimDecision(Enum):
    CLAIMED = auto()
    # Weaker evidence proves ownership once; record a receipt so the claim outlives that evidence.
    CLAIMED_RECORD_RECEIPT = auto()
    # Nothing is recorded; the provider must confirm the job through the workspace's own credential.
    NEEDS_REMOTE_PROOF = auto()


def decide_claim(provider: WebsiteCrawlProvider, evidence: JobEvidence | None) -> ClaimDecision:
    """Decide whether a workspace can claim a job from the evidence it holds.

    Raises ``CrawlJobUnclaimableError`` when nothing is recorded and the provider's job lookup is not
    authenticated per account, because a bare job identifier then proves nothing.
    """
    if evidence is JobEvidence.RECEIPT:
        return ClaimDecision.CLAIMED
    if evidence is not None:
        return ClaimDecision.CLAIMED_RECORD_RECEIPT
    if not provider.traits.proves_job_ownership_remotely:
        raise CrawlJobUnclaimableError
    return ClaimDecision.NEEDS_REMOTE_PROOF


def parse_job_id(job_id: object) -> str:
    """Return a provider job identifier that is safe to record, or raise ``InvalidCrawlJobIdError``."""
    if not isinstance(job_id, str) or _JOB_ID_PATTERN.fullmatch(job_id) is None:
        raise InvalidCrawlJobIdError
    return job_id


def parse_lookup_job_id(job_id: str) -> str:
    """Validate a caller-supplied job identifier used to look a job up."""
    if not job_id:
        raise CrawlJobNotFoundError
    return parse_job_id(job_id)


def single_page_ref(*, tenant_id: str, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef | None:
    """Return the identity of a job-less single-page source, or None when the source has a job.

    Providers that read one page without creating a job have one fixed endpoint.
    """
    if provider.traits.reads_single_page_without_job and not job_id:
        return WebsiteJobRef(
            tenant_id=tenant_id,
            provider=provider,
            provider_instance_id=provider.instance_id(),
            job_id=job_id,
        )
    return None


def resolve_stored_ref_without_instance(*, tenant_id: str, provider: str, job_id: str) -> WebsiteJobRef:
    """Resolve a persisted source that recorded no provider instance.

    Only a job-less single-page source resolves. For any other source, access to the job through the
    currently configured endpoint cannot prove the source was not created on another endpoint, so this
    fails closed with ``StoredWebsiteSourceError`` instead of reinterpreting the source's identity.
    """
    crawl_provider = parse_provider(provider)
    ref = single_page_ref(tenant_id=tenant_id, provider=crawl_provider, job_id=job_id)
    if ref is not None:
        return ref
    parse_lookup_job_id(job_id)
    raise StoredWebsiteSourceError("Crawl job provider instance is not recorded; crawl the source again")


def has_path_unsafe_characters(value: str) -> bool:
    """Whether an identifier could escape the storage path segment it is written into."""
    return any(char in value for char in _PATH_UNSAFE_CHARACTERS)


@dataclass(frozen=True, slots=True)
class StoredSourceIdentity:
    """The identity fields of a persisted website source, type-checked but not yet resolved."""

    provider: str
    job_id: str
    provider_instance_id: str | None


def parse_stored_source_identity(source_info: Mapping[str, object]) -> StoredSourceIdentity:
    """Read the identity a knowledge document stored for its website source.

    Raises ``StoredWebsiteSourceError`` when a field has the wrong type or the provider instance is malformed.
    """
    provider = source_info.get("provider")
    job_id = source_info.get("job_id", "")
    provider_instance_id = source_info.get("provider_instance_id")
    if not isinstance(provider, str):
        raise StoredWebsiteSourceError("Website source provider is not recorded")
    if not isinstance(job_id, str):
        raise StoredWebsiteSourceError("Website source job ID is invalid")
    if provider_instance_id is None:
        return StoredSourceIdentity(provider=provider, job_id=job_id, provider_instance_id=None)
    if not isinstance(provider_instance_id, str) or not is_provider_instance_id(provider_instance_id):
        raise StoredWebsiteSourceError("Website source provider instance is invalid")
    return StoredSourceIdentity(provider=provider, job_id=job_id, provider_instance_id=provider_instance_id)


def require_usable_ref(ref: WebsiteJobRef, *, current_instance_id: str) -> None:
    """Check that a job can still be reached through the workspace's current credential.

    Raises ``ProviderEndpointChangedError`` when the credential points at another endpoint than the job was
    recorded on, and ``CrawlJobNotFoundError`` when a provider that always creates jobs has none recorded.
    """
    if current_instance_id != ref.provider_instance_id:
        raise ProviderEndpointChangedError
    if not ref.job_id and not ref.provider.traits.reads_single_page_without_job:
        raise CrawlJobNotFoundError


@dataclass(frozen=True, slots=True)
class StoredWebsiteSource:
    """A knowledge document's reference to a crawl job, as retention rules read it.

    ``provider_instance_id`` is None for sources stored before provider instances were recorded.
    """

    provider: WebsiteCrawlProvider
    job_id: str
    provider_instance_id: str | None

    @classmethod
    def parse(cls, source_info: object) -> "StoredWebsiteSource | None":
        """Return the reference a stored source holds, or None when it does not name a job.

        Retention only decides which records to keep, so this accepts any stored job identifier that
        cannot escape a storage path instead of applying the stricter format required to claim a job.
        """
        if not isinstance(source_info, Mapping):
            return None
        try:
            identity = parse_stored_source_identity(source_info)
            provider = parse_provider(identity.provider)
        except WebsiteCrawlDomainError:
            return None
        job_id = identity.job_id
        if not job_id or has_path_unsafe_characters(job_id):
            return None
        return cls(provider=provider, job_id=job_id, provider_instance_id=identity.provider_instance_id)
