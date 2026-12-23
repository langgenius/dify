"""SQLite-backed tests for :mod:`services.knowledge.summaries.adapters`."""

from __future__ import annotations

import sys
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

import services.knowledge.summaries.adapters as summary_module
from core.app.apps.exc import ModerationInvocationError
from core.model_manager import ModelManager
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from models.dataset import Dataset, Document, DocumentSegment, DocumentSegmentSummary
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus, SummaryStatus
from services.knowledge.documents.adapters import SQLAlchemyDocumentOperations
from services.knowledge.documents.application import DocumentNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import make_failing_moderated_model, make_moderated_manager
from tests.helpers.unit.second_precision_datetimes import second_precision_datetimes

TENANT_ID = "tenant-1"
OTHER_TENANT_ID = "tenant-2"


@pytest.fixture(autouse=True)
def _install_sqlite_factory(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Route every service-owned session through the per-test SQLite database."""

    monkeypatch.setattr(summary_module.session_factory, "create_session", sqlite_session_factory)


def _persist_dataset(
    session: Session,
    *,
    dataset_id: str = "dataset-1",
    tenant_id: str = TENANT_ID,
    indexing_technique: IndexTechniqueType = IndexTechniqueType.HIGH_QUALITY,
) -> Dataset:
    dataset = Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name=f"Dataset {dataset_id}",
        description="",
        provider="vendor",
        data_source_type=DataSourceType.UPLOAD_FILE,
        indexing_technique=indexing_technique,
        created_by="account-1",
        embedding_model_provider="openai",
        embedding_model="text-embedding",
        chunk_structure=IndexStructureType.PARAGRAPH_INDEX,
    )
    session.add(dataset)
    session.commit()
    return dataset


def _persist_document(
    session: Session,
    dataset: Dataset,
    *,
    document_id: str = "doc-1",
    doc_form: IndexStructureType = IndexStructureType.PARAGRAPH_INDEX,
    doc_language: str | None = "en",
) -> Document:
    document = Document(
        id=document_id,
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        data_source_info="{}",
        batch="batch-1",
        name=f"Document {document_id}",
        created_from=DocumentCreatedFrom.WEB,
        created_by="account-1",
        indexing_status=IndexingStatus.COMPLETED,
        enabled=True,
        archived=False,
        doc_form=doc_form,
        doc_language=doc_language,
    )
    session.add(document)
    session.commit()
    return document


def _persist_segment(
    session: Session,
    dataset: Dataset,
    document: Document,
    *,
    segment_id: str = "seg-1",
    position: int = 1,
    content: str = "hello world",
    enabled: bool = True,
    status: SegmentStatus = SegmentStatus.COMPLETED,
) -> DocumentSegment:
    segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=position,
        content=content,
        word_count=len(content.split()),
        tokens=2,
        created_by="account-1",
        enabled=enabled,
        status=status,
    )
    segment.id = segment_id
    session.add(segment)
    session.commit()
    return segment


def _persist_summary(
    session: Session,
    dataset: Dataset,
    document: Document,
    segment: DocumentSegment,
    *,
    summary_id: str = "sum-1",
    content: str | None = "summary",
    node_id: str | None = None,
    status: SummaryStatus = SummaryStatus.GENERATING,
    enabled: bool = True,
    created_at: datetime | None = None,
) -> DocumentSegmentSummary:
    summary = DocumentSegmentSummary(
        dataset_id=dataset.id,
        document_id=document.id,
        chunk_id=segment.id,
        summary_content=content,
        summary_index_node_id=node_id,
        status=status,
        enabled=enabled,
    )
    summary.id = summary_id
    if created_at is not None:
        summary.created_at = created_at
        summary.updated_at = created_at
    session.add(summary)
    session.commit()
    return summary


def _graph(session: Session) -> tuple[Dataset, Document, DocumentSegment]:
    dataset = _persist_dataset(session)
    document = _persist_document(session, dataset)
    segment = _persist_segment(session, dataset, document)
    return dataset, document, segment


def _usage(*, total: int = 10) -> MagicMock:
    usage = MagicMock(name="llm_usage")
    usage.total_tokens = total
    usage.prompt_tokens = 3
    usage.completion_tokens = 7
    return usage


def _install_summary_generator(
    monkeypatch: pytest.MonkeyPatch,
    *,
    content: str = "generated summary",
    usage: MagicMock | None = None,
) -> MagicMock:
    generate = MagicMock(return_value=(content, usage or _usage()))
    paragraph_module = SimpleNamespace(ParagraphIndexProcessor=SimpleNamespace(generate_summary_from_inputs=generate))
    monkeypatch.setitem(
        sys.modules,
        "core.rag.index_processor.processor.paragraph_index_processor",
        paragraph_module,
    )
    return generate


def _install_vector_dependencies(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(summary_module.uuid, "uuid4", MagicMock(return_value="node-1"))
    monkeypatch.setattr(summary_module.helper, "generate_text_hash", MagicMock(return_value="hash-1"))
    embedding_model = MagicMock(name="embedding_model")
    embedding_model.get_text_embedding_num_tokens.return_value = [5]
    manager = MagicMock(name="model_manager")
    manager.get_model_instance.return_value = embedding_model
    monkeypatch.setattr(summary_module.ModelManager, "for_tenant", MagicMock(return_value=manager))
    vector = MagicMock(name="vector")
    monkeypatch.setattr(summary_module, "Vector", MagicMock(return_value=vector))
    return vector


class TestGenerateAndCreate:
    def test_generate_uses_document_language(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset, _, segment = _graph(sqlite_session)
        usage = _usage()
        generate = _install_summary_generator(monkeypatch, usage=usage)

        def call_model(**kwargs: object) -> tuple[str, MagicMock]:
            assert not sqlite_session.in_transaction()
            return "generated summary", usage

        generate.side_effect = call_model

        content, result_usage = SummaryIndexAdapter.generate_summary_for_segment(
            segment, dataset, {"enable": True}, session=sqlite_session
        )

        assert content == "generated summary"
        assert result_usage is usage
        assert generate.call_args.kwargs["document_language"] == "en"
        assert callable(generate.call_args.kwargs["image_loader"])
        assert not sqlite_session.in_transaction()

    def test_generate_allows_missing_document_but_rejects_empty_summary(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset = _persist_dataset(sqlite_session)
        orphan_document = _persist_document(sqlite_session, dataset)
        segment = _persist_segment(sqlite_session, dataset, orphan_document)
        sqlite_session.delete(orphan_document)
        sqlite_session.commit()
        _install_summary_generator(monkeypatch, content="")

        with pytest.raises(ValueError, match="Generated summary is empty"):
            SummaryIndexAdapter.generate_summary_for_segment(segment, dataset, {"enable": True}, session=sqlite_session)

    def test_create_updates_only_matching_dataset_and_reenables(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)
        existing = _persist_summary(
            sqlite_session, dataset, document, segment, content="old", node_id="old-node", enabled=False
        )
        other_dataset = _persist_dataset(sqlite_session, dataset_id="dataset-2")
        other_document = _persist_document(sqlite_session, other_dataset, document_id="doc-2")
        decoy = _persist_summary(
            sqlite_session,
            other_dataset,
            other_document,
            segment,
            summary_id="decoy",
            content="decoy",
        )
        existing.disabled_at = datetime(2026, 1, 1)
        existing.disabled_by = "account-2"
        sqlite_session.commit()

        result = SummaryIndexAdapter.create_summary_record(
            segment, dataset, "new", status=SummaryStatus.GENERATING, session=sqlite_session
        )

        assert result.id == existing.id
        assert (result.summary_content, result.status, result.enabled) == (
            "new",
            SummaryStatus.GENERATING,
            True,
        )
        assert (result.disabled_at, result.disabled_by, result.error) == (None, None, None)
        assert sqlite_session.scalar(select(func.count()).select_from(DocumentSegmentSummary)) == 2
        sqlite_session.refresh(decoy)
        assert decoy.summary_content == "decoy"

    def test_create_persists_new_record_in_current_transaction(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)

        result = SummaryIndexAdapter.create_summary_record(
            segment, dataset, "new", status=SummaryStatus.NOT_STARTED, session=sqlite_session
        )

        assert result.id is not None
        stored = sqlite_session.get(DocumentSegmentSummary, result.id)
        assert stored is result
        assert (stored.dataset_id, stored.document_id, stored.chunk_id, stored.summary_content) == (
            dataset.id,
            document.id,
            segment.id,
            "new",
        )


class TestVectorizeSummary:
    def test_skips_economy_dataset(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset = _persist_dataset(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        document = _persist_document(sqlite_session, dataset)
        segment = _persist_segment(sqlite_session, dataset, document)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector_class = MagicMock()
        monkeypatch.setattr(summary_module, "Vector", vector_class)

        SummaryIndexAdapter.vectorize_summary(summary, segment, dataset, session=sqlite_session)

        vector_class.assert_not_called()

    def test_rejects_blank_content(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, content=" ")

        with pytest.raises(ValueError, match="Summary content is empty"):
            SummaryIndexAdapter.vectorize_summary(summary, segment, dataset, session=sqlite_session)

    def test_provided_session_releases_transaction_before_every_vector_attempt(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector = _install_vector_dependencies(monkeypatch)

        def write_vector(*args: object, **kwargs: object) -> None:
            assert not sqlite_session.in_transaction()
            if vector.add_texts.call_count == 1:
                raise ConnectionError("connection timeout")

        vector.add_texts.side_effect = write_vector
        sleep = MagicMock()
        monkeypatch.setattr(summary_module, "sleep", sleep)

        SummaryIndexAdapter.vectorize_summary(summary, segment, dataset, session=sqlite_session)

        assert vector.add_texts.call_count == 2
        sleep.assert_called_once_with(2.0)
        assert (summary.status, summary.summary_index_node_id, summary.summary_index_node_hash, summary.tokens) == (
            SummaryStatus.COMPLETED,
            "node-1",
            "hash-1",
            5,
        )

    def test_provided_session_token_survives_second_precision_storage(
        self, sqlite_session: Session, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector = _install_vector_dependencies(monkeypatch)
        monkeypatch.setattr(summary_module, "naive_utc_now", lambda: datetime(2026, 1, 1, 1, 2, 3, 654321))

        with second_precision_datetimes(sqlite_engine):
            published = SummaryIndexAdapter.vectorize_summary(summary, segment, dataset, session=sqlite_session)

        # A token with microseconds never equals the stored value on MySQL: the
        # attempt would lose ownership and delete the vector it just wrote.
        assert published is True
        vector.delete_by_ids.assert_not_called()
        sqlite_session.refresh(summary)
        assert (summary.status, summary.summary_index_node_id) == (SummaryStatus.COMPLETED, "node-1")

    def test_service_owned_session_updates_persisted_record(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        _install_vector_dependencies(monkeypatch)

        SummaryIndexAdapter.vectorize_summary(summary, segment, dataset)

        with sqlite_session_factory() as observer:
            stored = observer.get(DocumentSegmentSummary, summary.id)
            assert stored is not None
            assert (stored.status, stored.summary_index_node_id, stored.summary_index_node_hash, stored.tokens) == (
                SummaryStatus.COMPLETED,
                "node-1",
                "hash-1",
                5,
            )

    def test_provided_session_is_committed_before_independent_error_persistence(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector = _install_vector_dependencies(monkeypatch)
        vector.add_texts.side_effect = RuntimeError("fatal vector failure")
        create_session = MagicMock(wraps=summary_module.session_factory.create_session)
        monkeypatch.setattr(summary_module.session_factory, "create_session", create_session)

        with pytest.raises(RuntimeError, match="fatal vector failure"):
            SummaryIndexAdapter.vectorize_summary(summary, segment, dataset, session=sqlite_session)

        assert create_session.call_count >= 2
        assert not sqlite_session.in_transaction()
        sqlite_session.refresh(summary)
        assert summary.status == SummaryStatus.ERROR
        assert summary.error == "Vectorization failed: fatal vector failure"


class TestBatchAndGeneration:
    @pytest.mark.parametrize("foreign_document", [False, True])
    def test_task_resolves_owned_document_and_releases_read_transaction(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        foreign_document: bool,
    ) -> None:
        from tasks.generate_summary_index_task import generate_summary_index_task

        dataset, document, _ = _graph(sqlite_session)
        dataset.summary_index_setting = {"enable": True}
        document.need_summary = True
        if foreign_document:
            other = _persist_dataset(sqlite_session, dataset_id="other", tenant_id=OTHER_TENANT_ID)
            document.dataset_id, document.tenant_id = other.id, other.tenant_id
        sqlite_session.commit()
        sessions: list[Session] = []

        def create_session() -> Session:
            session = sqlite_session_factory()
            sessions.append(session)
            return session

        def generate(**kwargs: object) -> list[DocumentSegmentSummary]:
            assert sessions
            assert all(not session.in_transaction() for session in sessions)
            return []

        generate_mock = MagicMock(side_effect=generate)
        monkeypatch.setattr(summary_module.session_factory, "create_session", create_session)
        monkeypatch.setattr(SummaryIndexAdapter, "generate_summaries_for_document", generate_mock)

        generate_summary_index_task(dataset.id, document.id)

        assert generate_mock.call_count == (0 if foreign_document else 1)

    def test_task_propagates_document_failure_and_persists_segment_failure(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from tasks.generate_summary_index_task import generate_summary_index_task

        dataset, document, segment = _graph(sqlite_session)
        dataset.summary_index_setting = {"enable": True}
        document.need_summary = True
        sqlite_session.commit()
        monkeypatch.setattr(
            SummaryIndexAdapter,
            "generate_summaries_for_document",
            MagicMock(side_effect=RuntimeError("summary backend failed")),
        )

        with pytest.raises(RuntimeError, match="summary backend failed"):
            generate_summary_index_task(dataset.id, document.id)

        generate_summary_index_task(dataset.id, document.id, [segment.id])

        sqlite_session.expire_all()
        stored = sqlite_session.get_one(DocumentSegment, segment.id)
        assert stored.error == "Summary generation failed: summary backend failed"

    def test_batch_create_no_segments_is_noop(self, sqlite_session: Session) -> None:
        dataset = _persist_dataset(sqlite_session)

        SummaryIndexAdapter.batch_create_summary_records([], dataset)

        assert sqlite_session.scalar(select(func.count()).select_from(DocumentSegmentSummary)) == 0

    def test_batch_create_inserts_updates_reenables_and_scopes(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        existing = _persist_summary(sqlite_session, dataset, document, first, enabled=False)
        existing.error = "old"
        existing.disabled_by = "account-2"
        sqlite_session.commit()

        SummaryIndexAdapter.batch_create_summary_records([first, second], dataset, status=SummaryStatus.NOT_STARTED)

        with sqlite_session_factory() as observer:
            rows = observer.scalars(
                select(DocumentSegmentSummary)
                .where(DocumentSegmentSummary.dataset_id == dataset.id)
                .order_by(DocumentSegmentSummary.chunk_id)
            ).all()
            assert [row.chunk_id for row in rows] == [first.id, second.id]
            assert all(row.status == SummaryStatus.NOT_STARTED for row in rows)
            assert all(row.enabled and row.error is None for row in rows)

    def test_generate_and_vectorize_creates_commits_and_returns_row(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, _, segment = _graph(sqlite_session)
        monkeypatch.setattr(
            SummaryIndexAdapter,
            "generate_summary_for_segment",
            MagicMock(return_value=("generated", _usage())),
        )

        def vectorize(
            record: DocumentSegmentSummary,
            _segment: DocumentSegment,
            _dataset: Dataset,
            session: Session | None = None,
        ) -> None:
            record.status = SummaryStatus.COMPLETED
            record.summary_index_node_id = "node-1"
            sqlite_session.flush()

        monkeypatch.setattr(SummaryIndexAdapter, "vectorize_summary", vectorize)

        result = SummaryIndexAdapter.generate_and_vectorize_summary(
            segment, dataset, {"enable": True}, session=sqlite_session
        )

        assert (result.summary_content, result.status, result.summary_index_node_id) == (
            "generated",
            SummaryStatus.COMPLETED,
            "node-1",
        )

    @pytest.mark.parametrize("round_to_second", [False, True], ids=["microseconds", "seconds"])
    def test_generate_failure_rolls_back_then_persists_error(
        self, sqlite_session: Session, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, round_to_second: bool
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, status=SummaryStatus.NOT_STARTED)
        monkeypatch.setattr(summary_module, "naive_utc_now", lambda: datetime(2026, 1, 1, 1, 2, 3, 654321))
        monkeypatch.setattr(
            SummaryIndexAdapter,
            "generate_summary_for_segment",
            MagicMock(side_effect=RuntimeError("LLM failed")),
        )

        precision = second_precision_datetimes(sqlite_engine) if round_to_second else nullcontext()
        with precision, pytest.raises(RuntimeError, match="LLM failed"):
            SummaryIndexAdapter.generate_and_vectorize_summary(
                segment, dataset, {"enable": True}, session=sqlite_session
            )

        sqlite_session.refresh(summary)
        assert (summary.status, summary.error) == (SummaryStatus.ERROR, "Summary generation failed: LLM failed")

    @pytest.mark.parametrize("phase", ["input", "output"])
    @pytest.mark.parametrize("unavailable", [False, True])
    def test_moderation_failure_marks_summary_error_without_saving_content(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, phase: ModerationPhase, unavailable: bool
    ) -> None:
        dataset = _persist_dataset(sqlite_session, tenant_id="test-tenant-id")
        document = _persist_document(sqlite_session, dataset)
        segment = _persist_segment(sqlite_session, dataset, document)
        summary = _persist_summary(
            sqlite_session, dataset, document, segment, content=None, status=SummaryStatus.NOT_STARTED
        )
        instance, _ = make_failing_moderated_model(phase=phase, unavailable=unavailable)
        assert instance.moderation is not None
        manager, _, provider = make_moderated_manager(moderation=instance.moderation, cache=False, system=False)
        schema = make_model_config(provider="test-provider", model="test-model", mode="chat").model_schema
        monkeypatch.setattr(ModelManager, "for_tenant", lambda **_kwargs: manager)
        monkeypatch.setattr(provider, "get_model_schema", lambda _model, _credentials: schema)

        with pytest.raises(ModerationInvocationError) as rejected:
            SummaryIndexAdapter.generate_and_vectorize_summary(
                segment,
                dataset,
                {"enable": True, "model_name": "test-model", "model_provider_name": "test-provider"},
                session=sqlite_session,
            )
        sqlite_session.refresh(summary)
        assert summary.status == SummaryStatus.ERROR
        assert summary.summary_content is None
        assert summary.summary_index_node_id is None
        assert summary.error == str(rejected.value)
        assert provider.invocations == (0 if phase == "input" else 1)

    @pytest.mark.parametrize(
        ("technique", "enabled", "doc_form"),
        [
            (IndexTechniqueType.ECONOMY, True, IndexStructureType.PARAGRAPH_INDEX),
            (IndexTechniqueType.HIGH_QUALITY, False, IndexStructureType.PARAGRAPH_INDEX),
            (IndexTechniqueType.HIGH_QUALITY, True, IndexStructureType.QA_INDEX),
        ],
    )
    def test_generate_document_skip_conditions(
        self,
        sqlite_session: Session,
        technique: IndexTechniqueType,
        enabled: bool,
        doc_form: IndexStructureType,
    ) -> None:
        dataset = _persist_dataset(sqlite_session, indexing_technique=technique)
        document = _persist_document(sqlite_session, dataset, doc_form=doc_form)

        assert SummaryIndexAdapter.generate_summaries_for_document(dataset, document, {"enable": enabled}) == []

    def test_generate_document_filters_segments_and_continues_after_failure(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        _persist_segment(sqlite_session, dataset, document, segment_id="disabled", position=3, enabled=False)
        generated = DocumentSegmentSummary(
            dataset_id=dataset.id,
            document_id=document.id,
            chunk_id=first.id,
            summary_content="ok",
            status=SummaryStatus.COMPLETED,
        )
        generate = MagicMock(side_effect=[generated, RuntimeError("boom")])
        monkeypatch.setattr(SummaryIndexAdapter, "generate_and_vectorize_summary", generate)

        result = SummaryIndexAdapter.generate_summaries_for_document(
            dataset,
            document,
            {"enable": True},
            segment_ids=[first.id, second.id],
            only_parent_chunks=True,
        )

        assert result == [generated]
        assert [call.args[0].id for call in generate.call_args_list] == [first.id, second.id]


class TestEnableDisableDelete:
    def test_disable_filters_ids_deletes_vectors_and_persists_flags(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        selected = _persist_summary(sqlite_session, dataset, document, first, node_id="node-1")
        untouched = _persist_summary(sqlite_session, dataset, document, second, summary_id="sum-2", node_id="node-2")
        vector = MagicMock(name="vector")
        monkeypatch.setattr(summary_module, "Vector", MagicMock(return_value=vector))

        SummaryIndexAdapter.disable_summaries_for_segments(dataset, segment_ids=[first.id], disabled_by="account-2")

        vector.delete_by_ids.assert_called_once_with(["node-1"])
        with sqlite_session_factory() as observer:
            stored_selected = observer.get(DocumentSegmentSummary, selected.id)
            stored_untouched = observer.get(DocumentSegmentSummary, untouched.id)
            assert stored_selected is not None
            assert stored_untouched is not None
            assert stored_selected.enabled is False
            assert stored_selected.disabled_by == "account-2"
            assert stored_selected.disabled_at is not None
            assert stored_untouched.enabled is True

    def test_disable_survives_vector_delete_failure(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, node_id="node-1")
        vector = MagicMock(name="vector")
        vector.delete_by_ids.side_effect = RuntimeError("vector unavailable")
        monkeypatch.setattr(summary_module, "Vector", MagicMock(return_value=vector))

        SummaryIndexAdapter.disable_summaries_for_segments(dataset)

        sqlite_session.refresh(summary)
        assert summary.enabled is False

    def test_enable_revectorizes_only_eligible_segments(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, good = _graph(sqlite_session)
        disabled_segment = _persist_segment(
            sqlite_session, dataset, document, segment_id="seg-2", position=2, enabled=False
        )
        blank_segment = _persist_segment(sqlite_session, dataset, document, segment_id="seg-3", position=3)
        good_summary = _persist_summary(sqlite_session, dataset, document, good, enabled=False)
        _persist_summary(sqlite_session, dataset, document, disabled_segment, summary_id="sum-2", enabled=False)
        _persist_summary(
            sqlite_session,
            dataset,
            document,
            blank_segment,
            summary_id="sum-3",
            content="",
            enabled=False,
        )

        def vectorize(
            record: DocumentSegmentSummary,
            _segment: DocumentSegment,
            _dataset: Dataset,
            session: Session | None = None,
        ) -> bool:
            record.status = SummaryStatus.COMPLETED
            sqlite_session.flush()
            return True

        vectorize_mock = MagicMock(side_effect=vectorize)
        monkeypatch.setattr(SummaryIndexAdapter, "vectorize_summary", vectorize_mock)

        SummaryIndexAdapter.enable_summaries_for_segments(dataset)

        sqlite_session.refresh(good_summary)
        assert good_summary.enabled is True
        assert vectorize_mock.call_count == 1
        assert vectorize_mock.call_args.args[1].id == good.id

    def test_enable_skips_economy_dataset(self, sqlite_session: Session) -> None:
        dataset = _persist_dataset(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        SummaryIndexAdapter.enable_summaries_for_segments(dataset)

    def test_enable_keeps_failed_summary_disabled(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, enabled=False)
        monkeypatch.setattr(SummaryIndexAdapter, "vectorize_summary", MagicMock(side_effect=RuntimeError("boom")))

        SummaryIndexAdapter.enable_summaries_for_segments(dataset)

        sqlite_session.refresh(summary)
        assert summary.enabled is False

    def test_delete_is_dataset_and_segment_scoped(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        deleted = _persist_summary(sqlite_session, dataset, document, first, node_id="node-1")
        kept = _persist_summary(sqlite_session, dataset, document, second, summary_id="sum-2", node_id="node-2")
        vector = MagicMock(name="vector")
        monkeypatch.setattr(summary_module, "Vector", MagicMock(return_value=vector))

        SummaryIndexAdapter.delete_summaries_for_segments(dataset, segment_ids=[first.id], session=sqlite_session)

        assert sqlite_session.get(DocumentSegmentSummary, deleted.id) is None
        assert sqlite_session.get(DocumentSegmentSummary, kept.id) is not None
        vector.delete_by_ids.assert_called_once_with(["node-1"])


class TestManualUpdate:
    def test_skips_economy_and_qa_documents(self, sqlite_session: Session) -> None:
        economy = _persist_dataset(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        document = _persist_document(sqlite_session, economy)
        segment = _persist_segment(sqlite_session, economy, document)
        assert SummaryIndexAdapter.update_summary_for_segment(segment, economy, "new", session=sqlite_session) is None

        quality = _persist_dataset(sqlite_session, dataset_id="dataset-2")
        qa_document = _persist_document(
            sqlite_session, quality, document_id="doc-2", doc_form=IndexStructureType.QA_INDEX
        )
        qa_segment = _persist_segment(sqlite_session, quality, qa_document, segment_id="seg-2")
        assert (
            SummaryIndexAdapter.update_summary_for_segment(qa_segment, quality, "new", session=sqlite_session) is None
        )

    def test_empty_content_deletes_record_even_when_vector_delete_fails(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, node_id="node-1")
        vector = MagicMock(name="vector")
        vector.delete_by_ids.side_effect = RuntimeError("boom")
        monkeypatch.setattr(summary_module, "Vector", MagicMock(return_value=vector))

        result = SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "   ", session=sqlite_session)

        assert result is None
        assert sqlite_session.get(DocumentSegmentSummary, summary.id) is None

    def test_empty_content_without_record_is_noop(self, sqlite_session: Session) -> None:
        dataset, _, segment = _graph(sqlite_session)
        assert SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "", session=sqlite_session) is None

    def test_existing_record_updates_vectorizes_and_commits(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, content="old", node_id="old-node")
        vector = _install_vector_dependencies(monkeypatch)

        result = SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "new", session=sqlite_session)

        assert result is not None
        vector.delete_by_ids.assert_called_once_with(["old-node"])
        with sqlite_session_factory() as observer:
            stored = observer.get(DocumentSegmentSummary, summary.id)
            assert stored is not None
            assert (stored.summary_content, stored.status, stored.summary_index_node_hash) == (
                "new",
                SummaryStatus.COMPLETED,
                "hash-1",
            )

    def test_new_record_is_persisted(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset, _, segment = _graph(sqlite_session)

        def vectorize(
            record: DocumentSegmentSummary,
            _segment: DocumentSegment,
            _dataset: Dataset,
            session: Session | None = None,
        ) -> None:
            record.status = SummaryStatus.COMPLETED
            sqlite_session.flush()

        monkeypatch.setattr(SummaryIndexAdapter, "vectorize_summary", vectorize)

        result = SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "new", session=sqlite_session)

        assert result is not None
        assert sqlite_session.get(DocumentSegmentSummary, result.id) is result
        assert result.status == SummaryStatus.COMPLETED

    def test_vector_failure_returns_persisted_error_record(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, content="old")
        vector = _install_vector_dependencies(monkeypatch)
        vector.add_texts.side_effect = RuntimeError("boom")

        result = SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "new", session=sqlite_session)

        assert result is summary
        assert (result.summary_content, result.status, result.error) == (
            "new",
            SummaryStatus.ERROR,
            "Vectorization failed: boom",
        )
        sqlite_session.refresh(summary)
        assert summary.status == SummaryStatus.ERROR

    def test_flush_failure_rolls_back_then_records_error(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, content="old")
        calls = 0

        def fail_first_flush(_session: Session, _context: object, _instances: object) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("flush boom")

        event.listen(sqlite_session, "before_flush", fail_first_flush)
        try:
            with pytest.raises(RuntimeError, match="flush boom"):
                SummaryIndexAdapter.update_summary_for_segment(segment, dataset, "new", session=sqlite_session)
        finally:
            event.remove(sqlite_session, "before_flush", fail_first_flush)

        sqlite_session.refresh(summary)
        assert (summary.summary_content, summary.status, summary.error) == (
            "old",
            SummaryStatus.GENERATING,
            None,
        )


class TestReadModels:
    def test_getters_filter_dataset_document_segments_and_enabled(self, sqlite_session: Session) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        first_summary = _persist_summary(sqlite_session, dataset, document, first, status=SummaryStatus.COMPLETED)
        _persist_summary(sqlite_session, dataset, document, second, summary_id="sum-2", enabled=False)
        other_dataset = _persist_dataset(sqlite_session, dataset_id="dataset-2")
        other_document = _persist_document(sqlite_session, other_dataset, document_id="doc-2")
        other_segment = _persist_segment(sqlite_session, other_dataset, other_document, segment_id="seg-3")
        _persist_summary(sqlite_session, other_dataset, other_document, other_segment, summary_id="sum-3")

        assert SummaryIndexAdapter.get_segment_summary(first.id, dataset.id, session=sqlite_session) is first_summary
        assert SummaryIndexAdapter.get_segment_summary(second.id, dataset.id, session=sqlite_session) is None
        assert SummaryIndexAdapter.get_segments_summaries(
            [first.id, second.id, other_segment.id], dataset.id, session=sqlite_session
        ) == {first.id: first_summary}
        assert SummaryIndexAdapter.get_segments_summaries([], dataset.id, session=sqlite_session) == {}
        assert SummaryIndexAdapter.get_document_summaries(
            document.id, dataset.id, [first.id, second.id], session=sqlite_session
        ) == [first_summary]

    def test_single_document_status_uses_real_pending_rows_and_tenant_scope(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, status=SummaryStatus.GENERATING)

        assert (
            SummaryIndexAdapter.get_document_summary_index_status(
                document.id, dataset.id, TENANT_ID, session=sqlite_session
            )
            == "SUMMARIZING"
        )
        summary.status = SummaryStatus.COMPLETED
        sqlite_session.commit()
        assert (
            SummaryIndexAdapter.get_document_summary_index_status(
                document.id, dataset.id, TENANT_ID, session=sqlite_session
            )
            is None
        )
        assert (
            SummaryIndexAdapter.get_document_summary_index_status(
                document.id, dataset.id, OTHER_TENANT_ID, session=sqlite_session
            )
            is None
        )

    def test_multiple_document_status_groups_real_rows(self, sqlite_session: Session) -> None:
        dataset = _persist_dataset(sqlite_session)
        first_doc = _persist_document(sqlite_session, dataset, document_id="doc-1")
        second_doc = _persist_document(sqlite_session, dataset, document_id="doc-2")
        first_segment = _persist_segment(sqlite_session, dataset, first_doc, segment_id="seg-1")
        second_segment = _persist_segment(sqlite_session, dataset, second_doc, segment_id="seg-2")
        _persist_summary(sqlite_session, dataset, first_doc, first_segment, status=SummaryStatus.NOT_STARTED)
        _persist_summary(
            sqlite_session,
            dataset,
            second_doc,
            second_segment,
            summary_id="sum-2",
            status=SummaryStatus.COMPLETED,
        )

        result = SummaryIndexAdapter.get_documents_summary_index_status(
            [first_doc.id, second_doc.id, "missing"], dataset.id, TENANT_ID, session=sqlite_session
        )

        assert result == {first_doc.id: "SUMMARIZING", second_doc.id: None, "missing": None}
        assert (
            SummaryIndexAdapter.get_documents_summary_index_status([], dataset.id, TENANT_ID, session=sqlite_session)
            == {}
        )

    def test_status_detail_counts_and_previews(self, sqlite_session: Session) -> None:
        dataset, document, first = _graph(sqlite_session)
        _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        created_at = datetime(2026, 1, 1)
        _persist_summary(
            sqlite_session,
            dataset,
            document,
            first,
            content="x" * 150,
            status=SummaryStatus.COMPLETED,
            created_at=created_at,
        )
        detail = SummaryIndexAdapter.get_document_summary_status_detail(
            document.id, dataset.id, sqlite_session, tenant_id=dataset.tenant_id
        )

        assert detail["total_segments"] == 2
        assert detail["summary_status"]["completed"] == 1
        assert detail["summary_status"]["not_started"] == 1
        assert detail["summaries"][0]["summary_preview"] == "x" * 100 + "..."
        assert detail["summaries"][0]["created_at"] == int(created_at.timestamp())
        assert detail["summaries"][1]["status"] == SummaryStatus.NOT_STARTED


def test_document_operations_summary_status_runs_the_reachable_database_path(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, document, segment = _graph(sqlite_session)
    _persist_summary(sqlite_session, dataset, document, segment, status=SummaryStatus.GENERATING)
    operations = SQLAlchemyDocumentOperations(
        session_factory=sqlite_session_factory,
        documents=MagicMock(),
        files=MagicMock(),
    )

    result = operations.get_summary_status(DatasetRef(dataset.tenant_id, dataset.id).document(document.id))

    assert result["total_segments"] == 1
    assert result["summary_status"]["generating"] == 1
    assert result["summaries"][0]["segment_id"] == segment.id
    with pytest.raises(DocumentNotFoundError):
        operations.get_summary_status(DatasetRef(OTHER_TENANT_ID, dataset.id).document(document.id))
