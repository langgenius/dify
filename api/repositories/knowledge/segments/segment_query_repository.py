"""SQLAlchemy query helpers for segment-owned read projections."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from enums.knowledge import DocType, IndexStructureType
from libs.helper import escape_like_pattern
from libs.pagination import PaginatedResult, paginate_query
from models.dataset import (
    ChildChunk,
    Dataset,
    Document,
    DocumentSegment,
    SegmentAttachmentBinding,
)
from models.enums import IndexingStatus
from models.model import UploadFile
from models.tools import ToolFile
from repositories.file.file_grant_repository import apply_tool_file_filters, apply_upload_file_filters
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_for_tenant
from repositories.knowledge.documents.document_query_repository import _get_document, get_document_process_rule
from services.entities.file_access import FileAccessScopeView
from services.file_reference_parser import segment_content_file_ids
from services.knowledge.entities.document import AttachmentDocument, ChildDocument
from services.knowledge.entities.document import Document as IndexDocument
from services.knowledge.entities.processing import ParentMode, Rule
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef, SegmentRef
from services.knowledge.entities.segments import (
    ChildChunkRecord,
    SegmentAttachmentFile,
    SegmentFileAccess,
    SegmentReadSnapshot,
)
from services.knowledge.segments.contracts import (
    ChildChunkState,
    SegmentDocumentMutationBusyError,
    SegmentStatusState,
)


def index_chunks(
    session: Session,
    ref: DocumentRef,
    owner: Document,
    rows: Sequence[DocumentSegment],
    *,
    attachments: bool,
    upload_keys: dict[str, str] | None = None,
    include_children: bool = True,
) -> list[IndexDocument]:
    """Load owner-scoped chunks and optionally collect their upload keys before releasing the read session."""
    if not rows:
        return []
    scope = {"document_id": ref.document_id, "dataset_id": ref.dataset.dataset_id}
    chunks = {
        row.id: IndexDocument(
            page_content=row.content,
            metadata={**scope, "doc_id": row.index_node_id, "doc_hash": row.index_node_hash},
        )
        for row in rows
    }
    ids = tuple(chunks)
    if include_children and owner.doc_form == IndexStructureType.PARENT_CHILD_INDEX:
        for chunk in chunks.values():
            chunk.children = []
        if has_index_children(session, owner):
            for child in session.scalars(_children_query(ref, ids).order_by(ChildChunk.position)):
                children = chunks[child.segment_id].children
                assert children is not None
                children.append(
                    ChildDocument(
                        page_content=child.content,
                        metadata={**scope, "doc_id": child.index_node_id, "doc_hash": child.index_node_hash},
                    )
                )
    if attachments:
        for chunk in chunks.values():
            chunk.attachments = []
        binding = SegmentAttachmentBinding
        files = session.execute(
            select(binding.segment_id, UploadFile.id, UploadFile.name, UploadFile.key)
            .join(UploadFile, binding.attachment_id == UploadFile.id)
            .where(
                binding.tenant_id == ref.dataset.tenant_id,
                binding.dataset_id == ref.dataset.dataset_id,
                binding.document_id == ref.document_id,
                binding.segment_id.in_(ids),
                UploadFile.tenant_id == ref.dataset.tenant_id,
            )
        )
        for segment_id, file_id, name, key in files:
            if upload_keys is not None:
                upload_keys[file_id] = key
            attached = chunks[segment_id].attachments
            assert attached is not None
            attached.append(
                AttachmentDocument(
                    page_content=name,
                    metadata={**scope, "doc_id": file_id, "doc_hash": "", "doc_type": DocType.IMAGE},
                )
            )
    return list(chunks.values())


def get_segments_for_document(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    document_id: str,
    status: str | None = None,
    enabled: bool | None = None,
) -> Sequence[DocumentSegment]:
    statement = select(DocumentSegment).where(
        DocumentSegment.tenant_id == tenant_id,
        DocumentSegment.dataset_id == dataset_id,
        DocumentSegment.document_id == document_id,
    )
    if status is not None:
        statement = statement.where(DocumentSegment.status == status)
    if enabled is not None:
        statement = statement.where(DocumentSegment.enabled == enabled)
    return session.scalars(statement).all()


def get_content_file_ids(
    tenant_id: str,
    *,
    upload_ids: set[str],
    tool_ids: set[str],
    scope: FileAccessScopeView | None,
    session: Session,
) -> tuple[set[str], set[str]]:
    """Resolve persisted file references under an explicitly supplied access scope.

    Preconditions: the session is open and scope facts come from trusted caller context.
    Postconditions: return only existing files allowed by both the tenant and scope, without changing grants.
    """

    uploads = (
        session.scalars(
            apply_upload_file_filters(
                select(UploadFile).where(UploadFile.id.in_(upload_ids), UploadFile.tenant_id == tenant_id),
                scope=scope,
            )
        ).all()
        if upload_ids
        else []
    )
    tools = (
        session.scalars(
            apply_tool_file_filters(
                select(ToolFile).where(ToolFile.id.in_(tool_ids), ToolFile.tenant_id == tenant_id),
                scope=scope,
            )
        ).all()
        if tool_ids
        else []
    )
    return {file.id for file in uploads}, {file.id for file in tools}


def get_segment_file_access(
    segments: Sequence[DocumentSegment],
    session: Session,
    *,
    scope: FileAccessScopeView | None,
    authorized_bindings: Mapping[str, frozenset[str]] | None = None,
) -> dict[str, SegmentFileAccess]:
    """Materialize file access for already scoped rows within their original read transaction.

    Preconditions: rows share one tenant and passed their owner-chain checks; ``scope`` is explicit.
    Postconditions: return only persisted content references allowed by that tenant and access scope.
    """
    if not segments:
        return {}
    references = {segment.id: segment_content_file_ids(segment.content) for segment in segments}
    # Retrieval already locked and validated uploads and bindings. Never let a
    # file authorized for one result leak into another result's inline links.
    upload_ids = (
        {file_id for uploads, _ in references.values() for file_id in uploads} if authorized_bindings is None else set()
    )
    tool_ids = {file_id for _, tools in references.values() for file_id in tools}
    uploads, tools = get_content_file_ids(
        segments[0].tenant_id,
        upload_ids=upload_ids,
        tool_ids=tool_ids,
        scope=scope,
        session=session,
    )
    return {
        segment_id: SegmentFileAccess(
            frozenset(upload_ids & (uploads if authorized_bindings is None else authorized_bindings[segment_id])),
            frozenset(tool_ids & tools),
        )
        for segment_id, (upload_ids, tool_ids) in references.items()
    }


def _segment_attachment_statement(tenant_id: str, segment_id: str) -> Select[tuple[UploadFile]]:
    return (
        select(UploadFile)
        .join(SegmentAttachmentBinding, UploadFile.id == SegmentAttachmentBinding.attachment_id)
        .where(
            SegmentAttachmentBinding.tenant_id == tenant_id,
            SegmentAttachmentBinding.segment_id == segment_id,
            UploadFile.tenant_id == tenant_id,
        )
    )


def get_segment_attachment_files(
    segment: DocumentSegment,
    *,
    session: Session,
    lock: bool = False,
) -> Sequence[UploadFile]:
    statement = _segment_attachment_statement(segment.tenant_id, segment.id).where(
        SegmentAttachmentBinding.dataset_id == segment.dataset_id,
        SegmentAttachmentBinding.document_id == segment.document_id,
    )
    if lock:
        statement = statement.with_for_update(read=True).execution_options(populate_existing=True)
    return session.scalars(statement).all()


def retrieved_segment_statement(*, tenant_id: str, dataset_ids: Sequence[str]) -> Select[tuple[DocumentSegment]]:
    """Build the complete persisted owner-chain query for retrieval readers."""

    return (
        select(DocumentSegment)
        .join(Document, Document.id == DocumentSegment.document_id)
        .join(Dataset, Dataset.id == Document.dataset_id)
        .where(
            Dataset.tenant_id == tenant_id,
            Dataset.id.in_(dataset_ids),
            Document.tenant_id == tenant_id,
            Document.dataset_id == DocumentSegment.dataset_id,
            Document.indexing_status == "completed",
            Document.enabled.is_(True),
            Document.archived.is_(False),
            DocumentSegment.tenant_id == tenant_id,
            DocumentSegment.status == "completed",
            DocumentSegment.enabled.is_(True),
        )
    )


def get_segment_dataset(segment: DocumentSegment, *, session: Session) -> Dataset | None:
    """Load the owning dataset with the caller-owned database session."""
    return get_dataset_for_tenant(session, tenant_id=segment.tenant_id, dataset_id=segment.dataset_id)


def get_segment_document(segment: DocumentSegment, *, session: Session) -> Document | None:
    """Load the owning document with the caller-owned database session."""
    return _get_document(session, DatasetRef(segment.tenant_id, segment.dataset_id).document(segment.document_id))


def get_segment_child_chunks(
    segment: DocumentSegment, *, session: Session, include_full_doc: bool = True
) -> Sequence[ChildChunk]:
    """Load hierarchical child chunks with the caller-owned database session."""
    document = get_segment_document(segment, session=session)
    if not document:
        return []
    if not has_index_children(session, document, include_full_doc=include_full_doc):
        return []
    ref = DatasetRef(segment.tenant_id, segment.dataset_id).document(document.id)
    return session.scalars(_children_query(ref, (segment.id,)).order_by(ChildChunk.position)).all()


def has_index_children(session: Session, document: Document, *, include_full_doc: bool = True) -> bool:
    rule = get_document_process_rule(document, session=session)
    if not rule or rule.mode != "hierarchical" or not rule.rules_dict:
        return False
    mode = Rule.model_validate(rule.rules_dict).parent_mode
    return bool(mode and (include_full_doc or mode != ParentMode.FULL_DOC))


def _children_query(document_ref: DocumentRef, segment_ids: Sequence[str]):
    return select(ChildChunk).where(
        ChildChunk.tenant_id == document_ref.dataset.tenant_id,
        ChildChunk.dataset_id == document_ref.dataset.dataset_id,
        ChildChunk.document_id == document_ref.document_id,
        ChildChunk.segment_id.in_(segment_ids),
    )


def _child_state(child: ChildChunk) -> ChildChunkState:
    return ChildChunkState(
        data=_child_chunk_data(child),
        index_node_id=child.index_node_id,
        index_node_hash=child.index_node_hash,
        created_by=child.created_by,
        updated_by=child.updated_by,
    )


def _segment_status_state(segment: DocumentSegment) -> SegmentStatusState:
    return SegmentStatusState(
        id=segment.id,
        enabled=segment.enabled,
        disabled_at=segment.disabled_at,
        disabled_by=segment.disabled_by,
        error=segment.error,
    )


def _check_document_mutation_state(document: Document) -> None:
    """Refuse segment writes only while full-document indexing is queued or running.

    Indexing replaces the document's segment rows, so a concurrent chunk write
    would be lost or would publish vectors for rows about to be replaced. A
    disabled, archived, errored or paused document is not being rewritten and
    stays editable here; callers that want a stricter rule (for example the
    Service API create path) enforce it before reaching the store.
    """
    if document.indexing_status in {
        IndexingStatus.WAITING,
        IndexingStatus.PARSING,
        IndexingStatus.CLEANING,
        IndexingStatus.SPLITTING,
        IndexingStatus.INDEXING,
    }:
        raise SegmentDocumentMutationBusyError("Document is being indexed, please try again later")


def _require_scope_models(
    session: Session, document_ref: DocumentRef, *, lock: bool = False
) -> tuple[Dataset, Document]:
    if lock:
        dataset = session.scalar(
            select(Dataset)
            .where(
                Dataset.id == document_ref.dataset.dataset_id,
                Dataset.tenant_id == document_ref.dataset.tenant_id,
            )
            .with_for_update(read=True)
        )
        document = session.scalar(
            select(Document)
            .where(
                Document.id == document_ref.document_id,
                Document.dataset_id == document_ref.dataset.dataset_id,
                Document.tenant_id == document_ref.dataset.tenant_id,
            )
            .with_for_update()
        )
    else:
        dataset = get_dataset_for_tenant(
            session, tenant_id=document_ref.dataset.tenant_id, dataset_id=document_ref.dataset.dataset_id
        )
        document = _get_document(session, document_ref)
    if dataset is None or document is None:
        raise LookupError("Dataset document scope no longer exists")
    return dataset, document


def _get_segment(session: Session, segment_ref: SegmentRef, *, lock: bool = False) -> DocumentSegment | None:
    statement = (
        select(DocumentSegment)
        .where(
            DocumentSegment.id == segment_ref.segment_id,
            DocumentSegment.document_id == segment_ref.document.document_id,
            DocumentSegment.dataset_id == segment_ref.document.dataset.dataset_id,
            DocumentSegment.tenant_id == segment_ref.document.dataset.tenant_id,
        )
        .limit(1)
    )
    if lock:
        statement = statement.with_for_update()
    return session.scalar(statement)


def _get_child_chunk(session: Session, segment_ref: SegmentRef, child_chunk_id: str) -> ChildChunk | None:
    return session.scalar(
        select(ChildChunk)
        .where(
            ChildChunk.id == child_chunk_id,
            ChildChunk.segment_id == segment_ref.segment_id,
            ChildChunk.document_id == segment_ref.document.document_id,
            ChildChunk.dataset_id == segment_ref.document.dataset.dataset_id,
            ChildChunk.tenant_id == segment_ref.document.dataset.tenant_id,
        )
        .limit(1)
    )


def _segment_page_relations(
    session: Session,
    document_ref: DocumentRef,
    segments: Sequence[DocumentSegment],
) -> tuple[dict[str, list[ChildChunk]], dict[str, list[UploadFile]]]:
    """Load page relations in bounded queries while preserving hierarchical rules."""
    if not segments:
        return {}, {}
    segment_ids = tuple(segment.id for segment in segments)
    document = _get_document(session, document_ref)
    children: dict[str, list[ChildChunk]] = {}
    if document is not None and document.dataset_process_rule_id:
        process_rule = get_document_process_rule(document, session=session)
        rules = process_rule.rules_dict if process_rule is not None else None
        if (
            process_rule is not None
            and process_rule.mode == "hierarchical"
            and rules
            and rules.get("parent_mode")
            and rules.get("parent_mode") != "full-doc"
        ):
            for child in session.scalars(
                _children_query(document_ref, segment_ids).order_by(ChildChunk.position.asc())
            ):
                children.setdefault(child.segment_id, []).append(child)

    attachments: dict[str, list[UploadFile]] = {}
    for segment_id, upload in session.execute(
        select(SegmentAttachmentBinding.segment_id, UploadFile)
        .join(UploadFile, UploadFile.id == SegmentAttachmentBinding.attachment_id)
        .where(
            SegmentAttachmentBinding.tenant_id == document_ref.dataset.tenant_id,
            SegmentAttachmentBinding.dataset_id == document_ref.dataset.dataset_id,
            SegmentAttachmentBinding.document_id == document_ref.document_id,
            SegmentAttachmentBinding.segment_id.in_(segment_ids),
            UploadFile.tenant_id == document_ref.dataset.tenant_id,
        )
    ):
        attachments.setdefault(segment_id, []).append(upload)
    return children, attachments


def _segment_data(
    segment: DocumentSegment,
    summary: str | None,
    session: Session,
    file_access: SegmentFileAccess,
    *,
    child_chunks: Sequence[ChildChunk] | None = None,
    attachments: Sequence[UploadFile] | None = None,
) -> SegmentReadSnapshot:
    return SegmentReadSnapshot(
        values=asdict(segment),
        summary=summary,
        file_access=file_access,
        child_chunks=tuple(
            ChildChunkRecord.model_validate(child)
            for child in (
                child_chunks
                if child_chunks is not None
                else get_segment_child_chunks(segment, session=session, include_full_doc=False)
            )
        ),
        attachments=tuple(
            SegmentAttachmentFile(file.id, file.name, file.size, file.extension, file.mime_type)
            for file in attachments
            if attachments is not None
        )
        if attachments is not None
        else tuple(
            SegmentAttachmentFile(file.id, file.name, file.size, file.extension, file.mime_type)
            for file in get_segment_attachment_files(segment, session=session)
        ),
    )


def _child_chunk_data(child_chunk: ChildChunk) -> ChildChunkRecord:
    return ChildChunkRecord.model_validate(child_chunk)


def query_child_chunks(
    session: Session,
    segment_ref: SegmentRef,
    *,
    page: int,
    limit: int,
    keyword: str | None,
) -> PaginatedResult[ChildChunk]:
    """Share the query with callers that already own an explicit session."""
    query = _children_query(segment_ref.document, (segment_ref.segment_id,)).order_by(ChildChunk.position.asc())
    if keyword:
        query = query.where(ChildChunk.content.ilike(f"%{escape_like_pattern(keyword)}%", escape="\\"))
    return paginate_query(query, session=session, page=page, per_page=limit, max_per_page=100)
