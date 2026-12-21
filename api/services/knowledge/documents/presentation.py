"""Project detached document data onto the public response fields."""

from __future__ import annotations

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
)


class DocMetadataDetailItem(TypedDict):
    id: str
    name: str
    type: str
    value: Any


def _format_document_source_detail(
    *,
    data_source_type: str,
    data_source_info: dict[str, object],
    file: DocumentSourceFileProjection | None,
) -> dict[str, Any]:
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


def format_document_read_projection(document: DocumentReadProjection) -> dict[str, Any]:
    process_rule = document.process_rule
    return {
        "id": document.id,
        "position": document.position,
        "data_source_type": document.data_source_type,
        "data_source_info_dict": dict(document.data_source_info),
        "dataset_process_rule_id": document.dataset_process_rule_id,
        "name": document.name,
        "created_from": document.created_from,
        "created_by": document.created_by,
        "created_at": document.created_at,
        "tokens": document.tokens,
        "indexing_status": document.indexing_status,
        "error": document.error,
        "enabled": document.enabled,
        "disabled_at": document.disabled_at,
        "disabled_by": document.disabled_by,
        "archived": document.archived,
        "display_status": document.display_status,
        "word_count": document.word_count,
        "doc_form": document.doc_form,
        "doc_language": document.doc_language,
        "updated_at": document.updated_at,
        "completed_at": document.completed_at,
        "summary_index_status": document.summary_index_status,
        "need_summary": document.need_summary,
        "completed_segments": document.completed_segments,
        "total_segments": document.total_segments,
        "data_source_detail_dict": _format_document_source_detail(
            data_source_type=document.data_source_type,
            data_source_info=dict(document.data_source_info),
            file=document.source_file,
        ),
        "hit_count": document.hit_count,
        "doc_metadata_details": _format_document_metadata(document),
        "process_rule_dict": (
            {
                "id": process_rule.id,
                "dataset_id": process_rule.dataset_id,
                "mode": process_rule.mode,
                "rules": process_rule.rules,
            }
            if process_rule is not None
            else None
        ),
    }


def format_document_detail(value: DocumentDetailProjection | DocumentMetadataDetail) -> dict[str, Any]:
    if isinstance(value, DocumentMetadataDetail):
        return {"id": value.id, "doc_type": value.doc_type, "doc_metadata": _format_document_metadata(value)}
    document = value.document
    data = format_document_read_projection(document)
    result = {
        "id": document.id,
        "doc_type": value.doc_type,
        "doc_metadata": data.pop("doc_metadata_details"),
    }
    for key in ("completed_segments", "total_segments", "word_count"):
        data.pop(key)
    for key in ("created_at", "updated_at", "completed_at", "disabled_at"):
        data[key] = int(data[key].timestamp()) if data[key] else None
    data.update(
        data_source_info=data.pop("data_source_info_dict"),
        document_process_rule=data.pop("process_rule_dict"),
        dataset_process_rule=value.dataset_process_rule,
        indexing_latency=value.indexing_latency,
        segment_count=value.segment_count,
        average_segment_length=(document.word_count or 0) // value.segment_count if value.segment_count else 0,
        need_summary=bool(document.need_summary),
    )
    return {**data, **result}


def format_document_page(page: DocumentPageProjection) -> dict[str, Any]:
    return {
        "data": [format_document_read_projection(document) for document in page.documents],
        "has_more": page.has_more,
        "limit": page.limit,
        "total": page.total,
        "page": page.page,
    }


def format_document_creation(result: DocumentCreationProjection) -> dict[str, Any]:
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
