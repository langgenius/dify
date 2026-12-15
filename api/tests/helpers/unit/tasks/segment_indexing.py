"""Exercise the production segment index with local Qdrant and deterministic embeddings."""

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from dify_vdb_qdrant.qdrant_vector import QdrantConfig, QdrantVector

from core.rag.datasource.vdb.vector_factory import _LazyEmbeddings
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.index_processor.index_processor import IndexProcessorFactory
from core.rag.index_processor.index_processor_base import BaseIndexProcessor
from models.dataset import Dataset, DocumentSegment
from tests.helpers.unit.config_override import apply_config_overrides


@dataclass
class SegmentIndex:
    """Observe processor selection and inspect the nodes persisted by the task."""

    path: Path
    processors: list[type[BaseIndexProcessor]] = field(default_factory=list)
    batches: list[list[str]] = field(default_factory=list)
    embedding_error: str | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Keep the model request offline, including when exercising provider failures."""
        self.batches.append(texts)
        if self.embedding_error is not None:
            raise RuntimeError(self.embedding_error)
        return [[1.0, 0.0] for _ in texts]

    def vector(self, dataset: Dataset) -> QdrantVector:
        return QdrantVector(
            collection_name=Dataset.gen_collection_name_by_id(dataset.id),
            group_id=dataset.id,
            config=QdrantConfig(endpoint=f"path:{self.path}"),
        )

    def assert_indexed(self, dataset: Dataset, *segments: DocumentSegment) -> None:
        """Check the exact set of stored nodes, including their content and owner metadata."""
        documents = self.vector(dataset).search_by_vector([1.0, 0.0], top_k=len(segments) + 1)
        assert len(documents) == len(segments)
        assert {
            (
                doc.metadata["doc_id"],
                doc.metadata["doc_hash"],
                doc.metadata["document_id"],
                doc.metadata["dataset_id"],
                doc.page_content,
            )
            for doc in documents
        } == {(s.index_node_id, s.index_node_hash, s.document_id, dataset.id, s.content) for s in segments}


def local_segment_index(monkeypatch: pytest.MonkeyPatch, path: Path) -> SegmentIndex:
    """Run the real factory and processors, recording their selection before indexing."""
    index = SegmentIndex(path)
    apply_config_overrides(
        monkeypatch, VECTOR_STORE=VectorType.QDRANT, QDRANT_URL=f"path:{path}", VECTOR_STORE_WHITELIST_ENABLE=False
    )
    monkeypatch.setattr(_LazyEmbeddings, "embed_documents", index.embed_documents)
    create_processor = IndexProcessorFactory.init_index_processor

    def observe_processor(factory: IndexProcessorFactory) -> BaseIndexProcessor:
        processor = create_processor(factory)
        index.processors.append(type(processor))
        return processor

    monkeypatch.setattr(IndexProcessorFactory, "init_index_processor", observe_processor)
    return index
