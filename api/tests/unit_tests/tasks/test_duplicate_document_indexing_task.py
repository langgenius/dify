"""Duplicate-indexing task tests for the established tenant queue contract and summary regeneration."""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import override
from unittest.mock import MagicMock, create_autospec, patch
from uuid import uuid4

import pytest
from celery import Task
from sqlalchemy import Connection, Engine, delete, select
from sqlalchemy.orm import Session

import tasks.duplicate_document_indexing_task as task_module
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from enums import DeploymentEdition
from models.dataset import Dataset, Document, DocumentSegment, DocumentSegmentSummary
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SummaryStatus
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.adapters.execution import build_document_indexing_service
from services.knowledge.indexing.errors import DocumentIsPausedError
from services.knowledge.indexing.locks import (
    KnowledgeIndexingLease,
    KnowledgeIndexingLeaseLostError,
    KnowledgeIndexingLockBusyError,
    document_index_lock_name,
)
from tasks.duplicate_document_indexing_task import (
    _duplicate_document_indexing_task,
    _duplicate_document_indexing_task_with_tenant_queue,
    normal_duplicate_document_indexing_task,
    priority_duplicate_document_indexing_task,
)
from tasks.generate_summary_index_task import generate_summary_index_task
from tests.helpers.unit.config_override import apply_config_overrides


@dataclass
class _DuplicateQueueStub:
    pending: list[dict[str, object]]
    pull_counts: list[int] = field(default_factory=list)
    waiting_marks: int = 0
    deleted: bool = False

    def pull_tasks(self, *, count: int) -> list[dict[str, object]]:
        self.pull_counts.append(count)
        return self.pending

    def set_task_waiting_time(self) -> None:
        self.waiting_marks += 1

    def delete_task_key(self) -> None:
        self.deleted = True


@dataclass
class _DuplicateQueueFactory:
    queue: _DuplicateQueueStub
    calls: list[tuple[str, str]] = field(default_factory=list)

    def __call__(self, tenant_id: str, queue_name: str) -> _DuplicateQueueStub:
        self.calls.append((tenant_id, queue_name))
        return self.queue


@dataclass
class _DelayedTaskStub:
    calls: list[dict[str, object]] = field(default_factory=list)

    def __call__(self, tenant_id: str, dataset_id: str, document_ids: Sequence[str]) -> None:
        del tenant_id, dataset_id, document_ids
        raise AssertionError("queue handoff must use delay instead of calling the task directly")

    def delay(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


@dataclass
class _IndexingServiceStub:
    calls: list[list[DocumentRef]] = field(default_factory=list)
    lease_keys: list[set[str]] = field(default_factory=list)
    on_run: Callable[[], None] | None = None

    def run(
        self,
        refs: Sequence[DocumentRef],
        *,
        owned_leases: Mapping[str, KnowledgeIndexingLease] | None = None,
    ) -> None:
        if self.on_run is not None:
            self.on_run()
        self.calls.append(list(refs))
        self.lease_keys.append(set(owned_leases or ()))


class _OwnedLease:
    token = "test-owner"

    def assert_owned(self) -> None:
        return None

    @staticmethod
    def renew() -> bool:
        return True

    @staticmethod
    def release() -> bool:
        return True


class _LostAfterCleanupLease(_OwnedLease):
    def __init__(self) -> None:
        self._checks = 0

    @override
    def assert_owned(self) -> None:
        self._checks += 1
        if self._checks == 2:
            raise KnowledgeIndexingLeaseLostError("ownership changed after cleanup")


class _IndexingLockStub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, float]] = []
        self.active_names: set[str] = set()

    @contextmanager
    def hold(
        self,
        name: str,
        *,
        timeout: int,
        blocking_timeout: float,
    ) -> Generator[_OwnedLease]:
        self.calls.append((name, timeout, blocking_timeout))
        self.active_names.add(name)
        try:
            yield _OwnedLease()
        finally:
            self.active_names.remove(name)


@dataclass
class _IndexProcessorStub:
    clean_calls: int = 0
    on_clean: Callable[[], None] | None = None

    def clean(self, *_args: object, **_kwargs: object) -> None:
        self.clean_calls += 1
        if self.on_clean is not None:
            self.on_clean()


