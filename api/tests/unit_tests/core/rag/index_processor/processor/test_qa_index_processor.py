import logging
from collections.abc import Callable, Mapping
from itertools import pairwise
from threading import Event
from typing import override
from unittest.mock import patch

import pytest
from flask import Flask, g
from sqlalchemy import event
from sqlalchemy.orm import Session

from core.app.apps.exc import ModerationInvocationError
from core.entities.knowledge_entities import PreviewDetail
from core.llm_generator.llm_generator import LLMGenerator
from core.model_manager import ModelInstance, ModelManager
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.index_processor.processor.qa_index_processor import QAIndexProcessor
from core.rag.models.document import AttachmentDocument, Document
from graphon.model_runtime.entities.model_entities import ModelType
from libs.helper import generate_text_hash
from models.dataset import Dataset, DocumentSegment
from models.dataset import Document as DatasetDocument
from models.enums import DataSourceType, DocumentCreatedFrom
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_moderation_fixtures import (
    RecordingProviderManager,
    make_failing_moderated_model,
)


def _ignore_created_file(file_id: str) -> None:
    del file_id


class _QAResponses:
    """Return model responses in mapping order, waiting for formatting to finish between responses."""

    def __init__(self, app: Flask, responses: Mapping[str, str | RuntimeError]) -> None:
        self._responses = responses
        self._previous_chunk = {chunk: previous for previous, chunk in pairwise(responses)}
        self._finished = {chunk: Event() for chunk in responses}
        self.completed_chunks: list[str] = []
        app.teardown_appcontext(self._record_completion)

    def generate(self, tenant_id: str, query: str, document_language: str) -> str:
        assert tenant_id == "tenant-1"
        assert document_language == "English"
        previous = self._previous_chunk.get(query)
        if previous is not None:
            assert self._finished[previous].wait(timeout=5), f"Timed out waiting for {previous}"
        g.qa_source_chunk = query
        response = self._responses[query]
        if isinstance(response, RuntimeError):
            raise response
        return response

    def _record_completion(self, _error: BaseException | None) -> None:
        # The formatter has finished writing its QA documents when its app context exits.
        chunk = g.pop("qa_source_chunk", None)
        if chunk is not None:
            self.completed_chunks.append(chunk)
            self._finished[chunk].set()


