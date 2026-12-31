import enum
import importlib
import json
import sys
from collections import UserList
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from types import ModuleType, TracebackType
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError
from pyobvector import VECTOR, VecIndexType, cosine_distance, inner_product, l2_distance
from pyobvector.client.index_param import IndexParams
from sqlalchemy import Column, MetaData, String, Table, TextClause
from sqlalchemy.exc import SQLAlchemyError

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from core.rag.models.document import Document
from models.dataset import Dataset

if TYPE_CHECKING:
    from dify_vdb_oceanbase.oceanbase_vector import (
        OceanBaseDistanceFunc,
        OceanBaseInsertRow,
        OceanBaseMappedRow,
        OceanBaseVector,
        OceanBaseVectorConfig,
    )

type _RawSqlRow = "OceanBaseMappedRow | Sequence[str | int | None]"


@dataclass
class _FakeRowCountResult:
    rowcount: int


class _ParamRow:
    """Row-like object mimicking SQLAlchemy's Row, which exposes columns via ``_mapping``."""

    def __init__(self, **columns: str | int) -> None:
        self._mapping: dict[str, str | int] = columns


class _FakeRawSqlResult:
    def __init__(
        self,
        rows: Sequence[_RawSqlRow] = (),
        *,
        fetchone_result: tuple[str] | None = None,
    ) -> None:
        self._rows = list(rows)
        self._fetchone_result = fetchone_result

    def __iter__(self) -> Iterator[_RawSqlRow]:
        return iter(self._rows)

    def fetchone(self) -> tuple[str] | None:
        return self._fetchone_result


class _FakeSqlResult:
    def __init__(
        self,
        id_rows: Sequence[tuple[str]] = (),
        full_text_rows: Sequence[tuple[str, str, float]] = (),
    ) -> None:
        self._id_rows = list(id_rows)
        self._full_text_rows = list(full_text_rows)

    def __iter__(self) -> Iterator[tuple[str]]:
        return iter(self._id_rows)

    def fetchall(self) -> list[tuple[str, str, float]]:
        return list(self._full_text_rows)


class _FakeSqlConnection:
    def __init__(self, engine: "_FakeSqlEngine") -> None:
        self._engine = engine

    def __enter__(self) -> "_FakeSqlConnection":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def begin(self) -> AbstractContextManager[None]:
        self._engine.begin_count += 1
        return nullcontext()

    def execute(self, statement: TextClause, parameters: Mapping[str, str]) -> _FakeSqlResult:
        self._engine.executed.append((statement.text, dict(parameters)))
        return _FakeSqlResult(
            id_rows=self._engine.id_rows,
            full_text_rows=self._engine.full_text_rows,
        )


class _FakeSqlEngine:
    def __init__(self) -> None:
        self.id_rows: list[tuple[str]] = []
        self.full_text_rows: list[tuple[str, str, float]] = []
        self.executed: list[tuple[str, dict[str, str]]] = []
        self.begin_count = 0

    def connect(self) -> _FakeSqlConnection:
        return _FakeSqlConnection(self)


class _InMemoryCache:
    """In-memory ``CollectionCache`` that records locks and cached keys with TTLs."""

    def __init__(self, preset: Sequence[str] = ()) -> None:
        self.values: dict[str, tuple[int, int | None]] = dict.fromkeys(preset, (1, None))
        self.locks: list[tuple[str, float]] = []

    def lock(self, name: str, timeout: float) -> AbstractContextManager[None]:
        self.locks.append((name, timeout))
        return nullcontext()

    def get(self, name: str) -> bytes | None:
        cached = self.values.get(name)
        return str(cached[0]).encode() if cached else None

    def set(self, name: str, value: int, ex: int) -> bool:
        self.values[name] = (value, ex)
        return True


