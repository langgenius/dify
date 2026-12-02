"""Document cleanup keeps SQL transactions closed during external index deletion."""

import json
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import delete, event
from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.workflow.file_reference import build_file_reference
from models.dataset import ChildChunk, Dataset, DatasetKeywordTable, Document, DocumentSegment, DocumentSegmentSummary
from models.enums import DataSourceType, DocumentCreatedFrom
from models.model import UploadFile
from services.dataset_knowledge_fs_upgrade_file_lease import delete_unreferenced_uploads_in_session
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters import cleanup
from services.knowledge.summaries import adapters as summaries
from tasks.batch_clean_document_task import batch_clean_document_task
from tasks.clean_document_task import clean_document_task
from tasks.clean_notion_document_task import clean_notion_document_task
from tests.helpers.unit.model_factories import make_dataset, make_document, make_upload_file


@pytest.fixture
def graph(sqlite_session: Session) -> tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk]:
    dataset = Dataset(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Dataset",
        created_by="admin",
        indexing_technique="high_quality",
        index_struct='{"type":"pgvector"}',
    )
    document = Document(
        id=str(uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.NOTION_IMPORT,
        batch="batch",
        name="Document",
        created_from=DocumentCreatedFrom.WEB,
        created_by="admin",
        doc_form=IndexStructureType("text_model"),
    )
    segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="Text",
        word_count=1,
        tokens=1,
        created_by="admin",
        index_node_id="body-node",
    )
    summary = DocumentSegmentSummary(
        dataset_id=dataset.id,
        document_id=document.id,
        chunk_id=segment.id,
        summary_content="Summary",
        summary_index_node_id="summary-node",
    )
    child = ChildChunk(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        segment_id=segment.id,
        position=1,
        content="Child",
        word_count=1,
        index_node_id="child-node",
        created_by="admin",
        index_node_hash="child-hash",
    )
    sqlite_session.add_all([dataset, document, segment, summary, child])
    sqlite_session.commit()
    return dataset, document, segment, summary, child


@pytest.fixture
def vector(monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]) -> MagicMock:
    sessions: list[Session] = []

    def new_session() -> Session:
        session = sqlite_session_factory()
        sessions.append(session)
        return session

    def assert_closed(_node_ids: list[str]) -> None:
        assert sessions
        assert all(not session.in_transaction() for session in sessions)

    backend = MagicMock()
    backend.delete_by_ids.side_effect = assert_closed
    monkeypatch.setattr(cleanup, "Vector", MagicMock(return_value=backend))
    monkeypatch.setattr("core.db.session_factory.session_factory.create_session", new_session)
    return backend


@pytest.mark.parametrize("task_kind", ["single", "batch", "notion"])
@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
def test_tasks_delete_summary_and_body_indexes_without_an_open_transaction(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    vector: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    task_kind: str,
    doc_form: IndexStructureType,
) -> None:
    dataset, document, segment, summary, child = graph
    document.doc_form = doc_form
    dataset.chunk_structure = doc_form
    ids = (dataset.id, document.id, segment.id, summary.id, child.id)
    sqlite_session.delete(document)
    sqlite_session.commit()
    monkeypatch.setattr("tasks.clean_document_task.schedule_billing_vector_space_refresh", lambda _tenant_id: None)

    if task_kind == "single":
        clean_document_task(ids[1], ids[0], doc_form, None)
    elif task_kind == "batch":
        batch_clean_document_task([ids[1]], ids[0], doc_form, [])
    else:
        clean_notion_document_task([ids[1]], ids[0])

    vector.delete_by_ids.assert_called_once_with(
        ["summary-node", "child-node" if doc_form == IndexStructureType.PARENT_CHILD_INDEX else "body-node"]
    )
    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegmentSummary, ids[3]) is None
    assert sqlite_session.get(ChildChunk, ids[4]) is None
    assert sqlite_session.get(DocumentSegment, ids[2]) is None


