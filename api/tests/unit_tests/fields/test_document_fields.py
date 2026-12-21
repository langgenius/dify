import json
from datetime import datetime

from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from fields.document_fields import DocumentProcessRuleResponse, DocumentResponse, DocumentSourceDetailResponse
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom
from models.model import UploadFile
from repositories.knowledge.documents.document_query_repository import load_document_read_projections
from services.knowledge.documents.presentation import format_document_read_projection


def test_document_detail_serializes_after_session_closes(sqlite_session: Session) -> None:
    upload = UploadFile(
        tenant_id="tenant-1",
        storage_type=StorageType.LOCAL,
        key="documents/source.txt",
        name="source.txt",
        size=12,
        extension=".txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime(2024, 1, 1),
        used=True,
    )
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Dataset", created_by="account-1")
    sqlite_session.add_all([dataset, upload])
    sqlite_session.flush()

    document = Document(
        id="document-1",
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        data_source_info=json.dumps({"upload_file_id": upload.id}),
        batch="batch-1",
        name="source.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by="account-1",
        doc_metadata=None,
    )
    segment = DocumentSegment(
        tenant_id=document.tenant_id,
        dataset_id=document.dataset_id,
        document_id=document.id,
        position=1,
        content="hello world",
        word_count=2,
        tokens=2,
        created_by="account-1",
        hit_count=3,
    )
    sqlite_session.add(document)
    sqlite_session.flush()
    sqlite_session.add(segment)
    sqlite_session.flush()
    source = format_document_read_projection(load_document_read_projections([document], session=sqlite_session)[0])
    source["error"] = "provider unavailable"
    sqlite_session.expire_all()
    sqlite_session.close()
    response = DocumentResponse.model_validate(source).model_dump(mode="json")

    assert response["data_source_detail_dict"]["upload_file"]["name"] == "source.txt"
    assert response["hit_count"] == 3
    assert response["doc_metadata"] == []
    assert response["error"] == "provider unavailable"


def test_process_rule_reads_the_legacy_delimiter_as_separator() -> None:
    rule = DocumentProcessRuleResponse.model_validate(
        {
            "mode": "custom",
            "rules": {
                "pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": True}],
                "segmentation": {"delimiter": "\n\n", "max_tokens": 500},
            },
        }
    )

    assert rule.model_dump(mode="json") == {
        "mode": "custom",
        "rules": {
            "pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": True}],
            "segmentation": {"separator": "\n\n", "max_tokens": 500, "chunk_overlap": 0},
            "parent_mode": None,
            "subchunk_segmentation": None,
        },
    }


def test_source_detail_keeps_notion_and_website_source_info() -> None:
    detail = DocumentSourceDetailResponse.model_validate({"url": "https://example.com", "title": "Example"})

    assert detail.model_dump(mode="json") == {"url": "https://example.com", "title": "Example"}
