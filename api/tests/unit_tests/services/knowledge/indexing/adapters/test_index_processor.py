import uuid
from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from flask import Flask
from pydantic import JsonValue
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.workflow.nodes.knowledge_index.protocols import Preview, PreviewItem, QaPreview
from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import bind_account_loader
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, SegmentStatus
from repositories.file.upload_file_repository import UploadFileRepository
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from services.knowledge.documents.contracts import DocumentPersistenceInvalidStateError
from services.knowledge.entities.document import AttachmentDocument
from services.knowledge.entities.document import Document as IndexDocument
from services.knowledge.indexing.adapters import index_processor as index_processor_module
from services.knowledge.indexing.adapters import paragraph_index_processor as paragraph
from services.knowledge.indexing.adapters import qa_index_processor as qa
from services.knowledge.indexing.adapters.index_processor import IndexProcessor, IndexProcessorFactory
from services.knowledge.indexing.adapters.index_processor_base import BaseIndexProcessor
from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor
from services.knowledge.indexing.adapters.parent_child_index_processor import ParentChildIndexProcessor
from services.knowledge.indexing.adapters.qa_index_processor import QAIndexProcessor
from services.knowledge.indexing.errors import DocumentIsDeletedPausedError, DocumentIsPausedError
from services.vector_space_admission_service import VectorSpaceAdmissionService


@pytest.fixture
def admission() -> Iterator[Mock]:
    with patch.object(VectorSpaceAdmissionService, "ensure_pipeline_can_be_indexed", autospec=True) as check:
        yield check


@pytest.fixture
def processor(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> IndexProcessor:
    monkeypatch.setattr("configs.dify_config.VECTOR_STORE", "qdrant")
    return IndexProcessor(
        documents=SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory),
        segments=SQLAlchemySegmentRepository(session_factory=sqlite_session_factory),
        admission=VectorSpaceAdmissionService(),
        uploads=UploadFileRepository(session_factory=sqlite_session_factory),
    )


class TestIndexingAccountLookup:
    def test_indexes_attachments_with_the_registered_account_loader(
        self, processor: IndexProcessor, sqlite_session: Session, account_application_services: ApplicationServices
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
        attachment = AttachmentDocument(page_content="image", metadata={"doc_id": "image-1"})

        with (
            app.app_context(),
            patch.object(ParagraphIndexProcessor, "_get_content_files", return_value=[attachment]) as content_files,
            patch("repositories.knowledge.segments.segment_repository.DatasetDocumentStore", new=Mock()),
            patch("services.knowledge.indexing.adapters.paragraph_index_processor.Vector", new=Mock()),
            patch(
                "services.knowledge.indexing.adapters.paragraph_index_processor.calculate_segment_token_counts",
                return_value=[1],
            ),
        ):
            result = processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=document.id,
                chunks={"general_chunks": [{"content": "Image content"}]},
                batch="batch-1",
            )

        assert result["display_status"] == "completed"
        assert content_files.call_args.kwargs["current_user"].id == account.id
        assert isinstance(content_files.call_args.kwargs["uploads"], UploadFileRepository)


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
    session.commit()
    return dataset, document


