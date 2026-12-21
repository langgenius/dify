"""
Integration tests for deal_dataset_vector_index_task using TestContainers.

This module tests the deal_dataset_vector_index_task functionality with real database
containers to ensure proper handling of dataset vector index operations including
add, update, and remove actions.
"""

import uuid
from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from faker import Faker
from sqlalchemy import select
from sqlalchemy.orm import Session

from enums.knowledge import IndexStructureType, IndexTechniqueType
from models import Account, Tenant
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor
from services.knowledge.indexing.contracts import IndexDataset
from tasks.deal_dataset_vector_index_task import deal_dataset_vector_index_task
from tests.e2e_tests.containers.helpers import accounts as account_fixtures
from tests.e2e_tests.containers.helpers import generate_valid_password


def _run_current_vector_delivery(dataset: Dataset, action: str) -> None:
    """Exercise the two-field worker contract."""

    deal_dataset_vector_index_task.run(dataset.id, action)


def _verify_collection_cleanup(session: Session, dataset: Dataset, factory: Mock) -> None:
    """Run UPDATE with a real processor and observe collection scope at provider construction."""
    dataset.index_struct = '{"type":"weaviate"}'
    session.commit()
    processor = factory.return_value.init_index_processor.return_value
    processor.clean.side_effect = ParagraphIndexProcessor().clean
    provider = Mock()

    def open_vector(target: IndexDataset, *_args: object, **_kwargs: object) -> Mock:
        assert target.id == dataset.id
        assert isinstance(target, IndexDataset)
        assert target.index_struct == dataset.index_struct
        return provider

    with patch("extensions.application_services.knowledge.Vector", side_effect=open_vector):
        _run_current_vector_delivery(dataset, "update")
    provider.delete.assert_called_once_with()
    provider.delete_by_ids.assert_not_called()


