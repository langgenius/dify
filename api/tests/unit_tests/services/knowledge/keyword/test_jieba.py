from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql import Select

from extensions.application_services.knowledge import build_index_maintenance
from models.dataset import Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_keyword_table
from repositories.knowledge.keyword_table_repository import KeywordTableRepository, KeywordTableWriter
from repositories.knowledge.retrieval.retrieval_source_repository import SQLAlchemyRetrievalRepository
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from services.knowledge.entities.document import Document
from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.keyword import jieba
from services.knowledge.keyword.jieba import Jieba, load_keyword_table
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_dataset


@dataclass
class KeywordStorage:
    files: dict[str, bytes] = field(default_factory=dict)
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)

    def load_once(self, key: str) -> bytes:
        self.reads.append(key)
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    def exists(self, key: str) -> bool:
        return key in self.files

    def save(self, key: str, data: bytes) -> None:
        self.files[key] = data
        self.writes.append(key)

    def delete(self, key: str) -> None:
        del self.files[key]


@dataclass
class KeywordLocks:
    acquired: list[str] = field(default_factory=list)
    held: bool = False
    valid: bool = True

    def reacquire(self) -> bool:
        return self.held and self.valid

    @contextmanager
    def lock(self, name: str, *, timeout: int) -> Generator[jieba.KeywordLease]:
        assert timeout == 600
        assert not self.held
        self.acquired.append(name)
        self.held = True
        try:
            yield self
        finally:
            self.held = False


@dataclass
class BlockingKeywordLocks:
    locks: dict[str, Lock] = field(default_factory=dict)
    attempts: dict[str, int] = field(default_factory=dict)
    guard: Lock = field(default_factory=Lock)
    second_attempt: Event = field(default_factory=Event)

    def reacquire(self) -> bool:
        return True

    @contextmanager
    def lock(self, name: str, *, timeout: int) -> Generator[jieba.KeywordLease]:
        assert timeout == 600
        with self.guard:
            lock = self.locks.setdefault(name, Lock())
            self.attempts[name] = self.attempts.get(name, 0) + 1
            if self.attempts[name] == 2:
                self.second_attempt.set()
        lock.acquire()
        try:
            yield self
        finally:
            lock.release()


@dataclass
class KeywordRuntime:
    session: Session
    dataset: Dataset
    storage: KeywordStorage
    locks: KeywordLocks
    extracted: list[tuple[str, int]]

    @property
    def reader(self) -> SQLAlchemyRetrievalRepository:
        """Search committed state using the same database as this test's writer."""
        return SQLAlchemyRetrievalRepository(session_factory=sessionmaker(bind=self.session.get_bind()))

    def table(self) -> dict[str, set[str]]:
        row = get_dataset_keyword_table(self.dataset, session=self.session)
        assert row is not None
        payload = load_keyword_table(
            storage=self.storage,
            tenant_id=self.dataset.tenant_id,
            dataset_id=self.dataset.id,
            storage_type=row.data_source_type,
            data=row.keyword_table,
        )
        assert payload is not None
        return payload["__data__"]["table"]


@pytest.fixture(params=["database", "file"])
def runtime(request: pytest.FixtureRequest, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> KeywordRuntime:
    storage = KeywordStorage()
    locks = KeywordLocks()
    extracted: list[tuple[str, int]] = []

    class KeywordExtractor:
        def extract_keywords(self, text: str, keyword_number: int = 10) -> set[str]:
            extracted.append((text, keyword_number))
            return set(text.split()[:keyword_number])

    monkeypatch.setattr(jieba, "JiebaKeywordTableHandler", KeywordExtractor)
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=request.param)
    dataset = make_dataset(name="Test", created_by="author", keyword_number=2)
    sqlite_session.add(dataset)
    sqlite_session.commit()
    return KeywordRuntime(sqlite_session, dataset, storage, locks, extracted)


def segment(node_id: str, *, tenant_id: str = "tenant-1") -> DocumentSegment:
    return DocumentSegment(
        tenant_id=tenant_id,
        dataset_id="dataset-1",
        document_id="document-1",
        position=1,
        content=node_id,
        word_count=len(node_id),
        tokens=0,
        created_by="author",
        index_node_id=node_id,
    )


