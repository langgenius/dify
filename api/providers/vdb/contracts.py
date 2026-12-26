"""Inputs for installed vector providers contain no persistence handles."""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from enums.vector_store import VectorType
from providers.vdb.vector_base import BaseVector, VectorIndexStructDict
from services.knowledge.embedding.contracts import Embeddings, StoredVectorIndex, read_vector_index


@dataclass(frozen=True, slots=True)
class VectorConnection:
    endpoint: str
    api_key: str = field(repr=False)


@dataclass(slots=True, init=False)
class VectorDataset:
    """Per-call provider input. A factory may populate index_struct for a new collection."""

    id: str
    tenant_id: str
    collection_name: str
    index_struct_dict: StoredVectorIndex | None
    connection: VectorConnection | None = field(default=None, repr=False)

    def __init__(
        self,
        *,
        id: str,
        tenant_id: str,
        collection_name: str,
        index_struct: StoredVectorIndex | str | None,
        connection: VectorConnection | None = None,
    ) -> None:
        """Accept detached routes and the serialized input used by standalone providers."""
        self.id = id
        self.tenant_id = tenant_id
        self.collection_name = collection_name
        self.index_struct_dict = read_vector_index(index_struct) if isinstance(index_struct, str) else index_struct
        self.connection = connection

    @property
    def index_struct(self) -> str | None:
        """Serialize only when persisting the settings produced by a provider."""
        return json.dumps(self.index_struct_dict) if self.index_struct_dict is not None else None

    @index_struct.setter
    def index_struct(self, value: str | None) -> None:
        """Validate new collection settings supplied by existing provider factories."""
        self.index_struct_dict = read_vector_index(value)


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
