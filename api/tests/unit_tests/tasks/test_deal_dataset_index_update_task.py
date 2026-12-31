"""Vector index changes of knowledge pipeline datasets after their index settings change."""

import json
import uuid

import pytest
from sqlalchemy import Engine, QueuePool, select
from sqlalchemy.orm import Session

from configs import dify_config
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.processor import paragraph_index_processor, parent_child_index_processor
from core.rag.models.document import AttachmentDocument
from core.rag.models.document import Document as IndexDocument
from models.dataset import (
    ChildChunk,
    Dataset,
    DatasetProcessRule,
    Document,
    DocumentSegment,
    SegmentAttachmentBinding,
)
from models.enums import (
    DatasetRuntimeMode,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    ProcessRuleMode,
)
from services.knowledge.datasets.contracts import DatasetIndexAction
from tasks.deal_dataset_index_update_task import deal_dataset_index_update_task
from tests.helpers.unit.in_memory_vector_store import InMemoryVector, InMemoryVectorStore
from tests.helpers.unit.model_factories import make_upload_file


@pytest.fixture
def vector_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryVectorStore:
    """Replace the vector database with an in-memory store; the task already runs on SQLite."""
    store = InMemoryVectorStore()
    monkeypatch.setattr(dify_config, "VECTOR_STORE", "in-memory")
    monkeypatch.setattr("tasks.deal_dataset_index_update_task.Vector", store.vector)
    monkeypatch.setattr(paragraph_index_processor, "Vector", store.vector)
    monkeypatch.setattr(parent_child_index_processor, "Vector", store.vector)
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


def _connections_in_use(engine: Engine) -> int:
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    return pool.checkedout()


