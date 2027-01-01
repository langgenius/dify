"""Unit tests for the opt-in Weaviate multi-tenancy, compression and index options.

Covers:
- Vector index config building (hnsw/flat/dynamic) and the flat + non-BQ constraint
- Quantizer building for each compression mode
- Tenant-scoped collection access, tenant ensure/remove, and index-struct persistence
- Factory layout selection (multi-tenant vs legacy) and backward compatibility
- Collection creation wiring the multi-tenancy config and the tenant-scoped cache key

The Weaviate client and Redis are replaced by small in-memory fakes (real classes, not
mocks) that record the calls the production code makes.
"""

import contextlib
import dataclasses
import json
import logging
from collections.abc import Generator, Mapping
from typing import Any, override
from unittest.mock import patch

import pytest
from dify_vdb_weaviate import weaviate_vector as weaviate_vector_module
from dify_vdb_weaviate.weaviate_vector import WeaviateConfig, WeaviateVector
from weaviate.collections.classes.config_vector_index import (
    _VectorIndexConfigDynamicCreate,
    _VectorIndexConfigFlatCreate,
    _VectorIndexConfigHNSWCreate,
)

from core.rag.embedding.embedding_base import Embeddings
from models.dataset import Dataset

_INDEX_CONFIG_DEFAULTS: dict[str, Any] = {
    "WEAVIATE_INDEX_TYPE": "hnsw",
    "WEAVIATE_COMPRESSION": None,
    "WEAVIATE_DISTANCE_METRIC": "cosine",
    "WEAVIATE_DYNAMIC_INDEX_THRESHOLD": 10000,
    "WEAVIATE_RQ_BITS": None,
    "WEAVIATE_PQ_SEGMENTS": None,
    "WEAVIATE_PQ_TRAINING_LIMIT": None,
    "WEAVIATE_SQ_TRAINING_LIMIT": None,
    "WEAVIATE_COMPRESSION_CACHE": None,
    "WEAVIATE_TOKENIZATION": None,
    "WEAVIATE_REPLICATION_FACTOR": 1,
}

_FACTORY_CONFIG_DEFAULTS: dict[str, Any] = {
    "WEAVIATE_ENDPOINT": "http://localhost:8080",
    "WEAVIATE_GRPC_ENDPOINT": "",
    "WEAVIATE_API_KEY": None,
    "WEAVIATE_BATCH_SIZE": 100,
    "VECTOR_INDEX_NAME_PREFIX": "Vector_index",
}


@contextlib.contextmanager
def _dify_config(**overrides: Any) -> Generator[None]:
    """Temporarily set ``dify_config`` attributes read by the Weaviate module."""
    with contextlib.ExitStack() as stack:
        for key, value in overrides.items():
            stack.enter_context(patch.object(weaviate_vector_module.dify_config, key, value))
        yield


@dataclasses.dataclass
class _FakeProperty:
    name: str


@dataclasses.dataclass
class _FakeCollectionConfigResult:
    properties: list[_FakeProperty]


class _FakeCollectionConfig:
    """Stand-in for ``collection.config``: returns the schema and records added properties."""

    def __init__(self) -> None:
        self.properties: list[_FakeProperty] = []

    def get(self) -> _FakeCollectionConfigResult:
        return _FakeCollectionConfigResult(properties=list(self.properties))

    def add_property(self, prop: Any) -> None:
        self.properties.append(_FakeProperty(name=prop.name))


class _FakeTenants:
    """Stand-in for ``collection.tenants`` that tracks the tenants of one collection."""

    def __init__(self) -> None:
        self.existing: set[str] = set()
        self.created: list[str] = []
        self.removed: list[str] = []
        self.error: Exception | None = None  # raised by create/remove when set

    def exists(self, tenant: str) -> bool:
        return tenant in self.existing

    def create(self, tenant: str) -> None:
        if self.error is not None:
            raise self.error
        self.created.append(tenant)
        self.existing.add(tenant)

    def remove(self, tenant: str) -> None:
        if self.error is not None:
            raise self.error
        self.removed.append(tenant)
        self.existing.discard(tenant)


@dataclasses.dataclass
class _FakeTenantCollection:
    """Result of ``collection.with_tenant(name)``."""

    parent: "_FakeCollection"
    tenant: str


class _FakeCollection:
    """Stand-in for a collection handle returned by ``client.collections.use(name)``."""

    def __init__(self) -> None:
        self.tenants = _FakeTenants()
        self.config = _FakeCollectionConfig()
        self.with_tenant_calls: list[str] = []

    def with_tenant(self, tenant: str) -> _FakeTenantCollection:
        self.with_tenant_calls.append(tenant)
        return _FakeTenantCollection(parent=self, tenant=tenant)