@pytest.mark.parametrize("created_from", [DocumentCreatedFrom.RAG_PIPELINE, DocumentCreatedFrom.WEB])
def test_interrupted_pipeline_replacement_keeps_upload_until_new_references_commit(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    created_from: DocumentCreatedFrom,
) -> None:
    dataset, document, segment, _, _ = graph
    document.created_from = created_from
    upload = make_upload_file(tenant_id=dataset.tenant_id, key="reused-file")
    file_id = upload.id
    content = f"![image](/files/{file_id}/image-preview)"
    segment.content = content
    sqlite_session.add(upload)
    sqlite_session.commit()
    ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id)
    deleted: list[str] = []
    monkeypatch.setattr(cleanup, "delete_index_entries", lambda *_, **_kwargs: None)
    monkeypatch.setattr("services.file_adapters.storage.delete", deleted.append)

    with (
        pytest.raises(RuntimeError, match="index interrupted"),
        cleanup.replace_pipeline_document_indexes(ref, sqlite_session_factory, None),
    ):
        raise RuntimeError("index interrupted")

    with sqlite_session_factory() as session:
        assert session.get_one(Document, document.id).pipeline_upload_cleanup_ids == {"replacement": [file_id]}
        assert session.get(UploadFile, file_id) is not None
    # A separately queued file cleanup must respect the reference held by the failed replacement.
    with sqlite_session_factory.begin() as session:
        delete_unreferenced_uploads_in_session(session, tenant_id=dataset.tenant_id, file_ids=[file_id])
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, file_id) is not None
    with cleanup.replace_pipeline_document_indexes(ref, sqlite_session_factory, None):
        with sqlite_session_factory.begin() as session:
            session.add(
                DocumentSegment(
                    tenant_id=dataset.tenant_id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=1,
                    content=content,
                    word_count=1,
                    tokens=1,
                    created_by=document.created_by,
                )
            )
    with sqlite_session_factory() as session:
        assert not session.get_one(Document, document.id).pipeline_upload_cleanup_ids
        assert session.get(UploadFile, file_id) is not None
    assert deleted == []


@pytest.mark.parametrize("new_record", [False, True])
def test_replacement_preserves_concurrently_published_summary_for_retry(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    new_record: bool,
) -> None:
    dataset, document, _, summary, _ = graph
    summary_id = summary.id
    removed: list[str] = []

    def publish_during_delete(_dataset: Dataset, *, vector_node_ids: list[str], **_kwargs: object) -> None:
        removed.extend(vector_node_ids)
        nonlocal summary_id
        with sqlite_session_factory.begin() as session:
            if new_record:
                published = DocumentSegmentSummary(
                    dataset_id=dataset.id,
                    document_id=document.id,
                    chunk_id=summary.chunk_id,
                    summary_content="New summary",
                    summary_index_node_id="new-summary-node",
                )
                session.add(published)
                summary_id = published.id
            else:
                session.get_one(DocumentSegmentSummary, summary_id).summary_index_node_id = "new-summary-node"

    monkeypatch.setattr(cleanup, "delete_index_entries", publish_during_delete)
    kwargs = {
        "dataset_id": dataset.id,
        "document_ids": [document.id],
        "doc_form": document.doc_form,
        "new_session": sqlite_session_factory,
    }
    with pytest.raises(DatasetConcurrentUpdateError):
        cleanup.clean_document_indexes(**kwargs)
    assert "summary-node" in removed
    with sqlite_session_factory() as session:
        assert session.get_one(DocumentSegmentSummary, summary_id).summary_index_node_id == "new-summary-node"
    monkeypatch.setattr(
        cleanup, "delete_index_entries", lambda _dataset, *, vector_node_ids, **_: removed.extend(vector_node_ids)
    )
    cleanup.clean_document_indexes(**kwargs)
    assert "new-summary-node" in removed
    with sqlite_session_factory() as session:
        assert session.get(DocumentSegmentSummary, summary_id) is None