class _FakeObVecClient:
    """In-memory ``OceanBaseClient`` recording calls and replaying configured results."""

    def __init__(
        self,
        *,
        table_exists: bool = False,
        metadata_obj: MetaData | None = None,
        raw_sql_responses: Sequence[_FakeRawSqlResult | Exception] = (),
    ) -> None:
        self._metadata_obj = metadata_obj if metadata_obj is not None else MetaData()
        self.metadata_error: Exception | None = None
        self.engine = _FakeSqlEngine()
        self.table_exists = table_exists
        self.raw_sql_responses: list[_FakeRawSqlResult | Exception] = list(raw_sql_responses)
        self.checked_tables: list[str] = []
        self.executed_raw_sql: list[str] = []
        self.created_tables: list[tuple[str, list[Column], IndexParams | None]] = []
        self.refreshed_metadata: list[list[str] | None] = []
        self.inserted_batches: list[tuple[str, list[OceanBaseInsertRow]]] = []
        self.refreshed_indexes: list[tuple[str, str]] = []
        self.get_rowcount = 0
        self.deleted_id_batches: list[tuple[str, list[str]]] = []
        self.hnsw_ef_search_values: list[int] = []
        self.ann_rows: list[tuple[str, str, float]] = []
        self.ann_queries: list[tuple[str, list[float], int, OceanBaseDistanceFunc, list[TextClause] | None]] = []
        self.dropped_tables: list[str] = []
        self.insert_error: Exception | None = None
        self.refresh_index_error: Exception | None = None
        self.get_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.ann_error: Exception | None = None
        self.drop_error: Exception | None = None

    @property
    def metadata_obj(self) -> MetaData:
        if self.metadata_error is not None:
            raise self.metadata_error
        return self._metadata_obj

    def check_table_exists(self, table_name: str) -> bool:
        self.checked_tables.append(table_name)
        return self.table_exists

    def perform_raw_text_sql(self, text_sql: str) -> _FakeRawSqlResult:
        self.executed_raw_sql.append(text_sql)
        if self.raw_sql_responses:
            response = self.raw_sql_responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return _FakeRawSqlResult()

    def prepare_index_params(self) -> IndexParams:
        return IndexParams()

    def create_table_with_index_params(
        self,
        *,
        table_name: str,
        columns: list[Column],
        vidxs: IndexParams | None = None,
    ) -> None:
        self.created_tables.append((table_name, columns, vidxs))

    def refresh_metadata(self, tables: list[str] | None = None) -> None:
        self.refreshed_metadata.append(tables)

    def insert(self, *, table_name: str, data: list["OceanBaseInsertRow"]) -> None:
        if self.insert_error is not None:
            raise self.insert_error
        self.inserted_batches.append((table_name, data))

    def refresh_index(self, *, table_name: str, index_name: str) -> None:
        if self.refresh_index_error is not None:
            raise self.refresh_index_error
        self.refreshed_indexes.append((table_name, index_name))

    def get(self, *, table_name: str, ids: str) -> _FakeRowCountResult:
        if self.get_error is not None:
            raise self.get_error
        return _FakeRowCountResult(self.get_rowcount)

    def delete(self, *, table_name: str, ids: list[str]) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted_id_batches.append((table_name, list(ids)))

    def set_ob_hnsw_ef_search(self, ob_hnsw_ef_search: int) -> None:
        self.hnsw_ef_search_values.append(ob_hnsw_ef_search)

    def ann_search(
        self,
        *,
        table_name: str,
        vec_column_name: str,
        vec_data: list[float],
        topk: int,
        distance_func: "OceanBaseDistanceFunc",
        output_column_names: list[str],
        with_dist: bool,
        where_clause: list[TextClause] | None,
    ) -> list[tuple[str, str, float]]:
        if self.ann_error is not None:
            raise self.ann_error
        self.ann_queries.append((table_name, list(vec_data), topk, distance_func, where_clause))
        return list(self.ann_rows)

    def drop_table_if_exist(self, table_name: str) -> None:
        if self.drop_error is not None:
            raise self.drop_error
        self.dropped_tables.append(table_name)


