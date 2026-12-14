"""
Unit tests for clean_dataset_task.

This module tests the dataset cleanup task functionality including:
- Basic cleanup of documents and segments
- Vector database cleanup with IndexProcessorFactory
- Storage file deletion
- Invalid doc_form handling with default fallback
- Error handling and database session rollback
- Pipeline and workflow deletion
- Segment attachment cleanup
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import tasks.clean_dataset_task as task_module
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from dify_graph.enums import WorkflowExecutionStatus
from extensions.storage.opendal_storage import OpenDALStorage
from extensions.storage.storage_type import StorageType
from models.dataset import (
    AppDatasetJoin,
    DatasetMetadata,
    DatasetMetadataBinding,
    DatasetProcessRule,
    DatasetQuery,
    Document,
    DocumentPipelineExecutionLog,
    DocumentSegment,
    DocumentSegmentSummary,
    Pipeline,
    SegmentAttachmentBinding,
)
from models.enums import (
    CreatorUserRole,
    DataSourceType,
    DocumentCreatedFrom,
    ExecutionOffLoadType,
    IndexingStatus,
    WorkflowRunTriggeredFrom,
)
from models.model import MessageFile, UploadFile
from models.workflow import (
    Workflow,
    WorkflowDraftVariableFile,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
    WorkflowType,
)
from tasks.clean_dataset_task import clean_dataset_task

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def tenant_id():
    """Generate a unique tenant ID for testing."""
    return str(uuid.uuid4())


@pytest.fixture
def dataset_id():
    """Generate a unique dataset ID for testing."""
    return str(uuid.uuid4())


@pytest.fixture
def collection_binding_id():
    """Generate a unique collection binding ID for testing."""
    return str(uuid.uuid4())


@pytest.fixture
def pipeline_id():
    """Generate a unique pipeline ID for testing."""
    return str(uuid.uuid4())


@pytest.fixture
def orm_session_maker(monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite:///:memory:")
    sessions = sessionmaker(engine, expire_on_commit=False)
    models = (
        Document,
        DocumentSegment,
        SegmentAttachmentBinding,
        UploadFile,
        DatasetProcessRule,
        DatasetQuery,
        AppDatasetJoin,
        DatasetMetadata,
        DatasetMetadataBinding,
        Pipeline,
        Workflow,
        DocumentPipelineExecutionLog,
        DocumentSegmentSummary,
        MessageFile,
        WorkflowDraftVariableFile,
        WorkflowNodeExecutionModel,
        WorkflowNodeExecutionOffload,
        WorkflowPause,
        WorkflowPauseReason,
        WorkflowRun,
    )
    try:
        for model in models:
            model.__table__.create(engine)
        monkeypatch.setattr(task_module.session_factory, "get_session_maker", lambda: sessions)
        monkeypatch.setattr(task_module.session_factory, "create_session", sessions)
        yield sessions
    finally:
        engine.dispose()


@pytest.fixture
def mock_db_session():
    """Mock database session via session_factory.create_session()."""
    with (
        patch("tasks.clean_dataset_task.session_factory", autospec=True) as mock_sf,
        patch("tasks.clean_dataset_task.cleanup_dataset_crawl_cache", autospec=True),
    ):
        mock_session = MagicMock()
        # context manager for create_session()
        cm = MagicMock()
        cm.__enter__.return_value = mock_session
        cm.__exit__.return_value = None
        mock_sf.create_session.return_value = cm

        # Setup query chain
        mock_query = MagicMock()
        mock_session.query.return_value = mock_query
        mock_query.where.return_value = mock_query
        mock_query.delete.return_value = 0

        # Setup scalars for select queries
        mock_session.scalars.return_value.all.return_value = []

        # Setup execute for JOIN queries
        mock_session.execute.return_value.all.return_value = []

        # Yield an object with a `.session` attribute to keep tests unchanged
        wrapper = MagicMock()
        wrapper.session = mock_session
        yield wrapper


@pytest.fixture
def mock_storage():
    """Mock storage client."""
    with patch("tasks.clean_dataset_task.storage", autospec=True) as mock_storage:
        mock_storage.delete.return_value = None
        yield mock_storage


@pytest.fixture
def mock_index_processor_factory():
    """Mock IndexProcessorFactory."""
    with patch("tasks.clean_dataset_task.IndexProcessorFactory", autospec=True) as mock_factory:
        mock_processor = MagicMock()
        mock_processor.clean.return_value = None
        mock_factory_instance = MagicMock()
        mock_factory_instance.init_index_processor.return_value = mock_processor
        mock_factory.return_value = mock_factory_instance

        yield {
            "factory": mock_factory,
            "factory_instance": mock_factory_instance,
            "processor": mock_processor,
        }


@pytest.fixture
def mock_get_image_upload_file_ids():
    """Mock get_image_upload_file_ids function."""
    with patch("tasks.clean_dataset_task.get_image_upload_file_ids", autospec=True) as mock_func:
        mock_func.return_value = []
        yield mock_func


@pytest.fixture
def mock_document():
    """Create a mock Document object."""
    doc = MagicMock()
    doc.id = str(uuid.uuid4())
    doc.tenant_id = str(uuid.uuid4())
    doc.dataset_id = str(uuid.uuid4())
    doc.data_source_type = DataSourceType.UPLOAD_FILE
    doc.data_source_info = '{"upload_file_id": "test-file-id"}'
    doc.data_source_info_dict = {"upload_file_id": "test-file-id"}
    return doc


@pytest.fixture
def mock_segment():
    """Create a mock DocumentSegment object."""
    segment = MagicMock()
    segment.id = str(uuid.uuid4())
    segment.content = "Test segment content"
    return segment


@pytest.fixture
def mock_upload_file():
    """Create a mock UploadFile object."""
    upload_file = MagicMock()
    upload_file.id = str(uuid.uuid4())
    upload_file.key = f"test_files/{uuid.uuid4()}.txt"
    return upload_file


# ============================================================================
# Test Basic Cleanup
# ============================================================================
# Note: Basic cleanup behavior is now covered by testcontainers-based
# integration tests; no unit tests remain in this section.
# ============================================================================
# Test Error Handling
# ============================================================================


class TestErrorHandling:
    """Test cases for error handling and recovery."""

    def test_clean_dataset_task_rollback_failure_still_closes_session(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that session is closed even if rollback fails.

        Scenario:
        - Database commit fails
        - Rollback also fails
        - Session should still be closed

        Expected behavior:
        - Session.close() is called regardless of rollback failure
        """
        # Arrange
        mock_db_session.session.commit.side_effect = Exception("Commit failed")
        mock_db_session.session.rollback.side_effect = Exception("Rollback failed")

        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

        # Assert
        mock_db_session.session.close.assert_called_once()


