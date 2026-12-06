import importlib
import json
import sys
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from core.rag.models.document import Document
from models.dataset import Dataset

if TYPE_CHECKING:
    from dify_vdb_huawei_cloud.huawei_cloud_vector import HuaweiCloudVectorConfig


def _build_fake_elasticsearch_modules() -> dict[str, FakeModule]:
    elasticsearch = FakeModule("elasticsearch")

    class Elasticsearch:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            self.index = MagicMock()
            self.exists = MagicMock(return_value=False)
            self.delete = MagicMock()
            self.search = MagicMock(return_value={"hits": {"hits": []}})
            self.indices = SimpleNamespace(
                refresh=MagicMock(), delete=MagicMock(), exists=MagicMock(return_value=False), create=MagicMock()
            )

    elasticsearch.Elasticsearch = Elasticsearch
    return {"elasticsearch": elasticsearch}


@pytest.fixture
def huawei_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    for name, module in _build_fake_elasticsearch_modules().items():
        monkeypatch.setitem(sys.modules, name, module)

    import dify_vdb_huawei_cloud.huawei_cloud_vector as module

    return importlib.reload(module)


def _config(module: ModuleType) -> "HuaweiCloudVectorConfig":
    return module.HuaweiCloudVectorConfig(hosts="http://localhost:9200", username="user", password="pass")


def test_create_ssl_context(huawei_module: ModuleType) -> None:
    ctx = huawei_module.create_ssl_context()
    assert ctx.check_hostname is False
    assert ctx.verify_mode == huawei_module.ssl.CERT_NONE


def test_huawei_config_validation_and_params(huawei_module: ModuleType) -> None:
    with pytest.raises(ValidationError, match="HOSTS is required"):
        huawei_module.HuaweiCloudVectorConfig.model_validate({"hosts": ""})

    config = _config(huawei_module)
    params = config.to_elasticsearch_params()
    assert params["hosts"] == ["http://localhost:9200"]
    assert params["basic_auth"] == ("user", "pass")

    config = huawei_module.HuaweiCloudVectorConfig(hosts="host1,host2", username=None, password=None)
    params = config.to_elasticsearch_params()
    assert "basic_auth" not in params


def test_init_get_type_and_add_texts(huawei_module: ModuleType) -> None:
    vector = huawei_module.HuaweiCloudVector("COLLECTION", _config(huawei_module))

    assert vector._collection_name == "collection"
    assert vector.get_type() == huawei_module.VectorType.HUAWEI_CLOUD

    vector._get_uuids = MagicMock(return_value=["id-1", "id-2"])
    docs = [
        Document(page_content="a", metadata={"doc_id": "id-1"}),
        Document(page_content="b", metadata={"doc_id": "id-2"}),
    ]

    ids = vector.add_texts(docs, [[0.1], [0.2]])
    assert ids == ["id-1", "id-2"]
    assert vector._client.index.call_count == 2
    vector._client.indices.refresh.assert_called_once_with(index="collection")


def test_crud_methods(huawei_module: ModuleType) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))

    vector._client.exists.return_value = True
    assert vector.text_exists("id-1") is True

    vector.delete_by_ids([])
    vector._client.delete.assert_not_called()
    vector.delete_by_ids(["id-1"])
    vector._client.delete.assert_called_once_with(index="collection", id="id-1")

    vector._client.search.return_value = {"hits": {"hits": [{"_id": "id-1"}]}}
    vector.delete_by_ids = MagicMock()
    vector.delete_by_metadata_field("doc_id", "x")
    vector.delete_by_ids.assert_called_once_with(["id-1"])

    vector.delete_by_ids.reset_mock()
    vector._client.search.return_value = {"hits": {"hits": list[dict[str, object]]()}}
    vector.delete_by_metadata_field("doc_id", "x")
    vector.delete_by_ids.assert_not_called()

    vector.delete()
    vector._client.indices.delete.assert_called_once_with(index="collection")