def _build_fake_pyobvector_module() -> FakeModule:
    pyobvector = FakeModule("pyobvector")

    class _FakeModuleVecIndexType(enum.IntEnum):
        HNSW = 0

    class ObVecClient:
        def __init__(self, **kwargs: str | int) -> None:
            self.init_kwargs = kwargs
            self.metadata_obj = MetaData()
            self.engine = _FakeSqlEngine()
            self.inserted_batches: list[tuple[str, list[dict[str, object]]]] = []

        def check_table_exists(self, table_name: str) -> bool:
            return False

        def insert(self, *, table_name: str, data: list[dict[str, object]]) -> None:
            self.inserted_batches.append((table_name, data))

    pyobvector.VECTOR = VECTOR
    pyobvector.ObVecClient = ObVecClient
    pyobvector.VecIndexType = VecIndexType if isinstance(VecIndexType, type) else _FakeModuleVecIndexType
    pyobvector.l2_distance = l2_distance
    pyobvector.cosine_distance = cosine_distance
    pyobvector.inner_product = inner_product
    return pyobvector


@pytest.fixture
def oceanbase_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setitem(sys.modules, "pyobvector", _build_fake_pyobvector_module())

    import dify_vdb_oceanbase.oceanbase_vector as module

    return importlib.reload(module)


def _config(
    module: ModuleType,
    *,
    metric_type: str = "l2",
    enable_hybrid_search: bool = False,
    batch_size: int = 10,
    hnsw_m: int = 16,
    hnsw_ef_construction: int = 256,
    hnsw_refresh_threshold: int = 1000,
) -> "OceanBaseVectorConfig":
    return module.OceanBaseVectorConfig(
        host="127.0.0.1",
        port=2881,
        user="root",
        password="secret",
        database="test",
        enable_hybrid_search=enable_hybrid_search,
        batch_size=batch_size,
        metric_type=metric_type,
        hnsw_m=hnsw_m,
        hnsw_ef_construction=hnsw_ef_construction,
        hnsw_refresh_threshold=hnsw_refresh_threshold,
    )


def _build_vector(
    module: ModuleType,
    *,
    collection_name: str = "collection_1",
    config: "OceanBaseVectorConfig | None" = None,
    client: _FakeObVecClient | None = None,
    cache: _InMemoryCache | None = None,
) -> tuple["OceanBaseVector", _FakeObVecClient]:
    """Build an ``OceanBaseVector`` through its public initializer with an in-memory client.

    Preconditions: ``module`` is the reloaded plugin module with the fake ``pyobvector`` installed.
    Postconditions: Returns ``(vector, client)`` initialized via ``OceanBaseVector.__init__``;
    hybrid search starts disabled unless ``config`` enables it.
    """
    resolved_config = config if config is not None else _config(module)
    resolved_client = client if client is not None else _FakeObVecClient()
    return (
        module.OceanBaseVector(collection_name, resolved_config, client=resolved_client, cache=cache),
        resolved_client,
    )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("host", "", "config OCEANBASE_VECTOR_HOST is required"),
        ("port", 0, "config OCEANBASE_VECTOR_PORT is required"),
        ("user", "", "config OCEANBASE_VECTOR_USER is required"),
        ("database", "", "config OCEANBASE_VECTOR_DATABASE is required"),
    ],
)
def test_oceanbase_config_validation(oceanbase_module: ModuleType, field: str, value: str | int, message: str) -> None:
    values = _config(oceanbase_module).model_dump()
    values[field] = value

    with pytest.raises(ValidationError, match=message):
        oceanbase_module.OceanBaseVectorConfig.model_validate(values)


def test_init_rejects_invalid_collection_name(oceanbase_module: ModuleType) -> None:
    with pytest.raises(ValueError, match="Invalid collection name"):
        oceanbase_module.OceanBaseVector("invalid-name", _config(oceanbase_module))


