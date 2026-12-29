import json
import pickle
from datetime import UTC, datetime
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.rag.entities import ParentMode
from core.rag.index_processor.constant.index_type import IndexStructureType
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from fields.dataset_fields import DatasetRetrievalModelResponse
from models.account import Account
from models.dataset import (
    ChildChunk,
    Dataset,
    DatasetGraphChunkLink,
    DatasetGraphEntity,
    DatasetGraphExtractionFailure,
    DatasetGraphRelation,
    DatasetKeywordTable,
    DatasetProcessRule,
    DatasetQuery,
    Document,
    DocumentSegment,
    Embedding,
    SegmentAttachmentBinding,
)
from models.enums import (
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    ProcessRuleMode,
)
from models.model import UploadFile
from repositories.knowledge.dataset_read_repository import (
    build_dataset_detail_prefetch,
    get_dataset_creator,
    get_dataset_doc_form,
    get_dataset_keyword_table,
    get_latest_dataset_process_rule,
)
from repositories.knowledge.document_query_repository import (
    get_document_dataset,
    get_document_hit_count,
    get_document_process_rule,
    get_document_segment_count,
)
from repositories.knowledge.keyword_table_repository import load_keyword_table
from repositories.knowledge.segment_query_repository import (
    get_segment_attachment_files,
    get_segment_child_chunks,
    get_segment_dataset,
    get_segment_document,
)
from services.knowledge.dataset_read_service import get_dataset_queries
from services.knowledge.segments.adapters import format_segment_attachments
from tests.helpers.unit.config_override import apply_config_overrides


def _make_dataset(
    *,
    dataset_id: str = "dataset-1",
    tenant_id: str = "tenant-1",
    created_by: str = "account-1",
    provider: str = "vendor",
) -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name=f"Dataset {dataset_id}",
        data_source_type=DataSourceType.UPLOAD_FILE,
        created_by=created_by,
        provider=provider,
        built_in_field_enabled=False,
    )


def _make_document(
    *,
    document_id: str = "document-1",
    dataset_id: str = "dataset-1",
    tenant_id: str = "tenant-1",
    process_rule_id: str | None = None,
    position: int = 1,
    word_count: int | None = None,
    indexing_status: IndexingStatus = IndexingStatus.WAITING,
) -> Document:
    document = Document(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=position,
        data_source_type=DataSourceType.UPLOAD_FILE,
        dataset_process_rule_id=process_rule_id,
        batch="batch-1",
        name=f"{document_id}.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by="account-1",
        word_count=word_count,
        indexing_status=indexing_status,
    )
    document.id = document_id
    return document


def _make_segments(document: Document, hit_counts: list[int]) -> list[DocumentSegment]:
    return [
        DocumentSegment(
            tenant_id=document.tenant_id,
            dataset_id=document.dataset_id,
            document_id=document.id,
            position=position,
            content=f"Segment {position}",
            word_count=2,
            tokens=2,
            created_by="account-1",
            hit_count=hit_count,
        )
        for position, hit_count in enumerate(hit_counts, start=1)
    ]


