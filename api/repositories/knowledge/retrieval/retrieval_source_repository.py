"""Persistence boundary for tenant-scoped knowledge retrieval."""

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sqlalchemy import and_, func, or_, select, tuple_, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, load_only, sessionmaker
from tenacity import before_sleep_log, retry, retry_if_exception, stop_after_attempt, wait_exponential

from enums.creator import CreatorUserRole
from enums.knowledge import QueryType
from libs.helper import parse_uuid_str_or_none
from models.dataset import ChildChunk, Dataset, DatasetMetadata, Document, DocumentSegment, SegmentAttachmentBinding
from models.enums import DatasetQuerySource
from models.model import App, UploadFile
from repositories.knowledge.datasets.dataset_read_repository import (
    get_dataset_for_tenant,
    get_dataset_keyword_table,
    lock_dataset_row_for_child_append,
    resolve_dataset_vector_type,
    stage_dataset_queries,
)
from repositories.knowledge.keyword_table_repository import keyword_candidate_ids, keyword_segments
from repositories.knowledge.metadata_filter import query_metadata_filter_document_ids
from repositories.knowledge.retrieval import retrieval_hits
from repositories.knowledge.retrieval.retrieval_attachments import (
    authorize_retrieval_records,
    expand_attachment_document_filter,
    expand_retrieval_attachment_candidates,
)
from repositories.knowledge.segments.segment_query_repository import get_segment_file_access
from repositories.knowledge.summary_repository import published_summary_hits
from repositories.knowledge.upload_file_repository import get_query_file_key
from services.entities.file_access import FileAccessScopeView
from services.errors.knowledge_retrieval import (
    InnerKnowledgeRetrieveAppNotFoundError,
    InnerKnowledgeRetrieveAppTenantMismatchError,
    InnerKnowledgeRetrieveDatasetNotFoundError,
    InnerKnowledgeRetrieveDatasetTenantMismatchError,
    KnowledgeRetrievalUnavailableError,
    KnowledgeUnavailableReason,
)
from services.knowledge.entities.document import Document as RagDocument
from services.knowledge.entities.metadata import Condition
from services.knowledge.entities.resource_scope import SegmentRef
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.retrieval.records import (
    AuthorizedRetrieval,
    AuthorizedSegment,
    RetrievalChildChunk,
    segment_score,
)
from services.knowledge.retrieval.retrieval import RetrievalDatasetSnapshot, SearchDataset

logger = logging.getLogger(__name__)

_POSTGRES_DEADLOCK_SQLSTATE = "40P01"
_HIT_COUNT_UPDATE_MAX_ATTEMPTS = 3


def _is_postgres_deadlock_error(exc: BaseException) -> bool:
    if not isinstance(exc, DBAPIError) or exc.orig is None:
        return False
    orig = cast(Any, exc.orig)
    return (hasattr(orig, "sqlstate") and orig.sqlstate == _POSTGRES_DEADLOCK_SQLSTATE) or (
        hasattr(orig, "pgcode") and orig.pgcode == _POSTGRES_DEADLOCK_SQLSTATE
    )


def _retrieval_dataset_snapshot(dataset: Dataset) -> RetrievalDatasetSnapshot:
    return RetrievalDatasetSnapshot(
        id=dataset.id,
        tenant_id=dataset.tenant_id,
        name=dataset.name,
        description=dataset.description,
        provider=str(dataset.provider),
        retrieval_model=dict(dataset.retrieval_model) if dataset.retrieval_model else None,
        indexing_technique=str(dataset.indexing_technique) if dataset.indexing_technique else None,
        embedding_model_provider=dataset.embedding_model_provider,
        embedding_model=dataset.embedding_model,
    )


def _resolve_creator_user_role(user_from: str) -> CreatorUserRole | None:
    normalized_user_from = str(user_from).strip().lower().replace("-", "_")
    if normalized_user_from == CreatorUserRole.ACCOUNT.value:
        return CreatorUserRole.ACCOUNT
    if normalized_user_from == CreatorUserRole.END_USER.value:
        return CreatorUserRole.END_USER
    logger.warning("Skipping dataset query audit log for unsupported user_from=%r", user_from)
    return None


