from collections.abc import Mapping, Sequence

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from models.dataset import Dataset, Document, DocumentSegment, SegmentAttachmentBinding
from models.model import UploadFile


def get_authorized_retrieval_attachment_file_keys(
    *,
    tenant_id: str,
    attachment_ids: Sequence[str],
    dataset_document_filters: Mapping[str, Sequence[str] | None],
    session: Session,
) -> dict[str, str]:
    """Resolve candidate attachment keys through the current complete owner chain.

    The dataset/document scope is supplied by the trusted retrieval caller. Candidate
    vector metadata contributes only physical attachment IDs and cannot widen that scope.
    A dataset mapped to None includes all eligible documents. An empty sequence includes none.
    """
    physical_attachment_ids = tuple(dict.fromkeys(str(attachment_id) for attachment_id in attachment_ids))
    if not physical_attachment_ids or not dataset_document_filters:
        return {}

    dataset_scope = []
    for dataset_id, document_ids in dataset_document_filters.items():
        dataset_condition = SegmentAttachmentBinding.dataset_id == str(dataset_id)
        if document_ids is None:
            dataset_scope.append(dataset_condition)
        elif document_ids:
            dataset_scope.append(and_(dataset_condition, SegmentAttachmentBinding.document_id.in_(document_ids)))
    if not dataset_scope:
        return {}

    rows = session.execute(
        select(SegmentAttachmentBinding.attachment_id, UploadFile.key)
        .select_from(SegmentAttachmentBinding)
        .join(
            Dataset,
            (Dataset.id == SegmentAttachmentBinding.dataset_id)
            & (Dataset.tenant_id == SegmentAttachmentBinding.tenant_id),
        )
        .join(
            Document,
            (Document.id == SegmentAttachmentBinding.document_id)
            & (Document.tenant_id == SegmentAttachmentBinding.tenant_id)
            & (Document.dataset_id == SegmentAttachmentBinding.dataset_id),
        )
        .join(
            DocumentSegment,
            (DocumentSegment.id == SegmentAttachmentBinding.segment_id)
            & (DocumentSegment.tenant_id == SegmentAttachmentBinding.tenant_id)
            & (DocumentSegment.dataset_id == SegmentAttachmentBinding.dataset_id)
            & (DocumentSegment.document_id == SegmentAttachmentBinding.document_id),
        )
        .join(
            UploadFile,
            (UploadFile.id == SegmentAttachmentBinding.attachment_id)
            & (UploadFile.tenant_id == SegmentAttachmentBinding.tenant_id),
        )
        .where(
            SegmentAttachmentBinding.tenant_id == tenant_id,
            SegmentAttachmentBinding.attachment_id.in_(physical_attachment_ids),
            or_(*dataset_scope),
            Document.indexing_status == "completed",
            Document.enabled.is_(True),
            Document.archived.is_(False),
            DocumentSegment.status == "completed",
            DocumentSegment.enabled.is_(True),
        )
        .order_by(SegmentAttachmentBinding.attachment_id)
    ).tuples()
    return {str(attachment_id): key for attachment_id, key in rows}