class _FakeCollections:
    """Stand-in for ``client.collections`` holding at most one collection."""

    def __init__(self, *, present: bool) -> None:
        self.present = present
        self.collection = _FakeCollection()
        self.exists_calls: list[str] = []
        self.used: list[str] = []
        self.deleted: list[str] = []
        self.created: list[dict[str, Any]] = []
        self.create_error: Exception | None = None

    def exists(self, name: str) -> bool:
        self.exists_calls.append(name)
        return self.present

    def use(self, name: str) -> _FakeCollection:
        self.used.append(name)
        return self.collection

    def delete(self, name: str) -> None:
        self.deleted.append(name)
        self.present = False

    def create(self, **kwargs: Any) -> None:
        if self.create_error is not None:
            raise self.create_error
        self.created.append(kwargs)
        self.present = True


class _FakeClient:
    def __init__(self, *, present: bool = True) -> None:
        self.collections = _FakeCollections(present=present)


class _FakeLock:
    def __enter__(self) -> "_FakeLock":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _FakeRedis:
    """In-memory stand-in for the Redis client used for the creation lock and cache key."""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.locks: list[str] = []

    def lock(self, name: str, timeout: int | None = None) -> _FakeLock:
        self.locks.append(name)
        return _FakeLock()

    def get(self, key: str) -> Any:
        return self.store.get(key)

    def set(self, key: str, value: Any, ex: int | None = None) -> None:
        self.store[key] = value


class _NullEmbeddings(Embeddings):
    """The factory only passes embeddings through; it never calls them."""

    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return []

    @override
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, Any]]) -> list[list[float]]:
        return []

    @override
    def embed_query(self, text: str) -> list[float]:
        return []

    @override
    def embed_multimodal_query(self, multimodel_document: dict[str, Any]) -> list[float]:
        return []


def _make_vector(
    client: _FakeClient | None = None, collection_name: str = "Shared_Node", tenant: str | None = None
) -> WeaviateVector:
    """Build a ``WeaviateVector`` through its constructor, with the fake in place of a connection."""
    with patch.object(WeaviateVector, "_init_client", return_value=client or _FakeClient()):
        return WeaviateVector(
            collection_name=collection_name,
            config=WeaviateConfig(endpoint="http://localhost:8080"),
            attributes=["doc_id", "document_id", "doc_type"],
            tenant=tenant,
        )


def test_null_embeddings_return_no_vectors() -> None:
    """The factory tests rely on these embeddings being inert placeholders."""
    embeddings = _NullEmbeddings()
    assert embeddings.embed_documents(["a"]) == []
    assert embeddings.embed_multimodal_documents([{"content": "a"}]) == []
    assert embeddings.embed_query("a") == []
    assert embeddings.embed_multimodal_query({"content": "a"}) == []


class TestVectorIndexConfig:
    """Tests for _build_vector_index_config / _build_quantizer."""

    def _build_index(self, **overrides: Any) -> Any:
        with _dify_config(**{**_INDEX_CONFIG_DEFAULTS, **overrides}):
            return _make_vector()._build_vector_index_config()

    def _build_quantizer(self, **overrides: Any) -> Any:
        with _dify_config(**{**_INDEX_CONFIG_DEFAULTS, **overrides}):
            return _make_vector()._build_quantizer()

    def test_hnsw_index_no_compression(self) -> None:
        cfg = self._build_index(WEAVIATE_INDEX_TYPE="hnsw")
        assert isinstance(cfg, _VectorIndexConfigHNSWCreate)
        assert cfg.quantizer is None

    def test_flat_index(self) -> None:
        assert isinstance(self._build_index(WEAVIATE_INDEX_TYPE="flat"), _VectorIndexConfigFlatCreate)

    def test_dynamic_index_sets_threshold(self) -> None:
        cfg = self._build_index(WEAVIATE_INDEX_TYPE="dynamic", WEAVIATE_DYNAMIC_INDEX_THRESHOLD=5000)
        assert isinstance(cfg, _VectorIndexConfigDynamicCreate)
        assert cfg.threshold == 5000

    def test_hnsw_with_rq_compression_attaches_quantizer(self) -> None:
        cfg = self._build_index(WEAVIATE_INDEX_TYPE="hnsw", WEAVIATE_COMPRESSION="rq")
        assert isinstance(cfg, _VectorIndexConfigHNSWCreate)
        assert cfg.quantizer is not None

    def test_flat_index_rejects_non_bq_compression(self) -> None:
        with pytest.raises(ValueError, match="flat Weaviate index supports only 'bq'"):
            self._build_index(WEAVIATE_INDEX_TYPE="flat", WEAVIATE_COMPRESSION="rq")

    def test_flat_index_allows_bq_compression(self) -> None:
        cfg = self._build_index(WEAVIATE_INDEX_TYPE="flat", WEAVIATE_COMPRESSION="bq")
        assert isinstance(cfg, _VectorIndexConfigFlatCreate)
        assert cfg.quantizer is not None

    def test_unknown_index_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported WEAVIATE_INDEX_TYPE"):
            self._build_index(WEAVIATE_INDEX_TYPE="galactic")

    def test_quantizer_none_when_no_compression(self) -> None:
        assert self._build_quantizer(WEAVIATE_COMPRESSION=None) is None
        assert self._build_quantizer(WEAVIATE_COMPRESSION="none") is None

    @pytest.mark.parametrize("mode", ["rq", "pq", "bq", "sq"])
    def test_quantizer_built_for_each_mode(self, mode: str) -> None:
        assert self._build_quantizer(WEAVIATE_COMPRESSION=mode) is not None

    def test_unknown_compression_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported WEAVIATE_COMPRESSION"):
            self._build_quantizer(WEAVIATE_COMPRESSION="zip")


