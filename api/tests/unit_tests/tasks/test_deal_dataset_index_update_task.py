"""Vector index changes of knowledge pipeline datasets after their index settings change."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.processor import paragraph_index_processor
from core.rag.models.document import Document as IndexDocument
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DatasetRuntimeMode, DataSourceType, DocumentCreatedFrom, IndexingStatus
from services.knowledge.datasets.contracts import DatasetIndexAction
from tasks.deal_dataset_index_update_task import deal_dataset_index_update_task


class _InMemoryVectorStore:
    """Vector collections keyed by dataset id, in place of a vector database.

    Like pgvector, ``create`` inserts vectors under their node ids next to the ones already stored
    and rejects a node id the collection already holds, and ``delete`` drops the dataset's whole
    collection. The tests below depend on all three.
    """

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, str]] = {}

    def vector(self, dataset: Dataset, **_kwargs: object) -> "_InMemoryVector":
        """Stand in for ``Vector(dataset, session=...)``; the store needs no session."""
        return _InMemoryVector(self, dataset.id)


class _InMemoryVector:
    def __init__(self, store: _InMemoryVectorStore, dataset_id: str) -> None:
        self._store = store
        self._dataset_id = dataset_id

    def create(self, texts: list[IndexDocument], **_kwargs: object) -> None:
        collection = self._store.collections.setdefault(self._dataset_id, {})
        incoming = {str(text.metadata["doc_id"]): text.page_content for text in texts}
        duplicates = sorted(incoming.keys() & collection.keys())
        if duplicates:
            raise ValueError(f"duplicate node ids: {duplicates}")
        collection.update(incoming)

    def delete(self) -> None:
        self._store.collections.pop(self._dataset_id, None)


@pytest.fixture
def vector_store(monkeypatch: pytest.MonkeyPatch) -> _InMemoryVectorStore:
    """Replace the vector database with an in-memory store; the task already runs on SQLite."""
    store = _InMemoryVectorStore()
    monkeypatch.setattr(paragraph_index_processor, "Vector", store.vector)
    return store


def _pipeline_dataset(tenant_id: str, created_by: str) -> Dataset:
    return Dataset(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name="Pipeline knowledge base",
        data_source_type=DataSourceType.UPLOAD_FILE,
        created_by=created_by,
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
        embedding_model_provider="langgenius/openai/openai",
        embedding_model="text-embedding-3-small",
        runtime_mode=DatasetRuntimeMode.RAG_PIPELINE,
        chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
        is_multimodal=False,
    )


def _document(dataset: Dataset, position: int, *, status: IndexingStatus, archived: bool = False) -> Document:
    return Document(
        id=str(uuid.uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=position,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name=f"document-{position}.txt",
        created_from=DocumentCreatedFrom.RAG_PIPELINE,
        created_by=dataset.created_by,
        indexing_status=status,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        archived=archived,
    )


def _segment(document: Document, position: int, node_id: str, *, enabled: bool) -> DocumentSegment:
    return DocumentSegment(
        tenant_id=document.tenant_id,
        dataset_id=document.dataset_id,
        document_id=document.id,
        position=position,
        content=f"content of {node_id}",
        word_count=3,
        tokens=3,
        created_by=document.created_by,
        index_node_id=node_id,
        index_node_hash=f"hash of {node_id}",
        enabled=enabled,
    )


def _persist_pipeline_dataset(session: Session) -> tuple[Dataset, set[str]]:
    """Persist a High Quality pipeline dataset with three indexed documents of two chunks each.

    A disabled chunk, an archived document and a document of another dataset are persisted too;
    none of them belongs in the dataset's index. Returns the dataset and the node ids that do.
    """
    tenant_id, created_by = str(uuid.uuid4()), str(uuid.uuid4())
    dataset = _pipeline_dataset(tenant_id, created_by)
    other_dataset = _pipeline_dataset(tenant_id, created_by)
    documents = [_document(dataset, position, status=IndexingStatus.COMPLETED) for position in (1, 2, 3)]
    archived_document = _document(dataset, 4, status=IndexingStatus.COMPLETED, archived=True)
    other_document = _document(other_dataset, 1, status=IndexingStatus.COMPLETED)
    indexed_node_ids = [f"document-{document.position}-chunk-{chunk}" for document in documents for chunk in (1, 2)]
    segments = [
        _segment(document, chunk, f"document-{document.position}-chunk-{chunk}", enabled=True)
        for document in documents
        for chunk in (1, 2)
    ]
    skipped_segments = [
        _segment(documents[0], 3, "disabled-chunk", enabled=False),
        _segment(archived_document, 1, "archived-document-chunk", enabled=True),
        _segment(other_document, 1, "other-dataset-chunk", enabled=True),
    ]
    session.add_all([dataset, other_dataset, *documents, archived_document, other_document])
    session.add_all([*segments, *skipped_segments])
    session.commit()
    return dataset, set(indexed_node_ids)


def _indexing_statuses(session: Session, dataset: Dataset) -> list[str]:
    return list(
        session.scalars(
            select(Document.indexing_status)
            .where(Document.dataset_id == dataset.id, Document.archived.is_(False))
            .order_by(Document.position)
        ).all()
    )


def test_add_indexes_every_enabled_chunk_of_a_dataset_moved_to_high_quality(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert set(vector_store.collections) == {dataset.id}
    assert set(vector_store.collections[dataset.id]) == indexed_node_ids
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_add_keeps_the_vectors_the_index_already_holds(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)
    vector_store.collections[dataset.id] = {"chunk-indexed-after-the-switch": "already embedded"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert set(vector_store.collections[dataset.id]) == indexed_node_ids | {"chunk-indexed-after-the-switch"}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_add_without_completed_documents_leaves_the_index_alone(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    """A new pipeline's first High Quality publish also sends ``add``, before any document completes."""
    dataset = _pipeline_dataset(str(uuid.uuid4()), str(uuid.uuid4()))
    document = _document(dataset, 1, status=IndexingStatus.INDEXING)
    sqlite_session.add_all([dataset, document, _segment(document, 1, "chunk-being-indexed", enabled=True)])
    sqlite_session.commit()
    vector_store.collections[dataset.id] = {"chunk-being-indexed": "already embedded"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert vector_store.collections == {dataset.id: {"chunk-being-indexed": "already embedded"}}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.INDEXING]


