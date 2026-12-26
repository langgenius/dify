from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, TypeAdapter, field_validator, with_config


@with_config(ConfigDict(extra="allow"))
class StoredVectorStore(TypedDict, total=False):
    class_prefix: str


@with_config(ConfigDict(extra="allow"))
class StoredVectorIndex(TypedDict, total=False):
    """Legacy rows can omit routing fields. Preserve provider-specific options when comparing routes."""

    type: str
    vector_store: StoredVectorStore
    using_ugc: bool
    dimension: int
    index_type: str
    distance_type: str


_vector_index = TypeAdapter(StoredVectorIndex)


def read_vector_index(value: str | None) -> StoredVectorIndex | None:
    """Decode a persisted route before use, leaving uninitialized collections without a route."""
    return _vector_index.validate_json(value) if value else None


class VectorTarget(BaseModel, frozen=True, from_attributes=True):
    """Materialized routing and model settings required after releasing the dataset read."""

    id: str
    tenant_id: str
    indexing_technique: str | None
    embedding_model_provider: str | None
    embedding_model: str | None
    collection_binding_id: str | None
    index_struct: StoredVectorIndex | None
    is_multimodal: bool

    @field_validator("index_struct", mode="before")
    @classmethod
    def _parse_index(cls, value: object) -> object:
        """Validate stored JSON on materialization, retaining provider-specific options."""
        return read_vector_index(value) if isinstance(value, str) else value

    @property
    def index_struct_dict(self) -> StoredVectorIndex | None:
        """Return stored provider settings if the index has already been initialized."""
        return self.index_struct


class EmbeddingCache(Protocol):
    """Cache vectors by provider, model and document hash or file ID."""

    def load(self, provider: str, model: str, keys: Sequence[str]) -> dict[str, list[float]]: ...
    def store(self, provider: str, model: str, vectors: Mapping[str, list[float]]) -> None: ...


class Embeddings(ABC):
    """Interface for embedding models."""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed search docs."""
        raise NotImplementedError

    @abstractmethod
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, Any]]) -> list[list[float]]:
        """Embed file documents."""
        raise NotImplementedError

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed query text."""
        raise NotImplementedError

    @abstractmethod
    def embed_multimodal_query(self, multimodel_document: dict[str, Any]) -> list[float]:
        """Embed multimodal query."""
        raise NotImplementedError

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        """Asynchronous Embed search docs."""
        raise NotImplementedError

    async def aembed_query(self, text: str) -> list[float]:
        """Asynchronous Embed query text."""
        raise NotImplementedError