def test_init_defaults_to_configured_client_and_shared_redis_client(oceanbase_module: ModuleType) -> None:
    config = _config(oceanbase_module)

    vector = oceanbase_module.OceanBaseVector("collection_1", config)

    assert vector._collection_name == "collection_1"
    assert vector._config is config
    assert vector._hnsw_ef_search == -1
    assert isinstance(vector._client, oceanbase_module.ObVecClient)
    assert vector._client.init_kwargs == {
        "uri": "127.0.0.1:2881",
        "user": "root",
        "password": "secret",
        "db_name": "test",
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 3600,
        "pool_pre_ping": True,
    }
    assert vector._cache is oceanbase_module.redis_client
    assert vector._hybrid_search_enabled is False
    assert vector._fields == []


def test_default_sdk_adapter_inserts_fixed_fields(oceanbase_module: ModuleType) -> None:
    vector = oceanbase_module.OceanBaseVector("collection_1", _config(oceanbase_module))
    vector.add_texts(
        [Document(page_content="text", metadata={"doc_id": "one", "nested": {"tags": ["x"]}})],
        [[0.1, 0.2]],
    )
    assert vector._client.inserted_batches == [
        (
            "collection_1",
            [
                {
                    "id": "one",
                    "vector": [0.1, 0.2],
                    "text": "text",
                    "metadata": {"doc_id": "one", "nested": {"tags": ["x"]}},
                }
            ],
        )
    ]


def test_distance_to_score_for_supported_metrics(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="l2"))
    assert vector._distance_to_score(3.0) == pytest.approx(0.25)

    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="cosine"))
    assert vector._distance_to_score(0.2) == pytest.approx(0.8)

    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="inner_product"))
    assert vector._distance_to_score(-0.2) == pytest.approx(0.2)


def test_get_distance_func_raises_for_unknown_metric(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module).model_copy(update={"metric_type": "manhattan"}),
    )

    with pytest.raises(ValueError, match="Unsupported metric_type"):
        vector._get_distance_func()


def test_process_search_results_handles_json_and_score_threshold(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(oceanbase_module)
    rows = [
        ("doc-1", '{"doc_id":"1"}', 0.9),
        ("doc-2", "not-json", 0.8),
        ("doc-3", {"doc_id": "3"}, 0.3),
    ]

    docs = vector._process_search_results(rows, score_threshold=0.5, score_key="rank")

    assert len(docs) == 2
    assert docs[0].metadata["doc_id"] == "1"
    assert docs[0].metadata["rank"] == 0.9
    assert docs[1].metadata["rank"] == 0.8


def test_search_by_vector_validates_document_id_format(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="cosine"))

    with pytest.raises(ValueError, match="Invalid document ID format"):
        vector.search_by_vector([0.1, 0.2], document_ids_filter=["bad id"])


