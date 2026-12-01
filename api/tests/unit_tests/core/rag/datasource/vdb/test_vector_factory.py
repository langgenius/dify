import base64
import json
import logging
import types
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from importlib.metadata import EntryPoint, EntryPoints
from types import SimpleNamespace
from typing import Protocol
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


class _VectorWithMultimodalDependencies(Protocol):
    _embeddings: Embeddings
    _vector_processor: BaseVector


def _install_multimodal_dependencies(
    vector: _VectorWithMultimodalDependencies,
    embeddings: _MultimodalEmbeddings,
    processor: _RecordingMultimodalProcessor,
) -> None:
    embeddings_port = create_autospec(Embeddings, instance=True, spec_set=True)
    embeddings_port.embed_multimodal_documents.side_effect = embeddings.embed_multimodal_documents
    processor_port = create_autospec(BaseVector, instance=True, spec_set=True)
    processor_port.text_exists.side_effect = processor.text_exists
    processor_port.create.side_effect = processor.create
    vector._embeddings = embeddings_port
    vector._vector_processor = processor_port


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
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._vector_processor = MagicMock()

    docs = [Document(page_content=f"doc-{i}", metadata={"doc_id": f"id-{i}"}) for i in range(1001)]
    vector._embeddings.embed_documents.side_effect = [
        [[0.1] for _ in range(1000)],
        [[0.2]],
    ]

    vector.create(texts=docs, trace_id="trace-1")

    assert vector._embeddings.embed_documents.call_count == 2
    assert vector._vector_processor.create.call_count == 2
    assert vector._vector_processor.create.call_args_list[0].kwargs["trace_id"] == "trace-1"

    vector._embeddings.embed_documents.reset_mock()
    vector._vector_processor.create.reset_mock()
    vector.create(texts=None)
    vector._embeddings.embed_documents.assert_not_called()
    vector._vector_processor.create.assert_not_called()


