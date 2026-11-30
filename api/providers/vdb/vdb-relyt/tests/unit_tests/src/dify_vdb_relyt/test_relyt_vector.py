import json
import sys
from collections.abc import Generator
from contextlib import contextmanager
from types import SimpleNamespace, TracebackType
from unittest.mock import MagicMock, patch

import dify_vdb_relyt.relyt_vector as relyt_module
import pytest
from dify_vdb_relyt.relyt_vector import RelytConfig
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.sql.elements import TextClause
from sqlalchemy.types import UserDefinedType

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from core.rag.models.document import Document
from models.dataset import Dataset


@pytest.fixture(autouse=True)
def _stub_relyt_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide the optional vector SQL type without requiring its SDK installation."""
    pgvecto_rs = FakeModule("pgvecto_rs")
    pgvecto_rs_sqlalchemy = FakeModule("pgvecto_rs.sqlalchemy")

    class VECTOR(UserDefinedType[list[float]]):
        def __init__(self, dim: int) -> None:
            self.dim = dim

    pgvecto_rs_sqlalchemy.VECTOR = VECTOR
    monkeypatch.setitem(sys.modules, "pgvecto_rs", pgvecto_rs)
    monkeypatch.setitem(sys.modules, "pgvecto_rs.sqlalchemy", pgvecto_rs_sqlalchemy)


class _FakeResult:
    def __init__(self, rows: list[tuple[str]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[tuple[str]]:
        return self.rows


class _FakeSession:
    def __init__(self, rows: tuple[tuple[str], ...] = ()) -> None:
        self.result = _FakeResult(list(rows))
        self.statements: list[TextClause] = []
        self.parameters: list[dict[str, str | list[str]] | None] = []

    def execute(self, statement: TextClause, parameters: dict[str, str | list[str]] | None = None) -> _FakeResult:
        self.statements.append(statement)
        self.parameters.append(parameters)
        return self.result

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        pass

    @contextmanager
    def begin(self) -> Generator["_FakeSession"]:
        yield self


def _patch_both(monkeypatch: pytest.MonkeyPatch, session: _FakeSession) -> None:
    """Return the same recording session for both SQLAlchemy construction paths."""

    def session_factory(bind: Engine) -> _FakeSession:
        return session

    monkeypatch.setattr(relyt_module, "Session", session_factory)
    monkeypatch.setattr(relyt_module, "sessionmaker", session_factory)


def _config() -> RelytConfig:
    return RelytConfig(host="localhost", port=5432, user="postgres", password="secret", database="relyt")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("host", "", "config RELYT_HOST is required"),
        ("port", 0, "config RELYT_PORT is required"),
        ("user", "", "config RELYT_USER is required"),
        ("password", "", "config RELYT_PASSWORD is required"),
        ("database", "", "config RELYT_DATABASE is required"),
    ],
)
def test_relyt_config_validation(field: str, value: str | int, message: str) -> None:
    values = _config().model_dump()
    values[field] = value
    with pytest.raises(ValidationError, match=message):
        relyt_module.RelytConfig.model_validate(values)


def test_init_get_type_and_create_delegate(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = MagicMock()
    monkeypatch.setattr(relyt_module, "create_engine", MagicMock(return_value=engine))
    vector = relyt_module.RelytVector("collection_1", _config(), group_id="group-1")
    vector.create_collection = MagicMock()
    vector.add_texts = MagicMock()
    docs = [Document(page_content="hello", metadata={"doc_id": "seg-1"})]

    vector.create(docs, [[0.1, 0.2]])

    assert vector.get_type() == relyt_module.VectorType.RELYT
    assert vector._url == "postgresql+psycopg2://postgres:secret@localhost:5432/relyt"
    assert vector.embedding_dimension == 2
    vector.create_collection.assert_called_once_with(2)
    vector.add_texts.assert_called_once_with(docs, [[0.1, 0.2]])


@pytest.mark.usefixtures("setup_mock_redis")
def test_create_collection_cache_and_sql_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cold collection emits its DDL and leaves a cache marker that skips the next creation."""
    cache: dict[str, int] = {}

    def set_cached(key: str, value: int, *, ex: int) -> None:
        """Store the collection marker when given a positive expiry."""
        assert ex > 0
        cache[key] = value

    monkeypatch.setattr(relyt_module.redis_client, "get", cache.get)
    monkeypatch.setattr(relyt_module.redis_client, "set", set_cached)

    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()

    session = _FakeSession()
    _patch_both(monkeypatch, session)
    vector.create_collection(3)
    executed_sql = [str(statement) for statement in session.statements]
    assert any("DROP TABLE IF EXISTS" in sql for sql in executed_sql)
    assert any("CREATE TABLE IF NOT EXISTS" in sql for sql in executed_sql)
    assert any("CREATE INDEX" in sql for sql in executed_sql)
    assert cache["vector_indexing_collection_1"] == 1

    session.statements.clear()
    vector.create_collection(3)
    assert not session.statements