@pytest.mark.parametrize("concurrent", [False, True])
def test_pipeline_publishes_initial_vector_route_with_document_completion(
    processor: IndexProcessor, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], concurrent: bool
) -> None:
    qdrant = pytest.importorskip("dify_vdb_qdrant.qdrant_vector")
    dataset, document = _persist_dataset_and_document(sqlite_session)
    dataset_id, document_id = dataset.id, document.id
    winner = '{"type":"weaviate","vector_store":{"class_prefix":"other"}}'

    def create(_vector: object, _documents: object) -> None:
        if concurrent:
            with sqlite_session_factory.begin() as session:
                session.get_one(Dataset, dataset_id).index_struct = winner

    def run() -> None:
        processor.index_and_clean(
            dataset_id=dataset_id,
            document_id=document_id,
            original_document_id="",
            chunks=["content"],
            batch="batch-1",
        )

    with (
        Flask(__name__).app_context(),
        patch.object(qdrant.qdrant_client, "QdrantClient"),
        patch.object(qdrant.dify_config, "QDRANT_URL", "http://localhost:6333"),
        patch(
            "services.knowledge.indexing.adapters.paragraph_index_processor.calculate_segment_token_counts",
            return_value=[1],
        ),
        patch("services.knowledge.indexing.adapters.paragraph_index_processor.Vector.create", new=create),
    ):
        if concurrent:
            with pytest.raises(DocumentPersistenceInvalidStateError):
                run()
        else:
            run()
    with sqlite_session_factory() as session:
        stored = session.get_one(Dataset, dataset_id)
        completed = session.get_one(Document, document_id).indexing_status == "completed"
        assert completed is not concurrent
        if concurrent:
            assert stored.index_struct == winner
        else:
            assert stored.index_struct_dict == {
                "type": "qdrant",
                "vector_store": {"class_prefix": Dataset.gen_collection_name_by_id(dataset_id)},
            }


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
        self, processor: IndexProcessor, chunk_structure: str, chunks: JsonValue, expected: Preview
    ) -> None:
        assert processor.format_preview(chunk_structure, chunks) == expected

    def test_index_and_clean_ends_transactions_around_index_io(
        self,
        sqlite_session: Session,
        processor: IndexProcessor,
        admission: Mock,
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Real segment writes must be visible and the connection returned before vector publication."""
        dataset, document = _persist_dataset_and_document(sqlite_session)
        chunks = ["content"]
        published: list[str] = []

        class VectorBackend:
            def __init__(self, dataset: Dataset, *, vector_type: str) -> None:
                assert dataset.id == document.dataset_id
                assert vector_type == "qdrant"
                assert isinstance(sqlite_engine.pool, QueuePool)
                assert sqlite_engine.pool.checkedout() == 0

            def create(self, documents: list[IndexDocument]) -> None:
                assert isinstance(sqlite_engine.pool, QueuePool)
                assert sqlite_engine.pool.checkedout() == 0
                with sqlite_session_factory() as verifier:
                    row = verifier.scalars(select(DocumentSegment)).one()
                    assert row.document_id == document.id
                    assert row.index_node_id == documents[0].metadata["doc_id"]
                    published.append(row.content)

        monkeypatch.setattr(paragraph, "Vector", VectorBackend)
        monkeypatch.setattr(paragraph, "calculate_segment_token_counts", lambda **_kwargs: [1])
        processor.index_and_clean(
            dataset_id=dataset.id, document_id=document.id, original_document_id="", chunks=chunks, batch="batch-1"
        )
        assert published == chunks
        admission.assert_called_once()
        arguments = admission.call_args.kwargs
        assert arguments["dataset"].id == dataset.id
        assert arguments["document_id"] == document.id
        assert arguments["chunks"] is chunks
        assert not arguments["include_summaries"]
        sqlite_session.refresh(document)
        assert document.indexing_status == "completed"

    @pytest.mark.parametrize("qa_mode", [False, True])
    @pytest.mark.parametrize("change", ["delete", "pause", "archive", "disable"])
    def test_pipeline_rechecks_document_after_token_count(
        self,
        sqlite_session: Session,
        processor: IndexProcessor,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        qa_mode: bool,
        change: str,
    ) -> None:
        """Changing eligibility during model I/O must prevent both SQL and vector publication."""
        dataset, document = _persist_dataset_and_document(sqlite_session)
        if qa_mode:
            dataset.chunk_structure = IndexStructureType.QA_INDEX
            sqlite_session.commit()

        def count(**_kwargs: object) -> list[int]:
            with sqlite_session_factory.begin() as other:
                current = other.get_one(Document, document.id)
                if change == "delete":
                    other.delete(current)
                elif change == "pause":
                    current.is_paused = True
                elif change == "archive":
                    current.archived = True
                else:
                    current.enabled = False
            return [1]

        module = qa if qa_mode else paragraph
        monkeypatch.setattr(module, "calculate_segment_token_counts", count)
        monkeypatch.setattr(module, "Vector", lambda *_args, **_kwargs: pytest.fail("invalid vector write"))
        with pytest.raises(DocumentIsPausedError if change == "pause" else DocumentIsDeletedPausedError):
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id="",
                chunks={"qa_chunks": [{"question": "Q", "answer": "A"}]} if qa_mode else ["content"],
                batch="batch-1",
            )
        assert sqlite_session.scalar(select(DocumentSegment)) is None

    @pytest.mark.parametrize("change", ["pause", "disable", "archive", "pause_during_count"])
    def test_invalid_replacement_preserves_segments_and_vector_points(
        self, sqlite_session: Session, processor: IndexProcessor, monkeypatch: pytest.MonkeyPatch, change: str
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        document.is_paused = change == "pause"
        document.enabled = change != "disable"
        document.archived = change == "archive"
        segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=1,
            content="old",
            word_count=1,
            tokens=1,
            created_by=dataset.created_by,
            index_node_id="old-node",
            status=SegmentStatus.COMPLETED,
        )
        sqlite_session.add(segment)
        sqlite_session.commit()

        def count(**_kwargs: object) -> list[int]:
            assert change == "pause_during_count"
            document.is_paused = True
            sqlite_session.commit()
            return [1]

        monkeypatch.setattr(paragraph, "calculate_segment_token_counts", count)
        with patch.object(index_processor_module, "delete_index_entries") as delete_entries:
            with pytest.raises(DocumentIsPausedError if change.startswith("pause") else DocumentIsDeletedPausedError):
                processor.index_and_clean(
                    dataset_id=dataset.id,
                    document_id=document.id,
                    original_document_id=document.id,
                    chunks=["replacement"],
                    batch="batch",
                )
            delete_entries.assert_not_called()
        sqlite_session.expire_all()
        assert sqlite_session.scalars(select(DocumentSegment)).one().content == "old"

    def test_index_and_clean_skips_admission_for_replacement_without_existing_vector_points(
        self, sqlite_session: Session, processor: IndexProcessor, admission: Mock
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        with patch.object(ParagraphIndexProcessor, "index") as backend:
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=document.id,
                chunks={"general_chunks": ["content"]},
                batch="batch-1",
            )
        backend.assert_called_once()
        admission.assert_not_called()

    def test_index_and_clean_scopes_replacement_queries_to_dataset_owner(
        self, sqlite_session: Session, processor: IndexProcessor, admission: Mock
    ) -> None:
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
        sqlite_session.commit()

        with (
            patch(
                "services.knowledge.indexing.adapters.index_processor.IndexProcessorFactory"
            ) as index_processor_factory,
            patch.object(index_processor_module, "delete_index_entries") as delete_entries,
        ):
            index_backend = index_processor_factory.return_value.init_index_processor.return_value
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=original_document.id,
                chunks=["replacement"],
                batch="batch-1",
            )

        sqlite_session.expunge(segment)
        sqlite_session.refresh(document)
        assert sqlite_session.get(DocumentSegment, segment.id) is None
        assert sqlite_session.get(DocumentSegment, control_segment.id) is control_segment
        stored_document = sqlite_session.get(Document, document.id)
        assert stored_document is not None
        assert stored_document.indexing_status == "completed"
        delete_entries.assert_called_once()
        assert delete_entries.call_args.args[0].id == dataset.id
        assert delete_entries.call_args.kwargs["vector_node_ids"] == ["node-1"]
        index_backend.index.assert_called_once()
        assert index_backend.index.call_args.args[1].id == document.id
        admission.assert_not_called()

    def test_get_preview_output_scopes_document_to_dataset_owner(
        self, sqlite_session: Session, processor: IndexProcessor
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        expected_preview = Preview(chunk_structure="text_model", total_segments=0)

        with patch.object(processor, "format_preview", return_value=expected_preview):
            result = processor.get_preview_output(
                chunks={},
                dataset_id=dataset.id,
                document_id=document.id,
                chunk_structure="text_model",
                summary_index_setting=None,
            )

        assert result is expected_preview

    def test_preview_summary_workers_share_a_file_reader_without_sessions(
        self, sqlite_session: Session, processor: IndexProcessor
    ) -> None:
        dataset, _ = _persist_dataset_and_document(
            sqlite_session,
            summary_index_setting={"enable": True},
        )
        preview = Preview(
            chunk_structure="text_model",
            total_segments=2,
            preview=[PreviewItem(content="chunk-1"), PreviewItem(content="chunk-2")],
        )

        def generate_summary(*_args: object, **kwargs: object) -> tuple[str, None]:
            assert isinstance(kwargs["files"], UploadFileRepository)
            assert "session" not in kwargs
            return "summary", None

        with (
            patch.object(processor, "format_preview", return_value=preview),
            Flask(__name__).app_context(),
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
            )

        assert all(item.summary == "summary" for item in result.preview)
        assert generate_summary.call_count == 2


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
