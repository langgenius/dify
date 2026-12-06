"""Use cases over existing crawl jobs: claiming them, validating stored sources, and reading their pages.

Knowledge document creation, indexing, extraction, and website re-sync call these with an explicit
workspace. Expected failures are raised as ``WebsiteCrawlError`` subtypes: rule violations, an unreadable
credential, and whatever the gateways and the job store report through their ports.
"""

import datetime
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from domain.website_crawl.job_ref import ClaimDecision, WebsiteJobRef, decide_claim, parse_job_id, single_page_ref
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id, parse_provider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlStatus,
    ProviderCredential,
    WebsiteCrawlCredentialReader,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
    WebsiteJobSelection,
    WebsiteSourceMode,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlJobError,
    domain_rules,
)

_JOB_NOT_FOUND = "Crawl job not found"


class WebsiteJobService:
    def __init__(
        self,
        *,
        credentials: WebsiteCrawlCredentialReader,
        gateways: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway],
        jobs: WebsiteCrawlJobStore,
        clock: Callable[[], datetime.datetime],
    ) -> None:
        self._credentials = credentials
        self._gateways = gateways
        self._jobs = jobs
        self._clock = clock

    def credential_for(self, workspace_id: str, provider: WebsiteCrawlProvider) -> ProviderCredential:
        """Return the workspace's credential for a provider and the endpoint instance it points to.

        Raises ``WebsiteCrawlCredentialError`` when the stored credential cannot be read or refreshed.
        """
        stored = self._credentials.read_credential(workspace_id, provider)
        with domain_rules():
            instance_id = provider.instance_id(stored.base_url)
        return ProviderCredential(
            provider=provider, api_key=stored.api_key, base_url=stored.base_url, instance_id=instance_id
        )

    def usable_credential(self, ref: WebsiteJobRef) -> ProviderCredential:
        """Return the workspace's credential if it still reaches the endpoint the job was recorded on.

        Raises ``WebsiteCrawlJobError`` when the credential now points at another endpoint, or when a
        provider that always creates jobs has none recorded.
        """
        credential = self.credential_for(ref.tenant_id, ref.provider)
        if credential.instance_id != ref.provider_instance_id:
            raise WebsiteCrawlJobError("Website provider endpoint has changed")
        if not ref.job_id and not ref.provider.traits.reads_single_page_without_job:
            raise WebsiteCrawlJobError(_JOB_NOT_FOUND)
        return credential

    def resolve_job_ref(self, *, workspace_id: str, selection: WebsiteJobSelection) -> WebsiteJobRef:
        """Claim a selected job for a workspace.

        The claim holds when the workspace recorded the job, or when the provider confirms the job through
        the workspace's own credential; that confirmation is then recorded.
        """
        with domain_rules():
            provider = parse_provider(selection.provider)
            page_ref = single_page_ref(tenant_id=workspace_id, provider=provider, job_id=selection.job_id)
            if page_ref is not None:
                return page_ref
            job_id = _lookup_job_id(selection.job_id)
            credential = self.credential_for(workspace_id, provider)
            ref = WebsiteJobRef(
                tenant_id=workspace_id,
                provider=provider,
                provider_instance_id=credential.instance_id,
                job_id=job_id,
            )
            decision = decide_claim(provider, self._jobs.find_evidence(ref))
        if decision is ClaimDecision.NEEDS_REMOTE_PROOF:
            if not isinstance(credential.api_key, str) or not credential.api_key:
                raise WebsiteCrawlJobError("Provider credential cannot verify crawl job ownership")
            self._gateways[provider].verify_job(credential, job_id)
        if decision is not ClaimDecision.CLAIMED:
            self._jobs.save_receipt(ref, created_at=self._clock())
        return ref

    def stored_job_ref(
        self, *, workspace_id: str, provider: str, job_id: str, provider_instance_id: str | None
    ) -> WebsiteJobRef:
        """Rebuild the job reference a persisted source recorded, without checking that it is still usable.

        A source that recorded no provider instance resolves only when it has no job. For any other
        source, access to the job through the currently configured endpoint cannot prove the source was
        not created on another endpoint, so this fails closed instead of reinterpreting its identity.
        Raises ``WebsiteCrawlError`` subtypes.
        """
        with domain_rules():
            crawl_provider = parse_provider(provider)
            if provider_instance_id is not None:
                return WebsiteJobRef(
                    tenant_id=workspace_id,
                    provider=crawl_provider,
                    provider_instance_id=provider_instance_id,
                    job_id=job_id,
                )
            page_ref = single_page_ref(tenant_id=workspace_id, provider=crawl_provider, job_id=job_id)
            if page_ref is not None:
                return page_ref
            _lookup_job_id(job_id)
        raise WebsiteCrawlJobError("Crawl job provider instance is not recorded; crawl the source again")

    def validate_stored_source(self, *, workspace_id: str, source_info: Mapping[str, object]) -> WebsiteJobRef:
        """Validate a persisted website source's identity without fetching or changing it."""
        identity = _read_stored_source_identity(source_info)
        ref = self.stored_job_ref(
            workspace_id=workspace_id,
            provider=identity.provider,
            job_id=identity.job_id,
            provider_instance_id=identity.provider_instance_id,
        )
        self.usable_credential(ref)
        return ref

    def read_source_page(
        self, job_ref: WebsiteJobRef, url: str, *, mode: WebsiteSourceMode, only_main_content: bool
    ) -> CrawledPage | None:
        """Read one page of a knowledge source through the provider instance the source was recorded on.

        Crawl mode returns the job's copy of the page, or None when the job does not contain it. Scrape
        mode reads the page afresh; ``only_main_content`` applies to that fresh read.
        """
        credential = self.usable_credential(job_ref)
        gateway = self._gateways[job_ref.provider]
        traits = job_ref.provider.traits
        if traits.reads_single_page_without_job:
            job_id = job_ref.job_id if mode is WebsiteSourceMode.CRAWL else ""
            return gateway.read_page(credential, job_id, url)
        if mode is WebsiteSourceMode.SCRAPE:
            return gateway.scrape(credential, url, only_main_content=only_main_content)
        if not traits.retains_completed_results:
            return gateway.read_page(credential, job_ref.job_id, url)
        pages = self._jobs.load_retained_results(job_ref)
        if pages is None:
            progress = gateway.get_progress(credential, job_ref.job_id)
            if progress.status != CrawlStatus.COMPLETED:
                raise WebsiteCrawlJobError("Crawl job is not completed")
            pages = progress.pages
            self._jobs.save_retained_results(job_ref, pages)
        return next((page for page in pages if page.source_url == url), None)


@dataclass(frozen=True, slots=True)
class _StoredSourceIdentity:
    """The identity a knowledge document stored for its website source, type-checked but not yet resolved.

    ``provider_instance_id`` is None for sources stored before provider instances were recorded.
    """

    provider: str
    job_id: str
    provider_instance_id: str | None


def _read_stored_source_identity(source_info: Mapping[str, object]) -> _StoredSourceIdentity:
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
        return _StoredSourceIdentity(provider=provider, job_id=job_id, provider_instance_id=None)
    if not isinstance(provider_instance_id, str) or not is_provider_instance_id(provider_instance_id):
        raise WebsiteCrawlJobError("Website source provider instance is invalid")
    return _StoredSourceIdentity(provider=provider, job_id=job_id, provider_instance_id=provider_instance_id)


def _lookup_job_id(job_id: str) -> str:
    """Validate a caller-supplied job identifier used to look a job up; call inside ``domain_rules``."""
    if not job_id:
        raise WebsiteCrawlJobError(_JOB_NOT_FOUND)
    return parse_job_id(job_id)
