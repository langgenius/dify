"""Native inverted indexes for Elasticsearch, Weaviate and Qdrant.

For raw indexes the database tokenizes original text and queries. Native
scores are optional. Old indexes remain readable using their original format.
"""

import hashlib
import math
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from services.knowledge_fs.text_store import TextMatch, TextPayload, TextPoint, TextResult
from services.knowledge_fs.vector_store import VectorStoreUnavailableError

if TYPE_CHECKING:
    from elasticsearch import Elasticsearch
    from qdrant_client import QdrantClient
    from qdrant_client.http.models import CollectionInfo
    from weaviate import WeaviateClient


def _missing(payload: TextPayload) -> TextResult:
    """Return empty reads or deletes for a missing index, rejecting searches."""
    if payload.operation == "search":
        raise VectorStoreUnavailableError("KnowledgeFS full-text index is missing")
    return {"points": [], "matches": []}


def _native_match(point_id: str, score: float | None) -> TextMatch:
    """Omit missing native scores. The shared validator enforces version and batch consistency."""
    if score is None:
        return {"id": point_id}
    return {"id": point_id, "score": score}


class ElasticsearchTextStore:
    def __init__(self, client: "Elasticsearch"):
        self.client = client

    def execute(self, payload: TextPayload) -> TextResult:
        """Use the scope's exact analyzer and restrict native matches to authorized IDs.

        Reject incompatible mappings, incomplete writes and partial search responses.
        """
        from elasticsearch import BadRequestError

        analyzer = "cjk" if payload.text_format else "whitespace"

        name = payload.scope.collection_name
        if not self.client.indices.exists(index=name):
            if payload.operation != "upsert":
                return _missing(payload)
            try:
                self.client.indices.create(
                    index=name,
                    mappings={
                        "dynamic": "strict",
                        "properties": {
                            "generation_id": {"type": "keyword"},
                            "content_hash": {"type": "keyword"},
                            "text": {"type": "text", "analyzer": analyzer},
                        },
                    },
                )
            except BadRequestError as error:
                if error.error != "resource_already_exists_exception":
                    raise
        properties = self.client.indices.get_mapping(index=name)[name]["mappings"].get("properties", {})
        if properties.get("text", {}).get("type") != "text" or properties["text"].get("analyzer") != analyzer:
            raise VectorStoreUnavailableError("Incompatible full-text index schema")
        if payload.operation in {"upsert", "delete"}:
            operations: list[dict[str, Any]] = []
            if payload.operation == "upsert":
                for point in payload.points:
                    operations.extend([{"index": {"_index": name, "_id": point.id}}, point.model_dump(exclude={"id"})])
            else:
                operations = [{"delete": {"_index": name, "_id": point_id}} for point_id in payload.ids]
            result = self.client.bulk(operations=operations, refresh="wait_for")
            action = "index" if payload.operation == "upsert" else "delete"
            count = len(payload.points) if action == "index" else len(payload.ids)
            if len(result["items"]) != count or any(
                item.get(action, {}).get("status") not in ({200, 201} if action == "index" else {200, 202, 404})
                for item in result["items"]
            ):
                raise VectorStoreUnavailableError("Full-text batch was not acknowledged")
            if payload.operation == "delete" and self._get(name, payload.ids):
                raise VectorStoreUnavailableError("Full-text deletion is not visible")
        elif payload.operation == "get":
            return {"points": self._get(name, payload.ids), "matches": []}
        else:
            result = self.client.search(
                index=name,
                size=payload.limit,
                source=False,
                allow_partial_search_results=False,
                query={
                    "bool": {
                        "must": [
                            {
                                "match": {
                                    "text": {"query": payload.query, "operator": "or" if payload.text_format else "and"}
                                }
                            }
                        ],
                        "filter": [{"ids": {"values": payload.ids}}],
                    }
                },
            )
            if result.get("timed_out") or result.get("_shards", {}).get("failed", 0):
                raise VectorStoreUnavailableError("Full-text search was incomplete")
            return {"points": [], "matches": [_native_match(h["_id"], h.get("_score")) for h in result["hits"]["hits"]]}
        return {"points": [], "matches": []}

    def _get(self, name: str, ids: list[str]) -> list[dict[str, Any]]:
        docs = self.client.mget(index=name, ids=ids)["docs"]
        if len(docs) != len(ids) or any("error" in doc for doc in docs):
            raise VectorStoreUnavailableError("Full-text read was incomplete")
        return [TextPoint.model_validate({"id": d["_id"], **d["_source"]}).model_dump() for d in docs if d.get("found")]


