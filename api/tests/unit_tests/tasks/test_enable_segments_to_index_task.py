"""Current segment indexing transactions, without retired delivery generations."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge import IndexStructureType
from extensions.ext_application_services import ApplicationServices
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from services.knowledge.entities.document import Document as IndexDocument
from services.knowledge.indexing.locks import (
    KnowledgeIndexingLeaseLostError,
    KnowledgeIndexingLockBusyError,
)
from services.knowledge.segments import indexing
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from tasks.add_document_to_index_task import add_document_to_index_task
from tasks.enable_segment_to_index_task import enable_segment_to_index_task
from tasks.enable_segments_to_index_task import SEGMENT_INDEX_MAX_RETRIES, enable_segments_to_index_task
from tasks.indexing_task_retry import LOCK_BUSY_RETRY_MAX_SECONDS, TaskRetriesExhaustedError


@pytest.fixture
def indexed_segment(sqlite_session: Session) -> tuple[Dataset, Document, DocumentSegment]:
    """Persist the complete owner chain consumed by segment indexing tasks."""
    tenant_id = str(uuid.uuid4())
    created_by = str(uuid.uuid4())
    dataset = Dataset(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name="Indexing dataset",
        indexing_technique="high_quality",
        index_struct='{"type": "qdrant"}',
        data_source_type=DataSourceType.UPLOAD_FILE,
        created_by=created_by,
        is_multimodal=False,
    )
    document = Document(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name="document.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by=created_by,
        indexing_status=IndexingStatus.COMPLETED,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
    )
    segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="content",
        word_count=1,
        tokens=1,
        created_by=created_by,
        index_node_id="node-1",
        index_node_hash="hash-1",
        status=SegmentStatus.COMPLETED,
    )
    sqlite_session.add_all([dataset, document, segment])
    sqlite_session.commit()
    return dataset, document, segment


@pytest.mark.parametrize("whole_document", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_enable_releases_transaction_before_vector_io(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    indexed_segment: tuple[Dataset, Document, DocumentSegment],
    monkeypatch: pytest.MonkeyPatch,
    whole_document: bool,
    fail: bool,
) -> None:
    dataset, document, segment = indexed_segment
    segment.enabled = not whole_document
    sqlite_session.commit()
    dataset_id, document_id, segment_id = dataset.id, document.id, segment.id
    active: set[Session] = set()
    phases: list[str] = []

    def began(session: Session, *_args: object) -> None:
        active.add(session)

    def ended(session: Session, *_args: object) -> None:
        active.discard(session)

    class PublishingVector:
        initial_index_struct: str | None = None

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            assert not active

        def create(self, chunks: list[IndexDocument]) -> None:
            assert not active
            assert [chunk.metadata["doc_id"] for chunk in chunks] == ["node-1"]
            phases.append("vector")
            if fail:
                raise RuntimeError("load failed")

    def enable_summary(_self: object, *, dataset: object, segment_ids: list[str]) -> None:
        assert not active
        assert dataset is not None
        assert segment_ids == [segment_id]
        with sqlite_session_factory() as session:
            assert session.get_one(DocumentSegment, segment_id).enabled
        phases.append("summary")

    monkeypatch.setattr(indexing, "Vector", PublishingVector)
    monkeypatch.setattr(SummaryIndexAdapter, "enable_summaries_for_segments", enable_summary)
    target = sqlite_session_factory.class_
    event.listen(target, "after_begin", began)
    event.listen(target, "after_transaction_end", ended)
    try:
        if whole_document:
            add_document_to_index_task.run(document_id)
        elif fail:
            with pytest.raises(RuntimeError, match="load failed"):
                enable_segments_to_index_task.run([segment_id], dataset_id, document_id)
        else:
            enable_segments_to_index_task.run([segment_id], dataset_id, document_id)
    finally:
        event.remove(target, "after_begin", began)
        event.remove(target, "after_transaction_end", ended)
    assert phases == (["vector"] if fail else ["vector", "summary"])
    sqlite_session.expire_all()
    assert segment.enabled is not fail
    if fail:
        failed = document if whole_document else segment
        assert not failed.enabled
        assert failed.disabled_at is not None
        assert failed.error
        assert failed.error == "load failed"


def test_batch_enable_records_vector_route_failure_only_for_eligible_segments(
    sqlite_session: Session,
    indexed_segment: tuple[Dataset, Document, DocumentSegment],
) -> None:
    """A missing vector backend must disable the selected segment and preserve skipped rows."""
    dataset, document, segment = indexed_segment
    dataset.index_struct = '{"type":""}'
    skipped = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=2,
        content="incomplete",
        word_count=1,
        tokens=1,
        created_by=segment.created_by,
        enabled=True,
        status=SegmentStatus.WAITING,
    )
    sqlite_session.add(skipped)
    sqlite_session.commit()

    with pytest.raises(ValueError, match="Vector store must be specified"):
        enable_segments_to_index_task.run([segment.id, skipped.id], dataset.id, document.id)

    sqlite_session.expire_all()
    assert not segment.enabled
    assert segment.disabled_at is not None
    assert segment.error == "Vector store must be specified."
    assert skipped.enabled
    assert skipped.error is None
    assert document.enabled
    assert document.indexing_status == IndexingStatus.COMPLETED


@pytest.mark.parametrize(("enabled", "status"), [(False, SegmentStatus.COMPLETED), (True, SegmentStatus.ERROR)])
def test_enable_ignores_stale_or_incomplete_segments(
    sqlite_session: Session,
    indexed_segment: tuple[Dataset, Document, DocumentSegment],
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    status: SegmentStatus,
) -> None:
    dataset, document, segment = indexed_segment
    segment.enabled = enabled
    segment.status = status
    sqlite_session.commit()

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A stale enable must not publish vectors or update summaries")

    monkeypatch.setattr(indexing, "Vector", unexpected)
    monkeypatch.setattr(SummaryIndexAdapter, "enable_summaries_for_segments", unexpected)
    enable_segments_to_index_task.run([segment.id], dataset.id, document.id)


class _OwnedLease:
    def assert_owned(self) -> None:
        return None


class _ScriptedLocks:
    """Fail the first ``hold`` calls with the scripted errors, then grant the lease."""

    def __init__(self, *errors: Exception) -> None:
        self._errors = list(errors)
        self.attempts = 0

    @contextmanager
    def hold(self, _name: str, *, timeout: int, blocking_timeout: float) -> Generator[_OwnedLease]:
        del timeout, blocking_timeout
        self.attempts += 1
        if self._errors:
            raise self._errors.pop(0)
        yield _OwnedLease()


def test_enable_segments_waits_for_a_busy_index_lock_beyond_the_bounded_retry_budget() -> None:
    locks = _ScriptedLocks(KnowledgeIndexingLockBusyError("busy"), KnowledgeIndexingLockBusyError("busy"))
    with (
        patch("tasks.enable_segments_to_index_task.RedisKnowledgeIndexingLock", return_value=locks),
        patch("services.knowledge.segments.indexing.SegmentIndexingGateway.enable") as enable,
        patch("tasks.enable_segments_to_index_task.redis_client.delete") as clear_cache,
        patch.object(enable_segments_to_index_task, "retry", wraps=enable_segments_to_index_task.retry) as retry,
    ):
        # Far beyond the old five-retry limit: indexing may hold this lock for a long time.
        result = enable_segments_to_index_task.apply(
            args=(["segment-1"], "dataset-1", "document-1"),
            retries=500,
            throw=False,
        )

    assert result.state == "SUCCESS"
    assert locks.attempts == 3  # Two busy attempts, then the document lease.
    enable.assert_called_once()
    # Capped backoff, and no per-call max_retries override that Celery would leak to later failures.
    assert [call.kwargs["countdown"] for call in retry.call_args_list] == [
        LOCK_BUSY_RETRY_MAX_SECONDS,
        LOCK_BUSY_RETRY_MAX_SECONDS,
    ]
    assert all("max_retries" not in call.kwargs for call in retry.call_args_list)
    # The flag is cleared once, by the attempt that finally ran.
    clear_cache.assert_called_once_with("segment_segment-1_indexing")


def test_enable_segments_keeps_indexing_flags_while_a_lease_loss_will_be_retried() -> None:
    locks = _ScriptedLocks(KnowledgeIndexingLeaseLostError("lost"))

    with (
        patch("tasks.enable_segments_to_index_task.RedisKnowledgeIndexingLock", return_value=locks),
        patch("tasks.enable_segments_to_index_task.redis_client.delete") as clear_cache,
        pytest.raises(KnowledgeIndexingLeaseLostError),
    ):
        enable_segments_to_index_task.run(["segment-1"], "dataset-1", "document-1")

    clear_cache.assert_not_called()


def test_enable_segments_clears_indexing_flags_when_retries_are_exhausted() -> None:
    locks = _ScriptedLocks(KnowledgeIndexingLeaseLostError("lost"))

    enable_segments_to_index_task.push_request(retries=SEGMENT_INDEX_MAX_RETRIES)
    try:
        with (
            patch("tasks.enable_segments_to_index_task.RedisKnowledgeIndexingLock", return_value=locks),
            patch("tasks.enable_segments_to_index_task.redis_client.delete") as clear_cache,
            pytest.raises(TaskRetriesExhaustedError) as raised,
        ):
            enable_segments_to_index_task.run(["segment-1", "segment-2"], "dataset-1", "document-1")
    finally:
        enable_segments_to_index_task.pop_request()

    assert isinstance(raised.value.__cause__, KnowledgeIndexingLeaseLostError)
    assert [call.args[0] for call in clear_cache.call_args_list] == [
        "segment_segment-1_indexing",
        "segment_segment-2_indexing",
    ]


def test_enable_segments_clears_indexing_flags_when_a_stale_delivery_is_skipped(
    sqlite_session: Session,
    indexed_segment: tuple[Dataset, Document, DocumentSegment],
) -> None:
    dataset, document, segment = indexed_segment
    document.enabled = False
    sqlite_session.commit()

    with (
        patch("tasks.enable_segments_to_index_task.RedisKnowledgeIndexingLock", return_value=_ScriptedLocks()),
        patch("tasks.enable_segments_to_index_task.redis_client.delete") as clear_cache,
    ):
        enable_segments_to_index_task.run([segment.id], dataset.id, document.id)

    # Skipping is a terminal exit too; the flag must not linger for its TTL.
    clear_cache.assert_called_once_with(f"segment_{segment.id}_indexing")


@pytest.fixture(autouse=True)
def _wire_summary_services(
    app: Flask, account_application_services: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.extensions, "application_services", account_application_services)


@pytest.mark.parametrize("fail", [False, True])
def test_single_segment_delivery_keeps_its_error_and_cache_contract(
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    indexed_segment: tuple[Dataset, Document, DocumentSegment],
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
) -> None:
    """The single-ID worker handles load failures and clears the indexing flag."""
    dataset, _, segment = indexed_segment
    vector = MagicMock()
    vector.return_value.initial_index_struct = None
    if fail:
        vector.return_value.create.side_effect = RuntimeError("load failed")
    monkeypatch.setattr(indexing, "Vector", vector)
    with (
        patch.object(SummaryIndexAdapter, "enable_summaries_for_segments") as summaries,
        patch.object(account_application_services.knowledge.segment_index._redis, "delete") as clear_cache,
    ):
        enable_segment_to_index_task.run(segment.id)
    sqlite_session.expire_all()
    clear_cache.assert_called_once_with(f"segment_{segment.id}_indexing")
    assert segment.enabled is not fail
    if fail:
        assert segment.status == SegmentStatus.ERROR
        assert segment.error == "load failed"
        assert segment.disabled_at is not None
        summaries.assert_not_called()
    else:
        assert segment.status == SegmentStatus.COMPLETED
        summaries.assert_called_once()
        assert summaries.call_args.kwargs["dataset"].id == dataset.id
        assert summaries.call_args.kwargs["segment_ids"] == [segment.id]
