"""Resolve raw retrieval hits inside the caller's authorization transaction."""

from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, TypedDict

from sqlalchemy import or_, select, tuple_
from sqlalchemy.orm import Session, load_only

from enums.knowledge import DocType, IndexStructureType
from models.dataset import ChildChunk, DocumentSegment, SegmentAttachmentBinding
from models.dataset import Document as DatasetDocument
from models.model import UploadFile
from repositories.knowledge.summary_repository import published_summary_hits
from services.knowledge.entities.document import Document
from services.knowledge.entities.retrieval import AttachmentInfoDict
from services.knowledge.retrieval.records import RetrievalChildChunk
from services.knowledge.summaries.contracts import PublishedSummary


class SegmentAttachmentInfoResult(TypedDict):
    tenant_id: str
    dataset_id: str
    document_id: str
    attachment_id: str
    attachment_info: AttachmentInfoDict
    segment_id: str


@dataclass(slots=True)
class SegmentHit:
    """Private to the repository. Keep the session identity for the final locked refresh."""

    segment: DocumentSegment
    child_chunks: list[RetrievalChildChunk]
    files: list[AttachmentInfoDict] | None
    summary_hit: PublishedSummary | None
    summary_score: float | None
    direct_score: float | None
    attachment_score: float | None


def format_retrieval_documents(session: Session, documents: list[Document]) -> list[SegmentHit]:
    """Resolve candidate identities in batches. The owning repository manages rollback."""
    # Collect document IDs
    document_ids = {doc.metadata.get("document_id") for doc in documents if "document_id" in doc.metadata}
    if not document_ids:
        return []

    # Batch query dataset documents
    dataset_documents = {
        doc.id: doc
        for doc in session.scalars(
            select(DatasetDocument)
            .where(DatasetDocument.id.in_(document_ids))
            .options(
                load_only(
                    DatasetDocument.id,
                    DatasetDocument.tenant_id,
                    DatasetDocument.doc_form,
                    DatasetDocument.dataset_id,
                )
            )
        ).all()
    }

    valid_dataset_documents = {}
    image_doc_ids: list[Any] = []
    child_index_node_ids = []
    index_node_ids = []
    doc_to_document_map = {}
    attachment_candidate_map: dict[tuple[str, str, str, str], Document] = {}
    summary_score_map: dict[str, float] = {}  # Map original_chunk_id to summary score
    segment_summary_map: dict[str, PublishedSummary] = {}  # Map segment_id to summary content
    summary_candidates: list[tuple[str, str, str, str, str, Any]] = []

    # First pass: collect all document IDs and identify summary documents
    for document in documents:
        document_id = document.metadata.get("document_id")
        if document_id not in dataset_documents:
            continue

        dataset_document = dataset_documents[document_id]
        if not dataset_document:
            continue
        valid_dataset_documents[document_id] = dataset_document

        doc_id = document.metadata.get("doc_id") or ""
        doc_to_document_map[doc_id] = document

        if document.metadata.get("doc_type") == DocType.IMAGE:
            source_dataset_id = document.metadata.get("_retrieval_source_dataset_id")
            if source_dataset_id != dataset_document.dataset_id:
                continue
            attachment_candidate_map[
                (
                    dataset_document.tenant_id,
                    dataset_document.dataset_id,
                    dataset_document.id,
                    str(doc_id),
                )
            ] = document

        # Check if this is a summary document
        is_summary = document.metadata.get("is_summary", False)
        if is_summary:
            original_chunk_id = document.metadata.get("original_chunk_id")
            if original_chunk_id and doc_id:
                summary_candidates.append(
                    (
                        dataset_document.tenant_id,
                        dataset_document.dataset_id,
                        dataset_document.id,
                        original_chunk_id,
                        doc_id,
                        document.metadata.get("score"),
                    )
                )
            continue  # Skip adding to other lists for summary documents

        if document.metadata.get("doc_type") == DocType.IMAGE:
            image_doc_ids.append(doc_id)
        elif dataset_document.doc_form == IndexStructureType.PARENT_CHILD_INDEX:
            child_index_node_ids.append(doc_id)
        else:
            index_node_ids.append(doc_id)

    # A vector can remain queryable while deletion is being retried.
    # Accept summary hits only when their node is still the exact node
    # published by the current, owned summary generation.
    if summary_candidates:
        current_summary_by_node = published_summary_hits(
            session,
            {
                (tenant, dataset, document, chunk, node)
                for tenant, dataset, document, chunk, node, _ in summary_candidates
            },
        )
        for tenant_id, dataset_id, document_id, chunk_id, node_id, score in summary_candidates:
            summary = current_summary_by_node.get((tenant_id, dataset_id, document_id, chunk_id, node_id))
            if summary is None:
                continue
            segment_summary_map[chunk_id] = summary
            if score is not None:
                try:
                    summary_score = float(score)
                    summary_score_map[chunk_id] = max(summary_score_map.get(chunk_id, summary_score), summary_score)
                except (ValueError, TypeError):
                    pass

    image_doc_ids = [i for i in image_doc_ids if i]
    child_index_node_ids = [i for i in child_index_node_ids if i]
    segment_nodes = {i for i in index_node_ids if i}

    segment_ids: list[str] = []
    attachment_map: dict[str, list[AttachmentInfoDict]] = {}
    attachment_score_map: dict[str, float] = {}
    child_chunk_map: dict[str, list[ChildChunk]] = {}

    dataset_refs = tuple({(document.tenant_id, document.dataset_id) for document in valid_dataset_documents.values()})
    attachments = get_segment_attachment_infos(
        image_doc_ids,
        dataset_refs=dataset_refs,
        session=session,
    )

    for attachment in attachments:
        candidate_key = (
            attachment["tenant_id"],
            attachment["dataset_id"],
            attachment["document_id"],
            attachment["attachment_id"],
        )
        attachment_candidate = attachment_candidate_map.get(candidate_key)
        if attachment_candidate is None:
            continue
        attachment_score = attachment_candidate.metadata.get("score") or 0.0
        with suppress(TypeError, ValueError):
            attachment_score_map[attachment["segment_id"]] = max(
                attachment_score_map.get(attachment["segment_id"], 0.0),
                float(attachment_score),
            )
        segment_ids.append(attachment["segment_id"])
        attachment_map.setdefault(attachment["segment_id"], []).append(attachment["attachment_info"])

    if child_index_node_ids:
        children = session.scalars(select(ChildChunk).where(ChildChunk.index_node_id.in_(child_index_node_ids)))
        for child in children:
            child_chunk_map.setdefault(child.segment_id, []).append(child)
            segment_ids.append(child.segment_id)

    owner_ids = set(segment_ids) | segment_summary_map.keys()
    if not owner_ids and not segment_nodes:
        return []
    segments = session.scalars(
        select(DocumentSegment).where(
            DocumentSegment.enabled.is_(True),
            DocumentSegment.status == "completed",
            DocumentSegment.document_id.in_(valid_dataset_documents.keys()),
            or_(DocumentSegment.id.in_(owner_ids), DocumentSegment.index_node_id.in_(segment_nodes)),
        )
    )
    result = []
    for segment in segments:
        children_hits = []
        for child in child_chunk_map.get(segment.id, []):
            if not child.index_node_id or (child.tenant_id, child.dataset_id, child.document_id) != (
                segment.tenant_id,
                segment.dataset_id,
                segment.document_id,
            ):
                continue
            candidate = doc_to_document_map[child.index_node_id]
            children_hits.append(
                RetrievalChildChunk(
                    id=child.id,
                    index_node_id=child.index_node_id,
                    content=child.content,
                    position=child.position,
                    score=candidate.metadata.get("score") or 0.0,
                )
            )
        direct = None
        if segment.index_node_id and segment.index_node_id in segment_nodes:
            direct = float(doc_to_document_map[segment.index_node_id].metadata.get("score") or 0.0)
        summary = segment_summary_map.get(segment.id)
        result.append(
            SegmentHit(
                segment=segment,
                child_chunks=sorted(children_hits, key=lambda child: child.score, reverse=True),
                files=attachment_map.get(segment.id),
                summary_hit=summary,
                summary_score=summary_score_map.get(segment.id, direct or 0.0) if summary else None,
                direct_score=direct,
                attachment_score=attachment_score_map.get(segment.id),
            )
        )
    return result


