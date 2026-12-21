"""Coordinate upgrade admission, immutable snapshots and dispatch without holding a session."""

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from services.knowledge.dataset_access import DatasetAccess
from services.knowledge.datasets.contracts import DatasetVisibility
from services.knowledge.entities.datasets import DatasetDetailRecord
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.upgrades.contracts import (
    ACTIVE_JOB_STATUSES,
    KnowledgeFSUpgradeModelPreferences,
    KnowledgeFSUpgradeModelRecommendationsResponse,
    KnowledgeFSUpgradeModelsPayload,
    KnowledgeFSUpgradeResolvedModels,
    UpgradeDiscovery,
    UpgradeJob,
)
from services.knowledge.upgrades.errors import KnowledgeFSUpgradeConflictError, KnowledgeFSUpgradeUnavailableError

logger = logging.getLogger(__name__)

_RECOVERABLE_STATUSES = (
    KnowledgeFSUpgradeJobStatus.QUEUED,
    KnowledgeFSUpgradeJobStatus.RUNNING,
    KnowledgeFSUpgradeJobStatus.FAILED,
)


def upgrade_discovery_response(
    job: UpgradeJob | None,
    *,
    feature_enabled: bool,
    dataset_provider: str,
) -> UpgradeDiscovery:
    if not feature_enabled:
        return UpgradeDiscovery(
            job=job,
            can_upgrade=False,
            can_retry=False,
            block_reason="feature_disabled",
        )
    if dataset_provider == "external":
        return UpgradeDiscovery(
            job=job,
            can_upgrade=False,
            can_retry=False,
            block_reason="unsupported_dataset_provider",
        )
    if job is None:
        return UpgradeDiscovery(can_upgrade=True, can_retry=False)
    if job.status in ACTIVE_JOB_STATUSES:
        return UpgradeDiscovery(
            job=job,
            can_upgrade=False,
            can_retry=False,
            block_reason="upgrade_in_progress",
        )
    if job.status is KnowledgeFSUpgradeJobStatus.FAILED:
        return UpgradeDiscovery(
            job=job,
            can_upgrade=True,
            can_retry=True,
            block_reason="retry_required",
        )
    return UpgradeDiscovery(
        job=job,
        can_upgrade=True,
        can_retry=False,
    )


class UpgradeStore(Protocol):
    """Each operation owns one workspace-scoped read or transaction.

    Creation locks the source dataset and verifies both active jobs and the unique
    workspace idempotency key. Replay with different choices raises a conflict.
    Retry locks the job and never steals a live claim. Missing owners raise not found.
    """

    def get_latest(self, *, tenant_id: str, dataset_id: str) -> UpgradeJob | None: ...
    def get(self, *, tenant_id: str, dataset_id: str, job_id: str) -> UpgradeJob: ...
    def get_by_idempotency_key(
        self, *, tenant_id: str, dataset_id: str, idempotency_key: str, models: KnowledgeFSUpgradeModelsPayload | None
    ) -> UpgradeJob | None: ...
    def list_by_statuses(
        self, *, tenant_id: str, statuses: tuple[KnowledgeFSUpgradeJobStatus, ...]
    ) -> list[UpgradeJob]: ...
    def create(
        self,
        *,
        tenant_id: str,
        dataset_id: str,
        requested_by_account_id: str,
        idempotency_key: str,
        models: KnowledgeFSUpgradeResolvedModels,
    ) -> UpgradeJob:
        """Serialize starts by dataset and enforce tenant-wide key uniqueness.

        Replay the same request, or raise KnowledgeFSUpgradeConflictError for a different dataset or models.
        """
        ...

    def retry(self, *, tenant_id: str, dataset_id: str, job_id: str) -> UpgradeJob: ...
    def recover_stalled_jobs(self) -> list[tuple[str, str]]: ...