def test_update_replaces_vectors_built_with_the_previous_embedding_model(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)
    vector_store.collections[dataset.id] = {
        "stale-node": "embedded with the previous model",
        "document-1-chunk-1": "embedded with the previous model",
    }

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.UPDATE.value)

    assert set(vector_store.collections[dataset.id]) == indexed_node_ids
    assert vector_store.collections[dataset.id]["document-1-chunk-1"] == "content of document-1-chunk-1"
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_update_without_completed_documents_still_deletes_the_index(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    dataset = _pipeline_dataset(str(uuid.uuid4()), str(uuid.uuid4()))
    document = _document(dataset, 1, status=IndexingStatus.INDEXING)
    sqlite_session.add_all([dataset, document, _segment(document, 1, "chunk-being-indexed", enabled=True)])
    sqlite_session.commit()
    vector_store.collections[dataset.id] = {"stale-node": "embedded with the previous model"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.UPDATE.value)

    assert vector_store.collections == {}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.INDEXING]


def test_actions_other_than_add_and_update_change_nothing(
    sqlite_session: Session, vector_store: _InMemoryVectorStore
) -> None:
    dataset, _ = _persist_pipeline_dataset(sqlite_session)
    vector_store.collections[dataset.id] = {"document-1-chunk-1": "already embedded"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.REMOVE.value)

    assert vector_store.collections == {dataset.id: {"document-1-chunk-1": "already embedded"}}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_in_memory_vector_store_inserts_by_node_id_and_deletes_one_collection() -> None:
    store = _InMemoryVectorStore()
    store.collections = {"dataset-a": {"node-1": "a"}, "dataset-b": {"node-2": "b"}}
    vector = _InMemoryVector(store, "dataset-a")

    vector.create([IndexDocument(page_content="c", metadata={"doc_id": "node-3"})])
    with pytest.raises(ValueError, match="node-1"):
        vector.create([IndexDocument(page_content="again", metadata={"doc_id": "node-1"})])

    assert store.collections["dataset-a"] == {"node-1": "a", "node-3": "c"}
    vector.delete()
    assert store.collections == {"dataset-b": {"node-2": "b"}}
