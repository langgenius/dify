"""The workspace credential a crawl use case works with, and whether it still reaches a job's endpoint."""

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import ProviderCredential, WebsiteCrawlCredentialReader
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, domain_rules

JOB_NOT_FOUND = "Crawl job not found"


class WebsiteProviderAccess:
    """Shared by the crawl use cases; it is not a use case of its own."""

    def __init__(self, *, credentials: WebsiteCrawlCredentialReader) -> None:
        self._credentials = credentials

    def credential_for(self, workspace_id: str, provider: WebsiteCrawlProvider) -> ProviderCredential:
        """Return the workspace's credential for a provider and the endpoint instance it points to.

        Raises ``WebsiteCrawlCredentialError`` when the stored credential cannot be read, and
        ``WebsiteCrawlJobError`` for an unusable endpoint.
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
        credential = self.credential_for(ref.workspace_id, ref.provider)
        if credential.instance_id != ref.provider_instance_id:
            raise WebsiteCrawlJobError("Website provider endpoint has changed")
        if not ref.job_id and not ref.provider.traits.reads_single_page_without_job:
            raise WebsiteCrawlJobError(JOB_NOT_FOUND)
        return credential