@dataclass
class _IndexProcessorFactoryStub:
    processor: _IndexProcessorStub

    def init_index_processor(self) -> _IndexProcessorStub:
        return self.processor


@pytest.fixture
def tenant_id() -> str:
    return str(uuid4())


@pytest.fixture
def dataset_id() -> str:
    return str(uuid4())


@pytest.fixture
def document_ids() -> list[str]:
    return [str(uuid4()), str(uuid4())]


@pytest.fixture(autouse=True)
def indexing_locks(monkeypatch: pytest.MonkeyPatch) -> _IndexingLockStub:
    locks = _IndexingLockStub()
    monkeypatch.setattr(task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: locks)
    return locks


def _persist_rows(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
) -> None:
    creator_id = str(uuid4())
    session.add(
        Dataset(
            id=dataset_id,
            tenant_id=tenant_id,
            name="Duplicate dataset",
            data_source_type=DataSourceType.UPLOAD_FILE,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            embedding_model_provider="openai",
            embedding_model="text-embedding-3-small",
            created_by=creator_id,
        )
    )
    session.add_all(
        Document(
            id=document_id,
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            position=position,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name=f"document-{position}.txt",
            created_from=DocumentCreatedFrom.WEB,
            created_by=creator_id,
            indexing_status=IndexingStatus.WAITING,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )
        for position, document_id in enumerate(document_ids, start=1)
    )
    session.commit()


def _assert_active_locks(locks: _IndexingLockStub, expected_names: set[str]) -> None:
    assert locks.active_names == expected_names


def test_queue_wrapper_runs_current_work_and_dispatches_waiting_work(
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
) -> None:
    execute_calls: list[tuple[str, list[str]]] = []

    def execute(actual_dataset_id: str, actual_document_ids: Sequence[str]) -> None:
        execute_calls.append((actual_dataset_id, list(actual_document_ids)))

    task = _DelayedTaskStub()
    next_document_ids = [str(uuid4())]
    queue = _DuplicateQueueStub(
        pending=[
            {
                "tenant_id": tenant_id,
                "dataset_id": dataset_id,
                "document_ids": next_document_ids,
            }
        ]
    )
    queue_factory = _DuplicateQueueFactory(queue)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task._duplicate_document_indexing_task", execute)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task.TenantIsolatedTaskQueue", queue_factory)

    _duplicate_document_indexing_task_with_tenant_queue(
        tenant_id,
        dataset_id,
        document_ids,
        task,
        final_attempt=False,
    )

    assert execute_calls == [(dataset_id, document_ids)]
    assert queue_factory.calls == [(tenant_id, "duplicate_document_indexing")]
    assert len(queue.pull_counts) == 1
    assert queue.waiting_marks == 1
    assert task.calls == [{"tenant_id": tenant_id, "dataset_id": dataset_id, "document_ids": next_document_ids}]


@pytest.mark.parametrize("task", [normal_duplicate_document_indexing_task, priority_duplicate_document_indexing_task])
def test_celery_entrypoints_use_established_three_argument_message(
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
    task: object,
) -> None:
    calls: list[tuple[str, str, list[str], object]] = []

    def delegate(
        actual_tenant_id: str,
        actual_dataset_id: str,
        actual_document_ids: Sequence[str],
        actual_task: object,
        *,
        final_attempt: bool,
    ) -> None:
        # A direct run is attempt zero of a bounded retry budget.
        assert final_attempt is False
        calls.append((actual_tenant_id, actual_dataset_id, list(actual_document_ids), actual_task))

    monkeypatch.setattr(
        "tasks.duplicate_document_indexing_task._duplicate_document_indexing_task_with_tenant_queue",
        delegate,
    )

    task.run(tenant_id, dataset_id, document_ids)  # type: ignore[attr-defined]

    assert calls == [(tenant_id, dataset_id, document_ids, task)]


