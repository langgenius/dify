"""Identity and ownership rules for website crawl jobs.

A crawl job is identified by the workspace that started it, the provider, the provider endpoint the workspace's
credential pointed to (the provider instance), and the provider's job identifier. The same job identifier on a
different endpoint is a different job.
"""

import re
from dataclasses import dataclass
from enum import Enum, auto

from domain.website_crawl.errors import (
    CrawlJobUnclaimableError,
    InvalidCrawlJobIdError,
    InvalidProviderInstanceError,
)
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id, parse_provider

_JOB_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,255}")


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
    # Proof the workspace started the job, but not a durable record.
    START_MARKER = auto()
    # Completed pages kept for a later import. They tie a workspace to a job only for a provider whose
    # completed results are retained.
    RETAINED_RESULTS = auto()


class ClaimDecision(Enum):
    CLAIMED = auto()
    # Weaker evidence proves ownership once; record a receipt so the claim outlives that evidence.
    CLAIMED_RECORD_RECEIPT = auto()
    # Nothing is recorded; the provider must confirm the job through the workspace's own credential.
    NEEDS_REMOTE_PROOF = auto()


def decide_claim(provider: WebsiteCrawlProvider, evidence: JobEvidence | None) -> ClaimDecision:
    """Decide whether a workspace can claim a job from the evidence it holds.

    Retained results count only for a provider that retains completed results. Raises
    ``CrawlJobUnclaimableError`` when nothing usable is recorded and the provider's job lookup is not
    authenticated per account, because a bare job identifier then proves nothing.
    """
    if evidence is JobEvidence.RECEIPT:
        return ClaimDecision.CLAIMED
    if evidence is JobEvidence.START_MARKER:
        return ClaimDecision.CLAIMED_RECORD_RECEIPT
    if evidence is JobEvidence.RETAINED_RESULTS and provider.traits.retains_completed_results:
        return ClaimDecision.CLAIMED_RECORD_RECEIPT
    if not provider.traits.proves_job_ownership_remotely:
        raise CrawlJobUnclaimableError
    return ClaimDecision.NEEDS_REMOTE_PROOF


def parse_job_id(job_id: object) -> str:
    """Return a provider job identifier that is safe to record, or raise ``InvalidCrawlJobIdError``."""
    if not isinstance(job_id, str) or _JOB_ID_PATTERN.fullmatch(job_id) is None:
        raise InvalidCrawlJobIdError
    return job_id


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


@dataclass(frozen=True, slots=True)
class StoredWebsiteSource:
    """A knowledge document's reference to a crawl job, as retention rules read it.

    ``provider_instance_id`` is None for sources stored before provider instances were recorded.
    """

    provider: WebsiteCrawlProvider
    job_id: str
    provider_instance_id: str | None

    def may_reference(self, ref: WebsiteJobRef) -> bool:
        """Whether this source may be the reason ``ref``'s records are still needed.

        A source stored without a provider instance cannot say which endpoint its job ran on, so it
        stands for the job with its identifier on every endpoint of its provider.
        """
        if self.provider is not ref.provider or self.job_id != ref.job_id:
            return False
        return self.provider_instance_id is None or self.provider_instance_id == ref.provider_instance_id
