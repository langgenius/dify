import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from flask import Flask
from pydantic import JsonValue
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from core.rag.datasource.keyword.jieba import jieba as jieba_module
from core.rag.datasource.keyword.jieba.jieba import Jieba
from core.rag.index_processor import index_processor as index_processor_module
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor import IndexProcessor, IndexProcessorFactory
from core.rag.index_processor.index_processor_base import BaseIndexProcessor
from core.rag.index_processor.processor.paragraph_index_processor import ParagraphIndexProcessor
from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
from core.rag.index_processor.processor.qa_index_processor import QAIndexProcessor
from core.rag.models.document import AttachmentDocument
from core.workflow.nodes.knowledge_index.protocols import Preview, PreviewItem, QaPreview
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import bind_account_loader
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import ChildChunk, Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, SegmentStatus
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_dataset, make_document


class TestIndexingAccountLookup:
    def test_indexes_attachments_with_the_registered_account_loader(
        self, sqlite_session: Session, account_application_services: ApplicationServices
    ) -> None:
        app = Flask(__name__)
        bind_account_loader(app, account_application_services.accounts.identity.load_user)
        dataset, document = _persist_dataset_and_document(sqlite_session)
        account = Account(name="Creator", email="creator@example.com")
        account.id = document.created_by
        tenant = Tenant(name="Creator workspace")
        tenant.id = dataset.tenant_id
        sqlite_session.add_all(
            [
                account,
                tenant,
                TenantAccountJoin(
                    tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER, current=True
                ),
            ]
        )
        sqlite_session.commit()
        attachment = AttachmentDocument(page_content="image", metadata={})

        with (
            app.app_context(),
            patch.object(ParagraphIndexProcessor, "_get_content_files", return_value=[attachment]) as content_files,
            patch("core.rag.index_processor.processor.paragraph_index_processor.DatasetDocumentStore", new=Mock()),
            patch("core.rag.index_processor.processor.paragraph_index_processor.Vector", new=Mock()),
            patch(
                "core.rag.index_processor.processor.paragraph_index_processor.calculate_segment_token_counts",
                return_value=[1],
            ),
        ):
            result = IndexProcessor().index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=document.id,
                chunks={"general_chunks": [{"content": "Image content"}]},
                batch="batch-1",
                session=sqlite_session,
            )

        assert result["display_status"] == "completed"
        assert content_files.call_args.kwargs["current_user"].id == account.id
        assert content_files.call_args.kwargs["session"] is sqlite_session


def _persist_dataset_and_document(
    session: Session,
    *,
    indexing_technique: IndexTechniqueType = IndexTechniqueType.HIGH_QUALITY,
    summary_index_setting: dict[str, object] | None = None,
) -> tuple[Dataset, Document]:
    tenant_id = str(uuid.uuid4())
    created_by = str(uuid.uuid4())
    dataset = Dataset(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name="Dataset",
        data_source_type=DataSourceType.UPLOAD_FILE,
        indexing_technique=indexing_technique,
        chunk_structure="text_model",
        summary_index_setting=summary_index_setting,
        created_by=created_by,
    )
    document = Document(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name="Document",
        created_from=DocumentCreatedFrom.WEB,
        created_by=created_by,
        doc_language="English",
    )
    session.add_all([dataset, document])
    session.flush()
    return dataset, document