def test_cleanup_infers_tenant_after_dataset_and_document_are_deleted(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset, document, segment, summary, child = graph
    upload = make_upload_file(tenant_id=dataset.tenant_id, key="uploads/orphaned-image")
    segment.content = f"![image](/files/{upload.id}/image-preview)"
    sqlite_session.add(upload)
    sqlite_session.commit()
    ids = (dataset.id, document.id, segment.id, summary.id, child.id, upload.id)

    sqlite_session.execute(delete(Document).where(Document.id == document.id))
    sqlite_session.execute(delete(Dataset).where(Dataset.id == dataset.id))
    sqlite_session.commit()

    deleted_keys: list[str] = []
    monkeypatch.setattr("services.file_adapters.storage.delete", deleted_keys.append)

    clean_document_task(ids[1], ids[0], "text_model", ids[5])

    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegment, ids[2]) is None
    assert sqlite_session.get(DocumentSegmentSummary, ids[3]) is None
    assert sqlite_session.get(ChildChunk, ids[4]) is None
    assert sqlite_session.get(UploadFile, ids[5]) is None
    assert deleted_keys == ["uploads/orphaned-image"]


@pytest.mark.parametrize("kind", ["single", "batch", "notion", "dataset"])
@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("reference_kind", ["markdown", "canonical"])
def test_cleanup_reclaims_child_only_files_after_vector_cleanup(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    vector: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    shared: bool,
    reference_kind: str,
) -> None:
    import tasks.clean_dataset_task as dataset_task

    dataset, document, _, _, child = graph
    upload_key = "uploads/child-only"
    upload = make_upload_file(tenant_id=dataset.tenant_id, key=upload_key)
    image = (
        f"![child](/files/{upload.id}/image-preview)"
        if reference_kind == "markdown"
        else build_file_reference(record_id=upload.id)
    )
    child.content = image
    document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
    dataset.chunk_structure = IndexStructureType.PARENT_CHILD_INDEX
    sqlite_session.add(upload)
    if shared:
        other_dataset = make_dataset(dataset_id=str(uuid4()), tenant_id=dataset.tenant_id)
        other_document = make_document(
            document_id=str(uuid4()), dataset_id=other_dataset.id, tenant_id=dataset.tenant_id
        )
        other_segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=other_dataset.id,
            document_id=other_document.id,
            position=1,
            content=image,
            word_count=1,
            tokens=1,
            created_by="admin",
        )
        sqlite_session.add_all([other_dataset, other_document, other_segment])
    sqlite_session.commit()
    dataset_id, tenant_id, document_id, child_id, file_id = (
        dataset.id,
        dataset.tenant_id,
        document.id,
        child.id,
        upload.id,
    )
    deleted: list[str] = []
    monkeypatch.setattr("services.file_adapters.storage.delete", deleted.append)
    monkeypatch.setattr("tasks.clean_document_task.schedule_billing_vector_space_refresh", lambda _tenant_id: None)
    monkeypatch.setattr(dataset_task, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)
    monkeypatch.setattr(dataset_task, "cleanup_dataset_crawl_cache", lambda *_args: None)
    monkeypatch.setattr(
        "core.rag.index_processor.processor.parent_child_index_processor.Vector",
        lambda *_args, **_kwargs: vector,
    )

    if kind == "dataset":
        sqlite_session.delete(dataset)
        sqlite_session.commit()
        dataset_task.clean_dataset_task.run(
            dataset_id,
            tenant_id,
            "high_quality",
            '{"type":"pgvector"}',
            None,
            IndexStructureType.PARENT_CHILD_INDEX,
        )
    elif kind == "notion":
        clean_notion_document_task.run([document_id], dataset_id)
    else:
        sqlite_session.delete(document)
        sqlite_session.commit()
        if kind == "single":
            clean_document_task.run(document_id, dataset_id, IndexStructureType.PARENT_CHILD_INDEX, None)
        else:
            batch_clean_document_task.run([document_id], dataset_id, IndexStructureType.PARENT_CHILD_INDEX, [])

    sqlite_session.expire_all()
    assert sqlite_session.get(ChildChunk, child_id) is None
    assert sqlite_session.get(Document, document_id) is None
    assert (sqlite_session.get(UploadFile, file_id) is not None) is shared
    assert deleted == ([] if shared else [upload_key])