def single_connection_sessions(sqlite_engine: Engine) -> tuple[Engine, sessionmaker[Session]]:
    engine = create_engine(
        sqlite_engine.url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.1,
    )
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def test_unsupported_keyword_store(runtime: KeywordRuntime, monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, KEYWORD_STORE="unknown")
    with pytest.raises(ValueError, match="Keyword store unknown is not supported"):
        Jieba(runtime.dataset)


def test_add_texts_extracts_keywords_and_persists_the_shared_format(runtime: KeywordRuntime) -> None:
    chunk = segment("node-1")
    foreign = segment("node-1", tenant_id="tenant-2")
    runtime.session.add_all([chunk, foreign])
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="中文 alpha ignored", metadata={"doc_id": "node-1"})],
        KeywordTableWriter(runtime.session),
    )
    runtime.session.commit()

    assert set(chunk.keywords) == {"中文", "alpha"}
    assert foreign.keywords is None
    assert runtime.table() == {"中文": {"node-1"}, "alpha": {"node-1"}}
    assert runtime.extracted == [("中文 alpha ignored", 2)]
    assert runtime.locks.acquired == ["keyword_indexing_lock_dataset-1"]
    assert runtime.locks.held is False
    row = get_dataset_keyword_table(runtime.dataset, session=runtime.session)
    assert row is not None
    payload = load_keyword_table(
        storage=runtime.storage,
        tenant_id=runtime.dataset.tenant_id,
        dataset_id=runtime.dataset.id,
        storage_type=row.data_source_type,
        data=row.keyword_table,
    )
    assert payload is not None
    assert payload["__type__"] == "keyword_table"
    assert payload["__data__"]["index_id"] == "dataset-1"
    if row.data_source_type == "file":
        assert row.keyword_table == ""
        assert runtime.storage.writes == ["keyword_files/tenant-1/dataset-1.txt"]
    else:
        assert runtime.storage.reads == []
        assert runtime.storage.writes == []


def test_add_uses_manual_keywords_and_extracts_empty_selections(runtime: KeywordRuntime) -> None:
    chunks = [segment("node-1"), segment("node-2")]
    runtime.session.add_all(chunks)
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [
            Document(page_content="automatic", metadata={"doc_id": "node-1"}),
            Document(page_content="ignored", metadata={"doc_id": "node-2"}),
        ],
        KeywordTableWriter(runtime.session),
        keywords_list=[[], ["manual"]],
    )
    runtime.session.commit()
    assert runtime.table() == {"automatic": {"node-1"}, "manual": {"node-2"}}
    assert runtime.extracted == [("automatic", 2)]
    assert chunks[0].keywords == ["automatic"]
    assert chunks[1].keywords == ["manual"]


def test_delete_ids_preserves_unrelated_entries(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [
            Document(page_content="shared first", metadata={"doc_id": "node-1"}),
            Document(page_content="shared second", metadata={"doc_id": "node-2"}),
        ],
        KeywordTableWriter(runtime.session),
    )
    runtime.session.commit()
    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["node-1"])
    runtime.session.commit()
    assert runtime.table() == {"shared": {"node-2"}, "second": {"node-2"}}

    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["node-2"])
    runtime.session.commit()
    assert runtime.table() == {}


def test_delete_without_an_existing_table_is_idempotent(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)

    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["missing"])
    runtime.session.commit()
    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["missing"])
    runtime.session.commit()
    assert runtime.table() == {}


def test_search_preserves_ranking_and_document_filters(runtime: KeywordRuntime) -> None:
    first, second = segment("node-1"), segment("node-2")
    second.document_id = "document-2"
    runtime.session.add_all([first, second])
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [
            Document(page_content="alpha", metadata={"doc_id": "node-1"}),
            Document(page_content="alpha beta", metadata={"doc_id": "node-2"}),
        ],
        KeywordTableWriter(runtime.session),
    )
    runtime.session.commit()
    documents = keyword.search("alpha beta", store=runtime.reader, top_k=2)
    assert [doc.metadata["doc_id"] for doc in documents] == ["node-2", "node-1"]
    documents = keyword.search("alpha beta", store=runtime.reader, top_k=2, document_ids_filter=["document-1"])
    assert [doc.metadata["doc_id"] for doc in documents] == ["node-1"]


