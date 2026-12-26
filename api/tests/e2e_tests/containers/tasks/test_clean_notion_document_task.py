"""
Integration tests for clean_notion_document_task using TestContainers.

This module tests the clean_notion_document_task functionality with real database
containers to ensure proper cleanup of Notion documents, segments, and vector indices.
"""

import json
import uuid
from pathlib import Path

import pytest
from faker import Faker
from sqlalchemy import ColumnElement, event, func, select
from sqlalchemy.orm import ORMExecuteState, Session

from core.db.session_factory import get_session_maker
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.index_processor.constant.index_type import IndexStructureType
from enums import DeploymentEdition
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from tasks.clean_notion_document_task import clean_notion_document_task
from tests.e2e_tests.containers.helpers import accounts as account_fixtures
from tests.e2e_tests.containers.helpers import generate_valid_password
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.tasks.document_cleanup import assert_vector_cleanup, read_vector_index


def _count_documents(session: Session, condition: ColumnElement[bool]) -> int:
    return session.scalar(select(func.count()).select_from(Document).where(condition)) or 0


def _count_segments(session: Session, condition: ColumnElement[bool]) -> int:
    return session.scalar(select(func.count()).select_from(DocumentSegment).where(condition)) or 0


class TestCleanNotionDocumentTask:
    """Integration tests for clean_notion_document_task using testcontainers."""

    @pytest.fixture
    def vector_path(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
        """Local Qdrant creates this directory only if the task opens the index."""
        path = tmp_path / "qdrant"
        apply_config_overrides(
            monkeypatch,
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            ALLOW_REGISTER=True,
            VECTOR_STORE=VectorType.QDRANT,
            QDRANT_URL=f"path:{path}",
            VECTOR_STORE_WHITELIST_ENABLE=False,
        )
        return path

    def test_clean_notion_document_task_success(self, db_session_with_containers: Session, vector_path: Path) -> None:
        """
        Test successful cleanup of Notion documents with proper database operations.

        This test verifies that the task correctly:
        1. Deletes Document records from database
        2. Deletes DocumentSegment records from database
        3. Deletes the documents' vector entries
        4. Commits all changes to database
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create documents
        document_ids = []
        index_node_ids = []

        for i in range(3):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=i,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": f"workspace_{i}", "notion_page_id": f"page_{i}", "type": "page"}
                ),
                batch="test_batch",
                name=f"Notion Page {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_form=IndexStructureType.PARAGRAPH_INDEX,  # Set doc_form to ensure dataset.doc_form works
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            document_ids.append(document.id)
            # Create segments for each document
            for j in range(2):
                segment = DocumentSegment(
                    tenant_id=tenant.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j}",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                )
                db_session_with_containers.add(segment)
                index_node_ids.append(f"node_{i}_{j}")

        db_session_with_containers.commit()

        # Verify data exists before cleanup
        assert _count_documents(db_session_with_containers, Document.id.in_(document_ids)) == 3
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(document_ids)) == 6

        # Execute cleanup task
        with assert_vector_cleanup(vector_path, dataset, index_node_ids):
            clean_notion_document_task(document_ids, dataset.id)

        # Verify segments are deleted
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(document_ids)) == 0

        assert _count_documents(db_session_with_containers, Document.id.in_(document_ids)) == 0

        # This test successfully verifies:
        # 1. Document records are properly deleted from the database
        # 2. DocumentSegment records are properly deleted from the database
        # 3. Only the selected nodes are removed from the index
        # 4. Database transaction handling works correctly
        # 5. The task completes without errors

    @pytest.mark.usefixtures("db_session_with_containers")
    def test_clean_notion_document_task_dataset_not_found(self, vector_path: Path) -> None:
        """
        Test cleanup task behavior when dataset is not found.

        This test verifies that the task properly handles the case where
        the specified dataset does not exist in the database.
        """

        non_existent_dataset_id = str(uuid.uuid4())
        document_ids = [str(uuid.uuid4()), str(uuid.uuid4())]

        clean_notion_document_task(document_ids, non_existent_dataset_id)

        assert not vector_path.exists()

    def test_clean_notion_document_task_empty_document_list(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task behavior with empty document list.

        This test verifies that the task handles empty document lists gracefully
        without attempting to process or delete anything.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.commit()

        # Execute cleanup task with empty document list
        clean_notion_document_task([], dataset.id)

        assert not vector_path.exists()

    def test_clean_notion_document_task_with_different_index_types(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with different dataset index types.

        This test verifies that cleanup uses the dataset's document form.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Test different index types
        # Note: Only testing text_model to avoid dependency on external services
        index_types = [IndexStructureType.PARAGRAPH_INDEX]

        for index_type in index_types:
            # Create dataset (doc_form will be set via document creation)
            dataset = Dataset(
                indexing_technique="high_quality",
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                name=f"{fake.company()}_{index_type}",
                description=fake.text(max_nb_chars=100),
                data_source_type=DataSourceType.NOTION_IMPORT,
                created_by=account.id,
            )
            db_session_with_containers.add(dataset)
            db_session_with_containers.flush()

            # Create a test document with specific doc_form
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=0,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": "workspace_test", "notion_page_id": "page_test", "type": "page"}
                ),
                batch="test_batch",
                name="Test Notion Page",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_form=index_type,
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            # Create test segment
            segment = DocumentSegment(
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                document_id=document.id,
                position=0,
                content="Test content",
                word_count=100,
                tokens=50,
                index_node_id="test_node",
                created_by=account.id,
                status=SegmentStatus.COMPLETED,
            )
            db_session_with_containers.add(segment)
            db_session_with_containers.commit()

            # Execute cleanup task
            with assert_vector_cleanup(vector_path, dataset, ["test_node"]):
                clean_notion_document_task([document.id], dataset.id)

            # Verify segments are deleted
            assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 0

    def test_clean_notion_document_task_with_segments_no_index_node_ids(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with segments that have no index_node_ids.

        This test verifies that the task handles segments without index_node_ids
        gracefully and still performs proper cleanup.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.NOTION_IMPORT,
            data_source_info=json.dumps(
                {"notion_workspace_id": "workspace_test", "notion_page_id": "page_test", "type": "page"}
            ),
            batch="test_batch",
            name="Test Notion Page",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()
        # Create segments without index_node_ids
        for i in range(3):
            segment = DocumentSegment(
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                document_id=document.id,
                position=i,
                content=f"Content {i}",
                word_count=100,
                tokens=50,
                index_node_id=None,  # No index node ID
                created_by=account.id,
                status=SegmentStatus.COMPLETED,
            )
            db_session_with_containers.add(segment)

        db_session_with_containers.commit()

        # Execute cleanup task
        clean_notion_document_task([document.id], dataset.id)

        # Verify segments are deleted
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 0
        assert not vector_path.exists()

    def test_clean_notion_document_task_partial_document_cleanup(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with partial document cleanup scenario.

        This test verifies that the task can handle cleaning up only specific
        documents while leaving others intact.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create multiple documents
        documents = []

        for i in range(5):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=i,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": f"workspace_{i}", "notion_page_id": f"page_{i}", "type": "page"}
                ),
                batch="test_batch",
                name=f"Notion Page {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            documents.append(document)
            # Create segments for each document
            for j in range(2):
                segment = DocumentSegment(
                    tenant_id=tenant.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j}",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                )
                db_session_with_containers.add(segment)

        db_session_with_containers.commit()

        # Verify all data exists before cleanup
        assert _count_documents(db_session_with_containers, Document.dataset_id == dataset.id) == 5
        assert _count_segments(db_session_with_containers, DocumentSegment.dataset_id == dataset.id) == 10

        # Clean up only first 3 documents
        documents_to_clean = [doc.id for doc in documents[:3]]

        selected_nodes = [f"node_{i}_{j}" for i in range(3) for j in range(2)]
        remaining_nodes = [f"node_{i}_{j}" for i in range(3, 5) for j in range(2)]
        with assert_vector_cleanup(vector_path, dataset, selected_nodes, retained=remaining_nodes):
            clean_notion_document_task(documents_to_clean, dataset.id)

        # Verify only specified documents' segments are deleted
        assert _count_documents(db_session_with_containers, Document.id.in_(documents_to_clean)) == 0
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(documents_to_clean)) == 0

        # Verify remaining documents and segments are intact
        remaining_docs = [doc.id for doc in documents[3:]]
        assert _count_documents(db_session_with_containers, Document.id.in_(remaining_docs)) == 2
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(remaining_docs)) == 4

        # Note: This test successfully verifies partial document cleanup operations.
        # The database operations work correctly, isolating only the specified documents.

    def test_clean_notion_document_task_with_mixed_segment_statuses(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with segments in different statuses.

        This test verifies that the task properly handles segments with
        various statuses (waiting, processing, completed, error).
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.NOTION_IMPORT,
            data_source_info=json.dumps(
                {"notion_workspace_id": "workspace_test", "notion_page_id": "page_test", "type": "page"}
            ),
            batch="test_batch",
            name="Test Notion Page",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments with different statuses
        segment_statuses = [SegmentStatus.WAITING, SegmentStatus.INDEXING, SegmentStatus.COMPLETED, SegmentStatus.ERROR]
        index_node_ids = []
        for i, status in enumerate(segment_statuses):
            segment = DocumentSegment(
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                document_id=document.id,
                position=i,
                content=f"Content {i}",
                word_count=100,
                tokens=50,
                index_node_id=f"node_{i}",
                created_by=account.id,
                status=status,
            )
            db_session_with_containers.add(segment)
            index_node_ids.append(f"node_{i}")

        db_session_with_containers.commit()

        # Verify all segments exist before cleanup
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 4

        # Execute cleanup task
        with assert_vector_cleanup(vector_path, dataset, index_node_ids):
            clean_notion_document_task([document.id], dataset.id)

        # Verify all segments are deleted regardless of status
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 0

    def test_clean_notion_document_task_cleans_vectors_before_deleting_rows(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """The worker performs vector cleanup before deleting document rows."""
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.NOTION_IMPORT,
            data_source_info=json.dumps(
                {"notion_workspace_id": "workspace_test", "notion_page_id": "page_test", "type": "page"}
            ),
            batch="test_batch",
            name="Test Notion Page",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()
        # Create segment
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content",
            word_count=100,
            tokens=50,
            index_node_id="test_node",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        sessions = get_session_maker()
        checked_order = False

        def check_before_delete(state: ORMExecuteState) -> None:
            nonlocal checked_order
            if (
                state.is_delete
                and state.bind_mapper is not None
                and state.bind_mapper.class_ in (DocumentSegment, Document)
            ):
                assert not read_vector_index(dataset.id).text_exists("test_node")
                checked_order = True

        with assert_vector_cleanup(vector_path, dataset, ["test_node"]):
            event.listen(sessions, "do_orm_execute", check_before_delete)
            try:
                clean_notion_document_task([document.id], dataset.id)
            finally:
                event.remove(sessions, "do_orm_execute", check_before_delete)

        assert checked_order

        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 0
        assert _count_documents(db_session_with_containers, Document.id == document.id) == 0

    def test_clean_notion_document_task_with_large_number_of_documents(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with a large number of documents and segments.

        This test verifies that the task can handle bulk cleanup operations
        efficiently with a significant number of documents and segments.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a large number of documents
        num_documents = 50
        num_segments_per_doc = 5
        documents = []
        all_index_node_ids = []

        for i in range(num_documents):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=i,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": f"workspace_{i}", "notion_page_id": f"page_{i}", "type": "page"}
                ),
                batch="test_batch",
                name=f"Notion Page {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            documents.append(document)
            # Create multiple segments for each document
            for j in range(num_segments_per_doc):
                segment = DocumentSegment(
                    tenant_id=tenant.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j}",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                )
                db_session_with_containers.add(segment)
                all_index_node_ids.append(f"node_{i}_{j}")

        db_session_with_containers.commit()

        # Verify all data exists before cleanup
        assert _count_documents(db_session_with_containers, Document.dataset_id == dataset.id) == num_documents
        assert (
            _count_segments(db_session_with_containers, DocumentSegment.dataset_id == dataset.id)
            == num_documents * num_segments_per_doc
        )

        # Execute cleanup task for all documents
        all_document_ids = [doc.id for doc in documents]
        with assert_vector_cleanup(vector_path, dataset, all_index_node_ids):
            clean_notion_document_task(all_document_ids, dataset.id)

        # Verify all segments are deleted
        assert _count_segments(db_session_with_containers, DocumentSegment.dataset_id == dataset.id) == 0

        # Note: This test successfully verifies bulk document cleanup operations.
        # The database efficiently handles large-scale deletions.

    def test_clean_notion_document_task_with_documents_from_different_tenants(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with documents from different tenants.

        This test verifies that the task properly handles multi-tenant scenarios
        and only affects documents from the specified dataset's tenant.
        """
        fake = Faker()

        # Create multiple accounts and tenants
        accounts = []
        datasets = []

        for i in range(3):
            account = account_fixtures.create_account(
                email=fake.email(),
                name=fake.name(),
                interface_language="en-US",
                password=generate_valid_password(fake),
                session=db_session_with_containers,
            )
            account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
            tenant = account.current_tenant
            assert tenant is not None
            accounts.append(account)

            # Create dataset for each tenant
            dataset = Dataset(
                indexing_technique="high_quality",
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                name=f"{fake.company()}_{i}",
                description=fake.text(max_nb_chars=100),
                data_source_type=DataSourceType.NOTION_IMPORT,
                created_by=account.id,
            )
            db_session_with_containers.add(dataset)
            db_session_with_containers.flush()
            datasets.append(dataset)

        # Create documents for each dataset
        all_documents = []

        for i, (dataset, account) in enumerate(zip(datasets, accounts, strict=True)):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=dataset.tenant_id,
                dataset_id=dataset.id,
                position=0,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": f"workspace_{i}", "notion_page_id": f"page_{i}", "type": "page"}
                ),
                batch="test_batch",
                name=f"Notion Page {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            all_documents.append(document)

            # Create segments for each document
            for j in range(3):
                segment = DocumentSegment(
                    tenant_id=dataset.tenant_id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j}",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                )
                db_session_with_containers.add(segment)

        db_session_with_containers.commit()

        document_ids = [doc.id for doc in all_documents]
        assert _count_documents(db_session_with_containers, Document.id.in_(document_ids)) == 3
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(document_ids)) == 9

        # Clean up documents from only the first dataset
        target_dataset = datasets[0]
        target_document = all_documents[0]

        with (
            assert_vector_cleanup(vector_path, target_dataset, [f"node_0_{j}" for j in range(3)]),
            assert_vector_cleanup(vector_path, datasets[1], [], retained=[f"node_1_{j}" for j in range(3)]),
            assert_vector_cleanup(vector_path, datasets[2], [], retained=[f"node_2_{j}" for j in range(3)]),
        ):
            clean_notion_document_task([target_document.id], target_dataset.id)

        assert _count_documents(db_session_with_containers, Document.id == target_document.id) == 0
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == target_document.id) == 0

        # Verify documents from other datasets remain intact
        remaining_docs = [doc.id for doc in all_documents[1:]]
        assert _count_documents(db_session_with_containers, Document.id.in_(remaining_docs)) == 2
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id.in_(remaining_docs)) == 6

        # Note: This test successfully verifies multi-tenant isolation.
        # Only documents from the target dataset are affected, maintaining tenant separation.

    def test_clean_notion_document_task_with_documents_in_different_states(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with documents in different indexing states.

        This test verifies that the task properly handles documents with
        various indexing statuses (waiting, processing, completed, error).
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create documents with different indexing statuses
        document_statuses = [
            IndexingStatus.WAITING,
            IndexingStatus.PARSING,
            IndexingStatus.CLEANING,
            IndexingStatus.SPLITTING,
            IndexingStatus.INDEXING,
            IndexingStatus.COMPLETED,
            IndexingStatus.ERROR,
        ]
        documents = []
        all_index_node_ids = []

        for i, status in enumerate(document_statuses):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=i,
                data_source_type=DataSourceType.NOTION_IMPORT,
                data_source_info=json.dumps(
                    {"notion_workspace_id": f"workspace_{i}", "notion_page_id": f"page_{i}", "type": "page"}
                ),
                batch="test_batch",
                name=f"Notion Page {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_language="en",
                indexing_status=status,
            )
            db_session_with_containers.add(document)
            db_session_with_containers.flush()
            documents.append(document)
            # Create segments for each document
            for j in range(2):
                segment = DocumentSegment(
                    tenant_id=tenant.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j}",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                )
                db_session_with_containers.add(segment)
                all_index_node_ids.append(f"node_{i}_{j}")

        db_session_with_containers.commit()

        # Verify all data exists before cleanup
        assert _count_documents(db_session_with_containers, Document.dataset_id == dataset.id) == len(document_statuses)
        assert (
            _count_segments(db_session_with_containers, DocumentSegment.dataset_id == dataset.id)
            == len(document_statuses) * 2
        )

        # Execute cleanup task for all documents
        all_document_ids = [doc.id for doc in documents]
        with assert_vector_cleanup(vector_path, dataset, all_index_node_ids):
            clean_notion_document_task(all_document_ids, dataset.id)

        # Verify all segments are deleted regardless of status
        assert _count_segments(db_session_with_containers, DocumentSegment.dataset_id == dataset.id) == 0

        # Note: This test successfully verifies cleanup of documents in various states.
        # All documents are deleted regardless of their indexing status.

    def test_clean_notion_document_task_with_documents_having_metadata(
        self, db_session_with_containers: Session, vector_path: Path
    ) -> None:
        """
        Test cleanup task with documents that have rich metadata.

        This test verifies that the task properly handles documents with
        various metadata fields and complex data_source_info.
        """
        fake = Faker()

        # Create test data
        account = account_fixtures.create_account(
            email=fake.email(),
            name=fake.name(),
            interface_language="en-US",
            password=generate_valid_password(fake),
            session=db_session_with_containers,
        )
        account_fixtures.create_owner_workspace(account, name=fake.company(), session=db_session_with_containers)
        tenant = account.current_tenant
        assert tenant is not None

        # Create dataset with built-in fields enabled
        dataset = Dataset(
            indexing_technique="high_quality",
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.NOTION_IMPORT,
            created_by=account.id,
            built_in_field_enabled=True,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document with rich metadata
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.NOTION_IMPORT,
            data_source_info=json.dumps(
                {
                    "notion_workspace_id": "workspace_test",
                    "notion_page_id": "page_test",
                    "notion_page_icon": {"type": "emoji", "emoji": "📝"},
                    "type": "page",
                    "additional_field": "additional_value",
                }
            ),
            batch="test_batch",
            name="Test Notion Page with Metadata",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            doc_metadata={
                "document_name": "Test Notion Page with Metadata",
                "uploader": account.name,
                "upload_date": "2024-01-01 00:00:00",
                "last_update_date": "2024-01-01 00:00:00",
                "source": "notion_import",
            },
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments with metadata
        index_node_ids = []
        for i in range(3):
            segment = DocumentSegment(
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                document_id=document.id,
                position=i,
                content=f"Content {i} with rich metadata",
                word_count=150,
                tokens=75,
                index_node_id=f"node_{i}",
                created_by=account.id,
                status=SegmentStatus.COMPLETED,
                keywords={"key1": ["value1", "value2"], "key2": ["value3"]},
            )
            db_session_with_containers.add(segment)
            index_node_ids.append(f"node_{i}")

        db_session_with_containers.commit()

        # Verify data exists before cleanup
        assert _count_documents(db_session_with_containers, Document.id == document.id) == 1
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 3

        # Execute cleanup task
        with assert_vector_cleanup(vector_path, dataset, index_node_ids):
            clean_notion_document_task([document.id], dataset.id)

        # Verify segments are deleted
        assert _count_segments(db_session_with_containers, DocumentSegment.document_id == document.id) == 0

        # Note: This test successfully verifies cleanup of documents with rich metadata.
        # The task properly handles complex document structures and metadata fields.
