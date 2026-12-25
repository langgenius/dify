"""Exercise both serialized dataset change deliveries with committed multi-document inputs."""

from unittest.mock import patch

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.application_services.datasets import build_dataset_repository
from models.dataset import (
    Dataset,
    DatasetCollectionBinding,
    DatasetKeywordTable,
    Document,
    DocumentSegment,
)
from models.enums import IndexingStatus, SegmentStatus
from services.knowledge.datasets.contracts import (
    DatasetIndexAction,
    DatasetUpdateMutation,
    PreparedRagPipelineDatasetSettings,
    PreparedRagPipelineDatasetUpdate,
    RagPipelineDatasetSettings,
)
from services.knowledge.entities.document import Document as Chunk
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.indexing.dataset_update import DatasetIndexBusyError
from tasks.deal_dataset_index_update_task import deal_dataset_index_update_task
from tasks.deal_dataset_vector_index_task import deal_dataset_vector_index_task
from tests.helpers.unit.model_factories import make_dataset, make_document

pytestmark = pytest.mark.usefixtures("worker_application_services")


@pytest.fixture
def index_contents() -> dict[str | None, set[str]]:
    return {}


@pytest.fixture
def index_events(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, index_contents: dict[str | None, set[str]]
) -> list[tuple[str, str | None, int]]:
    events: list[tuple[str, str | None, int]] = []
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    class Vector:
        initial_index_struct: str | None = None

        def __init__(
            self,
            dataset: IndexDataset,
            _attributes: object = None,
            *,
            collection_name: str | None = None,
            **_kwargs: object,
        ) -> None:
            assert isinstance(dataset, IndexDataset)
            assert dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY
            self.collection = collection_name

        def delete(self) -> None:
            index_contents.setdefault(self.collection, set()).clear()
            events.append(("delete", self.collection, pool.checkedout()))

        def create(self, chunks: list[Chunk]) -> None:
            stored = index_contents.setdefault(self.collection, set())
            for chunk in chunks:
                node_id = chunk.metadata["doc_id"]
                if node_id in stored:
                    raise ValueError(f"duplicate key {node_id}")
                stored.add(node_id)
            events.append((chunks[0].metadata["doc_id"], self.collection, pool.checkedout()))

    monkeypatch.setattr("extensions.application_services.knowledge.Vector", Vector)
    return events


def _seed(session: Session, technique: IndexTechniqueType) -> Dataset:
    """Two completed documents share a dataset and have independent, enabled nodes."""
    dataset = make_dataset(indexing_technique=technique, index_struct='{"type":"qdrant"}')
    session.add(dataset)
    if technique == IndexTechniqueType.ECONOMY:
        session.add(DatasetKeywordTable(dataset_id=dataset.id, keyword_table='{"__data__":{"table":{}}}'))
    else:
        binding = DatasetCollectionBinding(
            provider_name="provider", model_name="old", collection_name="old-collection", type="dataset"
        )
        session.add(binding)
        dataset.collection_binding_id = binding.id
        dataset.embedding_model_provider = "provider"
        dataset.embedding_model = "old"
    for i in (1, 2):
        doc = make_document(document_id=f"doc-{i}", position=i, doc_form=IndexStructureType.PARAGRAPH_INDEX)
        doc.indexing_status = IndexingStatus.COMPLETED
        session.add_all(
            [
                doc,
                DocumentSegment(
                    tenant_id=dataset.tenant_id,
                    dataset_id=dataset.id,
                    document_id=doc.id,
                    position=1,
                    content=f"word-{i}",
                    index_node_id=f"node-{i}",
                    status=SegmentStatus.COMPLETED,
                    created_by=doc.created_by,
                    word_count=1,
                    tokens=1,
                ),
            ]
        )
    session.commit()
    return dataset


