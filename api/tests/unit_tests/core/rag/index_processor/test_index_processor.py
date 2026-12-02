import json
import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, create_autospec, patch

import pytest
from flask import Flask
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor import index_processor as index_processor_module
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor import IndexProcessorFactory
from core.rag.index_processor.processor.paragraph_index_processor import ParagraphIndexProcessor
from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
from core.rag.index_processor.processor.qa_index_processor import QAIndexProcessor
from core.rag.models.document import AttachmentDocument
from core.workflow.nodes.knowledge_index.protocols import Preview, PreviewItem
from extensions.application_services.datasets import build_pipeline_index_processor
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import bind_account_loader
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import (
    ChildChunk,
    Dataset,
    Document,
    DocumentSegment,
    DocumentSegmentSummary,
    SegmentAttachmentBinding,
)
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from models.model import UploadFile
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.locks import KnowledgeIndexingLease
from tests.helpers.unit.model_factories import make_upload_file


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
            result = build_pipeline_index_processor().index_and_clean(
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
    def test_format_preview_supports_qa_preview_shape(self) -> None:
        preview = build_pipeline_index_processor().format_preview(
            "qa_model",
            {"qa_chunks": [{"question": "Q1", "answer": "A1"}]},
        )

        assert preview.chunk_structure == "qa_model"
        assert preview.total_segments == 1
        assert len(preview.qa_preview) == 1
        assert preview.qa_preview[0].question == "Q1"
        assert preview.qa_preview[0].answer == "A1"

    @pytest.mark.parametrize("leased", [False, True])
    def test_index_and_clean_ends_transactions_around_index_io(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], leased: bool
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        phase_events: list[str] = []
        event.listen(sqlite_session, "after_commit", lambda _session: phase_events.append("commit"))

        index_processor = MagicMock()
        index_processor.index.side_effect = lambda *args: phase_events.append("index")
        lease = create_autospec(KnowledgeIndexingLease, instance=True, spec_set=True) if leased else None
        processor = build_pipeline_index_processor(lease=lease)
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
        sqlite_session.commit()
        if leased:
            assert document.indexing_status == IndexingStatus.INDEXING
            assert document.completed_at is None
            repo = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
            ref = DatasetRef(dataset.tenant_id, dataset.id).document(document.id)
            repo.finish_pipeline_execution(ref, document.pipeline_execution_log_id, document.processing_started_at)
            sqlite_session.refresh(document)
        assert document.indexing_status == IndexingStatus.COMPLETED
        assert document.completed_at is not None
        admission_service.ensure_pipeline_can_be_indexed.assert_called_once_with(
            dataset=dataset,
            document_id=document.id,
            chunk_structure=dataset.chunk_structure,
            chunks=chunks,
            include_summaries=False,
            session=sqlite_session,
        )

    def test_index_and_clean_skips_admission_for_replacement_without_existing_vector_points(
        self, sqlite_session: Session
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        index_processor = MagicMock()
        processor = build_pipeline_index_processor()
        chunks = {"general_chunks": ["content"]}

        with (
            patch("core.rag.index_processor.index_processor.VectorSpaceAdmissionService") as admission_service_class,
            patch("core.rag.index_processor.index_processor.IndexProcessorFactory") as index_processor_factory,
        ):
            index_processor_factory.return_value.init_index_processor.return_value = index_processor
            processor.index_and_clean(
                dataset_id=dataset.id,
                document_id=document.id,
                original_document_id=document.id,
                chunks=chunks,
                batch="batch-1",
                session=sqlite_session,
            )

        admission_service_class.assert_not_called()

    @pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.PARENT_CHILD_INDEX])
    def test_index_and_clean_scopes_replacement_queries_to_dataset_owner(
        self, sqlite_session: Session, doc_form: IndexStructureType
    ) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session)
        dataset.index_struct = '{"type":"pgvector"}'
        original_document = Document(
            id=str(uuid.uuid4()),
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            position=2,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name="Original document",
            doc_form=doc_form,
            created_from=DocumentCreatedFrom.RAG_PIPELINE,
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
            index_node_id=None,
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
        upload = make_upload_file(tenant_id=dataset.tenant_id, key="old-attachment")
        unrelated = make_upload_file(tenant_id=dataset.tenant_id, key="keep")
        unrelated_id = unrelated.id
        original_document.data_source_info = json.dumps({"_pending_upload_cleanup_ids": [unrelated_id]})
        attachment_id = upload.id
        attachment = SegmentAttachmentBinding(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=original_document.id,
            segment_id=str(uuid.uuid4()),  # The old segment has already been removed.
            attachment_id=attachment_id,
        )
        summary = DocumentSegmentSummary(
            dataset_id=dataset.id,
            document_id=original_document.id,
            chunk_id=segment.id,
            summary_content="previous summary",
            summary_index_node_id="summary-node",
        )
        child = ChildChunk(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=original_document.id,
            segment_id=segment.id,
            position=1,
            content="child",
            created_by=dataset.created_by,
            word_count=1,
            index_node_id="child-node",
            index_node_hash="hash",
        )
        old_segment_id, summary_id, attachment_binding_id, child_id = segment.id, summary.id, attachment.id, child.id
        sqlite_session.add_all(
            [original_document, segment, control_segment, summary, attachment, child, upload, unrelated]
        )
        sqlite_session.flush()

        processor = build_pipeline_index_processor()
        with (
            patch("services.file_adapters.storage.delete") as delete_blob,
            patch("services.knowledge.indexing.adapters.cleanup.delete_index_entries") as delete_entries,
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

        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegment, old_segment_id) is None
        assert sqlite_session.get(DocumentSegment, control_segment.id) is control_segment
        stored_document = sqlite_session.get(Document, document.id)
        assert stored_document is not None
        assert stored_document.indexing_status == "completed"
        assert sqlite_session.get(ChildChunk, child_id) is None
        assert sqlite_session.get(DocumentSegmentSummary, summary_id) is None
        assert sqlite_session.get(SegmentAttachmentBinding, attachment_binding_id) is None
        assert original_document.pipeline_upload_cleanup_ids is None
        assert sqlite_session.get(UploadFile, attachment_id) is None
        assert sqlite_session.get(UploadFile, unrelated_id) is not None
        delete_blob.assert_called_once_with("old-attachment")
        assert delete_entries.call_args.kwargs["vector_node_ids"] == (
            ["summary-node", "child-node"] if doc_form == IndexStructureType.PARENT_CHILD_INDEX else ["summary-node"]
        )
        index_backend.index.assert_called_once_with(dataset, document, {}, sqlite_session)
        admission_service_class.assert_not_called()

    def test_get_preview_output_scopes_document_to_dataset_owner(self, sqlite_session: Session) -> None:
        dataset, document = _persist_dataset_and_document(sqlite_session, indexing_technique=IndexTechniqueType.ECONOMY)
        processor = build_pipeline_index_processor()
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
        processor = build_pipeline_index_processor()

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


class TestIndexProcessorFactory:
    def test_requires_index_type(self) -> None:
        factory = IndexProcessorFactory(index_type=None)

        with pytest.raises(ValueError, match="Index type must be specified"):
            factory.init_index_processor()

    def test_builds_paragraph_processor(self) -> None:
        factory = IndexProcessorFactory(index_type=IndexStructureType.PARAGRAPH_INDEX)

        processor = factory.init_index_processor()

        assert isinstance(processor, ParagraphIndexProcessor)

    def test_builds_qa_processor(self) -> None:
        factory = IndexProcessorFactory(index_type=IndexStructureType.QA_INDEX)

        processor = factory.init_index_processor()

        assert isinstance(processor, QAIndexProcessor)

    def test_builds_parent_child_processor(self) -> None:
        factory = IndexProcessorFactory(index_type=IndexStructureType.PARENT_CHILD_INDEX)

        processor = factory.init_index_processor()

        assert isinstance(processor, ParentChildIndexProcessor)

    def test_rejects_unsupported_index_type(self) -> None:
        factory = IndexProcessorFactory(index_type="unsupported")

        with pytest.raises(ValueError, match="is not supported"):
            factory.init_index_processor()
