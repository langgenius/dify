"""Canonical final-result selection for every knowledge retrieval entrypoint."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import replace
from typing import Protocol

from core.app.file_access import (
    bind_file_access_scope,
    get_current_file_access_scope,
    grant_retriever_segment_access,
    grant_upload_file_access,
)
from core.tools.signature import sign_upload_file_preview_url
from services.entities.file_access import FileAccessScopeView
from services.knowledge.entities.document import Document
from services.knowledge.entities.resource_scope import DatasetRef, SegmentRef
from services.knowledge.entities.retrieval import (
    AttachmentInfoDict,
    RetrievedAttachment,
    RetrievedTraceDocument,
    Source,
    SourceChildChunk,
    SourceMetadata,
)
from services.knowledge.retrieval.contracts import FinalizedKnowledgeResponse
from services.knowledge.retrieval.records import (
    AuthorizedAttachment,
    AuthorizedRetrieval,
    FinalizedInternalRetrieval,
    FinalizedRetrievalItem,
    FinalizedRetrievalResult,
)
from services.knowledge.segments.adapters import sign_segment_text


def _signed_attachment_info(attachment: AuthorizedAttachment) -> AttachmentInfoDict:
    """Map one revalidated attachment without consulting formatter-era metadata."""
    extension = "." + attachment.extension.lstrip(".")
    return {
        "id": attachment.id,
        "name": attachment.name,
        "extension": extension,
        "mime_type": attachment.mime_type,
        "source_url": sign_upload_file_preview_url(attachment.id, extension.lstrip(".")),
        "size": attachment.size,
    }


class RetrievalResultReader(Protocol):
    def read_internal_candidates(
        self,
        *,
        candidates: Sequence[Document],
        tenant_id: str,
        dataset_ids: Sequence[str],
        scope: FileAccessScopeView | None,
    ) -> list[AuthorizedRetrieval]: ...


def _candidate_score(item: Document | AuthorizedRetrieval) -> float:
    value = item.metadata.get("score") if isinstance(item, Document) else item.score
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _finalize_retrieval_candidates(selected: Sequence[Document | AuthorizedRetrieval]) -> FinalizedRetrievalResult:
    """Sign detached results before publishing any new access grants."""
    selected_internal = [item for item in selected if isinstance(item, AuthorizedRetrieval)]
    selected_segment_ids = [item.segment.id for item in selected_internal]
    selected_file_ids = [file.id for item in selected_internal for file in item.attachments]
    scope = get_current_file_access_scope()
    staged_scope = (
        replace(
            scope,
            granted_retriever_segment_ids=scope.granted_retriever_segment_ids | frozenset(selected_segment_ids),
            granted_upload_file_ids=scope.granted_upload_file_ids | frozenset(selected_file_ids),
        )
        if scope is not None
        else None
    )
    staging_context = bind_file_access_scope(staged_scope) if staged_scope is not None else nullcontext()

    finalized: list[FinalizedRetrievalItem] = []
    with staging_context:
        for item in selected:
            if isinstance(item, Document):
                finalized.append(item)
                continue

            signed_files = tuple(_signed_attachment_info(attachment) for attachment in item.attachments)
            finalized.append(
                FinalizedInternalRetrieval(
                    record=item,
                    content=sign_segment_text(
                        item.segment.content,
                        allowed_uploads=item.file_access.uploads,
                        allowed_tools=item.file_access.tools,
                    ),
                    files=signed_files,
                )
            )

    grant_retriever_segment_access(selected_segment_ids)
    grant_upload_file_access(selected_file_ids)

    return FinalizedRetrievalResult(items=tuple(finalized))


def _materialize_knowledge_response(
    *,
    finalized: FinalizedRetrievalResult,
    tenant_id: str,
    retriever_from: str,
) -> FinalizedKnowledgeResponse:
    sources: list[Source] = []
    context_parts: list[str] = []
    attachments: list[RetrievedAttachment] = []
    trace_documents: list[RetrievedTraceDocument] = []
    selected_segments: list[SegmentRef] = []
    for item in finalized.items:
        if isinstance(item, Document):
            external_metadata = item.metadata or {}
            title = external_metadata.get("title") or ""
            document_id = external_metadata.get("document_id") or title
            sources.append(
                Source(
                    metadata=SourceMetadata(
                        source="knowledge",
                        dataset_id=external_metadata.get("dataset_id") or "",
                        dataset_name=external_metadata.get("dataset_name") or "",
                        document_id=str(document_id),
                        document_name=external_metadata.get("title") or "",
                        data_source_type="external",
                        retriever_from=retriever_from,
                        score=float(external_metadata.get("score") or 0.0),
                        doc_metadata=external_metadata,
                    ),
                    title=title,
                    content=item.page_content,
                )
            )
            context_parts.append(item.page_content)
            trace_documents.append(
                RetrievedTraceDocument(
                    page_content=item.page_content,
                    provider=item.provider,
                    metadata=dict(item.metadata or {}),
                )
            )
            continue

        record = item.record
        segment = record.segment
        source = Source(
            metadata=SourceMetadata(
                source="knowledge",
                dataset_id=segment.dataset_id,
                dataset_name=record.dataset_name,
                document_id=segment.document_id,
                document_name=record.document_name,
                data_source_type=record.data_source_type,
                segment_id=segment.id,
                retriever_from=retriever_from,
                score=record.score or 0.0,
                segment_hit_count=segment.hit_count,
                segment_word_count=segment.word_count,
                segment_position=segment.position,
                segment_index_node_hash=segment.index_node_hash,
                doc_metadata=record.doc_metadata,
                child_chunks=[
                    SourceChildChunk(
                        id=chunk.id,
                        content=chunk.content,
                        position=chunk.position,
                        score=chunk.score,
                    )
                    for chunk in (record.child_chunks or [])
                ],
                position=None,
            ),
            title=record.document_name,
            files=list(item.files) if item.files else None,
            content=item.content,
        )
        context_content = item.content
        if segment.answer:
            source.content = f"question:{item.content} \nanswer:{segment.answer}"
            context_content = f"question:{item.content} answer:{segment.answer}"
        if record.summary:
            source.summary = record.summary
            context_content = f"{record.summary}\n{context_content}"

        sources.append(source)
        context_parts.append(context_content)
        trace_document = item.trace_document()
        trace_documents.append(
            RetrievedTraceDocument(
                page_content=trace_document.page_content,
                provider=trace_document.provider,
                metadata=dict(trace_document.metadata or {}),
            )
        )
        selected_segments.append(
            DatasetRef(tenant_id, segment.dataset_id).document(segment.document_id).segment(segment.id)
        )

        preview_url_by_id = {str(file["id"]): file["source_url"] for file in item.files}
        attachments.extend(
            RetrievedAttachment(
                id=str(attachment.id),
                name=attachment.name,
                extension=attachment.extension.lstrip("."),
                mime_type=attachment.mime_type,
                source_url=attachment.source_url or "",
                preview_url=preview_url_by_id[str(attachment.id)],
                size=attachment.size,
                storage_key=attachment.key,
            )
            for attachment in item.record.attachments
        )

    for position, source in enumerate(sources, start=1):
        source.metadata.position = position
    return FinalizedKnowledgeResponse(
        sources=tuple(sources),
        context="\n".join(context_parts),
        attachments=tuple(attachments),
        trace_documents=tuple(trace_documents),
        selected_segments=tuple(selected_segments),
    )


class KnowledgeRetrievalFinalizer:
    """Validate current ownership and publish the final knowledge result set."""

    def __init__(self, *, repository: RetrievalResultReader) -> None:
        self._repository = repository

    def finalize_response(
        self,
        *,
        candidates: Sequence[Document],
        tenant_id: str,
        dataset_ids: Sequence[str],
        top_k: int,
        retriever_from: str,
    ) -> FinalizedKnowledgeResponse:
        external = [candidate for candidate in candidates if candidate.provider == "external"]
        internal = self._repository.read_internal_candidates(
            candidates=[candidate for candidate in candidates if candidate.provider == "dify"],
            tenant_id=tenant_id,
            dataset_ids=dataset_ids,
            scope=get_current_file_access_scope(),
        )
        eligible: list[Document | AuthorizedRetrieval] = [*external, *internal]
        eligible.sort(key=_candidate_score, reverse=True)
        finalized = _finalize_retrieval_candidates(eligible[:top_k] if top_k else eligible)
        return _materialize_knowledge_response(finalized=finalized, tenant_id=tenant_id, retriever_from=retriever_from)
