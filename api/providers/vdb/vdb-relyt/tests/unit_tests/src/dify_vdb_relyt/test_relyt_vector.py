import json
import sqlite3
import sys
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import dify_vdb_relyt.relyt_vector as relyt_module
import pytest
from dify_vdb_relyt.relyt_vector import RelytConfig
from pydantic import ValidationError
from sqlalchemy import JSON, create_engine, event, inspect, text

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from core.rag.models.document import Document
from models.dataset import Dataset


@pytest.fixture(autouse=True)
def _stub_relyt_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide the optional vector SQL type without requiring its SDK installation."""
    pgvecto_rs = FakeModule("pgvecto_rs")
    pgvecto_rs_sqlalchemy = FakeModule("pgvecto_rs.sqlalchemy")

    class VECTOR(JSON):
        def __init__(self, dim: int) -> None:
            super().__init__()

    pgvecto_rs_sqlalchemy.VECTOR = VECTOR
    monkeypatch.setitem(sys.modules, "pgvecto_rs", pgvecto_rs)
    monkeypatch.setitem(sys.modules, "pgvecto_rs.sqlalchemy", pgvecto_rs_sqlalchemy)


def _config() -> RelytConfig:
    return RelytConfig(host="localhost", port=5432, user="postgres", password="secret", database="relyt")


@pytest.fixture
def sql_vector(monkeypatch: pytest.MonkeyPatch) -> Iterator[relyt_module.RelytVector]:
    """Bind the provider to an isolated SQLite collection with three distinguishable records."""
    engine = create_engine("sqlite://")
    monkeypatch.setattr(relyt_module, "create_engine", lambda _url: engine)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE collection_1 (id TEXT PRIMARY KEY, document TEXT, metadata JSON, embedding JSON)"
            )
            connection.execute(
                text("INSERT INTO collection_1 (id, metadata) VALUES (:id, :metadata)"),
                [{"id": f"uuid-{i}", "metadata": json.dumps({"doc_id": f"doc-{i}"})} for i in (1, 2, 3)],
            )
        yield relyt_module.RelytVector("collection_1", _config(), group_id="group-1")
    finally:
        engine.dispose()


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
def test_create_collection_cache_and_sql_execution(
    monkeypatch: pytest.MonkeyPatch, sql_vector: relyt_module.RelytVector
) -> None:
    """A cold collection emits Relyt DDL; a cached collection leaves its existing rows intact."""
    cache: dict[str, int] = {}
    dialect_ddl: list[str] = []

    def set_cached(key: str, value: int, *, ex: int) -> None:
        """Store the collection marker when given a positive expiry."""
        assert ex > 0
        cache[key] = value

    def execute_relyt_ddl(cursor: sqlite3.Cursor, statement: str, parameters: object, context: object) -> bool:
        """Execute the table definition without its storage option; record the Relyt-only index DDL."""
        sql = " ".join(statement.split())
        if sql.endswith(" using heap;"):
            dialect_ddl.append(sql)
            cursor.execute(sql.removesuffix(" using heap;"))
            return True
        if "USING vectors(" in sql:
            dialect_ddl.append(sql)
            return True
        return False

    monkeypatch.setattr(relyt_module.redis_client, "get", cache.get)
    monkeypatch.setattr(relyt_module.redis_client, "set", set_cached)
    event.listen(sql_vector.client, "do_execute", execute_relyt_ddl)
    sql_vector.create_collection(3)

    table, index = dialect_ddl
    assert 'CREATE TABLE IF NOT EXISTS "collection_1"' in table
    assert "embedding vector(3) NOT NULL" in table
    assert 'CREATE INDEX collection_1_embedding_index ON "collection_1" USING vectors(embedding vector_l2_ops)' in index
    assert cache["vector_indexing_collection_1"] == 1

    with sql_vector.client.begin() as connection:
        assert connection.exec_driver_sql("SELECT id FROM collection_1").all() == []
        connection.exec_driver_sql("INSERT INTO collection_1 VALUES ('keep', 'document', '{}', '[1,2,3]')")
    dialect_ddl.clear()
    sql_vector.create_collection(3)
    with sql_vector.client.connect() as connection:
        assert connection.exec_driver_sql("SELECT id FROM collection_1").scalars().all() == ["keep"]
    assert not dialect_ddl


def test_add_texts_and_metadata_queries(sql_vector: relyt_module.RelytVector) -> None:
    """Inserted document IDs can be found by their shared metadata; unknown values return no IDs."""
    docs = [
        Document(page_content="a", metadata={"doc_id": "d-1", "document_id": "shared"}),
        Document(page_content="b", metadata={"doc_id": "d-2", "document_id": "shared"}),
    ]
    ids = sql_vector.add_texts(docs, [[0.1], [0.2]])

    with sql_vector.client.connect() as connection:
        saved = connection.exec_driver_sql(
            "SELECT id, document, metadata->>'group_id' FROM collection_1 WHERE document IS NOT NULL ORDER BY document"
        ).all()
    assert saved == [(ids[0], "a", "group-1"), (ids[1], "b", "group-1")]
    assert set(sql_vector.get_ids_by_metadata_field("document_id", "shared") or []) == set(ids)
    assert sql_vector.get_ids_by_metadata_field("document_id", "missing") is None


def test_delete_by_uuids_success_and_connect_error(sql_vector: relyt_module.RelytVector) -> None:
    """Reject missing IDs, delete only the requested row and report a failed connection."""
    with pytest.raises(ValueError, match="No ids provided"):
        sql_vector.delete_by_uuids(None)

    assert sql_vector.delete_by_uuids(["uuid-1"]) is True
    with sql_vector.client.connect() as connection:
        remaining = connection.exec_driver_sql("SELECT id FROM collection_1 ORDER BY id").scalars().all()
    assert remaining == ["uuid-2", "uuid-3"]

    def fail_checkout(*_args: object) -> None:
        """Fail the next connection checkout before the delete can run."""
        raise RuntimeError("connection unavailable")

    event.listen(sql_vector.client, "checkout", fail_checkout)
    assert sql_vector.delete_by_uuids(["uuid-2"]) is False


def test_delete_by_metadata_field(sql_vector: relyt_module.RelytVector) -> None:
    """Deleting by document ID leaves the other documents in the collection."""
    sql_vector.delete_by_metadata_field("doc_id", "doc-2")

    with sql_vector.client.connect() as connection:
        remaining = connection.exec_driver_sql("SELECT id FROM collection_1 ORDER BY id").scalars().all()
    assert remaining == ["uuid-1", "uuid-3"]


def test_delete_by_ids_translates_to_uuids(sql_vector: relyt_module.RelytVector) -> None:
    """Only rows whose document IDs occur in the PostgreSQL array are deleted."""

    def execute_array_lookup(
        cursor: sqlite3.Cursor, statement: str, parameters: tuple[object, ...], context: object
    ) -> bool:
        """Adapt PostgreSQL array membership to SQLite's JSON table, preserving the predicate and bound values."""
        if "= ANY(?)" in statement:
            (doc_ids,) = parameters
            cursor.execute(statement.replace("= ANY(?)", "IN (SELECT value FROM json_each(?))"), (json.dumps(doc_ids),))
            return True
        return False

    event.listen(sql_vector.client, "do_execute", execute_array_lookup)
    sql_vector.delete_by_ids(["doc-1", "doc-2"])
    with sql_vector.client.connect() as connection:
        assert connection.exec_driver_sql("SELECT id FROM collection_1").scalars().all() == ["uuid-3"]


