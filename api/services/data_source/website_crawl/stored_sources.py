"""Use case: rebuild and validate the crawl job identity a knowledge document stored for its source.

Indexing and website re-sync start from a persisted source, not from a caller's selection, so nothing is
claimed here: the stored identity is trusted, and only checked for being complete and still reachable.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from domain.website_crawl.job_ref import WebsiteJobRef, parse_job_id, single_page_ref
from domain.website_crawl.provider import is_provider_instance_id, parse_provider
from services.data_source.website_crawl.access import JOB_NOT_FOUND, WebsiteProviderAccess
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, domain_rules


class WebsiteStoredSourceService:
    def __init__(self, *, access: WebsiteProviderAccess) -> None:
        self._access = access

    def stored_job_ref(
        self, *, workspace_id: str, provider: str, job_id: str, provider_instance_id: str | None
    ) -> WebsiteJobRef:
        """Rebuild the job reference a persisted source recorded, without checking that it is still usable.

        A source that recorded no provider instance resolves only when it has no job. For any other
        source, access to the job through the currently configured endpoint cannot prove the source was
        not created on another endpoint, so this fails closed instead of reinterpreting its identity.
        Raises ``WebsiteCrawlRejectedError`` subtypes.
        """
        with domain_rules():
            crawl_provider = parse_provider(provider)
            if provider_instance_id is not None:
                return WebsiteJobRef(
                    workspace_id=workspace_id,
                    provider=crawl_provider,
                    provider_instance_id=provider_instance_id,
                    job_id=job_id,
                )
            page_ref = single_page_ref(workspace_id=workspace_id, provider=crawl_provider, job_id=job_id)
            if page_ref is not None:
                return page_ref
            if not job_id:
                raise WebsiteCrawlJobError(JOB_NOT_FOUND)
            parse_job_id(job_id)
        raise WebsiteCrawlJobError("Crawl job provider instance is not recorded; crawl the source again")

    def validate_stored_source(self, *, workspace_id: str, source_info: Mapping[str, object]) -> WebsiteJobRef:
        """Validate a persisted website source's identity without fetching or changing it.

        Raises ``WebsiteCrawlError`` subtypes; reading the workspace's credential is the only outside call.
        """
        identity = _read_stored_source_identity(source_info)
        ref = self.stored_job_ref(
            workspace_id=workspace_id,
            provider=identity.provider,
            job_id=identity.job_id,
            provider_instance_id=identity.provider_instance_id,
        )
        self._access.usable_credential(ref)
        return ref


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
