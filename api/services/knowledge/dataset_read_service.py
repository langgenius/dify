"""Load knowledge details and materialize data before response serialization."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast

from sqlalchemy.orm import Session

from constants import IMAGE_EXTENSIONS
from core.rag.index_processor.constant.built_in_field import BuiltInField, MetadataDataSource
from core.rag.index_processor.constant.query_type import QueryType
from core.tools.signature import sign_upload_file_preview_url
from models.dataset import Dataset, DatasetQuery, DocMetadataDetailItem, Document
from repositories.knowledge.dataset_read_repository import (
    DatasetDetailPrefetch,
    DatasetIconPrefetch,
    build_dataset_detail_prefetch,
    get_query_upload_files,
)
from repositories.knowledge.document_query_repository import (
    get_document_dataset,
    get_document_metadata_rows,
    get_document_upload_file,
    get_document_uploader,
)
from services.knowledge.documents.contracts import (
    DocumentCreationProjection,
    DocumentMetadataProjection,
    DocumentPageProjection,
    DocumentReadProjection,
    DocumentSourceFileProjection,
)
from services.knowledge.entities.datasets import (
    DatasetDetailRecord,
    LegacyDatasetIcon,
    MaterializedDatasetIcon,
    dataset_icon_payload,
    stored_dataset_icon_info,
)


def load_dataset_detail(
    dataset: Dataset, *, session: Session, prefetch: DatasetDetailPrefetch | None = None
) -> DatasetDetailRecord:
    values = prefetch if prefetch is not None else build_dataset_detail_prefetch([dataset], session=session)
    return _dataset_detail_values(dataset, values)


def load_dataset_details(datasets: Sequence[Dataset], *, session: Session) -> list[DatasetDetailRecord]:
    """Read a page in one batch and return values with no ORM or session references."""
    prefetch = build_dataset_detail_prefetch(datasets, session=session)
    return [_dataset_detail_values(dataset, prefetch) for dataset in datasets]


def _materialize_dataset_icon_info(
    dataset: Dataset, icons: Mapping[tuple[str, str], DatasetIconPrefetch]
) -> MaterializedDatasetIcon | None:
    """Return typed icon metadata with a short URL only for a previewable tenant-owned upload.

    Precondition: ``icons`` carries parsed icon metadata and its batch-loaded upload.
    Postcondition: previewable file-backed images carry a fresh preview URL; all other
    payloads, including unresolved legacy data URLs, are returned unchanged. This
    function performs no database or storage I/O.
    """
    prefetched = icons.get((dataset.id, dataset.tenant_id))
    if prefetched is None:
        stored = stored_dataset_icon_info(dataset.icon_info)
        return LegacyDatasetIcon(stored) if stored is not None else None
    icon = prefetched.icon
    if icon is None:
        return LegacyDatasetIcon(prefetched.fallback) if prefetched.fallback is not None else None
    upload = prefetched.upload
    if upload is None or upload.extension.lower() not in IMAGE_EXTENSIONS:
        return icon
    return icon.with_icon_url(sign_upload_file_preview_url(upload.id, upload.extension))


def _dataset_detail_values(dataset: Dataset, prefetch: DatasetDetailPrefetch) -> DatasetDetailRecord:
    owner = (dataset.id, dataset.tenant_id)
    retrieval_model = dataset.retrieval_model_dict
    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description,
        "provider": dataset.provider,
        "permission": dataset.permission,
        "data_source_type": dataset.data_source_type,
        "indexing_technique": dataset.indexing_technique,
        "keyword_number": dataset.keyword_number,
        "app_count": prefetch.app_counts.get(dataset.id, 0),
        "document_count": prefetch.document_counts.get(dataset.id, 0),
        "word_count": prefetch.word_counts.get(dataset.id, 0),
        "created_by": dataset.created_by,
        "author_name": prefetch.author_names.get(dataset.created_by),
        "created_at": dataset.created_at,
        "updated_by": dataset.updated_by,
        "updated_at": dataset.updated_at,
        "embedding_model": dataset.embedding_model,
        "embedding_model_provider": dataset.embedding_model_provider,
        "embedding_available": vars(dataset).get("embedding_available"),
        "retrieval_model_dict": retrieval_model,
        "summary_index_setting": dataset.summary_index_setting,
        "tags": [{"id": tag.id, "name": tag.name, "type": tag.type} for tag in prefetch.tags.get(owner, [])],
        "doc_form": dataset.chunk_structure or prefetch.doc_forms.get(owner),
        "external_knowledge_info": prefetch.external_knowledge_infos.get(owner)
        if dataset.provider == "external"
        else None,
        "external_retrieval_model": {"top_k": retrieval_model["top_k"], **dataset.external_retrieval_model},
        "doc_metadata": dataset.build_doc_metadata(prefetch.doc_metadata.get(dataset.id, [])),
        "built_in_field_enabled": dataset.built_in_field_enabled,
        "pipeline_id": dataset.pipeline_id,
        "runtime_mode": dataset.runtime_mode,
        "chunk_structure": dataset.chunk_structure,
        "icon_info": dataset_icon_payload(_materialize_dataset_icon_info(dataset, prefetch.icons)),
        "is_published": prefetch.pipeline_published.get(dataset.pipeline_id, False) if dataset.pipeline_id else False,
        "total_documents": prefetch.document_counts.get(dataset.id, 0),
        "total_available_documents": prefetch.available_document_counts.get(dataset.id, 0),
        "enable_api": dataset.enable_api,
        "is_multimodal": dataset.is_multimodal,
        "permission_keys": vars(dataset).get("permission_keys", []),
        "maintainer": dataset.maintainer,
    }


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


def _format_document_metadata(
    *,
    name: str,
    data_source_type: str,
    created_at: datetime,
    updated_at: datetime,
    doc_metadata: dict[str, object],
    metadata: Sequence[DocumentMetadataProjection],
    built_in_enabled: bool,
    uploader_name: str | None,
) -> list[DocMetadataDetailItem] | None:
    details: list[DocMetadataDetailItem] = [
        {"id": field.id, "name": field.name, "type": field.type, "value": doc_metadata.get(field.name)}
        for field in metadata
    ]
    if built_in_enabled:
        details.extend(
            [
                {"id": "built-in", "name": BuiltInField.document_name, "type": "string", "value": name},
                {"id": "built-in", "name": BuiltInField.uploader, "type": "string", "value": uploader_name},
                {
                    "id": "built-in",
                    "name": BuiltInField.upload_date,
                    "type": "time",
                    "value": str(created_at.timestamp()),
                },
                {
                    "id": "built-in",
                    "name": BuiltInField.last_update_date,
                    "type": "time",
                    "value": str(updated_at.timestamp()),
                },
                {
                    "id": "built-in",
                    "name": BuiltInField.source,
                    "type": "string",
                    "value": MetadataDataSource[data_source_type],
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
        "doc_metadata_details": _format_document_metadata(
            name=document.name,
            data_source_type=document.data_source_type,
            created_at=document.created_at,
            updated_at=document.updated_at,
            doc_metadata=dict(document.doc_metadata),
            metadata=document.metadata,
            built_in_enabled=document.built_in_enabled,
            uploader_name=document.uploader_name,
        ),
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


def get_document_source_detail(document: Document, *, session: Session) -> dict[str, Any]:
    file = get_document_upload_file(document, session=session) if document.data_source_type == "upload_file" else None
    projection = (
        DocumentSourceFileProjection(
            id=file.id,
            name=file.name,
            size=file.size,
            extension=file.extension,
            mime_type=file.mime_type,
            created_by=file.created_by,
            created_at=file.created_at,
        )
        if file is not None
        else None
    )
    return _format_document_source_detail(
        data_source_type=document.data_source_type,
        data_source_info=dict(document.data_source_info_dict),
        file=projection,
    )


def get_document_metadata_details(document: Document, *, session: Session) -> list[DocMetadataDetailItem] | None:
    dataset = get_document_dataset(document, session=session)
    built_in_enabled = bool(dataset is not None and dataset.built_in_field_enabled)
    return _format_document_metadata(
        name=document.name,
        data_source_type=document.data_source_type,
        created_at=document.created_at,
        updated_at=document.updated_at,
        doc_metadata=dict(document.doc_metadata or {}),
        metadata=tuple(
            DocumentMetadataProjection(id=field.id, name=field.name, type=field.type)
            for field in get_document_metadata_rows(document, session=session)
        )
        if document.doc_metadata
        else (),
        built_in_enabled=built_in_enabled,
        uploader_name=get_document_uploader(document, session=session) if built_in_enabled else None,
    )


def get_dataset_queries(query: DatasetQuery, *, session: Session) -> list[dict[str, Any]]:
    """Read structured audit content, preserving legacy plain-text queries."""
    try:
        decoded = json.loads(query.content)
    except (ValueError, TypeError):
        decoded = None
    raw_records = decoded if isinstance(decoded, list) else [decoded]
    if not raw_records or not all(
        isinstance(item, dict)
        and item.get("content_type") in {QueryType.TEXT_QUERY, QueryType.IMAGE_QUERY}
        and isinstance(item.get("content"), str)
        for item in raw_records
    ):
        return [{"content_type": QueryType.TEXT_QUERY, "content": query.content, "file_info": None}]
    records = cast(list[dict[str, Any]], raw_records)
    files = get_query_upload_files(
        query, {item["content"] for item in records if item["content_type"] == QueryType.IMAGE_QUERY}, session=session
    )
    result: list[dict[str, Any]] = []
    for item in records:
        record: dict[str, Any] = {"content_type": item["content_type"], "content": item["content"], "file_info": None}
        file = files.get(item["content"]) if item["content_type"] == QueryType.IMAGE_QUERY else None
        if file is not None:
            record["file_info"] = {
                "id": file.id,
                "name": file.name,
                "size": file.size,
                "extension": file.extension,
                "mime_type": file.mime_type,
                "source_url": sign_upload_file_preview_url(file.id, file.extension),
            }
        result.append(record)
    return result