class TestWeaviateMultiTenancy:
    """Tests for tenant-scoped data access and tenant lifecycle."""

    def test_collection_scopes_to_tenant_when_set(self) -> None:
        client = _FakeClient()
        result = _make_vector(client, tenant="ds-1")._collection()

        assert client.collections.used == ["Shared_Node"]
        assert client.collections.collection.with_tenant_calls == ["ds-1"]
        assert isinstance(result, _FakeTenantCollection)
        assert result.tenant == "ds-1"

    def test_collection_unscoped_without_tenant(self) -> None:
        client = _FakeClient()
        result = _make_vector(client, tenant=None)._collection()

        assert client.collections.used == ["Shared_Node"]
        assert client.collections.collection.with_tenant_calls == []
        assert result is client.collections.collection

    def test_delete_removes_tenant_not_collection_under_mt(self) -> None:
        client = _FakeClient(present=True)
        _make_vector(client, tenant="ds-1").delete()

        assert client.collections.collection.tenants.removed == ["ds-1"]
        assert client.collections.deleted == []

    def test_delete_removes_collection_without_tenant(self) -> None:
        client = _FakeClient(present=True)
        _make_vector(client, tenant=None).delete()

        assert client.collections.deleted == ["Shared_Node"]
        assert client.collections.collection.tenants.removed == []

    def test_ensure_tenant_creates_missing_tenant(self) -> None:
        client = _FakeClient(present=True)
        _make_vector(client, tenant="ds-1")._ensure_tenant()

        assert client.collections.collection.tenants.created == ["ds-1"]

    def test_ensure_tenant_skips_existing_tenant(self) -> None:
        client = _FakeClient(present=True)
        client.collections.collection.tenants.existing.add("ds-1")
        _make_vector(client, tenant="ds-1")._ensure_tenant()

        assert client.collections.collection.tenants.created == []

    def test_ensure_tenant_noop_when_collection_missing(self) -> None:
        client = _FakeClient(present=False)
        _make_vector(client, tenant="ds-1")._ensure_tenant()

        assert client.collections.used == []
        assert client.collections.collection.tenants.created == []

    def test_ensure_tenant_logs_and_continues_on_error(self, caplog: pytest.LogCaptureFixture) -> None:
        client = _FakeClient(present=True)
        client.collections.collection.tenants.error = RuntimeError("tenant api down")

        with caplog.at_level(logging.WARNING, logger=weaviate_vector_module.logger.name):
            _make_vector(client, tenant="ds-1")._ensure_tenant()

        assert "Could not ensure tenant ds-1" in caplog.text
        assert "tenant api down" in caplog.text

    def test_delete_noop_when_collection_missing(self) -> None:
        client = _FakeClient(present=False)
        _make_vector(client, tenant="ds-1").delete()

        assert client.collections.collection.tenants.removed == []
        assert client.collections.deleted == []

    def test_delete_logs_when_tenant_removal_fails(self, caplog: pytest.LogCaptureFixture) -> None:
        client = _FakeClient(present=True)
        client.collections.collection.tenants.error = RuntimeError("tenant api down")

        with caplog.at_level(logging.WARNING, logger=weaviate_vector_module.logger.name):
            _make_vector(client, tenant="ds-1").delete()

        assert "Could not remove tenant ds-1 from collection Shared_Node" in caplog.text
        assert client.collections.deleted == []

    def test_ensure_tenant_noop_without_tenant(self) -> None:
        client = _FakeClient(present=True)
        _make_vector(client, tenant=None)._ensure_tenant()

        assert client.collections.exists_calls == []

    def test_to_index_struct_records_tenant(self) -> None:
        wv = _make_vector(collection_name="Shared_Node", tenant="ds-1")
        assert wv.to_index_struct() == {
            "type": weaviate_vector_module.VectorType.WEAVIATE,
            "vector_store": {"class_prefix": "Shared_Node", "multi_tenant": True, "tenant": "ds-1"},
        }

    def test_to_index_struct_legacy_has_no_tenant_keys(self) -> None:
        wv = _make_vector(collection_name="Legacy_Node", tenant=None)
        assert wv.to_index_struct() == {
            "type": weaviate_vector_module.VectorType.WEAVIATE,
            "vector_store": {"class_prefix": "Legacy_Node"},
        }


