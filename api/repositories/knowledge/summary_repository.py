"""Persist summary indexing outcomes using one owned session per attempt."""

from collections.abc import Callable, Iterator, Sequence
from datetime import timedelta
from typing import TypedDict, cast

from sqlalchemy import Select, select, tuple_, update
from sqlalchemy.orm import Session

from libs.datetime_utils import naive_utc_now
from models.dataset import (
    Dataset,
    Document,
    DocumentSegment,
    DocumentSegmentSummary,
    SegmentAttachmentBinding,
)
from models.enums import SegmentStatus, SummaryStatus
from models.model import UploadFile
from repositories.knowledge.datasets.dataset_read_repository import resolve_dataset_vector_type
from repositories.knowledge.segments.segment_query_repository import get_segments_for_document
from services.file_reference_parser import extract_upload_file_ids_from_markdown
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef, SegmentRef
from services.knowledge.entities.segments import SegmentSummaryImageFile
from services.knowledge.summaries.contracts import (
    PublishedSummary,
    SummaryDataset,
    SummaryDocument,
    SummarySegment,
    SummarySnapshot,
    SummaryTargetNotFoundError,
    SummaryVectorInput,
    SummaryVectorResult,
)

_REGENERATION_BATCH_SIZE = 100


def get_documents_summary_index_status(
    session: Session,
    *,
    document_ids: Sequence[str],
    tenant_id: str,
    dataset_id: str,
) -> dict[str, str | None]:
    """Return the active summary-index state for tenant-owned documents."""

    unique_ids = tuple(dict.fromkeys(document_ids))
    if not unique_ids:
        return {}

    pending_document_ids = set(
        session.scalars(
            select(DocumentSegment.document_id)
            .join(
                DocumentSegmentSummary,
                (DocumentSegmentSummary.chunk_id == DocumentSegment.id)
                & (DocumentSegmentSummary.document_id == DocumentSegment.document_id)
                & (DocumentSegmentSummary.dataset_id == DocumentSegment.dataset_id),
            )
            .where(
                DocumentSegment.document_id.in_(unique_ids),
                DocumentSegment.tenant_id == tenant_id,
                DocumentSegment.dataset_id == dataset_id,
                DocumentSegment.status != SegmentStatus.RE_SEGMENT,
                DocumentSegmentSummary.enabled.is_(True),
                DocumentSegmentSummary.status.in_((SummaryStatus.NOT_STARTED, SummaryStatus.GENERATING)),
            )
            .distinct()
        ).all()
    )
    return {document_id: "SUMMARIZING" if document_id in pending_document_ids else None for document_id in unique_ids}


class SummaryEntryDict(TypedDict):
    segment_id: str
    segment_position: int
    status: str
    summary_preview: str | None
    error: str | None
    created_at: int | None
    updated_at: int | None


class DocumentSummaryStatusDetailDict(TypedDict):
    total_segments: int
    summary_status: dict[str, int]
    summaries: list[SummaryEntryDict]


def get_document_summary_status_detail(
    document_id: str,
    dataset_id: str,
    session: Session,
    *,
    tenant_id: str,
) -> DocumentSummaryStatusDetailDict:
    """Count enabled summary states and return previews in document order."""
    segments = get_segments_for_document(
        session,
        tenant_id=tenant_id,
        document_id=document_id,
        dataset_id=dataset_id,
        status="completed",
        enabled=True,
    )

    total_segments = len(segments)

    summary_map = (
        {
            summary.chunk_id: summary
            for summary in session.scalars(
                select(DocumentSegmentSummary).where(
                    DocumentSegmentSummary.document_id == document_id,
                    DocumentSegmentSummary.dataset_id == dataset_id,
                    DocumentSegmentSummary.enabled.is_(True),
                    DocumentSegmentSummary.chunk_id.in_([segment.id for segment in segments]),
                )
            )
        }
        if segments
        else {}
    )

    # Count statuses
    status_counts = {
        SummaryStatus.COMPLETED: 0,
        SummaryStatus.GENERATING: 0,
        SummaryStatus.ERROR: 0,
        SummaryStatus.NOT_STARTED: 0,
    }

    summary_list: list[SummaryEntryDict] = []
    for segment in segments:
        summary = summary_map.get(segment.id)
        if summary:
            status = SummaryStatus(summary.status)
            status_counts[status] = status_counts.get(status, 0) + 1
            summary_list.append(
                {
                    "segment_id": segment.id,
                    "segment_position": segment.position,
                    "status": summary.status,
                    "summary_preview": (
                        summary.summary_content[:100] + "..."
                        if summary.summary_content and len(summary.summary_content) > 100
                        else summary.summary_content
                    ),
                    "error": summary.error,
                    "created_at": int(summary.created_at.timestamp()) if summary.created_at else None,
                    "updated_at": int(summary.updated_at.timestamp()) if summary.updated_at else None,
                }
            )
        else:
            status_counts[SummaryStatus.NOT_STARTED] += 1
            summary_list.append(
                {
                    "segment_id": segment.id,
                    "segment_position": segment.position,
                    "status": SummaryStatus.NOT_STARTED,
                    "summary_preview": None,
                    "error": None,
                    "created_at": None,
                    "updated_at": None,
                }
            )

    return DocumentSummaryStatusDetailDict(
        total_segments=total_segments,
        summary_status=cast(dict[str, int], status_counts),
        summaries=summary_list,
    )


