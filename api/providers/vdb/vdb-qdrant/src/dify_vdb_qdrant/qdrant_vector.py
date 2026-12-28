import json
import os
import uuid
from collections.abc import Generator, Iterable, Sequence
from itertools import islice
from typing import TYPE_CHECKING, Any, cast, override

import qdrant_client
from flask import current_app
from pydantic import BaseModel
from qdrant_client.http import models as rest
from qdrant_client.http.models import (
    FilterSelector,
    HnswConfigDiff,
    PayloadSchemaType,
    TextIndexParams,
    TextIndexType,
    TextScoringParams,
    TextScoringType,
    TokenizerType,
)
from qdrant_client.local.qdrant_local import QdrantLocal
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from core.rag.datasource.vdb.field import Field
from core.rag.datasource.vdb.vector_base import BaseVector, VectorIndexStructDict
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from core.rag.models.document import Document
from extensions.ext_database import db
from extensions.ext_redis import redis_client
from models.dataset import Dataset, DatasetCollectionBinding

if TYPE_CHECKING:
    from qdrant_client.conversions import common_types

    type DictFilter = dict[str, str | int | bool | dict | list]
    type MetadataFilter = DictFilter | common_types.Filter


class PathQdrantParams(BaseModel):
    path: str


class UrlQdrantParams(BaseModel):
    url: str
    api_key: str | None
    timeout: float
    verify: bool
    grpc_port: int
    prefer_grpc: bool


class QdrantConfig(BaseModel):
    endpoint: str
    api_key: str | None = None
    timeout: float = 20
    root_path: str | None = None
    grpc_port: int = 6334
    prefer_grpc: bool = False
    replication_factor: int = 1
    write_consistency_factor: int = 1

    def to_qdrant_params(self) -> PathQdrantParams | UrlQdrantParams:
        if self.endpoint and self.endpoint.startswith("path:"):
            path = self.endpoint.replace("path:", "")
            if not os.path.isabs(path):
                if not self.root_path:
                    raise ValueError("Root path is not set")
                path = os.path.join(self.root_path, path)

            return PathQdrantParams(path=path)
        else:
            return UrlQdrantParams(
                url=self.endpoint,
                api_key=self.api_key,
                timeout=self.timeout,
                verify=self.endpoint.startswith("https"),
                grpc_port=self.grpc_port,
                prefer_grpc=self.prefer_grpc,
            )