def test_search_by_full_text_returns_empty_when_disabled(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(oceanbase_module)

    assert vector.search_by_full_text("query") == []


def test_check_hybrid_search_support_uses_version_comment(oceanbase_module: ModuleType) -> None:
    client = _FakeObVecClient(
        raw_sql_responses=[
            _FakeRawSqlResult(fetchone_result=("OceanBase_CE 4.3.5.1 (rxxxxxxxxx) (Built Mar 18 2025)",)),
            _FakeRawSqlResult(fetchone_result=("OceanBase_CE 4.3.4.0 (rxxxxxxxxx) (Built Mar 18 2025)",)),
            _FakeRawSqlResult(fetchone_result=None),
        ]
    )
    vector, _ = _build_vector(oceanbase_module, client=client)
    vector._config = _config(oceanbase_module, enable_hybrid_search=True)

    assert vector._check_hybrid_search_support() is True
    assert vector._check_hybrid_search_support() is False
    assert vector._check_hybrid_search_support() is False


def test_init_get_type_and_field_loading(oceanbase_module: ModuleType) -> None:
    metadata = MetaData()
    Table("collection_1", metadata, Column("id", String(36)), Column("text", String(255)))
    fake_client = _FakeObVecClient(table_exists=True, metadata_obj=metadata)

    vector = oceanbase_module.OceanBaseVector("collection_1", _config(oceanbase_module), client=fake_client)

    assert vector.get_type() == "oceanbase"
    assert vector.field_exists("text") is True
    assert fake_client.checked_tables == ["collection_1"]


def test_load_collection_fields_handles_missing_table_and_exception(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)

    vector._load_collection_fields()
    assert vector._fields == []

    client.metadata_error = RuntimeError("x")
    vector._load_collection_fields()
    assert vector._fields == []


def test_create_builds_collection_and_inserts_documents(oceanbase_module: ModuleType) -> None:
    cache = _InMemoryCache()
    client = _FakeObVecClient(
        raw_sql_responses=[_FakeRawSqlResult([[None, None, None, None, None, None, "30"]])],
    )
    vector, _ = _build_vector(oceanbase_module, client=client, cache=cache)
    docs = [Document(page_content="text", metadata={"doc_id": "1"})]

    vector.create(docs, [[0.1, 0.2]])

    assert vector._vec_dim == 2
    assert client.dropped_tables == ["collection_1"]
    assert len(client.created_tables) == 1
    assert client.inserted_batches == [
        (
            "collection_1",
            [{"id": "1", "vector": [0.1, 0.2], "text": "text", "metadata": {"doc_id": "1"}}],
        )
    ]
    assert cache.values == {"vector_indexing_collection_1": (1, 3600)}


def test_create_collection_cache_and_existing_table_short_circuits(oceanbase_module: ModuleType) -> None:
    cache = _InMemoryCache(preset=["vector_indexing_collection_1"])
    vector, client = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module, metric_type="cosine", hnsw_m=16, hnsw_ef_construction=64),
        cache=cache,
    )
    vector._vec_dim = 2

    vector._create_collection()
    assert client.checked_tables == ["collection_1"]

    cache.values.clear()
    client.table_exists = True
    vector._create_collection()
    assert client.checked_tables == ["collection_1", "collection_1"]
    assert client.dropped_tables == []
    assert cache.locks == [("vector_indexing_lock_collection_1", 20)] * 2


def test_create_collection_happy_path_with_hybrid_and_index(
    oceanbase_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_FULLTEXT_PARSER", "ik")
    cache = _InMemoryCache()
    client = _FakeObVecClient(
        raw_sql_responses=[_FakeRawSqlResult([[None, None, None, None, None, None, "30"]])],
    )
    vector, _ = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module, metric_type="cosine", hnsw_m=16, hnsw_ef_construction=64),
        client=client,
        cache=cache,
    )
    vector._vec_dim = 3
    vector._hybrid_search_enabled = True

    vector._create_collection()

    assert client.dropped_tables == ["collection_1"]
    assert len(client.created_tables) == 1
    table_name, cols, vidxs = client.created_tables[0]
    assert table_name == "collection_1"
    assert [col.name for col in cols] == ["id", "vector", "text", "metadata"]
    assert vidxs is not None
    assert len(list(vidxs)) == 1
    assert any("ADD FULLTEXT INDEX" in sql for sql in client.executed_raw_sql)
    assert client.refreshed_metadata == [["collection_1"]]
    assert cache.values == {"vector_indexing_collection_1": (1, 3600)}


def _seekdb_param_row(value: str) -> _ParamRow:
    # SeekDB 1.4 drops svr_ip/svr_port, so the value column no longer sits at index 6.
    return _ParamRow(name="ob_vector_memory_limit_percentage", data_type="INT", value=value)


def test_create_collection_resolves_parameter_value_by_column_name(oceanbase_module: ModuleType) -> None:
    def _build(rows: Sequence[Sequence[_ParamRow]]) -> tuple["OceanBaseVector", _FakeObVecClient]:
        cache = _InMemoryCache()
        client = _FakeObVecClient(raw_sql_responses=[_FakeRawSqlResult(row_group) for row_group in rows])
        vector, _ = _build_vector(
            oceanbase_module,
            config=_config(oceanbase_module, metric_type="cosine", hnsw_m=16, hnsw_ef_construction=64),
            client=client,
            cache=cache,
        )
        vector._vec_dim = 2
        return vector, client

    vector, client = _build([[_seekdb_param_row("30")]])
    vector._create_collection()
    assert len(client.executed_raw_sql) == 2
    assert "ALTER SYSTEM" not in client.executed_raw_sql[0]
    assert "CREATE INDEX" in client.executed_raw_sql[1]

    vector, client = _build([[_seekdb_param_row("0"), _seekdb_param_row("30")]])
    vector._create_collection()
    assert client.executed_raw_sql[1] == "ALTER SYSTEM SET ob_vector_memory_limit_percentage = 30"


