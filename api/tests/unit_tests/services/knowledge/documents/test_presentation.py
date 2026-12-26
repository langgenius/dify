from datetime import datetime

import pytest
from pydantic import TypeAdapter

from services.knowledge.documents.contracts import (
    DocumentMetadataDetail,
    DocumentMetadataProjection,
    DocumentSourceFileProjection,
    DocumentSourceInfo,
)
from services.knowledge.documents.presentation import _format_document_source_detail, format_document_detail

_source_info = TypeAdapter(DocumentSourceInfo)


@pytest.mark.parametrize("source", ["notion_import", "website_crawl"])
def test_remote_source_detail_preserves_provider_fields(source: str) -> None:
    """Remote sources keep provider-specific fields through validation and formatting."""
    raw = {"url": "https://example.org", "title": "Guide"}
    info = _source_info.validate_python(raw)
    assert _format_document_source_detail(data_source_type=source, data_source_info=info, file=None) == raw


def test_upload_detail_requires_verified_file() -> None:
    created = datetime(2024, 1, 1)
    file = DocumentSourceFileProjection("file", "guide.txt", 12, "txt", "text/plain", "owner", created)
    assert (
        _format_document_source_detail(
            data_source_type="upload_file", data_source_info={"upload_file_id": "file"}, file=None
        )
        == {}
    )
    assert _format_document_source_detail(data_source_type="upload_file", data_source_info={}, file=file) == {
        "upload_file": {
            "id": "file",
            "name": "guide.txt",
            "size": 12,
            "extension": "txt",
            "mime_type": "text/plain",
            "created_by": "owner",
            "created_at": created.timestamp(),
        }
    }


def test_metadata_detail_only_exposes_bound_fields() -> None:
    value = DocumentMetadataDetail(
        id="id",
        doc_type=None,
        name="guide.txt",
        data_source_type="upload_file",
        created_at=datetime(2024, 1, 1),
        updated_at=datetime(2024, 2, 1),
        metadata=(DocumentMetadataProjection("field", "department", "string"),),
        doc_metadata={"department": "support", "internal": 1},
        built_in_enabled=False,
        uploader_name=None,
    )
    assert format_document_detail(value) == {
        "id": "id",
        "doc_type": None,
        "doc_metadata": [{"id": "field", "name": "department", "type": "string", "value": "support"}],
    }
