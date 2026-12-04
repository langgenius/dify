"""Use cases that remove crawl records no knowledge document needs any more."""

import datetime
import logging

from domain.website_crawl.job_ref import StoredWebsiteSource, WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.website_crawl.contracts import WebsiteCrawlJobStore, WebsiteSourceReferenceQuery

logger = logging.getLogger(__name__)

# A receipt stays usable at least this long after its job started, even when its start marker is lost.
RECEIPT_RETENTION = datetime.timedelta(hours=48)
_CLEANUP_BATCH_SIZE = 100


class WebsiteCrawlRetentionService:
    def __init__(
        self,
        *,
        jobs: WebsiteCrawlJobStore,
        references: WebsiteSourceReferenceQuery,
    ) -> None:
        self._jobs = jobs
        self._references = references

    def cleanup_after_crawl_start(self, ref: WebsiteJobRef, *, now: datetime.datetime) -> None:
        """Opportunistically clean the job's provider instance, at most once per cleanup turn.

        Cleanup is best effort: a failure is logged and never fails the crawl that triggered it.
        """
        if not self._jobs.claim_cleanup_turn(
            tenant_id=ref.tenant_id, provider=ref.provider, provider_instance_id=ref.provider_instance_id
        ):
            return
        try:
            self._cleanup_expired_receipts(
                tenant_id=ref.tenant_id,
                provider=ref.provider,
                provider_instance_id=ref.provider_instance_id,
                now=now,
            )
        except Exception:
            logger.warning(
                "Failed to clean expired website crawl receipts tenant=%s provider=%s instance=%s",
                ref.tenant_id,
                ref.provider,
                ref.provider_instance_id,
                exc_info=True,
            )

    def _cleanup_expired_receipts(
        self,
        *,
        tenant_id: str,
        provider: WebsiteCrawlProvider,
        provider_instance_id: str,
        now: datetime.datetime,
    ) -> None:
        """Delete expired records of jobs that no document references, within one provider instance.

        A job referenced by a document keeps its records beyond the retention window. A reference stored
        without a provider instance protects every matching job, because its instance is ambiguous.
        """
        expired = self._jobs.list_receipts_created_before(
            tenant_id=tenant_id,
            provider=provider,
            provider_instance_id=provider_instance_id,
            cutoff=now - RECEIPT_RETENTION,
            limit=_CLEANUP_BATCH_SIZE,
        )
        if not expired:
            return
        expired_job_ids = {ref.job_id for ref in expired}
        protected_job_ids = {
            source.job_id
            for source in self._references.list_website_source_refs(tenant_id)
            if source.provider is provider
            and source.job_id in expired_job_ids
            and (source.provider_instance_id is None or source.provider_instance_id == provider_instance_id)
        }
        for ref in expired:
            if ref.job_id not in protected_job_ids:
                self._jobs.delete_job_records(ref)

    def cleanup_dataset(self, tenant_id: str, dataset_id: str) -> None:
        """Delete the crawl records only this dataset references, before its documents are deleted.

        Records are scoped per workspace and provider instance, so another dataset may share a job. A
        source stored without a provider instance cannot identify its records safely and keeps them.
        Storage failures propagate, so the document references survive for a later retry.
        """
        candidates = {
            ref
            for source in self._references.list_website_source_refs(tenant_id, dataset_id=dataset_id)
            if (ref := _recorded_ref(tenant_id, source)) is not None
        }
        if not candidates:
            return
        for other in self._references.list_website_source_refs(tenant_id, excluding_dataset_id=dataset_id):
            other_ref = _recorded_ref(tenant_id, other)
            if other_ref is None:
                candidates = {
                    candidate
                    for candidate in candidates
                    if candidate.provider is not other.provider or candidate.job_id != other.job_id
                }
            else:
                candidates.discard(other_ref)
        for ref in sorted(candidates, key=lambda ref: (ref.provider, ref.job_id, ref.provider_instance_id)):
            self._jobs.delete_job_records(ref)


def _recorded_ref(tenant_id: str, source: StoredWebsiteSource) -> WebsiteJobRef | None:
    """Return the job a stored source identifies, or None when it recorded no provider instance."""
    if source.provider_instance_id is None:
        return None
    return WebsiteJobRef(
        tenant_id=tenant_id,
        provider=source.provider,
        provider_instance_id=source.provider_instance_id,
        job_id=source.job_id,
    )