@pytest.mark.parametrize("error", [KnowledgeIndexingLockBusyError("busy"), KnowledgeIndexingLeaseLostError("lost")])
def test_queue_wrapper_keeps_tenant_slot_while_attempt_will_be_retried(
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
    error: Exception,
) -> None:
    def execute(_dataset_id: str, _document_ids: Sequence[str]) -> None:
        raise error

    task = _DelayedTaskStub()
    queue = _DuplicateQueueStub(
        pending=[{"tenant_id": tenant_id, "dataset_id": dataset_id, "document_ids": [str(uuid4())]}]
    )
    queue_factory = _DuplicateQueueFactory(queue)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task._duplicate_document_indexing_task", execute)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task.TenantIsolatedTaskQueue", queue_factory)

    with pytest.raises(type(error)):
        _duplicate_document_indexing_task_with_tenant_queue(
            tenant_id,
            dataset_id,
            document_ids,
            task,
            final_attempt=False,
        )

    # A retried attempt still owns its slot: nothing is pulled, dispatched, or cleared.
    assert queue_factory.calls == []
    assert queue.pull_counts == []
    assert queue.deleted is False
    assert task.calls == []


def test_queue_wrapper_releases_tenant_slot_once_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
) -> None:
    def execute(_dataset_id: str, _document_ids: Sequence[str]) -> None:
        raise KnowledgeIndexingLockBusyError("busy")

    task = _DelayedTaskStub()
    queue = _DuplicateQueueStub(pending=[])
    queue_factory = _DuplicateQueueFactory(queue)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task._duplicate_document_indexing_task", execute)
    monkeypatch.setattr("tasks.duplicate_document_indexing_task.TenantIsolatedTaskQueue", queue_factory)

    with pytest.raises(KnowledgeIndexingLockBusyError):
        _duplicate_document_indexing_task_with_tenant_queue(
            tenant_id,
            dataset_id,
            document_ids,
            task,
            final_attempt=True,
        )

    assert queue_factory.calls == [(tenant_id, "duplicate_document_indexing")]
    assert len(queue.pull_counts) == 1
    assert queue.deleted is True


@pytest.mark.parametrize(
    ("final_attempt", "expected_status"), [(True, IndexingStatus.ERROR), (False, IndexingStatus.WAITING)]
)
def test_queue_wrapper_fails_waiting_documents_only_once_retries_are_exhausted(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
    final_attempt: bool,
    expected_status: IndexingStatus,
) -> None:
    _persist_rows(sqlite_session, tenant_id=tenant_id, dataset_id=dataset_id, document_ids=document_ids)
    # Another worker already advanced the second document; it must never be clobbered.
    advanced = sqlite_session.get_one(Document, document_ids[1])
    advanced.indexing_status = IndexingStatus.PARSING
    sqlite_session.commit()

    def execute(_dataset_id: str, _document_ids: Sequence[str]) -> None:
        raise KnowledgeIndexingLockBusyError("document index is busy")

    monkeypatch.setattr("tasks.duplicate_document_indexing_task._duplicate_document_indexing_task", execute)
    monkeypatch.setattr(
        "tasks.duplicate_document_indexing_task.TenantIsolatedTaskQueue",
        _DuplicateQueueFactory(_DuplicateQueueStub(pending=[])),
    )

    with pytest.raises(KnowledgeIndexingLockBusyError):
        _duplicate_document_indexing_task_with_tenant_queue(
            tenant_id,
            dataset_id,
            document_ids,
            _DelayedTaskStub(),
            final_attempt=final_attempt,
        )

    sqlite_session.expire_all()
    waiting = sqlite_session.get_one(Document, document_ids[0])
    assert waiting.indexing_status == expected_status
    assert (waiting.error == "Document could not be indexed: document index is busy") is final_attempt
    assert sqlite_session.get_one(Document, document_ids[1]).indexing_status == IndexingStatus.PARSING


@pytest.mark.parametrize("task", [normal_duplicate_document_indexing_task, priority_duplicate_document_indexing_task])
@pytest.mark.parametrize(("retries", "expected_final"), [(9, False), (10, True)])
def test_celery_entrypoints_report_final_attempt_only_when_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
    task: Task[..., None],
    retries: int,
    expected_final: bool,
) -> None:
    observed: list[bool] = []

    def delegate(*_args: object, final_attempt: bool) -> None:
        observed.append(final_attempt)

    monkeypatch.setattr(
        "tasks.duplicate_document_indexing_task._duplicate_document_indexing_task_with_tenant_queue",
        delegate,
    )

    task.push_request(retries=retries)
    try:
        task.run(tenant_id, dataset_id, document_ids)
    finally:
        task.pop_request()

    assert observed == [expected_final]


