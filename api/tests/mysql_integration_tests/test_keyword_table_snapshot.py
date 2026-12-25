from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from models.dataset import Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_keyword_table
from repositories.knowledge.keyword_table_repository import KeywordTableRepository, KeywordTableWriter
from repositories.knowledge.retrieval.retrieval_source_repository import SQLAlchemyRetrievalRepository
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from services.knowledge.entities.document import Document
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.keyword import jieba
from services.knowledge.keyword.jieba import Jieba, load_keyword_table


@dataclass
class KeywordStorage:
    files: dict[str, bytes] = field(default_factory=dict)

    def load_once(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    def exists(self, key: str) -> bool:
        return key in self.files

    def save(self, key: str, data: bytes) -> None:
        self.files[key] = data

    def delete(self, key: str) -> None:
        del self.files[key]


class _HeldLease:
    """The test holds the same lock throughout the controlled MySQL interleaving."""

    def reacquire(self) -> bool:
        return True


class ImmediateLocks:
    @contextmanager
    def lock(self, _name: str, *, timeout: int) -> Generator[_HeldLease]:
        assert timeout == 600
        yield _HeldLease()


@dataclass
class CommitOnFirstLock:
    action: Callable[[], None]
    triggered: bool = False

    @contextmanager
    def lock(self, _name: str, *, timeout: int) -> Generator[_HeldLease]:
        assert timeout == 600
        if not self.triggered:
            self.triggered = True
            self.action()
        yield _HeldLease()


def _repeatable_read_sessions(mysql_session: Session) -> sessionmaker[Session]:
    engine = mysql_session.get_bind().execution_options(isolation_level="REPEATABLE READ")
    return sessionmaker(bind=engine, expire_on_commit=False)


def _segment(*, tenant_id: str, dataset_id: str, node_id: str) -> DocumentSegment:
    return DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_id=str(uuid4()),
        position=1,
        content=node_id,
        word_count=len(node_id),
        tokens=0,
        created_by=str(uuid4()),
        index_node_id=node_id,
    )


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_update_refreshes_repeatable_read_snapshot_after_lock(
    mysql_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    sessions = _repeatable_read_sessions(mysql_session)
    tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    storage = KeywordStorage()
    monkeypatch.setattr(jieba, "storage", storage)
    monkeypatch.setattr(jieba, "redis_client", ImmediateLocks())
    monkeypatch.setattr(jieba.dify_config, "KEYWORD_DATA_SOURCE_TYPE", storage_type)
    with sessions.begin() as session:
        session.add(Dataset(id=dataset_id, tenant_id=tenant_id, name="Keyword snapshot", created_by=str(uuid4())))
        session.add_all(
            [
                _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-1"),
                _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-2"),
                _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-3"),
            ]
        )

    with sessions() as seed:
        dataset = seed.get(Dataset, dataset_id)
        assert dataset is not None
        Jieba(dataset).update_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            KeywordTableWriter(seed),
            keywords_list=[["alpha"]],
        )
        seed.commit()

    with sessions() as caller:
        dataset = caller.get(Dataset, dataset_id)
        assert dataset is not None
        stale_row = get_dataset_keyword_table(dataset, session=caller)
        assert stale_row is not None
        stale_data = stale_row.keyword_table

        def commit_concurrent_update() -> None:
            with sessions() as writer:
                concurrent_dataset = writer.get(Dataset, dataset_id)
                assert concurrent_dataset is not None
                Jieba(concurrent_dataset).update_texts(
                    [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                    SQLAlchemySegmentRepository(session_factory=sessions).keywords,
                    keywords_list=[["beta"]],
                )
                writer.commit()

        locks = CommitOnFirstLock(commit_concurrent_update)
        monkeypatch.setattr(jieba, "redis_client", locks)
        Jieba(dataset).update_texts(
            [Document(page_content="gamma", metadata={"doc_id": "node-3"})],
            KeywordTableWriter(caller),
            keywords_list=[["gamma"]],
        )
        assert stale_row.keyword_table == stale_data
        caller.commit()

    assert locks.triggered is True
    with sessions() as verifier:
        dataset = verifier.get(Dataset, dataset_id)
        assert dataset is not None
        row = get_dataset_keyword_table(dataset, session=verifier)
        assert row is not None
        payload = load_keyword_table(
            storage=storage,
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            storage_type=row.data_source_type,
            data=row.keyword_table,
        )
        assert payload is not None
        assert payload["__data__"]["table"] == {
            "alpha": {"node-1"},
            "beta": {"node-2"},
            "gamma": {"node-3"},
        }
    if storage_type == "file":
        assert len(storage.files) == 1


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_read_current_reads_after_repeatable_read_snapshot(
    mysql_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    sessions = _repeatable_read_sessions(mysql_session)
    tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    storage = KeywordStorage()
    monkeypatch.setattr(jieba, "storage", storage)
    monkeypatch.setattr(jieba, "redis_client", ImmediateLocks())
    monkeypatch.setattr(jieba.dify_config, "KEYWORD_DATA_SOURCE_TYPE", storage_type)
    with sessions.begin() as session:
        session.add(Dataset(id=dataset_id, tenant_id=tenant_id, name="Keyword read", created_by=str(uuid4())))
        session.add_all(
            [
                _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-1"),
                _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-2"),
            ]
        )

    with sessions() as seed:
        dataset = seed.get(Dataset, dataset_id)
        assert dataset is not None
        Jieba(dataset).update_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            KeywordTableWriter(seed),
            keywords_list=[["alpha"]],
        )
        seed.commit()

    with sessions() as caller:
        dataset = caller.get(Dataset, dataset_id)
        assert dataset is not None
        stale_row = get_dataset_keyword_table(dataset, session=caller)
        assert stale_row is not None
        stale_data = stale_row.keyword_table

        with sessions.begin() as writer:
            concurrent_dataset = writer.get(Dataset, dataset_id)
            assert concurrent_dataset is not None
            Jieba(concurrent_dataset).update_texts(
                [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                KeywordTableWriter(writer),
                keywords_list=[["beta"]],
            )

        keyword = Jieba(dataset)
        assert [
            document.metadata["doc_id"]
            for document in keyword.search("beta", store=SQLAlchemyRetrievalRepository(session_factory=sessions))
        ] == ["node-2"]
        assert stale_row.keyword_table == stale_data
        caller.commit()


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_delete_current_reads_a_row_created_after_repeatable_read_snapshot(
    mysql_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    sessions = _repeatable_read_sessions(mysql_session)
    tenant_id = str(uuid4())
    dataset_id = str(uuid4())
    storage = KeywordStorage()
    monkeypatch.setattr(jieba, "storage", storage)
    monkeypatch.setattr(jieba.dify_config, "KEYWORD_DATA_SOURCE_TYPE", storage_type)
    with sessions.begin() as session:
        session.add(Dataset(id=dataset_id, tenant_id=tenant_id, name="Keyword delete", created_by=str(uuid4())))
        session.add(_segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id="node-1"))

    with sessions() as caller:
        dataset = caller.get(Dataset, dataset_id)
        assert dataset is not None
        assert get_dataset_keyword_table(dataset, session=caller) is None

        def commit_concurrent_create() -> None:
            with sessions() as writer:
                concurrent_dataset = writer.get(Dataset, dataset_id)
                assert concurrent_dataset is not None
                Jieba(concurrent_dataset).update_texts(
                    [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
                    KeywordTableWriter(writer),
                    keywords_list=[["alpha"]],
                )
                writer.commit()

        locks = CommitOnFirstLock(commit_concurrent_create)
        monkeypatch.setattr(jieba, "redis_client", locks)
        Jieba(dataset).delete(commit_deletion=lambda: KeywordTableRepository(sessions).delete_keyword_table(dataset))
        caller.commit()

    assert locks.triggered is True
    with sessions() as verifier:
        assert verifier.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == dataset_id)) is None
    assert storage.files == {}


def test_enable_waits_for_uncommitted_disable_after_redis_unlock(
    mysql_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A segment writer must see the deletion even if a transaction-bound writer released Redis early."""
    sessions = _repeatable_read_sessions(mysql_session)
    workers = _repeatable_read_sessions(mysql_session)
    monkeypatch.setattr(jieba, "redis_client", ImmediateLocks())
    monkeypatch.setattr(jieba.dify_config, "KEYWORD_DATA_SOURCE_TYPE", "database")
    tenant_id, dataset_id = str(uuid4()), str(uuid4())
    with sessions.begin() as seed:
        seed.add(Dataset(id=dataset_id, tenant_id=tenant_id, name="Keyword race", created_by=str(uuid4())))
        seed.add_all(
            _segment(tenant_id=tenant_id, dataset_id=dataset_id, node_id=node_id) for node_id in ("disabled", "enabled")
        )
    with sessions() as reader:
        dataset = IndexDataset.model_validate(reader.get_one(Dataset, dataset_id))
    Jieba(dataset).update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "disabled"})],
        KeywordTableRepository(sessions),
        keywords_list=[["alpha"]],
    )
    locking_read = Event()

    @event.listens_for(workers, "do_orm_execute")
    def observe_lock(state: ORMExecuteState) -> None:
        if state.is_select and "FOR UPDATE" in str(state.statement):
            locking_read.set()

    def enable() -> None:
        Jieba(dataset).update_texts(
            [Document(page_content="beta", metadata={"doc_id": "enabled"})],
            SQLAlchemySegmentRepository(session_factory=workers).keywords,
            keywords_list=[["beta"]],
        )

    with ThreadPoolExecutor(max_workers=1) as pool, sessions() as caller:
        Jieba(dataset).update_texts([], KeywordTableWriter(caller), deleted_ids=["disabled"])
        result = pool.submit(enable)
        # A stale non-locking read would already have captured alpha by the time
        # the worker attempts its first locking read during persistence.
        assert locking_read.wait(timeout=10)
        caller.commit()
        result.result(timeout=10)

    with sessions() as verifier:
        row = verifier.scalars(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == dataset_id)).one()
        payload = load_keyword_table(
            storage=KeywordStorage(),
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            storage_type=row.data_source_type,
            data=row.keyword_table,
        )
        assert payload is not None
        assert payload["__data__"]["table"] == {"beta": {"enabled"}}
