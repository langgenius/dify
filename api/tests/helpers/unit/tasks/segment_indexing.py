"""Exercise the production segment index with local Qdrant and deterministic embeddings."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Never, override

from dify_vdb_qdrant.qdrant_vector import QdrantConfig, QdrantVector
from sqlalchemy.orm import Session

from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.embedding.embedding_base import Embeddings
from core.rag.index_processor.index_processor import IndexProcessorFactory
from core.rag.index_processor.index_processor_base import BaseIndexProcessor
from extensions.ext_redis import redis_client
from models.dataset import Dataset, DocumentSegment
from tasks.create_segment_to_index_task import create_segment_to_index


@dataclass
class SegmentEmbeddings(Embeddings):
    """A deterministic, offline embedding model for text segments."""

    batches: list[list[str]] = field(default_factory=list)
    error: str | None = None

    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(texts)
        if self.error is not None:
            raise RuntimeError(self.error)
        return [[1.0, 0.0] for _ in texts]

    @override
    def embed_query(self, text: str) -> Never:
        """Reject every text query without recording it as a segment batch."""
        raise AssertionError("Segment indexing must not embed queries")

    @override
    def embed_multimodal_documents(self, multimodel_documents: Sequence[Mapping[str, str]]) -> Never:
        """Reject attachments without inspecting their format or changing the recorded batches."""
        raise AssertionError("Text segments have no attachments")

    @override
    def embed_multimodal_query(self, multimodel_document: Mapping[str, str]) -> Never:
        """Reject any query payload before reading it or recording a batch."""
        raise AssertionError("Segment indexing must not embed queries")


@dataclass
class SegmentIndex:
    """Run the synchronous task with production processors and a local vector store."""

    path: Path
    processors: list[type[BaseIndexProcessor]] = field(default_factory=list)
    embeddings: SegmentEmbeddings = field(default_factory=SegmentEmbeddings)

    def run(self, segment_id: str, keywords: list[str] | None = None) -> None:
        create_segment_to_index(
            segment_id, keywords, processor_factory=self.processor, delete_marker=redis_client.delete
        )

    def processor(self, form: str | None) -> BaseIndexProcessor:
        processor = IndexProcessorFactory(form).init_index_processor(load_vector_factory=self._load_vector)
        self.processors.append(type(processor))
        return processor

    def _load_vector(self, dataset: Dataset, session: Session) -> Vector:
        return Vector(dataset, session=session, embeddings=self.embeddings)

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