@pytest.mark.parametrize("mapping_raises", [False, True])
def test_create_collection_falls_back_when_row_mapping_is_unavailable(
    oceanbase_module: ModuleType, mapping_raises: bool
) -> None:
    class SequenceRow(UserList[str | int | None]):
        @property
        def _mapping(self) -> None:
            if mapping_raises:
                raise AttributeError("mapping unavailable")

    row = SequenceRow([None, None, None, None, None, None, "30"])
    client = _FakeObVecClient(raw_sql_responses=[_FakeRawSqlResult([row])])
    vector, _ = _build_vector(oceanbase_module, client=client, cache=_InMemoryCache())
    vector._vec_dim = 2

    vector._create_collection()

    assert len(client.created_tables) == 1


def test_create_collection_error_paths(oceanbase_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = _InMemoryCache()
    vector, client = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module, metric_type="cosine", hnsw_m=16, hnsw_ef_construction=64),
        cache=cache,
    )
    vector._vec_dim = 2
    vector._hybrid_search_enabled = True

    client.raw_sql_responses = [_FakeRawSqlResult([])]
    with pytest.raises(ValueError, match="ob_vector_memory_limit_percentage not found"):
        vector._create_collection()

    client.raw_sql_responses = [
        _FakeRawSqlResult([[None, None, None, None, None, None, "0"]]),
        RuntimeError("no privilege"),
    ]
    with pytest.raises(Exception, match="Failed to set ob_vector_memory_limit_percentage"):
        vector._create_collection()

    client.raw_sql_responses = [_FakeRawSqlResult([[None, None, None, None, None, None, "30"]])]
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_FULLTEXT_PARSER", "not-valid")
    with pytest.raises(ValueError, match="Invalid OceanBase full-text parser"):
        vector._create_collection()


def test_create_collection_fulltext_and_metadata_index_exceptions(
    oceanbase_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_FULLTEXT_PARSER", "ik")
    cache = _InMemoryCache()
    vector, client = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module, metric_type="cosine", hnsw_m=16, hnsw_ef_construction=64),
        cache=cache,
    )
    vector._vec_dim = 2
    vector._hybrid_search_enabled = True

    client.raw_sql_responses = [
        _FakeRawSqlResult([[None, None, None, None, None, None, "30"]]),
        RuntimeError("fulltext failed"),
    ]
    with pytest.raises(Exception, match="Failed to add fulltext index"):
        vector._create_collection()

    vector._hybrid_search_enabled = False
    client.raw_sql_responses = [
        _FakeRawSqlResult([[None, None, None, None, None, None, "30"]]),
        SQLAlchemyError("metadata index failed"),
    ]
    vector._create_collection()
    assert client.refreshed_metadata == [["collection_1"]]


def test_check_hybrid_search_support_false_and_exception(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)
    assert vector._check_hybrid_search_support() is False

    vector._config = _config(oceanbase_module, enable_hybrid_search=True)
    client.raw_sql_responses = [RuntimeError("boom")]
    assert vector._check_hybrid_search_support() is False