class QdrantVector(BaseVector):
    def __init__(self, collection_name: str, group_id: str, config: QdrantConfig, distance_func: str = "Cosine"):
        super().__init__(collection_name)
        self._client_config = config
        self._client = qdrant_client.QdrantClient(**self._client_config.to_qdrant_params().model_dump())
        self._distance_func = distance_func.upper()
        self._group_id = group_id

    @override
    def get_type(self) -> str:
        return VectorType.QDRANT

    def to_index_struct(self) -> VectorIndexStructDict:
        result: VectorIndexStructDict = {
            "type": self.get_type(),
            "vector_store": {"class_prefix": self._collection_name},
        }
        return result

    @override
    def create(self, texts: list[Document], embeddings: list[list[float]], **kwargs):
        if texts:
            # get embedding vector size
            vector_size = len(embeddings[0])
            # get collection name
            collection_name = self._collection_name
            # create collection
            self.create_collection(collection_name, vector_size)

            self.add_texts(texts, embeddings, **kwargs)

    def create_collection(self, collection_name: str, vector_size: int):
        lock_name = f"vector_indexing_lock_{collection_name}"
        with redis_client.lock(lock_name, timeout=20):
            collection_exist_cache_key = f"vector_indexing_{self._collection_name}"
            if redis_client.get(collection_exist_cache_key):
                return
            collection_name = collection_name or uuid.uuid4().hex
            all_collection_name = []
            collections_response = self._client.get_collections()
            collection_list = collections_response.collections
            for collection in collection_list:
                all_collection_name.append(collection.name)
            if collection_name not in all_collection_name:
                from qdrant_client.http import models as rest

                vectors_config = rest.VectorParams(
                    size=vector_size,
                    distance=rest.Distance[self._distance_func],
                )
                hnsw_config = HnswConfigDiff(
                    m=0,
                    payload_m=16,
                    ef_construct=100,
                    full_scan_threshold=10000,
                    max_indexing_threads=0,
                    on_disk=False,
                )

                self._client.create_collection(
                    collection_name=collection_name,
                    vectors_config=vectors_config,
                    hnsw_config=hnsw_config,
                    timeout=int(self._client_config.timeout),
                    replication_factor=self._client_config.replication_factor,
                    write_consistency_factor=self._client_config.write_consistency_factor,
                )

                # create group_id payload index
                self._client.create_payload_index(
                    collection_name, Field.GROUP_KEY, field_schema=PayloadSchemaType.KEYWORD
                )
                # create doc_id payload index
                self._client.create_payload_index(collection_name, Field.DOC_ID, field_schema=PayloadSchemaType.KEYWORD)
                # create document_id payload index
                self._client.create_payload_index(
                    collection_name, Field.DOCUMENT_ID, field_schema=PayloadSchemaType.KEYWORD
                )
                # create full text index
                text_index_params = TextIndexParams(
                    type=TextIndexType.TEXT,
                    tokenizer=TokenizerType.MULTILINGUAL,
                    min_token_len=2,
                    max_token_len=20,
                    lowercase=True,
                    # BM25 ranking for full-text search on Qdrant 1.20+; older servers ignore it.
                    scoring=TextScoringParams(type=TextScoringType.BM25),
                )
                self._client.create_payload_index(collection_name, Field.CONTENT_KEY, field_schema=text_index_params)
            redis_client.set(collection_exist_cache_key, 1, ex=3600)

    @override
    def add_texts(self, documents: list[Document], embeddings: list[list[float]], **kwargs):
        uuids = self._get_uuids(documents)
        texts = [d.page_content for d in documents]
        metadatas = [d.metadata for d in documents]
        added_ids = []
        # Filter out None values from metadatas list to match expected type
        filtered_metadatas = [m for m in metadatas if m is not None]
        for batch_ids, points in self._generate_rest_batches(
            texts, embeddings, filtered_metadatas, uuids, 64, self._group_id
        ):
            self._client.upsert(collection_name=self._collection_name, points=cast("common_types.Points", points))
            self._delete_legacy_points(batch_ids)
            added_ids.extend(batch_ids)

        return added_ids

    def _generate_rest_batches(
        self,
        texts: Iterable[str],
        embeddings: list[list[float]],
        metadatas: list[dict] | None = None,
        ids: Sequence[str] | None = None,
        batch_size: int = 64,
        group_id: str | None = None,
    ) -> Generator[tuple[list[str], list[rest.PointStruct]]]:
        from qdrant_client.http import models as rest

        texts_iterator = iter(texts)
        embeddings_iterator = iter(embeddings)
        metadatas_iterator = iter(metadatas or [])
        ids_iterator = iter(ids or [uuid.uuid4().hex for _ in iter(texts)])
        while batch_texts := list(islice(texts_iterator, batch_size)):
            # Take the corresponding metadata and id for each text in a batch
            batch_metadatas = list(islice(metadatas_iterator, batch_size)) or None
            batch_ids = list(islice(ids_iterator, batch_size))

            # Generate the embeddings for all the texts in a batch
            batch_embeddings = list(islice(embeddings_iterator, batch_size))

            points = [
                rest.PointStruct(
                    id=self._physical_point_id(point_id),
                    vector=vector,
                    payload=payload,
                )
                for point_id, vector, payload in zip(
                    batch_ids,
                    batch_embeddings,
                    self._build_payloads(
                        batch_texts,
                        batch_metadatas,
                        Field.CONTENT_KEY,
                        Field.METADATA_KEY,
                        group_id or "",  # Ensure group_id is never None
                        Field.GROUP_KEY,
                    ),
                    strict=False,
                )
            ]

            yield batch_ids, points

    def _physical_point_id(self, logical_point_id: str) -> str:
        """Return a stable collection-wide ID scoped to this dataset group."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dify:qdrant:{self._group_id}:{logical_point_id}"))

    @staticmethod
    def _legacy_point_id(logical_point_id: str) -> str | None:
        """Return the pre-namespace Qdrant ID when one could have existed."""
        try:
            return str(uuid.UUID(str(logical_point_id)))
        except ValueError:
            # Qdrant accepted only integer or UUID point IDs before namespacing.
            # Logical IDs are strings here, so a non-UUID cannot name a legacy point.
            return None

    def _delete_legacy_points(self, logical_point_ids: Sequence[str]) -> None:
        """Remove this group's pre-namespace points after their replacements exist."""
        from qdrant_client.http import models

        legacy_point_ids = [
            legacy_id for point_id in logical_point_ids if (legacy_id := self._legacy_point_id(point_id))
        ]
        if not legacy_point_ids:
            return
        filter = models.Filter(
            must=[
                models.FieldCondition(
                    key=Field.GROUP_KEY,
                    match=models.MatchValue(value=self._group_id),
                ),
                models.HasIdCondition(has_id=legacy_point_ids),
            ],
        )
        self._client.delete(
            collection_name=self._collection_name,
            points_selector=FilterSelector(filter=filter),
        )

    @classmethod
    def _build_payloads(
        cls,
        texts: Iterable[str],
        metadatas: list[dict] | None,
        content_payload_key: str,
        metadata_payload_key: str,
        group_id: str,
        group_payload_key: str,
    ) -> list[dict]:
        payloads = []
        for i, text in enumerate(texts):
            if text is None:
                raise ValueError(
                    "At least one of the texts is None. Please remove it before "
                    "calling .from_texts or .add_texts on Qdrant instance."
                )
            metadata = metadatas[i] if metadatas is not None else None
            payloads.append({content_payload_key: text, metadata_payload_key: metadata, group_payload_key: group_id})

        return payloads

    @override
    def delete_by_metadata_field(self, key: str, value: str):
        from qdrant_client.http import models
        from qdrant_client.http.exceptions import UnexpectedResponse

        try:
            filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key=Field.GROUP_KEY,
                        match=models.MatchValue(value=self._group_id),
                    ),
                    models.FieldCondition(
                        key=f"metadata.{key}",
                        match=models.MatchValue(value=value),
                    ),
                ],
            )

            self._reload_if_needed()

            self._client.delete(
                collection_name=self._collection_name,
                points_selector=FilterSelector(filter=filter),
            )
        except UnexpectedResponse as e:
            # Collection does not exist, so return
            if e.status_code == 404:
                return
            # Some other error occurred, so re-raise the exception
            else:
                raise e

    @override
    def delete(self):
        from qdrant_client.http import models
        from qdrant_client.http.exceptions import UnexpectedResponse

        try:
            filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="group_id",
                        match=models.MatchValue(value=self._group_id),
                    ),
                ],
            )
            self._client.delete(
                collection_name=self._collection_name,
                points_selector=FilterSelector(filter=filter),
            )
        except UnexpectedResponse as e:
            # Collection does not exist, so return
            if e.status_code == 404:
                return
            # Some other error occurred, so re-raise the exception
            else:
                raise e

    @override
    def delete_by_ids(self, ids: list[str]):
        """Delete document IDs within this dataset's group, preserving all other points.

        Accepts an empty ID list. A successful call removes only matching IDs owned
        by this group. Remote collection-not-found responses are ignored; other
        client errors propagate.
        """
        from qdrant_client.http import models
        from qdrant_client.http.exceptions import UnexpectedResponse

        try:
            filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key=Field.GROUP_KEY,
                        match=models.MatchValue(value=self._group_id),
                    ),
                    models.FieldCondition(
                        key="metadata.doc_id",
                        match=models.MatchAny(any=ids),
                    ),
                    models.FieldCondition(
                        key="group_id",
                        match=models.MatchValue(value=self._group_id),
                    ),
                ],
            )
            self._client.delete(
                collection_name=self._collection_name,
                points_selector=FilterSelector(filter=filter),
            )
        except UnexpectedResponse as e:
            # Collection does not exist, so return
            if e.status_code == 404:
                return
            # Some other error occurred, so re-raise the exception
            else:
                raise e

    @override
    def text_exists(self, id: str) -> bool:
        all_collection_name = []
        collections_response = self._client.get_collections()
        collection_list = collections_response.collections
        for collection in collection_list:
            all_collection_name.append(collection.name)
        if self._collection_name not in all_collection_name:
            return False
        point_ids = [self._physical_point_id(id)]
        if legacy_point_id := self._legacy_point_id(id):
            point_ids.append(legacy_point_id)
        response = self._client.retrieve(
            collection_name=self._collection_name,
            ids=point_ids,
            with_payload=True,
        )

        return any(record.payload and record.payload.get(Field.GROUP_KEY) == self._group_id for record in response)

    @override
    def search_by_vector(self, query_vector: list[float], **kwargs: Any) -> list[Document]:
        from qdrant_client.http import models

        score_threshold = float(kwargs.get("score_threshold") or 0.0)
        if score_threshold >= 1:
            # return empty list because some versions of qdrant may response with 400 bad request，
            # and at the same time, the score_threshold with value 1 may be valid for other vector stores
            return []

        conditions: list[models.Condition] = [
            models.FieldCondition(
                key="group_id",
                match=models.MatchValue(value=self._group_id),
            ),
        ]
        document_ids_filter = kwargs.get("document_ids_filter")
        if document_ids_filter:
            conditions.append(
                models.FieldCondition(
                    key="metadata.document_id",
                    match=models.MatchAny(any=document_ids_filter),
                )
            )
        filter = models.Filter(must=conditions)
        results = self._client.query_points(
            collection_name=self._collection_name,
            query=query_vector,
            query_filter=filter,
            limit=kwargs.get("top_k", 4),
            with_payload=True,
            with_vectors=True,
            score_threshold=score_threshold,
        ).points
        docs = []
        for result in results:
            if result.payload is None:
                continue
            metadata = result.payload.get(Field.METADATA_KEY) or {}
            # duplicate check score threshold
            if result.score >= score_threshold:
                metadata["score"] = result.score
                doc = Document(
                    page_content=result.payload.get(Field.CONTENT_KEY, ""),
                    metadata=metadata,
                )
                docs.append(doc)
        # Sort the documents by score in descending order
        docs = sorted(docs, key=lambda x: x.metadata["score"] if x.metadata is not None else 0, reverse=True)
        return docs

    @override
    def search_by_full_text(self, query: str, **kwargs: Any) -> list[Document]:
        """Return docs most similar by full-text search.

        Ranks documents matching ANY keyword with BM25 when the server and the
        collection's text index support it (Qdrant 1.20+). Otherwise searches each
        keyword separately and merges results (OR logic). Results are capped at top_k.

        Args:
            query: Search query text. Multi-word queries are split into keywords,
                   with each keyword searched separately. Limited to 10 keywords.
            **kwargs: Additional search parameters (top_k, document_ids_filter)

        Returns:
            List of up to top_k unique documents matching any query keyword.
        """
        from qdrant_client.http import models

        # Build base must conditions (AND logic) for metadata filters
        base_must_conditions: list = [
            models.FieldCondition(
                key="group_id",
                match=models.MatchValue(value=self._group_id),
            ),
        ]

        document_ids_filter = kwargs.get("document_ids_filter")
        if document_ids_filter:
            base_must_conditions.append(
                models.FieldCondition(
                    key="metadata.document_id",
                    match=models.MatchAny(any=document_ids_filter),
                )
            )

        # Split query into keywords, deduplicate and limit to prevent DoS
        keywords = list(dict.fromkeys(kw.strip() for kw in query.strip().split() if kw.strip()))[:10]

        if not keywords:
            return []

        top_k = kwargs.get("top_k", 2)
        if top_k <= 0:
            return []

        ranked = self._search_by_full_text_ranked(keywords, base_must_conditions, top_k)
        if ranked is not None:
            return ranked

        seen_ids: set[int | str | uuid.UUID] = set()
        documents: list[Document] = []
        keyword_results: list[list[rest.Record]] = []

        # Search each keyword separately and merge results.
        # This ensures each keyword gets its own search, preventing one keyword's
        # results from completely overshadowing another's due to scroll ordering.
        for keyword in keywords:
            scroll_filter = models.Filter(
                must=[
                    *base_must_conditions,
                    models.FieldCondition(
                        key="page_content",
                        match=models.MatchText(text=keyword),
                    ),
                ]
            )

            response = self._client.scroll(
                collection_name=self._collection_name,
                scroll_filter=scroll_filter,
                limit=top_k,
                with_payload=True,
                with_vectors=True,
            )
            results = response[0]
            keyword_results.append(results)

        # Select round-robin so a common first keyword cannot fill top_k before
        # later keywords contribute their matches.
        result_indexes = [0] * len(keyword_results)
        while True:
            found_result = False
            for index, results in enumerate(keyword_results):
                while result_indexes[index] < len(results):
                    result = results[result_indexes[index]]
                    result_indexes[index] += 1
                    if result.id not in seen_ids:
                        seen_ids.add(result.id)
                        document = self._document_from_scored_point(result, Field.CONTENT_KEY, Field.METADATA_KEY)
                        documents.append(document)
                        found_result = True
                        break
                if len(documents) >= top_k:
                    break
            if len(documents) >= top_k:
                break
            if not found_result:
                break

        return documents

    def _search_by_full_text_ranked(self, keywords: list[str], must: list, top_k: int) -> list[Document] | None:
        """Rank full-text matches with BM25 on the content text index (Qdrant 1.20+).

        Returns None when the server or the text index cannot score, so the caller
        falls back to per-keyword matching.
        """
        import grpc
        from qdrant_client.http import models
        from qdrant_client.http.exceptions import UnexpectedResponse

        if (self._client_config.endpoint or "").startswith("path:"):
            # Local mode only scores text indexes that use the default tokenizer.
            return None
        try:
            points = self._client.query_points(
                collection_name=self._collection_name,
                query=models.TextQuery(text=" ".join(keywords)),
                using=Field.CONTENT_KEY,
                query_filter=models.Filter(must=must),
                limit=top_k,
                with_payload=True,
                with_vectors=True,
            ).points
        except UnexpectedResponse as e:
            # 400: server older than 1.20, or a text index created without scoring.
            if e.status_code != 400:
                raise
            return None
        except grpc.RpcError as e:
            code = getattr(e, "code", None)
            if not callable(code) or code() != grpc.StatusCode.INVALID_ARGUMENT:
                raise
            return None
        return [
            self._document_from_scored_point(point, Field.CONTENT_KEY, Field.METADATA_KEY)
            for point in points
            if point.payload is not None
        ]

    def _reload_if_needed(self):
        if isinstance(self._client, QdrantLocal):
            self._client._load()

    @classmethod
    def _document_from_scored_point(
        cls,
        scored_point: Any,
        content_payload_key: str,
        metadata_payload_key: str,
    ) -> Document:
        return Document(
            page_content=scored_point.payload.get(content_payload_key),
            vector=scored_point.vector,
            metadata=scored_point.payload.get(metadata_payload_key) or {},
        )


