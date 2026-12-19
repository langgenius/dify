"""Late document-status task reconciliation against current desired state."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from types import ModuleType
from typing import Protocol
from unittest.mock import patch
from uuid import uuid4

import pytest
from celery import Task
from celery.exceptions import Retry
from redis.exceptions import RedisError
from sqlalchemy.orm import Session, sessionmaker

from core.db import session_factory as session_factory_module
from core.rag.index_processor.constant.index_type import IndexStructureType
from models.dataset import Dataset, DatasetAutoDisableLog, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from services.knowledge.indexing.locks import (
    KnowledgeIndexingLeaseLostError,
    KnowledgeIndexingLockBusyError,
    document_index_lock_name,
)
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from tasks import add_document_to_index_task as add_task_module
from tasks import remove_document_from_index_task as remove_task_module

pytestmark = pytest.mark.parametrize(
    "sqlite_session",
    [(Dataset, DatasetAutoDisableLog, Document, DocumentSegment)],
    indirect=True,
)


class StatusTask(Protocol):
    autoretry_for: tuple[type[BaseException], ...]

    def run(self, document_id: str) -> object: ...


@dataclass
class RecordingLease:
    ownership_checks: int = 0

    def assert_owned(self) -> None:
        self.ownership_checks += 1


@dataclass
class RecordingLocks:
    names: list[str] = field(default_factory=list)
    lease: RecordingLease = field(default_factory=RecordingLease)

    @contextmanager
    def hold(
        self,
        name: str,
        *,
        timeout: int,
        expected_token: str | None = None,
        blocking_timeout: float = 0,
    ) -> Generator[RecordingLease]:
        assert timeout == 600
        assert expected_token is None
        assert blocking_timeout == 5
        self.names.append(name)
        yield self.lease
        self.lease.assert_owned()


class RedisAcquireFailureLocks:
    @contextmanager
    def hold(
        self,
        _name: str,
        *,
        timeout: int,
        expected_token: str | None = None,
        blocking_timeout: float = 0,
    ) -> Generator[RecordingLease]:
        del timeout, expected_token, blocking_timeout
        raise RedisError("redis unavailable")
        yield RecordingLease()


class BusyLocks:
    @contextmanager
    def hold(
        self,
        _name: str,
        *,
        timeout: int,
        expected_token: str | None = None,
        blocking_timeout: float = 0,
    ) -> Generator[RecordingLease]:
        del timeout, expected_token, blocking_timeout
        raise KnowledgeIndexingLockBusyError("document index is busy")
        yield RecordingLease()


@dataclass
class RecordingRedis:
    deleted: list[str] = field(default_factory=list)

    def delete(self, name: str) -> None:
        self.deleted.append(name)


class DeleteFailureRedis:
    def delete(self, _name: str) -> None:
        raise RedisError("redis unavailable")


def _persist_document(
    session: Session,
    *,
    enabled: bool,
    archived: bool,
    segment_enabled: bool,
) -> tuple[Document, DocumentSegment]:
    tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    dataset = Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name="Dataset",
        data_source_type=DataSourceType.UPLOAD_FILE,
        indexing_technique="economy",
        created_by=str(uuid4()),
    )
    document = Document(
        id=str(uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch=str(uuid4()),
        name="Document",
        created_from=DocumentCreatedFrom.WEB,
        created_by=str(uuid4()),
        indexing_status=IndexingStatus.COMPLETED,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        enabled=enabled,
        archived=archived,
    )
    session.add_all([dataset, document])
    segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_id=document.id,
        position=1,
        content="content",
        answer=None,
        word_count=1,
        tokens=1,
        keywords=None,
        index_node_id="node-1",
        index_node_hash="hash-1",
        hit_count=0,
        enabled=segment_enabled,
        status=SegmentStatus.COMPLETED,
        created_by=document.created_by,
    )
    session.add(segment)
    session.commit()
    return document, segment


@pytest.fixture(autouse=True)
def bind_session_factory(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    monkeypatch.setattr(
        session_factory_module,
        "_session_maker",
        sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
    )


def test_late_add_task_skips_document_rolled_back_to_disabled(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    document, segment = _persist_document(
        sqlite_session,
        enabled=False,
        archived=False,
        segment_enabled=False,
    )
    locks = RecordingLocks()
    redis = RecordingRedis()
    monkeypatch.setattr(add_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: locks)
    monkeypatch.setattr(add_task_module, "redis_client", redis)

    class UnexpectedProcessorFactory:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("a stale add task must not publish vectors")

    monkeypatch.setattr(add_task_module, "IndexProcessorFactory", UnexpectedProcessorFactory)
    monkeypatch.setattr(
        SummaryIndexAdapter,
        "enable_summaries_for_segments",
        lambda **_kwargs: pytest.fail("a stale add task must not enable summaries"),
    )
    add_task_module.add_document_to_index_task(document.id)

    assert locks.names == [document_index_lock_name(document.id)]
    assert redis.deleted == [f"document_{document.id}_indexing"]
    sqlite_session.expire_all()
    assert sqlite_session.get_one(DocumentSegment, segment.id).enabled is False


def test_late_remove_task_preserves_disabled_segment_on_active_document(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    document, segment = _persist_document(
        sqlite_session,
        enabled=True,
        archived=False,
        segment_enabled=False,
    )
    locks = RecordingLocks()
    redis = RecordingRedis()
    monkeypatch.setattr(remove_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: locks)
    monkeypatch.setattr(remove_task_module, "redis_client", redis)

    class UnexpectedProcessorFactory:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("a stale remove task must not delete vectors")

    monkeypatch.setattr(remove_task_module, "IndexProcessorFactory", UnexpectedProcessorFactory)
    monkeypatch.setattr(
        SummaryIndexAdapter,
        "disable_summaries_for_segments",
        lambda **_kwargs: pytest.fail("a stale remove task must not disable summaries"),
    )
    remove_task_module.remove_document_from_index_task(document.id)

    assert locks.names == [document_index_lock_name(document.id)]
    assert redis.deleted == [f"document_{document.id}_indexing"]
    sqlite_session.expire_all()
    assert sqlite_session.get_one(DocumentSegment, segment.id).enabled is False


class NoOpIndexProcessor:
    def load(self, *_args: object, **_kwargs: object) -> None:
        pass

    def clean(self, *_args: object, **_kwargs: object) -> None:
        pass


class NoOpIndexProcessorFactory:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        pass

    def init_index_processor(self) -> NoOpIndexProcessor:
        return NoOpIndexProcessor()


@pytest.mark.parametrize(
    ("module", "task", "document_enabled", "segment_enabled", "summary_method"),
    [
        (add_task_module, add_task_module.add_document_to_index_task, True, False, "enable_summaries_for_segments"),
        (
            remove_task_module,
            remove_task_module.remove_document_from_index_task,
            False,
            True,
            "disable_summaries_for_segments",
        ),
    ],
)
def test_document_status_task_keeps_segment_updated_at(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    module: ModuleType,
    task: StatusTask,
    document_enabled: bool,
    segment_enabled: bool,
    summary_method: str,
) -> None:
    # The console marks a chunk as edited when updated_at > created_at, so
    # toggling the whole document must not touch updated_at.
    document, segment = _persist_document(
        sqlite_session,
        enabled=document_enabled,
        archived=False,
        segment_enabled=segment_enabled,
    )
    created_at = datetime(2026, 1, 1, 12, 0, 0)
    segment.created_at = created_at
    segment.updated_at = created_at
    sqlite_session.commit()
    monkeypatch.setattr(module, "RedisKnowledgeIndexingLock", lambda **_kwargs: RecordingLocks())
    monkeypatch.setattr(module, "redis_client", RecordingRedis())
    monkeypatch.setattr(module, "IndexProcessorFactory", NoOpIndexProcessorFactory)
    monkeypatch.setattr(SummaryIndexAdapter, summary_method, lambda **_kwargs: None)

    task.run(document.id)

    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(DocumentSegment, segment.id)
    assert persisted.enabled is document_enabled
    assert persisted.updated_at == created_at


@pytest.mark.parametrize(
    ("module", "task"),
    [
        (add_task_module, add_task_module.add_document_to_index_task),
        (remove_task_module, remove_task_module.remove_document_from_index_task),
    ],
)
def test_status_worker_retries_redis_acquire_failure(
    monkeypatch: pytest.MonkeyPatch,
    module: ModuleType,
    task: StatusTask,
) -> None:
    monkeypatch.setattr(module, "RedisKnowledgeIndexingLock", lambda **_kwargs: RedisAcquireFailureLocks())
    with patch.object(task, "retry", side_effect=Retry()) as retry:
        with pytest.raises(Retry):
            task.run("document-1")

    retry.assert_called_once()
    assert isinstance(retry.call_args.kwargs["exc"], RedisError)
    assert KnowledgeIndexingLeaseLostError in task.autoretry_for


def test_status_worker_cache_clear_failure_does_not_retry_completed_work(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    document, _segment = _persist_document(
        sqlite_session,
        enabled=False,
        archived=False,
        segment_enabled=False,
    )
    locks = RecordingLocks()
    monkeypatch.setattr(add_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: locks)
    monkeypatch.setattr(add_task_module, "redis_client", DeleteFailureRedis())

    add_task_module.add_document_to_index_task(document.id)

    assert locks.names == [document_index_lock_name(document.id)]


def _run_with_retries(task: "Task[..., None]", document_id: str, *, retries: int) -> None:
    """Run one attempt as Celery would after ``retries`` earlier attempts."""

    task.push_request(retries=retries)
    try:
        with pytest.raises(KnowledgeIndexingLockBusyError):
            task.run(document_id)
    finally:
        task.pop_request()


def test_add_task_resolves_enabled_document_when_lock_busy_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    document, _segment = _persist_document(sqlite_session, enabled=True, archived=False, segment_enabled=False)
    redis = RecordingRedis()
    monkeypatch.setattr(add_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: BusyLocks())
    monkeypatch.setattr(add_task_module, "redis_client", redis)
    task = add_task_module.add_document_to_index_task

    _run_with_retries(task, document.id, retries=10)

    # The document was enabled in the database but never loaded: surface it as a retryable error.
    assert task.max_retries == 10
    assert redis.deleted == [f"document_{document.id}_indexing"]
    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Document, document.id)
    assert persisted.indexing_status == IndexingStatus.ERROR
    assert persisted.enabled is False
    assert persisted.disabled_at is not None
    assert persisted.stopped_at is not None
    assert persisted.error == "Document could not be added to the index: document index is busy"


def test_add_task_leaves_document_and_cache_alone_while_lock_busy_will_be_retried(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    document, _segment = _persist_document(sqlite_session, enabled=True, archived=False, segment_enabled=False)
    redis = RecordingRedis()
    monkeypatch.setattr(add_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: BusyLocks())
    monkeypatch.setattr(add_task_module, "redis_client", redis)

    _run_with_retries(add_task_module.add_document_to_index_task, document.id, retries=9)

    assert redis.deleted == []
    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Document, document.id)
    assert persisted.indexing_status == IndexingStatus.COMPLETED
    assert persisted.enabled is True
    assert persisted.error is None


def test_add_task_does_not_clobber_document_that_no_longer_requires_indexing(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    # The user disabled the document again while this add task was still retrying.
    document, _segment = _persist_document(sqlite_session, enabled=False, archived=False, segment_enabled=False)
    redis = RecordingRedis()
    monkeypatch.setattr(add_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: BusyLocks())
    monkeypatch.setattr(add_task_module, "redis_client", redis)

    _run_with_retries(add_task_module.add_document_to_index_task, document.id, retries=10)

    assert redis.deleted == [f"document_{document.id}_indexing"]
    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Document, document.id)
    assert persisted.indexing_status == IndexingStatus.COMPLETED
    assert persisted.enabled is False
    assert persisted.error is None


@pytest.mark.parametrize(
    ("archived", "retries", "expected_enabled", "expected_cache_clear"),
    [
        # Exhausted: the disable never reached the index, so the database is restored to match it.
        (False, 10, True, True),
        # Still retryable: the pending disable and its cache flag stay in place.
        (False, 9, False, False),
        # An archived document stays archived, exactly as after a failed removal.
        (True, 10, False, True),
    ],
)
def test_remove_task_restores_disabled_document_only_when_lock_busy_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    archived: bool,
    retries: int,
    expected_enabled: bool,
    expected_cache_clear: bool,
) -> None:
    document, _segment = _persist_document(sqlite_session, enabled=False, archived=archived, segment_enabled=True)
    redis = RecordingRedis()
    monkeypatch.setattr(remove_task_module, "RedisKnowledgeIndexingLock", lambda **_kwargs: BusyLocks())
    monkeypatch.setattr(remove_task_module, "redis_client", redis)

    _run_with_retries(remove_task_module.remove_document_from_index_task, document.id, retries=retries)

    assert redis.deleted == ([f"document_{document.id}_indexing"] if expected_cache_clear else [])
    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Document, document.id)
    assert persisted.enabled is expected_enabled
    assert persisted.archived is archived
    assert persisted.indexing_status == IndexingStatus.COMPLETED