@pytest.mark.parametrize("action", list(DatasetIndexAction))
@pytest.mark.parametrize("pipeline", [False, True])
def test_committed_change_preserves_worker_action_scope(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    index_events: list[tuple[str, str | None, int]],
    action: DatasetIndexAction,
    pipeline: bool,
) -> None:
    """Round-trip both Celery arguments and check the collection scope and database connection usage."""
    dataset = _seed(
        sqlite_session,
        IndexTechniqueType.ECONOMY if action is DatasetIndexAction.ADD else IndexTechniqueType.HIGH_QUALITY,
    )
    store = build_dataset_repository(sqlite_session_factory)
    ref = DatasetRef(dataset.tenant_id, dataset.id)
    expected = store.get_update_snapshot(ref)
    assert expected is not None
    remove = action is DatasetIndexAction.REMOVE
    mode = IndexTechniqueType.ECONOMY if remove else IndexTechniqueType.HIGH_QUALITY
    provider = None if remove else "provider"
    model = None if remove else "new"
    task = deal_dataset_index_update_task if pipeline else deal_dataset_vector_index_task
    with (
        patch.object(task, "delay") as publish,
        patch("tasks.regenerate_summary_index_task.regenerate_summary_index_task.delay"),
    ):
        if pipeline:
            settings = RagPipelineDatasetSettings(IndexStructureType.PARAGRAPH_INDEX, mode, provider, model, 5, {})
            prepared = PreparedRagPipelineDatasetSettings(settings, provider, model, False, action)
            with sqlite_session_factory.begin() as session:
                assert store.stage_rag_pipeline_dataset_settings(
                    session,
                    change=PreparedRagPipelineDatasetUpdate(
                        dataset.tenant_id, dataset.id, dataset.created_by, expected, prepared
                    ),
                )
                publish.assert_not_called()
        else:
            permissions = store.get_permission_change_snapshot(ref, actor_id=dataset.created_by)
            assert permissions is not None
            values: dict[str, object] = {
                "indexing_technique": mode,
                "embedding_model_provider": provider,
                "embedding_model": model,
            }
            if remove:
                values["collection_binding_id"] = None
            assert store.update_dataset(
                DatasetUpdateMutation(
                    dataset.tenant_id,
                    dataset.id,
                    dataset.created_by,
                    expected,
                    permissions,
                    values,
                    index_action=action,
                )
            )
        publish.assert_called_once_with(dataset.id, action.value)
        task.run(*publish.call_args.args)

    sqlite_session.expire_all()
    assert list(sqlite_session.scalars(select(Document.indexing_status))) == [IndexingStatus.COMPLETED] * 2
    if remove or (pipeline and action is DatasetIndexAction.ADD):
        assert index_events == []
    else:
        new = sqlite_session.get_one(DatasetCollectionBinding, dataset.collection_binding_id).collection_name
        cleanup = [("delete", new, 0)] if action is DatasetIndexAction.UPDATE else []
        assert index_events == [*cleanup, ("node-1", new, 0), ("node-2", new, 0)]


@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize(("enabled", "archived"), [(False, False), (True, True)], ids=["disabled", "archived"])
def test_update_resets_an_idle_collection_before_documents_can_return(
    sqlite_session: Session,
    index_events: list[tuple[str, str | None, int]],
    index_contents: dict[str | None, set[str]],
    pipeline: bool,
    enabled: bool,
    archived: bool,
) -> None:
    """Inactive documents cannot keep an old model's fixed-dimension collection alive."""
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    dataset.index_struct = '{"type":"pgvector","vector_store":{"class_prefix":"fixed"}}'
    dataset.embedding_model = "new-model"
    for document in sqlite_session.scalars(select(Document)):
        document.enabled = enabled
        document.archived = archived
    sqlite_session.commit()
    index_contents[None] = {"old-node"}

    task = deal_dataset_index_update_task if pipeline else deal_dataset_vector_index_task
    task.run(dataset.id, "update")

    assert index_events == [("delete", None, 0)]
    assert not index_contents[None]
    assert list(sqlite_session.scalars(select(Document.indexing_status))) == [IndexingStatus.COMPLETED] * 2


@pytest.mark.parametrize("pipeline", [False, True])
def test_update_does_not_clear_another_workers_in_progress_batch(
    sqlite_session: Session,
    index_events: list[tuple[str, str | None, int]],
    index_contents: dict[str | None, set[str]],
    pipeline: bool,
) -> None:
    """A duplicate delivery cannot clear vectors published by the worker that claimed the batch."""
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    dataset.index_struct = '{"type":"weaviate"}'
    for document in sqlite_session.scalars(select(Document)):
        document.indexing_status = IndexingStatus.INDEXING
    sqlite_session.commit()
    index_contents[None] = {"node-1"}

    task = deal_dataset_index_update_task if pipeline else deal_dataset_vector_index_task
    with pytest.raises(DatasetIndexBusyError):
        task.run(dataset.id, "update")

    assert index_events == []
    assert index_contents[None] == {"node-1"}
    assert list(sqlite_session.scalars(select(Document.indexing_status))) == [IndexingStatus.INDEXING] * 2


def test_pipeline_upgrade_cleans_once_before_both_documents(
    sqlite_session: Session, index_events: list[tuple[str, str | None, int]], index_contents: dict[str | None, set[str]]
) -> None:
    dataset = _seed(sqlite_session, IndexTechniqueType.ECONOMY)
    dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
    dataset.index_struct = '{"type":"weaviate"}'
    sqlite_session.commit()
    deal_dataset_index_update_task.run(dataset.id, "upgrade")
    assert index_events == [("delete", None, 0), ("node-1", None, 0), ("node-2", None, 0)]
    assert index_contents[None] == {"node-1", "node-2"}


