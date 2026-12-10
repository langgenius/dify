from __future__ import annotations

import base64
import json
import logging
import types
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from importlib.metadata import EntryPoint, EntryPoints
from types import SimpleNamespace
from typing import TYPE_CHECKING, override
from unittest.mock import MagicMock, create_autospec, patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.rag.datasource.vdb.vector_base import BaseVector, VectorIndexStructDict
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from core.rag.models.document import Document
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from models.dataset import Dataset, Whitelist
from models.model import UploadFile

if TYPE_CHECKING:
    from core.rag.datasource.vdb.vector_factory import Vector


class _MultimodalEmbeddings:
    def __init__(self) -> None:
        self.calls: list[tuple[dict[str, object], ...]] = []

    def embed_multimodal_documents(self, documents: list[dict[str, object]]) -> list[list[float]]:
        self.calls.append(tuple(documents))
        return [[0.1] for _ in documents]


class _RecordingMultimodalProcessor:
    def __init__(self) -> None:
        self.create_calls: list[tuple[Document, ...]] = []
        self.existing_ids: set[str] = set()
        self.existence_checks: list[str] = []

    def text_exists(self, doc_id: str) -> bool:
        self.existence_checks.append(doc_id)
        return doc_id in self.existing_ids

    def create(self, *, texts: Sequence[Document], embeddings: Sequence[Sequence[float]]) -> None:
        assert len(texts) == len(embeddings)
        ids = {str(document.metadata["doc_id"]) for document in texts}
        if ids & self.existing_ids:
            raise RuntimeError("duplicate primary key")
        self.existing_ids.update(ids)
        self.create_calls.append(tuple(texts))


class _InMemoryEmbeddings(Embeddings):
    """Deterministic in-memory embeddings double for Vector tests.

    Preconditions:
        Inputs are non-empty text strings or multimodal document dicts.

    Postconditions:
        Produces deterministic single-float length vectors and retains
        embedded texts and multimodal payloads for behavioral assertions.
    """

    def __init__(self) -> None:
        self.embedded_texts: list[str] = []
        self.multimodal_documents: list[list[dict[str, object]]] = []
        self.multimodal_queries: list[dict[str, object]] = []

    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embedded_texts.extend(texts)
        return [[float(len(text))] for text in texts]

    @override
    def embed_query(self, text: str) -> list[float]:
        return [float(len(text))]

    @override
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, object]]) -> list[list[float]]:
        copied = [dict(document) for document in multimodel_documents]
        self.multimodal_documents.append(copied)
        return [[float(len(str(document.get("content", ""))))] for document in copied]

    @override
    def embed_multimodal_query(self, multimodel_document: dict[str, object]) -> list[float]:
        copied = dict(multimodel_document)
        self.multimodal_queries.append(copied)
        return [float(len(str(copied.get("content", ""))))]

    @override
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_documents(texts)

    @override
    async def aembed_query(self, text: str) -> list[float]:
        return self.embed_query(text)


class _InMemoryVectorProcessor(BaseVector):
    """Stateful in-memory BaseVector double storing documents and embeddings.

    Preconditions:
        Initialized with an optional collection name and optional write error.

    Postconditions:
        Persists documents across create, add_texts, delete, and search calls
        and tracks write batches, metadata kwargs, and existence checks.
    """

    def __init__(self, collection_name: str = "test_collection", *, write_error: Exception | None = None) -> None:
        super().__init__(collection_name)
        self.documents: dict[str, Document] = {}
        self.embeddings_by_doc_id: dict[str, list[float]] = {}
        self.write_batches: list[tuple[Document, ...]] = []
        self.write_metadata: list[dict[str, object]] = []
        self.existence_checks: list[str] = []
        self.write_error = write_error

    @override
    def get_type(self) -> str:
        return VectorType.QDRANT

    @override
    def create(self, texts: list[Document], embeddings: list[list[float]], **kwargs: object) -> None:
        if self.write_error is not None:
            raise self.write_error
        assert len(texts) == len(embeddings)
        self.write_batches.append(tuple(texts))
        self.write_metadata.append(dict(kwargs))
        for document, embedding in zip(texts, embeddings, strict=True):
            doc_id = (
                str(document.metadata.get("doc_id", document.page_content))
                if document.metadata
                else document.page_content
            )
            self.documents[doc_id] = document
            self.embeddings_by_doc_id[doc_id] = list(embedding)

    @override
    def add_texts(self, documents: list[Document], embeddings: list[list[float]], **kwargs: object) -> None:
        self.create(texts=documents, embeddings=embeddings, **kwargs)

    @override
    def text_exists(self, id: str) -> bool:
        self.existence_checks.append(id)
        return id in self.documents

    @override
    def delete_by_ids(self, ids: list[str]) -> None:
        for doc_id in ids:
            self.documents.pop(doc_id, None)
            self.embeddings_by_doc_id.pop(doc_id, None)

    @override
    def get_ids_by_metadata_field(self, key: str, value: str) -> list[str]:
        return [
            doc_id
            for doc_id, document in self.documents.items()
            if document.metadata is not None and document.metadata.get(key) == value
        ]

    @override
    def delete_by_metadata_field(self, key: str, value: str) -> None:
        self.delete_by_ids(self.get_ids_by_metadata_field(key, value))

    @override
    def search_by_vector(self, query_vector: list[float], **kwargs: object) -> list[Document]:
        matches = [
            document
            for doc_id, document in self.documents.items()
            if self.embeddings_by_doc_id.get(doc_id) == query_vector
        ]
        top_k = kwargs.get("top_k")
        if isinstance(top_k, int):
            return matches[:top_k]
        return matches

    @override
    def search_by_full_text(self, query: str, **kwargs: object) -> list[Document]:
        matches = [document for document in self.documents.values() if query in document.page_content]
        top_k = kwargs.get("top_k")
        if isinstance(top_k, int):
            return matches[:top_k]
        return matches

    @override
    def delete(self) -> None:
        self.documents.clear()
        self.embeddings_by_doc_id.clear()


