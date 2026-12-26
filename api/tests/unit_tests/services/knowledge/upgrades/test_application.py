from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from unittest.mock import create_autospec

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
from machinery.context import RequestContext
from models.knowledge_fs import KnowledgeFSUpgradeJob
from repositories.knowledge.upgrades.upgrade_repository import SQLAlchemyUpgradeRepository
from services.knowledge.dataset_access import AccessibleDataset, DatasetAccess, DatasetAccessDeniedError
from services.knowledge.datasets.contracts import DatasetVisibility
from services.knowledge.entities.datasets import DatasetDetailRecord
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.upgrades.application import KnowledgeUpgradeApplicationService, UpgradeModels, UpgradeStore
from services.knowledge.upgrades.contracts import (
    KnowledgeFSUpgradeModelChoice,
    KnowledgeFSUpgradeModelIssueResponse,
    KnowledgeFSUpgradeModelPreferences,
    KnowledgeFSUpgradeModelRecommendationResponse,
    KnowledgeFSUpgradeModelRecommendationsResponse,
    KnowledgeFSUpgradeModelsPayload,
    KnowledgeFSUpgradeResolvedModels,
    UpgradeJob,
    source_snapshot_adapter,
)
from services.knowledge.upgrades.errors import (
    KnowledgeFSUpgradeConflictError,
    KnowledgeFSUpgradeModelsUnavailableError,
    KnowledgeFSUpgradeNotFoundError,
    KnowledgeFSUpgradeUnavailableError,
)
from services.knowledge_fs.model_intent import KnowledgeFSModelIntent
from tests.helpers.unit.services.knowledge_fs_services_a_fakes import upgrade_job

CONTEXT = RequestContext("request", None, "account-1", "tenant-1")


def test_upgrade_rejects_invalid_website_selection_before_dispatch() -> None:
    with pytest.raises(ValidationError, match="source_url"):
        source_snapshot_adapter.validate_python(
            {
                "kind": "website_crawl",
                "name": "site",
                "root_url": "https://example.com",
                "selection": [{"source_url": 123, "title": True}],
            }
        )


def _grant_access(_context: RequestContext, dataset_id: str) -> AccessibleDataset:
    return AccessibleDataset(dataset_id, "tenant-1")


@dataclass
class FakeDatasetAccess:
    decide: Callable[[RequestContext, str], AccessibleDataset] = _grant_access
    requested: list[str] = field(default_factory=list)

    def require_accessible(self, context: RequestContext, dataset_id: str) -> AccessibleDataset:
        self.requested.append(dataset_id)
        return self.decide(context, dataset_id)


@dataclass
class FakeDatasets:
    visible_ids: tuple[str, ...] = ()
    provider: str = "vendor"
    preferences: KnowledgeFSUpgradeModelPreferences = field(
        default_factory=lambda: KnowledgeFSUpgradeModelPreferences(embedding=None, rerank=None, defaults={})
    )
    batches: list[tuple[str, ...]] = field(default_factory=list)

    def visibility(self, context: RequestContext) -> DatasetVisibility:
        assert context == CONTEXT
        return DatasetVisibility()

    def visible_upgrade_ids(
        self,
        *,
        workspace_id: str,
        actor_id: str,
        dataset_ids: Sequence[str],
        accessible_ids: list[str] | None,
        include_own: bool,
        rbac_enabled: bool,
    ) -> set[str]:
        assert (workspace_id, actor_id) == ("tenant-1", "account-1")
        assert accessible_ids is None
        assert not include_own
        assert not rbac_enabled
        self.batches.append(tuple(dataset_ids))
        return set(self.visible_ids).intersection(dataset_ids)

    def get_dataset(self, context: RequestContext, ref: DatasetRef) -> DatasetDetailRecord:
        del context
        return _dataset_record(ref.dataset_id, provider=self.provider)

    def get_upgrade_model_preferences(self, ref: DatasetRef) -> tuple[str, KnowledgeFSUpgradeModelPreferences]:
        assert ref.tenant_id == "tenant-1"
        return self.provider, self.preferences


@dataclass
class FakeEnqueue:
    calls: list[tuple[str, str]] = field(default_factory=list)

    def __call__(self, tenant_id: str, job_id: str) -> None:
        self.calls.append((tenant_id, job_id))


def _progress(i: int = 1) -> UpgradeJob:
    return UpgradeJob(
        id=f"job-{i}",
        old_dataset_id=f"dataset-{i}",
        status=KnowledgeFSUpgradeJobStatus.QUEUED,
        stage=KnowledgeFSUpgradeStage.VALIDATING,
        snapshot_at=datetime(2026, 1, 1, tzinfo=UTC),
        total_documents=0,
        completed_documents=0,
        total_sources=0,
        completed_sources=0,
    )