def test_search_by_vector_and_full_text(huawei_module: ModuleType) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    vector._client.search.return_value = {
        "hits": {
            "hits": [
                {
                    "_score": 0.9,
                    "_source": {
                        huawei_module.Field.CONTENT_KEY: "doc-a",
                        huawei_module.Field.VECTOR: [0.1],
                        huawei_module.Field.METADATA_KEY: {"doc_id": "1"},
                    },
                },
                {
                    "_score": 0.1,
                    "_source": {
                        huawei_module.Field.CONTENT_KEY: "doc-b",
                        huawei_module.Field.VECTOR: [0.2],
                        huawei_module.Field.METADATA_KEY: {"doc_id": "2"},
                    },
                },
            ]
        }
    }

    docs = vector.search_by_vector([0.1, 0.2], top_k=2, score_threshold=0.5)
    assert len(docs) == 1
    assert docs[0].metadata["score"] == pytest.approx(0.9)

    query_body = vector._client.search.call_args.kwargs["body"]
    assert query_body["query"]["vector"][huawei_module.Field.VECTOR]["topk"] == 2

    vector._client.search.return_value = {
        "hits": {
            "hits": [
                {
                    "_source": {
                        huawei_module.Field.CONTENT_KEY: "text-hit",
                        huawei_module.Field.VECTOR: [0.3],
                        huawei_module.Field.METADATA_KEY: {"doc_id": "3"},
                    }
                }
            ]
        }
    }
    docs = vector.search_by_full_text("hello", top_k=3)
    assert len(docs) == 1
    assert docs[0].page_content == "text-hit"