class TestDealDatasetVectorIndexTask:
    """Integration tests for deal_dataset_vector_index_task using testcontainers."""

    @pytest.fixture
    def mock_external_service_dependencies(self) -> Iterator[dict[str, Mock]]:
        """Mock setup for external service dependencies."""
        with (
            patch("services.account.login_adapters.SystemFeatureService") as mock_account_feature_service,
        ):
            # Setup default mock returns for account service
            mock_account_feature_service.is_registration_allowed.return_value = True

            yield {
                "account_feature_service": mock_account_feature_service,
            }

    @pytest.fixture
    def mock_index_processor(self) -> Mock:
        """Mock IndexProcessor for testing."""
        mock_processor = Mock()
        mock_processor.clean = Mock()
        mock_processor.load = Mock(return_value=None)
        return mock_processor

    @pytest.fixture
    def mock_index_processor_factory(self, mock_index_processor: Mock) -> Iterator[Mock]:
        """Mock IndexProcessorFactory for testing."""
        with patch("services.knowledge.indexing.adapters.index_processor.IndexProcessorFactory") as mock_factory:
            mock_instance = Mock()
            mock_instance.init_index_processor.return_value = mock_index_processor
            mock_factory.return_value = mock_instance
            yield mock_factory

    @pytest.fixture
    def account_and_tenant(
        self, db_session_with_containers: Session, mock_external_service_dependencies: dict[str, Mock]
    ) -> tuple[Account, Tenant]:
        """Create an account with an owner tenant for testing.

        Returns a tuple of (account, tenant) where tenant is guaranteed to be non-None.
        """
        fake = Faker()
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
        return account, tenant

    def test_deal_dataset_vector_index_task_remove_action_success(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test successful removal of dataset vector index.

        This test verifies that the task correctly:
        1. Finds the dataset in database
        2. Calls index processor to clean vector indices
        3. Handles the remove action properly
        4. Completes without errors
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.ECONOMY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.commit()

        # Execute remove action
        _run_current_vector_delivery(dataset, "remove")

        # Verify index processor clean method was called
        # The mock should be called during task execution
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value

        mock_processor.clean.assert_called_once()
        clean_args, clean_kwargs = mock_processor.clean.call_args
        assert clean_args[0].id == dataset.id
        assert clean_args[1] is None
        assert clean_kwargs["with_keywords"] is False

    def test_deal_dataset_vector_index_task_add_action_success(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test successful addition of dataset vector index.

        This test verifies that the task correctly:
        1. Finds the dataset in database
        2. Queries for completed documents
        3. Updates document indexing status
        4. Processes document segments
        5. Calls index processor to load documents
        6. Updates document status to completed
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create documents
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify index processor load method was called
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_update_action_success(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test successful update of dataset vector index.

        This test verifies that the task correctly:
        1. Finds the dataset in database
        2. Queries for completed documents
        3. Updates document indexing status
        4. Cleans existing index
        5. Processes document segments with parent-child structure
        6. Calls index processor to load documents
        7. Updates document status to completed
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset with parent-child index
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARENT_CHILD_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARENT_CHILD_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        _verify_collection_cleanup(db_session_with_containers, dataset, mock_index_processor_factory)

        # Verify document status was updated to indexing then completed
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify index processor clean and load methods were called
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.clean.assert_called_once()
        clean_args, clean_kwargs = mock_processor.clean.call_args
        assert clean_args[0].id == dataset.id
        assert clean_args[1] is None
        assert clean_kwargs["with_keywords"] is False
        assert clean_kwargs["delete_child_chunks"] is False
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_dataset_not_found_error(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior when dataset is not found.

        This test verifies that the task properly handles the case where
        the specified dataset does not exist in the database.
        """
        non_existent_dataset_id = str(uuid.uuid4())

        # Execute task with non-existent dataset
        deal_dataset_vector_index_task.run(non_existent_dataset_id, "add")

        # Verify that no index processor operations were performed
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.clean.assert_not_called()
        mock_processor.load.assert_not_called()

    def test_deal_dataset_vector_index_task_add_action_no_documents(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test add action when no documents exist for the dataset.

        This test verifies that the task correctly handles the case where
        a dataset exists but has no documents to process.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset without documents
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify that no index processor operations were performed
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_not_called()

    def test_deal_dataset_vector_index_task_add_action_no_segments(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test add action when documents exist but have no segments.

        This test verifies that the task correctly handles the case where
        documents exist but contain no segments to process.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document without segments
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify document status was updated to indexing then completed
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify that no index processor load was called since no segments exist
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_not_called()

    def test_deal_dataset_vector_index_task_update_action_no_documents(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test update action when no documents exist for the dataset.

        This test verifies that the task correctly handles the case where
        a dataset exists but has no documents to process during update.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset without documents
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.commit()

        _verify_collection_cleanup(db_session_with_containers, dataset, mock_index_processor_factory)

        mock_processor = mock_index_processor_factory.return_value.init_index_processor.return_value
        mock_processor.load.assert_not_called()

    def test_deal_dataset_vector_index_task_add_action_with_exception_handling(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test add action with exception handling during processing.

        This test verifies that per-document vector failures are recorded on the
        affected document without aborting the remaining rebuild.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Mock index processor to raise exception during load
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.side_effect = Exception("Test exception during indexing")

        _run_current_vector_delivery(dataset, "add")

        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.ERROR
        assert "Test exception during indexing" in (updated_document.error or "")

    def test_deal_dataset_vector_index_task_with_custom_index_type(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior with custom index type (QA_INDEX).

        This test verifies that the task correctly handles custom index types
        and initializes the appropriate index processor.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset with custom index type
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.QA_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify document status was updated to indexing then completed
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify index processor was initialized with custom index type
        mock_index_processor_factory.assert_called_once_with(IndexStructureType.QA_INDEX)
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_with_default_index_type(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior with default index type (PARAGRAPH_INDEX).

        This test verifies that the task correctly handles the default index type
        when dataset.doc_form is None.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset without doc_form (should use default)
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify document status was updated to indexing then completed
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify index processor was initialized with the document's index type
        mock_index_processor_factory.assert_called_once_with(IndexStructureType.PARAGRAPH_INDEX)
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_multiple_documents_processing(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task processing with multiple documents and segments.

        This test verifies that the task correctly processes multiple documents
        and their segments in sequence.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create multiple documents
        documents = []
        for i in range(3):
            document = Document(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                dataset_id=dataset.id,
                position=i,
                data_source_type=DataSourceType.UPLOAD_FILE,
                name=f"Test Document {i}",
                created_from=DocumentCreatedFrom.WEB,
                created_by=account.id,
                doc_form=IndexStructureType.PARAGRAPH_INDEX,
                doc_language="en",
                indexing_status=IndexingStatus.COMPLETED,
                enabled=True,
                archived=False,
                batch="test_batch",
            )
            db_session_with_containers.add(document)
            documents.append(document)

        db_session_with_containers.flush()

        # Create segments for each document
        for i, document in enumerate(documents):
            for j in range(2):
                segment = DocumentSegment(
                    tenant_id=tenant.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    position=j,
                    content=f"Content {i}-{j} for vector indexing",
                    word_count=100,
                    tokens=50,
                    index_node_id=f"node_{i}_{j}",
                    index_node_hash=f"hash_{i}_{j}",
                    created_by=account.id,
                    status=SegmentStatus.COMPLETED,
                    enabled=True,
                )
                db_session_with_containers.add(segment)

        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify all documents were processed
        for document in documents:
            updated_document = db_session_with_containers.scalar(
                select(Document).where(Document.id == document.id).limit(1)
            )
            assert updated_document
            assert updated_document.indexing_status == IndexingStatus.COMPLETED

        # Verify index processor load was called multiple times
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        assert mock_processor.load.call_count == 3

    def test_deal_dataset_vector_index_task_preserves_document_status(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test document status ownership during dataset vector rebuilding.

        This test verifies that the dataset-level task does not repurpose the
        document indexing lifecycle status while rebuilding vectors.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create document
        document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Test Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.flush()

        # Create segments
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Mock index processor to capture intermediate state
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value

        # Mock the load method to simulate successful processing
        mock_processor.load.return_value = None

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify final document status
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == document.id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED

    def test_deal_dataset_vector_index_task_with_disabled_documents(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior with disabled documents.

        This test verifies that the task correctly skips disabled documents
        during processing.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create enabled document
        enabled_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Enabled Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(enabled_document)

        # Create disabled document
        disabled_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Disabled Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=False,  # This document should be skipped
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(disabled_document)

        db_session_with_containers.flush()

        # Create segments for enabled document only
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=enabled_document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify only enabled document was processed
        updated_enabled_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == enabled_document.id).limit(1)
        )
        assert updated_enabled_document is not None
        assert updated_enabled_document.indexing_status == IndexingStatus.COMPLETED

        # Verify disabled document status remains unchanged
        updated_disabled_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == disabled_document.id).limit(1)
        )
        assert updated_disabled_document is not None
        assert updated_disabled_document.indexing_status == IndexingStatus.COMPLETED  # Should not change

        # Verify index processor load was called only once (for enabled document)
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_with_archived_documents(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior with archived documents.

        This test verifies that the task correctly skips archived documents
        during processing.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create active document
        active_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Active Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(active_document)

        # Create archived document
        archived_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Archived Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=True,  # This document should be skipped
            batch="test_batch",
        )
        db_session_with_containers.add(archived_document)

        db_session_with_containers.flush()

        # Create segments for active document only
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=active_document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify only active document was processed
        updated_active_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == active_document.id).limit(1)
        )
        assert updated_active_document is not None
        assert updated_active_document.indexing_status == IndexingStatus.COMPLETED

        # Verify archived document status remains unchanged
        updated_archived_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == archived_document.id).limit(1)
        )
        assert updated_archived_document is not None
        assert updated_archived_document.indexing_status == IndexingStatus.COMPLETED  # Should not change

        # Verify index processor load was called only once (for active document)
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()

    def test_deal_dataset_vector_index_task_with_incomplete_documents(
        self,
        db_session_with_containers: Session,
        mock_index_processor_factory: Mock,
        account_and_tenant: tuple[Account, Tenant],
    ) -> None:
        """
        Test task behavior with documents that have incomplete indexing status.

        This test verifies that the task correctly skips documents with
        incomplete indexing status during processing.
        """
        fake = Faker()
        account, tenant = account_and_tenant

        # Create dataset
        dataset = Dataset(
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            tenant_id=tenant.id,
            name=fake.company(),
            description=fake.text(max_nb_chars=100),
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=account.id,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.flush()

        # Create a document to set the doc_form property
        document_for_doc_form = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Document for doc_form",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(document_for_doc_form)
        db_session_with_containers.flush()

        # Create completed document
        completed_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=0,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Completed Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(completed_document)

        # Create incomplete document
        incomplete_document = Document(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            name="Incomplete Document",
            created_from=DocumentCreatedFrom.WEB,
            created_by=account.id,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
            indexing_status=IndexingStatus.INDEXING,  # This document should be skipped
            enabled=True,
            archived=False,
            batch="test_batch",
        )
        db_session_with_containers.add(incomplete_document)

        db_session_with_containers.flush()

        # Create segments for completed document only
        segment = DocumentSegment(
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=completed_document.id,
            position=0,
            content="Test content for vector indexing",
            word_count=100,
            tokens=50,
            index_node_id=f"node_{uuid.uuid4()}",
            index_node_hash=f"hash_{uuid.uuid4()}",
            created_by=account.id,
            status=SegmentStatus.COMPLETED,
            enabled=True,
        )
        db_session_with_containers.add(segment)
        db_session_with_containers.commit()

        # Execute add action
        _run_current_vector_delivery(dataset, "add")

        # Verify only completed document was processed
        updated_completed_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == completed_document.id).limit(1)
        )
        assert updated_completed_document is not None
        assert updated_completed_document.indexing_status == IndexingStatus.COMPLETED

        # Verify incomplete document status remains unchanged
        updated_incomplete_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == incomplete_document.id).limit(1)
        )
        assert updated_incomplete_document is not None
        assert updated_incomplete_document.indexing_status == IndexingStatus.INDEXING  # Should not change

        # Verify index processor load was called only once (for completed document)
        mock_factory = mock_index_processor_factory.return_value
        mock_processor = mock_factory.init_index_processor.return_value
        mock_processor.load.assert_called_once()