def get_segment_attachment_infos(
    attachment_ids: list[str],
    *,
    dataset_refs: Sequence[tuple[str, str]],
    session: Session,
) -> list[SegmentAttachmentInfoResult]:
    if not attachment_ids or not dataset_refs:
        return []
    binding_files = session.execute(
        select(SegmentAttachmentBinding, UploadFile)
        .join(
            UploadFile,
            (UploadFile.id == SegmentAttachmentBinding.attachment_id)
            & (UploadFile.tenant_id == SegmentAttachmentBinding.tenant_id),
        )
        .where(
            SegmentAttachmentBinding.attachment_id.in_(attachment_ids),
            tuple_(SegmentAttachmentBinding.tenant_id, SegmentAttachmentBinding.dataset_id).in_(dataset_refs),
        )
        .order_by(
            SegmentAttachmentBinding.tenant_id,
            SegmentAttachmentBinding.dataset_id,
            SegmentAttachmentBinding.document_id,
            SegmentAttachmentBinding.segment_id,
            SegmentAttachmentBinding.attachment_id,
        )
    ).all()
    attachment_infos: list[SegmentAttachmentInfoResult] = []
    for attachment_binding, upload_file in binding_files:
        info: AttachmentInfoDict = {
            "id": upload_file.id,
            "name": upload_file.name,
            "extension": "." + upload_file.extension,
            "mime_type": upload_file.mime_type,
            "source_url": "",
            "size": upload_file.size,
        }
        attachment_infos.append(
            {
                "tenant_id": attachment_binding.tenant_id,
                "dataset_id": attachment_binding.dataset_id,
                "document_id": attachment_binding.document_id,
                "attachment_id": attachment_binding.attachment_id,
                "attachment_info": info,
                "segment_id": attachment_binding.segment_id,
            }
        )
    return attachment_infos
