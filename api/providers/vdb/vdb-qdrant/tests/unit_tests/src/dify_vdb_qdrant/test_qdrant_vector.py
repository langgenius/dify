import importlib
import json
import os
import sys
import types
from collections import UserDict
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol, cast, override
from unittest.mock import MagicMock, patch

import pytest
from dify_vdb_qdrant import qdrant_vector as native_vector_module
from qdrant_client.http import models as native_qdrant_models
from qdrant_client.http.models import HasIdCondition, Record
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.models.document import Document
from models.dataset import Dataset, DatasetCollectionBinding
from models.enums import CollectionBindingType


class ScrollMock(Protocol):
    side_effect: object
    call_count: int

    def assert_not_called(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _ScoredPoint:
    payload: dict[str, object]
    score: float
    vector: list[float]


def _build_fake_qdrant_modules():
    qdrant_client = types.ModuleType("qdrant_client")
    qdrant_http = types.ModuleType("qdrant_client.http")
    qdrant_http_models = types.ModuleType("qdrant_client.http.models")
    qdrant_http_exceptions = types.ModuleType("qdrant_client.http.exceptions")
    qdrant_local_pkg = types.ModuleType("qdrant_client.local")
    qdrant_local_mod = types.ModuleType("qdrant_client.local.qdrant_local")

    class UnexpectedResponseError(Exception):
        def __init__(self, status_code):
            super().__init__(f"status={status_code}")
            self.status_code = status_code

    class FilterSelector:
        def __init__(self, filter):
            self.filter = filter

    class HnswConfigDiff:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class TextIndexParams:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class VectorParams:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class PointStruct:
        def __init__(self, **kwargs):
            self.id = kwargs["id"]
            self.vector = kwargs["vector"]
            self.payload = kwargs["payload"]

    class Filter:
        def __init__(self, must=None):
            self.must = must or []

    class FieldCondition:
        def __init__(self, key, match):
            self.key = key
            self.match = match

    class MatchValue:
        def __init__(self, value):
            self.value = value

    class MatchAny:
        def __init__(self, any):
            self.any = any

    class MatchText:
        def __init__(self, text):
            self.text = text

    class TextQuery:
        def __init__(self, text):
            self.text = text

    class TextScoringParams:
        def __init__(self, type):
            self.type = type

    class _Distance(UserDict):
        @override
        def __getitem__(self, key):
            return key

    class QdrantClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.get_collections = MagicMock(return_value=SimpleNamespace(collections=[]))
            self.create_collection = MagicMock()
            self.create_payload_index = MagicMock()
            self.upsert = MagicMock()
            self.delete = MagicMock()
            self.delete_collection = MagicMock()
            self.retrieve = MagicMock(return_value=[])
            self.query_points = MagicMock(return_value=SimpleNamespace(points=[]))
            self.scroll = MagicMock(return_value=([], None))

    class QdrantLocal(QdrantClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._load = MagicMock()

    qdrant_client.QdrantClient = QdrantClient
    qdrant_http_models.FilterSelector = FilterSelector
    qdrant_http_models.HnswConfigDiff = HnswConfigDiff
    qdrant_http_models.PayloadSchemaType = SimpleNamespace(KEYWORD="KEYWORD")
    qdrant_http_models.TextIndexParams = TextIndexParams
    qdrant_http_models.TextIndexType = SimpleNamespace(TEXT="TEXT")
    qdrant_http_models.TokenizerType = SimpleNamespace(MULTILINGUAL="MULTILINGUAL")
    qdrant_http_models.VectorParams = VectorParams
    qdrant_http_models.Distance = _Distance()
    qdrant_http_models.PointStruct = PointStruct
    qdrant_http_models.Filter = Filter
    qdrant_http_models.FieldCondition = FieldCondition
    qdrant_http_models.MatchValue = MatchValue
    qdrant_http_models.MatchAny = MatchAny
    qdrant_http_models.MatchText = MatchText
    qdrant_http_models.HasIdCondition = HasIdCondition
    qdrant_http_exceptions.UnexpectedResponse = UnexpectedResponseError
    # BM25 full-text search (Qdrant 1.20)
    qdrant_http_models.__dict__.update(
        TextQuery=TextQuery,
        TextScoringParams=TextScoringParams,
        TextScoringType=SimpleNamespace(BM25="bm25"),
    )

    qdrant_http.models = qdrant_http_models
    qdrant_local_mod.QdrantLocal = QdrantLocal
    qdrant_local_pkg.qdrant_local = qdrant_local_mod

    return {
        "qdrant_client": qdrant_client,
        "qdrant_client.http": qdrant_http,
        "qdrant_client.http.models": qdrant_http_models,
        "qdrant_client.http.exceptions": qdrant_http_exceptions,
        "qdrant_client.local": qdrant_local_pkg,
        "qdrant_client.local.qdrant_local": qdrant_local_mod,
    }


@pytest.fixture
def qdrant_module(monkeypatch: pytest.MonkeyPatch):
    for name, module in _build_fake_qdrant_modules().items():
        monkeypatch.setitem(sys.modules, name, module)

    import dify_vdb_qdrant.qdrant_vector as module

    return importlib.reload(module)


def _config(module, **overrides):
    values = {
        "endpoint": "http://localhost:6333",
        "api_key": "api-key",
        "timeout": 20,
        "root_path": "/tmp",
        "grpc_port": 6334,
        "prefer_grpc": False,
        "replication_factor": 1,
        "write_consistency_factor": 1,
    }
    values.update(overrides)
    return module.QdrantConfig.model_validate(values)


def test_qdrant_config_to_params(qdrant_module):
    url_params = _config(qdrant_module).to_qdrant_params().model_dump()
    assert url_params["url"] == "http://localhost:6333"
    assert url_params["verify"] is False

    path_config = _config(qdrant_module, endpoint="path:storage")
    assert path_config.to_qdrant_params().path == os.path.join("/tmp", "storage")

    with pytest.raises(ValueError, match="Root path is not set"):
        _config(qdrant_module, endpoint="path:storage", root_path=None).to_qdrant_params()


def test_init_and_basic_behaviour(qdrant_module):
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    assert vector.get_type() == qdrant_module.VectorType.QDRANT
    assert vector.to_index_struct()["vector_store"]["class_prefix"] == "collection_1"

    docs = [Document(page_content="a", metadata={"doc_id": "a"})]
    vector.create_collection = MagicMock()
    vector.add_texts = MagicMock()
    vector.create(docs, [[0.1]])
    vector.create_collection.assert_called_once_with("collection_1", 1)
    vector.add_texts.assert_called_once()


def test_create_collection_and_add_texts(qdrant_module, monkeypatch: pytest.MonkeyPatch):
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    lock = MagicMock()
    lock.__enter__.return_value = None
    lock.__exit__.return_value = None
    monkeypatch.setattr(qdrant_module.redis_client, "lock", MagicMock(return_value=lock))
    monkeypatch.setattr(qdrant_module.redis_client, "set", MagicMock())

    monkeypatch.setattr(qdrant_module.redis_client, "get", MagicMock(return_value=1))
    vector.create_collection("collection_1", 3)
    vector._client.create_collection.assert_not_called()

    monkeypatch.setattr(qdrant_module.redis_client, "get", MagicMock(return_value=None))
    vector._client.get_collections.return_value = SimpleNamespace(collections=[])
    vector.create_collection("collection_1", 3)
    vector._client.create_collection.assert_called_once()
    assert vector._client.create_payload_index.call_count == 4
    text_index = next(
        call.kwargs["field_schema"]
        for call in vector._client.create_payload_index.call_args_list
        if call.args[1] == "page_content"
    )
    assert text_index.kwargs["scoring"].type == "bm25"
    qdrant_module.redis_client.set.assert_called_once()

    # add_texts and generated batches
    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1"}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
    ]
    ids = vector.add_texts(docs, [[0.1], [0.2]])
    assert ids == ["id-1", "id-2"]
    assert vector._client.upsert.call_count == 1

    payloads = qdrant_module.QdrantVector._build_payloads(
        ["a"], [{"doc_id": "id-1"}], "content", "metadata", "g1", "group_id"
    )
    assert payloads[0]["group_id"] == "g1"
    with pytest.raises(ValueError, match="At least one of the texts is None"):
        qdrant_module.QdrantVector._build_payloads(
            [None], [{"doc_id": "id-1"}], "content", "metadata", "g1", "group_id"
        )


def test_delete_and_exists_paths(qdrant_module):
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    unexpected = sys.modules["qdrant_client.http.exceptions"].UnexpectedResponse

    vector._client.delete.side_effect = unexpected(404)
    vector.delete_by_metadata_field("document_id", "doc-1")
    vector._client.delete.side_effect = None

    vector._client.delete.side_effect = unexpected(500)
    with pytest.raises(unexpected):
        vector.delete_by_metadata_field("document_id", "doc-1")
    vector._client.delete.side_effect = None

    vector._client.delete.side_effect = unexpected(404)
    vector.delete()
    vector._client.delete.side_effect = unexpected(500)
    with pytest.raises(unexpected):
        vector.delete()
    vector._client.delete.side_effect = None

    vector._client.delete.side_effect = unexpected(404)
    vector.delete_by_ids(["doc-1"])
    vector._client.delete.side_effect = unexpected(500)
    with pytest.raises(unexpected):
        vector.delete_by_ids(["doc-1"])
    vector._client.delete.side_effect = None

    vector._client.get_collections.return_value = SimpleNamespace(collections=[SimpleNamespace(name="other")])
    assert vector.text_exists("id-1") is False
    vector._client.get_collections.return_value = SimpleNamespace(collections=[SimpleNamespace(name="collection_1")])
    vector._client.retrieve.return_value = [
        Record(id="123e4567-e89b-12d3-a456-426614174000", payload={"group_id": "group-1"})
    ]
    assert vector.text_exists("id-1") is True


def test_search_and_helper_methods(qdrant_module):
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    assert vector.search_by_vector([0.1], score_threshold=1.0) == []

    vector._client.query_points.return_value = SimpleNamespace(
        points=[
            SimpleNamespace(payload=None, score=0.9, vector=[0.1]),
            SimpleNamespace(payload={"metadata": {"doc_id": "1"}, "page_content": "doc-a"}, score=0.8, vector=[0.1]),
        ]
    )
    docs = vector.search_by_vector([0.1], top_k=2, score_threshold=0.5, document_ids_filter=["d-1"])
    assert len(docs) == 1
    assert docs[0].metadata["score"] == pytest.approx(0.8)

    # full text search: keyword split, dedup and top_k limit
    scroll_results = [
        (
            [
                SimpleNamespace(id="p1", payload={"page_content": "doc-1", "metadata": {"doc_id": "1"}}, vector=[0.1]),
                SimpleNamespace(id="p2", payload={"page_content": "doc-2", "metadata": {"doc_id": "2"}}, vector=[0.2]),
            ],
            None,
        ),
        (
            [
                SimpleNamespace(id="p2", payload={"page_content": "doc-2", "metadata": {"doc_id": "2"}}, vector=[0.2]),
            ],
            None,
        ),
    ]
    _unscored_text_index(vector)
    cast(ScrollMock, vector._client.scroll).side_effect = scroll_results
    docs = vector.search_by_full_text("hello world", top_k=2, document_ids_filter=["d-1"])
    assert len(docs) == 2
    assert vector.search_by_full_text("   ", top_k=2) == []

    local_client = qdrant_module.QdrantLocal()
    vector._client = local_client
    vector._reload_if_needed()
    local_client._load.assert_called_once()

    doc = vector._document_from_scored_point(
        SimpleNamespace(payload={"page_content": "doc", "metadata": {"doc_id": "1"}}, vector=[0.1]),
        "page_content",
        "metadata",
    )
    assert doc.page_content == "doc"


def test_qdrant_legacy_attachment_requires_the_unfiltered_compatibility_pool(qdrant_module) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    legacy_point = _ScoredPoint(
        payload={
            "page_content": "shared attachment",
            "metadata": {
                "document_id": "deleted-owner-a",
                "doc_id": "shared-file-f",
                "doc_type": "image",
            },
        },
        score=0.9,
        vector=[0.1],
    )

    def apply_qdrant_filter(*, query_filter, **_kwargs):
        legacy_metadata = legacy_point.payload["metadata"]
        assert isinstance(legacy_metadata, dict)
        document_filter = next(
            (condition.match.any for condition in query_filter.must if condition.key == "metadata.document_id"),
            None,
        )
        if document_filter is not None and legacy_metadata["document_id"] not in document_filter:
            return []
        return [legacy_point]

    vector._client.search.side_effect = apply_qdrant_filter

    assert (
        vector.search_by_vector(
            [0.1],
            top_k=2,
            score_threshold=0.0,
            document_ids_filter=["document-b", "shared-file-f"],
        )
        == []
    )
    fallback = vector.search_by_vector([0.1], top_k=2, score_threshold=0.0)
    assert [document.metadata["doc_id"] for document in fallback] == ["shared-file-f"]


def test_qdrant_full_text_search_does_not_starve_later_keywords(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    common_first = qdrant_module.rest.PointStruct(
        id="p1", payload={"page_content": "common", "metadata": {"doc_id": "1"}}, vector=[0.1]
    )
    common_second = qdrant_module.rest.PointStruct(
        id="p2", payload={"page_content": "common", "metadata": {"doc_id": "2"}}, vector=[0.2]
    )
    rare_match = qdrant_module.rest.PointStruct(
        id="p3", payload={"page_content": "rare", "metadata": {"doc_id": "3"}}, vector=[0.3]
    )
    _unscored_text_index(vector)
    scroll = cast(ScrollMock, vector._client.scroll)
    scroll.side_effect = [([common_first, common_second], None), ([rare_match], None)]

    docs = vector.search_by_full_text("common rare", top_k=2)

    assert [doc.metadata["doc_id"] for doc in docs] == ["1", "3"]
    assert scroll.call_count == 2


def test_qdrant_full_text_search_deduplicates_overlapping_keyword_matches(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    first_match = qdrant_module.rest.PointStruct(
        id="p1", payload={"page_content": "common rare", "metadata": {"doc_id": "1"}}, vector=[0.1]
    )
    second_match = qdrant_module.rest.PointStruct(
        id="p2", payload={"page_content": "common", "metadata": {"doc_id": "2"}}, vector=[0.2]
    )
    later_match = qdrant_module.rest.PointStruct(
        id="p3", payload={"page_content": "rare", "metadata": {"doc_id": "3"}}, vector=[0.3]
    )
    _unscored_text_index(vector)
    cast(ScrollMock, vector._client.scroll).side_effect = [
        ([first_match, second_match], None),
        ([first_match, later_match], None),
    ]

    docs = vector.search_by_full_text("common rare", top_k=3)

    assert [doc.metadata["doc_id"] for doc in docs] == ["1", "3", "2"]


def test_qdrant_full_text_search_stops_after_exhausting_duplicate_matches(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    first_match = qdrant_module.rest.PointStruct(
        id="p1", payload={"page_content": "common rare", "metadata": {"doc_id": "1"}}, vector=[0.1]
    )
    second_match = qdrant_module.rest.PointStruct(
        id="p2", payload={"page_content": "common", "metadata": {"doc_id": "2"}}, vector=[0.2]
    )
    _unscored_text_index(vector)
    scroll = cast(ScrollMock, vector._client.scroll)
    scroll.side_effect = [([first_match, second_match], None), ([first_match], None)]

    docs = vector.search_by_full_text("common rare", top_k=4)

    assert [doc.metadata["doc_id"] for doc in docs] == ["1", "2"]
    assert scroll.call_count == 2


def _scroll_mock(vector) -> MagicMock:
    scroll = vector._client.scroll
    assert isinstance(scroll, MagicMock)
    return scroll


def _unscored_text_index(vector) -> None:
    # What Qdrant < 1.20, or a text index created without scoring, answers to a BM25 query.
    vector._client.query_points.side_effect = sys.modules["qdrant_client.http.exceptions"].UnexpectedResponse(400)


def test_qdrant_full_text_search_ranks_with_bm25(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    best = qdrant_module.rest.PointStruct(
        id="p2", payload={"page_content": "rare common", "metadata": {"doc_id": "2"}}, vector=[0.2]
    )
    second = qdrant_module.rest.PointStruct(
        id="p1", payload={"page_content": "common", "metadata": {"doc_id": "1"}}, vector=[0.1]
    )
    vector._client.query_points.return_value = SimpleNamespace(points=[best, second])

    docs = vector.search_by_full_text("rare common rare", top_k=2, document_ids_filter=["d-1"])

    assert [doc.metadata["doc_id"] for doc in docs] == ["2", "1"]
    assert docs[0].vector == [0.2]
    _scroll_mock(vector).assert_not_called()
    kwargs = vector._client.query_points.call_args.kwargs
    assert kwargs["query"].text == "rare common"
    assert kwargs["using"] == "page_content"
    assert kwargs["limit"] == 2
    assert kwargs["with_vectors"] is True
    assert [condition.key for condition in kwargs["query_filter"].must] == ["group_id", "metadata.document_id"]


def test_qdrant_full_text_search_falls_back_when_text_index_cannot_score(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    match = qdrant_module.rest.PointStruct(
        id="p1", payload={"page_content": "common", "metadata": {"doc_id": "1"}}, vector=[0.1]
    )
    _unscored_text_index(vector)
    _scroll_mock(vector).side_effect = [([match], None)]

    docs = vector.search_by_full_text("common", top_k=2)

    assert [doc.metadata["doc_id"] for doc in docs] == ["1"]


def test_qdrant_full_text_search_falls_back_on_grpc_invalid_argument(qdrant_module: types.ModuleType) -> None:
    import grpc

    class InvalidArgumentError(grpc.RpcError):
        @override
        def code(self) -> grpc.StatusCode:
            return grpc.StatusCode.INVALID_ARGUMENT

    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    vector._client.query_points.side_effect = InvalidArgumentError()
    _scroll_mock(vector).side_effect = [([], None)]

    assert vector.search_by_full_text("common", top_k=2) == []
    assert _scroll_mock(vector).call_count == 1


def test_qdrant_full_text_search_raises_other_server_errors(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    unexpected = sys.modules["qdrant_client.http.exceptions"].UnexpectedResponse
    vector._client.query_points.side_effect = unexpected(500)

    with pytest.raises(unexpected):
        vector.search_by_full_text("common", top_k=2)
    _scroll_mock(vector).assert_not_called()


def test_qdrant_full_text_search_skips_ranking_in_local_mode(qdrant_module: types.ModuleType) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))
    vector._client = qdrant_module.QdrantLocal()
    _scroll_mock(vector).side_effect = [([], None)]

    assert vector.search_by_full_text("common", top_k=2) == []
    vector._client.query_points.assert_not_called()


@pytest.mark.parametrize("top_k", [0, -1])
def test_qdrant_full_text_search_skips_nonpositive_top_k(qdrant_module: types.ModuleType, top_k: int) -> None:
    vector = qdrant_module.QdrantVector("collection_1", "group-1", _config(qdrant_module))

    assert vector.search_by_full_text("hello world", top_k=top_k) == []
    cast(ScrollMock, vector._client.scroll).assert_not_called()


@pytest.mark.parametrize("sqlite3_session", [(DatasetCollectionBinding,)], indirect=True)
@pytest.mark.parametrize("use_caller_session", [True, False])
def test_qdrant_factory_paths(
    qdrant_module,
    monkeypatch: pytest.MonkeyPatch,
    sqlite3_session: Session,
    use_caller_session: bool,
):
    factory = qdrant_module.QdrantVectorFactory()
    session = sqlite3_session if use_caller_session else None
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", collection_binding_id=None)
    monkeypatch.setattr(qdrant_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(qdrant_module, "current_app", SimpleNamespace(config=SimpleNamespace(root_path="/root")))
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_URL", "http://localhost:6333")
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_API_KEY", "api-key")
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_CLIENT_TIMEOUT", 20)
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_GRPC_PORT", 6334)
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_GRPC_ENABLED", False)
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_REPLICATION_FACTOR", 1)

    with patch.object(qdrant_module, "QdrantVector", return_value="vector") as vector_cls:
        result = factory.init_vector(dataset, attributes=[], embeddings=MagicMock(), session=session)
    assert result == "vector"
    assert vector_cls.call_args.kwargs["collection_name"] == "AUTO_COLLECTION"
    assert dataset.index_struct is not None

    # collection binding lookup path
    binding = DatasetCollectionBinding(
        provider_name="provider",
        model_name="model",
        type=CollectionBindingType.DATASET,
        collection_name="BOUND_COLLECTION",
    )
    sqlite3_session.add(binding)
    sqlite3_session.commit()
    dataset.collection_binding_id = binding.id
    dataset.index_struct = json.dumps({"vector_store": {"class_prefix": "existing"}})
    monkeypatch.setattr(qdrant_module.db, "session", sqlite3_session)

    with patch.object(qdrant_module, "QdrantVector", return_value="vector") as vector_cls:
        factory.init_vector(dataset, attributes=[], embeddings=MagicMock(), session=session)
    assert vector_cls.call_args.kwargs["collection_name"] == "BOUND_COLLECTION"

    sqlite3_session.delete(binding)
    sqlite3_session.commit()
    with pytest.raises(ValueError, match="Dataset Collection Bindings does not exist"):
        factory.init_vector(dataset, attributes=[], embeddings=MagicMock(), session=session)


@pytest.mark.parametrize("vector_type", [None, "qdrant"])
def test_vector_reads_uncommitted_annotation_binding(
    qdrant_module, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, vector_type: str | None
):
    # Separate connections must not see each other's uncommitted rows. An
    # in-memory SQLite engine would share a connection and hide this regression.
    engine = create_engine(f"sqlite:///{tmp_path / 'bindings.db'}")
    DatasetCollectionBinding.__table__.create(engine)
    monkeypatch.setattr(Vector, "get_vector_factory", staticmethod(lambda _: qdrant_module.QdrantVectorFactory))
    monkeypatch.setattr(qdrant_module, "current_app", SimpleNamespace(config=SimpleNamespace(root_path="/root")))
    monkeypatch.setattr(qdrant_module.dify_config, "VECTOR_STORE", "qdrant")
    monkeypatch.setattr(qdrant_module.dify_config, "VECTOR_STORE_WHITELIST_ENABLE", False)
    monkeypatch.setattr(qdrant_module.dify_config, "QDRANT_URL", "http://localhost:6333")

    try:
        with Session(engine) as session, Session(engine) as other_session:
            monkeypatch.setattr(qdrant_module.db, "session", other_session)
            binding = DatasetCollectionBinding(
                provider_name="provider",
                model_name="model",
                type=CollectionBindingType.ANNOTATION,
                collection_name="ANNOTATION_COLLECTION",
            )
            session.add(binding)
            session.flush()
            stmt = select(DatasetCollectionBinding).where(DatasetCollectionBinding.id == binding.id)
            assert other_session.scalar(stmt) is None
            dataset = Dataset(id="app-1", tenant_id="tenant-1", collection_binding_id=binding.id)

            vector = Vector(
                dataset, attributes=["doc_id", "annotation_id", "app_id"], session=session, vector_type=vector_type
            )

            assert vector._vector_processor.collection_name == "ANNOTATION_COLLECTION"
            assert dataset.index_struct_dict is not None
            assert dataset.index_struct_dict["vector_store"]["class_prefix"] == "ANNOTATION_COLLECTION"
            assert other_session.scalar(stmt) is None
            session.rollback()
            assert session.scalar(stmt) is None
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "ids",
    [
        pytest.param([], id="empty"),
        pytest.param(["attachment-shared", "attachment-tail", "missing-id"], id="shared-collection"),
    ],
)
def test_delete_by_ids_preserves_other_dataset_vectors(tmp_path: Path, ids: list[str]) -> None:
    """A shared collection keeps other datasets' points and unrelated points in this dataset."""
    # Legacy tests reload this module with SDK import overrides. Restore the real SDK
    # before constructing a normal provider backed by its supported local storage mode.
    importlib.reload(native_vector_module)
    vector = native_vector_module.QdrantVector(
        collection_name="shared-attachment-scope",
        group_id="dataset-a",
        config=native_vector_module.QdrantConfig(endpoint=f"path:{tmp_path}"),
    )
    try:
        vector._client.create_collection(
            collection_name="shared-attachment-scope",
            vectors_config=native_qdrant_models.VectorParams(size=2, distance=native_qdrant_models.Distance.COSINE),
        )
        records = [
            (1, "dataset-a", "attachment-shared"),
            (2, "dataset-a", "attachment-tail"),
            (3, "dataset-a", "attachment-unrelated"),
            (4, "dataset-b", "attachment-shared"),
            (5, "dataset-b", "attachment-tail"),
        ]
        vector._client.upsert(
            collection_name="shared-attachment-scope",
            points=[
                native_qdrant_models.PointStruct(
                    id=point_id,
                    vector=[1.0, 0.0],
                    payload={"group_id": group_id, "metadata": {"doc_id": doc_id}},
                )
                for point_id, group_id, doc_id in records
            ],
        )

        vector.delete_by_ids(ids)

        remaining, _ = vector._client.scroll(collection_name="shared-attachment-scope", limit=10)
        assert {point.id for point in remaining} == ({1, 2, 3, 4, 5} if not ids else {3, 4, 5})
    finally:
        vector._client.close()
