"""Use case: claim a crawl job a caller selected, for the workspace the caller acts in.

The console's status poll, knowledge document creation, and the indexing estimate all start from a job
identifier a client sent. A bare identifier proves nothing, so each of them claims the job first.
"""

import datetime
from collections.abc import Callable, Mapping

from domain.website_crawl.job_ref import WebsiteJobRef, parse_job_id, single_page_ref
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.access import JOB_NOT_FOUND, WebsiteProviderAccess
from services.data_source.website_crawl.contracts import (
    ClaimedJob,
    ProviderCredential,
    WebsiteCrawlJobStore,
    WebsiteJobVerifier,
)
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, domain_rules


class WebsiteJobClaimService:
    def __init__(
        self,
        *,
        access: WebsiteProviderAccess,
        verifiers: Mapping[WebsiteCrawlProvider, WebsiteJobVerifier],
        jobs: WebsiteCrawlJobStore,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._access = access
        self._verifiers = verifiers
        self._jobs = jobs
        self._clock = clock

    def resolve_job_ref(self, *, workspace_id: str, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef:
        """Return the identity of the source a caller selected, claiming its job when it has one.

        A single page read without a job has nothing to claim. Raises ``WebsiteCrawlError`` subtypes.
        """
        with domain_rules():
            page_ref = single_page_ref(workspace_id=workspace_id, provider=provider, job_id=job_id)
        if page_ref is not None:
            return page_ref
        return self.claim_job(workspace_id=workspace_id, provider=provider, job_id=job_id).ref

    def claim_job(self, *, workspace_id: str, provider: WebsiteCrawlProvider, job_id: str) -> ClaimedJob:
        """Claim a job for a workspace and return it with the credential that reaches its endpoint.

        The claim holds when the workspace holds a receipt for the job. Weaker evidence (the start marker,
        or the results a provider's completed job left behind) or the provider confirming the job through
        the workspace's own credential proves ownership once; a receipt is then recorded so the claim
        outlives that proof. Raises ``WebsiteCrawlError`` subtypes.
        """
        with domain_rules():
            if not job_id:
                raise WebsiteCrawlJobError(JOB_NOT_FOUND)
            job_id = parse_job_id(job_id)
        credential = self._access.credential_for(workspace_id, provider)
        with domain_rules():
            ref = WebsiteJobRef(
                workspace_id=workspace_id,
                provider=provider,
                provider_instance_id=credential.instance_id,
                job_id=job_id,
            )
        if self._jobs.has_receipt(ref):
            return ClaimedJob(ref=ref, credential=credential)
        if not self._holds_weaker_evidence(ref):
            self._prove_remotely(credential, job_id)
        self._jobs.save_receipt(ref, created_at=self._clock())
        return ClaimedJob(ref=ref, credential=credential)

    def _holds_weaker_evidence(self, ref: WebsiteJobRef) -> bool:
        if self._jobs.has_start_marker(ref):
            return True
        # Legacy Firecrawl cache files prove ownership; a local Jina snapshot does not replace its receipt
        # or start marker, which must have been recorded before dispatch.
        return ref.provider is WebsiteCrawlProvider.FIRECRAWL and self._jobs.has_retained_results(ref)

    def _prove_remotely(self, credential: ProviderCredential, job_id: str) -> None:
        provider = credential.provider
        if not provider.traits.proves_job_ownership_remotely:
            # This provider offers no authenticated remote proof of job ownership.
            raise WebsiteCrawlJobError("Crawl job provider instance is not recorded")
        if not credential.api_key:
            raise WebsiteCrawlJobError("Provider credential cannot verify crawl job ownership")
        self._verifiers[provider].verify_job(credential, job_id)
