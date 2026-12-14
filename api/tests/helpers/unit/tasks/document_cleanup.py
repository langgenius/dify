"""Seed a real local vector index and verify the effect of document cleanup."""

from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from dify_vdb_qdrant.qdrant_vector import QdrantConfig, QdrantVector

from core.db.session_factory import create_session
from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.models.document import Document
from models.dataset import Dataset


def _seed_nodes(path: Path, dataset: Dataset, nodes: Sequence[str]) -> None:
    """Use fixed embeddings so the test needs no external model or vector service."""
    index = QdrantVector(
        collection_name=Dataset.gen_collection_name_by_id(dataset.id),
        group_id=dataset.id,
        config=QdrantConfig(endpoint=f"path:{path}"),
    )
    documents = [Document(page_content=node, metadata={"doc_id": node}) for node in nodes]
    index.create(documents, [[1.0, 0.0] for _ in nodes])
    assert all(index.text_exists(node) for node in nodes)


def read_vector_index(dataset_id: str) -> Vector:
    """Use a detached dataset so backend initialization cannot update the test session."""
    with create_session() as session:
        dataset = session.get(Dataset, dataset_id)
        assert dataset is not None
    return Vector(dataset, session=None, vector_type=VectorType.QDRANT)


@contextmanager
def assert_vector_cleanup(
    path: Path, dataset: Dataset, removed: Sequence[str], *, retained: Sequence[str] = ()
) -> Generator[None]:
    """Verify that cleanup removes only the selected nodes, never the whole collection."""
    keep = [*retained, "unrelated-node"]
    _seed_nodes(path, dataset, [*removed, *keep])
    yield
    index = read_vector_index(dataset.id)
    for node in removed:
        assert not index.text_exists(node), node
    for node in keep:
        assert index.text_exists(node), node
