import json
import logging
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Literal, Protocol, override, runtime_checkable

from pydantic import BaseModel, model_validator
from pyobvector import VECTOR, ObVecClient, VecIndexType, cosine_distance, inner_product, l2_distance  # type: ignore
from redis.lock import Lock
from sqlalchemy import JSON, Column, Row, String, TextClause
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from configs import dify_config
from core.rag.datasource.vdb.field import parse_metadata_json
from core.rag.datasource.vdb.vector_base import BaseVector
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from core.rag.models.document import Document
from extensions.ext_redis import redis_client
from models.dataset import Dataset

if TYPE_CHECKING:
    from pyobvector.client.index_param import IndexParams
    from sqlalchemy.engine import RootTransaction

logger = logging.getLogger(__name__)

OCEANBASE_SUPPORTED_VECTOR_INDEX_TYPE = VecIndexType.HNSW
_VALID_TABLE_NAME_RE = re.compile(r"^[a-zA-Z0-9_]+$")

type OceanBaseDistanceFunc = type[l2_distance] | type[cosine_distance] | type[inner_product]
type OceanBaseMetadataScalar = str | int | float | bool | None
type OceanBaseInsertValue = str | list[float] | dict[str, OceanBaseMetadataScalar]
type OceanBaseAnnRow = tuple[str, str, float] | Row[tuple[str, str, float]]

_DISTANCE_FUNC_MAP: dict[str, OceanBaseDistanceFunc] = {
    "l2": l2_distance,
    "cosine": cosine_distance,
    "inner_product": inner_product,
}


class OceanBaseVectorConfig(BaseModel):
    host: str
    port: int
    user: str
    password: str
    database: str
    enable_hybrid_search: bool = False
    batch_size: int = 100
    metric_type: Literal["l2", "cosine", "inner_product"] = "l2"
    hnsw_m: int = 16
    hnsw_ef_construction: int = 256
    hnsw_ef_search: int = -1
    pool_size: int = 5
    max_overflow: int = 10
    hnsw_refresh_threshold: int = 1000

    @model_validator(mode="before")
    @classmethod
    def validate_config(cls, values: dict[str, Any]):
        if not values["host"]:
            raise ValueError("config OCEANBASE_VECTOR_HOST is required")
        if not values["port"]:
            raise ValueError("config OCEANBASE_VECTOR_PORT is required")
        if not values["user"]:
            raise ValueError("config OCEANBASE_VECTOR_USER is required")
        if not values["database"]:
            raise ValueError("config OCEANBASE_VECTOR_DATABASE is required")
        return values


class CollectionCache(Protocol):
    """Redis cache operations that guard collection creation."""

    def lock(self, name: str, timeout: float) -> AbstractContextManager[Lock | None]: ...

    def get(self, name: str) -> bytes | str | None: ...

    def set(self, name: str, value: int, ex: int) -> bool | None: ...


class OceanBaseColumn(Protocol):
    """Column metadata exposed by a reflected OceanBase table."""

    @property
    def name(self) -> str: ...


class OceanBaseTable(Protocol):
    """Table metadata exposed by ``OceanBaseMetadata.tables``."""

    @property
    def columns(self) -> Iterable[OceanBaseColumn]: ...


class OceanBaseMetadata(Protocol):
    """Reflected schema catalog held by an OceanBase vector client."""

    @property
    def tables(self) -> Mapping[str, OceanBaseTable]: ...


@runtime_checkable
class OceanBaseMappedRow(Protocol):
    """SQLAlchemy-style row exposing column values via ``_mapping``."""

    @property
    def _mapping(self) -> Mapping[str, str | int]: ...


type OceanBaseRawSqlRow = OceanBaseMappedRow | Sequence[str | int | None]


class OceanBaseRawSqlResult(Protocol):
    """Result set returned by ``OceanBaseClient.perform_raw_text_sql``."""

    def __iter__(self) -> Iterator[OceanBaseRawSqlRow]: ...

    def fetchone(self) -> Sequence[str] | None: ...


