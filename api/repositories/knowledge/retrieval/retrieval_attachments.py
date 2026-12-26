"""Pure owner-chain reads used by canonical retrieval finalization."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import Select, select, tuple_
from sqlalchemy.orm import Session

from enums.knowledge import DocType
from models.dataset import Dataset, Document, DocumentSegment, SegmentAttachmentBinding
from models.model import UploadFile
from repositories.knowledge.retrieval.retrieval_hits import SegmentHit
from services.knowledge.entities.document import Document as RetrievalDocument
from services.knowledge.retrieval.records import AuthorizedAttachment

_SOURCE_DATASET_METADATA_KEY = "_retrieval_source_dataset_id"
_ALLOWED_DOCUMENTS_METADATA_KEY = "_retrieval_allowed_document_ids"


@dataclass(frozen=True, slots=True)
class ExpandedAttachmentCandidates:
    candidates: tuple[RetrievalDocument, ...]
    matched_attachment_ids: dict[str, frozenset[str]]


def expand_retrieval_attachment_candidates(
    candidates: Sequence[RetrievalDocument],
    *,
    tenant_id: str,
    dataset_ids: Sequence[str],
    session: Session,
) -> ExpandedAttachmentCandidates:
    """Replace untrusted vector owners with each current eligible binding owner."""
    requested_dataset_ids = frozenset(dataset_ids)
    attachment_candidates: list[tuple[RetrievalDocument, str, str]] = []
    expanded: list[RetrievalDocument] = []
    for candidate in candidates:
        source_dataset_id = candidate.metadata.get(_SOURCE_DATASET_METADATA_KEY)
        attachment_id = candidate.metadata.get("doc_id")
        raw_allowed_ids = candidate.metadata.get(_ALLOWED_DOCUMENTS_METADATA_KEY)
        allowed_document_ids = (
            frozenset(str(document_id) for document_id in raw_allowed_ids)
            if isinstance(raw_allowed_ids, list | tuple)
            else None
        )
        if (
            candidate.provider == "dify"
            and candidate.metadata.get("doc_type") == DocType.IMAGE
            and source_dataset_id in requested_dataset_ids
            and attachment_id
        ):
            attachment_candidates.append((candidate, str(source_dataset_id), str(attachment_id)))
        elif candidate.provider != "dify" or candidate.metadata.get("doc_type") != DocType.IMAGE:
            if (
                candidate.provider == "dify"
                and allowed_document_ids is not None
                and str(candidate.metadata.get("document_id") or "") not in allowed_document_ids
            ):
                continue
            expanded.append(candidate)

    if not attachment_candidates:
        return ExpandedAttachmentCandidates(tuple(expanded), {})

    candidate_pairs = {(dataset_id, attachment_id) for _, dataset_id, attachment_id in attachment_candidates}
    owners_by_candidate = attachment_owners(session, tenant_id=tenant_id, candidate_pairs=candidate_pairs)

    matched: dict[str, set[str]] = {}
    for candidate, dataset_id, attachment_id in attachment_candidates:
        raw_allowed_ids = candidate.metadata.get(_ALLOWED_DOCUMENTS_METADATA_KEY)
        allowed_document_ids = (
            frozenset(str(document_id) for document_id in raw_allowed_ids)
            if isinstance(raw_allowed_ids, list | tuple)
            else None
        )
        emitted_documents: set[str] = set()
        for document_id, segment_id in owners_by_candidate.get((dataset_id, attachment_id), ()):
            if allowed_document_ids is not None and document_id not in allowed_document_ids:
                continue
            matched.setdefault(segment_id, set()).add(attachment_id)
            if document_id in emitted_documents:
                continue
            emitted_documents.add(document_id)
            expanded.append(
                candidate.model_copy(update={"metadata": {**candidate.metadata, "document_id": document_id}})
            )

    return ExpandedAttachmentCandidates(
        candidates=tuple(expanded),
        matched_attachment_ids={segment_id: frozenset(ids) for segment_id, ids in matched.items()},
    )


def authorize_retrieval_records(
    records: Sequence[SegmentHit],
    *,
    matched_attachment_ids: dict[str, frozenset[str]],
    tenant_id: str,
    dataset_ids: Sequence[str],
    session: Session,
) -> list[tuple[SegmentHit, tuple[AuthorizedAttachment, ...]]]:
    """Lock complete owners in writer order and validate attachment-hit provenance.

    Preconditions: ``session`` is bound to a readable transaction and ``tenant_id`` identifies the
    owning workspace.

    Postconditions: acquires ``FOR SHARE`` locks across the owner chain (hinting
    ``FORCE INDEX (PRIMARY)`` on MySQL for ``UploadFile`` rows in ascending ``id`` order so InnoDB
    never traverses ``upload_file_owner_idx`` before the clustered index while keeping
    ``tenant_id`` filtering in SQL) and returns only records and attachments owned by
    ``tenant_id`` within ``dataset_ids``.
    """
    requested_dataset_ids = frozenset(dataset_ids)
    candidate_segments = {
        record.segment.id: record.segment
        for record in records
        if record.segment.tenant_id == tenant_id and record.segment.dataset_id in requested_dataset_ids
    }
    if not candidate_segments:
        return []

    attachments_by_segment = lock_retrieval_attachments(
        session,
        tenant_id=tenant_id,
        candidate_segments=candidate_segments,
        matched_attachment_ids=matched_attachment_ids,
    )
    authorized: list[tuple[SegmentHit, tuple[AuthorizedAttachment, ...]]] = []
    for record in records:
        if record.segment.id not in attachments_by_segment:
            continue
        attachments = attachments_by_segment[record.segment.id]
        matched_ids = matched_attachment_ids.get(record.segment.id)
        if matched_ids and not matched_ids.issubset(attachments):
            continue
        authorized.append((record, tuple(attachments.values())))
    return authorized


def _eligible_attachment_owners(tenant_id: str) -> Select[tuple[str, str, str, str]]:
    return (
        select(
            SegmentAttachmentBinding.dataset_id,
            SegmentAttachmentBinding.attachment_id,
            SegmentAttachmentBinding.document_id,
            SegmentAttachmentBinding.segment_id,
        )
        .join(
            DocumentSegment,
            (DocumentSegment.id == SegmentAttachmentBinding.segment_id)
            & (DocumentSegment.tenant_id == SegmentAttachmentBinding.tenant_id)
            & (DocumentSegment.dataset_id == SegmentAttachmentBinding.dataset_id)
            & (DocumentSegment.document_id == SegmentAttachmentBinding.document_id),
        )
        .join(
            Document,
            (Document.id == SegmentAttachmentBinding.document_id)
            & (Document.tenant_id == SegmentAttachmentBinding.tenant_id)
            & (Document.dataset_id == SegmentAttachmentBinding.dataset_id),
        )
        .join(
            Dataset,
            (Dataset.id == SegmentAttachmentBinding.dataset_id)
            & (Dataset.tenant_id == SegmentAttachmentBinding.tenant_id),
        )
        .join(
            UploadFile,
            (UploadFile.id == SegmentAttachmentBinding.attachment_id)
            & (UploadFile.tenant_id == SegmentAttachmentBinding.tenant_id),
        )
        .where(
            SegmentAttachmentBinding.tenant_id == tenant_id,
            Document.indexing_status == "completed",
            Document.enabled.is_(True),
            Document.archived.is_(False),
            DocumentSegment.status == "completed",
            DocumentSegment.enabled.is_(True),
        )
    )


def attachment_owners(
    session: Session, *, tenant_id: str, candidate_pairs: set[tuple[str, str]]
) -> dict[tuple[str, str], list[tuple[str, str]]]:
    statement = (
        _eligible_attachment_owners(tenant_id)
        .where(tuple_(SegmentAttachmentBinding.dataset_id, SegmentAttachmentBinding.attachment_id).in_(candidate_pairs))
        .order_by(
            SegmentAttachmentBinding.dataset_id,
            SegmentAttachmentBinding.document_id,
            SegmentAttachmentBinding.segment_id,
            SegmentAttachmentBinding.attachment_id,
        )
    )
    owners: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for dataset_id, attachment_id, document_id, segment_id in session.execute(statement):
        owners.setdefault((dataset_id, attachment_id), []).append((document_id, segment_id))
    return owners


def lock_retrieval_attachments(
    session: Session,
    *,
    tenant_id: str,
    candidate_segments: Mapping[str, DocumentSegment],
    matched_attachment_ids: Mapping[str, frozenset[str]],
) -> dict[str, dict[str, AuthorizedAttachment]]:
    """Lock owners in writer order. Valid segments with no attachments have an empty mapping."""
    segment_ids = tuple(sorted(candidate_segments))
    binding_snapshot = session.execute(
        select(SegmentAttachmentBinding.segment_id, SegmentAttachmentBinding.attachment_id).where(
            SegmentAttachmentBinding.tenant_id == tenant_id,
            SegmentAttachmentBinding.segment_id.in_(segment_ids),
        )
    ).tuples()
    upload_ids = {attachment_id for _, attachment_id in binding_snapshot}
    upload_ids.update(
        attachment_id
        for segment_id, attachment_ids in matched_attachment_ids.items()
        if segment_id in candidate_segments
        for attachment_id in attachment_ids
    )
    dataset_owner_ids = tuple(sorted({segment.dataset_id for segment in candidate_segments.values()}))
    valid_dataset_ids = set(
        session.scalars(
            select(Dataset.id)
            .where(Dataset.tenant_id == tenant_id, Dataset.id.in_(dataset_owner_ids))
            .order_by(Dataset.tenant_id, Dataset.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    )
    document_owners = tuple(
        sorted(
            {
                (segment.dataset_id, segment.document_id)
                for segment in candidate_segments.values()
                if segment.dataset_id in valid_dataset_ids
            }
        )
    )
    valid_documents = dict(
        session.execute(
            select(Document.id, Document.dataset_id)
            .where(
                Document.tenant_id == tenant_id,
                tuple_(Document.dataset_id, Document.id).in_(document_owners),
                Document.indexing_status == "completed",
                Document.enabled.is_(True),
                Document.archived.is_(False),
            )
            .order_by(Document.tenant_id, Document.dataset_id, Document.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        .tuples()
        .all()
        if document_owners
        else []
    )
    # Refresh the formatter's identity-map entries while holding the same locks as the grants.
    original = {
        key: (segment.dataset_id, segment.document_id, segment.index_node_id)
        for key, segment in candidate_segments.items()
    }
    valid_segments = {
        segment.id: (segment.dataset_id, segment.document_id)
        for segment in (
            session.scalars(
                select(DocumentSegment)
                .where(
                    DocumentSegment.id.in_(segment_ids),
                    DocumentSegment.tenant_id == tenant_id,
                    DocumentSegment.status == "completed",
                    DocumentSegment.enabled.is_(True),
                )
                .order_by(
                    DocumentSegment.tenant_id,
                    DocumentSegment.dataset_id,
                    DocumentSegment.document_id,
                    DocumentSegment.id,
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            if valid_documents
            else []
        )
        if valid_documents.get(segment.document_id) == segment.dataset_id
        and original[segment.id] == (segment.dataset_id, segment.document_id, segment.index_node_id)
    }
    # Force PRIMARY on MySQL so InnoDB cannot scan upload_file_owner_idx before
    # the clustered index and invert lock order against concurrent PK-first
    # DELETEs during reclamation, while preserving SQL tenant_id filtering.
    uploads = (
        session.scalars(
            select(UploadFile)
            .with_hint(UploadFile, "FORCE INDEX (PRIMARY)", dialect_name="mysql")
            .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(sorted(upload_ids)))
            .order_by(UploadFile.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        if upload_ids
        else []
    )
    upload_by_id = {upload.id: upload for upload in uploads}
    current_bindings = (
        session.scalars(
            select(SegmentAttachmentBinding)
            .where(
                SegmentAttachmentBinding.tenant_id == tenant_id,
                SegmentAttachmentBinding.segment_id.in_(valid_segments),
            )
            .order_by(
                SegmentAttachmentBinding.tenant_id,
                SegmentAttachmentBinding.dataset_id,
                SegmentAttachmentBinding.document_id,
                SegmentAttachmentBinding.segment_id,
                SegmentAttachmentBinding.attachment_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        if valid_segments
        else []
    )
    attachments_by_segment: dict[str, dict[str, AuthorizedAttachment]] = {
        segment_id: {} for segment_id in valid_segments
    }
    for binding in current_bindings:
        segment_owner = valid_segments.get(binding.segment_id)
        upload = upload_by_id.get(binding.attachment_id)
        if (
            segment_owner is None
            or upload is None
            or binding.dataset_id != segment_owner[0]
            or binding.document_id != segment_owner[1]
        ):
            continue
        attachments_by_segment[binding.segment_id][upload.id] = AuthorizedAttachment(
            id=upload.id,
            name=upload.name,
            extension=upload.extension,
            mime_type=upload.mime_type,
            source_url=upload.source_url,
            size=upload.size,
            key=upload.key,
        )

    return attachments_by_segment


def expand_attachment_document_filter(
    *, session: Session, tenant_id: str, dataset_id: str, document_ids: Sequence[str]
) -> tuple[str, ...]:
    """Resolve provider-facing attachment identities through the complete current owner chain."""
    logical_ids = tuple(dict.fromkeys(str(document_id) for document_id in document_ids))
    if not logical_ids:
        return ()
    attachment_ids = session.scalars(
        _eligible_attachment_owners(tenant_id)
        .with_only_columns(SegmentAttachmentBinding.attachment_id, maintain_column_froms=True)
        .where(SegmentAttachmentBinding.dataset_id == dataset_id, SegmentAttachmentBinding.document_id.in_(logical_ids))
        .order_by(SegmentAttachmentBinding.attachment_id)
    ).all()
    return tuple(dict.fromkeys((*logical_ids, *(str(attachment_id) for attachment_id in attachment_ids))))