# ============================================================================
# Test Pipeline and Workflow Deletion
# ============================================================================


class TestPipelineAndWorkflowDeletion:
    """Test cases for pipeline and workflow deletion."""

    def test_clean_dataset_task_without_pipeline_id(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that pipeline/workflow deletion is skipped when pipeline_id is None.

        Expected behavior:
        - Pipeline and workflow deletion queries are not executed
        """
        # Arrange
        mock_query = mock_db_session.session.query.return_value
        mock_query.where.return_value = mock_query
        mock_query.delete.return_value = 1

        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            pipeline_id=None,
        )

        # Assert - verify delete was called only for base queries (5 times)
        assert mock_query.delete.call_count == 5


# ============================================================================
# Test Segment Attachment Cleanup
# ============================================================================


class TestSegmentAttachmentCleanup:
    """Test cases for segment attachment cleanup."""

    def test_clean_dataset_task_with_attachments(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that segment attachments are cleaned up properly.

        Scenario:
        - Dataset has segment attachments with associated files
        - Both binding and file records should be deleted

        Expected behavior:
        - Storage.delete() is called for each attachment file
        - Attachment file records are deleted from database
        - Binding records are deleted from database
        """
        # Arrange
        mock_binding = MagicMock()
        mock_binding.attachment_id = str(uuid.uuid4())

        mock_attachment_file = MagicMock()
        mock_attachment_file.id = mock_binding.attachment_id
        mock_attachment_file.key = f"attachments/{uuid.uuid4()}.pdf"

        # Setup execute to return attachment with binding
        mock_db_session.session.execute.return_value.all.return_value = [(mock_binding, mock_attachment_file)]

        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

        # Assert
        mock_storage.delete.assert_called_with(mock_attachment_file.key)
        # Attachment file and binding are deleted in batch; verify DELETEs were issued
        execute_sqls = [" ".join(str(c[0][0]).split()) for c in mock_db_session.session.execute.call_args_list]
        assert any("DELETE FROM upload_files" in sql for sql in execute_sqls)
        assert any("DELETE FROM segment_attachment_bindings" in sql for sql in execute_sqls)

    def test_clean_dataset_task_attachment_storage_failure(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that cleanup continues even if attachment storage deletion fails.

        Expected behavior:
        - Exception is caught and logged
        - Attachment file and binding are still deleted from database
        """
        # Arrange
        mock_binding = MagicMock()
        mock_binding.attachment_id = str(uuid.uuid4())

        mock_attachment_file = MagicMock()
        mock_attachment_file.id = mock_binding.attachment_id
        mock_attachment_file.key = f"attachments/{uuid.uuid4()}.pdf"

        mock_db_session.session.execute.return_value.all.return_value = [(mock_binding, mock_attachment_file)]
        mock_storage.delete.side_effect = Exception("Storage error")

        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

        # Assert - storage delete was attempted
        mock_storage.delete.assert_called_once()
        # Records are deleted in batch; verify DELETEs were issued
        execute_sqls = [" ".join(str(c[0][0]).split()) for c in mock_db_session.session.execute.call_args_list]
        assert any("DELETE FROM upload_files" in sql for sql in execute_sqls)
        assert any("DELETE FROM segment_attachment_bindings" in sql for sql in execute_sqls)


# ============================================================================
# Test Edge Cases
# ============================================================================


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_clean_dataset_task_session_always_closed(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that database session is always closed regardless of success or failure.

        Expected behavior:
        - Session.close() is called in finally block
        """
        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

        # Assert
        mock_db_session.session.close.assert_called_once()


# ============================================================================
# Test IndexProcessor Parameters
# ============================================================================


class TestIndexProcessorParameters:
    """Test cases for IndexProcessor clean method parameters."""

    def test_clean_dataset_task_passes_correct_parameters_to_index_processor(
        self,
        dataset_id,
        tenant_id,
        collection_binding_id,
        mock_db_session,
        mock_storage,
        mock_index_processor_factory,
        mock_get_image_upload_file_ids,
    ):
        """
        Test that correct parameters are passed to IndexProcessor.clean().

        Expected behavior:
        - with_keywords=True is passed
        - delete_child_chunks=True is passed
        - Dataset object with correct attributes is passed
        """
        # Arrange
        indexing_technique = IndexTechniqueType.HIGH_QUALITY
        index_struct = '{"type": "paragraph"}'

        # Act
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=indexing_technique,
            index_struct=index_struct,
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

        # Assert
        mock_index_processor_factory["processor"].clean.assert_called_once()
        call_args = mock_index_processor_factory["processor"].clean.call_args

        # Verify positional arguments
        dataset_arg = call_args[0][0]
        assert dataset_arg.id == dataset_id
        assert dataset_arg.tenant_id == tenant_id
        assert dataset_arg.indexing_technique == indexing_technique
        assert dataset_arg.index_struct == index_struct
        assert dataset_arg.collection_binding_id == collection_binding_id

        # Verify None is passed as second argument
        assert call_args[0][1] is None

        # Verify keyword arguments
        assert call_args[1]["with_keywords"] is True
        assert call_args[1]["delete_child_chunks"] is True


@pytest.mark.parametrize(
    ("field", "shared"),
    [("real_file_id", False), ("related_id", False), ("reference", False), ("related_id", True)],
)
@pytest.mark.usefixtures("mock_index_processor_factory")
def test_pipeline_cleanup_removes_private_data_and_preserves_shared_uploads(
    orm_session_maker: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    tenant_id: str,
    dataset_id: str,
    pipeline_id: str,
    collection_binding_id: str,
    field: str,
    shared: bool,
) -> None:
    blobs = OpenDALStorage(scheme="fs", root=str(tmp_path))
    monkeypatch.setattr(task_module.storage, "storage_runner", blobs, raising=False)
    actor_id = str(uuid.uuid4())

    def upload(key: str) -> UploadFile:
        return UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=key,
            name=key,
            size=10,
            extension="txt",
            mime_type="text/plain",
            created_by=actor_id,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_at=datetime.now(UTC),
            used=True,
        )

    original = upload("uploads/source.txt")
    offloaded_output = upload("uploads/output.json")
    blobs.save(original.key, b"private source")
    blobs.save(offloaded_output.key, b'{"text": "extracted source"}')
    reference = original.id
    source_info = json.dumps({field: reference, "transfer_method": "local_file"})

    def document(owner_id: str, info: str) -> Document:
        return Document(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            dataset_id=owner_id,
            data_source_type=DataSourceType.LOCAL_FILE,
            data_source_info=info,
            position=1,
            batch="upload",
            name="Pipeline source",
            created_from=DocumentCreatedFrom.API,
            created_by=actor_id,
            indexing_status=IndexingStatus.COMPLETED,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
        )

    source_document = document(dataset_id, source_info)
    pipeline = Pipeline(tenant_id=tenant_id, name="Pipeline")
    pipeline.id = pipeline_id
    workflow = Workflow.new(
        tenant_id=tenant_id,
        app_id=pipeline_id,
        type=WorkflowType.RAG_PIPELINE.value,
        version="v1",
        graph=json.dumps({"nodes": [], "edges": [], "source": json.loads(source_info)}),
        features="{}",
        created_by=actor_id,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    pipeline.workflow_id = workflow.id

    def workflow_run(workspace_id: str, origin: WorkflowRunTriggeredFrom, inputs: str | None = None) -> WorkflowRun:
        return WorkflowRun(
            id=str(uuid.uuid4()),
            tenant_id=workspace_id,
            app_id=pipeline_id,
            workflow_id=workflow.id,
            type=WorkflowType.RAG_PIPELINE,
            version=workflow.version,
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by=actor_id,
            created_by_role=CreatorUserRole.ACCOUNT,
            triggered_from=origin,
            inputs=inputs,
        )

    run = workflow_run(tenant_id, WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN, source_info)
    debug_run = workflow_run(tenant_id, WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING)
    foreign_run = workflow_run(str(uuid.uuid4()), WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN)
    pause = WorkflowPause(
        workflow_id=workflow.id,
        workflow_run_id=debug_run.id,
        state_object_key="workflow-pauses/pipeline.json",
        resumed_at=datetime.now(UTC),
    )
    blobs.save(pause.state_object_key, b"stored workflow state")
    node = WorkflowNodeExecutionModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        app_id=pipeline_id,
        workflow_id=workflow.id,
        workflow_run_id=run.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN,
        index=1,
        node_id="extract",
        node_type="document-extractor",
        title="Extract",
        status="succeeded",
        created_by=actor_id,
        created_by_role=CreatorUserRole.ACCOUNT,
        outputs=source_info,
    )
    offload = WorkflowNodeExecutionOffload(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        app_id=pipeline_id,
        node_execution_id=node.id,
        type_=ExecutionOffLoadType.OUTPUTS,
        file_id=offloaded_output.id,
    )
    summary = DocumentSegmentSummary(
        dataset_id=dataset_id,
        document_id=source_document.id,
        chunk_id=str(uuid.uuid4()),
        summary_content="Private summary",
    )
    document_log = DocumentPipelineExecutionLog(
        pipeline_id=pipeline_id,
        document_id=source_document.id,
        datasource_type=DataSourceType.LOCAL_FILE,
        datasource_info=source_info,
        datasource_node_id="extract",
        input_data={},
        created_by=actor_id,
    )
    with orm_session_maker.begin() as session:
        session.add_all(
            [
                original,
                offloaded_output,
                source_document,
                pipeline,
                workflow,
                run,
                debug_run,
                foreign_run,
                pause,
                node,
                offload,
                summary,
                document_log,
            ]
        )
        if shared:
            shared_info = source_info
            session.add(document(str(uuid.uuid4()), shared_info))
            session.add(
                WorkflowNodeExecutionOffload(
                    tenant_id=tenant_id,
                    app_id=str(uuid.uuid4()),
                    node_execution_id=None,
                    type_=ExecutionOffLoadType.OUTPUTS,
                    file_id=offloaded_output.id,
                )
            )

    for _ in range(2):
        clean_dataset_task(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            index_struct='{"type": "paragraph"}',
            collection_binding_id=collection_binding_id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            pipeline_id=pipeline_id,
        )

    with orm_session_maker() as session:
        assert session.get(Pipeline, pipeline_id) is None
        assert session.get(Workflow, workflow.id) is None
        assert session.get(Document, source_document.id) is None
        assert session.get(DocumentSegmentSummary, summary.id) is None
        assert session.get(DocumentPipelineExecutionLog, document_log.id) is None
        assert session.get(WorkflowRun, run.id) is None
        assert session.get(WorkflowRun, debug_run.id) is None
        assert session.get(WorkflowRun, foreign_run.id) is not None
        assert session.get(WorkflowPause, pause.id) is None
        assert session.get(WorkflowNodeExecutionModel, node.id) is None
        assert session.get(WorkflowNodeExecutionOffload, offload.id) is None
        assert (session.get(UploadFile, offloaded_output.id) is not None) is shared
        assert (session.get(UploadFile, original.id) is not None) is shared
    assert not blobs.exists(pause.state_object_key)
    assert blobs.exists(offloaded_output.key) is shared
    assert blobs.exists(original.key) is shared


def _persist_document(session_maker: sessionmaker[Session], *, dataset_id: str, tenant_id: str) -> Document:
    document = Document(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=DataSourceType.LOCAL_FILE,
        batch="batch",
        name="Document",
        created_from=DocumentCreatedFrom.API,
        created_by=str(uuid.uuid4()),
        indexing_status=IndexingStatus.COMPLETED,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
    )
    with session_maker.begin() as session:
        session.add(document)
    return document


@pytest.mark.parametrize("shared_tenant", [None, "same", "other"])
def test_crawl_cache_cleanup_preserves_shared_jobs(orm_session_maker, tenant_id, dataset_id, shared_tenant):
    from services import dataset_storage_cleanup_service as cleanup

    document = _persist_document(orm_session_maker, tenant_id=tenant_id, dataset_id=dataset_id)
    with orm_session_maker.begin() as session:
        row = session.get(Document, document.id)
        row.data_source_type = "website_crawl"
        row.data_source_info = json.dumps({"provider": "firecrawl", "job_id": "job-42"})
    if shared_tenant:
        other = _persist_document(
            orm_session_maker,
            tenant_id=tenant_id if shared_tenant == "same" else str(uuid.uuid4()),
            dataset_id=str(uuid.uuid4()),
        )
        with orm_session_maker.begin() as session:
            row = session.get(Document, other.id)
            row.data_source_type = "website_crawl"
            row.data_source_info = json.dumps({"provider": "firecrawl", "job_id": "job-42"})
    with patch.object(cleanup, "storage", autospec=True) as mock:
        cleanup.cleanup_dataset_crawl_cache(tenant_id, dataset_id)
        if shared_tenant:
            mock.delete.assert_not_called()
        else:
            mock.delete.assert_called_once_with("website_files/job-42.txt")


@pytest.mark.parametrize("error", [FileNotFoundError(), PermissionError("denied")])
def test_crawl_cache_failure_preserves_document(orm_session_maker, tenant_id, dataset_id, error):
    from services import dataset_storage_cleanup_service as cleanup

    document = _persist_document(orm_session_maker, tenant_id=tenant_id, dataset_id=dataset_id)
    with orm_session_maker.begin() as session:
        row = session.get(Document, document.id)
        row.data_source_type = "website_crawl"
        row.data_source_info = json.dumps({"provider": "firecrawl", "job_id": "job-42"})
    with patch.object(cleanup, "storage", autospec=True) as mock:
        mock.delete.side_effect = error
        if isinstance(error, PermissionError):
            with pytest.raises(PermissionError):
                cleanup.cleanup_dataset_crawl_cache(tenant_id, dataset_id)
        else:
            cleanup.cleanup_dataset_crawl_cache(tenant_id, dataset_id)
    with orm_session_maker() as session:
        assert session.get(Document, document.id) is not None


@pytest.mark.parametrize(
    "info", ["broken", "[]", '{"provider":"watercrawl","job_id":"job"}', '{"provider":"firecrawl","job_id":"../job"}']
)
def test_crawl_cache_ignores_invalid_or_other_provider_info(info):
    from services.dataset_storage_cleanup_service import _crawl_cache_key

    assert _crawl_cache_key(info) is None