class OceanBaseRowCountResult(Protocol):
    """Cursor result carrying ``rowcount`` from ``OceanBaseClient.get``."""

    @property
    def rowcount(self) -> int: ...


class OceanBaseSqlResult(Protocol):
    """Result set returned by ``OceanBaseSqlConnection.execute``."""

    def __iter__(self) -> Iterator[Sequence[str]]: ...

    def fetchall(self) -> Sequence[Sequence[str | float]]: ...


class OceanBaseSqlConnection(Protocol):
    """Database connection returned by ``OceanBaseSqlEngine.connect``."""

    def begin(self) -> AbstractContextManager["RootTransaction | None"]: ...

    def execute(self, statement: TextClause, parameters: Mapping[str, str]) -> OceanBaseSqlResult: ...


class OceanBaseSqlEngine(Protocol):
    """SQLAlchemy-compatible engine exposed on ``OceanBaseClient.engine``."""

    def connect(self) -> AbstractContextManager[OceanBaseSqlConnection]: ...


class OceanBaseClient(Protocol):
    """Client interface that ``OceanBaseVector`` requires from ``ObVecClient``."""

    @property
    def metadata_obj(self) -> OceanBaseMetadata: ...

    @property
    def engine(self) -> OceanBaseSqlEngine: ...

    def check_table_exists(self, table_name: str) -> bool: ...

    def perform_raw_text_sql(self, text_sql: str) -> OceanBaseRawSqlResult: ...

    def prepare_index_params(self) -> "IndexParams": ...

    def create_table_with_index_params(
        self,
        *,
        table_name: str,
        columns: list[Column],
        vidxs: "IndexParams | None" = None,
    ) -> None: ...

    def refresh_metadata(self, tables: list[str] | None = None) -> None: ...

    def insert(self, *, table_name: str, data: list[dict[str, OceanBaseInsertValue]]) -> None: ...

    def refresh_index(self, *, table_name: str, index_name: str) -> None: ...

    def get(self, *, table_name: str, ids: str) -> OceanBaseRowCountResult: ...

    def delete(self, *, table_name: str, ids: list[str]) -> None: ...

    def set_ob_hnsw_ef_search(self, ob_hnsw_ef_search: int) -> None: ...

    def ann_search(
        self,
        *,
        table_name: str,
        vec_column_name: str,
        vec_data: list[float],
        topk: int,
        distance_func: OceanBaseDistanceFunc,
        output_column_names: list[str],
        with_dist: bool,
        where_clause: list[TextClause] | None,
    ) -> Iterable[OceanBaseAnnRow]: ...

    def drop_table_if_exist(self, table_name: str) -> None: ...