def test_cleanup_fails_closed_when_fallback_tenant_evidence_conflicts(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
) -> None:
    dataset, document, segment, _, _ = graph
    conflicting_upload = make_upload_file(tenant_id=str(uuid4()), key="uploads/wrong-tenant")
    sqlite_session.add(conflicting_upload)
    sqlite_session.execute(delete(Document).where(Document.id == document.id))
    sqlite_session.execute(delete(Dataset).where(Dataset.id == dataset.id))
    sqlite_session.commit()

    with pytest.raises(ValueError, match="ownership is ambiguous"):
        clean_document_task(document.id, dataset.id, "text_model", conflicting_upload.id)

    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegment, segment.id) is not None
    assert sqlite_session.get(UploadFile, conflicting_upload.id) is not None


def test_failed_vector_cleanup_preserves_records_for_retry(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    vector: MagicMock,
) -> None:
    dataset, document, _, summary, child = graph
    vector.delete_by_ids.side_effect = RuntimeError("unavailable")
    with pytest.raises(RuntimeError, match="unavailable"):
        cleanup.clean_document_indexes(
            dataset_id=dataset.id, document_ids=[document.id], doc_form="text_model", new_session=sqlite_session_factory
        )
    assert sqlite_session.get(DocumentSegmentSummary, summary.id) is not None
    assert sqlite_session.get(ChildChunk, child.id) is not None