type SummaryOwner = tuple[str, str, str, str, str]


def published_summary_hits(
    session: Session, owners: set[SummaryOwner], *, lock: bool = False
) -> dict[SummaryOwner, PublishedSummary]:
    """Match tenant, dataset, document, segment and physical node without reusing ORM identity-map state."""
    if not owners:
        return {}
    row = DocumentSegmentSummary
    identity = (Dataset.tenant_id, row.dataset_id, row.document_id, row.chunk_id, row.summary_index_node_id)
    stmt = (
        select(*identity, row.id, row.summary_content)
        .select_from(row)
        .join(Dataset, Dataset.id == row.dataset_id)
        .where(tuple_(*identity).in_(owners), row.status == SummaryStatus.COMPLETED, row.enabled.is_(True))
    )
    if lock:
        stmt = stmt.order_by(row.id).with_for_update(read=True, of=row)
    return {
        (tenant, dataset, document, segment, node): PublishedSummary(summary_id, node, content)
        for tenant, dataset, document, segment, node, summary_id, content in session.execute(stmt)
        if node and content
    }


def get_segment_summary(
    session: Session, segment: DocumentSegment, *, lock: bool = False
) -> DocumentSegmentSummary | None:
    statement = (
        select(DocumentSegmentSummary)
        .where(
            DocumentSegmentSummary.dataset_id == segment.dataset_id,
            DocumentSegmentSummary.document_id == segment.document_id,
            DocumentSegmentSummary.chunk_id == segment.id,
        )
        .order_by(DocumentSegmentSummary.updated_at.desc(), DocumentSegmentSummary.id.desc())
        .limit(1)
    )
    if lock:
        statement = statement.with_for_update()
    return session.scalar(statement)


def advance_summary_revision(session: Session, row: DocumentSegmentSummary) -> None:
    """Advance the locked row by at least one tick at the database column's precision."""
    now = naive_utc_now()
    tick = timedelta(microseconds=1)
    if session.get_bind().dialect.name == "mysql":
        # DATETIME without fractional precision must round-trip exactly in the command snapshot.
        now = now.replace(microsecond=0)
        tick = timedelta(seconds=1)
    row.updated_at = max(now, row.updated_at + tick) if row.updated_at else now


def create_segment_summary(session: Session, segment: DocumentSegment) -> DocumentSegmentSummary:
    """Call only while holding the parent segment lock, after checking for an existing row."""
    row = DocumentSegmentSummary(dataset_id=segment.dataset_id, document_id=segment.document_id, chunk_id=segment.id)
    session.add(row)
    return row