def test_add_texts_and_metadata_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector._group_id = "group-1"
    vector.client = MagicMock()

    begin_ctx = MagicMock()
    begin_ctx.__enter__.return_value = None
    begin_ctx.__exit__.return_value = None
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = None
    conn.begin.return_value = begin_ctx
    vector.client.connect.return_value = conn

    monkeypatch.setattr(relyt_module.uuid, "uuid1", MagicMock(side_effect=["id-1", "id-2"]))
    docs = [
        Document(page_content="a", metadata={"doc_id": "d-1"}),
        Document(page_content="b", metadata={"doc_id": "d-2"}),
    ]
    ids = vector.add_texts(docs, [[0.1], [0.2]])

    assert ids == ["id-1", "id-2"]
    assert conn.execute.call_count >= 1
    first_insert_values = conn.execute.call_args.args[0].compile().params
    assert "group_id" in str(first_insert_values)

    session = _FakeSession((("id-a",), ("id-b",)))
    monkeypatch.setattr(relyt_module, "Session", lambda _client: session)
    assert vector.get_ids_by_metadata_field("document_id", "doc-1") == ["id-a", "id-b"]
    assert session.parameters == [{"key": "document_id", "value": "doc-1"}]

    session = _FakeSession()
    monkeypatch.setattr(relyt_module, "Session", lambda _client: session)
    assert vector.get_ids_by_metadata_field("document_id", "doc-1") is None
    assert session.parameters == [{"key": "document_id", "value": "doc-1"}]


# 1. delete_by_uuids: success and connect error
def test_delete_by_uuids_success_and_connect_error() -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    with pytest.raises(ValueError, match="No ids provided"):
        vector.delete_by_uuids(None)
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = None
    begin_ctx = MagicMock()
    begin_ctx.__enter__.return_value = None
    begin_ctx.__exit__.return_value = None
    conn.begin.return_value = begin_ctx
    vector.client.connect.return_value = conn
    assert vector.delete_by_uuids(["id-1"]) is True
    vector.client.connect.side_effect = RuntimeError("boom")
    assert vector.delete_by_uuids(["id-1"]) is False


# 2. delete_by_metadata_field calls delete_by_uuids
def test_delete_by_metadata_field_calls_delete_by_uuids() -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    vector.get_ids_by_metadata_field = MagicMock(return_value=["id-1"])
    vector.delete_by_uuids = MagicMock(return_value=True)
    vector.delete_by_metadata_field("document_id", "doc-1")
    vector.delete_by_uuids.assert_called_once_with(["id-1"])


# 3. delete_by_ids translates to uuids
def test_delete_by_ids_translates_to_uuids(monkeypatch: pytest.MonkeyPatch) -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    session = _FakeSession((("uuid-1",), ("uuid-2",)))
    monkeypatch.setattr(relyt_module, "Session", lambda _client: session)
    vector.delete_by_uuids = MagicMock(return_value=True)
    vector.delete_by_ids(["doc-1", "doc-2"])
    assert session.parameters == [{"doc_ids": ["doc-1", "doc-2"]}]
    vector.delete_by_uuids.assert_called_once_with(["uuid-1", "uuid-2"])


# 4. text_exists True
def test_text_exists_true(monkeypatch: pytest.MonkeyPatch) -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    session = _FakeSession((("id-1",),))
    monkeypatch.setattr(relyt_module, "Session", lambda _client: session)
    assert vector.text_exists("doc-1") is True
    assert session.parameters == [{"doc_id": "doc-1"}]


