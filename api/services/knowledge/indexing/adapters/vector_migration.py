"""Prepare the existing vector backend for an administrative index rebuild."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.models.document import ChildDocument, Document
from models.dataset import Dataset, DatasetCollectionBinding
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.vector_migration import MigrationChild, MigrationSegment

_PRESERVE_CASE = {
    VectorType.MILVUS,
    VectorType.PGVECTOR,
    VectorType.VASTBASE,
    VectorType.RELYT,
    VectorType.WEAVIATE,
    VectorType.ORACLE,
    VectorType.ELASTICSEARCH,
    VectorType.OPENGAUSS,
    VectorType.TABLESTORE,
    VectorType.MATRIXONE,
}
_LOWERCASE = {
    VectorType.ANALYTICDB,
    VectorType.HOLOGRES,
    VectorType.CHROMA,
    VectorType.MYSCALE,
    VectorType.PGVECTO_RS,
    VectorType.TIDB_VECTOR,
    VectorType.OPENSEARCH,
    VectorType.TENCENT,
    VectorType.BAIDU,
    VectorType.VIKINGDB,
    VectorType.UPSTASH,
    VectorType.COUCHBASE,
    VectorType.OCEANBASE,
}


def _collection_name(dataset: Dataset, target: str | None, session: Session) -> str:
    """Use the legacy target naming rules. A missing explicit binding must fail before deletion."""
    if target == VectorType.QDRANT and dataset.collection_binding_id:
        binding = session.get(DatasetCollectionBinding, dataset.collection_binding_id)
        if binding is None:
            raise ValueError("Dataset Collection Binding not found")
        return binding.collection_name
    if target == VectorType.QDRANT or target in _PRESERVE_CASE:
        return Dataset.gen_collection_name_by_id(dataset.id)
    if target in _LOWERCASE:
        return Dataset.gen_collection_name_by_id(dataset.id).lower()
    raise ValueError(f"Vector store {target} is not supported.")


@dataclass(frozen=True)
class PreparedIndex:
    dataset_id: str
    collection_name: str
    index_struct: str
    vector: Vector

    def delete(self) -> None:
        """Drop the destination index. Backend errors propagate to the per-dataset boundary."""
        self.vector.delete()

    def create(self, segments: Sequence[MigrationSegment]) -> None:
        """Rebuild nonempty segment batches, preserving both nested and separately indexed children."""
        documents = []
        children = []
        for segment in segments:
            nested = [
                ChildDocument(page_content=child.content, metadata=self._metadata(segment.document_id, child))
                for child in segment.children
            ]
            documents.append(
                Document(
                    page_content=segment.content,
                    metadata=self._metadata(segment.document_id, segment),
                    children=nested or None,
                )
            )
            children.extend(nested)
        self.vector.create(documents)
        if children:
            self.vector.create(children)

    def _metadata(self, document_id: str, node: MigrationSegment | MigrationChild) -> dict[str, str | None]:
        """Map a persisted parent or child to the same document and dataset scope."""
        return {
            "doc_id": node.node_id,
            "doc_hash": node.node_hash,
            "document_id": document_id,
            "dataset_id": self.dataset_id,
        }


def prepare_index(ref: DatasetRef, *, session_factory: sessionmaker[Session], target: str | None) -> PreparedIndex:
    """Prepare a tenant-owned target without publishing it or retaining a read transaction.

    The vector factory consults the new route and may query the binding. Detach the
    row first so those queries cannot autoflush the route ahead of the rebuild.
    """
    with session_factory() as session:
        dataset = session.scalar(
            select(Dataset).where(Dataset.id == ref.dataset_id, Dataset.tenant_id == ref.tenant_id)
        )
        if dataset is None:
            raise DatasetNotFoundError()
        name = _collection_name(dataset, target, session)
        session.expunge(dataset)
        route = json.dumps({"type": target, "vector_store": {"class_prefix": name}})
        dataset.index_struct = route
        vector = Vector(dataset, session=session)
    return PreparedIndex(ref.dataset_id, name, route, vector)
