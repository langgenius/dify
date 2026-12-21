"""
Integration tests for document_indexing_sync_task using testcontainers.

This module validates SQL-backed behavior for document sync flows:
- Notion sync precondition checks
- Segment cleanup and document state updates
- Credential and indexing error handling
"""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import TypedDict
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, object_session, sessionmaker

from enums.knowledge import IndexStructureType, IndexTechniqueType
from models import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters.paragraph_index_processor import ParagraphIndexProcessor
from services.knowledge.indexing.errors import DocumentIsPausedError
from tasks.document_indexing_sync_task import document_indexing_sync_task


class DocumentIndexingSyncTaskTestDataFactory:
    """Create real DB entities for document indexing sync integration tests."""

    @staticmethod
    def create_account_with_tenant(db_session_with_containers: Session) -> tuple[Account, Tenant]:
        account = Account(
            email=f"{uuid4()}@example.com",
            name=f"user-{uuid4()}",
            interface_language="en-US",
            status=AccountStatus.ACTIVE,
        )
        db_session_with_containers.add(account)
        db_session_with_containers.flush()

        tenant = Tenant(name=f"tenant-{account.id}", status=TenantStatus.NORMAL)
        db_session_with_containers.add(tenant)
        db_session_with_containers.flush()

        join = TenantAccountJoin(
            tenant_id=tenant.id,
            account_id=account.id,
            role=TenantAccountRole.OWNER,
            current=True,
        )
        db_session_with_containers.add(join)
        db_session_with_containers.commit()

        return account, tenant

    @staticmethod
    def create_dataset(db_session_with_containers: Session, tenant_id: str, created_by: str) -> Dataset:
        dataset = Dataset(
            tenant_id=tenant_id,
            name=f"dataset-{uuid4()}",
            description="sync test dataset",
            data_source_type=DataSourceType.NOTION_IMPORT,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            created_by=created_by,
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.commit()
        return dataset

    @staticmethod
    def create_document(
        db_session_with_containers: Session,
        *,
        tenant_id: str,
        dataset_id: str,
        created_by: str,
        data_source_info: dict[str, object] | None,
        indexing_status: IndexingStatus = IndexingStatus.COMPLETED,
        completed_at: datetime | None = None,
    ) -> Document:
        document = Document(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            position=0,
            data_source_type=DataSourceType.NOTION_IMPORT,
            data_source_info=json.dumps(data_source_info) if data_source_info is not None else None,
            batch="test-batch",
            name=f"doc-{uuid4()}",
            created_from=DocumentCreatedFrom.WEB,
            created_by=created_by,
            indexing_status=indexing_status,
            completed_at=completed_at,
            enabled=True,
            doc_form=IndexStructureType.PARAGRAPH_INDEX,
            doc_language="en",
        )
        db_session_with_containers.add(document)
        db_session_with_containers.commit()
        return document

    @staticmethod
    def create_segments(
        db_session_with_containers: Session,
        *,
        tenant_id: str,
        dataset_id: str,
        document_id: str,
        created_by: str,
        count: int = 3,
    ) -> list[DocumentSegment]:
        segments: list[DocumentSegment] = []
        for i in range(count):
            segment = DocumentSegment(
                tenant_id=tenant_id,
                dataset_id=dataset_id,
                document_id=document_id,
                position=i,
                content=f"segment-{i}",
                answer=None,
                word_count=10,
                tokens=5,
                index_node_id=f"node-{document_id}-{i}",
                status=SegmentStatus.COMPLETED,
                created_by=created_by,
            )
            db_session_with_containers.add(segment)
            segments.append(segment)
        db_session_with_containers.commit()
        return segments


class _SyncContext(TypedDict):
    account: Account
    tenant: Tenant
    dataset: Dataset
    document: Document
    segments: list[DocumentSegment]
    node_ids: list[str | None]
    notion_info: dict[str, object]


class TestDocumentIndexingSyncTask:
    """Integration tests for document_indexing_sync_task with real database assertions."""

    @pytest.fixture
    def mock_external_dependencies(self, db_session_with_containers: Session) -> Iterator[dict[str, Mock]]:
        """Patch only external collaborators; keep DB access real."""
        with (
            patch("tasks.document_indexing_sync_task.build_data_source_credentials") as mock_credentials,
            patch("tasks.document_indexing_sync_task.NotionExtractor") as mock_notion_extractor_class,
            patch("tasks.document_indexing_sync_task.IndexProcessorFactory") as mock_index_processor_factory,
            patch("tasks.document_indexing_sync_task.build_document_indexing_service") as mock_indexing_runner_class,
        ):
            datasource_provider = Mock()
            datasource_provider.get_stored_notion_access_token.return_value = "test_token"
            mock_credentials.return_value.providers = datasource_provider

            notion_extractor = Mock()
            notion_extractor.get_notion_last_edited_time.return_value = "2024-01-02T00:00:00Z"
            mock_notion_extractor_class.return_value = notion_extractor

            index_processor = Mock()
            index_processor.clean = Mock()
            mock_index_processor_factory.return_value.init_index_processor.return_value = index_processor

            indexing_runner = Mock()
            mock_indexing_runner_class.return_value = indexing_runner

            yield {
                "datasource_provider": datasource_provider,
                "notion_extractor": notion_extractor,
                "notion_extractor_class": mock_notion_extractor_class,
                "index_processor": index_processor,
                "index_processor_factory": mock_index_processor_factory,
                "indexing_runner": indexing_runner,
                "indexing_runner_class": mock_indexing_runner_class,
            }

    def _create_notion_sync_context(
        self,
        db_session_with_containers: Session,
        *,
        data_source_info: dict[str, object] | None = None,
        published_index: bool = True,
    ) -> _SyncContext:
        account, tenant = DocumentIndexingSyncTaskTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DocumentIndexingSyncTaskTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
        )

        notion_info: dict[str, object] = data_source_info or {
            "notion_workspace_id": str(uuid4()),
            "notion_page_id": str(uuid4()),
            "type": "page",
            "last_edited_time": "2024-01-01T00:00:00Z",
            "credential_id": str(uuid4()),
        }

        document = DocumentIndexingSyncTaskTestDataFactory.create_document(
            db_session_with_containers,
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            created_by=account.id,
            data_source_info=notion_info,
            indexing_status=IndexingStatus.COMPLETED if published_index else IndexingStatus.ERROR,
            completed_at=datetime(2024, 1, 1) if published_index else None,
        )

        segments = DocumentIndexingSyncTaskTestDataFactory.create_segments(
            db_session_with_containers,
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            document_id=document.id,
            created_by=account.id,
            count=3,
        )

        repository = SQLAlchemyDocumentRepository(
            session_factory=sessionmaker(bind=db_session_with_containers.get_bind(), expire_on_commit=False)
        )
        repository.sync_notion(DatasetRef(tenant.id, dataset.id).document(document.id))
        db_session_with_containers.expire_all()
        document = db_session_with_containers.get_one(Document, document.id)

        return {
            "account": account,
            "tenant": tenant,
            "dataset": dataset,
            "document": document,
            "segments": segments,
            "node_ids": [segment.index_node_id for segment in segments],
            "notion_info": notion_info,
        }

    def test_document_not_found(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task handles missing document gracefully."""
        # Arrange
        account, tenant = DocumentIndexingSyncTaskTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DocumentIndexingSyncTaskTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
        )
        document_id = str(uuid4())

        # Act
        document_indexing_sync_task.run(dataset.id, document_id)

        # Assert
        mock_external_dependencies["datasource_provider"].get_stored_notion_access_token.assert_not_called()
        mock_external_dependencies["indexing_runner"].run.assert_not_called()

    def test_missing_notion_workspace_id(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task raises error when notion_workspace_id is missing."""
        # Arrange
        context = self._create_notion_sync_context(
            db_session_with_containers,
            data_source_info={
                "notion_page_id": str(uuid4()),
                "type": "page",
                "last_edited_time": "2024-01-01T00:00:00Z",
            },
        )

        # Act & Assert
        with pytest.raises(ValueError, match="no notion page found"):
            document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

    def test_missing_notion_page_id(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task raises error when notion_page_id is missing."""
        # Arrange
        context = self._create_notion_sync_context(
            db_session_with_containers,
            data_source_info={
                "notion_workspace_id": str(uuid4()),
                "type": "page",
                "last_edited_time": "2024-01-01T00:00:00Z",
            },
        )

        # Act & Assert
        with pytest.raises(ValueError, match="no notion page found"):
            document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

    def test_empty_data_source_info(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task raises error when data_source_info is empty."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers, data_source_info=None)
        db_session_with_containers.execute(
            update(Document).where(Document.id == context["document"].id).values(data_source_info=None)
        )
        db_session_with_containers.commit()

        # Act & Assert
        with pytest.raises(ValueError, match="no notion page found"):
            document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

    def test_credential_not_found(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task sets document error state when credential is missing."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers, published_index=False)
        mock_external_dependencies["datasource_provider"].get_stored_notion_access_token.side_effect = ValueError(
            "credential not found"
        )

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.ERROR
        assert updated_document.error is not None
        assert "Datasource credential not found" in updated_document.error
        assert updated_document.stopped_at is not None
        mock_external_dependencies["datasource_provider"].get_stored_notion_access_token.assert_called_once()
        mock_external_dependencies["index_processor"].clean.assert_not_called()
        mock_external_dependencies["indexing_runner"].run.assert_not_called()

    def test_page_not_updated(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that task exits early when notion page is unchanged."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)
        mock_external_dependencies["notion_extractor"].get_notion_last_edited_time.return_value = "2024-01-01T00:00:00Z"

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        remaining_segments = db_session_with_containers.scalar(
            select(func.count())
            .select_from(DocumentSegment)
            .where(DocumentSegment.document_id == context["document"].id)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.COMPLETED
        assert updated_document.processing_started_at is None
        assert remaining_segments == 3
        mock_external_dependencies["index_processor"].clean.assert_not_called()
        mock_external_dependencies["indexing_runner"].run.assert_not_called()
        mock_external_dependencies["notion_extractor"].get_notion_last_edited_time.assert_called_once()

    def test_successful_sync_when_page_updated(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test full successful sync flow with SQL state updates and side effects."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)

        context["dataset"].index_struct = '{"type":"weaviate"}'
        db_session_with_containers.commit()
        mock_external_dependencies["index_processor"].clean.side_effect = ParagraphIndexProcessor().clean
        active_transactions: list[bool] = []
        provider = Mock()

        def open_vector(dataset: Dataset, *_args: object, **_kwargs: object) -> Mock:
            session = object_session(dataset)
            active_transactions.append(session is not None and session.in_transaction())
            return provider

        with patch("extensions.application_services.knowledge.Vector", side_effect=open_vector):
            document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        remaining_segments = db_session_with_containers.scalar(
            select(func.count())
            .select_from(DocumentSegment)
            .where(DocumentSegment.document_id == context["document"].id)
        )

        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.PARSING
        assert updated_document.processing_started_at is not None
        assert updated_document.data_source_info_dict.get("last_edited_time") == "2024-01-01T00:00:00Z"
        assert remaining_segments == 0

        clean_call_args = mock_external_dependencies["index_processor"].clean.call_args
        assert clean_call_args is not None
        clean_args, clean_kwargs = clean_call_args
        assert clean_args[0].id == context["dataset"].id
        assert set(clean_args[1]) == set(context["node_ids"])
        assert clean_kwargs.get("with_keywords") is True
        assert clean_kwargs.get("delete_child_chunks") is True
        assert active_transactions == [False]
        provider.delete.assert_not_called()
        provider.delete_by_ids.assert_called_once()
        assert set(provider.delete_by_ids.call_args.args[0]) == set(context["node_ids"])

        mock_external_dependencies["indexing_runner"].run.assert_called_once()
        run_call = mock_external_dependencies["indexing_runner"].run.call_args
        ref = DatasetRef(context["tenant"].id, context["dataset"].id).document(context["document"].id)
        assert run_call.args == ([ref],)
        owned_leases = run_call.kwargs["owned_leases"]
        assert set(owned_leases) == {context["document"].id}
        assert owned_leases[context["document"].id] is not None

    def test_dataset_not_found_during_cleaning(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """A vanished owner skips vector cleanup while the current worker still reindexes."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)

        def _delete_dataset_before_clean(*_args: object, **_kwargs: object) -> Mock:
            db_session_with_containers.execute(delete(Dataset).where(Dataset.id == context["dataset"].id))
            db_session_with_containers.commit()
            return mock_external_dependencies["indexing_runner"]

        mock_external_dependencies["indexing_runner_class"].side_effect = _delete_dataset_before_clean

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.PARSING
        remaining_segments = db_session_with_containers.scalar(
            select(func.count())
            .select_from(DocumentSegment)
            .where(DocumentSegment.document_id == context["document"].id)
        )
        assert remaining_segments == 0
        mock_external_dependencies["index_processor"].clean.assert_not_called()
        mock_external_dependencies["indexing_runner"].run.assert_called_once()

    def test_cleaning_error_continues_to_indexing(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that indexing continues when index cleanup fails."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)
        mock_external_dependencies["index_processor"].clean.side_effect = Exception("Cleaning error")

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        remaining_segments = db_session_with_containers.scalar(
            select(func.count())
            .select_from(DocumentSegment)
            .where(DocumentSegment.document_id == context["document"].id)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.PARSING
        assert remaining_segments == 0
        mock_external_dependencies["index_processor"].clean.assert_called_once()
        mock_external_dependencies["indexing_runner"].run.assert_called_once()

    def test_indexing_runner_document_paused_error(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that DocumentIsPausedError does not flip document into error state."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)
        mock_external_dependencies["indexing_runner"].run.side_effect = DocumentIsPausedError("Document paused")

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.PARSING
        assert updated_document.error is None
        mock_external_dependencies["index_processor"].clean.assert_called_once()
        mock_external_dependencies["indexing_runner"].run.assert_called_once()

    def test_indexing_runner_general_error(
        self, db_session_with_containers: Session, mock_external_dependencies: dict[str, Mock]
    ) -> None:
        """Test that indexing errors are persisted to document state."""
        # Arrange
        context = self._create_notion_sync_context(db_session_with_containers)
        mock_external_dependencies["indexing_runner"].run.side_effect = Exception("Indexing error")

        # Act
        document_indexing_sync_task.run(context["dataset"].id, context["document"].id)

        # Assert
        db_session_with_containers.expire_all()
        updated_document = db_session_with_containers.scalar(
            select(Document).where(Document.id == context["document"].id).limit(1)
        )
        assert updated_document is not None
        assert updated_document.indexing_status == IndexingStatus.ERROR
        assert updated_document.error is not None
        assert "Indexing error" in updated_document.error
        assert updated_document.stopped_at is not None
        mock_external_dependencies["index_processor"].clean.assert_called_once()
        mock_external_dependencies["indexing_runner"].run.assert_called_once()

    def test_resuming_empty_document_leaves_sibling_index_intact(
        self,
        db_session_with_containers: Session,
        mock_external_dependencies: dict[str, Mock],
    ) -> None:
        """Resume CLEANING for an empty sibling without requesting any provider deletion."""
        session = db_session_with_containers
        context = self._create_notion_sync_context(session)
        dataset_id = context["dataset"].id
        document = DocumentIndexingSyncTaskTestDataFactory.create_document(
            session,
            tenant_id=context["tenant"].id,
            dataset_id=dataset_id,
            created_by=context["account"].id,
            data_source_info=context["notion_info"],
            indexing_status=IndexingStatus.CLEANING,
        )
        document_indexing_sync_task.run(dataset_id, document.id)

        session.refresh(document)
        assert document.indexing_status == IndexingStatus.PARSING
        mock_external_dependencies["index_processor"].clean.assert_not_called()
        mock_external_dependencies["indexing_runner"].run.assert_called_once()
        nodes = session.scalars(select(DocumentSegment.index_node_id).where(DocumentSegment.dataset_id == dataset_id))
        assert set(nodes) == set(context["node_ids"])