def test_duplicate_core_marks_documents_parsing_and_uses_owner_scoped_refs(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
    indexing_locks: _IndexingLockStub,
) -> None:
    _persist_rows(
        sqlite_session,
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_ids=document_ids[:1],
    )
    document = sqlite_session.get_one(Document, document_ids[0])
    sqlite_session.add(
        DocumentSegment(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            document_id=document.id,
            position=1,
            content="old segment",
            word_count=2,
            tokens=2,
            created_by=document.created_by,
            index_node_id="old-node",
        )
    )
    sqlite_session.commit()
    expected_lock_names = {document_index_lock_name(document_id) for document_id in document_ids}
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    processor = _IndexProcessorStub(on_clean=lambda: _assert_active_locks(indexing_locks, expected_lock_names))
    monkeypatch.setattr(
        "tasks.duplicate_document_indexing_task.IndexProcessorFactory",
        lambda _index_type: _IndexProcessorFactoryStub(processor),
    )
    runner = _IndexingServiceStub(on_run=lambda: _assert_active_locks(indexing_locks, expected_lock_names))
    monkeypatch.setattr(
        "tasks.duplicate_document_indexing_task.build_document_indexing_service",
        lambda **_kwargs: runner,
    )

    _duplicate_document_indexing_task(dataset_id, document_ids)

    assert runner.calls == [[DatasetRef(tenant_id, dataset_id).document(document_ids[0])]]
    assert runner.lease_keys == [{document_ids[0]}]
    assert processor.clean_calls == 1
    assert [name for name, _timeout, _blocking_timeout in indexing_locks.calls] == sorted(expected_lock_names)
    assert indexing_locks.active_names == set()
    sqlite_session.expire_all()
    document = sqlite_session.get(Document, document_ids[0])
    assert document is not None
    assert document.indexing_status == IndexingStatus.PARSING
    assert document.processing_started_at is not None


def test_duplicate_lease_loss_after_cleanup_preserves_retryable_state(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tenant_id: str,
    dataset_id: str,
    document_ids: list[str],
) -> None:
    document_id = document_ids[0]
    _persist_rows(
        sqlite_session,
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_ids=[document_id],
    )
    document = sqlite_session.get_one(Document, document_id)
    sqlite_session.add(
        DocumentSegment(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            document_id=document.id,
            position=1,
            content="old segment",
            word_count=2,
            tokens=2,
            created_by=document.created_by,
            index_node_id="old-node",
        )
    )
    sqlite_session.commit()
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    processor = _IndexProcessorStub()
    monkeypatch.setattr(
        task_module,
        "IndexProcessorFactory",
        lambda _index_type: _IndexProcessorFactoryStub(processor),
    )
    runner = _IndexingServiceStub()
    monkeypatch.setattr(task_module, "build_document_indexing_service", lambda **_kwargs: runner)

    with pytest.raises(KnowledgeIndexingLeaseLostError):
        task_module._run_duplicate_document_indexing_task(
            dataset_id,
            [document_id],
            leases={document_id: _LostAfterCleanupLease()},
        )

    assert processor.clean_calls == 1
    assert runner.calls == []
    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Document, document_id)
    assert persisted.indexing_status == IndexingStatus.WAITING
    assert persisted.error is None
    assert sqlite_session.scalars(select(DocumentSegment).where(DocumentSegment.document_id == document_id)).all()


@pytest.fixture
def summary_harness(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[MagicMock, MagicMock]]:
    """Run the core task on SQLite with the real paragraph processor and mocked external indexes."""
    engine = sqlite_session.get_bind()
    monkeypatch.setattr(
        task_module.session_factory,
        "create_session",
        lambda: Session(engine, expire_on_commit=False),
    )
    build_service = create_autospec(build_document_indexing_service)
    monkeypatch.setattr(task_module, "build_document_indexing_service", build_service)
    with (
        patch("core.rag.index_processor.processor.paragraph_index_processor.Vector", autospec=True),
        patch("services.knowledge.summaries.adapters._delete_summary_vectors", autospec=True) as delete_vectors,
    ):
        yield build_service.return_value, delete_vectors


