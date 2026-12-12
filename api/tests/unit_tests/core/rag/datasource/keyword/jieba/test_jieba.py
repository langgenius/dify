import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from threading import Event, Lock, Thread

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql import Select

from core.rag.datasource.keyword.jieba import jieba as jieba_module
from core.rag.datasource.keyword.jieba.jieba import Jieba, KeywordSearchDiagnostics
from core.rag.models.document import Document
from models.dataset import ChildChunk, Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.dataset_read_repository import get_dataset_keyword_table
from repositories.knowledge.keyword_table_repository import load_dataset_keyword_table, load_keyword_table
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

    @contextmanager
    def lock(self, name: str, *, timeout: int) -> Generator[None]:
        assert timeout == 600
        assert not self.held
        self.acquired.append(name)
        self.held = True
        try:
            yield
        finally:
            self.held = False


@dataclass
class BlockingKeywordLocks:
    locks: dict[str, Lock] = field(default_factory=dict)
    attempts: dict[str, int] = field(default_factory=dict)
    guard: Lock = field(default_factory=Lock)
    second_attempt: Event = field(default_factory=Event)

    @contextmanager
    def lock(self, name: str, *, timeout: int) -> Generator[None]:
        assert timeout == 600
        with self.guard:
            lock = self.locks.setdefault(name, Lock())
            self.attempts[name] = self.attempts.get(name, 0) + 1
            if self.attempts[name] == 2:
                self.second_attempt.set()
        lock.acquire()
        try:
            yield
        finally:
            lock.release()


@dataclass
class KeywordRuntime:
    session: Session
    dataset: Dataset
    storage: KeywordStorage
    locks: KeywordLocks
    extracted: list[tuple[str, int]]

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

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", storage)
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


def child(node_id: str, parent: DocumentSegment, *, content: str) -> ChildChunk:
    return ChildChunk(
        tenant_id=parent.tenant_id,
        dataset_id=parent.dataset_id,
        document_id=parent.document_id,
        segment_id=parent.id,
        position=1,
        content=content,
        word_count=len(content),
        created_by="author",
        index_node_id=node_id,
        index_node_hash=f"hash-{node_id}",
    )


def single_connection_sessions(sqlite_engine: Engine) -> tuple[Engine, sessionmaker[Session]]:
    engine = create_engine(
        sqlite_engine.url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.1,
    )
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def test_create_extracts_keywords_and_persists_the_shared_format(runtime: KeywordRuntime) -> None:
    chunk = segment("node-1")
    foreign = segment("node-1", tenant_id="tenant-2")
    runtime.session.add_all([chunk, foreign])
    keyword = Jieba(runtime.dataset)
    result = keyword.create(
        [Document(page_content="中文 alpha ignored", metadata={"doc_id": "node-1"})], runtime.session
    )
    runtime.session.commit()

    assert result is keyword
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
    keyword.add_texts(
        [
            Document(page_content="automatic", metadata={"doc_id": "node-1"}),
            Document(page_content="ignored", metadata={"doc_id": "node-2"}),
        ],
        runtime.session,
        keywords_list=[[], ["manual"]],
    )
    runtime.session.commit()
    assert runtime.table() == {"automatic": {"node-1"}, "manual": {"node-2"}}
    assert runtime.extracted == [("automatic", 2)]
    assert chunks[0].keywords == ["automatic"]
    assert chunks[1].keywords == ["manual"]