def test_search_by_vector_skips_hits_without_metadata(
    huawei_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeDocument:
        def __init__(self, page_content: str, vector: list[float], metadata: dict[str, object]) -> None:
            self.page_content = page_content
            self.vector = vector
            self.metadata = None

    monkeypatch.setattr(huawei_module, "Document", FakeDocument)

    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    vector._client.search.return_value = {
        "hits": {
            "hits": [
                {
                    "_score": 0.9,
                    "_source": {
                        huawei_module.Field.CONTENT_KEY: "doc-a",
                        huawei_module.Field.VECTOR: [0.1],
                        huawei_module.Field.METADATA_KEY: {"doc_id": "1"},
                    },
                }
            ]
        }
    }

    docs = vector.search_by_vector([0.1, 0.2], top_k=1, score_threshold=0.5)

    assert docs == []


def test_create_and_create_collection_paths(huawei_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = MagicMock()
    lock.__enter__.return_value = None
    lock.__exit__.return_value = None
    monkeypatch.setattr(huawei_module.redis_client, "lock", MagicMock(return_value=lock))
    monkeypatch.setattr(huawei_module.redis_client, "set", MagicMock())

    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    vector.create_collection = MagicMock()
    vector.add_texts = MagicMock()

    docs = [Document(page_content="a", metadata={"doc_id": "1"})]
    vector.create(docs, [[0.1]])
    vector.create_collection.assert_called_once()
    vector.add_texts.assert_called_once_with(docs, [[0.1]])

    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    monkeypatch.setattr(huawei_module.redis_client, "get", MagicMock(return_value=1))
    vector.create_collection([[0.1, 0.2]], [{}])
    vector._client.indices.create.assert_not_called()

    monkeypatch.setattr(huawei_module.redis_client, "get", MagicMock(return_value=None))
    vector._client.indices.exists.return_value = False
    vector.create_collection([[0.1, 0.2]], [{}])
    vector._client.indices.create.assert_called_once()

    kwargs = vector._client.indices.create.call_args.kwargs
    mappings = kwargs["mappings"]
    assert mappings["properties"][huawei_module.Field.VECTOR]["dimension"] == 2
    metadata_props = mappings["properties"][huawei_module.Field.METADATA_KEY]["properties"]
    assert metadata_props["doc_id"] == {"type": "keyword"}
    assert metadata_props["document_id"] == {"type": "keyword"}
    assert kwargs["settings"] == {"index.vector": True}
    huawei_module.redis_client.set.assert_called_once()


def test_huawei_factory_branches(huawei_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = huawei_module.HuaweiCloudVectorFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(huawei_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(huawei_module.dify_config, "HUAWEI_CLOUD_HOSTS", "http://huawei-es:9200")
    monkeypatch.setattr(huawei_module.dify_config, "HUAWEI_CLOUD_USER", "user")
    monkeypatch.setattr(huawei_module.dify_config, "HUAWEI_CLOUD_PASSWORD", "pass")

    with patch.object(huawei_module, "HuaweiCloudVector", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=MagicMock(), session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=MagicMock(), session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].kwargs["index_name"] == "existing_collection"
    assert vector_cls.call_args_list[1].kwargs["index_name"] == "auto_collection"
    assert dataset_without_index.index_struct is not None


def _matches_document_id_filter(doc_id: str, filter_clause: dict[str, Any], *, legacy_dynamic_mapping: bool) -> bool:
    """Simulate ES/CSS terms matching on explicit keyword mapping vs legacy dynamic text+.keyword mapping."""
    bool_clause = filter_clause["bool"]
    assert isinstance(bool_clause, dict)
    should_clauses = bool_clause["should"]
    assert isinstance(should_clauses, list)

    matched = 0
    for clause in should_clauses:
        terms = clause["terms"]
        if "metadata.document_id" in terms:
            # Legacy dynamic text mapping tokenizes hyphenated UUIDs, so exact full-UUID terms fails.
            if not legacy_dynamic_mapping and doc_id in terms["metadata.document_id"]:
                matched += 1
        if "metadata.document_id.keyword" in terms:
            # Only legacy dynamic mapping exposes the .keyword subfield; explicit keyword mapping has none.
            if legacy_dynamic_mapping and doc_id in terms["metadata.document_id.keyword"]:
                matched += 1

    return matched >= int(bool_clause.get("minimum_should_match", 1))


@pytest.mark.parametrize(
    "filter_kwargs",
    [{}, {"document_ids_filter": None}, {"document_ids_filter": []}],
    ids=["omitted", "none", "empty_list"],
)
def test_search_without_document_ids_filter_preserves_query_shape(
    huawei_module: ModuleType, filter_kwargs: dict[str, Any]
) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))

    vector.search_by_vector([0.1, 0.2], top_k=3, **filter_kwargs)
    vector_body = vector._client.search.call_args.kwargs["body"]
    assert vector_body["size"] == 3
    vector_clause = vector_body["query"]["vector"][huawei_module.Field.VECTOR]
    assert vector_clause == {"vector": [0.1, 0.2], "topk": 3}
    assert "filter" not in vector_clause

    vector.search_by_full_text("hello", top_k=3, **filter_kwargs)
    ft_query = vector._client.search.call_args.kwargs["query"]
    assert ft_query == {"match": {huawei_module.Field.CONTENT_KEY: "hello"}}


def test_search_normalizes_tuple_document_ids_filter_to_list(huawei_module: ModuleType) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    doc_ids = ("doc-1", "doc-2")
    expected_filter = {
        "bool": {
            "should": [
                {"terms": {"metadata.document_id": ["doc-1", "doc-2"]}},
                {"terms": {"metadata.document_id.keyword": ["doc-1", "doc-2"]}},
            ],
            "minimum_should_match": 1,
        }
    }

    vector.search_by_vector([0.1, 0.2], top_k=2, document_ids_filter=doc_ids)
    sent_body = vector._client.search.call_args.kwargs["body"]
    assert sent_body["query"]["vector"][huawei_module.Field.VECTOR]["filter"] == expected_filter

    vector.search_by_full_text("hello", top_k=2, document_ids_filter=doc_ids)
    sent_query = vector._client.search.call_args.kwargs["query"]
    assert sent_query == {
        "bool": {
            "must": {"match": {huawei_module.Field.CONTENT_KEY: "hello"}},
            "filter": expected_filter,
        }
    }


@pytest.mark.parametrize("legacy_dynamic_mapping", [False, True], ids=["explicit_keyword", "legacy_dynamic_keyword"])
def test_search_by_vector_honors_document_ids_filter(huawei_module: ModuleType, legacy_dynamic_mapping: bool) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    selected_doc_id = "11111111-1111-1111-1111-111111111111"
    other_doc_id = "22222222-2222-2222-2222-222222222222"

    # Unselected doc has a stronger vector score (0.98) than the selected doc (0.82).
    indexed_hits: list[dict[str, Any]] = [
        {
            "_score": 0.98,
            "_source": {
                huawei_module.Field.CONTENT_KEY: "unselected stronger hit",
                huawei_module.Field.VECTOR: [0.9, 0.1],
                huawei_module.Field.METADATA_KEY: {"doc_id": "chunk-2", "document_id": other_doc_id},
            },
        },
        {
            "_score": 0.82,
            "_source": {
                huawei_module.Field.CONTENT_KEY: "selected doc hit",
                huawei_module.Field.VECTOR: [0.8, 0.2],
                huawei_module.Field.METADATA_KEY: {"doc_id": "chunk-1", "document_id": selected_doc_id},
            },
        },
    ]

    def fake_search(*, index: str, body: dict[str, Any]) -> dict[str, Any]:
        vector_clause = body["query"]["vector"][huawei_module.Field.VECTOR]
        filter_clause = vector_clause.get("filter")
        hits = [
            h
            for h in indexed_hits
            if filter_clause is None
            or _matches_document_id_filter(
                h["_source"][huawei_module.Field.METADATA_KEY]["document_id"],
                filter_clause,
                legacy_dynamic_mapping=legacy_dynamic_mapping,
            )
        ]
        return {"hits": {"hits": hits}}

    vector._client.search.side_effect = fake_search

    docs = vector.search_by_vector([0.9, 0.1], top_k=2, document_ids_filter=[selected_doc_id])

    assert [d.page_content for d in docs] == ["selected doc hit"]
    assert docs[0].metadata["document_id"] == selected_doc_id
    sent_body = vector._client.search.call_args.kwargs["body"]
    assert sent_body["query"]["vector"][huawei_module.Field.VECTOR]["filter"] == {
        "bool": {
            "should": [
                {"terms": {"metadata.document_id": [selected_doc_id]}},
                {"terms": {"metadata.document_id.keyword": [selected_doc_id]}},
            ],
            "minimum_should_match": 1,
        }
    }


@pytest.mark.parametrize("legacy_dynamic_mapping", [False, True], ids=["explicit_keyword", "legacy_dynamic_keyword"])
def test_search_by_full_text_honors_document_ids_filter(
    huawei_module: ModuleType, legacy_dynamic_mapping: bool
) -> None:
    vector = huawei_module.HuaweiCloudVector("collection", _config(huawei_module))
    selected_doc_id = "11111111-1111-1111-1111-111111111111"
    other_doc_id = "22222222-2222-2222-2222-222222222222"

    indexed_hits: list[dict[str, Any]] = [
        {
            "_source": {
                huawei_module.Field.CONTENT_KEY: "exact strong text match in unselected doc",
                huawei_module.Field.VECTOR: [0.9, 0.1],
                huawei_module.Field.METADATA_KEY: {"doc_id": "chunk-2", "document_id": other_doc_id},
            },
        },
        {
            "_source": {
                huawei_module.Field.CONTENT_KEY: "text match in selected doc",
                huawei_module.Field.VECTOR: [0.8, 0.2],
                huawei_module.Field.METADATA_KEY: {"doc_id": "chunk-1", "document_id": selected_doc_id},
            },
        },
    ]

    def fake_search(*, index: str, query: dict[str, Any], size: int) -> dict[str, Any]:
        filter_clause = query.get("bool", {}).get("filter") if "bool" in query else None
        hits = [
            h
            for h in indexed_hits
            if filter_clause is None
            or _matches_document_id_filter(
                h["_source"][huawei_module.Field.METADATA_KEY]["document_id"],
                filter_clause,
                legacy_dynamic_mapping=legacy_dynamic_mapping,
            )
        ]
        return {"hits": {"hits": hits[:size]}}

    vector._client.search.side_effect = fake_search

    docs = vector.search_by_full_text("match", top_k=2, document_ids_filter=[selected_doc_id])

    assert [d.page_content for d in docs] == ["text match in selected doc"]
    assert docs[0].metadata["document_id"] == selected_doc_id
    sent_query = vector._client.search.call_args.kwargs["query"]
    assert sent_query == {
        "bool": {
            "must": {"match": {huawei_module.Field.CONTENT_KEY: "match"}},
            "filter": {
                "bool": {
                    "should": [
                        {"terms": {"metadata.document_id": [selected_doc_id]}},
                        {"terms": {"metadata.document_id.keyword": [selected_doc_id]}},
                    ],
                    "minimum_should_match": 1,
                }
            },
        }
    }