def _persist_document_with_summary(
    session: Session,
    *,
    dataset: Dataset | None = None,
    summary_enabled: bool = True,
    need_summary: bool = True,
) -> tuple[Dataset, Document, DocumentSegmentSummary]:
    created_by = str(uuid4())
    if dataset is None:
        dataset = Dataset(
            tenant_id=str(uuid4()),
            name="Duplicate dataset",
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=created_by,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            summary_index_setting={"enable": summary_enabled},
        )
        session.add(dataset)
        session.flush()
    document = Document(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name=f"{uuid4()}.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by=created_by,
        indexing_status=IndexingStatus.WAITING,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        need_summary=need_summary,
    )
    session.add(document)
    session.flush()
    segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="segment",
        word_count=1,
        tokens=1,
        created_by=created_by,
        index_node_id=f"node-{document.id}",
    )
    session.add(segment)
    session.flush()
    summary = DocumentSegmentSummary(
        dataset_id=dataset.id,
        document_id=document.id,
        chunk_id=segment.id,
        summary_content="old summary",
        summary_index_node_id=f"summary-node-{document.id}",
        status=SummaryStatus.COMPLETED,
    )
    session.add(summary)
    session.commit()
    return dataset, document, summary


def _complete_indexing(refs: Sequence[DocumentRef], *, bind: Engine | Connection) -> None:
    with Session(bind) as writer, writer.begin():
        for ref in refs:
            document = writer.get(Document, ref.document_id)
            assert document is not None
            document.indexing_status = IndexingStatus.COMPLETED


