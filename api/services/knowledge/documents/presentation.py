"""Project detached document data onto the public response fields."""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict

from enums.knowledge import BuiltInField, MetadataDataSource
from services.knowledge.documents.contracts import (
    DocumentCreationProjection,
    DocumentDetailProjection,
    DocumentMetadataDetail,
    DocumentMetadataFields,
    DocumentPageProjection,
    DocumentReadProjection,
    DocumentSourceFileProjection,
    DocumentSourceInfo,
)
from services.knowledge.entities.read_results import ProcessRuleResult, StoredRules


class DocMetadataDetailItem(TypedDict):
    id: str
    name: str
    type: str
    value: Any


class _UploadDetail(TypedDict):
    id: str
    name: str
    size: int
    extension: str
    mime_type: str | None
    created_by: str
    created_at: float


class _UploadSource(TypedDict):
    upload_file: _UploadDetail


def _format_document_source_detail(
    *,
    data_source_type: str,
    data_source_info: DocumentSourceInfo,
    file: DocumentSourceFileProjection | None,
) -> _UploadSource | DocumentSourceInfo:
    if data_source_type == "upload_file" and file is not None:
        return {
            "upload_file": {
                "id": file.id,
                "name": file.name,
                "size": file.size,
                "extension": file.extension,
                "mime_type": file.mime_type,
                "created_by": file.created_by,
                "created_at": file.created_at.timestamp(),
            }
        }
    if data_source_type in {"notion_import", "website_crawl"}:
        return data_source_info
    return {}


def _format_document_metadata(document: DocumentMetadataFields) -> list[DocMetadataDetailItem] | None:
    details: list[DocMetadataDetailItem] = [
        {"id": field.id, "name": field.name, "type": field.type, "value": document.doc_metadata.get(field.name)}
        for field in document.metadata
    ]
    if document.built_in_enabled:
        details.extend(
            [
                {"id": "built-in", "name": BuiltInField.document_name, "type": "string", "value": document.name},
                {"id": "built-in", "name": BuiltInField.uploader, "type": "string", "value": document.uploader_name},
                {
                    "id": "built-in",
                    "name": BuiltInField.upload_date,
                    "type": "time",
                    "value": str(document.created_at.timestamp()),
                },
                {
                    "id": "built-in",
                    "name": BuiltInField.last_update_date,
                    "type": "time",
                    "value": str(document.updated_at.timestamp()),
                },
                {
                    "id": "built-in",
                    "name": BuiltInField.source,
                    "type": "string",
                    "value": MetadataDataSource[document.data_source_type],
                },
            ]
        )
    return details or None


class _DocumentFields(TypedDict):
    position: int
    data_source_type: str
    dataset_process_rule_id: str | None
    name: str
    created_from: str
    created_by: str
    tokens: int | None
    indexing_status: str
    error: str | None
    enabled: bool
    disabled_by: str | None
    archived: bool
    display_status: str
    doc_form: str
    doc_language: str | None
    summary_index_status: str | None
    hit_count: int
    data_source_detail_dict: _UploadSource | DocumentSourceInfo


class _DocumentRule(TypedDict):
    id: str
    dataset_id: str
    mode: str
    rules: StoredRules | None


class _MetadataDetail(TypedDict):
    id: str
    doc_type: str | None
    doc_metadata: list[DocMetadataDetailItem] | None


class _DocumentDetail(_DocumentFields, _MetadataDetail):
    created_at: int
    updated_at: int
    completed_at: int | None
    disabled_at: int | None
    data_source_info: DocumentSourceInfo
    document_process_rule: _DocumentRule | None
    dataset_process_rule: ProcessRuleResult | None
    indexing_latency: float | None
    segment_count: int
    average_segment_length: int
    need_summary: bool