class TestIndexProcessor:
    @pytest.mark.parametrize(
        ("chunk_structure", "chunks", "expected"),
        [
            pytest.param(
                "qa_model",
                {"qa_chunks": [{"question": "Q1", "answer": "A1"}]},
                Preview(
                    chunk_structure="qa_model",
                    total_segments=1,
                    qa_preview=[QaPreview(question="Q1", answer="A1")],
                ),
                id="qa",
            ),
            pytest.param(
                "text_model",
                ["chunk-1", "chunk-2"],
                Preview(
                    chunk_structure="text_model",
                    total_segments=2,
                    preview=[PreviewItem(content="chunk-1"), PreviewItem(content="chunk-2")],
                ),
                id="paragraph",
            ),
            pytest.param(
                "hierarchical_model",
                {
                    "parent_mode": "full-doc",
                    "parent_child_chunks": [{"parent_content": "parent", "child_contents": ["child-1", "child-2"]}],
                },
                Preview(
                    chunk_structure="hierarchical_model",
                    total_segments=1,
                    parent_mode="full-doc",
                    preview=[PreviewItem(content="parent", child_chunks=["child-1", "child-2"])],
                ),
                id="parent-child",
            ),
        ],
    )
    def test_format_preview_supports_every_chunk_structure(
        self, chunk_structure: str, chunks: JsonValue, expected: Preview
    ) -> None:
        assert IndexProcessor().format_preview(chunk_structure, chunks) == expected

    def test_index_and_clean_ends_transactions_around_index_io(self, sqlite_session: Session) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        phase_events: list[str] = []
        event.listen(sqlite_session, "after_commit", lambda _session: phase_events.append("commit"))

        index_processor = MagicMock()
        index_processor.index.side_effect = lambda *args: phase_events.append("index")
        processor = IndexProcessor()
        admission_service = MagicMock()
        chunks = {"general_chunks": ["content"]}

        with (
            patch(
                "core.rag.index_processor.index_processor.VectorSpaceAdmissionService",
                return_value=admission_service,
            ),
            patch("core.rag.index_processor.index_processor.IndexProcessorFactory") as index_processor_factory,
        ):
            index_processor_factory.return_value.init_index_processor.return_value = index_processor
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id="",
                chunks=chunks,
                batch="batch-1",
                session=sqlite_session,
            )

        assert phase_events == ["commit", "index", "commit"]
        admission_service.ensure_pipeline_can_be_indexed.assert_called_once_with(
            dataset=dataset,
            document_id=document.id,
            chunk_structure=dataset.chunk_structure,
            chunks=chunks,
            include_summaries=False,
            session=sqlite_session,
        )

    def test_index_and_clean_scopes_replacement_queries_to_dataset_owner(self, sqlite_session: Session) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        original_document = Document(
            id=str(uuid.uuid4()),
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            position=2,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name="Original document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=dataset.created_by,
        )
        segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=original_document.id,
            position=1,
            content="old content",
            word_count=3,
            tokens=3,
            created_by=dataset.created_by,
            index_node_id="node-1",
            status=SegmentStatus.COMPLETED,
        )
        control_segment = DocumentSegment(
            tenant_id=str(uuid.uuid4()),
            dataset_id=str(uuid.uuid4()),
            document_id=original_document.id,
            position=1,
            content="other tenant content",
            word_count=4,
            tokens=4,
            created_by=str(uuid.uuid4()),
            index_node_id="other-node",
            status=SegmentStatus.COMPLETED,
        )
        sqlite_session.add_all([original_document, segment, control_segment])
        sqlite_session.flush()

        processor = IndexProcessor()
        with (
            patch("core.rag.index_processor.index_processor.VectorSpaceAdmissionService") as admission_service_class,
            patch("core.rag.index_processor.index_processor.IndexProcessorFactory") as index_processor_factory,
        ):
            index_backend = index_processor_factory.return_value.init_index_processor.return_value
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=original_document.id,
                chunks={},
                batch="batch-1",
                session=sqlite_session,
            )

        assert sqlite_session.get(DocumentSegment, segment.id) is None
        assert sqlite_session.get(DocumentSegment, control_segment.id) is control_segment
        stored_document = sqlite_session.get(Document, document.id)
        assert stored_document is not None
        assert stored_document.indexing_status == "completed"
        index_backend.clean.assert_called_once_with(
            dataset,
            ["node-1"],
            with_keywords=True,
            delete_child_chunks=True,
            session=sqlite_session,
        )
        index_backend.index.assert_called_once_with(dataset, document, {}, sqlite_session)
        admission_service_class.assert_not_called()

    def test_get_preview_output_scopes_document_to_dataset_owner(self, sqlite_session: Session) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        processor = IndexProcessor()
        expected_preview = MagicMock()

        with patch.object(processor, "format_preview", return_value=expected_preview):
            result = processor.get_preview_output(
                chunks={},
                dataset_id=dataset.id,
                document_id=document.id,
                chunk_structure="text_model",
                summary_index_setting=None,
                session=sqlite_session,
            )

        assert result is expected_preview

    def test_preview_summary_workers_use_independent_sessions(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        dataset, _ = _persist_dataset_and_document(
            sqlite_session,
            summary_index_setting={"enable": True},
        )
        phase_events: list[str] = []
        event.listen(sqlite_session, "after_commit", lambda _session: phase_events.append("commit"))
        worker_sessions: list[Session] = []
        preview = Preview(
            chunk_structure="text_model",
            total_segments=2,
            preview=[PreviewItem(content="chunk-1"), PreviewItem(content="chunk-2")],
        )
        flask_app = SimpleNamespace(app_context=lambda: nullcontext())
        processor = IndexProcessor()

        def generate_summary(*_args: object, **kwargs: object) -> tuple[str, None]:
            phase_events.append("worker")
            session_value = kwargs["session"]
            assert isinstance(session_value, Session)
            worker_sessions.append(session_value)
            return "summary", None

        with (
            patch.object(processor, "format_preview", return_value=preview),
            patch(
                "core.rag.index_processor.index_processor.current_app",
                SimpleNamespace(_get_current_object=lambda: flask_app),
            ),
            patch.object(index_processor_module.session_factory, "create_session", sqlite_session_factory),
            patch.object(
                index_processor_module.ParagraphIndexProcessor,
                "generate_summary",
                side_effect=generate_summary,
            ) as generate_summary,
        ):
            result = processor.get_preview_output(
                chunks=[],
                dataset_id=dataset.id,
                document_id="",
                chunk_structure="text_model",
                summary_index_setting={"enable": True},
                session=sqlite_session,
            )

        assert all(item.summary == "summary" for item in result.preview)
        assert phase_events == ["commit", "worker", "worker"]
        call_sessions = [call.kwargs["session"] for call in generate_summary.call_args_list]
        assert all(call_session is not sqlite_session for call_session in call_sessions)
        assert call_sessions == worker_sessions


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
def test_pipeline_reindex_replaces_child_keywords_and_rows(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    technique: IndexTechniqueType,
) -> None:
    """Exercise the Pipeline parent-child entry point against real keyword rows."""
    apply_config_overrides(monkeypatch, KEYWORD_STORE="jieba", KEYWORD_DATA_SOURCE_TYPE="database")

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            return set(text.split())

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    dataset = make_dataset(indexing_technique=technique, chunk_structure=IndexStructureType.PARENT_CHILD_INDEX)
    document = make_document(
        doc_form=IndexStructureType.PARENT_CHILD_INDEX, dataset_id=dataset.id, tenant_id=dataset.tenant_id
    )
    sqlite_session.add_all([dataset, document])
    sqlite_session.commit()

    def hits(term: str) -> list[str]:
        with sqlite_session_factory() as reader:
            current_dataset = reader.get(Dataset, dataset.id)
            assert current_dataset is not None
            return [item.page_content for item in Jieba(current_dataset).search(term, session=reader)]

    processor = IndexProcessor()
    with (
        patch("core.rag.index_processor.index_processor.VectorSpaceAdmissionService") as admission,
        patch("core.rag.index_processor.processor.parent_child_index_processor.Vector") as vector,
        patch(
            "core.rag.index_processor.processor.parent_child_index_processor.load_account",
            return_value=Account(name="Creator", email="creator@example.com"),
        ),
        patch.object(ParentChildIndexProcessor, "_get_content_files", return_value=[]),
        patch(
            "core.rag.index_processor.processor.parent_child_index_processor.calculate_segment_token_counts",
            side_effect=lambda **kwargs: [1] * len(kwargs["documents"]),
        ),
        patch.object(index_processor_module.session_factory, "create_session", sqlite_session_factory),
    ):
        for prior_document_id, word in (("", "oldword"), (document.id, "newword")):
            result = processor.index_and_clean(
                dataset.id,
                document.id,
                prior_document_id,
                {"parent_child_chunks": [{"parent_content": "parent", "child_contents": [word]}]},
                "batch",
                session=sqlite_session,
            )
            sqlite_session.commit()
            assert result["display_status"] == "completed"
            assert hits(word) == [word]
        admission.return_value.ensure_pipeline_can_be_indexed.assert_called_once()
        if technique == IndexTechniqueType.ECONOMY:
            vector.assert_not_called()
        else:
            assert vector.return_value.create.call_count == 2

    assert hits("oldword") == []
    with sqlite_session_factory() as reader:
        children = reader.scalars(select(ChildChunk).where(ChildChunk.dataset_id == dataset.id)).all()
        parents = reader.scalars(select(DocumentSegment).where(DocumentSegment.dataset_id == dataset.id)).all()
        assert len(children) == len(parents) == 1
        assert children[0].content == "newword"
        assert children[0].segment_id == parents[0].id


class TestIndexProcessorFactory:
    @pytest.mark.parametrize(
        ("index_type", "processor_class"),
        [
            (IndexStructureType.PARAGRAPH_INDEX, ParagraphIndexProcessor),
            (IndexStructureType.QA_INDEX, QAIndexProcessor),
            (IndexStructureType.PARENT_CHILD_INDEX, ParentChildIndexProcessor),
        ],
    )
    def test_builds_the_processor_for_the_index_type(
        self, index_type: IndexStructureType, processor_class: type[BaseIndexProcessor]
    ) -> None:
        assert type(IndexProcessorFactory(index_type=index_type).init_index_processor()) is processor_class

    @pytest.mark.parametrize(
        ("index_type", "message"),
        [
            (None, r"^Index type must be specified\.$"),
            ("unsupported", r"^Index type unsupported is not supported\.$"),
        ],
    )
    def test_rejects_missing_or_unsupported_index_type(self, index_type: str | None, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            IndexProcessorFactory(index_type=index_type).init_index_processor()
