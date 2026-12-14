"""Prepare the existing vector backend for an administrative index rebuild."""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from models.dataset import Dataset, DatasetCollectionBinding
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.vector_migration import MigrationIndex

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


def prepare_index(
    ref: DatasetRef, *, session_factory: sessionmaker[Session], target: str | None, embeddings: Embeddings | None = None
) -> MigrationIndex:
    """Detach the tenant's dataset before binding queries can autoflush the new route.

    With no explicit embeddings, Vector lazily resolves the dataset's model.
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
        vector = Vector(dataset, session=session, embeddings=embeddings)
    return MigrationIndex(name, route, vector)