class SQLAlchemySummaryRepository:
    def __init__(self, *, new_session: Callable[[], Session]) -> None:
        self._new_session = new_session

    @staticmethod
    def _segments(ref: DocumentRef) -> Select[tuple[DocumentSegment]]:
        return (
            select(DocumentSegment)
            .join(Document, Document.id == DocumentSegment.document_id)
            .join(Dataset, Dataset.id == Document.dataset_id)
            .where(
                Dataset.id == ref.dataset.dataset_id,
                Dataset.tenant_id == ref.dataset.tenant_id,
                Document.id == ref.document_id,
                Document.tenant_id == ref.dataset.tenant_id,
                DocumentSegment.dataset_id == ref.dataset.dataset_id,
                DocumentSegment.tenant_id == ref.dataset.tenant_id,
            )
        )

    def vector_target(
        self, ref: DatasetRef, *, vector_store: str | None, whitelist_enabled: bool
    ) -> tuple[SummaryDataset, str]:
        with self._new_session() as session:
            dataset = session.scalar(
                select(Dataset).where(Dataset.tenant_id == ref.tenant_id, Dataset.id == ref.dataset_id)
            )
            if dataset is None:
                raise SummaryTargetNotFoundError("Summary dataset no longer exists")
            return SummaryDataset.model_validate(dataset), resolve_dataset_vector_type(
                dataset, session=session, vector_store=vector_store, whitelist_enabled=whitelist_enabled
            )

    def task_target(
        self, dataset_id: str, document_id: str | None = None
    ) -> tuple[SummaryDataset, SummaryDocument | None] | None:
        with self._new_session() as session:
            dataset = session.get(Dataset, dataset_id)
            if dataset is None:
                return None
            document = None
            if document_id is not None:
                row = session.scalar(
                    select(Document).where(
                        Document.id == document_id,
                        Document.dataset_id == dataset_id,
                        Document.tenant_id == dataset.tenant_id,
                        Document.need_summary.is_(True),
                    )
                )
                if row is None:
                    return None
                document = SummaryDocument.model_validate(row)
            return SummaryDataset.model_validate(dataset), document

    def record_task_error(self, ref: DocumentRef, segment_ids: list[str], message: str) -> None:
        with self._new_session() as session, session.begin():
            session.execute(
                update(DocumentSegment)
                .where(
                    DocumentSegment.id.in_(segment_ids),
                    DocumentSegment.dataset_id == ref.dataset.dataset_id,
                    DocumentSegment.tenant_id == ref.dataset.tenant_id,
                    DocumentSegment.document_id == ref.document_id,
                )
                .values(error=message)
            )

    def regeneration_inputs(
        self, ref: DatasetRef, *, vectors_only: bool
    ) -> Iterator[tuple[SummarySegment, SummaryVectorInput]]:
        """Read summaries in document order, closing each batch before provider I/O."""
        stmt = (
            select(DocumentSegment, DocumentSegmentSummary)
            .join(DocumentSegmentSummary, DocumentSegment.id == DocumentSegmentSummary.chunk_id)
            .join(Document, Document.id == DocumentSegment.document_id)
            .where(
                DocumentSegment.dataset_id == ref.dataset_id,
                DocumentSegment.tenant_id == ref.tenant_id,
                DocumentSegment.enabled.is_(True),
                DocumentSegment.status == SegmentStatus.COMPLETED,
                DocumentSegmentSummary.dataset_id == ref.dataset_id,
                DocumentSegmentSummary.document_id == DocumentSegment.document_id,
                Document.dataset_id == ref.dataset_id,
                Document.tenant_id == ref.tenant_id,
                Document.enabled.is_(True),
                Document.archived.is_(False),
                Document.doc_form != "qa_model",
            )
            .order_by(
                DocumentSegment.document_id, DocumentSegment.position, DocumentSegment.id, DocumentSegmentSummary.id
            )
        )
        if vectors_only:
            stmt = stmt.where(
                DocumentSegmentSummary.summary_content.is_not(None),
                DocumentSegmentSummary.status.in_((SummaryStatus.COMPLETED, SummaryStatus.ERROR)),
            )
        else:
            stmt = stmt.where(Document.indexing_status == "completed")
        cursor: tuple[str, int, str, str] | None = None
        while True:
            page = stmt.limit(_REGENERATION_BATCH_SIZE)
            if cursor is not None:
                page = page.where(
                    tuple_(
                        DocumentSegment.document_id,
                        DocumentSegment.position,
                        DocumentSegment.id,
                        DocumentSegmentSummary.id,
                    )
                    > cursor
                )
            with self._new_session() as session:
                rows = session.execute(page).all()
            if not rows:
                return
            for row, summary in rows:
                yield (
                    SummarySegment(row.id, row.document_id, row.dataset_id, row.tenant_id, row.content),
                    SummaryVectorInput(
                        ref.document(row.document_id).segment(row.id),
                        SummarySnapshot.model_validate(summary),
                        row.content,
                    ),
                )
            if len(rows) < _REGENERATION_BATCH_SIZE:
                return
            last, last_summary = rows[-1]
            cursor = (last.document_id, last.position, last.id, last_summary.id)

    def language(self, ref: DocumentRef) -> str | None:
        with self._new_session() as session:
            return session.scalar(
                select(Document.doc_language).where(
                    Document.tenant_id == ref.dataset.tenant_id,
                    Document.dataset_id == ref.dataset.dataset_id,
                    Document.id == ref.document_id,
                )
            )

    def get_summary_image_files(self, segment_ref: SegmentRef) -> tuple[SegmentSummaryImageFile, ...]:
        with self._new_session() as session:
            segment = session.scalar(
                select(DocumentSegment).where(
                    DocumentSegment.id == segment_ref.segment_id,
                    DocumentSegment.tenant_id == segment_ref.document.dataset.tenant_id,
                    DocumentSegment.dataset_id == segment_ref.document.dataset.dataset_id,
                    DocumentSegment.document_id == segment_ref.document.document_id,
                )
            )
            if segment is None:
                raise LookupError("Segment no longer exists")
            attachment_files = session.scalars(
                select(UploadFile)
                .join(
                    SegmentAttachmentBinding,
                    (SegmentAttachmentBinding.attachment_id == UploadFile.id)
                    & (SegmentAttachmentBinding.tenant_id == UploadFile.tenant_id),
                )
                .where(
                    SegmentAttachmentBinding.tenant_id == segment.tenant_id,
                    SegmentAttachmentBinding.dataset_id == segment.dataset_id,
                    SegmentAttachmentBinding.document_id == segment.document_id,
                    SegmentAttachmentBinding.segment_id == segment.id,
                    UploadFile.tenant_id == segment.tenant_id,
                )
            ).all()
            image_files = [file for file in attachment_files if file.mime_type and "image" in file.mime_type]
            if not image_files:
                markdown_file_ids = tuple(dict.fromkeys(extract_upload_file_ids_from_markdown(segment.content)))
                image_files = (
                    [
                        file
                        for file in session.scalars(
                            select(UploadFile).where(
                                UploadFile.id.in_(markdown_file_ids),
                                UploadFile.tenant_id == segment.tenant_id,
                            )
                        ).all()
                        if file.mime_type and "image" in file.mime_type
                    ]
                    if markdown_file_ids
                    else []
                )
            return tuple(
                SegmentSummaryImageFile(
                    id=file.id,
                    name=file.name,
                    extension=file.extension,
                    mime_type=file.mime_type,
                    size=file.size,
                    storage_key=file.key,
                    source_url=file.source_url,
                )
                for file in image_files
            )

    def prepare_batch(
        self, ref: DocumentRef, segment_ids: list[str] | None
    ) -> list[tuple[SummarySegment, SummarySnapshot]]:
        """Lock parents in id order before checking for missing summaries. Return the exact inputs prepared."""
        with self._new_session() as session, session.begin():
            stmt = self._segments(ref).where(
                Document.enabled.is_(True),
                Document.archived.is_(False),
                DocumentSegment.status == SegmentStatus.COMPLETED,
                DocumentSegment.enabled.is_(True),
            )
            if segment_ids is not None:
                stmt = stmt.where(DocumentSegment.id.in_(segment_ids))
            parents = session.scalars(
                stmt.order_by(DocumentSegment.id).with_for_update(of=(Document, DocumentSegment))
            ).all()
            if not parents:
                return []
            rows = session.scalars(
                select(DocumentSegmentSummary)
                .where(
                    DocumentSegmentSummary.dataset_id == ref.dataset.dataset_id,
                    DocumentSegmentSummary.document_id == ref.document_id,
                    DocumentSegmentSummary.chunk_id.in_([parent.id for parent in parents]),
                )
                .order_by(DocumentSegmentSummary.chunk_id, DocumentSegmentSummary.updated_at, DocumentSegmentSummary.id)
                .with_for_update()
            )
            existing = {row.chunk_id: row for row in rows}
            prepared = []
            for segment in parents:
                row = existing.get(segment.id)
                if row is None:
                    row = create_segment_summary(session, segment)
                row.status = SummaryStatus.NOT_STARTED
                row.error = None
                row.enabled = True
                row.disabled_at = row.disabled_by = None
                prepared.append((segment, row))
            session.flush()
            return [
                (
                    SummarySegment(
                        segment.id, segment.document_id, segment.dataset_id, segment.tenant_id, segment.content
                    ),
                    SummarySnapshot.model_validate(row),
                )
                for segment, row in sorted(prepared, key=lambda item: item[0].position)
            ]

    def begin_generation(
        self, ref: SegmentRef, *, segment_content: str, expected: SummarySnapshot | None = None
    ) -> SummaryVectorInput | None:
        with self._new_session() as session, session.begin():
            segment = session.scalar(
                self._segments(ref.document)
                .where(
                    DocumentSegment.id == ref.segment_id,
                    DocumentSegment.enabled.is_(True),
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                )
                .with_for_update(of=(Document, DocumentSegment))
            )
            if segment is None or segment.content != segment_content:
                return None
            row = get_segment_summary(session, segment, lock=True)
            if expected is not None and (row is None or SummarySnapshot.model_validate(row) != expected):
                return None
            if row is None:
                row = create_segment_summary(session, segment)
            row.status = SummaryStatus.GENERATING
            row.error = None
            advance_summary_revision(session, row)
            session.flush()
            return SummaryVectorInput(ref, SummarySnapshot.model_validate(row), segment.content)

    def save_generated(self, command: SummaryVectorInput, content: str) -> SummaryVectorInput | None:
        """Fence the LLM result before writing text or starting an embedding request."""
        with self._new_session() as session, session.begin():
            row = self._record(session, command)
            if row is None or SummarySnapshot.model_validate(row) != command.snapshot:
                return None
            row.summary_content = content
            advance_summary_revision(session, row)
            session.flush()
            return SummaryVectorInput(command.ref, SummarySnapshot.model_validate(row), command.segment_content)

    def disabled(self, ref: DatasetRef, segment_ids: list[str] | None) -> list[SummaryVectorInput]:
        with self._new_session() as session:
            stmt = (
                select(DocumentSegmentSummary, DocumentSegment.content)
                .join(DocumentSegment, DocumentSegment.id == DocumentSegmentSummary.chunk_id)
                .join(Document, Document.id == DocumentSegment.document_id)
                .where(
                    DocumentSegment.tenant_id == ref.tenant_id,
                    DocumentSegment.dataset_id == ref.dataset_id,
                    DocumentSegment.document_id == DocumentSegmentSummary.document_id,
                    DocumentSegmentSummary.dataset_id == ref.dataset_id,
                    DocumentSegmentSummary.enabled.is_(False),
                    Document.tenant_id == ref.tenant_id,
                    Document.dataset_id == ref.dataset_id,
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                    DocumentSegment.enabled.is_(True),
                    DocumentSegment.status == SegmentStatus.COMPLETED,
                )
            )
            if segment_ids is not None:
                stmt = stmt.where(DocumentSegmentSummary.chunk_id.in_(segment_ids))
            return [
                SummaryVectorInput(
                    ref.document(row.document_id).segment(row.chunk_id),
                    SummarySnapshot.model_validate(row),
                    content,
                    enable_on_success=True,
                )
                for row, content in session.execute(stmt)
                if row.summary_content
            ]

    def disable(self, ref: DatasetRef, segment_ids: list[str] | None, *, disabled_by: str | None) -> list[str]:
        with self._new_session() as session, session.begin():
            stmt = (
                select(DocumentSegmentSummary)
                .join(Dataset, Dataset.id == DocumentSegmentSummary.dataset_id)
                .where(
                    Dataset.tenant_id == ref.tenant_id,
                    Dataset.id == ref.dataset_id,
                )
            )
            if segment_ids is not None:
                stmt = stmt.where(DocumentSegmentSummary.chunk_id.in_(segment_ids))
            node_ids = []
            for row in session.scalars(
                stmt.order_by(DocumentSegmentSummary.chunk_id, DocumentSegmentSummary.id).with_for_update(
                    of=DocumentSegmentSummary
                )
            ):
                if row.enabled:
                    if row.summary_index_node_id:
                        node_ids.append(row.summary_index_node_id)
                    row.enabled = False
                    row.disabled_at = naive_utc_now()
                    row.disabled_by = disabled_by
                # Invalidate an in-flight re-enable without rewriting the original disable audit.
                advance_summary_revision(session, row)
            return node_ids

    def pending_deletion(self, ref: DocumentRef, segment_ids: list[str]) -> list[SummarySnapshot]:
        """The segments are already gone. Keep the vector ids until the provider acknowledges deletion."""
        summary = DocumentSegmentSummary
        with self._new_session() as session:
            stmt = (
                select(summary)
                .join(Dataset, Dataset.id == summary.dataset_id)
                .where(
                    Dataset.tenant_id == ref.dataset.tenant_id,
                    summary.dataset_id == ref.dataset.dataset_id,
                    summary.document_id == ref.document_id,
                    summary.chunk_id.in_(segment_ids),
                )
            )
            return [SummarySnapshot.model_validate(row) for row in session.scalars(stmt)]

    def confirm_deletion(self, ref: DocumentRef, rows: Sequence[SummarySnapshot]) -> None:
        if not rows:
            return
        summary = DocumentSegmentSummary
        expected = {row.id: row for row in rows}
        with self._new_session() as session, session.begin():
            current = session.scalars(
                select(summary)
                .join(Dataset, Dataset.id == summary.dataset_id)
                .where(
                    Dataset.tenant_id == ref.dataset.tenant_id,
                    summary.dataset_id == ref.dataset.dataset_id,
                    summary.document_id == ref.document_id,
                    summary.id.in_(expected.keys()),
                )
                .order_by(summary.id)
                .with_for_update(of=summary)
            )
            for row in current:
                if SummarySnapshot.model_validate(row) == expected[row.id]:
                    session.delete(row)

    @staticmethod
    def _record(session: Session, command: SummaryVectorInput, *, lock: bool = True) -> DocumentSegmentSummary | None:
        ref = command.ref
        owner = SQLAlchemySummaryRepository._segments(ref.document).where(DocumentSegment.id == ref.segment_id)
        if lock:
            owner = owner.where(
                Document.enabled.is_(True), Document.archived.is_(False), DocumentSegment.enabled.is_(True)
            ).with_for_update(read=True, of=(Document, DocumentSegment))
            if not command.snapshot.enabled:
                owner = owner.where(DocumentSegment.status == SegmentStatus.COMPLETED)
        segment = session.scalar(owner)
        if segment is None or (lock and segment.content != command.segment_content):
            return None
        statement = select(DocumentSegmentSummary).where(
            DocumentSegmentSummary.id == command.snapshot.id,
            DocumentSegmentSummary.dataset_id == ref.document.dataset.dataset_id,
            DocumentSegmentSummary.document_id == ref.document.document_id,
            DocumentSegmentSummary.chunk_id == ref.segment_id,
        )
        if lock:
            statement = statement.with_for_update()
        return session.scalar(statement.limit(1))

    @staticmethod
    def _references_result(
        row: DocumentSegmentSummary, command: SummaryVectorInput, result: SummaryVectorResult
    ) -> bool:
        return (
            row.summary_content == command.content
            and row.summary_index_node_id == result.node_id
            and row.summary_index_node_hash == result.content_hash
            and row.tokens == result.tokens
        )

    @classmethod
    def _already_completed(
        cls, row: DocumentSegmentSummary, command: SummaryVectorInput, result: SummaryVectorResult
    ) -> bool:
        return cls._references_result(row, command, result) and row.status == SummaryStatus.COMPLETED

    def completed(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        with self._new_session() as session, session.begin():
            row = self._record(session, command)
            if row is None:
                return False
            # A lost commit acknowledgement may retry this exact result. Treat
            # the already-published materialization as success so its node is
            # never mistaken for an unpublished stale write and deleted.
            if self._already_completed(row, command, result):
                return True
            if SummarySnapshot.model_validate(row) != command.snapshot:
                return False
            row.summary_content = command.content
            row.summary_index_node_id = result.node_id
            row.summary_index_node_hash = result.content_hash
            row.tokens = result.tokens
            if command.enable_on_success:
                row.enabled = True
                row.disabled_at = row.disabled_by = None
            row.status = SummaryStatus.COMPLETED
            row.error = None
            advance_summary_revision(session, row)
            return True

    def failed(self, command: SummaryVectorInput, error: str) -> bool:
        with self._new_session() as session, session.begin():
            row = self._record(session, command)
            if row is None:
                return False
            if SummarySnapshot.model_validate(row) != command.snapshot:
                return False
            row.status = SummaryStatus.ERROR
            row.error = error
            advance_summary_revision(session, row)
            return True

    def is_published(self, command: SummaryVectorInput, result: SummaryVectorResult) -> bool:
        with self._new_session() as session:
            row = self._record(session, command, lock=False)
            # Confirmation is about physical node ownership, not presentation
            # state. A concurrent disable/error may retain this exact node; it
            # must not become eligible for deletion merely because status or
            # enabled changed after publication.
            return row is not None and self._references_result(row, command, result)