class TestWeaviateFactoryMultiTenancy:
    """Tests for layout selection in WeaviateVectorFactory.init_vector."""

    def _init_vector(self, dataset: Dataset, *, multi_tenancy: bool) -> Mapping[str, Any]:
        """Run the factory and return the keyword arguments it built the vector with."""
        with (
            _dify_config(**_FACTORY_CONFIG_DEFAULTS, WEAVIATE_MULTI_TENANCY_ENABLED=multi_tenancy),
            patch.object(
                weaviate_vector_module.Dataset, "gen_collection_name_by_id", return_value="GeneratedCollection_Node"
            ),
            patch.object(weaviate_vector_module, "WeaviateVector", return_value="vector") as vector_cls,
        ):
            result = weaviate_vector_module.WeaviateVectorFactory().init_vector(
                dataset, ["doc_id"], _NullEmbeddings(), session=None
            )
        assert result == "vector"
        return vector_cls.call_args.kwargs

    def test_new_dataset_uses_shared_collection_and_tenant_when_mt_enabled(self) -> None:
        dataset = Dataset(id="dataset-3", embedding_model="text-embedding-3-small", embedding_model_provider="openai")

        kwargs = self._init_vector(dataset, multi_tenancy=True)

        assert kwargs["collection_name"].startswith("Vector_index_shared_")
        assert kwargs["collection_name"].endswith("_Node")
        assert kwargs["tenant"] == "dataset-3"
        assert dataset.index_struct is not None
        vector_store = json.loads(dataset.index_struct)["vector_store"]
        assert vector_store == {
            "class_prefix": kwargs["collection_name"],
            "multi_tenant": True,
            "tenant": "dataset-3",
        }

    def test_shared_collection_is_keyed_by_embedding_model(self) -> None:
        same_model_a = Dataset(id="a", embedding_model="m1", embedding_model_provider="p")
        same_model_b = Dataset(id="b", embedding_model="m1", embedding_model_provider="p")
        other_model = Dataset(id="c", embedding_model="m2", embedding_model_provider="p")

        name_a = self._init_vector(same_model_a, multi_tenancy=True)["collection_name"]
        name_b = self._init_vector(same_model_b, multi_tenancy=True)["collection_name"]
        name_c = self._init_vector(other_model, multi_tenancy=True)["collection_name"]

        assert name_a == name_b
        assert name_a != name_c

    def test_new_dataset_uses_legacy_layout_when_mt_disabled(self) -> None:
        dataset = Dataset(id="dataset-4", embedding_model="m", embedding_model_provider="p")

        kwargs = self._init_vector(dataset, multi_tenancy=False)

        assert kwargs["collection_name"] == "GeneratedCollection_Node"
        assert kwargs["tenant"] is None
        assert dataset.index_struct is not None
        assert json.loads(dataset.index_struct)["vector_store"] == {"class_prefix": "GeneratedCollection_Node"}

    def test_existing_multi_tenant_dataset_reuses_tenant(self) -> None:
        index_struct = json.dumps(
            {"vector_store": {"class_prefix": "Vector_index_shared_abc_Node", "multi_tenant": True, "tenant": "ds-5"}}
        )
        dataset = Dataset(id="dataset-5", index_struct=index_struct, embedding_model="m", embedding_model_provider="p")

        kwargs = self._init_vector(dataset, multi_tenancy=True)

        assert kwargs["collection_name"] == "Vector_index_shared_abc_Node"
        assert kwargs["tenant"] == "ds-5"
        assert dataset.index_struct == index_struct  # the persisted layout is not rewritten

    def test_existing_multi_tenant_dataset_without_tenant_key_uses_dataset_id(self) -> None:
        index_struct = json.dumps(
            {"vector_store": {"class_prefix": "Vector_index_shared_abc_Node", "multi_tenant": True}}
        )
        dataset = Dataset(id="dataset-7", index_struct=index_struct, embedding_model="m", embedding_model_provider="p")

        kwargs = self._init_vector(dataset, multi_tenancy=True)

        assert kwargs["tenant"] == "dataset-7"

    def test_existing_legacy_dataset_stays_non_tenant_even_when_mt_enabled(self) -> None:
        index_struct = json.dumps({"vector_store": {"class_prefix": "Legacy_Node"}})
        dataset = Dataset(id="dataset-6", index_struct=index_struct, embedding_model="m", embedding_model_provider="p")

        kwargs = self._init_vector(dataset, multi_tenancy=True)

        assert kwargs["collection_name"] == "Legacy_Node"
        assert kwargs["tenant"] is None
        assert dataset.index_struct == index_struct


