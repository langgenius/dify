"""Identity rules for website crawl jobs.

A crawl job is identified by the workspace that started it, the provider, the provider endpoint the workspace's
credential pointed to (the provider instance), and the provider's job identifier. The same job identifier on a
different endpoint is a different job.
"""

import re
from dataclasses import dataclass

from domain.website_crawl.errors import InvalidCrawlJobIdError, InvalidProviderInstanceError
from domain.website_crawl.provider import WebsiteCrawlProvider, is_provider_instance_id

_JOB_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,255}")


@dataclass(frozen=True, slots=True)
class WebsiteJobRef:
    """Stable ownership and provider-instance identity of one crawl job.

    ``job_id`` is empty only for a Jina Reader single-page source, which has no job.
    """

    workspace_id: str
    provider: WebsiteCrawlProvider
    provider_instance_id: str
    job_id: str

    def __post_init__(self) -> None:
        if not is_provider_instance_id(self.provider_instance_id):
            raise InvalidProviderInstanceError


def parse_job_id(job_id: object) -> str:
    """Return a provider job identifier that is safe to record, or raise ``InvalidCrawlJobIdError``."""
    if not isinstance(job_id, str) or _JOB_ID_PATTERN.fullmatch(job_id) is None:
        raise InvalidCrawlJobIdError
    return job_id


def single_page_ref(*, workspace_id: str, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef | None:
    """Return the identity of a job-less single-page source, or None when the source has a job.

    Providers that read one page without creating a job have one fixed endpoint.
    """
    if provider.traits.reads_single_page_without_job and not job_id:
        return WebsiteJobRef(
            workspace_id=workspace_id,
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
