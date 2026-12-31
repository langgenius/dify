"""
Weaviate vector database implementation for Dify's RAG system.

This module provides integration with Weaviate vector database for storing and retrieving
document embeddings used in retrieval-augmented generation workflows.
"""

import atexit
import contextlib
import datetime
import importlib.metadata
import json
import logging
import threading
import uuid as _uuid
from typing import Any, Protocol, TypedDict, override
from urllib.parse import urlparse

import weaviate
import weaviate.classes.config as wc
from pydantic import BaseModel, model_validator
from sqlalchemy.orm import Session
from weaviate.auth import AuthApiKey
from weaviate.classes.data import DataObject
from weaviate.classes.init import Auth
from weaviate.classes.query import Filter, FilterReturn, MetadataQuery
from weaviate.collections.classes.batch import DeleteManyReturn
from weaviate.exceptions import UnexpectedStatusCodeError, WeaviateQueryError

from configs import dify_config
from core.rag.datasource.vdb.field import Field
from core.rag.datasource.vdb.vector_base import BaseVector, VectorIndexStructDict
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from core.rag.models.document import Document
from extensions.ext_redis import redis_client
from models.dataset import Dataset

logger = logging.getLogger(__name__)

_weaviate_client: weaviate.WeaviateClient | None = None
_weaviate_client_lock = threading.Lock()

# Identifies Dify to Weaviate's server-side telemetry via the X-Weaviate-Client-Integration
# header, matching the identifier emitted by other official Weaviate integrations.
_INTEGRATION_NAME = "dify"


def _integration_version() -> str:
    """Best-effort Dify version reported in the integration telemetry header."""
    version = (dify_config.project.version or "").strip()
    if version:
        return version
    try:
        return importlib.metadata.version("dify-api")
    except Exception:
        return "unknown"


def _register_integration(client: weaviate.WeaviateClient) -> None:
    """
    Registers the ``X-Weaviate-Client-Integration`` telemetry header on the client.

    The header value is ``dify/<version>`` and is sent on both HTTP and gRPC requests, letting
    Weaviate's server attribute traffic to Dify in its telemetry (alongside the built-in
    ``X-Weaviate-Client`` header). Registration is best-effort: any failure — including older
    weaviate-client releases that lack the ``integrations`` API — is swallowed so telemetry never
    breaks client initialization.
    """
    try:
        from pydantic import Field
        from weaviate.connect.integrations import _IntegrationConfig

        value = f"{_INTEGRATION_NAME}/{_integration_version()}"

        class _DifyIntegration(_IntegrationConfig):
            integration: str = Field(
                default=value,
                serialization_alias="X-Weaviate-Client-Integration",
            )

        client.integrations.configure(_DifyIntegration())
    except Exception:
        logger.debug("Could not register Dify Weaviate integration header", exc_info=True)


def _shutdown_weaviate_client() -> None:
    """
    Best-effort shutdown hook to close the module-level Weaviate client.

    This is registered with atexit so that HTTP/gRPC resources are released
    when the Python interpreter exits.
    """
    global _weaviate_client

    # Ensure thread-safety when accessing the shared client instance
    with _weaviate_client_lock:
        client = _weaviate_client
        _weaviate_client = None

    if client is not None:
        try:
            client.close()
        except Exception:
            # Best-effort cleanup; log at debug level and ignore errors.
            logger.debug("Failed to close Weaviate client during shutdown", exc_info=True)


# Register the shutdown hook once per process.
atexit.register(_shutdown_weaviate_client)


class WeaviateConfig(BaseModel):
    """
    Configuration model for Weaviate connection settings.

    Attributes:
        endpoint: Weaviate server endpoint URL
        grpc_endpoint: Optional Weaviate gRPC server endpoint URL
        api_key: Optional API key for authentication
        batch_size: Number of objects to batch per insert operation
    """

    endpoint: str
    grpc_endpoint: str | None = None
    api_key: str | None = None
    batch_size: int = 100

    @model_validator(mode="before")
    @classmethod
    def validate_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        """Validates that required configuration values are present."""
        if not values["endpoint"]:
            raise ValueError("config WEAVIATE_ENDPOINT is required")
        return values