class OceanBaseVector(BaseVector):
    def __init__(
        self,
        collection_name: str,
        config: OceanBaseVectorConfig,
        *,
        client: OceanBaseClient | None = None,
        cache: CollectionCache | None = None,
    ):
        """Initialize an OceanBase vector store instance.

        Preconditions: ``collection_name`` matches ``^[a-zA-Z0-9_]+$`` and ``config`` is valid.
        Postconditions: Sets ``_config``, ``_hnsw_ef_search``, ``_client`` (defaulting to a new
        ``ObVecClient``), ``_cache`` (defaulting to ``redis_client``), ``_fields`` (loaded when the
        table exists), and ``_hybrid_search_enabled``. Raises ``ValueError`` if ``collection_name``
        is invalid.
        """
        if not _VALID_TABLE_NAME_RE.match(collection_name):
            raise ValueError(
                f"Invalid collection name '{collection_name}': "
                "only alphanumeric characters and underscores are allowed."
            )
        super().__init__(collection_name)
        self._config = config
        self._hnsw_ef_search = self._config.hnsw_ef_search
        self._client: OceanBaseClient = (
            client
            if client is not None
            else ObVecClient(
                uri=f"{self._config.host}:{self._config.port}",
                user=self._config.user,
                password=self._config.password,
                db_name=self._config.database,
                pool_size=self._config.pool_size,
                max_overflow=self._config.max_overflow,
                pool_recycle=3600,
                pool_pre_ping=True,
            )
        )
        self._cache: CollectionCache = cache if cache is not None else redis_client
        self._fields: list[str] = []  # List of fields in the collection
        if self._client.check_table_exists(collection_name):
            self._load_collection_fields()
        self._hybrid_search_enabled = self._check_hybrid_search_support()  # Check if hybrid search is supported

    @override
    def get_type(self) -> str:
        return VectorType.OCEANBASE

    def _load_collection_fields(self):
        """
        Load collection fields from the database table.
        This method populates the _fields list with column names from the table.
        """
        try:
            if self._collection_name in self._client.metadata_obj.tables:
                table = self._client.metadata_obj.tables[self._collection_name]
                # Store all column names except 'id' (primary key)
                self._fields = [column.name for column in table.columns if column.name != "id"]
                logger.debug("Loaded fields for collection '%s': %s", self._collection_name, self._fields)
            else:
                logger.warning("Collection '%s' not found in metadata", self._collection_name)
        except Exception as e:
            logger.warning("Failed to load collection fields for '%s': %s", self._collection_name, str(e))

    def field_exists(self, field: str) -> bool:
        """
        Check if a field exists in the collection.

        :param field: Field name to check
        :return: True if field exists, False otherwise
        """
        return field in self._fields

    @override
    def create(self, texts: list[Document], embeddings: list[list[float]], **kwargs):
        self._vec_dim = len(embeddings[0])
        self._create_collection()
        self.add_texts(texts, embeddings)

    def _create_collection(self):
        lock_name = "vector_indexing_lock_" + self._collection_name
        with self._cache.lock(lock_name, timeout=20):
            collection_exist_cache_key = "vector_indexing_" + self._collection_name
            if self._cache.get(collection_exist_cache_key):
                return

            if self._client.check_table_exists(self._collection_name):
                return

            self.delete()

            vals = []
            params = self._client.perform_raw_text_sql("SHOW PARAMETERS LIKE '%ob_vector_memory_limit_percentage%'")
            for row in params:
                # OceanBase and SeekDB 1.4 return different column layouts for
                # SHOW PARAMETERS (SeekDB drops svr_ip/svr_port), so resolve the
                # value column by name instead of relying on a fixed position.
                raw_value: str | int | None = None
                if isinstance(row, OceanBaseMappedRow):
                    raw_value = next(
                        (value for key, value in row._mapping.items() if key.lower() == "value"),
                        None,
                    )
                elif len(row) > 6:
                    # Fallback for plain sequence rows (e.g. test doubles).
                    raw_value = row[6]
                if raw_value is None:
                    continue
                try:
                    vals.append(int(raw_value))
                except (TypeError, ValueError):
                    continue

            if len(vals) == 0:
                raise ValueError("ob_vector_memory_limit_percentage not found in parameters.")
            if any(val == 0 for val in vals):
                try:
                    self._client.perform_raw_text_sql("ALTER SYSTEM SET ob_vector_memory_limit_percentage = 30")
                except Exception as e:
                    raise Exception(
                        "Failed to set ob_vector_memory_limit_percentage. "
                        + "Maybe the database user has insufficient privilege.",
                        e,
                    ) from e

            cols = [
                Column("id", String(36), primary_key=True, autoincrement=False),
                Column("vector", VECTOR(self._vec_dim)),
                Column("text", LONGTEXT),
                Column("metadata", JSON),
            ]
            vidx_params = self._client.prepare_index_params()
            vidx_params.add_index(
                field_name="vector",
                index_type=OCEANBASE_SUPPORTED_VECTOR_INDEX_TYPE,
                index_name="vector_index",
                metric_type=self._config.metric_type,
                params={"M": self._config.hnsw_m, "efConstruction": self._config.hnsw_ef_construction},
            )

            self._client.create_table_with_index_params(
                table_name=self._collection_name,
                columns=cols,
                vidxs=vidx_params,
            )
            logger.debug("DEBUG: Table '%s' created successfully", self._collection_name)

            if self._hybrid_search_enabled:
                # Get parser from config or use default ik parser
                parser_name = dify_config.OCEANBASE_FULLTEXT_PARSER or "ik"

                allowed_parsers = ["ngram", "beng", "space", "ngram2", "ik", "japanese_ftparser", "thai_ftparser"]
                if parser_name not in allowed_parsers:
                    raise ValueError(
                        f"Invalid OceanBase full-text parser: {parser_name}. "
                        f"Allowed values are: {', '.join(allowed_parsers)}"
                    )
                logger.debug("Hybrid search is enabled, parser_name='%s'", parser_name)
                logger.debug(
                    "About to create fulltext index for collection '%s' using parser '%s'",
                    self._collection_name,
                    parser_name,
                )
                try:
                    sql_command = f"""ALTER TABLE {self._collection_name}
                    ADD FULLTEXT INDEX fulltext_index_for_col_text (text) WITH PARSER {parser_name}"""
                    logger.debug("DEBUG: Executing SQL: %s", sql_command)
                    self._client.perform_raw_text_sql(sql_command)
                    logger.debug("DEBUG: Fulltext index created successfully for '%s'", self._collection_name)
                except Exception as e:
                    logger.exception("Exception occurred while creating fulltext index")
                    raise Exception(
                        "Failed to add fulltext index to the target table, your OceanBase version must be "
                        "4.3.5.1 or above to support fulltext index and vector index in the same table"
                    ) from e
            else:
                logger.debug("DEBUG: Hybrid search is NOT enabled for '%s'", self._collection_name)

            try:
                self._client.perform_raw_text_sql(
                    f"CREATE INDEX IF NOT EXISTS idx_metadata_doc_id ON `{self._collection_name}` "
                    f"((CAST(metadata->>'$.document_id' AS CHAR(64))))"
                )
            except SQLAlchemyError:
                logger.warning(
                    "Failed to create metadata functional index on '%s'; metadata queries may be slow without it.",
                    self._collection_name,
                )

            self._client.refresh_metadata([self._collection_name])
            self._load_collection_fields()
            self._cache.set(collection_exist_cache_key, 1, ex=3600)

    def _check_hybrid_search_support(self) -> bool:
        """
        Check if the current OceanBase version supports hybrid search.
        Returns True if the version is >= 4.3.5.1, otherwise False.
        """
        if not self._config.enable_hybrid_search:
            return False

        try:
            from packaging import version

            # return OceanBase_CE 4.3.5.1 (r101000042025031818-bxxxx) (Built Mar 18 2025 18:13:36)
            result = self._client.perform_raw_text_sql("SELECT @@version_comment AS version")
            row = result.fetchone()
            if row is None:
                raise ValueError("version query returned no row")
            ob_full_version = row[0]
            ob_version = ob_full_version.split()[1]
            logger.debug("Current OceanBase version is %s", ob_version)
            return version.parse(ob_version) >= version.parse("4.3.5.1")
        except Exception as e:
            logger.warning("Failed to check OceanBase version: %s. Disabling hybrid search.", str(e))
            return False

    @override
    def add_texts(self, documents: list[Document], embeddings: list[list[float]], **kwargs):
        ids = self._get_uuids(documents)
        batch_size = self._config.batch_size
        total = len(documents)

        all_data: list[dict[str, OceanBaseInsertValue]] = [
            {
                "id": doc_id,
                "vector": emb,
                "text": doc.page_content,
                "metadata": doc.metadata,
            }
            for doc_id, doc, emb in zip(ids, documents, embeddings, strict=False)
        ]

        for start in range(0, total, batch_size):
            batch = all_data[start : start + batch_size]
            try:
                self._client.insert(
                    table_name=self._collection_name,
                    data=batch,
                )
            except Exception as e:
                logger.exception(
                    "Failed to insert batch [%d:%d] into collection '%s'",
                    start,
                    start + len(batch),
                    self._collection_name,
                )
                raise Exception(
                    f"Failed to insert batch [{start}:{start + len(batch)}] into collection '{self._collection_name}'"
                ) from e

        if self._config.hnsw_refresh_threshold > 0 and total >= self._config.hnsw_refresh_threshold:
            try:
                self._client.refresh_index(
                    table_name=self._collection_name,
                    index_name="vector_index",
                )
            except SQLAlchemyError:
                logger.warning(
                    "Failed to refresh HNSW index after inserting %d documents into '%s'",
                    total,
                    self._collection_name,
                )

    @override
    def text_exists(self, id: str) -> bool:
        try:
            cur = self._client.get(table_name=self._collection_name, ids=id)
            return bool(cur.rowcount != 0)
        except Exception as e:
            logger.exception(
                "Failed to check if text exists with id '%s' in collection '%s'",
                id,
                self._collection_name,
            )
            raise Exception(f"Failed to check text existence for id '{id}'") from e

    @override
    def delete_by_ids(self, ids: list[str]):
        if not ids:
            return
        try:
            self._client.delete(table_name=self._collection_name, ids=ids)
            logger.debug("Deleted %d documents from collection '%s'", len(ids), self._collection_name)
        except Exception as e:
            logger.exception(
                "Failed to delete %d documents from collection '%s'",
                len(ids),
                self._collection_name,
            )
            raise Exception(f"Failed to delete documents from collection '{self._collection_name}'") from e

    @override
    def get_ids_by_metadata_field(self, key: str, value: str) -> list[str]:
        try:
            import re

            from sqlalchemy import text

            # Validate key to prevent injection in JSON path.
            # Use re.fullmatch instead of re.match to reject trailing newlines.
            # Python's '$' matches at end-of-string OR just before a trailing
            # newline, so re.match accepts "user_id\n". re.fullmatch requires
            # the whole string to match.
            # Regression for #39884 (sibling of #39234 / #39548 / #39666 / #39730 / #39880).
            if not re.fullmatch(r"[a-zA-Z0-9_.]+", key):
                raise ValueError(f"Invalid characters in metadata key: {key}")

            # Use parameterized query to prevent SQL injection
            sql = text(f"SELECT id FROM `{self._collection_name}` WHERE metadata->>'$.{key}' = :value")

            with self._client.engine.connect() as conn:
                result = conn.execute(sql, {"value": value})
                ids = [row[0] for row in result]

            logger.debug(
                "Found %d documents with metadata field '%s'='%s' in collection '%s'",
                len(ids),
                key,
                value,
                self._collection_name,
            )
            return ids
        except Exception as e:
            logger.exception(
                "Failed to get IDs by metadata field '%s'='%s' in collection '%s'",
                key,
                value,
                self._collection_name,
            )
            raise Exception(f"Failed to query documents by metadata field '{key}'") from e

    @override
    def delete_by_metadata_field(self, key: str, value: str):
        ids = self.get_ids_by_metadata_field(key, value)
        if ids:
            self.delete_by_ids(ids)
        else:
            logger.debug("No documents found to delete with metadata field '%s'='%s'", key, value)

    def _process_search_results(
        self, results: Sequence[Sequence[Any]], score_threshold: float = 0.0, score_key: str = "score"
    ) -> list[Document]:
        """
        Common method to process search results

        :param results: Search results as list of tuples (text, metadata, score)
        :param score_threshold: Score threshold for filtering
        :param score_key: Key name for score in metadata
        :return: List of documents
        """
        docs = []
        for row in results:
            text, metadata_str, score = row[0], row[1], row[2]

            # Parse metadata JSON
            try:
                metadata = parse_metadata_json(metadata_str)
            except (ValueError, TypeError):
                logger.warning("Invalid JSON metadata: %s", metadata_str)
                metadata = {}

            # Add score to metadata
            metadata[score_key] = score

            # Filter by score threshold
            if score >= score_threshold:
                docs.append(Document(page_content=text, metadata=metadata))

        return docs

    @override
    def search_by_full_text(self, query: str, **kwargs: Any) -> list[Document]:
        if not self._hybrid_search_enabled:
            logger.warning(
                "Full-text search is disabled: set OCEANBASE_ENABLE_HYBRID_SEARCH=true (requires OceanBase >= 4.3.5.1)."
            )
            return []
        if not self.field_exists("text"):
            logger.warning(
                "Full-text search unavailable: collection '%s' missing 'text' field; "
                "recreate the collection after enabling OCEANBASE_ENABLE_HYBRID_SEARCH to add fulltext index.",
                self._collection_name,
            )
            return []

        try:
            top_k = kwargs.get("top_k", 5)
            if not isinstance(top_k, int) or top_k <= 0:
                raise ValueError("top_k must be a positive integer")

            score_threshold = float(kwargs.get("score_threshold") or 0.0)

            # Build parameterized query to prevent SQL injection
            from sqlalchemy import text

            document_ids_filter = kwargs.get("document_ids_filter")
            params = {"query": query}
            where_clause = ""

            if document_ids_filter:
                # Create parameterized placeholders for document IDs
                placeholders = ", ".join(f":doc_id_{i}" for i in range(len(document_ids_filter)))
                where_clause = f" AND metadata->>'$.document_id' IN ({placeholders})"
                # Add document IDs to parameters
                for i, doc_id in enumerate(document_ids_filter):
                    params[f"doc_id_{i}"] = doc_id

            full_sql = f"""SELECT text, metadata, MATCH (text) AGAINST (:query) AS score
            FROM {self._collection_name}
            WHERE MATCH (text) AGAINST (:query) > 0
            {where_clause}
            ORDER BY score DESC
            LIMIT {top_k}"""

            with self._client.engine.connect() as conn:
                with conn.begin():
                    result = conn.execute(text(full_sql), params)
                    rows = result.fetchall()

                    return self._process_search_results(rows, score_threshold=score_threshold)
        except Exception as e:
            logger.exception(
                "Failed to perform full-text search on collection '%s' with query '%s'",
                self._collection_name,
                query,
            )
            raise Exception(f"Full-text search failed for collection '{self._collection_name}'") from e

    @override
    def search_by_vector(self, query_vector: list[float], **kwargs: Any) -> list[Document]:
        from sqlalchemy import text

        document_ids_filter = kwargs.get("document_ids_filter")
        _where_clause = None
        if document_ids_filter:
            # Validate document IDs to prevent SQL injection
            # Document IDs should be alphanumeric with hyphens and underscores.
            # Use re.fullmatch instead of re.match to reject trailing newlines.
            # See the metadata-key validator above for the rationale.
            # Regression for #39884 (sibling of #39234 / #39548 / #39666 / #39730 / #39880).
            import re

            for doc_id in document_ids_filter:
                if not isinstance(doc_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", doc_id):
                    raise ValueError(f"Invalid document ID format: {doc_id}")

            # Safe to use in query after validation
            document_ids = ", ".join(f"'{id}'" for id in document_ids_filter)
            where_clause = f"metadata->>'$.document_id' in ({document_ids})"
            _where_clause = [text(where_clause)]
        ef_search = kwargs.get("ef_search", self._hnsw_ef_search)
        if ef_search != self._hnsw_ef_search:
            self._client.set_ob_hnsw_ef_search(ef_search)
            self._hnsw_ef_search = ef_search
        topk = kwargs.get("top_k", 10)
        try:
            score_threshold = float(val) if (val := kwargs.get("score_threshold")) is not None else 0.0
        except (ValueError, TypeError) as e:
            raise ValueError(f"Invalid score_threshold parameter: {e}") from e
        try:
            cur = self._client.ann_search(
                table_name=self._collection_name,
                vec_column_name="vector",
                vec_data=query_vector,
                topk=topk,
                distance_func=self._get_distance_func(),
                output_column_names=["text", "metadata"],
                with_dist=True,
                where_clause=_where_clause,
            )
        except Exception as e:
            logger.exception(
                "Failed to perform vector search on collection '%s'",
                self._collection_name,
            )
            raise Exception(f"Vector search failed for collection '{self._collection_name}'") from e

        results = []
        for _text, metadata_str, distance in cur:
            score = self._distance_to_score(distance)
            results.append((_text, metadata_str, score))

        return self._process_search_results(results, score_threshold=score_threshold)

    def _get_distance_func(self) -> OceanBaseDistanceFunc:
        """Return the configured distance function class; raise ``ValueError`` if unsupported."""
        func = _DISTANCE_FUNC_MAP.get(self._config.metric_type)
        if func is None:
            raise ValueError(
                f"Unsupported metric_type '{self._config.metric_type}'. Supported: {', '.join(_DISTANCE_FUNC_MAP)}"
            )
        return func

    def _distance_to_score(self, distance: float) -> float:
        metric = self._config.metric_type
        if metric == "l2":
            return 1.0 / (1.0 + distance)
        elif metric == "cosine":
            return 1.0 - distance
        elif metric == "inner_product":
            return -distance
        raise ValueError(f"Unsupported metric_type '{metric}'")

    @override
    def delete(self):
        try:
            self._client.drop_table_if_exist(self._collection_name)
            logger.debug("Dropped collection '%s'", self._collection_name)
        except Exception as e:
            logger.exception("Failed to delete collection '%s'", self._collection_name)
            raise Exception(f"Failed to delete collection '{self._collection_name}'") from e


class OceanBaseVectorFactory(AbstractVectorFactory):
    @override
    def init_vector(
        self,
        dataset: Dataset,
        attributes: list,
        embeddings: Embeddings,
        *,
        session: Session | None,
    ) -> BaseVector:
        if dataset.index_struct_dict:
            class_prefix: str = dataset.index_struct_dict["vector_store"]["class_prefix"]
            collection_name = class_prefix.lower()
        else:
            dataset_id = dataset.id
            collection_name = Dataset.gen_collection_name_by_id(dataset_id).lower()
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VectorType.OCEANBASE, collection_name))
        return OceanBaseVector(
            collection_name,
            OceanBaseVectorConfig(
                host=dify_config.OCEANBASE_VECTOR_HOST or "",
                port=dify_config.OCEANBASE_VECTOR_PORT or 0,
                user=dify_config.OCEANBASE_VECTOR_USER or "",
                password=(dify_config.OCEANBASE_VECTOR_PASSWORD or ""),
                database=dify_config.OCEANBASE_VECTOR_DATABASE or "",
                enable_hybrid_search=dify_config.OCEANBASE_ENABLE_HYBRID_SEARCH or False,
                batch_size=dify_config.OCEANBASE_VECTOR_BATCH_SIZE,
                metric_type=dify_config.OCEANBASE_VECTOR_METRIC_TYPE,
                hnsw_m=dify_config.OCEANBASE_HNSW_M,
                hnsw_ef_construction=dify_config.OCEANBASE_HNSW_EF_CONSTRUCTION,
                hnsw_ef_search=dify_config.OCEANBASE_HNSW_EF_SEARCH,
                pool_size=dify_config.OCEANBASE_VECTOR_POOL_SIZE,
                max_overflow=dify_config.OCEANBASE_VECTOR_MAX_OVERFLOW,
                hnsw_refresh_threshold=dify_config.OCEANBASE_HNSW_REFRESH_THRESHOLD,
            ),
        )