def _read_internal_candidates(
    session: Session,
    *,
    candidates: Sequence[RagDocument],
    tenant_id: str,
    dataset_ids: Sequence[str],
    scope: FileAccessScopeView | None,
) -> list[AuthorizedRetrieval]:
    """Read current owner chains, file bindings and source metadata in one transaction."""

    if not candidates or (scope is not None and scope.tenant_id != tenant_id):
        return []
    expanded = expand_retrieval_attachment_candidates(
        candidates,
        tenant_id=tenant_id,
        dataset_ids=dataset_ids,
        session=session,
    )
    records = retrieval_hits.format_retrieval_documents(session, list(expanded.candidates))
    eligible_internal = authorize_retrieval_records(
        records,
        matched_attachment_ids=expanded.matched_attachment_ids,
        tenant_id=tenant_id,
        dataset_ids=dataset_ids,
        session=session,
    )

    if not eligible_internal:
        return []
    # Recheck after the parent locks. A pure stale vector must not occupy a
    # ranking slot. A mixed hit keeps only the independent match's score.
    owners = {
        record.segment.id: (
            tenant_id,
            record.segment.dataset_id,
            record.segment.document_id,
            record.segment.id,
            record.summary_hit.node_id,
        )
        for record, _ in eligible_internal
        if record.summary_hit is not None
    }
    current = published_summary_hits(session, set(owners.values()), lock=True)
    child_ids = {chunk.id for record, _ in eligible_internal for chunk in record.child_chunks or ()}
    children = {}
    if child_ids:
        children = {
            (child.dataset_id, child.document_id, child.segment_id, child.id, child.index_node_id): child
            for child in session.scalars(
                select(ChildChunk)
                .where(
                    ChildChunk.tenant_id == tenant_id,
                    ChildChunk.dataset_id.in_(dataset_ids),
                    ChildChunk.id.in_(child_ids),
                )
                .order_by(ChildChunk.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }
    segments = [record.segment for record, _ in eligible_internal]
    file_access = get_segment_file_access(
        segments,
        session,
        scope=scope,
        authorized_bindings={
            record.segment.id: frozenset(file.id for file in files) for record, files in eligible_internal
        },
    )
    datasets = get_retrieval_source_datasets(
        tenant_id=tenant_id,
        dataset_ids=tuple({segment.dataset_id for segment in segments}),
        session=session,
    )
    documents = get_retrieval_source_documents(
        tenant_id=tenant_id,
        dataset_ids=dataset_ids,
        document_ids=tuple({segment.document_id for segment in segments}),
        session=session,
    )
    dataset_map = {dataset.id: dataset for dataset in datasets}
    document_map = {document.id: document for document in documents}
    results = []
    for record, attachments in eligible_internal:
        segment = record.segment
        summary = record.summary_hit
        if summary is not None and current.get(owners[segment.id]) != summary:
            summary = None
        valid_children = tuple(
            RetrievalChildChunk(id=child.id, position=child.position, content=child.content, score=hit.score)
            for hit in record.child_chunks or ()
            if hit.index_node_id
            and (
                child := children.get((segment.dataset_id, segment.document_id, segment.id, hit.id, hit.index_node_id))
            )
            is not None
        )
        score = segment_score(
            summary=record.summary_score if summary else None,
            direct=record.direct_score,
            attachment=record.attachment_score,
            children=valid_children,
        )
        if score is None:
            continue
        dataset = dataset_map.get(segment.dataset_id)
        document = document_map.get(segment.document_id)
        if dataset is None or document is None or document.dataset_id != dataset.id:
            continue
        results.append(
            AuthorizedRetrieval(
                segment=AuthorizedSegment(
                    id=segment.id,
                    dataset_id=segment.dataset_id,
                    document_id=segment.document_id,
                    content=segment.content,
                    answer=segment.answer,
                    hit_count=segment.hit_count,
                    word_count=segment.word_count,
                    position=segment.position,
                    index_node_id=segment.index_node_id,
                    index_node_hash=segment.index_node_hash,
                ),
                attachments=attachments,
                file_access=file_access[segment.id],
                score=score,
                child_chunks=valid_children,
                summary=summary.content if summary else None,
                dataset_name=dataset.name,
                document_name=document.name,
                data_source_type=document.data_source_type,
                doc_metadata=document.doc_metadata,
            )
        )
    return results


class SQLAlchemyRetrievalRepository:
    """Own the short database transactions needed by the retrieval coordinator."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    def search_dataset(self, dataset_id: str) -> SearchDataset | None:
        """Materialize search input for the dataset selected by the authorized planner."""
        with self._sessions() as session:
            row = session.get(Dataset, dataset_id)
            return SearchDataset.model_validate(row) if row is not None else None

    def verify_target(self, dataset: SearchDataset) -> None:
        """Reject results if the tenant's embedding target changed while searching."""
        with self._sessions() as session:
            row = get_dataset_for_tenant(session, tenant_id=dataset.tenant_id, dataset_id=dataset.id)
            if row is None or (
                row.indexing_technique,
                row.embedding_model_provider,
                row.embedding_model,
                row.collection_binding_id,
            ) != (
                dataset.indexing_technique,
                dataset.embedding_model_provider,
                dataset.embedding_model,
                dataset.collection_binding_id,
            ):
                raise KnowledgeRetrievalUnavailableError(KnowledgeUnavailableReason.INDEXING)

    def search_route(
        self,
        dataset: SearchDataset,
        *,
        vector_store: str | None,
        whitelist_enabled: bool,
        query_file_id: str | None,
        scope: FileAccessScopeView | None,
    ) -> tuple[str, str | None]:
        """Read the route and any authorized image key before contacting a vector backend."""
        with self._sessions() as session:
            route = resolve_dataset_vector_type(
                dataset, session=session, vector_store=vector_store, whitelist_enabled=whitelist_enabled
            )
            key = (
                get_query_file_key(session, tenant_id=dataset.tenant_id, file_id=query_file_id, scope=scope)
                if query_file_id is not None
                else None
            )
            return route, key

    def rerank_file_keys(
        self,
        *,
        tenant_id: str,
        query_file_id: str | None,
        scope: FileAccessScopeView | None,
        attachment_ids: Sequence[str],
        dataset_document_filters: Mapping[str, Sequence[str] | None],
    ) -> tuple[str | None, dict[str, str]]:
        """Resolve all permitted reranking files together, denying inaccessible queries."""
        with self._sessions() as session:
            key = None
            if query_file_id is not None:
                key = get_query_file_key(session, tenant_id=tenant_id, file_id=query_file_id, scope=scope)
                if key is None:
                    return None, {}
            return key, get_authorized_retrieval_attachment_file_keys(
                tenant_id=tenant_id,
                attachment_ids=attachment_ids,
                dataset_document_filters=dataset_document_filters,
                session=session,
            )

    def keyword_inputs(
        self, dataset: IndexDataset, document_ids: Sequence[str] | None
    ) -> tuple[str, str | None, set[str] | None] | None:
        """Read the committed posting list or its storage location and any document filter."""
        with self._sessions() as session:
            if lock_dataset_row_for_child_append(session, tenant_id=dataset.tenant_id, dataset_id=dataset.id) is None:
                return None
            row = get_dataset_keyword_table(dataset, session=session, current=True, shared=True)
            if row is None:
                return None
            ids = keyword_candidate_ids(session, dataset, document_ids) if document_ids is not None else None
            return row.data_source_type, row.keyword_table, ids

    def keyword_documents(
        self, dataset: IndexDataset, node_ids: Sequence[str], document_ids: Sequence[str] | None
    ) -> list[RagDocument]:
        """Return the surviving segments in rank order with the same document filter."""
        if not node_ids:
            return []
        with self._sessions() as session:
            segments = keyword_segments(session, dataset, node_ids, document_ids)
            return [
                RagDocument(
                    page_content=row.content,
                    metadata={
                        "doc_id": node_id,
                        "doc_hash": row.index_node_hash,
                        "document_id": row.document_id,
                        "dataset_id": row.dataset_id,
                    },
                )
                for node_id in node_ids
                if (row := segments.get(node_id)) is not None
            ]

    def read_internal_candidates(
        self,
        *,
        candidates: Sequence[RagDocument],
        tenant_id: str,
        dataset_ids: Sequence[str],
        scope: FileAccessScopeView | None,
    ) -> list[AuthorizedRetrieval]:
        with self._sessions() as session:
            return _read_internal_candidates(
                session, candidates=candidates, tenant_id=tenant_id, dataset_ids=dataset_ids, scope=scope
            )

    def expand_candidates(
        self, candidates: Sequence[RagDocument], *, tenant_id: str, dataset_ids: Sequence[str]
    ) -> tuple[RagDocument, ...]:
        with self._sessions() as session:
            return expand_retrieval_attachment_candidates(
                candidates, tenant_id=tenant_id, dataset_ids=dataset_ids, session=session
            ).candidates

    def validate_inner_retrieval_scope(self, *, tenant_id: str, app_id: str, dataset_ids: list[str]) -> None:
        with self._sessions() as session:
            app_tenant_id = session.scalar(select(App.tenant_id).where(App.id == app_id).limit(1))
            if app_tenant_id is None:
                raise InnerKnowledgeRetrieveAppNotFoundError(f"App '{app_id}' not found")
            if app_tenant_id != tenant_id:
                raise InnerKnowledgeRetrieveAppTenantMismatchError(
                    f"App '{app_id}' does not belong to tenant '{tenant_id}'"
                )
            datasets = dict(
                session.execute(select(Dataset.id, Dataset.tenant_id).where(Dataset.id.in_(dataset_ids))).tuples().all()
            )
            missing_ids = sorted(set(dataset_ids) - datasets.keys())
            if missing_ids:
                raise InnerKnowledgeRetrieveDatasetNotFoundError(f"Datasets not found: {', '.join(missing_ids)}")
            mismatched_ids = sorted(dataset_id for dataset_id, owner in datasets.items() if owner != tenant_id)
            if mismatched_ids:
                raise InnerKnowledgeRetrieveDatasetTenantMismatchError(
                    f"Datasets do not belong to tenant '{tenant_id}': {', '.join(mismatched_ids)}"
                )

    def list_available_datasets(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[RetrievalDatasetSnapshot]:
        requested_ids = tuple(dict.fromkeys(str(dataset_id) for dataset_id in dataset_ids))
        if not requested_ids:
            return []
        with self._sessions() as session:
            available_documents = (
                select(Document.dataset_id, func.count(Document.id).label("available_document_count"))
                .where(
                    Document.tenant_id == tenant_id,
                    Document.indexing_status == "completed",
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                    Document.dataset_id.in_(requested_ids),
                )
                .group_by(Document.dataset_id)
                .having(func.count(Document.id) > 0)
                .subquery()
            )
            datasets = session.scalars(
                select(Dataset)
                .outerjoin(available_documents, Dataset.id == available_documents.c.dataset_id)
                .where(
                    Dataset.tenant_id == tenant_id,
                    Dataset.id.in_(requested_ids),
                    (available_documents.c.available_document_count > 0) | (Dataset.provider == "external"),
                )
            ).all()
            snapshots = {dataset.id: _retrieval_dataset_snapshot(dataset) for dataset in datasets}
        return [snapshots[dataset_id] for dataset_id in requested_ids if dataset_id in snapshots]

    def get_available_dataset(self, *, tenant_id: str, dataset_id: str) -> RetrievalDatasetSnapshot | None:
        datasets = self.list_available_datasets(tenant_id=tenant_id, dataset_ids=(dataset_id,))
        return datasets[0] if datasets else None

    def list_metadata_field_names(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[str]:
        if not dataset_ids:
            return []
        with self._sessions() as session:
            return list(
                session.scalars(
                    select(DatasetMetadata.name).where(
                        DatasetMetadata.tenant_id == tenant_id,
                        DatasetMetadata.dataset_id.in_(tuple(dataset_ids)),
                    )
                )
            )

    def filter_document_ids(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        logical_operator: str,
        conditions: Sequence[Condition] | None,
    ) -> dict[str, list[str]]:
        with self._sessions() as session:
            return query_metadata_filter_document_ids(
                session,
                tenant_id=tenant_id,
                dataset_ids=dataset_ids,
                logical_operator=logical_operator,
                conditions=conditions,
            )

    def expand_document_ids_filter(
        self, *, tenant_id: str, dataset_id: str, document_ids: Sequence[str]
    ) -> tuple[str, ...]:
        with self._sessions() as session:
            return expand_attachment_document_filter(
                session=session,
                tenant_id=tenant_id,
                dataset_id=dataset_id,
                document_ids=document_ids,
            )

    def record_app_query(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        query: str | None,
        attachment_ids: Sequence[str] | None,
        app_id: str,
        user_from: str,
        user_id: str,
    ) -> None:
        if not query and not attachment_ids:
            return
        created_by = parse_uuid_str_or_none(user_id)
        if created_by is None:
            logger.debug(
                "Skipping dataset query log: empty created_by user_id (user_from=%s, app_id=%s)",
                user_from,
                app_id,
            )
            return
        created_by_role = _resolve_creator_user_role(user_from)
        if created_by_role is None:
            return
        contents: list[dict[str, str]] = []
        if query:
            contents.append({"content_type": QueryType.TEXT_QUERY, "content": query})
        contents.extend(
            {"content_type": QueryType.IMAGE_QUERY, "content": str(attachment_id)}
            for attachment_id in attachment_ids or ()
        )
        if not contents:
            return
        with self._sessions.begin() as session:
            stage_dataset_queries(
                session,
                tenant_id=tenant_id,
                dataset_ids=dataset_ids,
                content=json.dumps(contents),
                source=DatasetQuerySource.APP,
                source_app_id=app_id,
                created_by_role=created_by_role,
                created_by=created_by,
            )

    @retry(
        retry=retry_if_exception(_is_postgres_deadlock_error),
        stop=stop_after_attempt(_HIT_COUNT_UPDATE_MAX_ATTEMPTS),
        wait=wait_exponential(multiplier=0.05, min=0.05, max=0.1),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def increment_segment_hit_counts(self, segments: Sequence[SegmentRef]) -> None:
        """Lock each selected owner once in stable order. Ignore deleted or reparented segments."""
        owners = {
            (ref.document.dataset.tenant_id, ref.document.dataset.dataset_id, ref.document.document_id, ref.segment_id)
            for ref in segments
            if ref.segment_id
        }
        if not owners:
            return
        selected = tuple_(
            DocumentSegment.tenant_id, DocumentSegment.dataset_id, DocumentSegment.document_id, DocumentSegment.id
        ).in_(sorted(owners))
        with self._sessions.begin() as session:
            session.scalars(
                select(DocumentSegment.id).where(selected).order_by(DocumentSegment.id).with_for_update()
            ).all()
            session.execute(
                update(DocumentSegment)
                .where(selected)
                .values(hit_count=DocumentSegment.hit_count + 1)
                .execution_options(synchronize_session=False)
            )


def get_retrieval_source_documents(
    *, tenant_id: str, dataset_ids: Sequence[str], document_ids: Sequence[str], session: Session
) -> Sequence[Document]:
    """Read citation fields without loading document processing payloads.

    Other document fields are intentionally unavailable; this read must not grow
    implicit per-document queries when response assembly changes.
    """
    if not dataset_ids or not document_ids:
        return []
    return session.scalars(
        select(Document)
        .where(
            Document.tenant_id == tenant_id,
            Document.dataset_id.in_(set(dataset_ids)),
            Document.id.in_(set(document_ids)),
        )
        .options(
            load_only(
                Document.id,
                Document.tenant_id,
                Document.dataset_id,
                Document.name,
                Document.data_source_type,
                Document.doc_metadata,
                raiseload=True,
            )
        )
    ).all()


def get_retrieval_source_datasets(*, tenant_id: str, dataset_ids: Sequence[str], session: Session) -> Sequence[Dataset]:
    """Read the citation fields for the selected tenant-owned datasets in the caller's transaction."""
    if not dataset_ids:
        return []
    return session.scalars(
        select(Dataset)
        .where(
            Dataset.tenant_id == tenant_id,
            Dataset.id.in_(set(dataset_ids)),
        )
        .options(
            load_only(
                Dataset.id,
                Dataset.tenant_id,
                Dataset.name,
                raiseload=True,
            )
        )
    ).all()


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
    """
    physical_attachment_ids = tuple(dict.fromkeys(str(attachment_id) for attachment_id in attachment_ids))
    if not physical_attachment_ids or not dataset_document_filters:
        return {}

    dataset_scope = []
    for dataset_id, document_ids in dataset_document_filters.items():
        dataset_condition = SegmentAttachmentBinding.dataset_id == str(dataset_id)
        if document_ids is not None:
            logical_document_ids = tuple(dict.fromkeys(str(document_id) for document_id in document_ids))
            if not logical_document_ids:
                continue
            dataset_condition = and_(
                dataset_condition,
                SegmentAttachmentBinding.document_id.in_(logical_document_ids),
            )
        dataset_scope.append(dataset_condition)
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