class TestDatasetModelValidation:
    """Test suite for Dataset model validation and basic operations."""

    @pytest.mark.parametrize("sqlite_session", [(Dataset, Account, DatasetProcessRule, Document)], indirect=True)
    def test_session_aware_dataset_getters_use_caller_session(self, sqlite_session: Session) -> None:
        account = Account(name="Ada", email="ada@example.com")
        account.id = "account-1"
        dataset = _make_dataset(created_by=account.id)
        process_rule = DatasetProcessRule(
            dataset_id=dataset.id,
            mode=ProcessRuleMode.CUSTOM,
            rules=json.dumps({"segmentation": {"max_tokens": 100}}),
            created_by=dataset.created_by,
        )
        document = _make_document(dataset_id=dataset.id)
        document.doc_form = IndexStructureType.PARAGRAPH_INDEX
        sqlite_session.add_all([dataset, account, process_rule, document])
        sqlite_session.flush()

        assert get_dataset_creator(dataset, session=sqlite_session) is account
        assert get_latest_dataset_process_rule(dataset, session=sqlite_session) is process_rule
        assert get_dataset_doc_form(dataset, session=sqlite_session) == IndexStructureType.PARAGRAPH_INDEX

    @pytest.mark.parametrize("sqlite_session", [(Dataset, Document)], indirect=True)
    def test_get_doc_form_ignores_foreign_tenant_document(self, sqlite_session: Session) -> None:
        dataset = _make_dataset()
        foreign_document = _make_document(
            dataset_id=dataset.id,
            tenant_id="tenant-2",
        )
        foreign_document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
        sqlite_session.add_all([dataset, foreign_document])
        sqlite_session.flush()

        assert get_dataset_doc_form(dataset, session=sqlite_session) is None

    @pytest.mark.parametrize("sqlite_session", [(Dataset, DatasetKeywordTable)], indirect=True)
    def test_get_dataset_keyword_table_uses_caller_session(self, sqlite_session: Session) -> None:
        dataset = _make_dataset()
        keyword_table = DatasetKeywordTable(
            dataset_id=dataset.id,
            keyword_table=json.dumps({"keyword": ["node-1"]}),
        )
        sqlite_session.add_all([dataset, keyword_table])
        sqlite_session.flush()

        result = get_dataset_keyword_table(dataset, session=sqlite_session)

        assert result is keyword_table

    def test_dataset_index_struct_dict_property(self) -> None:
        """Test index_struct_dict property parsing."""
        # Arrange
        index_struct_data = {"type": "vector", "dimension": 1536}
        dataset = _make_dataset()
        dataset.index_struct = json.dumps(index_struct_data)

        # Act
        result = dataset.index_struct_dict

        # Assert
        assert result == index_struct_data
        assert result is not None
        assert result["type"] == "vector"
        assert result["dimension"] == 1536

    def test_dataset_index_struct_dict_property_none(self) -> None:
        """Test index_struct_dict property when index_struct is None."""
        # Arrange
        dataset = _make_dataset()

        # Act
        result = dataset.index_struct_dict

        # Assert
        assert result is None

    def test_dataset_external_retrieval_model_property(self) -> None:
        """Test external_retrieval_model property with default values."""
        # Arrange
        dataset = _make_dataset()

        # Act
        result = dataset.external_retrieval_model

        # Assert
        assert result["top_k"] == 2
        assert result["score_threshold"] == 0.0

    @pytest.mark.parametrize("sqlite_session", [(DatasetQuery, UploadFile)], indirect=True)
    def test_dataset_query_get_queries_uses_caller_session(self, sqlite_session: Session) -> None:
        dataset_query = DatasetQuery(
            dataset_id=str(uuid4()),
            content=json.dumps([{"content_type": "image_query", "content": "f030575b-8ac7-4824-949d-8a1cd575c082"}]),
            source="hit_testing",
            source_app_id=None,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=str(uuid4()),
        )
        upload_file = UploadFile(
            tenant_id="tenant-1",
            storage_type=StorageType.LOCAL,
            key="image.png",
            name="image.png",
            size=10,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
            created_at=datetime(2024, 1, 1),
            used=False,
        )
        upload_file.id = "f030575b-8ac7-4824-949d-8a1cd575c082"
        sqlite_session.add_all([_make_dataset(dataset_id=dataset_query.dataset_id), dataset_query, upload_file])
        sqlite_session.flush()

        with patch("services.knowledge.dataset_read_service.sign_upload_file_preview_url", return_value="signed-url"):
            queries = get_dataset_queries(dataset_query, session=sqlite_session)

        assert queries == [
            {
                "content_type": "image_query",
                "content": "f030575b-8ac7-4824-949d-8a1cd575c082",
                "file_info": {
                    "id": "f030575b-8ac7-4824-949d-8a1cd575c082",
                    "name": "image.png",
                    "size": 10,
                    "extension": "png",
                    "mime_type": "image/png",
                    "source_url": "signed-url",
                },
            }
        ]

    def test_dataset_retrieval_model_dict_property(self) -> None:
        """Test retrieval_model_dict property with default values."""
        # Arrange
        dataset = _make_dataset()

        # Act
        result = dataset.retrieval_model_dict

        # Assert
        assert result["top_k"] == 2
        assert result["reranking_enable"] is False
        assert result["score_threshold_enabled"] is False

    def test_dataset_retrieval_model_dict_property_merges_partial_values(self) -> None:
        """Test retrieval_model_dict property fills in missing legacy keys."""
        # Arrange
        dataset = Dataset(
            tenant_id=str(uuid4()),
            name="Test Dataset",
            data_source_type=DataSourceType.UPLOAD_FILE,
            created_by=str(uuid4()),
            retrieval_model={
                "top_k": 4,
                "score_threshold_enabled": True,
                "score_threshold": 0.42,
            },
        )

        # Act
        result = dataset.retrieval_model_dict

        # Assert
        assert result["search_method"] == "semantic_search"
        assert result["reranking_enable"] is False
        assert result["top_k"] == 4
        assert result["score_threshold_enabled"] is True
        assert result["score_threshold"] == 0.42

    @pytest.mark.parametrize("blank", [None, ""])
    def test_dataset_retrieval_model_dict_normalizes_blank_legacy_values(self, blank: str | None) -> None:
        stored = {
            "search_method": blank,
            "reranking_enable": blank,
            "reranking_model": blank,
            "score_threshold_enabled": blank,
            "top_k": 4,
        }
        dataset = Dataset(retrieval_model=stored.copy())

        response = DatasetRetrievalModelResponse.model_validate(dataset.retrieval_model_dict)

        assert response.search_method == "semantic_search"
        assert response.reranking_enable is False
        assert response.score_threshold_enabled is False
        assert response.reranking_model.reranking_provider_name == ""
        assert response.reranking_model.reranking_model_name == ""
        assert response.top_k == 4
        assert dataset.retrieval_model == stored

    @pytest.mark.parametrize("flag", [True, False, "true", "false"])
    def test_dataset_retrieval_model_dict_preserves_explicit_settings(self, flag: bool | str) -> None:
        stored = {
            "search_method": "keyword_search",
            "reranking_enable": flag,
            "reranking_model": {"reranking_provider_name": "provider", "reranking_model_name": "model"},
            "score_threshold_enabled": flag,
            "score_threshold": 0,
            "top_k": 4,
        }
        dataset = Dataset(retrieval_model=stored.copy())

        response = DatasetRetrievalModelResponse.model_validate(dataset.retrieval_model_dict)

        assert response.search_method == "keyword_search"
        assert response.reranking_enable is (flag is True or flag == "true")
        assert response.score_threshold_enabled is response.reranking_enable
        assert response.reranking_model.reranking_model_name == "model"
        assert response.score_threshold == 0
        assert response.top_k == 4
        assert dataset.retrieval_model == stored

    @pytest.mark.parametrize("field", ["search_method", "reranking_enable", "score_threshold_enabled"])
    def test_dataset_retrieval_model_dict_does_not_hide_unknown_values(self, field: str) -> None:
        dataset = Dataset(retrieval_model={field: "invalid"})

        with pytest.raises(ValidationError) as error:
            DatasetRetrievalModelResponse.model_validate(dataset.retrieval_model_dict)

        assert error.value.errors()[0]["loc"] == (field,)

    def test_dataset_gen_collection_name_by_id(self) -> None:
        """Test static method for generating collection name."""
        # Arrange
        dataset_id = "12345678-1234-1234-1234-123456789abc"

        # Act
        collection_name = Dataset.gen_collection_name_by_id(dataset_id)

        # Assert
        assert "12345678_1234_1234_1234_123456789abc" in collection_name
        assert "-" not in collection_name.split("_")[-1]