def test_create_logs_batch_count_as_progress_denominator(
    vector_factory_module: types.ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    """Progress logs must report the batch count, not a text count with the raw remainder."""
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_documents.side_effect = [
        [[0.1] for _ in range(1000)],
        [[0.2] for _ in range(500)],
    ]
    vector._vector_processor = MagicMock()

    docs = [Document(page_content=f"doc-{i}", metadata={"doc_id": f"id-{i}"}) for i in range(1500)]

    with caplog.at_level(logging.INFO):
        vector.create(texts=docs)

    progress = [record.getMessage() for record in caplog.records if "Processing batch" in record.getMessage()]
    assert progress == [
        "Processing batch 1/2 (1000 texts)",
        "Processing batch 2/2 (500 texts)",
    ]


def test_create_skips_empty_text_documents_before_embedding(vector_factory_module: types.ModuleType) -> None:
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_documents.return_value = [[0.1], [0.2]]
    vector._vector_processor = MagicMock()

    docs = [
        Document(page_content="foo", metadata={"doc_id": "id-1"}),
        Document(page_content="", metadata={"doc_id": "id-empty"}),
        Document(page_content="  \n", metadata={"doc_id": "id-blank"}),
        Document(page_content="bar", metadata={"doc_id": "id-2"}),
    ]

    vector.create(texts=docs, request_id="r-1")

    vector._embeddings.embed_documents.assert_called_once_with(["foo", "bar"])
    vector._vector_processor.create.assert_called_once_with(
        texts=[docs[0], docs[3]], embeddings=[[0.1], [0.2]], request_id="r-1"
    )

    vector._embeddings.embed_documents.reset_mock()
    vector._vector_processor.create.reset_mock()
    vector.create(texts=[docs[1], docs[2]])
    vector._embeddings.embed_documents.assert_not_called()
    vector._vector_processor.create.assert_not_called()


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
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_multimodal_documents.return_value = [[0.1, 0.2]]
    vector._vector_processor = MagicMock()
    vector._vector_processor.text_exists.return_value = False
    vector._session = sqlite_session
    vector._dataset = Dataset(tenant_id=upload_file.tenant_id, name="dataset", created_by=upload_file.created_by)
    monkeypatch.setattr(vector_factory_module.storage, "load_once", MagicMock(return_value=b"abc"))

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
    vector._embeddings.embed_multimodal_documents.assert_called_once_with(
        [{"content": file_base64, "content_type": "image", "file_id": upload_file.id}]
    )
    create_call = vector._vector_processor.create.call_args
    assert create_call.kwargs["embeddings"] == [[0.1, 0.2]]
    assert create_call.kwargs["request_id"] == "r-1"
    assert [document.metadata["document_id"] for document in create_call.kwargs["texts"]] == [upload_file.id]
    assert docs[0].metadata["document_id"] == "logical-document"

    vector._embeddings.embed_multimodal_documents.reset_mock()
    vector._vector_processor.create.reset_mock()
    vector.create_multimodal(file_documents=None)
    vector._embeddings.embed_multimodal_documents.assert_not_called()


class _RecordingEmbeddings:
    """Embeddings stand-in that returns a fixed vector list of any length."""

    def __init__(self, vectors: list[list[float]]) -> None:
        self._vectors = vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._vectors

    def embed_multimodal_documents(self, documents: list[dict]) -> list[list[float]]:
        return self._vectors


class _CreateRecorder:
    """Vector processor stand-in that records whether create was reached."""

    def __init__(self) -> None:
        self.create_calls: list[dict] = []

    def create(self, **kwargs) -> None:
        self.create_calls.append(kwargs)


class _FakeVectorFactory:
    """Factory stand-in returning the supplied processor from init_vector."""

    processor: _CreateRecorder | None = None

    def init_vector(self, dataset, attributes, embeddings, *, session):
        return _FakeVectorFactory.processor


def _build_vector(vector_factory_module, monkeypatch: pytest.MonkeyPatch, embeddings, processor):
    """Construct Vector through its real __init__ with a harmless backend.

    Going through the constructor keeps the initialisation contract that the
    guard script protects; only the backend and the embedding model are replaced.
    """
    _FakeVectorFactory.processor = processor
    monkeypatch.setattr(vector_factory_module.Vector, "get_vector_factory", staticmethod(lambda _t: _FakeVectorFactory))
    monkeypatch.setattr(vector_factory_module, "_LazyEmbeddings", lambda _dataset: embeddings)
    return vector_factory_module.Vector(_dataset(), session=None, vector_type="WEAVIATE")


def test_create_multimodal_rejects_embeddings_count_mismatch(
    vector_factory_module, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
):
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
    processor = _CreateRecorder()
    vector = _build_vector(vector_factory_module, monkeypatch, _RecordingEmbeddings([[0.1, 0.2]]), processor)
    vector._session = sqlite_session
    vector._dataset = Dataset(tenant_id=upload_file.tenant_id, name="dataset", created_by=upload_file.created_by)
    monkeypatch.setattr(vector_factory_module.storage, "load_once", lambda _key: b"abc")

    second_upload = UploadFile(
        tenant_id=upload_file.tenant_id,
        storage_type=StorageType.LOCAL,
        key="k-2",
        name="image2.png",
        size=3,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=upload_file.created_by,
        created_at=datetime.now(UTC),
        used=True,
    )
    sqlite_session.add(second_upload)
    sqlite_session.commit()

    docs = [
        Document(page_content="file-1", metadata={"doc_id": upload_file.id, "doc_type": "image"}),
        Document(page_content="file-2", metadata={"doc_id": second_upload.id, "doc_type": "image"}),
    ]

    with pytest.raises(ValueError, match="one embedding per document"):
        vector.create_multimodal(file_documents=docs, request_id="r-1")

    assert processor.create_calls == []

    vector._vector_processor.create.side_effect = RuntimeError("backend write failed")
    with pytest.raises(RuntimeError, match="backend write failed"):
        vector.create_multimodal(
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

    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    _install_multimodal_dependencies(vector, embeddings, processor)
    vector._session = None
    vector._dataset = Dataset(tenant_id=tenant_id, name="dataset", created_by=creator_id)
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

    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    _install_multimodal_dependencies(vector, embeddings, processor)
    vector._session = None
    vector._dataset = Dataset(tenant_id=tenant_id, name="dataset", created_by=creator_id)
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
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    embeddings = _MultimodalEmbeddings()
    processor = _RecordingMultimodalProcessor()
    _install_multimodal_dependencies(vector, embeddings, processor)
    vector._session = None
    vector._dataset = Dataset(tenant_id=str(uuid4()), name="dataset", created_by=str(uuid4()))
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
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._vector_processor = MagicMock()
    vector._filter_duplicate_texts = MagicMock()

    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1"}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
    ]
    vector._filter_duplicate_texts.return_value = [docs[0]]
    vector._embeddings.embed_documents.return_value = [[0.1]]

    vector.add_texts(docs, duplicate_check=True, flag=True)

    vector._filter_duplicate_texts.assert_called_once_with(docs)
    vector._vector_processor.create.assert_called_once_with(
        texts=[docs[0]], embeddings=[[0.1]], duplicate_check=True, flag=True
    )

    vector._filter_duplicate_texts.reset_mock()
    vector._vector_processor.create.reset_mock()
    vector._embeddings.embed_documents.return_value = [[0.2], [0.3]]

    vector.add_texts(docs, duplicate_check=False)

    vector._filter_duplicate_texts.assert_not_called()
    vector._vector_processor.create.assert_called_once()


def test_add_texts_skips_empty_text_documents(vector_factory_module: types.ModuleType) -> None:
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_documents.return_value = [[0.1]]
    vector._vector_processor = MagicMock()

    docs = [
        Document(page_content="keep", metadata={"doc_id": "id-1"}),
        Document(page_content="", metadata={"doc_id": "id-empty"}),
    ]

    vector.add_texts(docs, source="api")

    vector._embeddings.embed_documents.assert_called_once_with(["keep"])
    vector._vector_processor.create.assert_called_once_with(texts=[docs[0]], embeddings=[[0.1]], source="api")

    vector._embeddings.embed_documents.reset_mock()
    vector._vector_processor.create.reset_mock()
    vector.add_texts([docs[1]])
    vector._embeddings.embed_documents.assert_not_called()
    vector._vector_processor.create.assert_not_called()


def test_add_texts_filters_empty_documents_before_duplicate_check(vector_factory_module: types.ModuleType) -> None:
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_documents.return_value = [[0.1]]
    vector._vector_processor = MagicMock()
    vector._filter_duplicate_texts = MagicMock(return_value=[])

    docs = [
        Document(page_content="keep", metadata={"doc_id": "id-1"}),
        Document(page_content="   ", metadata={"doc_id": "id-empty"}),
    ]

    vector.add_texts(docs, duplicate_check=True)

    vector._filter_duplicate_texts.assert_called_once_with([docs[0]])
    vector._embeddings.embed_documents.assert_not_called()
    vector._vector_processor.create.assert_not_called()


def test_vector_delegation_methods(vector_factory_module: types.ModuleType) -> None:
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = MagicMock()
    vector._embeddings.embed_query.return_value = [0.1, 0.2]
    vector._vector_processor = MagicMock()
    vector._vector_processor.text_exists.return_value = True
    vector._vector_processor.search_by_vector.return_value = ["vector-doc"]
    vector._vector_processor.search_by_full_text.return_value = ["text-doc"]

    assert vector.text_exists("doc-1") is True
    vector.delete_by_ids(["doc-1"])
    vector.delete_by_metadata_field("doc_id", "doc-1")
    assert vector.search_by_vector("hello", top_k=3) == ["vector-doc"]
    assert vector.search_by_full_text("hello", top_k=3) == ["text-doc"]

    vector._vector_processor.delete_by_ids.assert_called_once_with(["doc-1"])
    vector._vector_processor.delete_by_metadata_field.assert_called_once_with("doc_id", "doc-1")


def test_search_by_file_uses_pre_authorized_file_key(vector_factory_module: types.ModuleType) -> None:
    vector = vector_factory_module.Vector.__new__(vector_factory_module.Vector)
    vector._embeddings = create_autospec(vector_factory_module.Embeddings, instance=True, spec_set=True)
    vector._vector_processor = create_autospec(vector_factory_module.BaseVector, instance=True, spec_set=True)
    vector._embeddings.embed_multimodal_query.return_value = [0.3, 0.4]
    vector._vector_processor.search_by_vector.return_value = ["hit"]

    with patch.object(
        vector_factory_module.storage, "load_once", autospec=True, return_value=b"file-bytes"
    ) as load_once:
        result = vector.search_by_file(file_id="file-id", file_key="blob-key", top_k=2)

    assert result == ["hit"]
    load_once.assert_called_once_with("blob-key")
    payload = vector._embeddings.embed_multimodal_query.call_args.args[0]
    assert payload["content_type"] == vector_factory_module.DocType.IMAGE
    assert payload["file_id"] == "file-id"
    vector._vector_processor.search_by_vector.assert_called_once_with([0.3, 0.4], top_k=2)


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


def test_add_texts_rejects_embeddings_count_mismatch(vector_factory_module, monkeypatch: pytest.MonkeyPatch):
    processor = _CreateRecorder()
    vector = _build_vector(vector_factory_module, monkeypatch, _RecordingEmbeddings([[0.1]]), processor)
    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1"}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
    ]

    with pytest.raises(ValueError, match="one embedding per document"):
        vector.add_texts(docs)

    assert processor.create_calls == []


def test_add_texts_rejects_extra_embeddings(vector_factory_module, monkeypatch: pytest.MonkeyPatch):
    processor = _CreateRecorder()
    vector = _build_vector(vector_factory_module, monkeypatch, _RecordingEmbeddings([[0.1], [0.2]]), processor)
    docs = [Document(page_content="a", metadata={"doc_id": "id-1"})]

    with pytest.raises(ValueError, match="one embedding per document"):
        vector.add_texts(docs)

    assert processor.create_calls == []