def _dataset_record(dataset_id: str, *, provider: str = "vendor") -> DatasetDetailRecord:
    return DatasetDetailRecord(
        id=dataset_id,
        name=dataset_id,
        description=None,
        provider=provider,
        permission="only_me",
        data_source_type=None,
        indexing_technique="high_quality",
        keyword_number=None,
        app_count=0,
        document_count=0,
        word_count=0,
        created_by="account-1",
        author_name=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_by=None,
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        embedding_model=None,
        embedding_model_provider=None,
        embedding_available=True,
        retrieval_model_dict={},
        summary_index_setting=None,
        tags=[],
        doc_form=None,
        external_knowledge_info=None,
        external_retrieval_model=None,
        doc_metadata=[],
        built_in_field_enabled=False,
        pipeline_id=None,
        runtime_mode="general",
        chunk_structure=None,
        icon_info=None,
        is_published=False,
        total_documents=0,
        total_available_documents=0,
        enable_api=False,
        is_multimodal=False,
        permission_keys=[],
        maintainer=None,
    )


def _service(
    *,
    snapshots: UpgradeStore | None = None,
    resolver: UpgradeModels | None = None,
    feature_enabled: bool = True,
    access: FakeDatasetAccess | None = None,
    datasets: FakeDatasets | None = None,
    enqueue: FakeEnqueue | None = None,
) -> KnowledgeUpgradeApplicationService:
    access_fake = access or FakeDatasetAccess()
    access_port = create_autospec(DatasetAccess, instance=True, spec_set=True)
    access_port.require_accessible.side_effect = access_fake.require_accessible
    return KnowledgeUpgradeApplicationService(
        snapshots=snapshots or create_autospec(UpgradeStore, instance=True, spec_set=True),
        visibility=datasets or FakeDatasets(),
        resolve_models=lambda _tenant_id: resolver or create_autospec(UpgradeModels, instance=True, spec_set=True),
        dataset_access=access_port,
        datasets=datasets or FakeDatasets(),
        rbac_enabled=False,
        feature_enabled=lambda: feature_enabled,
        enqueue=enqueue or FakeEnqueue(),
    )


def test_discovery_includes_recommendations_only_for_eligible_datasets() -> None:
    selection = KnowledgeFSUpgradeModelChoice(provider="default-provider", model="default-model")
    recommendation = KnowledgeFSUpgradeModelRecommendationResponse(
        value=selection, source="workspace_default", available=True
    )
    recommendations = KnowledgeFSUpgradeModelRecommendationsResponse(
        embedding=recommendation, rerank=recommendation, reasoning=recommendation
    )
    datasets = FakeDatasets()
    resolver = create_autospec(UpgradeModels, instance=True, spec_set=True)
    snapshots = create_autospec(UpgradeStore, instance=True, spec_set=True)
    snapshots.get_latest.return_value = None
    resolver.recommend.return_value = recommendations
    service = _service(datasets=datasets, snapshots=snapshots, resolver=resolver)
    available = service.discovery(CONTEXT, dataset_id="dataset-1")
    assert available.can_upgrade
    assert available.models == recommendations
    datasets.provider = "external"
    blocked = service.discovery(CONTEXT, dataset_id="dataset-1")
    assert not blocked.can_upgrade
    assert blocked.models is None
    resolver.recommend.assert_called_once_with(datasets.preferences)