def _build_vector(
    vector_factory_module: types.ModuleType,
    *,
    embeddings: Embeddings,
    processor: BaseVector,
    dataset: Dataset | None = None,
    session: Session | None = None,
) -> Vector:
    """Construct a real ``Vector`` through ``__init__`` using a stub backend factory.

    Preconditions: ``embeddings`` and ``processor`` satisfy the ``Embeddings`` and ``BaseVector``
    operations exercised by the caller.
    Postconditions: returns a ``Vector`` initialized via ``Vector.__init__`` with ``_embeddings``
    bound to ``embeddings``, ``_vector_processor`` bound to ``processor``, ``_dataset`` bound to
    ``dataset`` (or a default dataset), and ``_session`` bound to ``session``.
    """
    resolved_dataset = dataset if dataset is not None else _dataset()

    class _StubVectorFactory(vector_factory_module.AbstractVectorFactory):
        def init_vector(
            self,
            dataset: Dataset,
            attributes: list[str],
            embeddings: Embeddings,
            *,
            session: Session | None,
        ) -> BaseVector:
            return processor

    with patch.object(vector_factory_module.Vector, "get_vector_factory", return_value=_StubVectorFactory):
        return vector_factory_module.Vector(
            resolved_dataset,
            session=session,
            vector_type=VectorType.QDRANT,
            embeddings=embeddings,
        )


def _build_multimodal_vector(
    vector_factory_module: types.ModuleType,
    *,
    embeddings: _MultimodalEmbeddings,
    processor: _RecordingMultimodalProcessor,
    dataset: Dataset,
    session: Session | None = None,
) -> Vector:
    """Construct a ``Vector`` through ``__init__`` wired to autospecced multimodal test doubles.

    Preconditions: ``embeddings`` and ``processor`` implement the multimodal embedding and
    recording backend callbacks required by ``Vector.create_multimodal``.
    Postconditions: returns a ``Vector`` initialized via ``Vector.__init__`` whose embedding and
    processor ports delegate to ``embeddings`` and ``processor``.
    """
    embeddings_port = create_autospec(Embeddings, instance=True, spec_set=True)
    embeddings_port.embed_multimodal_documents.side_effect = embeddings.embed_multimodal_documents
    processor_port = create_autospec(BaseVector, instance=True, spec_set=True)
    processor_port.text_exists.side_effect = processor.text_exists
    processor_port.create.side_effect = processor.create
    return _build_vector(
        vector_factory_module,
        embeddings=embeddings_port,
        processor=processor_port,
        dataset=dataset,
        session=session,
    )


class _Unset:
    """Marker for "caller did not pass index_struct_dict" so unset differs from None."""


_UNSET = _Unset()


def _dataset(
    *,
    index_struct_dict: VectorIndexStructDict | None | _Unset = _UNSET,
    tenant_id: str = "tenant-1",
) -> Dataset:
    dataset = Dataset(
        id="dataset-1",
        tenant_id=tenant_id,
        name="Dataset",
        description="",
        created_by="user-1",
        embedding_model_provider="openai",
        embedding_model="text-embedding-3-small",
    )
    if not isinstance(index_struct_dict, _Unset):
        dataset.index_struct = json.dumps(index_struct_dict) if index_struct_dict is not None else None
    return dataset


@pytest.fixture
def vector_factory_module() -> Iterator[types.ModuleType]:
    """Reload the factory module and leave no cached test factories after the case."""
    import importlib

    from core.rag.datasource.vdb import vector_backend_registry as reg

    reg.clear_vector_factory_cache()
    import core.rag.datasource.vdb.vector_factory as module

    try:
        yield importlib.reload(module)
    finally:
        # The registry cache outlives each test and must be cleared explicitly.
        reg.clear_vector_factory_cache()


