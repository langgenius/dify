"""SQLite-backed tests for :mod:`services.knowledge.summaries.adapters`."""

from __future__ import annotations

import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

import pytest
from flask import Flask
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.exc import ModerationInvocationError
from core.db.session_factory import session_factory
from core.model_manager import ModelManager
from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.application_services import knowledge
from extensions.ext_application_services import ApplicationServices
from libs.helper import generate_text_hash
from models.dataset import Dataset, Document, DocumentSegment, DocumentSegmentSummary
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus, SummaryStatus
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.summary_repository import (
    SQLAlchemySummaryRepository,
    get_document_summary_status_detail,
    get_documents_summary_index_status,
)
from services.file_service import FileService
from services.knowledge.documents.adapters import DocumentOperationsAdapter
from services.knowledge.documents.application import DocumentNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.summaries import adapters
from services.knowledge.summaries.adapters import SummaryIndexAdapter
from services.knowledge.summaries.contracts import SummaryDocument, SummarySegment, SummaryVectorInput
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import make_failing_moderated_model, make_moderated_manager

TENANT_ID = "tenant-1"
OTHER_TENANT_ID = "tenant-2"


@pytest.fixture(autouse=True)
def _install_sqlite_factory(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Route every service-owned session through the per-test SQLite database."""

    monkeypatch.setattr(session_factory, "create_session", sqlite_session_factory)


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
        index_struct='{"type":"qdrant"}',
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
        "services.knowledge.indexing.adapters.paragraph_index_processor",
        paragraph_module,
    )
    return generate


def _install_vector_dependencies(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(knowledge, "uuid4", lambda: "node-1")
    embedding_model = MagicMock(name="embedding_model")
    embedding_model.get_text_embedding_num_tokens.return_value = [5]
    manager = MagicMock(name="model_manager")
    manager.get_model_instance.return_value = embedding_model
    monkeypatch.setattr(ModelManager, "for_tenant", MagicMock(return_value=manager))
    vector = MagicMock(name="vector")
    monkeypatch.setattr(adapters, "Vector", MagicMock(return_value=vector))
    return vector


class TestGenerate:
    def test_generate_uses_document_language(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset, _, segment = _graph(sqlite_session)
        usage = _usage()
        generate = _install_summary_generator(monkeypatch, usage=usage)

        def call_model(*args: object, **kwargs: object) -> tuple[str, MagicMock]:
            assert not sqlite_session.in_transaction()
            return "generated summary", usage

        generate.side_effect = call_model

        content, result_usage = knowledge.build_summary_index_adapter(
            session_factory.create_session
        ).generate_summary_for_segment(segment, dataset, {"enable": True})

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
            knowledge.build_summary_index_adapter(session_factory.create_session).generate_summary_for_segment(
                segment, dataset, {"enable": True}
            )


class TestVectorizeSummary:
    def test_skips_economy_dataset(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset = _persist_dataset(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        document = _persist_document(sqlite_session, dataset)
        segment = _persist_segment(sqlite_session, dataset, document)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector_class = MagicMock()
        monkeypatch.setattr(adapters, "Vector", vector_class)

        knowledge.build_summary_index_adapter(session_factory.create_session).vectorize_summary(
            summary, segment, dataset
        )

        vector_class.assert_not_called()

    def test_rejects_blank_content(self, sqlite_session: Session) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, content=" ")

        with pytest.raises(ValueError, match="Summary content is empty"):
            knowledge.build_summary_index_adapter(session_factory.create_session).vectorize_summary(
                summary, segment, dataset
            )

    def test_no_transaction_is_held_during_vector_attempts(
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
        monkeypatch.setattr(knowledge, "sleep", sleep)

        knowledge.build_summary_index_adapter(session_factory.create_session).vectorize_summary(
            summary, segment, dataset
        )

        assert vector.add_texts.call_count == 2
        sleep.assert_called_once_with(2.0)
        sqlite_session.refresh(summary)
        assert (summary.status, summary.summary_index_node_id, summary.summary_index_node_hash, summary.tokens) == (
            SummaryStatus.COMPLETED,
            "node-1",
            generate_text_hash("summary"),
            5,
        )

    def test_service_owned_session_updates_persisted_record(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        _install_vector_dependencies(monkeypatch)

        knowledge.build_summary_index_adapter(session_factory.create_session).vectorize_summary(
            summary, segment, dataset
        )

        with sqlite_session_factory() as observer:
            stored = observer.get(DocumentSegmentSummary, summary.id)
            assert stored is not None
            assert (stored.status, stored.summary_index_node_id, stored.summary_index_node_hash, stored.tokens) == (
                SummaryStatus.COMPLETED,
                "node-1",
                generate_text_hash("summary"),
                5,
            )

    def test_vector_failure_uses_independent_transaction(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment)
        vector = _install_vector_dependencies(monkeypatch)
        vector.add_texts.side_effect = RuntimeError("fatal vector failure")
        sessions: list[Session] = []

        def new_session() -> Session:
            session = session_factory.create_session()
            sessions.append(session)
            return session

        with pytest.raises(RuntimeError, match="fatal vector failure"):
            knowledge.build_summary_index_adapter(new_session).vectorize_summary(summary, segment, dataset)

        assert len(sessions) >= 2
        assert all(not session.in_transaction() for session in sessions)
        assert not sqlite_session.in_transaction()
        sqlite_session.refresh(summary)
        assert summary.status == SummaryStatus.ERROR
        assert summary.error == "Vectorization failed: fatal vector failure"


class TestBatchAndGeneration:
    @pytest.mark.parametrize("foreign_document", [False, True])
    def test_task_resolves_only_owned_document(
        self,
        sqlite_session: Session,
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
        called = []

        def generate(**kwargs: object) -> list[object]:
            called.append(kwargs["document"].id if isinstance(kwargs["document"], SummaryDocument) else None)
            return []

        monkeypatch.setattr(SummaryIndexAdapter, "generate_summaries_for_document", staticmethod(generate))
        generate_summary_index_task.run(dataset.id, document.id)
        assert called == ([] if foreign_document else [document.id])

    @pytest.mark.parametrize("vectors_only", [True, False])
    def test_regeneration_reads_owned_inputs_before_provider_work(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, vectors_only: bool
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        dataset.summary_index_setting = {"enable": True}
        document.indexing_status = IndexingStatus.COMPLETED
        summary = _persist_summary(
            sqlite_session, dataset, document, segment, status=SummaryStatus.COMPLETED, enabled=vectors_only
        )
        _install_vector_dependencies(monkeypatch)

        def generate(*args: object, **kwargs: object) -> tuple[str, None]:
            return "regenerated", None

        monkeypatch.setattr(SummaryIndexAdapter, "generate_summary_for_segment", staticmethod(generate))
        assert (
            knowledge.build_summary_index_adapter(session_factory.create_session).regenerate(
                dataset.id, vectors_only=vectors_only
            )
            == 1
        )
        sqlite_session.refresh(summary)
        assert summary.enabled is vectors_only
        assert summary.summary_content == ("summary" if vectors_only else "regenerated")
        assert summary.summary_index_node_id == "node-1"

    @pytest.mark.parametrize("status", [SummaryStatus.GENERATING, SummaryStatus.NOT_STARTED])
    def test_vector_rebuild_skips_obsolete_text(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], status: SummaryStatus
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        _persist_summary(sqlite_session, dataset, document, segment, status=status, content="obsolete")
        store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
        assert list(store.regeneration_inputs(DatasetRef(dataset.tenant_id, dataset.id), vectors_only=True)) == []

    @pytest.mark.parametrize("vectors_only", [False, True])
    def test_regeneration_pages_before_yielding_without_an_open_transaction(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        vectors_only: bool,
    ) -> None:
        from repositories.knowledge import summary_repository

        monkeypatch.setattr(summary_repository, "_REGENERATION_BATCH_SIZE", 2)
        dataset = _persist_dataset(sqlite_session)
        for i in range(2):
            document = _persist_document(sqlite_session, dataset, document_id=f"doc-{i}")
            for j in range(3):
                segment = _persist_segment(sqlite_session, dataset, document, segment_id=f"seg-{i}-{j}", position=1)
                _persist_summary(
                    sqlite_session,
                    dataset,
                    document,
                    segment,
                    summary_id=f"sum-{i}-{j}",
                    status=SummaryStatus.COMPLETED,
                )
        sessions: list[Session] = []

        def new_session() -> Session:
            session = sqlite_session_factory()
            sessions.append(session)
            return session

        store = SQLAlchemySummaryRepository(new_session=new_session)
        ref = DatasetRef(dataset.tenant_id, dataset.id)
        results = []
        for segment, command in store.regeneration_inputs(ref, vectors_only=vectors_only):
            assert not sessions[-1].in_transaction()
            assert len(sessions) == len(results) // 2 + 1
            assert command.ref.segment_id == segment.id
            results.append(segment.id)
        assert results == [f"seg-{i}-{j}" for i in range(2) for j in range(3)]

    def test_prepare_batch_ignores_deleted_or_missing_segments(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id)
        ids = [segment.id]
        sqlite_session.delete(segment)
        sqlite_session.commit()
        store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
        assert store.prepare_batch(ref, ids) == []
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

        store = SQLAlchemySummaryRepository(new_session=sqlite_session_factory)
        ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id)
        initial = store.prepare_batch(ref, [first.id, second.id])
        repeated = store.prepare_batch(ref, [second.id, first.id, first.id])
        assert len(repeated) == 2
        assert repeated == initial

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

        _install_vector_dependencies(monkeypatch)
        result = knowledge.build_summary_index_adapter(session_factory.create_session).generate_and_vectorize_summary(
            segment, dataset, {"enable": True}
        )

        assert result is not None
        assert result.node_id == "node-1"
        stored = sqlite_session.scalar(
            select(DocumentSegmentSummary).where(DocumentSegmentSummary.chunk_id == segment.id)
        )
        assert stored is not None
        assert stored.summary_content == "generated"
        assert stored.status == SummaryStatus.COMPLETED

    def test_generate_failure_persists_error(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(sqlite_session, dataset, document, segment, status=SummaryStatus.NOT_STARTED)

        def fail_generation(*args: object, **kwargs: object) -> None:
            raise RuntimeError("LLM failed")

        monkeypatch.setattr(SummaryIndexAdapter, "generate_summary_for_segment", fail_generation)
        with pytest.raises(RuntimeError, match="LLM failed"):
            knowledge.build_summary_index_adapter(session_factory.create_session).generate_and_vectorize_summary(
                segment, dataset, {"enable": True}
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
            knowledge.build_summary_index_adapter(session_factory.create_session).generate_and_vectorize_summary(
                segment,
                dataset,
                {"enable": True, "model_name": "test-model", "model_provider_name": "test-provider"},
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

        assert (
            knowledge.build_summary_index_adapter(session_factory.create_session).generate_summaries_for_document(
                dataset, document, {"enable": enabled}
            )
            == []
        )

    def test_manual_edit_to_later_batch_member_survives_generation(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        generated: list[str] = []

        def generate(segment: SummarySegment, _dataset: Dataset, _setting: object) -> tuple[str, None]:
            generated.append(segment.id)
            if segment.id == first.id:
                with sqlite_session_factory.begin() as session:
                    row = session.scalars(
                        select(DocumentSegmentSummary).where(DocumentSegmentSummary.chunk_id == second.id)
                    ).one()
                    row.summary_content = "new manual edit"
                    row.summary_index_node_id = "new-node"
                    row.status = SummaryStatus.COMPLETED
            return "stale result", None

        monkeypatch.setattr(SummaryIndexAdapter, "generate_summary_for_segment", staticmethod(generate))
        _install_vector_dependencies(monkeypatch)
        adapter = knowledge.build_summary_index_adapter(session_factory.create_session)
        assert len(adapter.generate_summaries_for_document(dataset, document, {"enable": True})) == 1
        assert generated == [first.id]
        row = sqlite_session.scalars(
            select(DocumentSegmentSummary).where(DocumentSegmentSummary.chunk_id == second.id)
        ).one()
        assert (row.summary_content, row.summary_index_node_id) == ("new manual edit", "new-node")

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
        monkeypatch.setattr(SummaryIndexAdapter, "generate_and_vectorize_summary", staticmethod(generate))

        result = knowledge.build_summary_index_adapter(session_factory.create_session).generate_summaries_for_document(
            dataset,
            document,
            {"enable": True},
            segment_ids=[first.id, second.id],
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
        monkeypatch.setattr(adapters, "Vector", MagicMock(return_value=vector))

        knowledge.build_summary_index_adapter(session_factory.create_session).disable_summaries_for_segments(
            dataset, segment_ids=[first.id], disabled_by="account-2"
        )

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
        monkeypatch.setattr(adapters, "Vector", MagicMock(return_value=vector))

        knowledge.build_summary_index_adapter(session_factory.create_session).disable_summaries_for_segments(dataset)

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
        good_summary = _persist_summary(
            sqlite_session, dataset, document, good, enabled=False, status=SummaryStatus.COMPLETED
        )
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

        vector = _install_vector_dependencies(monkeypatch)
        knowledge.build_summary_index_adapter(session_factory.create_session).enable_summaries_for_segments(dataset)

        sqlite_session.refresh(good_summary)
        assert good_summary.enabled is True
        vector.add_texts.assert_called_once()
        assert vector.add_texts.call_args.args[0][0].metadata["original_chunk_id"] == good.id

    def test_enable_skips_economy_dataset(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        dataset = _persist_dataset(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        document = _persist_document(sqlite_session, dataset)
        segment = _persist_segment(sqlite_session, dataset, document)
        summary = _persist_summary(
            sqlite_session, dataset, document, segment, enabled=False, status=SummaryStatus.COMPLETED
        )
        adapter = SummaryIndexAdapter(
            store=SQLAlchemySummaryRepository(new_session=sqlite_session_factory),
            service_for=lambda *_: pytest.fail("Economy indexing must not request a vector service"),
        )

        adapter.enable_summaries_for_segments(dataset)

        sqlite_session.refresh(summary)
        assert summary.enabled is False
        assert summary.status == SummaryStatus.COMPLETED

    @pytest.mark.parametrize("previous_hash", [None, generate_text_hash("another summary")])
    def test_enable_uses_existing_summary_content_regardless_of_previous_hash(
        self,
        previous_hash: str | None,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:

        dataset, document, segment = _graph(sqlite_session)
        dataset.summary_index_setting = {"enable": True}
        row = _persist_summary(
            sqlite_session, dataset, document, segment, status=SummaryStatus.ERROR, content="manual text"
        )
        row.summary_index_node_hash = previous_hash
        sqlite_session.commit()
        vector = _install_vector_dependencies(monkeypatch)
        adapter = knowledge.build_summary_index_adapter(sqlite_session_factory)
        adapter.disable_summaries_for_segments(dataset, [segment.id], disabled_by="actor")
        adapter.enable_summaries_for_segments(dataset, [segment.id])
        sqlite_session.refresh(row)
        assert row.enabled
        assert row.summary_content == "manual text"
        assert row.status == SummaryStatus.COMPLETED
        vector.add_texts.assert_called_once()

    def test_vector_regeneration_retries_error_content_without_changing_enabled(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        row = _persist_summary(
            sqlite_session, dataset, document, segment, status=SummaryStatus.COMPLETED, enabled=False
        )
        vector = _install_vector_dependencies(monkeypatch)
        vector.add_texts.side_effect = RuntimeError("unavailable")
        adapter = knowledge.build_summary_index_adapter(sqlite_session_factory)
        adapter.enable_summaries_for_segments(dataset, [segment.id])
        sqlite_session.refresh(row)
        assert not row.enabled
        assert row.status == SummaryStatus.ERROR
        assert row.summary_index_node_hash is None
        vector.add_texts.side_effect = None
        assert adapter.regenerate(dataset.id, vectors_only=True) == 1
        sqlite_session.refresh(row)
        assert not row.enabled
        assert row.status == SummaryStatus.COMPLETED

    @pytest.mark.parametrize("rebuild", [False, True])
    def test_enable_retries_manual_text_after_vector_failure(
        self,
        rebuild: bool,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository

        dataset, document, segment = _graph(sqlite_session)
        dataset.summary_index_setting = {"enable": True}
        sqlite_session.commit()
        ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id).segment(segment.id)
        summary = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory).save_summary(ref, "user manual")
        assert summary is not None
        vector = _install_vector_dependencies(monkeypatch)
        vector.add_texts.side_effect = RuntimeError("unavailable")
        adapter = knowledge.build_summary_index_adapter(sqlite_session_factory)
        with pytest.raises(RuntimeError, match="unavailable"):
            adapter.vectorize_summary(summary, segment, dataset)
        stored = sqlite_session.get_one(DocumentSegmentSummary, summary.id)
        assert stored.status == SummaryStatus.ERROR
        vector.add_texts.side_effect = None
        if rebuild:
            assert adapter.regenerate(dataset.id, vectors_only=True) == 1
        else:
            adapter.disable_summaries_for_segments(dataset, [segment.id], disabled_by="actor")
            adapter.enable_summaries_for_segments(dataset, [segment.id])
        sqlite_session.refresh(stored)
        assert stored.enabled
        assert stored.status == SummaryStatus.COMPLETED
        assert stored.summary_content == "user manual"
        assert vector.add_texts.call_count == 2

    def test_enable_keeps_failed_summary_disabled(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary = _persist_summary(
            sqlite_session, dataset, document, segment, enabled=False, status=SummaryStatus.COMPLETED
        )
        attempts: list[str] = []

        def fail_publish(_self: SummaryIndexAdapter, _command: SummaryVectorInput, _dataset: Dataset) -> None:
            attempts.append(_command.snapshot.id)
            raise RuntimeError("boom")

        monkeypatch.setattr(SummaryIndexAdapter, "_publish", fail_publish)

        knowledge.build_summary_index_adapter(session_factory.create_session).enable_summaries_for_segments(dataset)

        sqlite_session.refresh(summary)
        assert summary.enabled is False
        assert attempts == [summary.id]

    def test_failed_vector_delete_keeps_ids_for_retry(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, segment = _graph(sqlite_session)
        summary_id = _persist_summary(sqlite_session, dataset, document, segment, node_id="node-1").id
        attempts: list[list[str]] = []

        def delete_vectors(_dataset: Dataset, nodes: list[str], *, vector_type: str) -> None:
            attempts.append(nodes)
            if len(attempts) == 1:
                raise RuntimeError("provider unavailable")

        monkeypatch.setattr(adapters, "_delete_summary_vectors", delete_vectors)
        adapter = knowledge.build_summary_index_adapter(session_factory.create_session)
        with pytest.raises(RuntimeError, match="provider unavailable"):
            adapter.delete_summaries_for_segments(dataset, [segment.id], document_id=document.id)
        sqlite_session.expire_all()
        assert sqlite_session.get_one(DocumentSegmentSummary, summary_id).summary_index_node_id == "node-1"
        adapter.delete_summaries_for_segments(dataset, [segment.id], document_id=document.id)
        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None
        assert attempts == [["node-1"], ["node-1"]]

    def test_delete_is_dataset_and_segment_scoped(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dataset, document, first = _graph(sqlite_session)
        second = _persist_segment(sqlite_session, dataset, document, segment_id="seg-2", position=2)
        deleted = _persist_summary(sqlite_session, dataset, document, first, node_id="node-1")
        kept = _persist_summary(sqlite_session, dataset, document, second, summary_id="sum-2", node_id="node-2")
        vector = MagicMock(name="vector")
        monkeypatch.setattr(adapters, "Vector", MagicMock(return_value=vector))

        deleted_id = deleted.id
        knowledge.build_summary_index_adapter(session_factory.create_session).delete_summaries_for_segments(
            dataset, segment_ids=[first.id], document_id=document.id
        )
        sqlite_session.expire_all()

        assert sqlite_session.get(DocumentSegmentSummary, deleted_id) is None
        assert sqlite_session.get(DocumentSegmentSummary, kept.id) is not None
        vector.delete_by_ids.assert_called_once_with(["node-1"])


class TestReadModels:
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

        result = get_documents_summary_index_status(
            sqlite_session,
            document_ids=[first_doc.id, second_doc.id, "missing"],
            dataset_id=dataset.id,
            tenant_id=TENANT_ID,
        )

        assert get_documents_summary_index_status(
            sqlite_session, document_ids=[first_doc.id], dataset_id=dataset.id, tenant_id=OTHER_TENANT_ID
        ) == {first_doc.id: None}
        assert result == {first_doc.id: "SUMMARIZING", second_doc.id: None, "missing": None}
        assert (
            get_documents_summary_index_status(
                sqlite_session, document_ids=[], dataset_id=dataset.id, tenant_id=TENANT_ID
            )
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
        detail = get_document_summary_status_detail(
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
    operations = DocumentOperationsAdapter(
        documents=SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory),
        files=create_autospec(FileService, instance=True, spec_set=True),
    )

    result = operations.get_summary_status(DatasetRef(dataset.tenant_id, dataset.id).document(document.id))

    assert result["total_segments"] == 1
    assert result["summary_status"]["generating"] == 1
    assert result["summaries"][0]["segment_id"] == segment.id
    with pytest.raises(DocumentNotFoundError):
        operations.get_summary_status(DatasetRef(OTHER_TENANT_ID, dataset.id).document(document.id))


@pytest.fixture(autouse=True)
def _wire_summary_services(
    app: Flask, account_application_services: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.extensions, "application_services", account_application_services)
