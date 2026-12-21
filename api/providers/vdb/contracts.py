"""Inputs for installed vector providers contain no persistence handles."""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from enums.vector_store import VectorType
from providers.vdb.vector_base import BaseVector, VectorIndexStructDict
from services.knowledge.embedding.contracts import Embeddings


@dataclass(frozen=True, slots=True)
class VectorConnection:
    endpoint: str
    api_key: str = field(repr=False)


@dataclass(slots=True, kw_only=True)
class VectorDataset:
    """Per-call provider input. A factory may populate index_struct for a new collection."""

    id: str
    tenant_id: str
    collection_name: str
    index_struct: str | None
    connection: VectorConnection | None = field(default=None, repr=False)

    @property
    def index_struct_dict(self) -> dict[str, Any] | None:
        """Decode the stored backend-specific settings, or return None for a new index."""
        return json.loads(self.index_struct) if self.index_struct else None


class AbstractVectorFactory(ABC):
    @abstractmethod
    def init_vector(self, dataset: VectorDataset, attributes: list[str], embeddings: Embeddings) -> BaseVector:
        """Open the resolved backend without accessing the caller's database transaction."""
        raise NotImplementedError

    @staticmethod
    def gen_index_struct_dict(vector_type: VectorType, collection_name: str) -> VectorIndexStructDict:
        index_struct_dict: VectorIndexStructDict = {
            "type": vector_type,
            "vector_store": {"class_prefix": collection_name},
        }
        return index_struct_dict