@pytest.mark.parametrize(("document_ids_filter", "expects_match"), [(["document-1"], True), ([], False)])
def test_filtered_search_projects_candidates_and_materializes_only_scoped_top_k_matches(
    runtime: KeywordRuntime,
    document_ids_filter: list[str],
    expects_match: bool,
) -> None:
    """Project candidate IDs, then materialize only scoped top-k segment rows.

    Precondition: the matched node ID also exists outside the active tenant,
    dataset, and document. Postcondition: only the owned top-k row enters the
    session, while an empty document filter materializes no segment rows.
    """
    owned_unmatched, owned_match = segment("node-1"), segment("node-2")
    wrong_document = segment("node-2")
    wrong_document.document_id = "document-2"
    wrong_tenant = segment("node-2", tenant_id="tenant-2")
    wrong_dataset = segment("node-2")
    wrong_dataset.dataset_id = "dataset-2"
    runtime.session.add_all([owned_unmatched, owned_match, wrong_document, wrong_tenant, wrong_dataset])
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [
            Document(page_content="alpha", metadata={"doc_id": "node-1"}),
            Document(page_content="alpha beta", metadata={"doc_id": "node-2"}),
        ],
        KeywordTableWriter(runtime.session),
    )
    runtime.session.commit()
    owned_match_id = owned_match.id
    runtime.session.expunge_all()

    segment_reads: list[Select[tuple[object, ...]]] = []
    loaded_segments: list[DocumentSegment] = []

    def capture_segment_reads(state: ORMExecuteState) -> None:
        """Record segment SELECTs from the session event without changing execution."""
        if (
            state.is_select
            and isinstance(state.statement, Select)
            and any(description.get("entity") is DocumentSegment for description in state.statement.column_descriptions)
        ):
            segment_reads.append(state.statement)

    def capture_loaded_segments(_session: Session, instance: object) -> None:
        """Record full segment objects materialized by this session."""
        if isinstance(instance, DocumentSegment):
            loaded_segments.append(instance)

    sessions = sessionmaker(bind=runtime.session.get_bind())
    event.listen(sessions, "do_orm_execute", capture_segment_reads)
    event.listen(sessions, "loaded_as_persistent", capture_loaded_segments)
    try:
        documents = keyword.search(
            "alpha beta",
            store=SQLAlchemyRetrievalRepository(session_factory=sessions),
            top_k=1,
            document_ids_filter=document_ids_filter,
        )
    finally:
        event.remove(sessions, "do_orm_execute", capture_segment_reads)
        event.remove(sessions, "loaded_as_persistent", capture_loaded_segments)

    assert len(segment_reads) == (2 if expects_match else 1)
    candidate_read = segment_reads[0]
    assert len(candidate_read.column_descriptions) == 1
    assert candidate_read.column_descriptions[0]["expr"] is DocumentSegment.index_node_id
    if expects_match:
        assert segment_reads[1].column_descriptions[0]["expr"] is DocumentSegment
    assert [document.metadata["doc_id"] for document in documents] == (["node-2"] if expects_match else [])
    assert [loaded_segment.id for loaded_segment in loaded_segments] == ([owned_match_id] if expects_match else [])


def test_read_only_postings_remain_lists_and_support_subsequent_mutation(runtime: KeywordRuntime) -> None:
    runtime.session.add_all([segment("node-1"), segment("node-2")])
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="中文 alpha", metadata={"doc_id": "node-1"})], KeywordTableWriter(runtime.session)
    )
    runtime.session.commit()

    inputs = runtime.reader.keyword_inputs(IndexDataset.model_validate(runtime.dataset), document_ids=None)
    assert inputs is not None
    storage_type, data, _ = inputs
    payload = load_keyword_table(
        storage=runtime.storage,
        tenant_id=runtime.dataset.tenant_id,
        dataset_id=runtime.dataset.id,
        storage_type=storage_type,
        data=data,
        decode_sets=False,
    )
    assert payload is not None
    assert payload["__data__"]["table"] == {"中文": ["node-1"], "alpha": ["node-1"]}
    assert runtime.table() == {"中文": {"node-1"}, "alpha": {"node-1"}}

    assert [doc.metadata["doc_id"] for doc in keyword.search("中文", store=runtime.reader)] == ["node-1"]

    keyword.update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-2"})], KeywordTableWriter(runtime.session)
    )
    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["node-1"])
    runtime.session.commit()
    assert runtime.table() == {"alpha": {"node-2"}}

    assert [doc.metadata["doc_id"] for doc in keyword.search("alpha", store=runtime.reader)] == ["node-2"]