class WeaviateTextStore:
    def __init__(self, client: "WeaviateClient"):
        self.client = client

    def execute(self, payload: TextPayload) -> TextResult:
        """Use a verified scope-specific tokenizer and bounded authorized-ID filter.

        Fail if the server lacks the expected tokenizer or cannot confirm an operation.
        """
        from weaviate.classes.config import (
            Configure,
            ConsistencyLevel,
            DataType,
            Property,
            StopwordsPreset,
            Tokenization,
        )
        from weaviate.classes.data import DataObject
        from weaviate.classes.query import BM25Operator, Filter, MetadataQuery

        name = payload.scope.collection_name.capitalize()
        description = (
            "KnowledgeFS full-text v2 (word, gse_ch)"
            if payload.text_format
            else "KnowledgeFS full-text v1; whitespace tokens; BM25"
        )
        tokenizers = (
            {"text": Tokenization.WORD, "text_zh": Tokenization.GSE_CH}
            if payload.text_format
            else {"text": Tokenization.WHITESPACE}
        )
        if not self.client.collections.exists(name):
            if payload.operation != "upsert":
                return _missing(payload)
            try:
                self.client.collections.create(
                    name=name,
                    description=description,
                    vectorizer_config=Configure.Vectorizer.none(),
                    vector_index_config=Configure.VectorIndex.none(),
                    inverted_index_config=Configure.inverted_index(stopwords_preset=StopwordsPreset.NONE),
                    properties=[
                        *[
                            Property(name=key, data_type=DataType.TEXT, tokenization=tokenizer)
                            for key, tokenizer in tokenizers.items()
                        ],
                        *[
                            Property(
                                name=key,
                                data_type=DataType.TEXT,
                                tokenization=Tokenization.FIELD,
                                index_searchable=False,
                            )
                            for key in ("generation_id", "content_hash")
                        ],
                    ],
                )
            except Exception:
                if not self.client.collections.exists(name):
                    raise
        collection = self.client.collections.use(name).with_consistency_level(ConsistencyLevel.ALL)
        config = collection.config.get()
        properties = {p.name: p for p in config.properties}
        if (
            config.description != description
            or config.multi_tenancy_config.enabled
            or any(
                key not in properties or properties[key].tokenization != tokenizer
                for key, tokenizer in tokenizers.items()
            )
        ):
            raise VectorStoreUnavailableError("Incompatible full-text index schema")
        if payload.operation == "upsert":
            result = collection.data.insert_many(
                [
                    DataObject(
                        uuid=p.id,
                        properties={
                            **p.model_dump(exclude={"id"}),
                            **({"text_zh": p.text} if payload.text_format else {}),
                        },
                    )
                    for p in payload.points
                ]
            )
            if result.has_errors or len(result.uuids) != len(payload.points):
                raise VectorStoreUnavailableError("Full-text batch was not acknowledged")
        elif payload.operation == "get":
            objects = collection.query.fetch_objects(
                filters=Filter.by_id().contains_any(payload.ids), limit=len(payload.ids)
            ).objects
            points = []
            for obj in objects:
                fields = dict(obj.properties)
                if payload.text_format and fields.pop("text_zh", None) != fields.get("text"):
                    raise VectorStoreUnavailableError("Full-text readback mismatch")
                points.append(TextPoint.model_validate({"id": str(obj.uuid), **fields}).model_dump())
            return {"points": points, "matches": []}
        elif payload.operation == "search":
            # GSE_CH also indexes Latin words as individual letters. Choose native
            # fields by script, always sending the complete, unchanged query. For
            # mixed queries require all tokens within one field so common letters
            # cannot crowd genuine matches out of the bounded candidate window.
            # Mixed questions with extra words or punctuation can lose lexical hits.
            query_properties = ["text"]
            if payload.text_format and re.search(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]", payload.query):
                query_properties = ["text", "text_zh"] if re.search("[a-zA-Z0-9]", payload.query) else ["text_zh"]
            objects = collection.query.bm25(
                query=payload.query,
                query_properties=query_properties,
                operator=BM25Operator.or_(minimum_match=1)
                if payload.text_format and len(query_properties) == 1
                else BM25Operator.and_(),
                filters=Filter.by_id().contains_any(payload.ids),
                limit=payload.limit,
                return_metadata=MetadataQuery(score=True),
                return_properties=False,
            ).objects
            return {"points": [], "matches": [_native_match(str(obj.uuid), obj.metadata.score) for obj in objects]}
        else:
            where = Filter.by_id().contains_any(payload.ids)
            deleted = collection.data.delete_many(where=where)
            if deleted.failed or collection.query.fetch_objects(filters=where, limit=1).objects:
                raise VectorStoreUnavailableError("Full-text deletion is not visible")
        return {"points": [], "matches": []}