def test_add_texts_batches_refresh_and_exceptions(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(
        oceanbase_module,
        config=_config(oceanbase_module, batch_size=2, hnsw_refresh_threshold=2),
    )
    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1", "nested": {"tags": ["x", "y"]}}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
        Document(page_content="c", metadata={"doc_id": "id-3"}),
    ]

    vector.add_texts(docs, [[0.1], [0.2], [0.3]])
    assert client.inserted_batches == [
        (
            "collection_1",
            [
                {"id": "id-1", "vector": [0.1], "text": "a", "metadata": docs[0].metadata},
                {"id": "id-2", "vector": [0.2], "text": "b", "metadata": docs[1].metadata},
            ],
        ),
        (
            "collection_1",
            [
                {"id": "id-3", "vector": [0.3], "text": "c", "metadata": docs[2].metadata},
            ],
        ),
    ]
    assert client.refreshed_indexes == [("collection_1", "vector_index")]

    client.inserted_batches.clear()
    client.refreshed_indexes.clear()
    client.insert_error = RuntimeError("insert failed")
    with pytest.raises(Exception, match="Failed to insert batch"):
        vector.add_texts([docs[0]], [[0.1]])

    client.insert_error = None
    client.refresh_index_error = SQLAlchemyError("refresh failed")
    vector._config = _config(oceanbase_module, batch_size=10, hnsw_refresh_threshold=1)
    vector.add_texts([docs[0]], [[0.1]])
    assert len(client.inserted_batches) == 1


def test_text_exists_and_delete_by_ids(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)
    client.get_rowcount = 1
    assert vector.text_exists("id-1") is True

    client.get_error = RuntimeError("boom")
    with pytest.raises(Exception, match="Failed to check text existence"):
        vector.text_exists("id-1")

    vector.delete_by_ids([])
    assert client.deleted_id_batches == []

    vector.delete_by_ids(["id-1"])
    assert client.deleted_id_batches == [("collection_1", ["id-1"])]

    client.delete_error = RuntimeError("boom")
    with pytest.raises(Exception, match="Failed to delete documents"):
        vector.delete_by_ids(["id-1"])


def test_get_ids_and_delete_by_metadata_field(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)
    client.engine.id_rows = [("id-1",), ("id-2",)]

    ids = vector.get_ids_by_metadata_field("document_id", "doc-1")
    assert ids == ["id-1", "id-2"]

    with pytest.raises(Exception, match="Failed to query documents by metadata field"):
        vector.get_ids_by_metadata_field("bad key!", "doc-1")

    vector.delete_by_metadata_field("document_id", "doc-1")
    assert client.deleted_id_batches == [("collection_1", ["id-1", "id-2"])]

    client.engine.id_rows = []
    client.deleted_id_batches.clear()
    vector.delete_by_metadata_field("document_id", "doc-1")
    assert client.deleted_id_batches == []


def test_search_by_full_text_paths(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)
    vector._hybrid_search_enabled = True

    assert vector.search_by_full_text("query") == []

    Table("collection_1", client.metadata_obj, Column("id", String(36)), Column("text", String(255)))
    vector._load_collection_fields()
    client.engine.full_text_rows = [("text-1", '{"doc_id":"1"}', 0.9)]

    docs = vector.search_by_full_text("query", top_k=2, document_ids_filter=["d-1"], score_threshold=0.5)
    assert len(docs) == 1
    assert docs[0].metadata["score"] == 0.9
    assert "LIMIT 2" in client.engine.executed[0][0]
    assert client.engine.executed[0][1] == {"query": "query", "doc_id_0": "d-1"}

    with pytest.raises(Exception, match="Full-text search failed"):
        vector.search_by_full_text("query", top_k=0)


def test_search_by_vector_paths(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="cosine"))
    client.ann_rows = [("doc-1", '{"doc_id":"1"}', 0.2)]

    docs = vector.search_by_vector(
        [0.1, 0.2],
        ef_search=10,
        top_k=3,
        score_threshold=0.1,
        document_ids_filter=["good_id"],
    )
    assert [doc.page_content for doc in docs] == ["doc-1"]
    assert docs[0].metadata["doc_id"] == "1"
    assert docs[0].metadata["score"] == pytest.approx(0.8)
    assert client.hnsw_ef_search_values == [10]

    with pytest.raises(ValueError, match="Invalid score_threshold parameter"):
        vector.search_by_vector([0.1], score_threshold="x")

    client.ann_error = RuntimeError("boom")
    with pytest.raises(Exception, match="Vector search failed"):
        vector.search_by_vector([0.1], score_threshold=0.1)