def test_delete_ids_preserves_unrelated_entries(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.add_texts(
        [
            Document(page_content="shared first", metadata={"doc_id": "node-1"}),
            Document(page_content="shared second", metadata={"doc_id": "node-2"}),
        ],
        runtime.session,
    )
    runtime.session.commit()
    keyword.delete_by_ids(["node-1"], runtime.session)
    runtime.session.commit()
    assert runtime.table() == {"shared": {"node-2"}, "second": {"node-2"}}
    assert keyword.text_exists("node-1", session=runtime.session) is False
    assert keyword.text_exists("node-2", session=runtime.session) is True
    keyword.delete_by_ids(["node-2"], runtime.session)
    runtime.session.commit()
    assert runtime.table() == {}
    assert keyword.text_exists("node-2", session=runtime.session) is False


def test_delete_without_an_existing_table_is_idempotent(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)
    assert keyword.text_exists("missing", session=runtime.session) is False
    keyword.delete_by_ids(["missing"], runtime.session)
    runtime.session.commit()
    keyword.delete_by_ids(["missing"], runtime.session)
    runtime.session.commit()
    assert runtime.table() == {}


def test_search_preserves_ranking_and_document_filters(runtime: KeywordRuntime) -> None:
    first, second = segment("node-1"), segment("node-2")
    second.document_id = "document-2"
    runtime.session.add_all([first, second])
    keyword = Jieba(runtime.dataset)
    keyword.add_texts(
        [
            Document(page_content="alpha", metadata={"doc_id": "node-1"}),
            Document(page_content="alpha beta", metadata={"doc_id": "node-2"}),
        ],
        runtime.session,
    )
    runtime.session.commit()
    documents = keyword.search("alpha beta", session=runtime.session, top_k=2)
    assert [doc.metadata["doc_id"] for doc in documents] == ["node-2", "node-1"]
    documents = keyword.search("alpha beta", session=runtime.session, top_k=2, document_ids_filter=["document-1"])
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
    keyword.add_texts(
        [
            Document(page_content="alpha", metadata={"doc_id": "node-1"}),
            Document(page_content="alpha beta", metadata={"doc_id": "node-2"}),
        ],
        runtime.session,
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

    event.listen(runtime.session, "do_orm_execute", capture_segment_reads)
    event.listen(runtime.session, "loaded_as_persistent", capture_loaded_segments)
    try:
        documents = keyword.search(
            "alpha beta",
            session=runtime.session,
            top_k=1,
            document_ids_filter=document_ids_filter,
        )
    finally:
        event.remove(runtime.session, "do_orm_execute", capture_segment_reads)
        event.remove(runtime.session, "loaded_as_persistent", capture_loaded_segments)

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
    keyword.add_texts([Document(page_content="中文 alpha", metadata={"doc_id": "node-1"})], runtime.session)
    runtime.session.commit()

    payload = load_dataset_keyword_table(runtime.dataset, storage=runtime.storage, session=runtime.session)
    assert payload is not None
    assert payload["__data__"]["table"] == {"中文": ["node-1"], "alpha": ["node-1"]}
    assert runtime.table() == {"中文": {"node-1"}, "alpha": {"node-1"}}
    assert keyword.text_exists("node-1", session=runtime.session)
    assert [doc.metadata["doc_id"] for doc in keyword.search("中文", session=runtime.session)] == ["node-1"]

    keyword.add_texts([Document(page_content="alpha", metadata={"doc_id": "node-2"})], runtime.session)
    keyword.delete_by_ids(["node-1"], runtime.session)
    runtime.session.commit()
    assert runtime.table() == {"alpha": {"node-2"}}
    assert not keyword.text_exists("node-1", session=runtime.session)
    assert [doc.metadata["doc_id"] for doc in keyword.search("alpha", session=runtime.session)] == ["node-2"]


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


def test_search_materializes_ranked_child_hits_and_applies_document_filter(runtime: KeywordRuntime) -> None:
    first_parent, second_parent = segment("parent-1"), segment("parent-2")
    second_parent.document_id = "document-2"
    runtime.session.add_all([first_parent, second_parent])
    runtime.session.flush()
    runtime.session.add_all(
        [
            child("child-1", first_parent, content="alpha beta"),
            child("child-2", second_parent, content="alpha"),
        ]
    )
    keyword = Jieba(runtime.dataset)
    keyword.add_texts(
        [
            Document(page_content="alpha beta", metadata={"doc_id": "child-1"}),
            Document(page_content="alpha", metadata={"doc_id": "child-2"}),
        ],
        runtime.session,
    )
    runtime.session.commit()

    documents = keyword.search("alpha beta", session=runtime.session, top_k=2)
    assert [document.metadata["doc_id"] for document in documents] == ["child-1", "child-2"]
    assert [document.page_content for document in documents] == ["alpha beta", "alpha"]
    filtered = keyword.search("alpha beta", session=runtime.session, top_k=1, document_ids_filter=["document-2"])
    assert [document.metadata["doc_id"] for document in filtered] == ["child-2"]
    assert keyword.search("alpha beta", session=runtime.session, top_k=2, document_ids_filter=[]) == []
    assert first_parent.keywords is None
    assert second_parent.keywords is None


@pytest.mark.parametrize(
    ("keyword_hits", "materialized", "filter_applied", "status", "filtered_out", "unresolved"),
    [
        (0, 0, False, "empty_valid", 0, 0),
        (0, 0, True, "empty_valid", 0, 0),
        (2, 2, False, "ok", 0, 0),
        (2, 2, True, "ok", 0, 0),
        (2, 1, False, "partial", 0, 1),
        (2, 0, False, "broken_empty", 0, 2),
        (2, 1, True, "filter_indeterminate", None, None),
        (2, 0, True, "filter_indeterminate", None, None),
    ],
)
def test_keyword_search_diagnostics_classify_known_and_ambiguous_outcomes(
    keyword_hits: int,
    materialized: int,
    filter_applied: bool,
    status: str,
    filtered_out: int | None,
    unresolved: int | None,
) -> None:
    """Distinguish empty matches and known missing rows from concurrent filtered misses."""
    diagnostics = KeywordSearchDiagnostics.from_counts(
        keyword_hits=keyword_hits, materialized=materialized, filter_applied=filter_applied
    )
    assert asdict(diagnostics) == {
        "keyword_hits": keyword_hits,
        "materialized": materialized,
        "filtered_out": filtered_out,
        "unresolved": unresolved,
        "filter_applied": filter_applied,
        "status": status,
    }


@pytest.mark.parametrize("filtered", [False, True])
def test_search_keeps_partial_results_and_logs_accurate_diagnostics(
    runtime: KeywordRuntime, caplog: pytest.LogCaptureFixture, filtered: bool
) -> None:
    runtime.session.add(segment("present-node"))
    keyword = Jieba(runtime.dataset)
    keyword.add_texts(
        [
            Document(page_content="shared", metadata={"doc_id": "present-node"}),
            Document(page_content="shared", metadata={"doc_id": "missing-node"}),
        ],
        runtime.session,
    )
    runtime.session.commit()
    caplog.set_level(logging.DEBUG, logger=jieba_module.__name__)

    documents = keyword.search(
        "shared", session=runtime.session, top_k=2, **({"document_ids_filter": ["document-1"]} if filtered else {})
    )

    assert [document.metadata["doc_id"] for document in documents] == ["present-node"]
    records = [record for record in caplog.records if record.name == jieba_module.__name__]
    if filtered:
        assert not records
        return
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    diagnostics = vars(records[0])["keyword_search_diagnostics"]
    assert diagnostics == {
        "keyword_hits": 2,
        "materialized": 1,
        "filtered_out": 0,
        "unresolved": 1,
        "filter_applied": False,
        "status": "partial",
    }


def test_empty_keyword_hits_skip_materialization_queries(runtime: KeywordRuntime, sqlite_engine: Engine) -> None:
    statements: list[str] = []

    def record_sql(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        """Record the statement emitted by the SQLAlchemy cursor without changing it."""
        statements.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record_sql)
    try:
        result = Jieba(runtime.dataset)._search_with_diagnostics("unmatched", session=runtime.session)
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_sql)

    assert result.results == []
    assert result.diagnostics.status == "empty_valid"
    assert not any(
        "FROM child_chunks" in statement or "FROM document_segments" in statement for statement in statements
    )


def test_delete_removes_the_database_record_and_file(runtime: KeywordRuntime) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.create([Document(page_content="alpha", metadata={"doc_id": "node-1"})], runtime.session)
    runtime.session.commit()
    keyword.delete(session=runtime.session)
    assert runtime.session.scalar(select(DatasetKeywordTable)) is None
    assert runtime.storage.files == {}


def test_mutation_does_not_replace_an_unreadable_table(
    runtime: KeywordRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    keyword = Jieba(runtime.dataset)
    keyword.create([Document(page_content="original", metadata={"doc_id": "node-1"})], runtime.session)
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
        keyword.add_texts([Document(page_content="replacement", metadata={"doc_id": "node-1"})], runtime.session)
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
    keyword.create([Document(page_content="original", metadata={"doc_id": "node-1"})], runtime.session)
    runtime.session.commit()

    def unexpected_extractor() -> None:
        pytest.fail("Index cleanup must not initialize the text extractor")

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", unexpected_extractor)
    keyword.delete_by_ids(["node-1"], runtime.session)
    runtime.session.commit()
    assert runtime.table() == {}


@pytest.mark.parametrize("storage_type", ["database", "file"])
@pytest.mark.parametrize("consumer", ["search", "text_exists"])
def test_read_uses_the_callers_checked_out_connection(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
    consumer: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    engine, sessions = single_connection_sessions(sqlite_engine)
    try:
        with sessions.begin() as session:
            session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
            session.add(segment("node-1"))
        with sessions() as seed:
            dataset = seed.get(Dataset, "dataset-1")
            assert dataset is not None
            Jieba(dataset).add_texts(
                [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
                seed,
                keywords_list=[["alpha"]],
            )
            seed.commit()

        with sessions() as caller:
            dataset = caller.get(Dataset, "dataset-1")
            assert dataset is not None
            assert caller.in_transaction()
            keyword = Jieba(dataset)
            if consumer == "search":
                assert [document.metadata["doc_id"] for document in keyword.search("alpha", session=caller)] == [
                    "node-1"
                ]
            else:
                assert keyword.text_exists("node-1", session=caller)
            assert locks.held is False
    finally:
        engine.dispose()


def test_reads_do_not_wait_for_the_keyword_writer_lock(runtime: KeywordRuntime) -> None:
    runtime.session.add(segment("node-1"))
    keyword = Jieba(runtime.dataset)
    keyword.add_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})], runtime.session, keywords_list=[["alpha"]]
    )
    runtime.session.commit()
    writer_locks = list(runtime.locks.acquired)

    # A writer holds the dataset lock for a whole indexing batch; KeywordLocks
    # rejects a second acquisition, as an exclusive Redis lock would block it.
    with runtime.locks.lock("keyword_indexing_lock_dataset-1", timeout=600):
        documents = keyword.search("alpha", session=runtime.session)
        assert [document.metadata["doc_id"] for document in documents] == ["node-1"]
        assert keyword.text_exists("node-1", session=runtime.session) is True

    assert runtime.locks.acquired == [*writer_locks, "keyword_indexing_lock_dataset-1"]


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_caller_can_refresh_latest_table_before_reusing_a_session(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = KeywordLocks()
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
        session.add_all([segment("node-1"), segment("node-2"), segment("node-3")])

    with sqlite_session_factory() as seed:
        dataset = seed.get(Dataset, "dataset-1")
        assert dataset is not None
        Jieba(dataset).add_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            seed,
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
            Jieba(concurrent_dataset).add_texts(
                [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                concurrent_writer,
                keywords_list=[["beta"]],
            )
            concurrent_writer.commit()

        caller.expire_all()
        keyword = Jieba(dataset)
        assert keyword.text_exists("node-2", session=caller)
        assert [document.metadata["doc_id"] for document in keyword.search("beta", session=caller)] == ["node-2"]
        keyword.add_texts(
            [Document(page_content="gamma", metadata={"doc_id": "node-3"})],
            caller,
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
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
        session.add_all([segment("node-1"), segment("node-2")])

    with sqlite_session_factory() as seed:
        dataset = seed.get(Dataset, "dataset-1")
        assert dataset is not None
        Jieba(dataset).add_texts(
            [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
            seed,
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
            Jieba(concurrent_dataset).add_texts(
                [Document(page_content="beta", metadata={"doc_id": "node-2"})],
                concurrent_writer,
                keywords_list=[["beta"]],
            )
            concurrent_writer.commit()

        assert stale_row.keyword_table == stale_data
        Jieba(dataset).delete(session=caller)
        caller.commit()

    with sqlite_session_factory() as verifier:
        assert verifier.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1")) is None
    assert keyword_storage.files == {}


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_two_committed_sessions_preserve_both_keyword_updates(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    keyword_storage = KeywordStorage()
    locks = BlockingKeywordLocks()
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", keyword_storage)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
        session.add_all([segment("node-1"), segment("node-2")])

    first_flushed = Event()
    allow_first_commit = Event()
    errors: list[Exception] = []

    def mutate(node_id: str, keyword_value: str, *, wait_before_commit: bool) -> None:
        try:
            with sqlite_session_factory() as session:
                dataset = session.get(Dataset, "dataset-1")
                assert dataset is not None
                Jieba(dataset).add_texts(
                    [Document(page_content=keyword_value, metadata={"doc_id": node_id})],
                    session,
                    keywords_list=[[keyword_value]],
                )
                if wait_before_commit:
                    first_flushed.set()
                    assert allow_first_commit.wait(timeout=5)
                session.commit()
        except Exception as error:
            errors.append(error)
            first_flushed.set()
            allow_first_commit.set()

    first = Thread(target=mutate, args=("node-1", "alpha"), kwargs={"wait_before_commit": True})
    second = Thread(target=mutate, args=("node-2", "beta"), kwargs={"wait_before_commit": False})
    first.start()
    assert first_flushed.wait(timeout=5)
    allow_first_commit.set()
    first.join(timeout=5)
    second.start()
    second.join(timeout=5)

    assert not first.is_alive()
    assert not second.is_alive()
    assert errors == []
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
        assert payload["__data__"]["table"] == {"alpha": {"node-1"}, "beta": {"node-2"}}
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
    monkeypatch.setattr(jieba_module, "redis_client", locks)
    monkeypatch.setattr(jieba_module, "storage", keyword_storage)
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
            Jieba(dataset).add_texts(
                [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
                caller,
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

    keyword.add_texts(
        [Document(page_content="alpha", metadata={"doc_id": "node-1"})],
        runtime.session,
        keywords_list=[["alpha"]],
    )
    keyword.add_texts(
        [Document(page_content="beta", metadata={"doc_id": "node-2"})],
        runtime.session,
        keywords_list=[["beta"]],
    )

    assert runtime.locks.held is False
    assert len(runtime.locks.acquired) == 2
    runtime.session.commit()
    assert runtime.table() == {"alpha": {"node-1"}, "beta": {"node-2"}}