def test_text_exists_true(sql_vector: relyt_module.RelytVector) -> None:
    assert sql_vector.text_exists("doc-2") is True


def test_text_exists_false(sql_vector: relyt_module.RelytVector) -> None:
    assert sql_vector.text_exists("missing") is False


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


def test_search_by_vector_filters_by_score_and_ids(sql_vector: relyt_module.RelytVector) -> None:
    """Exclude a closer match from another document and a distant match from the requested document."""
    sql_vector.add_texts(
        [
            Document(page_content="near", metadata={"document_id": "d-1"}),
            Document(page_content="far", metadata={"document_id": "d-1"}),
            Document(page_content="other", metadata={"document_id": "d-2"}),
        ],
        [[0.2], [1.0], [0.1]],
    )

    def execute_vector_search(
        cursor: sqlite3.Cursor, statement: str, parameters: tuple[object, ...], context: object
    ) -> bool:
        """Skip Relyt's SET statements, use 1D distance and decode JSON metadata as the driver would."""
        query = statement[statement.index("SELECT") :]
        cursor.row_factory = lambda _, row: (row[0], json.loads(row[1]), row[2])
        cursor.execute(query.replace("embedding <-> ?", "abs((embedding ->> 0) - (? ->> 0))"), parameters)
        return True

    event.listen(sql_vector.client, "do_execute", execute_vector_search)
    docs = sql_vector.search_by_vector([0.1], top_k=2, score_threshold=0.5, document_ids_filter=["d-1"])
    assert [doc.page_content for doc in docs] == ["near"]
    # Callers threshold, rerank and merge on metadata["score"]; it must be the similarity, not absent.
    assert docs[0].metadata["score"] == pytest.approx(0.9)
    assert sql_vector.search_by_full_text("query") == []


def test_delete_drops_table(sql_vector: relyt_module.RelytVector) -> None:
    """Dropping the collection through a real Session preserves other tables."""
    with sql_vector.client.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE neighbor (id TEXT)")

    sql_vector.delete()

    assert not inspect(sql_vector.client).has_table("collection_1")
    assert inspect(sql_vector.client).has_table("neighbor")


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
