import hashlib
from collections.abc import Callable, Generator
from contextlib import nullcontext
from dataclasses import dataclass
from typing import override
from unittest.mock import patch

import pytest
from elasticsearch import Elasticsearch
from httpx import Headers
from pydantic import ValidationError
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.http.models import CollectionInfo
from weaviate import WeaviateClient
from weaviate.connect import ConnectionParams

from services.knowledge_fs.text_store import (
    TextMatch,
    TextPayload,
    TextPoint,
    TextResult,
    TextScope,
    configured_text_client,
    execute_text_request,
)
from services.knowledge_fs.text_store_native import (
    ElasticsearchTextStore,
    QdrantTextStore,
    WeaviateTextStore,
    lexical_sparse_vector,
)
from services.knowledge_fs.vector_store import VectorStoreUnavailableError
from services.knowledge_fs.vector_store_elasticsearch import ElasticsearchVectorStore
from services.knowledge_fs.vector_store_weaviate import WeaviateVectorStore

A, B, C, GENERATION = (f"00000000-0000-4000-8000-{n:012d}" for n in (1, 2, 3, 4))
SCOPE: dict[str, str] = {"tenant_id": A, "knowledge_space_id": B, "index_version": "fts-v1"}


@dataclass(frozen=True)
class _StaticTextClient:
    result: TextResult

    def execute(self, payload: TextPayload) -> TextResult:
        assert isinstance(payload, TextPayload)
        return self.result


def point(identifier: str = A, text: str = "refund policy 退 款") -> dict[str, str]:
    return {
        "id": identifier,
        "generation_id": GENERATION,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "text": text,
    }


def request(operation: str, **kwargs: object) -> TextPayload:
    return TextPayload.model_validate({"operation": operation, "scope": SCOPE, **kwargs})


@pytest.fixture
def qdrant(monkeypatch: pytest.MonkeyPatch) -> Generator[QdrantTextStore]:
    # qdrant-client 1.9 local sparse evaluator references the pre-NumPy-2 alias.
    # Remote Qdrant does not execute this emulator code. Exercise remote 1.8 in CI too.
    import numpy as np

    monkeypatch.setattr(np, "NINF", -np.inf, raising=False)
    client = QdrantClient(":memory:")
    original = client.get_collection

    def get_collection(name: str) -> CollectionInfo:
        if not client.collection_exists(name):
            raise UnexpectedResponse(404, "missing", b"{}", Headers())
        return original(name)

    with patch.object(client, "get_collection", side_effect=get_collection):
        yield QdrantTextStore(client)
    client.close()


def test_native_qdrant_fulltext_roundtrip_authorized_ranking_retry_and_delete(qdrant: QdrantTextStore) -> None:
    points = [point(), point(B, "refund refund refund 退 款"), point(C, "vacation 假 期")]
    for _ in range(2):
        execute_text_request(qdrant, request("upsert", points=points))
    assert len(execute_text_request(qdrant, request("get", ids=[A, B, C]))["points"]) == 3
    for query in ["refund", "退 款"]:
        matches = execute_text_request(qdrant, request("search", ids=[A, C], query=query))["matches"]
        assert [m["id"] for m in matches] == [A]
        assert matches[0]["score"] > 0
    assert not execute_text_request(qdrant, request("search", ids=[A, B, C], query="refund vacation"))["matches"]
    assert [
        m["id"]
        for m in execute_text_request(qdrant, request("search", ids=[A, B, C], query="refund policy"))["matches"]
    ] == [A]
    ranked = execute_text_request(qdrant, request("search", ids=[A, B, C], query="refund"))["matches"]
    assert [m["id"] for m in ranked] == [B, A]
    assert not execute_text_request(qdrant, request("search", ids=[A], query="missing"))["matches"]
    for _ in range(2):
        execute_text_request(qdrant, request("delete", ids=[A]))
    assert not execute_text_request(qdrant, request("get", ids=[A]))["points"]
    assert len(execute_text_request(qdrant, request("get", ids=[B]))["points"]) == 1
    assert not execute_text_request(qdrant, request("search", ids=[A], query="refund"))["matches"]


@pytest.mark.parametrize(("key", "value"), [("tenant_id", C), ("knowledge_space_id", C), ("index_version", "other")])
def test_scope_isolation_and_missing_search_fails_closed(qdrant: QdrantTextStore, key: str, value: str) -> None:
    execute_text_request(qdrant, request("upsert", points=[point()]))
    scope = TextScope.model_validate({**SCOPE, key: value})
    assert scope.collection_name != TextScope.model_validate(SCOPE).collection_name
    assert not execute_text_request(qdrant, TextPayload(operation="get", scope=scope, ids=[A]))["points"]
    assert not execute_text_request(qdrant, TextPayload(operation="delete", scope=scope, ids=[A]))["points"]
    with pytest.raises(VectorStoreUnavailableError, match="missing"):
        execute_text_request(qdrant, TextPayload(operation="search", scope=scope, ids=[A], query="refund"))