def _document_fields(document: DocumentReadProjection) -> _DocumentFields:
    """Share the fields whose names and representations agree on list and detail responses."""
    return {
        "position": document.position,
        "data_source_type": document.data_source_type,
        "dataset_process_rule_id": document.dataset_process_rule_id,
        "name": document.name,
        "created_from": document.created_from,
        "created_by": document.created_by,
        "tokens": document.tokens,
        "indexing_status": document.indexing_status,
        "error": document.error,
        "enabled": document.enabled,
        "disabled_by": document.disabled_by,
        "archived": document.archived,
        "display_status": document.display_status,
        "doc_form": document.doc_form,
        "doc_language": document.doc_language,
        "summary_index_status": document.summary_index_status,
        "hit_count": document.hit_count,
        "data_source_detail_dict": _format_document_source_detail(
            data_source_type=document.data_source_type,
            data_source_info=document.data_source_info.copy(),
            file=document.source_file,
        ),
    }


def _document_rule(document: DocumentReadProjection) -> _DocumentRule | None:
    """Keep an absent per-document rule distinct from the dataset default."""
    rule = document.process_rule
    if rule is None:
        return None
    return {"id": rule.id, "dataset_id": rule.dataset_id, "mode": rule.mode, "rules": rule.rules}


def format_document_read_projection(document: DocumentReadProjection) -> dict[str, Any]:
    return {
        **_document_fields(document),
        "id": document.id,
        "data_source_info_dict": document.data_source_info.copy(),
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "disabled_at": document.disabled_at,
        "completed_at": document.completed_at,
        "word_count": document.word_count,
        "need_summary": document.need_summary,
        "completed_segments": document.completed_segments,
        "total_segments": document.total_segments,
        "doc_metadata_details": _format_document_metadata(document),
        "process_rule_dict": _document_rule(document),
    }


def format_document_detail(
    value: DocumentDetailProjection | DocumentMetadataDetail,
) -> _DocumentDetail | _MetadataDetail:
    """Render the requested metadata or full detail, using epoch seconds only on the detail surface."""
    if isinstance(value, DocumentMetadataDetail):
        return {"id": value.id, "doc_type": value.doc_type, "doc_metadata": _format_document_metadata(value)}
    document = value.document
    return {
        **_document_fields(document),
        "id": document.id,
        "doc_type": value.doc_type,
        "doc_metadata": _format_document_metadata(document),
        "created_at": int(document.created_at.timestamp()),
        "updated_at": int(document.updated_at.timestamp()),
        "completed_at": int(document.completed_at.timestamp()) if document.completed_at else None,
        "disabled_at": int(document.disabled_at.timestamp()) if document.disabled_at else None,
        "data_source_info": document.data_source_info.copy(),
        "document_process_rule": _document_rule(document),
        "dataset_process_rule": value.dataset_process_rule,
        "indexing_latency": value.indexing_latency,
        "segment_count": value.segment_count,
        "average_segment_length": (document.word_count or 0) // value.segment_count if value.segment_count else 0,
        "need_summary": bool(document.need_summary),
    }


def format_document_page(page: DocumentPageProjection) -> dict[str, Any]:
    return {
        "data": [format_document_read_projection(document) for document in page.documents],
        "has_more": page.has_more,
        "limit": page.limit,
        "total": page.total,
        "page": page.page,
    }


class _CreatedDataset(TypedDict):
    id: str
    name: str
    description: str | None
    permission: str
    data_source_type: str | None
    indexing_technique: str | None
    created_by: str
    created_at: datetime


class DocumentCreationResult(TypedDict):
    dataset: _CreatedDataset
    documents: list[dict[str, Any]]
    batch: str


def format_document_creation(result: DocumentCreationProjection) -> DocumentCreationResult:
    return {
        "dataset": {
            "id": result.dataset.id,
            "name": result.dataset.name,
            "description": result.dataset.description,
            "permission": result.dataset.permission,
            "data_source_type": result.dataset.data_source_type,
            "indexing_technique": result.dataset.indexing_technique,
            "created_by": result.dataset.created_by,
            "created_at": result.dataset.created_at,
        },
        "documents": [format_document_read_projection(document) for document in result.documents],
        "batch": result.batch,
    }