class _ConnectionOptions(TypedDict):
    """HTTP and gRPC endpoints and authentication passed to the SDK on a cache miss."""

    http_host: str
    http_port: int
    http_secure: bool
    grpc_host: str
    grpc_port: int
    grpc_secure: bool
    auth_credentials: AuthApiKey | None
    skip_init_checks: bool


class _ClientFactory(Protocol):
    """Open an SDK connection on a cache miss."""

    def __call__(self, options: _ConnectionOptions, /) -> weaviate.WeaviateClient: ...


class _CollectionCache(Protocol):
    """Lock and cache collection setup across indexing workers."""

    def lock(self, name: str, *, timeout: int) -> contextlib.AbstractContextManager: ...

    def get(self, name: str) -> bytes | None: ...

    def set(self, name: str, value: int, *, ex: int) -> bool | None: ...


class _PropertyWriter(Protocol):
    """Extend a Weaviate collection schema one property at a time."""

    def add_property(self, prop: wc.Property, /) -> None: ...


class _DeleteData(Protocol):
    """The collection operations needed to clean up fresh and legacy objects."""

    def delete_by_id(self, uuid: str, /) -> bool:
        """Delete one UUID, reporting failures through SDK exceptions."""
        ...

    def delete_many(self, *, where: FilterReturn) -> DeleteManyReturn[None]:
        """Delete objects matching the filter, reporting failures through SDK exceptions."""
        ...


def _delete_objects(data: _DeleteData, ids: list[str]) -> None:
    """Delete segment IDs by UUID and then by metadata for legacy UUID5 rows.

    An empty request does nothing. Missing objects or properties (404) do not
    stop cleanup. Other failures propagate without rolling back earlier deletes.
    """
    if not ids:
        return

    for uid in ids:
        try:
            data.delete_by_id(uid)
        except UnexpectedStatusCodeError as e:
            if e.status_code != 404:
                raise

    try:
        data.delete_many(where=Filter.by_property("doc_id").contains_any(ids))
    except UnexpectedStatusCodeError as e:
        if e.status_code != 404:
            raise


