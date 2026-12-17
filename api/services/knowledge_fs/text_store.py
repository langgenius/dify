"""Immutable external full-text indexes, routed exclusively by Dify VECTOR_STORE.

SQL in KnowledgeFS supplies the exact authorized published IDs. This bridge
owns indexing and bounded recall. No provider may broaden that supplied scope.
"""

import hashlib
import json
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from services.knowledge_fs.search_ids import NATIVE_WINDOW, AuthorizedIds, Identifier, search_windows
from services.knowledge_fs.text_store_diagnostics import text_backend_stage
from services.knowledge_fs.vector_store import VectorStoreUnavailableError


class TextMatch(TypedDict):
    """Unscored native text filters return only the authorized ID."""

    id: str
    score: NotRequired[float]


class TextResult(TypedDict):
    points: list[dict[str, Any]]
    matches: list[TextMatch]
    match_batches: NotRequired[list[list[TextMatch]]]


if TYPE_CHECKING:
    from collections.abc import Generator
    from typing import Protocol

    from services.knowledge_fs.text_search_deadline import TextSearchDeadline

    class TextClient(Protocol):
        def execute(self, payload: "TextPayload") -> TextResult: ...


class TextScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tenant_id: Identifier
    knowledge_space_id: Identifier
    index_version: str = Field(min_length=1, max_length=256)

    @property
    def collection_name(self) -> str:
        identity = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return "knowledgefs_v1_fts_" + hashlib.sha256(identity.encode()).hexdigest()[:32]


class TextPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    generation_id: Identifier
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    text: str = Field(min_length=1, max_length=1024 * 1024)

    @model_validator(mode="after")
    def validate_content(self) -> "TextPoint":
        if not self.text.strip() or len(self.text.encode()) > 1024 * 1024:
            raise ValueError("Invalid full-text content")
        if hashlib.sha256(self.text.encode()).hexdigest() != self.content_hash:
            raise ValueError("Full-text checksum mismatch")
        return self


class TextPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["upsert", "get", "search", "delete"]
    scope: TextScope
    # An old Dify bridge rejects this additional key before it can create a v2 index
    # with whitespace tokenization. Legacy indexes keep the original wire format.
    text_format: Literal["raw"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None,
        exclude_if=lambda value: value is None,
        description="Required for database-fts@2 and omitted for legacy indexes.",
    )
    points: list[TextPoint] = Field(default_factory=list, max_length=64)
    ids: AuthorizedIds = Field(default_factory=list)
    query: str = Field(
        default="",
        max_length=32_000,
        description="Up to 16,000 raw characters or 32,000 characters after legacy separator expansion.",
    )
    limit: int = Field(default=10, ge=1, le=256)

    @model_validator(mode="after")
    def validate_operation(self) -> "TextPayload":
        """Admit only bounded operations with a format matching the immutable index version."""
        if self.scope.index_version == "database-fts@2":
            if self.text_format != "raw":
                raise ValueError("Native text indexes require the raw text format")
            if len(self.query) > 16_000:
                raise ValueError("Native text search exceeds the query length limit")
        elif "text_format" in self.model_fields_set:
            raise ValueError("Legacy text indexes do not accept a text format")
        if self.operation == "upsert":
            if not self.points or self.ids or self.query or len({p.id for p in self.points}) != len(self.points):
                raise ValueError("Upsert requires unique text points only")
        else:
            if not self.ids or self.points or len(set(self.ids)) != len(self.ids):
                raise ValueError("A bounded set of unique authorized IDs is required")
            if self.operation == "search":
                if not self.query.strip():
                    raise ValueError("A search query is required")
            elif self.query or (self.operation == "get" and len(self.ids) > 64):
                raise ValueError("Invalid full-text read or delete")
        return self


class TextIndexPendingError(Exception):
    """The native index is being initialized; a bounded retry is safe."""


@contextmanager
def configured_text_client(
    tenant_id: str, *, allow_create: bool = False, deadline: "TextSearchDeadline | None" = None
) -> "Generator[TextClient]":

    from configs import dify_config
    from services.knowledge_fs.text_store_native import ElasticsearchTextStore, QdrantTextStore, WeaviateTextStore
    from services.knowledge_fs.vector_store import configured_vector_client
    from services.knowledge_fs.vector_store_elasticsearch import ElasticsearchVectorStore
    from services.knowledge_fs.vector_store_weaviate import WeaviateVectorStore

    if dify_config.VECTOR_STORE == "tidb_on_qdrant":
        from services.knowledge_fs.text_store_tidb import TidbTextStore

        store = TidbTextStore.from_tenant(tenant_id, allow_create=allow_create, deadline=deadline)
        try:
            yield store
        except BaseException:
            # Preserve the original provider failure/cancellation if cleanup also fails.
            with suppress(Exception):
                store.close()
            raise
        else:
            with text_backend_stage("close"):
                store.close()
        return
    with configured_vector_client(tenant_id, allow_create=allow_create) as native:
        if isinstance(native, ElasticsearchVectorStore):
            yield ElasticsearchTextStore(native.client)
        elif isinstance(native, WeaviateVectorStore):
            yield WeaviateTextStore(native.client)
        elif dify_config.VECTOR_STORE == "qdrant":
            from qdrant_client import QdrantClient

            if not isinstance(native, QdrantClient):
                raise VectorStoreUnavailableError("Invalid configured full-text backend")
            yield QdrantTextStore(
                native,
                grpc_timeout=min(dify_config.QDRANT_CLIENT_TIMEOUT or 20, 60)
                if dify_config.QDRANT_GRPC_ENABLED
                else None,
            )
        else:
            raise VectorStoreUnavailableError("Configured backend does not support full-text indexes")


def execute_text_request(
    client: "TextClient", payload: TextPayload, deadline: "TextSearchDeadline | None" = None
) -> TextResult:
    """Run a validated operation, retaining per-window checks and order for packed search."""
    # Keep each native request inside its original authorization and result limits.
    # One failed window invalidates the entire response, including earlier hits.
    if len(payload.ids) > NATIVE_WINDOW:
        return {
            "points": [],
            "matches": [],
            "match_batches": [
                _execute_window(client, payload.model_copy(update={"ids": window}))["matches"]
                for window in search_windows(payload.ids, deadline)
            ],
        }
    return _execute_window(client, payload)


def _execute_window(client: "TextClient", payload: TextPayload) -> TextResult:
    """Execute one validated native window. Reject provider failures before merging any hits."""
    with text_backend_stage(payload.operation):
        result = client.execute(payload)
    with text_backend_stage("validate_response"):
        return _validate_text_result(result, payload)


def _validate_text_result(result: TextResult, payload: TextPayload) -> TextResult:
    """Require verified readbacks and uniformly scored or unscored authorized hits."""
    if payload.operation == "get":
        ids: set[str] = set()
        for point in result["points"]:
            parsed = TextPoint.model_validate(point)
            if parsed.id not in payload.ids or parsed.id in ids:
                raise VectorStoreUnavailableError("Unexpected full-text readback")
            ids.add(parsed.id)
    if payload.operation == "search":
        import math

        if len(result["matches"]) > payload.limit:
            raise VectorStoreUnavailableError("Unexpected full-text result count")
        seen: set[str] = set()
        scored = payload.text_format is None or any("score" in match for match in result["matches"])
        for match in result["matches"]:
            if match["id"] not in payload.ids or match["id"] in seen:
                raise VectorStoreUnavailableError("Unexpected full-text match")
            if scored:
                score = match.get("score")
                if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
                    raise VectorStoreUnavailableError("Invalid full-text score")
            seen.add(match["id"])
    return result