def test_gen_index_struct_dict(vector_factory_module: types.ModuleType) -> None:
    result = vector_factory_module.AbstractVectorFactory.gen_index_struct_dict(
        vector_factory_module.VectorType.WEAVIATE,
        "collection_1",
    )

    assert result == {
        "type": vector_factory_module.VectorType.WEAVIATE,
        "vector_store": {"class_prefix": "collection_1"},
    }


@pytest.mark.parametrize(
    ("vector_type", "module_path", "class_name"),
    [
        ("CHROMA", "dify_vdb_chroma.chroma_vector", "ChromaVectorFactory"),
        ("MILVUS", "dify_vdb_milvus.milvus_vector", "MilvusVectorFactory"),
        (
            "ALIBABACLOUD_MYSQL",
            "dify_vdb_alibabacloud_mysql.alibabacloud_mysql_vector",
            "AlibabaCloudMySQLVectorFactory",
        ),
        ("MYSCALE", "dify_vdb_myscale.myscale_vector", "MyScaleVectorFactory"),
        ("PGVECTOR", "dify_vdb_pgvector.pgvector", "PGVectorFactory"),
        ("VASTBASE", "dify_vdb_vastbase.vastbase_vector", "VastbaseVectorFactory"),
        ("PGVECTO_RS", "dify_vdb_pgvecto_rs.pgvecto_rs", "PGVectoRSFactory"),
        ("QDRANT", "dify_vdb_qdrant.qdrant_vector", "QdrantVectorFactory"),
        ("RELYT", "dify_vdb_relyt.relyt_vector", "RelytVectorFactory"),
        (
            "ELASTICSEARCH",
            "dify_vdb_elasticsearch.elasticsearch_vector",
            "ElasticSearchVectorFactory",
        ),
        (
            "ELASTICSEARCH_JA",
            "dify_vdb_elasticsearch.elasticsearch_ja_vector",
            "ElasticSearchJaVectorFactory",
        ),
        ("TIDB_VECTOR", "dify_vdb_tidb_vector.tidb_vector", "TiDBVectorFactory"),
        ("WEAVIATE", "dify_vdb_weaviate.weaviate_vector", "WeaviateVectorFactory"),
        ("TENCENT", "dify_vdb_tencent.tencent_vector", "TencentVectorFactory"),
        ("ORACLE", "dify_vdb_oracle.oraclevector", "OracleVectorFactory"),
        (
            "OPENSEARCH",
            "dify_vdb_opensearch.opensearch_vector",
            "OpenSearchVectorFactory",
        ),
        ("ANALYTICDB", "dify_vdb_analyticdb.analyticdb_vector", "AnalyticdbVectorFactory"),
        ("COUCHBASE", "dify_vdb_couchbase.couchbase_vector", "CouchbaseVectorFactory"),
        ("BAIDU", "dify_vdb_baidu.baidu_vector", "BaiduVectorFactory"),
        ("VIKINGDB", "dify_vdb_vikingdb.vikingdb_vector", "VikingDBVectorFactory"),
        ("UPSTASH", "dify_vdb_upstash.upstash_vector", "UpstashVectorFactory"),
        (
            "TIDB_ON_QDRANT",
            "dify_vdb_tidb_on_qdrant.tidb_on_qdrant_vector",
            "TidbOnQdrantVectorFactory",
        ),
        ("LINDORM", "dify_vdb_lindorm.lindorm_vector", "LindormVectorStoreFactory"),
        ("OCEANBASE", "dify_vdb_oceanbase.oceanbase_vector", "OceanBaseVectorFactory"),
        ("SEEKDB", "dify_vdb_oceanbase.oceanbase_vector", "OceanBaseVectorFactory"),
        ("OPENGAUSS", "dify_vdb_opengauss.opengauss", "OpenGaussFactory"),
        ("TABLESTORE", "dify_vdb_tablestore.tablestore_vector", "TableStoreVectorFactory"),
        (
            "HUAWEI_CLOUD",
            "dify_vdb_huawei_cloud.huawei_cloud_vector",
            "HuaweiCloudVectorFactory",
        ),
        ("MATRIXONE", "dify_vdb_matrixone.matrixone_vector", "MatrixoneVectorFactory"),
        ("CLICKZETTA", "dify_vdb_clickzetta.clickzetta_vector", "ClickzettaVectorFactory"),
        ("IRIS", "dify_vdb_iris.iris_vector", "IrisVectorFactory"),
        ("HOLOGRES", "dify_vdb_hologres.hologres_vector", "HologresVectorFactory"),
    ],
)
def test_get_vector_factory_supported(
    vector_factory_module: types.ModuleType,
    vector_type: str,
    module_path: str,
    class_name: str,
) -> None:
    pytest.importorskip(module_path)
    result_cls = vector_factory_module.Vector.get_vector_factory(getattr(vector_factory_module.VectorType, vector_type))

    assert result_cls.__module__ == module_path
    assert result_cls.__name__ == class_name