class UpgradeModels(Protocol):
    def recommend(
        self, preferences: KnowledgeFSUpgradeModelPreferences
    ) -> KnowledgeFSUpgradeModelRecommendationsResponse: ...
    def validate(self, models: KnowledgeFSUpgradeModelsPayload) -> KnowledgeFSUpgradeResolvedModels: ...
    def resolve_recommendations(
        self, preferences: KnowledgeFSUpgradeModelPreferences
    ) -> KnowledgeFSUpgradeResolvedModels: ...


class UpgradeVisibility(Protocol):
    def visible_upgrade_ids(
        self,
        *,
        workspace_id: str,
        actor_id: str,
        dataset_ids: Sequence[str],
        accessible_ids: list[str] | None,
        include_own: bool,
        rbac_enabled: bool,
    ) -> set[str]: ...


class KnowledgeUpgradeDatasets(Protocol):
    def visibility(self, context: RequestContext) -> DatasetVisibility: ...

    def get_dataset(self, context: RequestContext, ref: DatasetRef) -> DatasetDetailRecord: ...

    def get_upgrade_model_preferences(self, ref: DatasetRef) -> tuple[str, KnowledgeFSUpgradeModelPreferences]:
        """Return models within ``ref``'s scope or fail when its dataset is absent."""
        ...


