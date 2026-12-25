from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from sqlalchemy.orm import Session, sessionmaker

from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.application_services.knowledge import build_summary_index_adapter
from models.dataset import Dataset, Document, DocumentSegment, DocumentSegmentSummary
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus, SummaryStatus
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from repositories.knowledge.summary_repository import SQLAlchemySummaryRepository
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from services.knowledge.summaries.application import SummaryIndexService
from services.knowledge.summaries.contracts import SummarySnapshot, SummaryVectorInput, SummaryVectorResult


@dataclass
class _VectorProbe:
    error: Exception | None = None
    writes: list[str] = field(default_factory=list)
    deletes: list[str] = field(default_factory=list)

    def delete(self, node_id: str) -> None:
        self.deletes.append(node_id)

    def count_tokens(self, content: str) -> int:
        return len(content)

    def write(self, command: SummaryVectorInput, result: SummaryVectorResult) -> None:
        del command
        self.writes.append(result.node_id)
        if self.error is not None:
            raise self.error


@dataclass
class _AckLostStore:
    inner: SQLAlchemySummaryRepository

    def completed(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        assert self.inner.completed(command, result) is True
        raise RuntimeError("commit acknowledgement lost")

    def failed(self, command: SummaryVectorInput, error: str) -> bool:
        return self.inner.failed(command, error)

    def is_published(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        return self.inner.is_published(command, result)


@dataclass
class _UncertainPublicationStore:
    failed_called: bool = False

    def completed(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        del command, result
        raise RuntimeError("commit acknowledgement lost")

    def failed(self, command: SummaryVectorInput, error: str) -> bool:
        del command, error
        self.failed_called = True
        return False

    def is_published(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        del command, result
        raise RuntimeError("publication read unavailable")


def _seed_summary(factory: sessionmaker[Session]) -> SummaryVectorInput:
    with factory.begin() as session:
        dataset = Dataset(
            id="dataset-1",
            tenant_id="tenant-1",
            name="Dataset",
            description="",
            provider="vendor",
            data_source_type=DataSourceType.UPLOAD_FILE,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            created_by="account-1",
            chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
        )
        document = Document(
            id="document-1",
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            data_source_info="{}",
            batch="batch-1",
            name="Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by="account-1",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )
        segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=1,
            content="segment",
            word_count=1,
            tokens=1,
            created_by="account-1",
            enabled=True,
            status=SegmentStatus.COMPLETED,
        )
        segment.id = "segment-1"
        summary = DocumentSegmentSummary(
            dataset_id=dataset.id,
            document_id=document.id,
            chunk_id=segment.id,
            summary_content="old summary",
            summary_index_node_id="old-node",
            status=SummaryStatus.GENERATING,
        )
        summary.id = "summary-1"
        session.add_all([dataset, document, segment, summary])
        session.flush()
        snapshot = SummarySnapshot.model_validate(summary)

    return SummaryVectorInput(
        DatasetRef("tenant-1", "dataset-1").document("document-1").segment("segment-1"),
        snapshot,
        "segment",
    )


def _service(
    factory: sessionmaker[Session],
    vectors: _VectorProbe,
    *,
    node_id: str = "fresh-node",
    store: SQLAlchemySummaryRepository | _AckLostStore | _UncertainPublicationStore | None = None,
) -> SummaryIndexService:
    return SummaryIndexService(
        store=store or SQLAlchemySummaryRepository(new_session=factory),
        vectors=vectors,
        new_id=lambda: node_id,
        text_hash=lambda content: f"hash:{content}",
        sleep=lambda _delay: None,
    )


def test_stale_completion_cannot_overwrite_a_newer_edit_and_cleans_only_its_new_node(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        current.summary_content = "new summary"
        current.summary_index_node_id = "new-node"
        current.status = SummaryStatus.COMPLETED

    vectors = _VectorProbe()
    result = _service(sqlite_session_factory, vectors).vectorize(command)

    assert result is None
    assert vectors.writes == ["fresh-node"]
    assert vectors.deletes == ["fresh-node"]
    with sqlite_session_factory() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        assert current.summary_content == "new summary"
        assert current.summary_index_node_id == "new-node"
        assert current.status == SummaryStatus.COMPLETED


def test_stale_failure_does_not_mark_a_newer_summary_as_error(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        current.summary_content = "new summary"
        current.summary_index_node_id = "new-node"
        current.status = SummaryStatus.COMPLETED

    vectors = _VectorProbe(error=ValueError("embedding rejected"))
    result = _service(sqlite_session_factory, vectors).vectorize(command)

    assert result is None
    assert vectors.deletes == ["fresh-node"]
    with sqlite_session_factory() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        assert current.summary_content == "new summary"
        assert current.summary_index_node_id == "new-node"
        assert current.status == SummaryStatus.COMPLETED
        assert current.error is None


def test_completion_after_summary_clear_is_discarded_without_recreating_the_row(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.delete(session.get_one(DocumentSegmentSummary, command.snapshot.id))

    vectors = _VectorProbe()
    result = _service(sqlite_session_factory, vectors).vectorize(command)

    assert result is None
    assert vectors.deletes == ["fresh-node"]
    with sqlite_session_factory() as session:
        assert session.get(DocumentSegmentSummary, command.snapshot.id) is None


def test_current_summary_publishes_new_node_before_retiring_the_previous_node(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    vectors = _VectorProbe()

    result = _service(sqlite_session_factory, vectors).vectorize(command)

    assert result is not None
    assert result.node_id == "fresh-node"
    assert vectors.writes == ["fresh-node"]
    assert vectors.deletes == ["old-node"]
    with sqlite_session_factory() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        assert current.summary_content == command.content
        assert current.summary_index_node_id == "fresh-node"
        assert current.status == SummaryStatus.COMPLETED


def test_lost_completion_ack_keeps_the_node_confirmed_by_the_real_repository(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    repository = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    vectors = _VectorProbe()

    result = _service(
        sqlite_session_factory,
        vectors,
        store=_AckLostStore(repository),
    ).vectorize(command)

    assert result is not None
    assert result.node_id == "fresh-node"
    assert vectors.deletes == ["old-node"]
    with sqlite_session_factory() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        assert current.summary_index_node_id == "fresh-node"
        assert current.status == SummaryStatus.COMPLETED


def test_publication_confirmation_failure_preserves_the_new_node(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    command = _seed_summary(sqlite_session_factory)
    store = _UncertainPublicationStore()
    vectors = _VectorProbe()

    with pytest.raises(RuntimeError, match="commit acknowledgement lost"):
        _service(sqlite_session_factory, vectors, store=store).vectorize(command)

    assert store.failed_called is False
    assert vectors.writes == ["fresh-node"]
    assert vectors.deletes == []


@pytest.mark.parametrize("succeeds", [True, False])
def test_generation_cannot_overwrite_a_concurrent_edit(
    succeeds: bool,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = _seed_summary(sqlite_session_factory)

    def fail_after_new_edit(
        segment: DocumentSegment,
        dataset: Dataset,
        summary_index_setting: object,
    ) -> tuple[str, object]:
        del segment, dataset, summary_index_setting
        with sqlite_session_factory.begin() as edit_session:
            current = edit_session.get_one(DocumentSegmentSummary, command.snapshot.id)
            current.summary_content = "newer generated edit"
            current.summary_index_node_id = "newer-node"
            current.status = SummaryStatus.COMPLETED
            current.error = None
        if succeeds:
            return "stale generated text", None
        raise ValueError("model rejected request")

    monkeypatch.setattr(SummaryIndexAdapter, "generate_summary_for_segment", staticmethod(fail_after_new_edit))

    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, command.ref.document.dataset.dataset_id)
        segment = session.get_one(DocumentSegment, command.ref.segment_id)
        adapter = build_summary_index_adapter(sqlite_session_factory)
        if succeeds:
            assert adapter.generate_and_vectorize_summary(segment, dataset, {"enable": True}) is None
        else:
            with pytest.raises(ValueError, match="model rejected request"):
                adapter.generate_and_vectorize_summary(segment, dataset, {"enable": True})

    with sqlite_session_factory() as session:
        current = session.get_one(DocumentSegmentSummary, command.snapshot.id)
        assert current.summary_content == "newer generated edit"
        assert current.summary_index_node_id == "newer-node"
        assert current.status == SummaryStatus.COMPLETED
        assert current.error is None


@pytest.mark.parametrize("stage", ["before", "during"])
def test_segment_edit_invalidates_generation(sqlite_session_factory: sessionmaker[Session], stage: str) -> None:
    seed = _seed_summary(sqlite_session_factory)
    store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    [(segment, snapshot)] = store.prepare_batch(seed.ref.document, None)
    command = None
    if stage == "during":
        command = store.begin_generation(seed.ref, segment_content=segment.content, expected=snapshot)
        assert command is not None
    with sqlite_session_factory.begin() as session:
        session.get_one(DocumentSegment, seed.ref.segment_id).content = "new source text"
    if stage == "before":
        assert store.begin_generation(seed.ref, segment_content=segment.content, expected=snapshot) is None
    else:
        assert command is not None
        assert store.save_generated(command, "stale result") is None
    with sqlite_session_factory() as session:
        assert session.get_one(DocumentSegmentSummary, seed.snapshot.id).summary_content == "old summary"


def test_recreated_summary_rejects_old_regeneration(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    seed = _seed_summary(sqlite_session_factory)
    store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    edits = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    edits.save_summary(seed.ref, None)
    edits.save_summary(seed.ref, "new manual edit")
    [(segment, old)] = store.regeneration_inputs(seed.ref.document.dataset, vectors_only=False)
    edits.save_summary(seed.ref, None)
    new = edits.save_summary(seed.ref, "new manual edit")
    assert new is not None
    assert new.id != old.snapshot.id
    assert edits.save_summary(seed.ref, "old summary", expected=old.snapshot) is None
    assert store.begin_generation(seed.ref, segment_content=segment.content, expected=old.snapshot) is None
    with sqlite_session_factory() as session:
        assert session.get_one(DocumentSegmentSummary, new.id).summary_content == "new manual edit"


@pytest.mark.parametrize("change", ["disable", "segment", "document", "archive"])
def test_stale_enable_reclaims_unpublished_vector(sqlite_session_factory: sessionmaker[Session], change: str) -> None:
    seed = _seed_summary(sqlite_session_factory)
    store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    ref = seed.ref.document.dataset
    store.disable(ref, None, disabled_by="editor")
    [disabled] = store.disabled(ref, None)
    if change == "disable":
        store.disable(ref, None, disabled_by="editor")
    else:
        with sqlite_session_factory.begin() as session:
            document = session.get_one(Document, seed.ref.document.document_id)
            if change == "segment":
                session.get_one(DocumentSegment, seed.ref.segment_id).enabled = False
            elif change == "document":
                document.enabled = False
            else:
                document.archived = True
    vectors = _VectorProbe()
    assert _service(sqlite_session_factory, vectors).vectorize(disabled) is None
    assert vectors.deletes == ["fresh-node"]
    with sqlite_session_factory() as session:
        summary = session.get_one(DocumentSegmentSummary, seed.snapshot.id)
        assert not summary.enabled
        assert summary.summary_index_node_id == "old-node"


def test_same_text_regeneration_fences_the_first_attempt(sqlite_session_factory: sessionmaker[Session]) -> None:
    seed = _seed_summary(sqlite_session_factory)
    store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    first = store.begin_generation(seed.ref, segment_content=seed.segment_content)
    second = store.begin_generation(seed.ref, segment_content=seed.segment_content)
    assert first
    assert second
    assert store.save_generated(first, "obsolete") is None
    assert not store.failed(first, "obsolete error")
    assert store.save_generated(second, "latest") is not None


@pytest.mark.parametrize("archived", [False, True])
def test_manual_summary_on_inactive_document_waits_for_reenable(
    sqlite_session_factory: sessionmaker[Session], archived: bool
) -> None:
    seed = _seed_summary(sqlite_session_factory)
    store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
    ref = seed.ref.document.dataset
    store.disable(ref, None, disabled_by="first")
    store.disable(ref, None, disabled_by="second")
    with sqlite_session_factory.begin() as session:
        assert session.get_one(DocumentSegmentSummary, seed.snapshot.id).disabled_by == "first"
        owner = session.get_one(Document, seed.ref.document.document_id)
        owner.enabled = archived
        owner.archived = archived
    segments = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    saved = segments.save_summary(seed.ref, "manual")
    assert saved
    assert not saved.enabled
    assert saved.status == SummaryStatus.COMPLETED
    assert not store.disabled(ref, None)
    with sqlite_session_factory.begin() as session:
        owner = session.get_one(Document, seed.ref.document.document_id)
        owner.enabled = True
        owner.archived = False
    [pending] = store.disabled(ref, None)
    assert pending.content == "manual"
    assert _service(sqlite_session_factory, _VectorProbe()).vectorize(pending) is not None
