"""Use cases that remove crawl records no knowledge document needs any more."""

import datetime
import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, Set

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
            workspace_id=ref.tenant_id, provider=ref.provider, provider_instance_id=ref.provider_instance_id
        ):
            return
        try:
            self._cleanup_expired_receipts(
                workspace_id=ref.tenant_id,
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
        workspace_id: str,
        provider: WebsiteCrawlProvider,
        provider_instance_id: str,
        now: datetime.datetime,
    ) -> None:
        """Delete expired records of jobs that no document references, within one provider instance.

        A job referenced by a document keeps its records beyond the retention window. A reference stored
        without a provider instance protects every matching job, because its instance is ambiguous.
        """
        expired = self._jobs.list_receipts_created_before(
            workspace_id=workspace_id,
            provider=provider,
            provider_instance_id=provider_instance_id,
            cutoff=now - RECEIPT_RETENTION,
            limit=_CLEANUP_BATCH_SIZE,
        )
        if not expired:
            return
        sources = _sources_by_job(self._references.list_website_source_refs(workspace_id))
        for ref in expired:
            if not _is_referenced(ref, sources):
                self._jobs.delete_job_records(ref)

    def cleanup_dataset(self, workspace_id: str, dataset_id: str) -> None:
        """Delete the crawl records only this dataset references, before its documents are deleted.

        Records are scoped per workspace and provider instance, so another dataset may share a job. A
        source stored without a provider instance cannot identify its records safely and keeps them.
        Storage failures propagate, so the document references survive for a later retry.
        """
        candidates = {
            ref
            for source in self._references.list_website_source_refs(workspace_id, dataset_id=dataset_id)
            if (ref := _recorded_ref(workspace_id, source)) is not None
        }
        if not candidates:
            return
        others = _sources_by_job(
            self._references.list_website_source_refs(workspace_id, excluding_dataset_id=dataset_id)
        )
        for ref in sorted(candidates, key=lambda ref: (ref.provider, ref.job_id, ref.provider_instance_id)):
            if not _is_referenced(ref, others):
                self._jobs.delete_job_records(ref)


type _SourcesByJob = Mapping[tuple[WebsiteCrawlProvider, str], Set[StoredWebsiteSource]]


def _sources_by_job(sources: Iterable[StoredWebsiteSource]) -> _SourcesByJob:
    """Group the distinct stored sources by job, so each job is checked only against its own sources."""
    by_job: defaultdict[tuple[WebsiteCrawlProvider, str], set[StoredWebsiteSource]] = defaultdict(set)
    for source in sources:
        by_job[(source.provider, source.job_id)].add(source)
    return by_job


def _is_referenced(ref: WebsiteJobRef, sources: _SourcesByJob) -> bool:
    return any(source.may_reference(ref) for source in sources.get((ref.provider, ref.job_id), ()))


def _recorded_ref(workspace_id: str, source: StoredWebsiteSource) -> WebsiteJobRef | None:
    """Return the job a stored source identifies, or None when it recorded no provider instance."""
    if source.provider_instance_id is None:
        return None
    return WebsiteJobRef(
        tenant_id=workspace_id,
        provider=source.provider,
        provider_instance_id=source.provider_instance_id,
        job_id=source.job_id,
    )