@pytest.mark.parametrize(
    ("operation", "kwargs"),
    [
        ("upsert", {}),
        ("upsert", {"points": [point(), point()]}),
        ("upsert", {"points": [point()], "query": "x"}),
        ("get", {"ids": []}),
        ("get", {"ids": [A, A]}),
        ("get", {"ids": [A], "query": "x"}),
        ("search", {"ids": [A], "query": " "}),
        ("delete", {"ids": [A], "points": [point()]}),
    ],
)
def test_invalid_operations_rejected(operation: str, kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        request(operation, **kwargs)


@pytest.mark.parametrize("text", [" ", "汉" * (1024 * 1024 // 3 + 1)])
def test_invalid_text_byte_length(text: str) -> None:
    with pytest.raises(ValidationError):
        TextPoint.model_validate(point(text=text))


def test_checksum_and_extra_configuration_rejected() -> None:
    with pytest.raises(ValidationError):
        TextPoint.model_validate({**point(), "content_hash": "a" * 64})
    with pytest.raises(ValidationError):
        TextPayload.model_validate({**request("get", ids=[A]).model_dump(), "endpoint": "untrusted"})
    assert TextScope.model_validate(SCOPE).collection_name.startswith("knowledgefs_v1_fts_")
    assert len(TextScope.model_validate(SCOPE).collection_name) <= 56


@pytest.mark.parametrize(
    "result",
    [
        {"points": [point(B)], "matches": []},
        {"points": [point(), point()], "matches": []},
    ],
)
def test_invalid_backend_readback_rejected(result: TextResult) -> None:
    with pytest.raises(VectorStoreUnavailableError):
        execute_text_request(_StaticTextClient(result), request("get", ids=[A]))


@pytest.mark.parametrize(
    "matches", [[{"id": B, "score": 1}], [{"id": A, "score": float("nan")}], [{"id": A, "score": 1}] * 2]
)
def test_unauthorized_duplicate_and_nonfinite_matches_rejected(matches: list[TextMatch]) -> None:
    with pytest.raises(VectorStoreUnavailableError):
        execute_text_request(
            _StaticTextClient({"points": [], "matches": matches}),
            request("search", ids=[A], query="refund"),
        )
    with pytest.raises(VectorStoreUnavailableError):
        execute_text_request(
            _StaticTextClient({"points": [], "matches": matches * 2}),
            request("search", ids=[A], query="refund", limit=1),
        )


def _elasticsearch_store() -> ElasticsearchVectorStore:
    # Constructing the client opens no connection; nothing here issues a request.
    return ElasticsearchVectorStore(Elasticsearch("http://127.0.0.1:9"))


def _weaviate_store() -> WeaviateVectorStore:
    connection = ConnectionParams.from_url("http://127.0.0.1:9", grpc_port=10)
    return WeaviateVectorStore(WeaviateClient(connection_params=connection, skip_init_checks=True))


@pytest.mark.parametrize(
    ("backend", "wrapper", "expected"),
    [
        ("elasticsearch", _elasticsearch_store, ElasticsearchTextStore),
        ("weaviate", _weaviate_store, WeaviateTextStore),
    ],
)
def test_selection_reuses_vector_configuration(
    config_overrides: Callable[..., None],
    backend: str,
    wrapper: Callable[[], ElasticsearchVectorStore | WeaviateVectorStore],
    expected: type[ElasticsearchTextStore] | type[WeaviateTextStore],
) -> None:
    config_overrides(VECTOR_STORE=backend)
    native = wrapper()
    with patch(
        "services.knowledge_fs.vector_store.configured_vector_client", return_value=nullcontext(native)
    ) as factory:
        with configured_text_client(A, allow_create=True) as store:
            assert isinstance(store, expected)
            assert store.client is native.client
        factory.assert_called_once_with(A, allow_create=True)


def test_qdrant_selection_and_unsupported_provider(config_overrides: Callable[..., None]) -> None:
    config_overrides(VECTOR_STORE="qdrant")
    native = QdrantClient(":memory:")
    with patch("services.knowledge_fs.vector_store.configured_vector_client", return_value=nullcontext(native)):
        with configured_text_client(A) as store:
            assert isinstance(store, QdrantTextStore)
    native.close()
    with patch("services.knowledge_fs.vector_store.configured_vector_client", return_value=nullcontext(object())):
        with pytest.raises(VectorStoreUnavailableError):
            with configured_text_client(A):
                pass


def test_sparse_weights_are_order_independent_and_normalized() -> None:
    indices, values = lexical_sparse_vector("refund 退 款 refund")
    assert (indices, values) == lexical_sparse_vector("款 refund refund 退")
    assert sum(v * v for v in values) == pytest.approx(1)


RAW_SCOPE = {**SCOPE, "index_version": "database-fts@2"}


def raw_request(operation: str, **kwargs: object) -> TextPayload:
    return request(operation, scope=RAW_SCOPE, text_format="raw", **kwargs)


def test_raw_format_must_match_version_on_all_operations() -> None:
    assert raw_request("get", ids=[A]).scope.collection_name != request("get", ids=[A]).scope.collection_name
    with pytest.raises(ValidationError):
        request("upsert", scope=RAW_SCOPE, points=[point(text="如何申请退款")])
    with pytest.raises(ValidationError):
        request("search", ids=[A], query="退款", text_format="raw")
    with pytest.raises(ValidationError):
        request("delete", ids=[A], text_format=None)


def test_raw_text_only_accepts_authorized_distinct_unscored_matches() -> None:
    client = _StaticTextClient({"points": [], "matches": [{"id": A}]})
    assert execute_text_request(client, raw_request("search", ids=[A], query="退款"))["matches"] == [{"id": A}]
    with pytest.raises(VectorStoreUnavailableError):
        execute_text_request(client, request("search", ids=[A], query="退 款"))
    with pytest.raises(VectorStoreUnavailableError):
        execute_text_request(client, raw_request("search", ids=[B], query="退款"))
    invalid_matches: list[list[TextMatch]] = [
        [{"id": A}, {"id": A}],
        [{"id": A}, {"id": B, "score": 0.5}],
        [{"id": B, "score": float("nan")}],
    ]
    for invalid in invalid_matches:
        with pytest.raises(VectorStoreUnavailableError):
            execute_text_request(
                _StaticTextClient({"points": [], "matches": invalid}), raw_request("search", ids=[A, B], query="退款")
            )


def test_raw_qdrant_multilingual_payload_index_unscored_scroll_and_retry() -> None:
    from qdrant_client.conversions import common_types as types
    from qdrant_client.http import models as m

    class IndexedLocalQdrant(QdrantClient):
        """Local SDK handles actual storage and filters, CI exercises the server-side tokenizer."""

        def __init__(self) -> None:
            super().__init__(":memory:")
            self.schema: dict[str, m.PayloadIndexInfo] = {}

        @override
        def get_collection(self, collection_name: str, **kwargs: object) -> m.CollectionInfo:
            assert not kwargs
            if not self.collection_exists(collection_name):
                raise UnexpectedResponse(404, "missing", b"{}", Headers())
            return super().get_collection(collection_name).model_copy(update={"payload_schema": self.schema})

        @override
        def create_payload_index(
            self,
            collection_name: str,
            field_name: str,
            field_schema: types.PayloadSchemaType | None = None,
            field_type: types.PayloadSchemaType | None = None,
            wait: bool = True,
            ordering: types.WriteOrdering | None = None,
            **kwargs: object,
        ) -> m.UpdateResult:
            assert not kwargs
            assert field_type is None
            assert ordering is None
            assert self.collection_exists(collection_name)
            assert field_name == "text"
            assert wait
            assert isinstance(field_schema, m.TextIndexParams)
            assert field_schema.tokenizer == m.TokenizerType.MULTILINGUAL
            self.schema[field_name] = m.PayloadIndexInfo(
                data_type=m.PayloadSchemaType.TEXT, params=field_schema, points=0
            )
            return m.UpdateResult(status=m.UpdateStatus.COMPLETED, operation_id=0)

    client = IndexedLocalQdrant()
    store = QdrantTextStore(client)
    points = [point(text="如何申请退款"), point(B, "私有退款"), point(C, "退 款")]
    payload = raw_request("upsert", points=points)
    try:
        execute_text_request(store, payload)
        assert not client.get_collection(payload.scope.collection_name).config.params.sparse_vectors
        client.schema.clear()
        with pytest.raises(VectorStoreUnavailableError, match="schema"):
            execute_text_request(store, raw_request("search", ids=[A], query="退款"))
        execute_text_request(store, payload)
        assert execute_text_request(store, raw_request("get", ids=[A]))["points"] == [points[0]]
        assert execute_text_request(store, raw_request("search", ids=[A, C], query="退款"))["matches"] == [{"id": A}]
        execute_text_request(store, raw_request("delete", ids=[A]))
        assert execute_text_request(store, raw_request("search", ids=[A, C], query="退款"))["matches"] == []
    finally:
        client.close()


def test_native_query_budget_and_legacy_expansion_are_bounded() -> None:
    raw = "退款" * 8000
    legacy = " ".join(raw)
    assert raw_request("search", ids=[A], query=raw).query == raw
    assert request("search", ids=[A], query=legacy).query == legacy
    assert request("search", ids=[A], query="a" * 32_000).query == "a" * 32_000
    with pytest.raises(ValidationError):
        raw_request("search", ids=[A], query=raw + "款")
    with pytest.raises(ValidationError):
        request("search", ids=[A], query=legacy + " 款")
