import json
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from pydantic import BaseModel


class VectorTarget(BaseModel, frozen=True, from_attributes=True):
    """Materialized routing and model settings required after releasing the dataset read."""

    id: str
    tenant_id: str
    indexing_technique: str | None
    embedding_model_provider: str | None
    embedding_model: str | None
    collection_binding_id: str | None
    index_struct: str | None
    is_multimodal: bool

    @property
    def index_struct_dict(self) -> dict[str, Any] | None:
        """Return stored provider settings if the index has already been initialized."""
        return json.loads(self.index_struct) if self.index_struct else None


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