class TestDuplicateDocumentIndexingSummaries:
    """Duplicate uploads must replace old summary index data instead of leaving it behind."""

    def test_deletes_old_summaries_and_queues_regeneration(
        self, sqlite_session: Session, summary_harness: tuple[MagicMock, MagicMock]
    ) -> None:
        indexing_service, delete_vectors = summary_harness
        dataset, document, summary = _persist_document_with_summary(sqlite_session)
        _, _, other_summary = _persist_document_with_summary(sqlite_session, dataset=dataset)
        dataset_id, document_id = dataset.id, document.id
        summary_id, other_summary_id = summary.id, other_summary.id
        indexing_service.run.side_effect = lambda refs, **_kwargs: _complete_indexing(
            refs, bind=sqlite_session.get_bind()
        )

        with patch.object(generate_summary_index_task, "delay") as delay:
            _duplicate_document_indexing_task(dataset_id, [document_id])

        sqlite_session.expire_all()
        remaining = set(sqlite_session.scalars(select(DocumentSegmentSummary.id)).all())
        assert summary_id not in remaining
        assert other_summary_id in remaining
        delete_vectors.assert_called_once()
        assert delete_vectors.call_args.args[1] == [f"summary-node-{document_id}"]
        delay.assert_called_once_with(dataset_id, document_id, None)

    @pytest.mark.parametrize(
        ("summary_enabled", "need_summary"),
        [(False, True), (True, False)],
    )
    def test_skips_regeneration_when_summary_is_not_requested(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        summary_enabled: bool,
        need_summary: bool,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, document, _ = _persist_document_with_summary(
            sqlite_session, summary_enabled=summary_enabled, need_summary=need_summary
        )
        indexing_service.run.side_effect = lambda refs, **_kwargs: _complete_indexing(
            refs, bind=sqlite_session.get_bind()
        )

        with patch.object(generate_summary_index_task, "delay") as delay:
            _duplicate_document_indexing_task(dataset.id, [document.id])

        delay.assert_not_called()

    @pytest.mark.parametrize(
        "error",
        [RuntimeError("indexing failed"), DocumentIsPausedError("paused")],
    )
    def test_skips_regeneration_when_indexing_does_not_finish(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        error: Exception,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, document, _ = _persist_document_with_summary(sqlite_session)
        indexing_service.run.side_effect = error

        with patch.object(generate_summary_index_task, "delay") as delay:
            _duplicate_document_indexing_task(dataset.id, [document.id])

        delay.assert_not_called()

    @pytest.mark.parametrize(
        ("technique", "setting"),
        [
            (IndexTechniqueType.ECONOMY, {"enable": True}),
            (IndexTechniqueType.HIGH_QUALITY, None),
            (IndexTechniqueType.HIGH_QUALITY, {}),
        ],
    )
    def test_skips_regeneration_for_datasets_without_summary_indexing(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        technique: str,
        setting: dict[str, bool] | None,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, document, _ = _persist_document_with_summary(sqlite_session)
        dataset.indexing_technique = technique
        dataset.summary_index_setting = setting
        sqlite_session.commit()
        indexing_service.run.side_effect = lambda refs, **_kwargs: _complete_indexing(
            refs, bind=sqlite_session.get_bind()
        )

        with patch.object(generate_summary_index_task, "delay", autospec=True) as delay:
            _duplicate_document_indexing_task(dataset.id, [document.id])

        delay.assert_not_called()

    @pytest.mark.parametrize(
        ("status", "doc_form"),
        [
            (IndexingStatus.PARSING, IndexStructureType.PARAGRAPH_INDEX),
            (IndexingStatus.COMPLETED, IndexStructureType.QA_INDEX),
        ],
    )
    def test_skips_regeneration_for_incomplete_and_qa_documents(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        status: IndexingStatus,
        doc_form: IndexStructureType,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, document, _ = _persist_document_with_summary(sqlite_session)

        def finish_indexing(refs: Sequence[DocumentRef], **_kwargs: object) -> None:
            with Session(sqlite_session.get_bind()) as writer, writer.begin():
                indexed = writer.get(Document, refs[0].document_id)
                assert indexed is not None
                indexed.indexing_status = status
                indexed.doc_form = doc_form

        indexing_service.run.side_effect = finish_indexing

        with patch.object(generate_summary_index_task, "delay", autospec=True) as delay:
            _duplicate_document_indexing_task(dataset.id, [document.id])

        delay.assert_not_called()

    def test_missing_vector_ids_do_not_delete_other_documents_summaries(
        self, sqlite_session: Session, summary_harness: tuple[MagicMock, MagicMock]
    ) -> None:
        indexing_service, delete_vectors = summary_harness
        dataset, document, _ = _persist_document_with_summary(sqlite_session)
        _, _, other_summary = _persist_document_with_summary(sqlite_session, dataset=dataset)
        other_summary_id = other_summary.id
        segment = sqlite_session.scalar(select(DocumentSegment).where(DocumentSegment.document_id == document.id))
        assert segment is not None
        segment.index_node_id = None
        sqlite_session.commit()
        indexing_service.run.side_effect = lambda refs, **_kwargs: _complete_indexing(
            refs, bind=sqlite_session.get_bind()
        )

        with patch.object(generate_summary_index_task, "delay", autospec=True) as delay:
            _duplicate_document_indexing_task(dataset.id, [document.id])

        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegmentSummary, other_summary_id) is not None
        delete_vectors.assert_not_called()
        delay.assert_called_once_with(dataset.id, document.id, None)

    def test_skips_regeneration_if_dataset_is_removed_during_indexing(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, document, _ = _persist_document_with_summary(sqlite_session)
        dataset_id, document_id = dataset.id, document.id

        def remove_dataset(refs: Sequence[DocumentRef], **_kwargs: object) -> None:
            _complete_indexing(refs, bind=sqlite_session.get_bind())
            with Session(sqlite_session.get_bind()) as writer, writer.begin():
                writer.execute(delete(Dataset).where(Dataset.id == dataset_id))

        indexing_service.run.side_effect = remove_dataset

        with patch.object(generate_summary_index_task, "delay", autospec=True) as delay:
            _duplicate_document_indexing_task(dataset_id, [document_id])

        delay.assert_not_called()
        assert f"Dataset {dataset_id} not found after duplicate indexing" in caplog.text

    def test_queue_failure_does_not_prevent_the_next_documents_summary(
        self,
        sqlite_session: Session,
        summary_harness: tuple[MagicMock, MagicMock],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        indexing_service, _ = summary_harness
        dataset, first, _ = _persist_document_with_summary(sqlite_session)
        _, second, _ = _persist_document_with_summary(sqlite_session, dataset=dataset)
        document_ids = [first.id, second.id]
        indexing_service.run.side_effect = lambda refs, **_kwargs: _complete_indexing(
            refs, bind=sqlite_session.get_bind()
        )

        with patch.object(
            generate_summary_index_task, "delay", autospec=True, side_effect=[RuntimeError("broker unavailable"), None]
        ) as delay:
            _duplicate_document_indexing_task(dataset.id, document_ids)

        queued_ids = [call.args[1] for call in delay.call_args_list]
        assert set(queued_ids) == set(document_ids)
        assert len(queued_ids) == 2
        assert f"Failed to queue summary index generation task for document {queued_ids[0]}" in caplog.text