class KnowledgeUpgradeApplicationService:
    def __init__(
        self,
        *,
        snapshots: UpgradeStore,
        visibility: UpgradeVisibility,
        resolve_models: Callable[[str], UpgradeModels],
        dataset_access: DatasetAccess,
        datasets: KnowledgeUpgradeDatasets,
        rbac_enabled: bool,
        feature_enabled: Callable[[], bool],
        enqueue: Callable[[str, str], None],
    ) -> None:
        self._snapshots = snapshots
        self._resolve_models = resolve_models
        self._visibility = visibility
        self._dataset_access = dataset_access
        self._datasets = datasets
        self._rbac_enabled = rbac_enabled
        self._feature_enabled = feature_enabled
        self.enqueue = enqueue

    def recover_stalled_jobs(self) -> list[tuple[str, str]]:
        """Release expired worker claims and return tenant/job pairs ready to dispatch."""
        return self._snapshots.recover_stalled_jobs()

    def list_recoverable_jobs(self, context: RequestContext) -> list[UpgradeJob]:
        workspace_id = context.active_workspace_id
        jobs = self._snapshots.list_by_statuses(tenant_id=workspace_id, statuses=_RECOVERABLE_STATUSES)
        dataset_ids = list(dict.fromkeys(job.old_dataset_id for job in jobs))
        if not dataset_ids:
            return []
        accessible_ids, include_own = self._datasets.visibility(context).list_scope(rbac_enabled=self._rbac_enabled)
        allowed_ids: set[str] = set()
        for offset in range(0, len(dataset_ids), 100):
            allowed_ids.update(
                self._visibility.visible_upgrade_ids(
                    workspace_id=workspace_id,
                    actor_id=context.account_id,
                    dataset_ids=dataset_ids[offset : offset + 100],
                    accessible_ids=accessible_ids,
                    include_own=include_own,
                    rbac_enabled=self._rbac_enabled,
                )
            )
        if context.resource_dataset_ids is not None:
            allowed_ids.intersection_update(context.resource_dataset_ids)
        return [job for job in jobs if job.old_dataset_id in allowed_ids]

    def discovery(self, context: RequestContext, *, dataset_id: str) -> UpgradeDiscovery:
        """Return eligibility and recommendations for an admitted dataset.

        The context must identify the dataset's workspace and an authorized account.
        Ineligible datasets return ``models=None`` without model-provider I/O. Read,
        access, and provider-discovery failures propagate without changing state.
        """
        dataset = self._dataset_access.require_accessible(context, dataset_id)
        details = self._datasets.get_dataset(context, DatasetRef(dataset.workspace_id, dataset.id))
        job = self._snapshots.get_latest(tenant_id=dataset.workspace_id, dataset_id=dataset.id)
        eligibility = upgrade_discovery_response(
            job,
            feature_enabled=self._feature_enabled(),
            dataset_provider=str(details["provider"]),
        )
        recommendations = None
        if eligibility.can_upgrade:
            _, preferences = self._datasets.get_upgrade_model_preferences(DatasetRef(dataset.workspace_id, dataset.id))
            recommendations = self._resolve_models(dataset.workspace_id).recommend(preferences)
        return eligibility.model_copy(update={"models": recommendations})

    def start(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        idempotency_key: str,
        models: KnowledgeFSUpgradeModelsPayload | None = None,
    ) -> UpgradeJob:
        """Validate models, persist one workspace-scoped snapshot, and enqueue it.

        The context must admit ``dataset_id`` and the feature must be enabled.
        Replaying an idempotency key returns its job only when the dataset and any
        supplied model choices match. Invalid models, conflicts, inaccessible or
        external datasets, and persistence failures create and enqueue no new job.
        """
        if not self._feature_enabled():
            raise KnowledgeFSUpgradeUnavailableError()
        dataset = self._dataset_access.require_accessible(context, dataset_id)
        snapshots = self._snapshots
        idempotent = snapshots.get_by_idempotency_key(
            tenant_id=dataset.workspace_id, dataset_id=dataset.id, idempotency_key=idempotency_key, models=models
        )
        if idempotent is not None:
            self.enqueue(dataset.workspace_id, idempotent.id)
            return idempotent
        provider, preferences = self._datasets.get_upgrade_model_preferences(
            DatasetRef(dataset.workspace_id, dataset.id)
        )
        if provider == "external":
            raise KnowledgeFSUpgradeConflictError("External-provider Datasets cannot be upgraded")
        resolver = self._resolve_models(dataset.workspace_id)
        resolved_models = (
            resolver.validate(models) if models is not None else resolver.resolve_recommendations(preferences)
        )
        job = snapshots.create(
            tenant_id=dataset.workspace_id,
            dataset_id=dataset.id,
            requested_by_account_id=context.account_id,
            idempotency_key=idempotency_key,
            models=resolved_models,
        )
        self.enqueue(dataset.workspace_id, job.id)
        return job

    def get_job(self, context: RequestContext, *, dataset_id: str, job_id: str) -> UpgradeJob:
        dataset = self._dataset_access.require_accessible(context, dataset_id)
        return self._snapshots.get(tenant_id=dataset.workspace_id, dataset_id=dataset.id, job_id=job_id)

    def retry(self, context: RequestContext, *, dataset_id: str, job_id: str) -> UpgradeJob:
        if not self._feature_enabled():
            raise KnowledgeFSUpgradeUnavailableError()
        dataset = self._dataset_access.require_accessible(context, dataset_id)
        snapshots = self._snapshots
        job = snapshots.retry(tenant_id=dataset.workspace_id, dataset_id=dataset.id, job_id=job_id)
        self.enqueue(dataset.workspace_id, job.id)
        return job


class UpgradeFileCleanup(Protocol):
    def pending_cleanup(self, *, limit: int, now: datetime) -> list[str]: ...
    def cleanup_file(self, upload_file_id: str, now: datetime) -> bool: ...
    def defer_cleanup(self, upload_file_id: str, retry_at: datetime) -> None: ...


def cleanup_deferred_upgrade_files(store: UpgradeFileCleanup, *, limit: int = 100, now: datetime | None = None) -> int:
    """Count committed file removals. The shared file reclaimer handles blob deletion."""
    now = now or naive_utc_now()
    cleaned = 0
    for file_id in store.pending_cleanup(limit=limit, now=now):
        try:
            if store.cleanup_file(file_id, now):
                cleaned += 1
        except Exception:
            logger.exception("Unable to clean deferred upgrade file %s", file_id)
            try:
                # Requeue behind the current backlog, including when the batch limit is one.
                store.defer_cleanup(file_id, now + timedelta(minutes=1))
            except Exception:
                logger.exception("Unable to defer cleanup of upgrade file %s", file_id)
    return cleaned
