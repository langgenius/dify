"""Use cases over existing crawl jobs: claiming them, validating stored sources, and reading their pages.

Knowledge document creation, indexing, extraction, and website re-sync call these with an explicit
workspace. Expected failures are raised as ``WebsiteCrawlError`` subtypes: rule violations, an unreadable
credential, and whatever the gateways and the job store report through their ports.
"""

import datetime
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager

from domain.website_crawl.errors import (
    InvalidCrawlProviderError,
    StoredWebsiteSourceError,
    WebsiteCrawlDomainError,
)
from domain.website_crawl.job_ref import (
    ClaimDecision,
    WebsiteJobRef,
    decide_claim,
    parse_lookup_job_id,
    parse_stored_source_identity,
    require_usable_ref,
    resolve_stored_ref_without_instance,
    single_page_ref,
)
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id, parse_provider
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    ProviderCredential,
    WebsiteCrawlCredentialReader,
    WebsiteCrawlGateway,
    WebsiteCrawlJobStore,
    WebsiteJobSelection,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlInputError,
    WebsiteCrawlJobError,
)


@contextmanager
def domain_rules() -> Generator[None]:
    """Translate crawl rule violations into the slice's application errors, keeping their messages."""
    try:
        yield
    except InvalidCrawlProviderError as error:
        raise WebsiteCrawlInputError(str(error)) from error
    except WebsiteCrawlDomainError as error:
        raise WebsiteCrawlJobError(str(error)) from error


def stored_job_ref(*, tenant_id: str, provider: str, provider_instance_id: str, job_id: str) -> WebsiteJobRef:
    """Rebuild the job reference a persisted source recorded, without checking that it is still usable.

    Raises ``WebsiteCrawlError`` subtypes when the provider or the provider instance is not a valid identity.
    """
    with domain_rules():
        return WebsiteJobRef(
            tenant_id=tenant_id,
            provider=parse_provider(provider),
            provider_instance_id=provider_instance_id,
            job_id=job_id,
        )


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

    def credential_for(self, tenant_id: str, provider: WebsiteCrawlProvider) -> ProviderCredential:
        """Return the workspace's credential for a provider and the endpoint instance it points to.

        Raises ``WebsiteCrawlCredentialError`` when the stored credential cannot be read or refreshed.
        """
        try:
            stored = self._credentials.get_datasource_credentials(
                tenant_id=tenant_id, provider=provider.value, plugin_id=provider.plugin_id
            )
        except ValueError as error:
            raise WebsiteCrawlCredentialError(str(error)) from error
        base_url = _optional_text(stored.get("base_url"))
        with domain_rules():
            instance_id = provider.instance_id(base_url)
        return ProviderCredential(
            provider=provider,
            api_key=_optional_text(stored.get(provider.credential_key)),
            base_url=base_url,
            instance_id=instance_id,
        )

    def usable_credential(self, ref: WebsiteJobRef) -> ProviderCredential:
        """Return the workspace's credential if it still reaches the endpoint the job was recorded on."""
        credential = self.credential_for(ref.tenant_id, ref.provider)
        with domain_rules():
            require_usable_ref(ref, current_instance_id=credential.instance_id)
        return credential

    def resolve_job_ref(self, *, tenant_id: str, selection: WebsiteJobSelection) -> WebsiteJobRef:
        """Claim a selected job for a workspace.

        The claim holds when the workspace recorded the job, or when the provider confirms the job through
        the workspace's own credential; that confirmation is then recorded.
        """
        with domain_rules():
            provider = parse_provider(selection.provider)
            page_ref = single_page_ref(tenant_id=tenant_id, provider=provider, job_id=selection.job_id)
            if page_ref is not None:
                return page_ref
            job_id = parse_lookup_job_id(selection.job_id)
            credential = self.credential_for(tenant_id, provider)
            ref = WebsiteJobRef(
                tenant_id=tenant_id,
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

    def resolve_stored_job_ref(self, *, tenant_id: str, provider: str, job_id: str) -> WebsiteJobRef:
        """Resolve a persisted source that recorded no provider instance; only job-less sources resolve."""
        with domain_rules():
            return resolve_stored_ref_without_instance(tenant_id=tenant_id, provider=provider, job_id=job_id)

    def validate_stored_source(self, *, tenant_id: str, source_info: Mapping[str, object]) -> WebsiteJobRef:
        """Validate a persisted website source's identity without fetching or changing it."""
        with domain_rules():
            identity = parse_stored_source_identity(source_info)
            if identity.provider_instance_id is None:
                ref = resolve_stored_ref_without_instance(
                    tenant_id=tenant_id, provider=identity.provider, job_id=identity.job_id
                )
            elif not is_provider_instance_id(identity.provider_instance_id):
                raise StoredWebsiteSourceError("Website source provider instance is invalid")
            else:
                ref = stored_job_ref(
                    tenant_id=tenant_id,
                    provider=identity.provider,
                    provider_instance_id=identity.provider_instance_id,
                    job_id=identity.job_id,
                )
        self.usable_credential(ref)
        return ref

    def read_crawled_page(self, job_ref: WebsiteJobRef, url: str, *, use_job: bool = True) -> CrawledPage | None:
        """Read one crawled page through the provider instance the job was recorded on.

        ``use_job=False`` reads the page itself instead of the job's copy. Returns None when the job does
        not contain the page.
        """
        credential = self.usable_credential(job_ref)
        if not job_ref.provider.retains_completed_results:
            job_id = job_ref.job_id if use_job else ""
            return self._gateways[job_ref.provider].read_page(credential, job_id, url)
        pages = self._jobs.load_retained_results(job_ref)
        if pages is None:
            progress = self._gateways[job_ref.provider].get_progress(credential, job_ref.job_id)
            if progress.status != "completed":
                raise WebsiteCrawlJobError("Crawl job is not completed")
            pages = progress.pages
            self._jobs.save_retained_results(job_ref, pages)
        return next((page for page in pages if page.source_url == url), None)

    def scrape_page(self, job_ref: WebsiteJobRef, url: str, *, only_main_content: bool) -> CrawledPage:
        """Scrape one page afresh through the provider instance that owns the persisted source."""
        credential = self.usable_credential(job_ref)
        return self._gateways[job_ref.provider].scrape(credential, url, only_main_content=only_main_content)


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None