class WeaviateVector(BaseVector):
    """
    Weaviate vector database implementation for document storage and retrieval.

    Handles creation, insertion, deletion, and querying of document embeddings
    in a Weaviate collection.
    """

    _DOCUMENT_ID_PROPERTY = "document_id"

    def __init__(self, collection_name: str, config: WeaviateConfig, attributes: list):
        """
        Initializes the Weaviate vector store.

        Args:
            collection_name: Name of the Weaviate collection
            config: Weaviate configuration settings
            attributes: List of metadata attributes to store
        """
        super().__init__(collection_name)
        self._client = self._init_client(config, lambda options: weaviate.connect_to_custom(**options))
        self._attributes = attributes

    @classmethod
    def _init_client(cls, config: WeaviateConfig, connect: _ClientFactory) -> weaviate.WeaviateClient:
        """Reuse a ready client or open one from config under the shared lock.

        Only a cache miss resolves endpoints. Connection and readiness failures
        propagate without replacing the cached client.
        """
        global _weaviate_client
        if _weaviate_client and _weaviate_client.is_ready():
            return _weaviate_client

        with _weaviate_client_lock:
            if _weaviate_client and _weaviate_client.is_ready():
                return _weaviate_client

            client = connect(cls._connection_options(config))
            # Tag outgoing requests so Weaviate can attribute traffic to Dify in its telemetry.
            _register_integration(client)

            if not client.is_ready():
                raise ConnectionError("Vector database is not ready")

            _weaviate_client = client
            return client

    @staticmethod
    def _connection_options(config: WeaviateConfig) -> _ConnectionOptions:
        """Resolve SDK options without I/O. Invalid endpoint ports raise ValueError."""
        p = urlparse(config.endpoint)
        host = p.hostname or config.endpoint.replace("https://", "").replace("http://", "")
        http_secure = p.scheme == "https"
        http_port = p.port or (443 if http_secure else 80)

        # Parse gRPC configuration
        if config.grpc_endpoint:
            # Urls without scheme won't be parsed correctly in some python versions,
            # see https://bugs.python.org/issue27657
            grpc_endpoint_with_scheme = (
                config.grpc_endpoint if "://" in config.grpc_endpoint else f"grpc://{config.grpc_endpoint}"
            )
            grpc_p = urlparse(grpc_endpoint_with_scheme)
            grpc_host = grpc_p.hostname or "localhost"
            grpc_port = grpc_p.port or (443 if grpc_p.scheme == "grpcs" else 50051)
            grpc_secure = grpc_p.scheme == "grpcs"
        else:
            # Infer from HTTP endpoint as fallback
            grpc_host = host
            grpc_secure = http_secure
            grpc_port = 443 if grpc_secure else 50051

        return _ConnectionOptions(
            http_host=host,
            http_port=http_port,
            http_secure=http_secure,
            grpc_host=grpc_host,
            grpc_port=grpc_port,
            grpc_secure=grpc_secure,
            auth_credentials=Auth.api_key(config.api_key) if config.api_key else None,
            skip_init_checks=True,  # Skip PyPI version check to avoid unnecessary HTTP requests
        )

    @override
    def get_type(self) -> str:
        """Returns the vector database type identifier."""
        return VectorType.WEAVIATE

    def get_collection_name(self, dataset: Dataset) -> str:
        """
        Retrieves or generates the collection name for a dataset.

        Uses existing index structure if available, otherwise generates from dataset ID.
        """
        if dataset.index_struct_dict:
            class_prefix: str = dataset.index_struct_dict["vector_store"]["class_prefix"]
            if not class_prefix.endswith("_Node"):
                class_prefix += "_Node"
            return class_prefix

        dataset_id = dataset.id
        return Dataset.gen_collection_name_by_id(dataset_id)

    def to_index_struct(self) -> VectorIndexStructDict:
        """Returns the index structure dictionary for persistence."""
        result: VectorIndexStructDict = {
            "type": self.get_type(),
            "vector_store": {"class_prefix": self._collection_name},
        }
        return result

    @override
    def create(self, texts: list[Document], embeddings: list[list[float]], **kwargs):
        """
        Creates a new collection and adds initial documents with embeddings.
        """
        self._create_collection()
        self.add_texts(texts, embeddings)

    def _create_collection(self, cache: _CollectionCache | None = None) -> None:
        """
        Creates the Weaviate collection with required schema if it doesn't exist.

        Uses Redis locking to prevent concurrent creation attempts.
        """
        if cache is None:
            cache = redis_client
        lock_name = f"vector_indexing_lock_{self._collection_name}"
        with cache.lock(lock_name, timeout=20):
            cache_key = f"vector_indexing_{self._collection_name}"
            if cache.get(cache_key):
                return

            try:
                if not self._client.collections.exists(self._collection_name):
                    tokenization = (
                        wc.Tokenization(dify_config.WEAVIATE_TOKENIZATION)
                        if dify_config.WEAVIATE_TOKENIZATION
                        else wc.Tokenization.WORD
                    )
                    self._client.collections.create(
                        name=self._collection_name,
                        properties=[
                            wc.Property(
                                name=Field.TEXT_KEY.value,
                                data_type=wc.DataType.TEXT,
                                tokenization=tokenization,
                            ),
                            wc.Property(name="document_id", data_type=wc.DataType.TEXT),
                            wc.Property(name="doc_id", data_type=wc.DataType.TEXT),
                            wc.Property(name="doc_type", data_type=wc.DataType.TEXT),
                            wc.Property(name="chunk_index", data_type=wc.DataType.INT),
                            wc.Property(name="is_summary", data_type=wc.DataType.BOOL),
                            wc.Property(name="original_chunk_id", data_type=wc.DataType.TEXT),
                        ],
                        vector_config=wc.Configure.Vectors.self_provided(),
                    )

                self._ensure_properties()
                cache.set(cache_key, 1, ex=3600)
            except Exception:
                logger.exception("Error creating collection %s", self._collection_name)
                raise

    def _ensure_properties(self) -> None:
        """
        Ensures all required properties exist in the collection schema.

        Adds missing properties if the collection exists but lacks them.
        """
        if not self._client.collections.exists(self._collection_name):
            return

        col = self._client.collections.use(self._collection_name)
        cfg = col.config.get()
        existing = {p.name for p in (cfg.properties or [])}
        self._add_missing_properties(col.config, existing)

    @staticmethod
    def _add_missing_properties(config: _PropertyWriter, existing: set[str]) -> None:
        """Add missing fields and continue if the server rejects an individual property."""
        to_add = []
        if "document_id" not in existing:
            to_add.append(wc.Property(name="document_id", data_type=wc.DataType.TEXT))
        if "doc_id" not in existing:
            to_add.append(wc.Property(name="doc_id", data_type=wc.DataType.TEXT))
        if "doc_type" not in existing:
            to_add.append(wc.Property(name="doc_type", data_type=wc.DataType.TEXT))
        if "chunk_index" not in existing:
            to_add.append(wc.Property(name="chunk_index", data_type=wc.DataType.INT))
        if "is_summary" not in existing:
            to_add.append(wc.Property(name="is_summary", data_type=wc.DataType.BOOL))
        if "original_chunk_id" not in existing:
            to_add.append(wc.Property(name="original_chunk_id", data_type=wc.DataType.TEXT))

        for prop in to_add:
            try:
                config.add_property(prop)
            except Exception as e:
                logger.warning("Could not add property %s: %s", prop.name, e)

    @staticmethod
    @override
    def _get_uuids(texts: list[Document]) -> list[str]:
        """
        Generate canonical Weaviate object ids for each document.

        Issue #41714: insert and the cleanup path
        (``batch_clean_document_task`` → ``index_processor.clean`` →
        ``vector.delete_by_ids``) must agree on the object id, otherwise
        ``delete_by_id`` silently no-ops and the cleanup task reports
        success while the objects stay behind as orphans.

        Use the same source the rest of the VDB stack uses
        (``VectorBase._get_uuids``): the ``doc_id`` stored in each
        document's metadata. ``doc_id`` is the segment's
        ``index_node_id`` that ``delete_by_ids`` already passes in.

        Preserve the parent caller's positional alignment: a missing
        ``doc_id`` is replaced with a freshly generated ``uuid4`` rather
        than dropping the slot, so the parallel ``objs`` list in
        ``add_texts`` keeps matching the input documents one-for-one.
        """
        uuids: list[str] = []
        for doc in texts:
            doc_id = (doc.metadata or {}).get("doc_id")
            if isinstance(doc_id, str) and doc_id:
                uuids.append(doc_id)
            else:
                # Fallback only when the caller didn't supply a doc_id.
                # Random uuid4 keeps the object uniquely addressable; the
                # cleanup path can't find it without doc_id, but that's
                # only acceptable for tests / fixtures that don't exercise
                # cleanup.
                uuids.append(str(_uuid.uuid4()))

        return uuids

    @override
    def add_texts(self, documents: list[Document], embeddings: list[list[float]], **kwargs):
        """
        Adds documents with their embeddings to the collection.

        Batches insertions for efficiency and returns the list of inserted object IDs.
        """
        uuids = self._get_uuids(documents)
        texts = [d.page_content for d in documents]
        metadatas = [d.metadata for d in documents]

        col = self._client.collections.use(self._collection_name)
        objs: list[DataObject[dict[str, Any], None]] = []
        ids_out: list[str] = []

        for i, text in enumerate(texts):
            props: dict[str, Any] = {Field.TEXT_KEY.value: text}
            meta = metadatas[i] or {}
            for k, v in meta.items():
                props[k] = self._json_serializable(v)

            candidate = uuids[i] if uuids else None
            uid = candidate if (candidate and self._is_uuid(candidate)) else str(_uuid.uuid4())
            ids_out.append(uid)

            vec_payload = None
            if embeddings and i < len(embeddings) and embeddings[i]:
                vec_payload = {"default": embeddings[i]}

            objs.append(
                DataObject(
                    uuid=uid,
                    properties=props,  # type: ignore[arg-type]  # mypy incorrectly infers DataObject signature
                    vector=vec_payload,
                )
            )

        with col.batch.dynamic() as batch:
            for obj in objs:
                batch.add_object(properties=obj.properties, uuid=obj.uuid, vector=obj.vector)

        return ids_out

    def _is_uuid(self, val: str) -> bool:
        """Validates whether a string is a valid UUID format."""
        try:
            _uuid.UUID(str(val))
            return True
        except Exception:
            return False

    @override
    def delete_by_metadata_field(self, key: str, value: str) -> None:
        """Deletes all objects matching a specific metadata field value."""
        if not self._client.collections.exists(self._collection_name):
            return

        col = self._client.collections.use(self._collection_name)
        col.data.delete_many(where=Filter.by_property(key).equal(value))

    @override
    def delete(self):
        """Deletes the entire collection from Weaviate."""
        if self._client.collections.exists(self._collection_name):
            self._client.collections.delete(self._collection_name)

    @override
    def text_exists(self, id: str) -> bool:
        """Checks if a document with the given doc_id exists in the collection."""
        if not self._client.collections.exists(self._collection_name):
            return False

        col = self._client.collections.use(self._collection_name)
        res = col.query.fetch_objects(
            filters=Filter.by_property("doc_id").equal(id),
            limit=1,
            return_properties=["doc_id"],
        )

        return len(res.objects) > 0

    @override
    def delete_by_ids(self, ids: list[str]) -> None:
        """
        Deletes objects by their UUID identifiers.

        Silently ignores 404 errors for non-existent IDs.

        Issue #41714: cleanup task (and any other caller) passes
        ``index_node_id`` (a UUID) here. New objects inserted after this
        fix use the segment's ``index_node_id`` as their Weaviate UUID, so
        the call lands cleanly. **Pre-existing** objects written by the
        old UUID5 path still don't match — fall through to a
        backward-compatible ``doc_id``-metadata filter so they are
        cleaned up too, and a legacy object whose Weaviate UUID differs
        from its ``doc_id`` is still reaped.
        """
        if not self._client.collections.exists(self._collection_name):
            return

        col = self._client.collections.use(self._collection_name)
        _delete_objects(col.data, ids)

    @override
    def search_by_vector(self, query_vector: list[float], **kwargs: Any) -> list[Document]:
        """
        Performs vector similarity search using the provided query vector.

        Filters by document IDs if provided and applies score threshold.
        Returns documents sorted by relevance score.
        """
        if not self._client.collections.exists(self._collection_name):
            return []

        col = self._client.collections.use(self._collection_name)
        props = list({*self._attributes, self._DOCUMENT_ID_PROPERTY, Field.TEXT_KEY.value})

        where = None
        doc_ids = kwargs.get("document_ids_filter") or []
        if doc_ids:
            where = Filter.by_property(self._DOCUMENT_ID_PROPERTY).contains_any(doc_ids)

        top_k = int(kwargs.get("top_k", 4))
        score_threshold = float(kwargs.get("score_threshold") or 0.0)

        try:
            res = col.query.near_vector(
                near_vector=query_vector,
                limit=top_k,
                return_properties=props,
                return_metadata=MetadataQuery(distance=True),
                include_vector=False,
                filters=where,
                target_vector="default",
            )
        except WeaviateQueryError:
            self._ensure_properties()
            res = col.query.near_vector(
                near_vector=query_vector,
                limit=top_k,
                return_properties=props,
                return_metadata=MetadataQuery(distance=True),
                include_vector=False,
                filters=where,
                target_vector="default",
            )

        docs: list[Document] = []
        for obj in res.objects:
            properties = dict(obj.properties or {})
            text = properties.pop(Field.TEXT_KEY.value, "")
            distance = obj.metadata.distance if obj.metadata and obj.metadata.distance is not None else 1.0
            score = 1.0 - distance

            if score > score_threshold:
                properties["score"] = score
                docs.append(Document(page_content=text, metadata=properties))

        docs.sort(key=lambda d: d.metadata.get("score", 0.0), reverse=True)
        return docs

    @override
    def search_by_full_text(self, query: str, **kwargs: Any) -> list[Document]:
        """
        Performs BM25 full-text search on document content.

        Filters by document IDs if provided and returns matching documents with vectors
        and BM25 scores.
        """
        if not self._client.collections.exists(self._collection_name):
            return []

        col = self._client.collections.use(self._collection_name)
        props = list({*self._attributes, Field.TEXT_KEY.value})

        where = None
        doc_ids = kwargs.get("document_ids_filter") or []
        if doc_ids:
            where = Filter.by_property(self._DOCUMENT_ID_PROPERTY).contains_any(doc_ids)

        top_k = int(kwargs.get("top_k", 4))

        try:
            res = col.query.bm25(
                query=query,
                query_properties=[Field.TEXT_KEY.value],
                limit=top_k,
                return_properties=props,
                return_metadata=MetadataQuery(score=True),
                include_vector=True,
                filters=where,
            )
        except WeaviateQueryError:
            self._ensure_properties()
            res = col.query.bm25(
                query=query,
                query_properties=[Field.TEXT_KEY.value],
                limit=top_k,
                return_properties=props,
                return_metadata=MetadataQuery(score=True),
                include_vector=True,
                filters=where,
            )

        docs: list[Document] = []
        for obj in res.objects:
            properties = dict(obj.properties or {})
            text = properties.pop(Field.TEXT_KEY.value, "")

            # BM25 relevance is returned as query metadata, not as an object property.
            # Without it Document.metadata has no "score" and the retrieval pipeline
            # treats the hit as 0.0, dropping every full-text match.
            # Weaviate's Object.metadata is an optional MetadataReturn whose
            # ``score`` field is always present (float | None), so a direct
            # attribute read is enough and keeps the repo's attribute-access
            # guard happy.
            metadata = obj.metadata
            score = metadata.score if metadata is not None else None
            if isinstance(score, (int, float, str)):
                with contextlib.suppress(ValueError):
                    properties["score"] = float(score)

            vec = obj.vector
            if isinstance(vec, dict):
                vec = vec.get("default") or next(iter(vec.values()), None)

            docs.append(Document(page_content=text, vector=vec, metadata=properties))
        return docs

    def _json_serializable(self, value: Any) -> Any:
        """Converts values to JSON-serializable format, handling datetime objects."""
        if isinstance(value, datetime.datetime):
            return value.isoformat()
        return value


class WeaviateVectorFactory(AbstractVectorFactory):
    """Factory class for creating WeaviateVector instances."""

    @override
    def init_vector(
        self, dataset: Dataset, attributes: list, embeddings: Embeddings, *, session: Session | None
    ) -> WeaviateVector:
        """
        Initializes a WeaviateVector instance for the given dataset.

        Uses existing collection name from dataset index structure or generates a new one.
        Updates dataset index structure if not already set.
        """
        if dataset.index_struct_dict:
            class_prefix: str = dataset.index_struct_dict["vector_store"]["class_prefix"]
            collection_name = class_prefix
        else:
            dataset_id = dataset.id
            collection_name = Dataset.gen_collection_name_by_id(dataset_id)
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VectorType.WEAVIATE, collection_name))
        return WeaviateVector(
            collection_name=collection_name,
            config=WeaviateConfig(
                endpoint=dify_config.WEAVIATE_ENDPOINT or "",
                grpc_endpoint=dify_config.WEAVIATE_GRPC_ENDPOINT or "",
                api_key=dify_config.WEAVIATE_API_KEY,
                batch_size=dify_config.WEAVIATE_BATCH_SIZE,
            ),
            attributes=attributes,
        )