class QdrantVectorFactory(AbstractVectorFactory):
    @override
    def init_vector(
        self, dataset: Dataset, attributes: list, embeddings: Embeddings, *, session: Session | None
    ) -> QdrantVector:
        if dataset.collection_binding_id:
            stmt = select(DatasetCollectionBinding).where(DatasetCollectionBinding.id == dataset.collection_binding_id)
            # Annotation bindings may only be flushed in the caller's transaction.
            # Keep the legacy lookup for workflows initialized with session=None.
            binding_session = session if session is not None else db.session
            dataset_collection_binding = binding_session.scalars(stmt).one_or_none()
            if dataset_collection_binding:
                collection_name = dataset_collection_binding.collection_name
            else:
                raise ValueError("Dataset Collection Bindings does not exist!")
        else:
            if dataset.index_struct_dict:
                class_prefix: str = dataset.index_struct_dict["vector_store"]["class_prefix"]
                collection_name = class_prefix
            else:
                dataset_id = dataset.id
                collection_name = Dataset.gen_collection_name_by_id(dataset_id)

        if not dataset.index_struct_dict:
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VectorType.QDRANT, collection_name))

        return QdrantVector(
            collection_name=collection_name,
            group_id=dataset.id,
            config=QdrantConfig(
                endpoint=dify_config.QDRANT_URL or "",
                api_key=dify_config.QDRANT_API_KEY,
                root_path=str(current_app.config.root_path),
                timeout=dify_config.QDRANT_CLIENT_TIMEOUT,
                grpc_port=dify_config.QDRANT_GRPC_PORT,
                prefer_grpc=dify_config.QDRANT_GRPC_ENABLED,
                replication_factor=dify_config.QDRANT_REPLICATION_FACTOR,
            ),
        )