def test_start_rejects_reusing_an_idempotency_key_for_a_different_model_selection(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    enqueue = FakeEnqueue()
    snapshots = SQLAlchemyUpgradeRepository(sqlite_session_factory)
    service = _service(enqueue=enqueue, snapshots=snapshots)
    with sqlite_session_factory.begin() as session:
        job = upgrade_job(job_id="job-1", old_dataset_id="dataset-1")
        session.add(job)
    choices = KnowledgeFSUpgradeModelsPayload(
        embedding=KnowledgeFSUpgradeModelChoice(provider="langgenius/openai/openai", model="embedding"),
        rerank=KnowledgeFSUpgradeModelChoice(provider="langgenius/cohere/cohere", model="rerank"),
        reasoning=KnowledgeFSUpgradeModelChoice(provider="langgenius/openai/openai", model="reasoning"),
    )

    with pytest.raises(KnowledgeFSUpgradeConflictError, match="model selection"):
        service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-job-1", models=choices)
    with pytest.raises(KnowledgeFSUpgradeConflictError):
        service.start(CONTEXT, dataset_id="dataset-2", idempotency_key="upgrade-job-1")
    assert enqueue.calls == []
    replay = service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-job-1")
    assert replay.id == "job-1"
    assert enqueue.calls == [("tenant-1", "job-1")]


def test_start_is_unavailable_when_knowledge_fs_is_disabled() -> None:
    access = FakeDatasetAccess()
    service = _service(feature_enabled=False, access=access)

    with pytest.raises(KnowledgeFSUpgradeUnavailableError):
        service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-request-1")
    assert access.requested == []


def test_retry_is_unavailable_when_knowledge_fs_is_disabled() -> None:
    access = FakeDatasetAccess()
    enqueue = FakeEnqueue()
    service = _service(feature_enabled=False, access=access, enqueue=enqueue)

    with pytest.raises(KnowledgeFSUpgradeUnavailableError):
        service.retry(CONTEXT, dataset_id="dataset-1", job_id="job-1")

    assert access.requested == []
    assert enqueue.calls == []


def test_start_snapshots_and_enqueues_without_remote_work() -> None:
    enqueue = FakeEnqueue()
    snapshots = create_autospec(UpgradeStore, instance=True, spec_set=True)
    snapshots.get_by_idempotency_key.return_value = None
    snapshots.create.return_value = _progress()
    resolver = create_autospec(UpgradeModels, instance=True, spec_set=True)
    service = _service(enqueue=enqueue, snapshots=snapshots, resolver=resolver)
    model_intent = KnowledgeFSModelIntent(plugin_id="langgenius/openai", provider="openai", model="chosen")
    resolved = KnowledgeFSUpgradeResolvedModels(embedding=model_intent, rerank=model_intent, reasoning=model_intent)

    resolver.resolve_recommendations.return_value = resolved
    job = service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-request-1")
    assert job.id == "job-1"
    snapshots.create.assert_called_once_with(
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        requested_by_account_id="account-1",
        idempotency_key="upgrade-request-1",
        models=resolved,
    )
    assert enqueue.calls == [("tenant-1", "job-1")]


def test_start_rejects_unavailable_models_before_snapshot_or_enqueue() -> None:
    enqueue = FakeEnqueue()
    snapshots = create_autospec(UpgradeStore, instance=True, spec_set=True)
    snapshots.get_by_idempotency_key.return_value = None
    resolver = create_autospec(UpgradeModels, instance=True, spec_set=True)
    service = _service(enqueue=enqueue, snapshots=snapshots, resolver=resolver)
    choices = KnowledgeFSUpgradeModelsPayload(
        embedding=KnowledgeFSUpgradeModelChoice(provider="openai", model="missing-embedding"),
        rerank=KnowledgeFSUpgradeModelChoice(provider="cohere", model="rerank"),
        reasoning=KnowledgeFSUpgradeModelChoice(provider="anthropic", model="reasoning"),
    )
    issue = KnowledgeFSUpgradeModelIssueResponse(
        field="embedding", reason="not_found", provider="openai", model="missing-embedding"
    )

    resolver.validate.side_effect = KnowledgeFSUpgradeModelsUnavailableError([issue])
    with pytest.raises(KnowledgeFSUpgradeModelsUnavailableError):
        service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-request-1", models=choices)
    snapshots.create.assert_not_called()
    assert enqueue.calls == []


def test_start_rejects_an_inaccessible_dataset() -> None:
    def deny(_context: RequestContext, _dataset_id: str) -> AccessibleDataset:
        raise DatasetAccessDeniedError()

    service = _service(access=FakeDatasetAccess(decide=deny))

    with pytest.raises(DatasetAccessDeniedError):
        service.start(CONTEXT, dataset_id="dataset-1", idempotency_key="upgrade-request-1")


def test_retry_rejects_a_job_from_another_dataset_without_committing_changes(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    enqueue = FakeEnqueue()
    job = upgrade_job(job_id="job-1", old_dataset_id="dataset-2")
    job.status = KnowledgeFSUpgradeJobStatus.FAILED
    job.last_error_code = "original_failure"
    job.celery_task_id = "original-task"
    with sqlite_session_factory.begin() as session:
        session.add(job)
    snapshots = SQLAlchemyUpgradeRepository(sqlite_session_factory)

    service = _service(snapshots=snapshots, enqueue=enqueue)
    with pytest.raises(KnowledgeFSUpgradeNotFoundError, match="Upgrade job was not found"):
        service.retry(CONTEXT, dataset_id="dataset-1", job_id="job-1")

    with sqlite_session_factory() as session:
        persisted = session.get(KnowledgeFSUpgradeJob, "job-1")
        assert persisted is not None
        assert persisted.status is KnowledgeFSUpgradeJobStatus.FAILED
        assert persisted.last_error_code == "original_failure"
        assert persisted.celery_task_id == "original-task"
    assert enqueue.calls == []


def test_list_recoverable_jobs_returns_only_accessible_dataset_jobs() -> None:
    datasets = FakeDatasets(visible_ids=("dataset-1", "dataset-101"))
    snapshots = create_autospec(UpgradeStore, instance=True, spec_set=True)
    snapshots.list_by_statuses.return_value = [_progress(i) for i in range(1, 102)]
    service = _service(datasets=datasets, snapshots=snapshots)
    jobs = service.list_recoverable_jobs(CONTEXT)
    assert [job.id for job in jobs] == ["job-1", "job-101"]
    assert [len(batch) for batch in datasets.batches] == [100, 1]
    snapshots.list_by_statuses.assert_called_once_with(
        tenant_id="tenant-1",
        statuses=(
            KnowledgeFSUpgradeJobStatus.QUEUED,
            KnowledgeFSUpgradeJobStatus.RUNNING,
            KnowledgeFSUpgradeJobStatus.FAILED,
        ),
    )