class TestDocumentModelRelationships:
    """Test suite for Document model relationships and properties."""

    @pytest.mark.parametrize("sqlite_session", [(Document, DatasetProcessRule, DocumentSegment)], indirect=True)
    def test_session_aware_document_getters_use_caller_session(self, sqlite_session: Session) -> None:
        process_rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.CUSTOM,
            rules=None,
            created_by="account-1",
        )
        document = _make_document(process_rule_id=process_rule.id)
        segments = [
            DocumentSegment(
                tenant_id=document.tenant_id,
                dataset_id=document.dataset_id,
                document_id=document.id,
                position=position,
                content=f"Segment {position}",
                word_count=2,
                tokens=2,
                created_by="account-1",
                hit_count=hit_count,
            )
            for position, hit_count in [(1, 2), (2, 1), (3, 4)]
        ]
        sqlite_session.add_all([process_rule, document, *segments])
        sqlite_session.flush()

        assert get_document_process_rule(document, session=sqlite_session) is process_rule
        assert get_document_segment_count(document, session=sqlite_session) == 3
        assert get_document_hit_count(document, session=sqlite_session) == 7

    @pytest.mark.parametrize(
        ("indexing_status", "is_paused", "enabled", "archived", "expected"),
        [
            (IndexingStatus.WAITING, False, True, False, "queuing"),
            (IndexingStatus.PARSING, True, True, False, "paused"),
            (IndexingStatus.PARSING, False, True, False, "indexing"),
            (IndexingStatus.CLEANING, False, True, False, "indexing"),
            (IndexingStatus.SPLITTING, False, True, False, "indexing"),
            (IndexingStatus.INDEXING, False, True, False, "indexing"),
            (IndexingStatus.ERROR, False, True, False, "error"),
            (IndexingStatus.COMPLETED, False, True, False, "available"),
            (IndexingStatus.COMPLETED, False, False, False, "disabled"),
            (IndexingStatus.COMPLETED, False, True, True, "archived"),
        ],
    )
    def test_document_display_status(
        self, indexing_status: IndexingStatus, is_paused: bool, enabled: bool, archived: bool, expected: str
    ) -> None:
        document = _make_document(indexing_status=indexing_status)
        document.is_paused = is_paused
        document.enabled = enabled
        document.archived = archived

        assert document.display_status == expected

    def test_document_data_source_info_dict_property(self) -> None:
        """Test data_source_info_dict property parsing."""
        # Arrange
        data_source_info = {"upload_file_id": str(uuid4()), "file_name": "test.pdf"}
        document = Document(
            tenant_id=str(uuid4()),
            dataset_id=str(uuid4()),
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch_001",
            name="test.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=str(uuid4()),
            data_source_info=json.dumps(data_source_info),
        )

        # Act
        result = document.data_source_info_dict

        # Assert
        assert result == data_source_info
        assert "upload_file_id" in result
        assert "file_name" in result

    def test_document_data_source_info_dict_property_empty(self) -> None:
        """Test data_source_info_dict property when data_source_info is None."""
        # Arrange
        document = Document(
            tenant_id=str(uuid4()),
            dataset_id=str(uuid4()),
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch_001",
            name="test.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=str(uuid4()),
        )

        # Act
        result = document.data_source_info_dict

        # Assert
        assert result == {}

    @pytest.mark.parametrize("sqlite_session", [(Document, Dataset)], indirect=True)
    def test_document_get_dataset_uses_caller_session(self, sqlite_session: Session) -> None:
        dataset = _make_dataset()
        document = _make_document(dataset_id=dataset.id)
        sqlite_session.add_all([dataset, document])
        sqlite_session.flush()

        assert get_document_dataset(document, session=sqlite_session) is dataset

    @pytest.mark.parametrize("sqlite_session", [(Document, DocumentSegment)], indirect=True)
    def test_document_average_segment_length(
        self,
        sqlite_session: Session,
    ) -> None:
        """Test average_segment_length property calculation."""
        # Arrange
        document = Document(
            tenant_id=str(uuid4()),
            dataset_id=str(uuid4()),
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch_001",
            name="test.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=str(uuid4()),
            word_count=1000,
        )
        sqlite_session.add(document)
        sqlite_session.flush()
        sqlite_session.add_all(_make_segments(document, [0] * 10))
        sqlite_session.commit()

        # Act
        result = document.to_dict(
            segment_count=get_document_segment_count(document, session=sqlite_session), hit_count=0, process_rule=None
        )["average_segment_length"]

        # Assert
        assert result == 100

    def test_document_average_segment_length_zero(self) -> None:
        """Test average_segment_length property when word_count is zero."""
        # Arrange
        document = Document(
            tenant_id=str(uuid4()),
            dataset_id=str(uuid4()),
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch_001",
            name="test.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=str(uuid4()),
            word_count=0,
        )

        # Act
        result = document.to_dict(segment_count=0, hit_count=0, process_rule=None)["average_segment_length"]

        # Assert
        assert result == 0