class TestQAIndexProcessor:
    @pytest.fixture
    def processor(self) -> QAIndexProcessor:
        return QAIndexProcessor()

    @pytest.fixture
    def dataset(self) -> Dataset:
        return Dataset(
            id="dataset-1",
            tenant_id="tenant-1",
            name="QA Dataset",
            created_by="user-1",
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            is_multimodal=True,
        )

    @pytest.fixture
    def dataset_document(self) -> DatasetDocument:
        return DatasetDocument(
            id="doc-1",
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name="qa.txt",
            created_from=DocumentCreatedFrom.WEB,
            created_by="user-1",
        )

    @pytest.fixture
    def process_rule(self) -> dict[str, object]:
        return {
            "mode": "custom",
            "rules": {"segmentation": {"max_tokens": 256, "chunk_overlap": 10, "separator": "\n"}},
        }

    @pytest.fixture
    def transform_qa_text(
        self, processor: QAIndexProcessor, process_rule: dict[str, object], sqlite_session: Session
    ) -> Callable[[Flask, str], list[Document]]:
        def transform(app: Flask, text: str) -> list[Document]:
            source = Document(page_content=text, metadata={"dataset_id": "dataset-1", "document_id": "doc-1"})
            with app.app_context():
                return processor.transform(
                    [source],
                    process_rule=process_rule,
                    tenant_id="tenant-1",
                    on_upload_file_created=_ignore_created_file,
                    session=sqlite_session,
                )

        return transform

    def test_transform_preview_generates_only_the_first_chunk(
        self,
        processor: QAIndexProcessor,
        process_rule: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(
            app, {"First <chunk>": "Q1: Pears?\nA1: First.", "Second chunk": "Q1: Apples?\nA1: Second."}
        )
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))
        # Cleaning rewrites "<|" and "|>", and the leading symbol is removed before generation.
        source = Document(
            page_content=".First <|chunk|>\nSecond chunk", metadata={"dataset_id": "dataset-1", "document_id": "doc-1"}
        )

        with app.app_context():
            result = processor.transform(
                [source],
                process_rule=process_rule,
                preview=True,
                tenant_id="tenant-1",
                on_upload_file_created=_ignore_created_file,
                doc_language="English",
                session=sqlite_session,
            )

        assert model.completed_chunks == ["First <chunk>"]
        assert [(doc.page_content, doc.metadata["answer"]) for doc in result] == [("Pears?", "First.")]

    @pytest.mark.parametrize("document_count", [2, 11])
    def test_transform_generates_pairs_for_every_document(
        self,
        processor: QAIndexProcessor,
        process_rule: dict[str, object],
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        document_count: int,
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(
            app,
            {
                f"Chunk {i}": f"Q1: Question {i}?\nA1: Answer {i}.\nQ2: Same question?\nA2: Same answer."
                for i in range(document_count)
            },
        )
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))

        with app.app_context():
            result = processor.transform(
                [
                    Document(page_content=f"Chunk {i}", metadata={"dataset_id": "dataset-1", "document_id": f"doc-{i}"})
                    for i in range(document_count)
                ],
                process_rule=process_rule,
                preview=False,
                tenant_id="tenant-1",
                on_upload_file_created=_ignore_created_file,
                session=sqlite_session,
            )

        assert [(doc.page_content, doc.metadata["answer"], doc.metadata["document_id"]) for doc in result] == [
            pair
            for i in range(document_count)
            for pair in (
                (f"Question {i}?", f"Answer {i}.", f"doc-{i}"),
                ("Same question?", "Same answer.", f"doc-{i}"),
            )
        ]

    def test_transform_skips_chunks_left_blank_by_symbol_removal(
        self, transform_qa_text: Callable[[Flask, str], list[Document]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(app, {"Only chunk": "Q1: Pears?\nA1: First."})
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))

        result = transform_qa_text(app, "...\n   \nOnly chunk")

        assert model.completed_chunks == ["Only chunk"]
        assert [(doc.page_content, doc.metadata["answer"]) for doc in result] == [("Pears?", "First.")]

    def test_transform_preserves_source_order_when_workers_finish_in_reverse(
        self, transform_qa_text: Callable[[Flask, str], list[Document]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(
            app,
            {
                "Third chunk": "Q1: Apples?\nA1: Third.",
                "Second chunk": "Q1: Lemons?\nA1: Second.",
                "First chunk": "Q1: Pears?\nA1: First.\nQ2: Bananas?\nA2: Also first.",
            },
        )
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))

        result = transform_qa_text(app, "First chunk\nSecond chunk\nThird chunk")

        assert model.completed_chunks == ["Third chunk", "Second chunk", "First chunk"]
        assert [(doc.page_content, doc.metadata["answer"]) for doc in result] == [
            ("Pears?", "First."),
            ("Bananas?", "Also first."),
            ("Lemons?", "Second."),
            ("Apples?", "Third."),
        ]

    @pytest.mark.parametrize(
        "response",
        [pytest.param(RuntimeError("llm failure"), id="generation-error"), pytest.param("", id="zero-pairs")],
    )
    def test_transform_keeps_other_chunks_when_one_yields_no_pairs(
        self,
        transform_qa_text: Callable[[Flask, str], list[Document]],
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        response: str | RuntimeError,
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(
            app,
            {
                "First chunk": "Q1: First?\nA1: Kept first.",
                "Second chunk": response,
                "Third chunk": "Q1: Third?\nA1: Kept third.",
            },
        )
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))

        result = transform_qa_text(app, "First chunk\nSecond chunk\nThird chunk")

        assert model.completed_chunks == ["First chunk", "Second chunk", "Third chunk"]
        assert [(doc.page_content, doc.metadata["answer"]) for doc in result] == [
            ("First?", "Kept first."),
            ("Third?", "Kept third."),
        ]
        expected_error = (
            "core.rag.index_processor.processor.qa_index_processor",
            logging.ERROR,
            "Failed to format qa document",
        )
        assert caplog.record_tuples == ([expected_error] if isinstance(response, RuntimeError) else [])

    def test_transform_preserves_single_chunk_output(
        self, transform_qa_text: Callable[[Flask, str], list[Document]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = Flask(__name__)
        model = _QAResponses(app, {"Only chunk": "Q1: Pears?\nA1: First.\nQ2: Apples?\nA2: Second."})
        monkeypatch.setattr(LLMGenerator, "generate_qa_document", staticmethod(model.generate))

        result = transform_qa_text(app, "Only chunk")

        assert model.completed_chunks == ["Only chunk"]
        assert [(doc.page_content, doc.metadata["answer"]) for doc in result] == [
            ("Pears?", "First."),
            ("Apples?", "Second."),
        ]
        assert len({doc.metadata["doc_id"] for doc in result}) == 2
        for doc in result:
            assert doc.metadata["dataset_id"] == "dataset-1"
            assert doc.metadata["document_id"] == "doc-1"
            assert doc.metadata["doc_hash"] == generate_text_hash(doc.page_content)

    def test_load_creates_vectors_for_high_quality_dataset(
        self, processor: QAIndexProcessor, dataset: Dataset, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        docs = [Document(page_content="Q1", metadata={"answer": "A1"})]
        multimodal_docs = [AttachmentDocument(page_content="image", metadata={})]

        with patch("core.rag.index_processor.processor.qa_index_processor.Vector") as mock_vector_cls:
            vector = mock_vector_cls.return_value
            processor.load(dataset, docs, multimodal_documents=multimodal_docs, session=session)

        mock_vector_cls.assert_called_once_with(dataset, session=session)
        vector.create.assert_called_once_with(docs)
        vector.create_multimodal.assert_called_once_with(multimodal_docs)

    def test_load_skips_vector_for_non_high_quality(
        self, processor: QAIndexProcessor, dataset: Dataset, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        dataset.indexing_technique = IndexTechniqueType.ECONOMY
        docs = [Document(page_content="Q1", metadata={"answer": "A1"})]

        with patch("core.rag.index_processor.processor.qa_index_processor.Vector") as mock_vector_cls:
            processor.load(dataset, docs, session=session)

        mock_vector_cls.assert_not_called()

    def test_clean_handles_summary_deletion_and_vector_cleanup(
        self,
        processor: QAIndexProcessor,
        dataset: Dataset,
        sqlite_session: Session,
    ) -> None:
        matching_segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id="doc-1",
            position=1,
            content="Q1",
            word_count=1,
            tokens=1,
            created_by="user-1",
            index_node_id="node-1",
        )
        other_node_segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id="doc-1",
            position=2,
            content="Q2",
            word_count=1,
            tokens=1,
            created_by="user-1",
            index_node_id="node-2",
        )
        other_dataset_segment = DocumentSegment(
            tenant_id="tenant-2",
            dataset_id="dataset-2",
            document_id="doc-2",
            position=1,
            content="Q3",
            word_count=1,
            tokens=1,
            created_by="user-2",
            index_node_id="node-1",
        )
        sqlite_session.add_all([matching_segment, other_node_segment, other_dataset_segment])
        sqlite_session.commit()

        with (
            patch(
                "core.rag.index_processor.processor.qa_index_processor.SummaryIndexAdapter.delete_summaries_for_segments"
            ) as mock_summary,
            patch("core.rag.index_processor.processor.qa_index_processor.Vector") as mock_vector_cls,
        ):
            vector = mock_vector_cls.return_value
            processor.clean(dataset, ["node-1"], delete_summaries=True, session=sqlite_session)

        mock_summary.assert_called_once_with(dataset, [matching_segment.id], session=sqlite_session)
        vector.delete_by_ids.assert_called_once_with(["node-1"])

    def test_clean_handles_dataset_wide_cleanup(
        self, processor: QAIndexProcessor, dataset: Dataset, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        with (
            patch(
                "core.rag.index_processor.processor.qa_index_processor.SummaryIndexAdapter.delete_summaries_for_segments"
            ) as mock_summary,
            patch("core.rag.index_processor.processor.qa_index_processor.Vector") as mock_vector_cls,
        ):
            vector = mock_vector_cls.return_value
            processor.clean(dataset, None, delete_summaries=True, session=session)

        mock_summary.assert_called_once_with(dataset, None, session=session)
        vector.delete.assert_called_once()

    def test_index_adds_documents_and_vectors_for_high_quality(
        self,
        processor: QAIndexProcessor,
        dataset: Dataset,
        dataset_document: DatasetDocument,
        sqlite_session: Session,
    ) -> None:
        session = sqlite_session
        phase_events: list[str] = []
        event.listen(session, "after_commit", lambda _session: phase_events.append("commit"))
        chunks = {"qa_chunks": [{"question": "Q1", "answer": "A1"}, {"question": "Q2", "answer": "A2"}]}

        with (
            patch("core.rag.index_processor.processor.qa_index_processor.DatasetDocumentStore") as mock_store_cls,
            patch(
                "core.rag.index_processor.processor.qa_index_processor.calculate_segment_token_counts"
            ) as mock_token_counter,
            patch("core.rag.index_processor.processor.qa_index_processor.Vector") as mock_vector_cls,
        ):
            mock_token_counter.side_effect = lambda **_kwargs: phase_events.append("count") or [11, 22]
            mock_store_cls.return_value.add_documents.side_effect = lambda **_kwargs: phase_events.append("store")
            mock_vector_cls.return_value.create.side_effect = lambda _documents: phase_events.append("vector")
            processor.index(dataset, dataset_document, chunks, session)

        assert phase_events == ["count", "store", "commit", "vector"]
        documents = mock_token_counter.call_args.kwargs["documents"]
        assert [(document.page_content, document.metadata["answer"]) for document in documents] == [
            ("Q1", "A1"),
            ("Q2", "A2"),
        ]
        mock_token_counter.assert_called_once_with(dataset=dataset, documents=documents)
        mock_store_cls.return_value.add_documents.assert_called_once_with(
            session=session,
            docs=documents,
            token_counts=[11, 22],
            save_child=False,
        )
        mock_vector_cls.return_value.create.assert_called_once()

    def test_index_requires_high_quality(
        self,
        processor: QAIndexProcessor,
        dataset: Dataset,
        dataset_document: DatasetDocument,
        sqlite_session: Session,
    ) -> None:
        session = sqlite_session
        dataset.indexing_technique = IndexTechniqueType.ECONOMY
        chunks = {"qa_chunks": [{"question": "Q1", "answer": "A1"}]}

        with (
            patch("core.rag.index_processor.processor.qa_index_processor.DatasetDocumentStore"),
            patch(
                "core.rag.index_processor.processor.qa_index_processor.calculate_segment_token_counts",
                return_value=[0],
            ),
        ):
            with pytest.raises(ValueError, match="must be high quality"):
                processor.index(dataset, dataset_document, chunks, session)

    def test_format_preview_returns_qa_preview(self, processor: QAIndexProcessor) -> None:
        preview = processor.format_preview({"qa_chunks": [{"question": "Q1", "answer": "A1"}]})

        assert preview == {
            "chunk_structure": "qa_model",
            "qa_preview": [{"question": "Q1", "answer": "A1"}],
            "total_segments": 1,
        }

    def test_generate_summary_preview_returns_input(self, processor: QAIndexProcessor, sqlite_session: Session) -> None:
        preview_items = [PreviewDetail(content="Q1")]
        assert (
            processor.generate_summary_preview("tenant-1", preview_items, {"enable": False}, session=sqlite_session)
            is preview_items
        )

    def test_format_split_text_extracts_question_answer_pairs(self, processor: QAIndexProcessor) -> None:
        parsed = processor._format_split_text("Q1: First?\nA1: One.\nQ2: Second?\nA2: Two.\n")

        assert parsed == [{"question": "First?", "answer": "One."}, {"question": "Second?", "answer": "Two."}]


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("phase", ["input", "output"])
@pytest.mark.parametrize("unavailable", [False, True])
@pytest.mark.parametrize("document_count", [1, 25])
def test_qa_transform_propagates_model_moderation_failures(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    preview: bool,
    phase: ModerationPhase,
    unavailable: bool,
    document_count: int,
) -> None:
    model, provider = make_failing_moderated_model(phase=phase, unavailable=unavailable)

    class BoundManager(ModelManager):
        @override
        def get_default_model_instance(self, tenant_id: str, model_type: ModelType) -> ModelInstance:
            assert tenant_id == model.provider_model_bundle.configuration.tenant_id
            assert model_type == ModelType.LLM
            return model

    manager = BoundManager(RecordingProviderManager(model.provider_model_bundle))
    monkeypatch.setattr(ModelManager, "for_tenant", lambda **_kwargs: manager)
    process_rule = {
        "mode": "custom",
        "rules": {"segmentation": {"max_tokens": 256, "chunk_overlap": 0, "separator": "\n"}},
    }
    with Flask(__name__).app_context(), pytest.raises(ModerationInvocationError) as rejected:
        QAIndexProcessor().transform(
            [Document(page_content="content", metadata={}) for _index in range(document_count)],
            session=sqlite_session,
            tenant_id="test-tenant-id",
            process_rule=process_rule,
            on_upload_file_created=_ignore_created_file,
            preview=preview,
        )
    assert rejected.value.error_code == ("moderation_unavailable" if unavailable else "moderation_rejected")
    expected_invocations = 0 if phase == "input" else 1 if preview else min(document_count, 10)
    assert provider.invocations == expected_invocations
    assert len(model.reservations) == expected_invocations
    if model.reservations:
        assert model.reservations[0].commits