def test_parent_child_cleanup_refreshes_billing_before_relational_commit_failure_and_retry(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    vector: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tasks.clean_document_task as task_module

    dataset, document, segment, summary, child = graph
    upload = make_upload_file(tenant_id=dataset.tenant_id, key="uploads/removed-image")
    child.content = f"![image](/files/{upload.id}/image-preview)"
    sqlite_session.add(upload)
    ids = (dataset.id, dataset.tenant_id, document.id, segment.id, summary.id, child.id, upload.id)
    sqlite_session.delete(document)
    sqlite_session.commit()

    events: list[str] = []

    def fail_relational_commit(session: Session) -> None:
        if "refresh" in events and not session.in_nested_transaction():
            raise RuntimeError("database unavailable")

    monkeypatch.setattr("services.file_adapters.storage.delete", lambda _key: events.append("delete"))
    monkeypatch.setattr(
        task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: events.append("refresh")
    )

    def clean() -> None:
        task_module._clean_documents(
            document_ids=(ids[2],),
            dataset_id=ids[0],
            doc_form=IndexStructureType.PARENT_CHILD_INDEX,
            file_ids=(),
        )

    event.listen(sqlite_session_factory.class_, "before_commit", fail_relational_commit)
    try:
        with pytest.raises(RuntimeError, match="database unavailable"):
            clean()
    finally:
        event.remove(sqlite_session_factory.class_, "before_commit", fail_relational_commit)

    assert events == ["refresh"]
    vector.delete_by_ids.assert_called_once_with(["summary-node", "child-node"])
    with sqlite_session_factory() as session:
        assert session.get(DocumentSegmentSummary, ids[4]) is None
        assert session.get(ChildChunk, ids[5]) is not None
        assert session.get(DocumentSegment, ids[3]) is not None
        assert session.get(UploadFile, ids[6]) is not None

    clean()

    assert events == ["refresh", "refresh", "delete"]
    assert vector.delete_by_ids.call_args_list[1].args[0] == ["child-node"]
    assert vector.delete_by_ids.call_count == 2
    with sqlite_session_factory() as session:
        assert session.get(DocumentSegment, ids[3]) is None
        assert session.get(UploadFile, ids[6]) is None


@pytest.mark.parametrize("task_kind", ["single", "batch", "notion"])
def test_cleanup_retries_summaries_after_segments_have_been_deleted(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    vector: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    task_kind: str,
) -> None:
    dataset, document, segment, summary, _ = graph
    summary_id = summary.id
    sqlite_session.delete(segment)
    sqlite_session.commit()
    monkeypatch.setattr("tasks.clean_document_task.schedule_billing_vector_space_refresh", lambda _tenant_id: None)
    if task_kind == "single":
        clean_document_task(document.id, dataset.id, "text_model", None)
    elif task_kind == "batch":
        batch_clean_document_task([document.id], dataset.id, "text_model", [])
    else:
        clean_notion_document_task([document.id], dataset.id)
    vector.delete_by_ids.assert_called_once_with(["summary-node"])
    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None


def test_cleanup_keeps_other_documents_and_datasets(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset, document, _, summary, _ = graph
    summary_id = summary.id
    retained = [
        DocumentSegmentSummary(
            dataset_id=owner_dataset,
            document_id=owner_document,
            chunk_id=str(uuid4()),
            summary_content="Retained",
            summary_index_node_id=f"retained-{index}",
        )
        for index, (owner_dataset, owner_document) in enumerate(
            [
                (dataset.id, str(uuid4())),
                (str(uuid4()), document.id),
            ]
        )
    ]
    sqlite_session.add_all(retained)
    sqlite_session.commit()
    backend = MagicMock()
    monkeypatch.setattr(cleanup, "Vector", MagicMock(return_value=backend))
    cleanup.clean_document_indexes(
        dataset_id=dataset.id, document_ids=[document.id], doc_form="text_model", new_session=sqlite_session_factory
    )
    backend.delete_by_ids.assert_called_once_with(["summary-node", "body-node"])
    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None
    for record in retained:
        assert sqlite_session.get(DocumentSegmentSummary, record.id) is not None


def test_economy_cleanup_preserves_unrelated_keyword_entries(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, document, _, summary, _ = graph
    summary_id = summary.id
    dataset.indexing_technique = IndexTechniqueType.ECONOMY
    keyword_table = DatasetKeywordTable(
        dataset_id=dataset.id,
        keyword_table=json.dumps({"__data__": {"table": {"term": ["body-node", "unrelated-node"]}}}),
    )
    sqlite_session.add(keyword_table)
    sqlite_session.commit()
    cleanup.clean_document_indexes(
        dataset_id=dataset.id, document_ids=[document.id], doc_form="text_model", new_session=sqlite_session_factory
    )
    sqlite_session.refresh(keyword_table)
    assert json.loads(keyword_table.keyword_table)["__data__"]["table"] == {"term": ["unrelated-node"]}
    sqlite_session.expire_all()
    assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None


def test_legacy_summary_delete_does_not_commit_callers_transaction(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset, _, segment, summary, _ = graph
    dataset_id, summary_id = dataset.id, summary.id
    monkeypatch.setattr(summaries, "Vector", MagicMock())

    def rollback_delete() -> None:
        with sqlite_session.begin():
            dataset.name = "Uncommitted name"
            summaries.SummaryIndexAdapter.delete_summaries_for_segments(dataset, [segment.id], session=sqlite_session)
            assert sqlite_session.in_transaction()
            assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None
            raise RuntimeError("rollback caller")

    with pytest.raises(RuntimeError, match="rollback caller"):
        rollback_delete()
    assert sqlite_session.get(DocumentSegmentSummary, summary_id) is not None
    stored_dataset = sqlite_session.get(Dataset, dataset_id)
    assert stored_dataset is not None
    assert stored_dataset.name == "Dataset"


def test_empty_document_selection_does_not_clear_the_dataset_index(
    graph: tuple[Dataset, Document, DocumentSegment, DocumentSegmentSummary, ChildChunk],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    vector: MagicMock,
) -> None:
    dataset, _, segment, summary, child = graph
    assert (
        cleanup.clean_document_indexes(
            dataset_id=dataset.id, document_ids=[], doc_form="text_model", new_session=sqlite_session_factory
        )
        is None
    )
    vector.delete_by_ids.assert_not_called()
    assert sqlite_session.get(DocumentSegment, segment.id) is not None
    assert sqlite_session.get(DocumentSegmentSummary, summary.id) is not None
    assert sqlite_session.get(ChildChunk, child.id) is not None