@pytest.mark.parametrize("decode_sets", [True, False])
@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_keyword_decoder_handles_missing_and_invalid_payloads(storage_type: str, decode_sets: bool) -> None:
    storage = KeywordStorage()
    assert (
        load_keyword_table(
            storage=storage,
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            storage_type=storage_type,
            data=None,
            decode_sets=decode_sets,
        )
        is None
    )
    storage.files["keyword_files/tenant-1/dataset-1.txt"] = b"invalid json"
    with pytest.raises(ValueError, match="[Ee]xpecting|unexpected"):
        load_keyword_table(
            storage=storage,
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            storage_type=storage_type,
            data="invalid json",
            decode_sets=decode_sets,
        )


def test_delete_removes_the_database_record_and_file(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})], KeywordTableWriter(runtime.session)
    )
    runtime.session.commit()
    store = KeywordTableRepository(sessionmaker(bind=runtime.session.get_bind()))
    keyword.delete(commit_deletion=lambda: store.delete_keyword_table(runtime.dataset))
    assert runtime.session.scalar(select(DatasetKeywordTable)) is None
    assert runtime.storage.files == {}


@pytest.mark.parametrize("runtime", ["file"], indirect=True)
def test_failed_file_cleanup_cannot_resurrect_postings(
    runtime: KeywordRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh table must ignore the old file when its SQL deletion committed before a storage error."""
    keyword = Jieba(runtime.dataset)
    store = KeywordTableRepository(sessionmaker(bind=runtime.session.get_bind()))
    keyword.update_texts([Document(page_content="alpha", metadata={"doc_id": "node-1"})], store)

    def fail_delete(_key: str) -> None:
        assert runtime.locks.held
        raise OSError("storage unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(runtime.storage, "delete", fail_delete)
        with pytest.raises(OSError, match="storage unavailable"):
            keyword.delete(commit_deletion=lambda: store.delete_keyword_table(runtime.dataset))
    assert runtime.storage.files
    keyword.update_texts([Document(page_content="beta", metadata={"doc_id": "node-2"})], store)
    assert runtime.table() == {"beta": {"node-2"}}


def test_mutation_does_not_replace_an_unreadable_table(
    runtime: KeywordRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="original", metadata={"doc_id": "node-1"})], KeywordTableWriter(runtime.session)
    )
    runtime.session.commit()
    row = get_dataset_keyword_table(runtime.dataset, session=runtime.session)
    assert row is not None
    stored_files = dict(runtime.storage.files)
    writes = list(runtime.storage.writes)
    if row.data_source_type == "database":
        row.keyword_table = "invalid json"
        runtime.session.commit()
        expected_error = ValueError
    else:

        def fail_read(_key: str) -> bytes:
            raise OSError("storage unavailable")

        monkeypatch.setattr(runtime.storage, "load_once", fail_read)
        expected_error = OSError
    with pytest.raises(expected_error):
        keyword.update_texts(
            [Document(page_content="replacement", metadata={"doc_id": "node-1"})], KeywordTableWriter(runtime.session)
        )
    runtime.session.rollback()
    assert runtime.storage.files == stored_files
    assert runtime.storage.writes == writes
    assert runtime.locks.held is False
    if row.data_source_type == "database":
        assert row.keyword_table == "invalid json"


def test_deletion_does_not_initialize_the_keyword_extractor(
    runtime: KeywordRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="original", metadata={"doc_id": "node-1"})], KeywordTableWriter(runtime.session)
    )
    runtime.session.commit()

    def unexpected_extractor() -> None:
        pytest.fail("Index cleanup must not initialize the text extractor")

    monkeypatch.setattr(jieba, "JiebaKeywordTableHandler", unexpected_extractor)
    keyword.update_texts([], KeywordTableWriter(runtime.session), deleted_ids=["node-1"])
    runtime.session.commit()
    assert runtime.table() == {}


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_reads_fit_a_single_connection_pool(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    engine, sessions = single_connection_sessions(sqlite_engine)
    try:
        with sessions.begin() as session:
            session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
            session.add(segment("node-1"))
        with sessions() as seed:
            dataset = seed.get(Dataset, "dataset-1")
            assert dataset is not None
            Jieba(dataset).update_texts(
                [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
                KeywordTableWriter(seed),
                keywords_list=[["alpha"]],
            )
            seed.commit()

        with sessions() as caller:
            dataset = caller.get(Dataset, "dataset-1")
            assert dataset is not None
            assert caller.in_transaction()
            keyword = Jieba(dataset)
            caller.close()
            assert [
                document.metadata["doc_id"]
                for document in keyword.search("alpha", store=SQLAlchemyRetrievalRepository(session_factory=sessions))
            ] == ["node-1"]
            assert locks.held is False
    finally:
        engine.dispose()


def test_reads_do_not_wait_for_the_keyword_writer_lock(runtime: KeywordRuntime) -> None:
    runtime.session.add(segment("node-1"))
    keyword = Jieba(runtime.dataset)
    keyword.update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
        KeywordTableWriter(runtime.session),
        keywords_list=[["alpha"]],
    )
    runtime.session.commit()
    writer_locks = list(runtime.locks.acquired)

    # A writer holds the dataset lock for a whole indexing batch; KeywordLocks
    # rejects a second acquisition, as an exclusive Redis lock would block it.
    with runtime.locks.lock("keyword_indexing_lock_dataset-1", timeout=600):
        documents = keyword.search("alpha", store=runtime.reader)
        assert [document.metadata["doc_id"] for document in documents] == ["node-1"]

    assert runtime.locks.acquired == [*writer_locks, "keyword_indexing_lock_dataset-1"]


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_caller_can_refresh_latest_table_before_reusing_a_session(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
        session.add_all([segment("node-1"), segment("node-2"), segment("node-3")])

    with sqlite_session_factory() as seed:
        dataset = seed.get(Dataset, "dataset-1")
        assert dataset is not None
        Jieba(dataset).update_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            KeywordTableWriter(seed),
            keywords_list=[["alpha"]],
        )
        seed.commit()

    with sqlite_session_factory() as caller:
        dataset = caller.get(Dataset, "dataset-1")
        assert dataset is not None
        stale_row = get_dataset_keyword_table(dataset, session=caller)
        assert stale_row is not None
        caller.commit()

        with sqlite_session_factory() as concurrent_writer:
            concurrent_dataset = concurrent_writer.get(Dataset, "dataset-1")
            assert concurrent_dataset is not None
            Jieba(concurrent_dataset).update_texts(
                [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                KeywordTableWriter(concurrent_writer),
                keywords_list=[["beta"]],
            )
            concurrent_writer.commit()

        caller.expire_all()
        keyword = Jieba(dataset)

        assert [
            document.metadata["doc_id"]
            for document in keyword.search(
                "beta", store=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
            )
        ] == ["node-2"]
        keyword.update_texts(
            [Document(page_content="gamma", metadata={"doc_id": "node-3"})],
            KeywordTableWriter(caller),
            keywords_list=[["gamma"]],
        )
        caller.commit()

    with sqlite_session_factory() as verifier:
        dataset = verifier.get(Dataset, "dataset-1")
        assert dataset is not None
        row = get_dataset_keyword_table(dataset, session=verifier)
        assert row is not None
        payload = load_keyword_table(
            storage=keyword_storage,
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            storage_type=row.data_source_type,
            data=row.keyword_table,
        )
        assert payload is not None
        assert payload["__data__"]["table"] == {
            "alpha": {"node-1"},
            "beta": {"node-2"},
            "gamma": {"node-3"},
        }


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_delete_refreshes_stale_row_and_reclaims_the_latest_file(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
        session.add_all([segment("node-1"), segment("node-2")])

    with sqlite_session_factory() as seed:
        dataset = seed.get(Dataset, "dataset-1")
        assert dataset is not None
        Jieba(dataset).update_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            KeywordTableWriter(seed),
            keywords_list=[["alpha"]],
        )
        seed.commit()

    with sqlite_session_factory() as caller:
        dataset = caller.get(Dataset, "dataset-1")
        assert dataset is not None
        stale_row = get_dataset_keyword_table(dataset, session=caller)
        assert stale_row is not None
        stale_data = stale_row.keyword_table
        caller.commit()

        with sqlite_session_factory() as concurrent_writer:
            concurrent_dataset = concurrent_writer.get(Dataset, "dataset-1")
            assert concurrent_dataset is not None
            Jieba(concurrent_dataset).update_texts(
                [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                KeywordTableWriter(concurrent_writer),
                keywords_list=[["beta"]],
            )
            concurrent_writer.commit()

        assert stale_row.keyword_table == stale_data
        Jieba(dataset).delete(
            commit_deletion=lambda: KeywordTableRepository(sqlite_session_factory).delete_keyword_table(dataset)
        )
        caller.commit()

    with sqlite_session_factory() as verifier:
        assert verifier.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1")) is None
    assert keyword_storage.files == {}


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_disable_and_enable_different_documents_commit_under_the_same_keyword_lock(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = BlockingKeywordLocks()
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    dataset = make_dataset(indexing_technique="economy")
    second_segment = segment("node-2")
    second_segment.document_id = "document-2"
    with sqlite_session_factory.begin() as session:
        session.add_all([dataset, segment("node-1"), second_segment])
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    keyword = Jieba(dataset)
    keyword.update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
        repository.keywords,
        keywords_list=[["alpha"]],
    )
    locks.attempts.clear()
    before_commit = Event()
    allow_commit = Event()
    maintenance = build_index_maintenance(sqlite_session_factory)

    def pause_disable(_session: Session) -> None:
        if not before_commit.is_set():
            before_commit.set()
            assert allow_commit.wait(timeout=5)

    event.listen(sqlite_session_factory, "before_commit", pause_disable)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            disable = pool.submit(ParagraphIndexProcessor().clean, dataset, ["node-1"], maintenance=maintenance)
            try:
                assert before_commit.wait(timeout=5)
                enable = pool.submit(
                    keyword.update_texts,
                    [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                    repository.keywords,
                    keywords_list=[["beta"]],
                )
                assert locks.second_attempt.wait(timeout=5)
                assert locks.locks["keyword_indexing_lock_dataset-1"].locked()
                assert not enable.done()
            finally:
                allow_commit.set()
            disable.result()
            enable.result()
    finally:
        event.remove(sqlite_session_factory, "before_commit", pause_disable)

    with sqlite_session_factory() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        row = get_dataset_keyword_table(dataset, session=session)
        assert row is not None
        payload = load_keyword_table(
            storage=keyword_storage,
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            storage_type=row.data_source_type,
            data=row.keyword_table,
        )
        assert payload is not None
        assert payload["__data__"]["table"] == {"beta": {"node-2"}}
        segments = session.scalars(
            select(DocumentSegment)
            .where(DocumentSegment.dataset_id == "dataset-1")
            .order_by(DocumentSegment.index_node_id)
        ).all()
        assert [segment.keywords for segment in segments] == [["alpha"], ["beta"]]
    if storage_type == "file":
        assert len(keyword_storage.files) == 1


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_write_uses_the_callers_checked_out_connection(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba, "redis_client", locks)
    monkeypatch.setattr(jieba, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    engine, sessions = single_connection_sessions(sqlite_engine)
    try:
        with sessions.begin() as session:
            session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
            session.add(segment("node-1"))

        with sessions() as caller:
            dataset = caller.get(Dataset, "dataset-1")
            assert dataset is not None
            assert caller.in_transaction()
            Jieba(dataset).update_texts(
                [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
                KeywordTableWriter(caller),
                keywords_list=[["alpha"]],
            )
            assert locks.acquired == ["keyword_indexing_lock_dataset-1"]
            caller.commit()
            assert locks.held is False

        with sessions() as verifier:
            dataset = verifier.get(Dataset, "dataset-1")
            assert dataset is not None
            row = get_dataset_keyword_table(dataset, session=verifier)
            assert row is not None
            payload = load_keyword_table(
                storage=keyword_storage,
                tenant_id=dataset.tenant_id,
                dataset_id=dataset.id,
                storage_type=row.data_source_type,
                data=row.keyword_table,
            )
            assert payload is not None
            assert payload["__data__"]["table"] == {"alpha": {"node-1"}}
    finally:
        engine.dispose()


def test_repeated_writes_in_one_transaction_reuse_uncommitted_table(runtime: KeywordRuntime) -> None:
    runtime.session.add_all([segment("node-1"), segment("node-2")])
    keyword = Jieba(runtime.dataset)

    keyword.update_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
        KeywordTableWriter(runtime.session),
        keywords_list=[["alpha"]],
    )
    keyword.update_texts(
        [Document(page_content="beta", metadata={"doc_id": "node-2"})],
        KeywordTableWriter(runtime.session),
        keywords_list=[["beta"]],
    )

    assert runtime.locks.held is False
    assert len(runtime.locks.acquired) == 2
    runtime.session.commit()
    assert runtime.table() == {"alpha": {"node-1"}, "beta": {"node-2"}}


def test_deleted_dataset_retries_file_cleanup_after_sql_commit(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deleted dataset's retry can reclaim its file without the original keyword row."""
    from enums.knowledge import IndexStructureType
    from tasks.clean_dataset_task import _clean_index

    dataset = make_dataset(indexing_technique="economy")
    sqlite_session.add(DatasetKeywordTable(dataset_id=dataset.id, data_source_type="file", keyword_table=""))
    sqlite_session.commit()
    key = jieba.keyword_file_key(dataset.tenant_id, dataset.id)
    calls: list[str] = []

    class Storage:
        def delete(self, name: str) -> None:
            calls.append(name)
            if len(calls) == 1:
                raise TimeoutError("delete timed out")
            if len(calls) > 2:
                raise FileNotFoundError(name)

    monkeypatch.setattr(jieba, "storage", Storage())
    monkeypatch.setattr(jieba, "redis_client", KeywordLocks())
    with pytest.raises(TimeoutError):
        _clean_index(dataset, IndexStructureType.PARAGRAPH_INDEX)
    assert sqlite_session.scalar(select(DatasetKeywordTable)) is None
    sqlite_session.rollback()
    _clean_index(dataset, IndexStructureType.PARAGRAPH_INDEX)
    assert calls == [key, key]
    _clean_index(dataset, IndexStructureType.PARAGRAPH_INDEX)


def test_expired_lease_cannot_publish_postings(runtime: KeywordRuntime) -> None:
    runtime.locks.valid = False
    with pytest.raises(jieba.KnowledgeIndexingLeaseLostError):
        Jieba(runtime.dataset, locks=runtime.locks).update_texts(
            [Document(page_content="text", metadata={"doc_id": "node"})],
            KeywordTableWriter(runtime.session),
            keywords_list=[["text"]],
        )
    assert not runtime.storage.files
    assert runtime.session.scalar(select(DatasetKeywordTable)) is None


def test_lost_lease_before_commit_rolls_back_keyword_postings(sqlite_session_factory: sessionmaker[Session]) -> None:
    dataset = make_dataset()
    with sqlite_session_factory.begin() as session:
        session.add_all([dataset, segment("node")])

    def expired() -> None:
        raise jieba.KnowledgeIndexingLeaseLostError("replaced")

    store = KeywordTableRepository(sqlite_session_factory)
    with pytest.raises(jieba.KnowledgeIndexingLeaseLostError):
        store.save_keyword_table(
            jieba.DatasetRef(dataset.tenant_id, dataset.id),
            storage_type="database",
            data="{}",
            keywords={"node": ["text"]},
            verify_lease=expired,
        )
    with sqlite_session_factory() as session:
        assert session.scalar(select(DatasetKeywordTable)) is None
        assert not session.scalars(select(DocumentSegment)).one().keywords