def test_get_distance_func_and_distance_to_score_errors(oceanbase_module: ModuleType) -> None:
    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="cosine"))
    assert vector._get_distance_func() is oceanbase_module.cosine_distance

    vector._config = _config(oceanbase_module).model_copy(update={"metric_type": "unknown"})
    with pytest.raises(ValueError, match="Unsupported metric_type"):
        vector._distance_to_score(0.1)


def test_delete_success_and_exception(oceanbase_module: ModuleType) -> None:
    vector, client = _build_vector(oceanbase_module)

    vector.delete()
    assert client.dropped_tables == ["collection_1"]

    client.drop_error = RuntimeError("boom")
    with pytest.raises(Exception, match="Failed to delete collection"):
        vector.delete()


def test_oceanbase_factory_uses_existing_or_generated_collection(
    oceanbase_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = oceanbase_module.OceanBaseVectorFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(oceanbase_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_HOST", "127.0.0.1")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_PORT", 2881)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_USER", "root")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_PASSWORD", "password")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_DATABASE", "test")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_ENABLE_HYBRID_SEARCH", True)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_BATCH_SIZE", 10)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_METRIC_TYPE", "cosine")
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_HNSW_M", 16)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_HNSW_EF_CONSTRUCTION", 64)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_HNSW_EF_SEARCH", -1)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_POOL_SIZE", 5)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_VECTOR_MAX_OVERFLOW", 10)
    monkeypatch.setattr(oceanbase_module.dify_config, "OCEANBASE_HNSW_REFRESH_THRESHOLD", 1000)

    with patch.object(oceanbase_module, "OceanBaseVector", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=MagicMock(), session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=MagicMock(), session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].args[0] == "existing_collection"
    assert vector_cls.call_args_list[1].args[0] == "auto_collection"
    assert dataset_without_index.index_struct is not None


@pytest.mark.parametrize(
    "bad_doc_id",
    [
        "doc-123\n",  # trailing LF -- the bug the #39884 fix closes
        "doc-123\r",  # trailing CR
        "doc-123\r\n",  # trailing CRLF
    ],
)
def test_search_by_vector_rejects_document_id_with_trailing_newline(
    oceanbase_module: ModuleType, bad_doc_id: str
) -> None:
    """Regression for #39884 (sibling of #39234 / #39548 / #39666 / #39730 / #39880).

    The old `re.match(r"^[a-zA-Z0-9_-]+$", doc_id)` accepted a doc_id ending in
    `\n` because Python's `$` matches just before a trailing newline. The fix
    uses `re.fullmatch`, which requires the whole string to match. The
    doc_ids are joined into a SQL `IN` clause so a trailing newline would
    land in the SQL fragment.
    """
    vector, _ = _build_vector(oceanbase_module, config=_config(oceanbase_module, metric_type="cosine"))

    with pytest.raises(ValueError, match="Invalid document ID format"):
        vector.search_by_vector([0.1, 0.2], document_ids_filter=[bad_doc_id])


@pytest.mark.parametrize(
    "bad_key",
    [
        "user_id\n",  # trailing LF -- the bug the #39884 fix closes
        "user_id\r",  # trailing CR
        "user_id\r\n",  # trailing CRLF
    ],
)
def test_get_ids_by_metadata_field_rejects_key_with_trailing_newline(
    oceanbase_module: ModuleType, bad_key: str
) -> None:
    """Regression for #39884 (sibling of #39234 / #39548 / #39666 / #39730 / #39880).

    The old `re.match(r"^[a-zA-Z0-9_.]+$", key)` accepted a key ending in `\n`.
    The key is interpolated into a SQL JSON-path expression
    (`WHERE metadata->>'$.{key}' = :value`), so a trailing newline would
    land in the SQL fragment.
    """
    vector, _ = _build_vector(oceanbase_module)

    with pytest.raises(Exception, match="Failed to query documents by metadata field"):
        vector.get_ids_by_metadata_field(bad_key, "doc-1")