@pytest.mark.parametrize("pipeline", [False, True])
def test_update_commits_batch_before_cleanup_and_records_each_result(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], pipeline: bool
) -> None:
    """Both existing workers commit INDEXING before cleanup and continue after individual load failures."""
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    events: list[str] = []
    observed: list[list[str]] = []

    def clean(*_args: object, **_kwargs: object) -> None:
        with sqlite_session_factory() as session:
            observed.append(list(session.scalars(select(Document.indexing_status))))
        events.append("clean")

    def load(_dataset: IndexDataset, chunks: list[Chunk], **_kwargs: object) -> None:
        events.append(chunks[0].metadata["document_id"])
        if len(events) == 2:
            raise RuntimeError("provider failure")

    task = deal_dataset_index_update_task if pipeline else deal_dataset_vector_index_task
    with patch("services.knowledge.indexing.adapters.index_processor.IndexProcessorFactory") as factory:
        processor = factory.return_value.init_index_processor.return_value
        processor.clean.side_effect = clean
        processor.load.side_effect = load
        task.run(dataset.id, "update")

    assert observed == [[IndexingStatus.INDEXING, IndexingStatus.INDEXING]]
    assert events[0] == "clean"
    assert sorted(events[1:]) == ["doc-1", "doc-2"]
    sqlite_session.expire_all()
    failed = sqlite_session.get_one(Document, events[1])
    assert failed.indexing_status == IndexingStatus.ERROR
    assert failed.error == "provider failure"
    assert sqlite_session.get_one(Document, events[2]).indexing_status == IndexingStatus.COMPLETED


@pytest.mark.parametrize("pipeline", [False, True])
def test_update_marks_only_claimed_documents_failed_on_cleanup_error(sqlite_session: Session, pipeline: bool) -> None:
    """Provider failure must leave the claimed batch retryable without touching another worker's document."""
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    other = make_document(document_id="in-progress", position=3)
    other.indexing_status = IndexingStatus.INDEXING
    sqlite_session.add(other)
    sqlite_session.commit()
    task = deal_dataset_index_update_task if pipeline else deal_dataset_vector_index_task
    with patch("services.knowledge.indexing.adapters.index_processor.IndexProcessorFactory") as factory:
        processor = factory.return_value.init_index_processor.return_value
        with pytest.raises(DatasetIndexBusyError):
            task.run(dataset.id, "update")
        processor.clean.assert_not_called()
        sqlite_session.expire_all()
        assert sqlite_session.get_one(Document, "doc-1").indexing_status == IndexingStatus.COMPLETED
        other.enabled = False
        sqlite_session.commit()
        processor.clean.side_effect = RuntimeError("provider failure")
        task.run(dataset.id, "update")
    processor.clean.assert_called_once()
    processor.load.assert_not_called()
    sqlite_session.expire_all()
    for document_id in ("doc-1", "doc-2"):
        document = sqlite_session.get_one(Document, document_id)
        assert document.indexing_status == IndexingStatus.ERROR
        assert document.error == "provider failure"
    assert other.indexing_status == IndexingStatus.INDEXING


def test_invalid_processor_does_not_start_the_batch(sqlite_session: Session) -> None:
    """Processor selection errors precede status changes in both existing workers."""
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    with patch(
        "services.knowledge.indexing.adapters.index_processor.IndexProcessorFactory", side_effect=ValueError("form")
    ) as factory:
        deal_dataset_vector_index_task.run(dataset.id, "update")
    factory.assert_called_once()
    assert list(sqlite_session.scalars(select(Document.indexing_status))) == [IndexingStatus.COMPLETED] * 2


def test_add_indexes_completed_documents_without_claiming_another_writer(
    sqlite_session: Session, index_events: list[tuple[str, str | None, int]]
) -> None:
    dataset = _seed(sqlite_session, IndexTechniqueType.HIGH_QUALITY)
    sqlite_session.get_one(Document, "doc-2").indexing_status = IndexingStatus.INDEXING
    sqlite_session.commit()

    deal_dataset_vector_index_task.run(dataset.id, "add")

    sqlite_session.expire_all()
    assert index_events == [("node-1", "old-collection", 0)]
    assert sqlite_session.get_one(Document, "doc-1").indexing_status == IndexingStatus.COMPLETED
    assert sqlite_session.get_one(Document, "doc-2").indexing_status == IndexingStatus.INDEXING