class TestWeaviateCreateCollectionMultiTenancy:
    """Tests that _create_collection wires the multi-tenancy config and ensures the tenant."""

    def _create(self, client: _FakeClient, *, collection_name: str, tenant: str | None, **config: Any) -> _FakeRedis:
        redis = _FakeRedis()
        with (
            _dify_config(**{**_INDEX_CONFIG_DEFAULTS, **config}),
            patch.object(weaviate_vector_module, "redis_client", redis),
        ):
            _make_vector(client, collection_name=collection_name, tenant=tenant)._create_collection()
        return redis

    def test_create_collection_sets_mt_config_and_creates_tenant(self) -> None:
        client = _FakeClient(present=False)

        redis = self._create(client, collection_name="Shared_Node", tenant="ds-1")

        assert len(client.collections.created) == 1
        assert client.collections.created[0]["multi_tenancy_config"] is not None
        assert client.collections.collection.tenants.created == ["ds-1"]
        # The cache key is tenant-scoped so other datasets sharing the collection are not skipped.
        assert list(redis.store) == ["vector_indexing_Shared_Node_ds-1"]

    def test_create_collection_no_mt_config_without_tenant(self) -> None:
        client = _FakeClient(present=False)

        redis = self._create(client, collection_name="Legacy_Node", tenant=None)

        assert len(client.collections.created) == 1
        assert client.collections.created[0]["multi_tenancy_config"] is None
        assert client.collections.collection.tenants.created == []
        assert list(redis.store) == ["vector_indexing_Legacy_Node"]

    def test_second_tenant_on_existing_collection_only_adds_tenant(self) -> None:
        client = _FakeClient(present=True)
        client.collections.collection.tenants.existing.add("ds-1")

        self._create(client, collection_name="Shared_Node", tenant="ds-2")

        assert client.collections.created == []
        assert client.collections.collection.tenants.created == ["ds-2"]

    def test_cached_tenant_skips_creation(self) -> None:
        client = _FakeClient(present=False)
        redis = _FakeRedis()
        redis.store["vector_indexing_Shared_Node_ds-1"] = 1

        with _dify_config(**_INDEX_CONFIG_DEFAULTS), patch.object(weaviate_vector_module, "redis_client", redis):
            _make_vector(client, collection_name="Shared_Node", tenant="ds-1")._create_collection()

        assert client.collections.exists_calls == []
        assert client.collections.created == []

    @pytest.mark.parametrize(
        ("index_type", "expects_async_hint"),
        [("dynamic", True), ("hnsw", False)],
    )
    def test_create_failure_is_logged_and_reraised(
        self, index_type: str, expects_async_hint: bool, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = _FakeClient(present=False)
        client.collections.create_error = RuntimeError("async indexing disabled")

        with (
            caplog.at_level(logging.ERROR, logger=weaviate_vector_module.logger.name),
            pytest.raises(RuntimeError, match="async indexing disabled"),
        ):
            self._create(client, collection_name="Shared_Node", tenant=None, WEAVIATE_INDEX_TYPE=index_type)

        assert "Error creating collection Shared_Node" in caplog.text
        assert ("ASYNC_INDEXING=true" in caplog.text) is expects_async_hint