def lexical_sparse_vector(text: str) -> tuple[list[int], list[float]]:
    """Log-TF cosine; deterministic vocabulary hashing, no learned embedding calls.

    A separate exact-token payload filter prevents hash collisions from producing
    matches for documents that contain none of the actual query terms.
    """
    counts: Counter[int] = Counter()
    for token, count in Counter(text.split()).items():
        index = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
        counts[index] += count
    indices = sorted(counts)
    values = [1 + math.log(counts[index]) for index in indices]
    norm = math.hypot(*values)
    return indices, [v / norm for v in values]


class QdrantTextStore:
    def __init__(self, client: "QdrantClient", *, grpc_timeout: int | None = None):
        """Use the configured transport. A timeout is supplied only for gRPC clients."""
        self.client = client
        self.grpc_timeout = grpc_timeout

    def _collection(self, name: str) -> "CollectionInfo":
        """Read the exact schema, including legacy sparse vectors, or propagate the transport error."""
        if self.grpc_timeout is None:
            return self.client.get_collection(name)
        # The pinned 1.9 SDK omits sparse_vectors when converting gRPC collection
        # metadata. Recover it from the same response before checking either schema.
        from qdrant_client import grpc
        from qdrant_client.conversions.conversion import GrpcToRest

        raw = self.client.grpc_collections.Get(
            grpc.GetCollectionInfoRequest(collection_name=name), timeout=self.grpc_timeout
        ).result
        info = GrpcToRest.convert_collection_info(raw)
        info.config.params.sparse_vectors = GrpcToRest.convert_sparse_vector_config(
            raw.config.params.sparse_vectors_config
        )
        return info

    def execute(self, payload: TextPayload) -> TextResult:
        """Search by native text and ID filters for v2, preserving sparse v1 compatibility.

        The raw collection must have a multilingual text index before it can be queried.
        Retry interrupted initialization on writes only. Readback and deletion never
        require the index, so incomplete writes can still be cleaned up.
        """
        from grpc import RpcError, StatusCode
        from qdrant_client.http import models as m
        from qdrant_client.http.exceptions import UnexpectedResponse

        name = payload.scope.collection_name
        try:
            info = self._collection(name)
        except (UnexpectedResponse, RpcError) as error:
            missing = (
                error.status_code == 404
                if isinstance(error, UnexpectedResponse)
                else error.code() == StatusCode.NOT_FOUND
            )
            if not missing:
                raise
            if payload.operation != "upsert":
                return _missing(payload)
            try:
                self.client.create_collection(
                    name,
                    vectors_config={},
                    sparse_vectors_config=None if payload.text_format else {"lexical": m.SparseVectorParams()},
                )
            except (UnexpectedResponse, RpcError) as create_error:
                # The bundled build reports a concurrent create as 400 / INVALID_ARGUMENT.
                # Only accept a race after rereading and verifying the exact scoped schema.
                possible_race = (
                    create_error.status_code in {400, 409}
                    if isinstance(create_error, UnexpectedResponse)
                    else create_error.code() in {StatusCode.ALREADY_EXISTS, StatusCode.INVALID_ARGUMENT}
                )
                if not possible_race:
                    raise
            info = self._collection(name)
        if payload.text_format:
            if info.config.params.sparse_vectors or info.config.params.vectors:
                raise VectorStoreUnavailableError("Incompatible full-text index schema")
            if payload.operation in {"upsert", "search"}:
                expected = m.TextIndexParams(
                    type=m.TextIndexType.TEXT,
                    tokenizer=m.TokenizerType.MULTILINGUAL,
                    min_token_len=1,
                    max_token_len=128,
                    lowercase=True,
                )
                index = info.payload_schema.get("text")
                if index is None and payload.operation == "upsert":
                    self.client.create_payload_index(name, "text", field_schema=expected, wait=True)
                    index = self._collection(name).payload_schema.get("text")
                if index is None or index.data_type != m.PayloadSchemaType.TEXT or index.params != expected:
                    raise VectorStoreUnavailableError("Incompatible full-text index schema")
        elif "lexical" not in (info.config.params.sparse_vectors or {}):
            raise VectorStoreUnavailableError("Incompatible full-text index schema")
        elif payload.operation == "upsert" and "terms" not in info.payload_schema:
            self.client.create_payload_index(name, "terms", m.PayloadSchemaType.KEYWORD, wait=True)
        if payload.operation == "upsert":
            points: list[m.PointStruct] = []
            for point in payload.points:
                if payload.text_format:
                    points.append(m.PointStruct(id=point.id, vector={}, payload=point.model_dump(exclude={"id"})))
                else:
                    indices, values = lexical_sparse_vector(point.text)
                    points.append(
                        m.PointStruct(
                            id=point.id,
                            vector={"lexical": m.SparseVector(indices=indices, values=values)},
                            payload={**point.model_dump(exclude={"id"}), "terms": sorted(set(point.text.split()))},
                        )
                    )
            result = self.client.upsert(name, points, wait=True)
            if result.status != m.UpdateStatus.COMPLETED:
                raise VectorStoreUnavailableError("Full-text batch was not acknowledged")
        elif payload.operation == "get":
            records = self.client.retrieve(name, payload.ids, with_payload=True, with_vectors=False)
            return {
                "points": [
                    TextPoint.model_validate(
                        {"id": str(p.id), **{k: v for k, v in (p.payload or {}).items() if k != "terms"}}
                    ).model_dump()
                    for p in records
                ],
                "matches": [],
            }
        elif payload.operation == "search":
            if payload.text_format:
                records, _ = self.client.scroll(
                    name,
                    scroll_filter=m.Filter(
                        must=[
                            m.HasIdCondition(has_id=list(payload.ids)),
                            m.FieldCondition(key="text", match=m.MatchText(text=payload.query)),
                        ]
                    ),
                    limit=payload.limit,
                    with_payload=False,
                    with_vectors=False,
                )
                return {"points": [], "matches": [{"id": str(record.id)} for record in records]}
            indices, values = lexical_sparse_vector(payload.query)
            scored = self.client.search(
                name,
                query_vector=m.NamedSparseVector(name="lexical", vector=m.SparseVector(indices=indices, values=values)),
                query_filter=m.Filter(
                    must=[
                        m.HasIdCondition(has_id=list(payload.ids)),
                        *[
                            m.FieldCondition(key="terms", match=m.MatchValue(value=term))
                            for term in sorted(set(payload.query.split()))
                        ],
                    ]
                ),
                limit=payload.limit,
                with_payload=False,
                with_vectors=False,
            )
            return {"points": [], "matches": [{"id": str(p.id), "score": p.score} for p in scored]}
        else:
            result = self.client.delete(name, m.PointIdsList(points=list(payload.ids)), wait=True)
            if result.status != m.UpdateStatus.COMPLETED or self.client.retrieve(
                name, payload.ids, with_payload=False, with_vectors=False
            ):
                raise VectorStoreUnavailableError("Full-text deletion is not visible")
        return {"points": [], "matches": []}