class TestDocumentSegmentIndexing:
    """Test suite for DocumentSegment model indexing and operations."""

    @pytest.mark.parametrize(
        "sqlite_session", [(DocumentSegment, Document, DatasetProcessRule, ChildChunk)], indirect=True
    )
    def test_get_child_chunks_uses_caller_session(self, sqlite_session: Session) -> None:
        process_rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.HIERARCHICAL,
            rules=json.dumps({"parent_mode": ParentMode.PARAGRAPH}),
            created_by="account-1",
        )
        document = _make_document(process_rule_id=process_rule.id)
        segment = DocumentSegment(
            tenant_id=document.tenant_id,
            dataset_id=document.dataset_id,
            document_id=document.id,
            position=1,
            content="Test content",
            word_count=2,
            tokens=5,
            created_by=str(uuid4()),
        )
        child_chunk = ChildChunk(
            tenant_id=segment.tenant_id,
            dataset_id=segment.dataset_id,
            document_id=segment.document_id,
            segment_id=segment.id,
            position=1,
            content="",
            word_count=0,
            created_by="account-id",
        )
        sqlite_session.add_all([process_rule, document, segment, child_chunk])
        sqlite_session.flush()

        result = get_segment_child_chunks(segment, session=sqlite_session)
        assert result == [child_chunk]

    @pytest.mark.parametrize(
        "sqlite_session", [(DocumentSegment, Document, DatasetProcessRule, ChildChunk)], indirect=True
    )
    def test_get_child_chunks_includes_full_doc_unless_explicitly_hidden(self, sqlite_session: Session) -> None:
        process_rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.HIERARCHICAL,
            rules=json.dumps({"parent_mode": ParentMode.FULL_DOC}),
            created_by="account-1",
        )
        document = _make_document(process_rule_id=process_rule.id)
        segment = DocumentSegment(
            tenant_id=document.tenant_id,
            dataset_id=document.dataset_id,
            document_id=document.id,
            position=1,
            content="Test content",
            word_count=2,
            tokens=5,
            created_by=str(uuid4()),
        )
        child_chunk = ChildChunk(
            tenant_id=segment.tenant_id,
            dataset_id=segment.dataset_id,
            document_id=segment.document_id,
            segment_id=segment.id,
            position=1,
            content="",
            word_count=0,
            created_by="account-id",
        )
        sqlite_session.add_all([process_rule, document, segment, child_chunk])
        sqlite_session.flush()

        result = get_segment_child_chunks(segment, session=sqlite_session)
        response_result = get_segment_child_chunks(segment, session=sqlite_session, include_full_doc=False)
        assert result == [child_chunk]
        assert response_result == []

    @pytest.mark.parametrize("sqlite_session", [(Dataset, Document, DocumentSegment)], indirect=True)
    def test_relationship_getters_use_caller_session(self, sqlite_session: Session) -> None:
        dataset = _make_dataset()
        document = _make_document(dataset_id=dataset.id)
        segment = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=1,
            content="Test content",
            word_count=2,
            tokens=5,
            created_by=str(uuid4()),
        )
        sqlite_session.add_all([dataset, document, segment])
        sqlite_session.flush()

        assert get_segment_dataset(segment, session=sqlite_session) is dataset
        assert get_segment_document(segment, session=sqlite_session) is document

    @pytest.mark.parametrize("sqlite_session", [(DocumentSegment, UploadFile, SegmentAttachmentBinding)], indirect=True)
    def test_document_segment_attachments_prefers_files_url_for_source_url(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test attachment source URLs use FILES_URL before falling back to CONSOLE_API_URL."""
        # Arrange
        segment = DocumentSegment(
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            document_id="document-1",
            position=1,
            content="Test",
            word_count=1,
            tokens=2,
            created_by="user-1",
        )
        segment.id = "segment-1"
        attachment = UploadFile(
            tenant_id="tenant-1",
            storage_type=StorageType.LOCAL,
            key="upload-1-key",
            name="image.png",
            size=128,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user-1",
            created_at=datetime(2023, 11, 14, tzinfo=UTC),
            used=False,
        )
        attachment.id = "upload-1"
        binding = SegmentAttachmentBinding(
            tenant_id=segment.tenant_id,
            dataset_id=segment.dataset_id,
            document_id=segment.document_id,
            segment_id=segment.id,
            attachment_id=attachment.id,
        )
        sqlite_session.add_all([segment, attachment, binding])
        sqlite_session.flush()

        monkeypatch.setattr("services.knowledge.segments.adapters.time.time", lambda: 1700000000)
        monkeypatch.setattr("services.knowledge.segments.adapters.os.urandom", lambda _: b"\x01" * 16)
        apply_config_overrides(
            monkeypatch,
            SECRET_KEY="unit-secret",
            FILES_URL="https://files.example.com",
            CONSOLE_API_URL="https://console.example.com",
        )

        # Act
        attachments = format_segment_attachments(get_segment_attachment_files(segment, session=sqlite_session))

        # Assert
        assert len(attachments) == 1
        source_url = attachments[0]["source_url"]
        parsed = urlparse(source_url)
        query = parse_qs(parsed.query)
        assert parsed.netloc == "files.example.com"
        assert parsed.path == "/files/upload-1/image-preview"
        assert query["timestamp"] == ["1700000000"]
        assert query["nonce"] == ["01010101010101010101010101010101"]
        assert query["sign"][0]


class TestEmbeddingStorage:
    """Test suite for Embedding model storage and retrieval."""

    def test_embedding_set_and_get_embedding(self) -> None:
        """Test setting and getting embedding data."""
        # Arrange
        embedding_data = [0.1, 0.2, 0.3, 0.4, 0.5]
        embedding = Embedding(
            model_name="text-embedding-ada-002",
            hash="test_hash",
            provider_name="openai",
            embedding=b"",
        )

        # Act
        embedding.set_embedding(embedding_data)
        retrieved_data = embedding.get_embedding()

        # Assert
        assert retrieved_data == embedding_data
        assert len(retrieved_data) == 5
        assert retrieved_data[0] == 0.1
        assert retrieved_data[4] == 0.5

    def test_embedding_pickle_serialization(self) -> None:
        """Test embedding data is properly pickled."""
        # Arrange
        embedding_data = [0.1, 0.2, 0.3]
        embedding = Embedding(
            model_name="text-embedding-ada-002",
            hash="test_hash",
            provider_name="openai",
            embedding=b"",
        )

        # Act
        embedding.set_embedding(embedding_data)

        # Assert
        # Verify the embedding is stored as pickled binary data
        assert isinstance(embedding.embedding, bytes)
        # Verify we can unpickle it
        unpickled_data = pickle.loads(embedding.embedding)  # noqa: S301
        assert unpickled_data == embedding_data


class TestDatasetProcessRule:
    """Test suite for DatasetProcessRule model."""

    def test_dataset_process_rule_with_rules_dict(self) -> None:
        """Test dataset process rule with rules dictionary."""
        # Arrange
        rules_data = {
            "pre_processing_rules": [
                {"id": "remove_extra_spaces", "enabled": True},
                {"id": "remove_urls_emails", "enabled": False},
            ],
            "segmentation": {"delimiter": "\n", "max_tokens": 500, "chunk_overlap": 50},
        }
        process_rule = DatasetProcessRule(
            dataset_id=str(uuid4()),
            mode=ProcessRuleMode.CUSTOM,
            created_by=str(uuid4()),
            rules=json.dumps(rules_data),
        )

        # Act
        result = process_rule.rules_dict

        # Assert
        assert result == rules_data
        assert result is not None
        assert "pre_processing_rules" in result
        assert "segmentation" in result

    def test_dataset_process_rule_to_dict(self) -> None:
        """Test dataset process rule to_dict method."""
        # Arrange
        dataset_id = str(uuid4())
        rules_data = {"test": "data"}
        process_rule = DatasetProcessRule(
            dataset_id=dataset_id,
            mode=ProcessRuleMode.AUTOMATIC,
            created_by=str(uuid4()),
            rules=json.dumps(rules_data),
        )

        # Act
        result = process_rule.to_dict()

        # Assert
        assert result["dataset_id"] == dataset_id
        assert result["mode"] == ProcessRuleMode.AUTOMATIC
        assert result["rules"] == rules_data


class TestDatasetKeywordTable:
    """Test suite for DatasetKeywordTable model."""

    def test_dataset_keyword_table_creation(self) -> None:
        """Test creating a dataset keyword table."""
        # Arrange
        dataset_id = str(uuid4())
        keyword_data = {"test": ["node1", "node2"], "keyword": ["node3"]}

        # Act
        keyword_table = DatasetKeywordTable(
            dataset_id=dataset_id,
            keyword_table=json.dumps(keyword_data),
        )

        # Assert
        assert keyword_table.dataset_id == dataset_id
        assert keyword_table.data_source_type == "database"  # Default value

    @pytest.mark.parametrize("sqlite_session", [(Dataset, DatasetKeywordTable)], indirect=True)
    def test_get_keyword_table_dict_from_database_uses_caller_session(self, sqlite_session: Session) -> None:
        dataset = _make_dataset()
        keyword_table = DatasetKeywordTable(
            dataset_id=dataset.id,
            keyword_table=json.dumps({"__data__": {"table": {"keyword": ["node-1"]}}}),
            data_source_type="database",
        )
        sqlite_session.add_all([dataset, keyword_table])
        sqlite_session.flush()

        result = load_keyword_table(
            storage=Mock(),
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            storage_type=keyword_table.data_source_type,
            data=keyword_table.keyword_table,
        )

        assert result == {"__data__": {"table": {"keyword": {"node-1"}}}}


class TestModelIntegration:
    """Test suite for model integration scenarios."""

    @pytest.mark.parametrize("sqlite_session", [(Document, DocumentSegment)], indirect=True)
    def test_document_to_dict_serialization(
        self,
        sqlite_session: Session,
    ) -> None:
        """Test document to_dict method for serialization."""
        # Arrange
        tenant_id = str(uuid4())
        dataset_id = str(uuid4())
        created_by = str(uuid4())

        document = Document(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch_001",
            name="test.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=created_by,
            word_count=100,
            indexing_status=IndexingStatus.COMPLETED,
        )
        sqlite_session.add(document)
        sqlite_session.flush()
        sqlite_session.add_all(_make_segments(document, [2, 2, 2, 2, 2]))
        sqlite_session.commit()

        # Act
        result = document.to_dict(
            segment_count=get_document_segment_count(document, session=sqlite_session),
            hit_count=get_document_hit_count(document, session=sqlite_session),
            process_rule=get_document_process_rule(document, session=sqlite_session),
        )

        # Assert
        assert result["tenant_id"] == tenant_id
        assert result["dataset_id"] == dataset_id
        assert result["name"] == "test.pdf"
        assert result["word_count"] == 100
        assert result["indexing_status"] == IndexingStatus.COMPLETED
        assert result["segment_count"] == 5
        assert result["hit_count"] == 10


class TestDatasetAvailableDocumentCount:
    """Regression coverage for the production dataset-detail batch projection."""

    def test_counts_only_completed_enabled_documents(self, sqlite_session: Session) -> None:
        dataset = _make_dataset(dataset_id=str(uuid4()), tenant_id=str(uuid4()))
        completed = _make_document(
            document_id=str(uuid4()),
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
            indexing_status=IndexingStatus.COMPLETED,
        )
        waiting = _make_document(
            document_id=str(uuid4()),
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
            position=2,
            indexing_status=IndexingStatus.WAITING,
        )
        sqlite_session.add_all([dataset, completed, waiting])
        sqlite_session.flush()

        prefetch = build_dataset_detail_prefetch([dataset], session=sqlite_session)
        assert prefetch.available_document_counts.get(dataset.id, 0) == 1


# Knowledge-graph rows identify themselves by what they hold, not only their id.
def test_graph_rows_show_their_content_in_logs() -> None:
    entity = DatasetGraphEntity(
        tenant_id="tenant", dataset_id="dataset", name="acme", display_name="Acme", entity_type="organization"
    )
    relation = DatasetGraphRelation(
        tenant_id="tenant",
        dataset_id="dataset",
        source_entity_id=entity.id,
        target_entity_id=entity.id,
        predicate="owns",
    )
    link = DatasetGraphChunkLink(tenant_id="tenant", dataset_id="dataset", document_id="document", index_node_id="node")
    failure = DatasetGraphExtractionFailure(
        tenant_id="tenant", dataset_id="dataset", document_id="document", index_node_id="node", error="503"
    )

    assert repr(entity) == f"<DatasetGraphEntity id={entity.id} name=acme type=organization>"
    assert repr(relation) == f"<DatasetGraphRelation id={relation.id} predicate=owns>"
    assert repr(link) == f"<DatasetGraphChunkLink id={link.id} index_node_id=node>"
    assert repr(failure) == f"<DatasetGraphExtractionFailure id={failure.id} index_node_id=node>"