def test_get_vector_factory_unsupported(vector_factory_module: types.ModuleType) -> None:
    with pytest.raises(ValueError, match="not supported"):
        vector_factory_module.Vector.get_vector_factory("unknown")


def test_get_vector_factory_entry_point_loads_real_factory(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("dify_vdb_qdrant.qdrant_vector")

    from core.rag.datasource.vdb import vector_backend_registry as reg

    reg.clear_vector_factory_cache()
    entry_point = EntryPoint(
        name="qdrant",
        value="dify_vdb_qdrant.qdrant_vector:QdrantVectorFactory",
        group="dify.vector_backends",
    )
    monkeypatch.setattr(reg, "entry_points", lambda: EntryPoints((entry_point,)))

    result_cls = vector_factory_module.Vector.get_vector_factory(vector_factory_module.VectorType.QDRANT)
    assert result_cls.__module__ == "dify_vdb_qdrant.qdrant_vector"
    assert result_cls.__name__ == "QdrantVectorFactory"


def test_vector_init_uses_default_and_custom_attributes(
    vector_factory_module: types.ModuleType, unbound_session: Session
) -> None:
    dataset = _dataset()

    with patch.object(vector_factory_module.Vector, "_init_vector", return_value="processor") as init_vector:
        default_vector = vector_factory_module.Vector(dataset, session=unbound_session)
        custom_vector = vector_factory_module.Vector(dataset, attributes=["doc_id"], session=unbound_session)

    # `is_summary` and `original_chunk_id` must be in the default return-properties
    # projection so summary index retrieval works on backends that honor the list
    # as an explicit projection (e.g. Weaviate). See #34884.
    assert default_vector._attributes == [
        "doc_id",
        "dataset_id",
        "document_id",
        "doc_hash",
        "doc_type",
        "is_summary",
        "original_chunk_id",
    ]
    assert custom_vector._attributes == ["doc_id"]
    # ``_embeddings`` is now a lazy proxy that defers materializing the real
    # embedding model until ``embed_*`` is invoked, so cleanup paths never
    # trigger billing/feature-service calls during ``Vector(dataset, session=...)``
    # construction. See ``_LazyEmbeddings``.
    assert isinstance(default_vector._embeddings, vector_factory_module._LazyEmbeddings)
    assert default_vector._session is unbound_session
    assert custom_vector._session is unbound_session
    assert default_vector._vector_processor == "processor"
    assert [call.kwargs["session"] for call in init_vector.call_args_list] == [unbound_session, unbound_session]


@pytest.mark.parametrize("with_session", [True, False])
def test_vector_with_resolved_type_passes_session(
    vector_factory_module: types.ModuleType, unbound_session: Session, with_session: bool
) -> None:
    dataset = _dataset()
    session = unbound_session if with_session else None
    factory = MagicMock()
    with (
        patch.object(vector_factory_module.Vector, "get_vector_factory", return_value=factory),
        patch.object(vector_factory_module.Vector, "resolve_vector_type") as resolve_vector_type,
    ):
        vector = vector_factory_module.Vector(dataset, session=session, vector_type="qdrant")

    resolve_vector_type.assert_not_called()
    factory.return_value.init_vector.assert_called_once_with(
        dataset, vector._attributes, vector._embeddings, session=session
    )
    assert vector._vector_processor is factory.return_value.init_vector.return_value


def test_lazy_embeddings_defer_real_load_until_first_embed_call(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``Vector(dataset, session=...)`` must not transitively call ``ModelManager`` during
    construction. The real embedding model should only be materialized on the
    first ``embed_*`` call (i.e. create / search paths) so cleanup paths
    (``delete_by_ids`` / ``delete``) remain resilient to billing-API failures.
    """
    for_tenant_mock = MagicMock(side_effect=AssertionError("ModelManager.for_tenant must not be called eagerly"))
    monkeypatch.setattr(vector_factory_module.ModelManager, "for_tenant", for_tenant_mock)

    dataset = _dataset()

    proxy = vector_factory_module._LazyEmbeddings(dataset)

    # Construction alone does not trigger ModelManager / FeatureService / BillingService.
    for_tenant_mock.assert_not_called()

    # Exercising an embed_* method materializes the real model exactly once.
    inner_model = MagicMock()
    inner_model.embed_documents.return_value = [[0.1, 0.2]]
    cached_embedding_mock = MagicMock(return_value=inner_model)
    real_for_tenant = MagicMock()
    real_for_tenant.get_model_instance.return_value = "embedding-model-instance"
    monkeypatch.setattr(vector_factory_module.ModelManager, "for_tenant", MagicMock(return_value=real_for_tenant))
    monkeypatch.setattr(vector_factory_module, "CacheEmbedding", cached_embedding_mock)

    result = proxy.embed_documents(["hello"])

    assert result == [[0.1, 0.2]]
    cached_embedding_mock.assert_called_once_with("embedding-model-instance")
    inner_model.embed_documents.assert_called_once_with(["hello"])

    # Subsequent calls reuse the materialized model (no re-resolution).
    inner_model.embed_documents.reset_mock()
    cached_embedding_mock.reset_mock()
    proxy.embed_documents(["world"])
    cached_embedding_mock.assert_not_called()
    inner_model.embed_documents.assert_called_once_with(["world"])


def test_lazy_embeddings_query_cache_hit_skips_model_resolution(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cached query vector should not construct ModelManager or a model instance."""
    proxy = vector_factory_module._LazyEmbeddings(_dataset())
    cached_vector = [0.1, 0.2]
    cache_lookup = MagicMock(return_value=cached_vector)
    for_tenant = MagicMock(side_effect=AssertionError("model resolution must be skipped on cache hit"))
    monkeypatch.setattr(vector_factory_module.CacheEmbedding, "get_cached_query_embedding", cache_lookup)
    monkeypatch.setattr(vector_factory_module.ModelManager, "for_tenant", for_tenant)

    result = proxy.embed_query("hello")

    assert result == cached_vector
    cache_lookup.assert_called_once_with("openai", "text-embedding-3-small", "hello")
    for_tenant.assert_not_called()
    assert proxy._real is None


def test_resolve_vector_type_prefers_dataset_index_struct(
    vector_factory_module: types.ModuleType, unbound_session: Session
) -> None:
    dataset = _dataset(
        index_struct_dict={
            "type": VectorType.UPSTASH,
            "vector_store": {"class_prefix": "collection_1"},
        }
    )

    result = vector_factory_module.Vector.resolve_vector_type(
        dataset,
        session=unbound_session,
        vector_store=None,
        whitelist_enabled=False,
    )

    assert result == VectorType.UPSTASH


def test_resolve_vector_type_uses_whitelist_override(
    vector_factory_module: types.ModuleType, sqlite_session: Session
) -> None:
    tenant_id = str(uuid4())
    sqlite_session.add(Whitelist(tenant_id=tenant_id, category="vector_db"))
    sqlite_session.commit()

    result = vector_factory_module.Vector.resolve_vector_type(
        _dataset(tenant_id=tenant_id, index_struct_dict=None),
        session=sqlite_session,
        vector_store=VectorType.CHROMA,
        whitelist_enabled=True,
    )

    assert result == VectorType.TIDB_ON_QDRANT


def test_resolve_vector_type_raises_when_vector_store_missing(
    vector_factory_module: types.ModuleType, unbound_session: Session
) -> None:
    with pytest.raises(ValueError, match="Vector store must be specified"):
        vector_factory_module.Vector.resolve_vector_type(
            _dataset(index_struct_dict=None),
            session=unbound_session,
            vector_store=None,
            whitelist_enabled=False,
        )


def test_create_batches_texts_and_skips_empty_input(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [Document(page_content=f"doc-{i}", metadata={"doc_id": f"id-{i}"}) for i in range(1001)]

    vector.create(texts=docs, trace_id="trace-1")

    assert [len(batch) for batch in processor.write_batches] == [1000, 1]
    assert len(processor.documents) == 1001
    assert vector.text_exists("id-0") is True
    assert vector.text_exists("id-1000") is True
    assert processor.write_metadata == [{"trace_id": "trace-1"}, {"trace_id": "trace-1"}]

    vector.create(texts=None)
    assert len(processor.write_batches) == 2
    assert len(processor.documents) == 1001


def test_create_logs_batch_count_as_progress_denominator(
    vector_factory_module: types.ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    """Progress logs must report the batch count, not a text count with the raw remainder."""
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [Document(page_content=f"doc-{i}", metadata={"doc_id": f"id-{i}"}) for i in range(1500)]

    with caplog.at_level(logging.INFO):
        vector.create(texts=docs)

    progress = [record.getMessage() for record in caplog.records if "Processing batch" in record.getMessage()]
    assert progress == [
        "Processing batch 1/2 (1000 texts)",
        "Processing batch 2/2 (500 texts)",
    ]
    assert len(processor.documents) == 1500


def test_create_skips_empty_text_documents_before_embedding(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [
        Document(page_content="foo", metadata={"doc_id": "id-1"}),
        Document(page_content="", metadata={"doc_id": "id-empty"}),
        Document(page_content="  \n", metadata={"doc_id": "id-blank"}),
        Document(page_content="bar", metadata={"doc_id": "id-2"}),
    ]

    vector.create(texts=docs, request_id="r-1")

    assert embeddings.embedded_texts == ["foo", "bar"]
    assert list(processor.documents) == ["id-1", "id-2"]
    assert processor.embeddings_by_doc_id == {
        "id-1": embeddings.embed_query("foo"),
        "id-2": embeddings.embed_query("bar"),
    }
    assert processor.write_metadata == [{"request_id": "r-1"}]

    vector.create(texts=[docs[1], docs[2]])
    assert embeddings.embedded_texts == ["foo", "bar"]
    assert len(processor.write_batches) == 1


def test_create_multimodal_filters_missing_uploads(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    upload_file = UploadFile(
        tenant_id=str(uuid4()),
        storage_type=StorageType.LOCAL,
        key="k-1",
        name="image.png",
        size=3,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
        created_at=datetime.now(UTC),
        used=True,
    )
    sqlite_session.add(upload_file)
    sqlite_session.commit()
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    dataset = Dataset(tenant_id=upload_file.tenant_id, name="dataset", created_by=upload_file.created_by)
    vector = _build_vector(
        vector_factory_module,
        embeddings=embeddings,
        processor=processor,
        dataset=dataset,
        session=sqlite_session,
    )
    monkeypatch.setattr(vector_factory_module.storage, "load_once", lambda _key: b"abc")

    docs = [
        Document(
            page_content="file-1",
            metadata={"doc_id": upload_file.id, "doc_type": "image", "document_id": "logical-document"},
        ),
        Document(page_content="file-2", metadata={"doc_id": str(uuid4()), "doc_type": "image"}),
    ]

    vector.create_multimodal(
        file_documents=docs,
        request_id="r-1",
    )

    file_base64 = base64.b64encode(b"abc").decode()
    assert embeddings.multimodal_documents == [
        [{"content": file_base64, "content_type": "image", "file_id": upload_file.id}]
    ]
    assert list(processor.documents) == [upload_file.id]
    assert processor.documents[upload_file.id].metadata["document_id"] == upload_file.id
    assert processor.embeddings_by_doc_id[upload_file.id] == [float(len(file_base64))]
    assert processor.write_metadata == [{"request_id": "r-1"}]
    assert docs[0].metadata["document_id"] == "logical-document"

    vector.create_multimodal(file_documents=None)
    assert len(processor.write_batches) == 1
    assert len(embeddings.multimodal_documents) == 1

    failing_processor = _InMemoryVectorProcessor(write_error=RuntimeError("backend write failed"))
    failing_vector = _build_vector(
        vector_factory_module,
        embeddings=embeddings,
        processor=failing_processor,
        dataset=dataset,
        session=sqlite_session,
    )
    with pytest.raises(RuntimeError, match="backend write failed"):
        failing_vector.create_multimodal(
            file_documents=[docs[0]],
            upload_file_keys={upload_file.id: upload_file.key},
        )


def test_create_multimodal_keeps_completed_batches_before_later_local_failure(
    vector_factory_module: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = str(uuid4())
    creator_id = str(uuid4())
    attachment_ids = [str(uuid4()) for _ in range(1001)]
    uploads: dict[str, UploadFile] = {}
    documents: list[Document] = []
    for position, attachment_id in enumerate(attachment_ids):
        upload = UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=f"key-{position}",
            name=f"image-{position}.png",
            size=3,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=creator_id,
            created_at=datetime.now(UTC),
            used=True,
        )
        upload.id = attachment_id
        uploads[attachment_id] = upload
        documents.append(Document(page_content="image", metadata={"doc_id": attachment_id, "doc_type": "image"}))

    load_count = 0

    def load_until_second_batch(_key: str) -> bytes:
        nonlocal load_count
        load_count += 1
        if load_count > 1000:
            raise OSError("second batch local read failed")
        return b"abc"

    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    vector = _build_multimodal_vector(
        vector_factory_module,
        embeddings=embeddings,
        processor=processor,
        dataset=Dataset(tenant_id=tenant_id, name="dataset", created_by=creator_id),
    )
    monkeypatch.setattr(vector_factory_module.storage, "load_once", load_until_second_batch)
    with pytest.raises(OSError, match="second batch local read failed"):
        vector.create_multimodal(
            file_documents=documents,
            upload_file_keys={file_id: upload.key for file_id, upload in uploads.items()},
        )

    assert len(processor.create_calls) == 1
    first_batch = processor.create_calls[0]
    assert [document.metadata["doc_id"] for document in first_batch] == attachment_ids[:1000]
    assert [document.metadata["document_id"] for document in first_batch] == attachment_ids[:1000]


def test_create_multimodal_stably_deduplicates_attachment_ids_before_batching(
    vector_factory_module: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = str(uuid4())
    creator_id = str(uuid4())
    attachment_ids = [str(uuid4()) for _ in range(1000)]
    uploads: dict[str, UploadFile] = {}
    documents: list[Document] = []
    for position, attachment_id in enumerate(attachment_ids):
        upload = UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=f"key-{position}",
            name=f"image-{position}.png",
            size=3,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=creator_id,
            created_at=datetime.now(UTC),
            used=True,
        )
        upload.id = attachment_id
        uploads[attachment_id] = upload
        documents.append(Document(page_content="image", metadata={"doc_id": attachment_id, "doc_type": "image"}))
    documents.append(Document(page_content="duplicate", metadata={"doc_id": attachment_ids[0], "doc_type": "image"}))

    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    vector = _build_multimodal_vector(
        vector_factory_module,
        embeddings=embeddings,
        processor=processor,
        dataset=Dataset(tenant_id=tenant_id, name="dataset", created_by=creator_id),
    )
    monkeypatch.setattr(vector_factory_module.storage, "load_once", lambda _key: b"abc")
    vector.create_multimodal(
        file_documents=documents,
        upload_file_keys={file_id: upload.key for file_id, upload in uploads.items()},
    )

    assert len(processor.create_calls) == 1
    assert [document.metadata["doc_id"] for document in processor.create_calls[0]] == attachment_ids
    assert [document.metadata["document_id"] for document in processor.create_calls[0]] == attachment_ids


def test_create_multimodal_supports_image_only_first_write_and_shared_replay(
    vector_factory_module: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attachment_id = str(uuid4())
    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    vector = _build_multimodal_vector(
        vector_factory_module,
        embeddings=embeddings,
        processor=processor,
        dataset=Dataset(tenant_id=str(uuid4()), name="dataset", created_by=str(uuid4())),
    )
    loaded_keys: list[str] = []

    def load_blob(key: str) -> bytes:
        loaded_keys.append(key)
        return b"abc"

    monkeypatch.setattr(vector_factory_module.storage, "load_once", load_blob)

    first_owner = Document(
        page_content="shared.png",
        metadata={"doc_id": attachment_id, "document_id": "document-1", "doc_type": "image"},
    )
    second_owner = Document(
        page_content="shared.png",
        metadata={"doc_id": attachment_id, "document_id": "document-2", "doc_type": "image"},
    )

    vector.create_multimodal([first_owner], upload_file_keys={attachment_id: "shared-key"})
    vector.create_multimodal([second_owner], upload_file_keys={attachment_id: "shared-key"})

    assert processor.existing_ids == {attachment_id}
    assert processor.existence_checks == [attachment_id, attachment_id]
    assert len(processor.create_calls) == 1
    assert len(embeddings.calls) == 1
    assert loaded_keys == ["shared-key"]


def test_add_texts_with_optional_duplicate_check(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1"}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
    ]
    processor.documents["id-1"] = docs[0]
    processor.embeddings_by_doc_id["id-1"] = embeddings.embed_query("a")

    vector.add_texts(docs, duplicate_check=True, flag=True)

    assert list(processor.documents) == ["id-1", "id-2"]
    assert processor.write_batches == [(docs[1],)]
    assert processor.write_metadata == [{"duplicate_check": True, "flag": True}]
    assert embeddings.embedded_texts == ["b"]

    updated_docs = [
        Document(page_content="a-v2", metadata={"doc_id": "id-1"}),
        Document(page_content="b-v2", metadata={"doc_id": "id-2"}),
    ]
    vector.add_texts(updated_docs, duplicate_check=False)

    assert processor.documents["id-1"].page_content == "a-v2"
    assert processor.documents["id-2"].page_content == "b-v2"
    assert processor.write_batches[-1] == tuple(updated_docs)
    assert embeddings.embedded_texts == ["b", "a-v2", "b-v2"]


def test_add_texts_skips_empty_text_documents(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [
        Document(page_content="keep", metadata={"doc_id": "id-1"}),
        Document(page_content="", metadata={"doc_id": "id-empty"}),
    ]

    vector.add_texts(docs, source="api")

    assert embeddings.embedded_texts == ["keep"]
    assert list(processor.documents) == ["id-1"]
    assert processor.embeddings_by_doc_id == {"id-1": embeddings.embed_query("keep")}
    assert processor.write_metadata == [{"source": "api"}]

    vector.add_texts([docs[1]])
    assert embeddings.embedded_texts == ["keep"]
    assert len(processor.write_batches) == 1


def test_add_texts_filters_empty_documents_before_duplicate_check(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    docs = [
        Document(page_content="keep", metadata={"doc_id": "id-1"}),
        Document(page_content="   ", metadata={"doc_id": "id-empty"}),
    ]
    processor.documents["id-1"] = docs[0]
    processor.embeddings_by_doc_id["id-1"] = embeddings.embed_query("keep")

    vector.add_texts(docs, duplicate_check=True)

    assert processor.existence_checks == ["id-1"]
    assert embeddings.embedded_texts == []
    assert processor.write_batches == []


def test_vector_delegation_methods(vector_factory_module: types.ModuleType) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    doc_one = Document(page_content="hello world", metadata={"doc_id": "doc-1", "dataset_tag": "alpha"})
    doc_two = Document(page_content="hello there", metadata={"doc_id": "doc-2", "dataset_tag": "alpha"})
    vector.create([doc_one, doc_two])

    assert vector.text_exists("doc-1") is True
    assert vector.text_exists("missing") is False
    assert vector.search_by_vector("hello world", top_k=1) == [doc_one]
    assert vector.search_by_full_text("hello", top_k=1) == [doc_one]

    vector.delete_by_ids(["doc-1"])
    assert vector.text_exists("doc-1") is False
    assert vector.text_exists("doc-2") is True

    vector.delete_by_metadata_field("dataset_tag", "alpha")
    assert vector.text_exists("doc-2") is False


def test_search_by_file_uses_pre_authorized_file_key(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    embeddings = _InMemoryEmbeddings()
    processor = _InMemoryVectorProcessor()
    vector = _build_vector(vector_factory_module, embeddings=embeddings, processor=processor)

    expected_b64 = base64.b64encode(b"file-bytes").decode()
    matching_vector = embeddings.embed_multimodal_query(
        {"content": expected_b64, "content_type": vector_factory_module.DocType.IMAGE, "file_id": "seed"}
    )
    embeddings.multimodal_queries.clear()

    matching_doc_1 = Document(page_content="img-1", metadata={"doc_id": "file-id", "document_id": "file-id"})
    matching_doc_2 = Document(page_content="img-2", metadata={"doc_id": "file-id-2", "document_id": "file-id-2"})
    unrelated_doc = Document(page_content="other", metadata={"doc_id": "other-id", "document_id": "other-id"})
    processor.create(
        texts=[matching_doc_1, matching_doc_2, unrelated_doc],
        embeddings=[matching_vector, matching_vector, [999.0]],
    )

    loaded_keys: list[str] = []

    def fake_load_once(key: str) -> bytes:
        loaded_keys.append(key)
        return b"file-bytes"

    monkeypatch.setattr(vector_factory_module.storage, "load_once", fake_load_once)

    result = vector.search_by_file(file_id="file-id", file_key="blob-key", top_k=1)

    assert result == [matching_doc_1]
    assert loaded_keys == ["blob-key"]
    assert embeddings.multimodal_queries == [
        {
            "content": expected_b64,
            "content_type": vector_factory_module.DocType.IMAGE,
            "file_id": "file-id",
        }
    ]


def test_delete_clears_redis_cache_when_collection_exists(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    delete_mock = MagicMock()
    redis_delete = MagicMock()
    monkeypatch.setattr(vector_factory_module.redis_client, "delete", redis_delete)

    processor = SimpleNamespace(delete=delete_mock, collection_name="collection_1")
    with patch.object(vector_factory_module.Vector, "_init_vector", return_value=processor):
        vector = vector_factory_module.Vector(_dataset(), session=unbound_session)

    vector.delete()

    delete_mock.assert_called_once()
    redis_delete.assert_called_once_with("vector_indexing_collection_1")

    vector._vector_processor = SimpleNamespace(delete=delete_mock, collection_name="")
    redis_delete.reset_mock()
    vector.delete()
    redis_delete.assert_not_called()


def test_get_embeddings_builds_cache_embedding(
    vector_factory_module: types.ModuleType, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    model_manager = MagicMock()
    model_manager.get_model_instance.return_value = "model-instance"

    for_tenant_mock = MagicMock(return_value=model_manager)
    monkeypatch.setattr(vector_factory_module.ModelManager, "for_tenant", for_tenant_mock)
    monkeypatch.setattr(vector_factory_module, "CacheEmbedding", MagicMock(return_value="cached-embedding"))

    with patch.object(vector_factory_module.Vector, "_init_vector", return_value=None):
        vector = vector_factory_module.Vector(_dataset(), session=unbound_session)

    result = vector._get_embeddings()

    assert result == "cached-embedding"
    for_tenant_mock.assert_called_once_with(tenant_id="tenant-1")
    model_manager.get_model_instance.assert_called_once_with(
        tenant_id="tenant-1",
        provider="openai",
        model_type=vector_factory_module.ModelType.TEXT_EMBEDDING,
        model="text-embedding-3-small",
    )


def test_filter_duplicate_texts_and_getattr(vector_factory_module: types.ModuleType, unbound_session: Session) -> None:
    class _Processor:
        def text_exists(self, doc_id: str) -> bool:
            return doc_id == "dup"

        def ping(self) -> str:
            return "pong"

    with patch.object(vector_factory_module.Vector, "_init_vector", return_value=_Processor()):
        vector = vector_factory_module.Vector(_dataset(), session=unbound_session)

    docs = [
        SimpleNamespace(page_content="no-meta", metadata=None),
        Document(page_content="empty-doc-id", metadata={"doc_id": ""}),
        Document(page_content="duplicate", metadata={"doc_id": "dup"}),
        Document(page_content="unique", metadata={"doc_id": "ok"}),
    ]

    filtered = vector._filter_duplicate_texts(docs)
    assert [doc.page_content for doc in filtered] == ["no-meta", "empty-doc-id", "unique"]

    assert vector.ping() == "pong"

    with pytest.raises(AttributeError):
        _ = vector.unknown_method

    vector._vector_processor = None
    with pytest.raises(AttributeError, match="vector_processor"):
        _ = vector.another_missing