def test_add_indexes_every_enabled_chunk_of_a_dataset_moved_to_high_quality(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert set(vector_store.collections) == {dataset.id}
    assert set(vector_store.collections[dataset.id]) == indexed_node_ids
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3
    sqlite_session.refresh(dataset)
    assert dataset.index_struct_dict == {"type": "in-memory", "vector_store": {"class_prefix": dataset.id}}


def test_add_keeps_the_vectors_the_index_already_holds(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)
    vector_store.collections[dataset.id] = {"chunk-indexed-after-the-switch": "already embedded"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert set(vector_store.collections[dataset.id]) == indexed_node_ids | {"chunk-indexed-after-the-switch"}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_add_without_completed_documents_leaves_the_index_alone(
    sqlite_session: Session, vector_store: InMemoryVectorStore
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


def test_add_holds_no_database_connection_while_it_embeds_and_writes(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_engine: Engine,
    vector_store: InMemoryVectorStore,
) -> None:
    monkeypatch.setattr(dify_config, "VECTOR_STORE_WHITELIST_ENABLE", True)
    dataset, indexed_node_ids = _persist_pipeline_dataset(sqlite_session)
    segment = sqlite_session.scalars(
        select(DocumentSegment).where(DocumentSegment.index_node_id == "document-1-chunk-1")
    ).one()
    image = make_upload_file(file_id=str(uuid.uuid4()), tenant_id=dataset.tenant_id, key="images/diagram.png")
    dataset.is_multimodal = True
    sqlite_session.add_all(
        [
            image,
            SegmentAttachmentBinding(
                tenant_id=dataset.tenant_id,
                dataset_id=dataset.id,
                document_id=segment.document_id,
                segment_id=segment.id,
                attachment_id=image.id,
            ),
        ]
    )
    sqlite_session.commit()
    connections_held: list[int] = []
    vector_store.on_slow_work = lambda: connections_held.append(_connections_in_use(sqlite_engine))

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert set(connections_held) == {0}
    assert set(vector_store.collections[dataset.id]) == indexed_node_ids | {image.id}
    assert vector_store.collections[dataset.id][image.id] == "images/diagram.png"
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_queued_add_writes_no_vectors_once_the_dataset_is_economical_again(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset, _ = _persist_pipeline_dataset(sqlite_session)
    dataset.indexing_technique = IndexTechniqueType.ECONOMY
    sqlite_session.commit()

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.ADD.value)

    assert vector_store.collections == {}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_update_replaces_vectors_built_with_the_previous_embedding_model(
    sqlite_session: Session, vector_store: InMemoryVectorStore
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


def test_update_indexes_the_child_chunks_of_a_parent_child_dataset(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset = _pipeline_dataset(str(uuid.uuid4()), str(uuid.uuid4()))
    dataset.chunk_structure = IndexStructureType.PARENT_CHILD_INDEX
    process_rule = DatasetProcessRule(
        dataset_id=dataset.id,
        mode=ProcessRuleMode.HIERARCHICAL,
        rules=json.dumps({"parent_mode": "paragraph"}),
        created_by=dataset.created_by,
    )
    document = _document(dataset, 1, status=IndexingStatus.COMPLETED)
    document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
    document.dataset_process_rule_id = process_rule.id
    parents = [_segment(document, position, f"parent-{position}", enabled=True) for position in (1, 2)]
    children = [
        ChildChunk(
            tenant_id=parent.tenant_id,
            dataset_id=parent.dataset_id,
            document_id=parent.document_id,
            segment_id=parent.id,
            position=1,
            content=f"child of {parent.index_node_id}",
            word_count=3,
            created_by=parent.created_by,
            index_node_id=f"child-of-{parent.index_node_id}",
        )
        for parent in parents
    ]
    sqlite_session.add_all([dataset, process_rule, document, *parents, *children])
    sqlite_session.commit()
    vector_store.collections[dataset.id] = {"child-of-parent-1": "embedded with the previous model"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.UPDATE.value)

    assert vector_store.collections == {
        dataset.id: {"child-of-parent-1": "child of parent-1", "child-of-parent-2": "child of parent-2"}
    }
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED]


def test_update_without_completed_documents_still_deletes_the_index(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset = _pipeline_dataset(str(uuid.uuid4()), str(uuid.uuid4()))
    document = _document(dataset, 1, status=IndexingStatus.INDEXING)
    sqlite_session.add_all([dataset, document, _segment(document, 1, "chunk-being-indexed", enabled=True)])
    sqlite_session.commit()
    vector_store.collections[dataset.id] = {"stale-node": "embedded with the previous model"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.UPDATE.value)

    assert vector_store.collections == {}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.INDEXING]


def test_remove_leaves_the_index_and_document_statuses_alone(
    sqlite_session: Session, vector_store: InMemoryVectorStore
) -> None:
    dataset, _ = _persist_pipeline_dataset(sqlite_session)
    vector_store.collections[dataset.id] = {"document-1-chunk-1": "already embedded"}

    deal_dataset_index_update_task(dataset.id, DatasetIndexAction.REMOVE.value)

    assert vector_store.collections == {dataset.id: {"document-1-chunk-1": "already embedded"}}
    assert _indexing_statuses(sqlite_session, dataset) == [IndexingStatus.COMPLETED] * 3


def test_in_memory_vector_store_opens_a_collection_in_the_callers_transaction(
    sqlite_session: Session, sqlite_engine: Engine
) -> None:
    dataset = _pipeline_dataset(str(uuid.uuid4()), str(uuid.uuid4()))
    sqlite_session.add(dataset)
    sqlite_session.commit()
    connections_before_opening: list[int] = []
    store = InMemoryVectorStore()
    store.on_slow_work = lambda: connections_before_opening.append(_connections_in_use(sqlite_engine))

    store.vector(dataset, session=sqlite_session, vector_type="in-memory")
    connections_after_opening = _connections_in_use(sqlite_engine)
    sqlite_session.rollback()
    store.vector(dataset, session=sqlite_session)

    assert (connections_before_opening, connections_after_opening) == ([0, 1], 1)
    assert dataset.index_struct_dict == {"type": "in-memory", "vector_store": {"class_prefix": dataset.id}}


def test_in_memory_vector_store_writes_by_node_id_and_deletes_one_collection() -> None:
    store = InMemoryVectorStore()
    store.collections = {"dataset-a": {"node-1": "a"}, "dataset-b": {"node-2": "b"}}
    stored_before_each_call: list[int] = []
    store.on_slow_work = lambda: stored_before_each_call.append(len(store.collections["dataset-a"]))
    vector = InMemoryVector(store, "dataset-a")

    vector.create([])
    vector.create([IndexDocument(page_content="c", metadata={"doc_id": "node-3"})])
    with pytest.raises(ValueError, match="node-1"):
        vector.create([IndexDocument(page_content="again", metadata={"doc_id": "node-1"})])
    vector.create_multimodal([], upload_file_keys={})
    vector.create_multimodal(
        [AttachmentDocument(page_content=name, metadata={"doc_id": name}) for name in ("image", "deleted-image")],
        upload_file_keys={"image": "images/diagram.png"},
    )

    assert store.collections["dataset-a"] == {"node-1": "a", "node-3": "c", "image": "images/diagram.png"}
    vector.delete()
    assert store.collections == {"dataset-b": {"node-2": "b"}}
    assert stored_before_each_call == [1, 2, 2, 3]