# 5. text_exists False
def test_text_exists_false(monkeypatch: pytest.MonkeyPatch) -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    session = _FakeSession()
    monkeypatch.setattr(relyt_module, "Session", lambda _client: session)
    assert vector.text_exists("doc-1") is False
    assert session.parameters == [{"doc_id": "doc-1"}]


# 6. similarity_search_with_score_by_vector returns Documents and scores
@pytest.mark.parametrize(
    ("metadata_filter", "expected_condition"),
    [
        pytest.param(
            {"document_id": ["doc-1"], "group_id": ["g-1"]},
            "metadata->>'document_id' = 'doc-1' AND metadata->>'group_id' = 'g-1'",
            id="single-value",
        ),
        pytest.param(
            {"document_id": ["doc-1", "doc-2"], "group_id": ["g-1", "g-2"]},
            "metadata->>'document_id' in ('doc-1', 'doc-2') AND metadata->>'group_id' in ('g-1', 'g-2')",
            id="multiple-values",
        ),
        pytest.param(
            {"document_id": ["doc-1", "doc-2"], "group_id": ["g-1"]},
            "metadata->>'document_id' in ('doc-1', 'doc-2') AND metadata->>'group_id' = 'g-1'",
            id="mixed-value-counts",
        ),
    ],
)
def test_similarity_search_with_score_by_vector(
    monkeypatch: pytest.MonkeyPatch,
    metadata_filter: dict[str, list[str]],
    expected_condition: str,
) -> None:
    """Given nonempty ID filters, emit correctly quoted predicates and return documents with scores."""
    engine = MagicMock()
    monkeypatch.setattr(relyt_module, "create_engine", lambda *_args, **_kwargs: engine)
    vector = relyt_module.RelytVector("collection_1", _config(), group_id="group-1")
    result_rows = [
        SimpleNamespace(document="doc-a", metadata={"doc_id": "1"}, distance=0.1),
        SimpleNamespace(document="doc-b", metadata={"doc_id": "2"}, distance=0.8),
    ]
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = None
    conn.execute.return_value.fetchall.return_value = result_rows
    engine.connect.return_value = conn
    similarities = vector.similarity_search_with_score_by_vector([0.1, 0.2], k=2, filter=metadata_filter)
    assert len(similarities) == 2
    assert similarities[0][0].page_content == "doc-a"
    executed_sql = str(conn.execute.call_args.args[0])
    assert f"WHERE {expected_condition}" in executed_sql
    assert "''document_id''" not in executed_sql
    assert "''group_id''" not in executed_sql


# 7. search_by_vector filters by score and ids
def test_search_by_vector_filters_by_score_and_ids() -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    vector.similarity_search_with_score_by_vector = MagicMock(
        return_value=[
            (Document(page_content="a", metadata={"doc_id": "1"}), 0.1),
            (Document(page_content="b", metadata={}), 0.9),
        ]
    )
    docs = vector.search_by_vector([0.1], top_k=2, score_threshold=0.5, document_ids_filter=["d-1"])
    assert len(docs) == 1
    assert vector.search_by_full_text("query") == []


# 8. delete commits session
def test_delete_drops_table(monkeypatch: pytest.MonkeyPatch) -> None:
    vector = relyt_module.RelytVector.__new__(relyt_module.RelytVector)
    vector._collection_name = "collection_1"
    vector.client = MagicMock()
    vector.embedding_dimension = 3
    session = _FakeSession()
    _patch_both(monkeypatch, session)
    vector.delete()
    assert len(session.statements) == 1


def test_relyt_factory_existing_and_generated_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = relyt_module.RelytVectorFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(relyt_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(relyt_module.dify_config, "RELYT_HOST", "localhost")
    monkeypatch.setattr(relyt_module.dify_config, "RELYT_PORT", 5432)
    monkeypatch.setattr(relyt_module.dify_config, "RELYT_USER", "postgres")
    monkeypatch.setattr(relyt_module.dify_config, "RELYT_PASSWORD", "secret")
    monkeypatch.setattr(relyt_module.dify_config, "RELYT_DATABASE", "relyt")

    with patch.object(relyt_module, "RelytVector", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=MagicMock(), session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=MagicMock(), session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].kwargs["collection_name"] == "EXISTING_COLLECTION"
    assert vector_cls.call_args_list[1].kwargs["collection_name"] == "AUTO_COLLECTION"
    assert dataset_without_index.index_struct is not None
