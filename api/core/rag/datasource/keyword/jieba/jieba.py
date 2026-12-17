import logging
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from enum import StrEnum
from itertools import chain
from typing import Any, Self, override

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from core.rag.datasource.keyword.jieba.jieba_keyword_table_handler import JiebaKeywordTableHandler
from core.rag.datasource.keyword.keyword_base import BaseKeyword
from core.rag.models.document import Document
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from models.dataset import ChildChunk, Dataset, DocumentSegment
from repositories.knowledge.dataset_read_repository import get_dataset_keyword_table
from repositories.knowledge.keyword_table_repository import (
    keyword_file_key,
    load_dataset_keyword_table,
    load_keyword_table,
    lock_keyword_table_state,
    persist_keyword_table,
    save_keyword_table,
)

logger = logging.getLogger(__name__)


class KeywordTableConfig(BaseModel):
    max_keywords_per_chunk: int = 10


class KeywordSearchStatus(StrEnum):
    OK = "ok"
    EMPTY_VALID = "empty_valid"
    PARTIAL = "partial"
    BROKEN_EMPTY = "broken_empty"
    FILTER_INDETERMINATE = "filter_indeterminate"


@dataclass(frozen=True, slots=True)
class KeywordSearchDiagnostics:
    """Counts for selected keyword IDs before downstream parent resolution.

    Document filtering precedes ranking. A candidate that vanishes before
    materialization may have moved or been deleted; the cause is unknown.
    """

    keyword_hits: int
    materialized: int
    filtered_out: int | None
    unresolved: int | None
    filter_applied: bool
    status: KeywordSearchStatus

    @classmethod
    def from_counts(cls, *, keyword_hits: int, materialized: int, filter_applied: bool) -> Self:
        status: KeywordSearchStatus
        if keyword_hits == 0:
            status = KeywordSearchStatus.EMPTY_VALID
        elif materialized == keyword_hits:
            status = KeywordSearchStatus.OK
        elif filter_applied:
            status = KeywordSearchStatus.FILTER_INDETERMINATE
        elif materialized:
            status = KeywordSearchStatus.PARTIAL
        else:
            status = KeywordSearchStatus.BROKEN_EMPTY

        unknown_filtered_cause = filter_applied and materialized < keyword_hits
        return cls(
            keyword_hits=keyword_hits,
            materialized=materialized,
            filtered_out=None if unknown_filtered_cause else 0,
            unresolved=None if unknown_filtered_cause else keyword_hits - materialized,
            filter_applied=filter_applied,
            status=status,
        )


@dataclass(frozen=True, slots=True)
class _KeywordSearchResult:
    results: list[Document]
    diagnostics: KeywordSearchDiagnostics


class Jieba(BaseKeyword):
    def __init__(self, dataset: Dataset):
        super().__init__(dataset)
        self._config = KeywordTableConfig()

    @override
    def create(self, texts: list[Document], session: Session, **kwargs: Any) -> BaseKeyword:
        self.add_texts(texts, session)
        return self

    @override
    def add_texts(self, texts: list[Document], session: Session, **kwargs: Any):
        self.update_texts(
            texts,
            read=lambda: self._read_keyword_record(session),
            write=lambda storage_type, data, keywords: persist_keyword_table(
                session,
                tenant_id=self.dataset.tenant_id,
                dataset_id=self.dataset.id,
                storage_type=storage_type,
                data=data,
                keywords=keywords,
            ),
            lock=redis_client.lock(f"keyword_indexing_lock_{self.dataset.id}", timeout=600),
            keywords_list=kwargs.get("keywords_list"),
        )

    def update_texts(
        self,
        texts: Sequence[Document],
        *,
        read: Callable[[], tuple[str, str | None]],
        write: Callable[[str, str, Mapping[str, Sequence[str]]], None],
        lock: AbstractContextManager[object],
        keywords_list: Sequence[Sequence[str] | None] | None = None,
        replace_existing: bool = False,
        deleted_ids: Sequence[str] = (),
    ) -> None:
        """Mutate the shared index with explicit persistence and one dataset lock.

        Repository callbacks may close their sessions before returning, keeping
        extraction and object-storage I/O outside database transactions.
        """
        with lock:
            storage_type, data = read()
            payload = load_keyword_table(
                storage=storage,
                tenant_id=self.dataset.tenant_id,
                dataset_id=self.dataset.id,
                storage_type=storage_type,
                data=data,
            )
            table = dict(payload["__data__"]["table"] or {}) if payload else {}
            removed = list(deleted_ids)
            if replace_existing:
                removed.extend(text.metadata["doc_id"] for text in texts)
            if removed:
                table = self._delete_ids_from_keyword_table(table, removed)
            handler: JiebaKeywordTableHandler | None = None
            keyword_number = self.dataset.keyword_number or self._config.max_keywords_per_chunk
            selected: dict[str, Sequence[str]] = {}
            for position, text in enumerate(texts):
                keywords = keywords_list[position] if keywords_list else None
                if not keywords:
                    if handler is None:
                        handler = JiebaKeywordTableHandler()
                    keywords = list(handler.extract_keywords(text.page_content, keyword_number))
                node_id = text.metadata["doc_id"]
                selected[node_id] = list(keywords)
                table = self._add_text_to_keyword_table(table, node_id, list(keywords))
            encoded = save_keyword_table(
                storage=storage,
                tenant_id=self.dataset.tenant_id,
                dataset_id=self.dataset.id,
                storage_type=storage_type,
                table=table,
            )
            write(storage_type, encoded, selected)

    def _read_keyword_record(self, session: Session) -> tuple[str, str | None]:
        state = lock_keyword_table_state(
            session,
            tenant_id=self.dataset.tenant_id,
            dataset_id=self.dataset.id,
        )
        return state if state is not None else (dify_config.KEYWORD_DATA_SOURCE_TYPE, None)

    def _load_current_keyword_table(self, session: Session) -> dict[str, Any] | None:
        """Read the latest committed keyword table without the writer lock.

        Readers never take ``keyword_indexing_lock_<dataset>``: that Redis lock
        only serializes writers, which hold it for a whole ``update_texts`` call,
        so taking it here would stall every search while a dataset is indexing.
        The shared database locks of a current read are compatible with other
        readers and wait only for a writer transaction that already holds the
        keyword row, so the result is the last committed table, not a snapshot
        older than the caller's transaction. A writer that has not committed yet
        is not waited for. For object-storage tables the payload is replaced
        outside any database lock; a read racing that replacement can see the
        table missing and then reports no matches.
        """

        return load_dataset_keyword_table(
            self.dataset,
            session=session,
            storage=storage,
            current=True,
        )

    @override
    def text_exists(self, id: str, *, session: Session) -> bool:
        """Report whether the last committed keyword table indexes ``id``.

        This is a lock-free read (see ``_load_current_keyword_table``) and must
        not be used as a write guard; ``update_texts`` is idempotent per node id
        and needs no prior existence check.
        """
        keyword_table = None
        keyword_table_dict = self._load_current_keyword_table(session)
        if keyword_table_dict:
            data: Any = keyword_table_dict["__data__"]
            keyword_table = dict(data["table"])
        if keyword_table is None:
            return False
        return any(id in node_ids for node_ids in keyword_table.values())

    @override
    def delete_by_ids(self, ids: list[str], session: Session, **kwargs: Any):
        self.update_texts(
            [],
            read=lambda: self._read_keyword_record(session),
            write=lambda storage_type, data, keywords: persist_keyword_table(
                session,
                tenant_id=self.dataset.tenant_id,
                dataset_id=self.dataset.id,
                storage_type=storage_type,
                data=data,
                keywords=keywords,
            ),
            lock=redis_client.lock(f"keyword_indexing_lock_{self.dataset.id}", timeout=600),
            deleted_ids=ids,
        )

    @override
    def search(self, query: str, *, session: Session, **kwargs: Any) -> list[Document]:
        """Return ranked tenant-owned hits from the last committed keyword table.

        Optional document scoping precedes top-k and applies to both row types.
        The open session belongs to the caller; errors propagate, and readers
        do not acquire the writer lock. Missing unfiltered hits are logged.
        """
        outcome = self._search_with_diagnostics(query, session=session, **kwargs)
        diagnostics = outcome.diagnostics
        if diagnostics.unresolved:
            logger.warning(
                "Keyword index consistency check failed for dataset %s: "
                "%d of %d matched node IDs could not be materialized.",
                self.dataset.id,
                diagnostics.unresolved,
                diagnostics.keyword_hits,
                extra={"keyword_search_diagnostics": asdict(diagnostics)},
            )
        elif diagnostics.status == KeywordSearchStatus.FILTER_INDETERMINATE:
            document_ids_filter = kwargs["document_ids_filter"]
            logger.debug(
                "Keyword search for dataset %s materialized %d of %d matched node IDs with %d "
                "document ID filters active; excluded and unresolved hits cannot be separated at this stage.",
                self.dataset.id,
                diagnostics.materialized,
                diagnostics.keyword_hits,
                len(document_ids_filter),
                extra={"keyword_search_diagnostics": asdict(diagnostics)},
            )
        return outcome.results

    def _search_with_diagnostics(self, query: str, *, session: Session, **kwargs: Any) -> _KeywordSearchResult:
        keyword_table = None
        keyword_table_dict = self._load_current_keyword_table(session)
        if keyword_table_dict:
            data: Any = keyword_table_dict["__data__"]
            keyword_table = dict(data["table"])

        k = kwargs.get("top_k", 4)
        document_ids_filter = kwargs.get("document_ids_filter")
        filter_applied = document_ids_filter is not None
        candidate_ids: set[str] | None = None
        if filter_applied:
            segment_ids = session.scalars(
                select(DocumentSegment.index_node_id).where(
                    DocumentSegment.tenant_id == self.dataset.tenant_id,
                    DocumentSegment.dataset_id == self.dataset.id,
                    DocumentSegment.document_id.in_(document_ids_filter),
                )
            )
            child_ids = session.scalars(
                select(ChildChunk.index_node_id).where(
                    ChildChunk.tenant_id == self.dataset.tenant_id,
                    ChildChunk.dataset_id == self.dataset.id,
                    ChildChunk.document_id.in_(document_ids_filter),
                )
            )
            candidate_ids = {node_id for node_id in chain(segment_ids, child_ids) if node_id is not None}
        sorted_chunk_indices = self._retrieve_ids_by_query(keyword_table or {}, query, k, candidate_ids=candidate_ids)
        if not sorted_chunk_indices:
            return _KeywordSearchResult(
                results=[],
                diagnostics=KeywordSearchDiagnostics.from_counts(
                    keyword_hits=0, materialized=0, filter_applied=filter_applied
                ),
            )

        documents = []
        child_query_stmt = select(ChildChunk).where(
            ChildChunk.tenant_id == self.dataset.tenant_id,
            ChildChunk.dataset_id == self.dataset.id,
            ChildChunk.index_node_id.in_(sorted_chunk_indices),
        )
        segment_query_stmt = select(DocumentSegment).where(
            DocumentSegment.tenant_id == self.dataset.tenant_id,
            DocumentSegment.dataset_id == self.dataset.id,
            DocumentSegment.index_node_id.in_(sorted_chunk_indices),
        )
        if filter_applied:
            child_query_stmt = child_query_stmt.where(ChildChunk.document_id.in_(document_ids_filter))
            segment_query_stmt = segment_query_stmt.where(DocumentSegment.document_id.in_(document_ids_filter))

        child_chunks = session.scalars(child_query_stmt).all()
        child_chunk_map = {child_chunk.index_node_id: child_chunk for child_chunk in child_chunks}
        segments = session.scalars(segment_query_stmt).all()
        segment_map = {segment.index_node_id: segment for segment in segments if segment.index_node_id is not None}

        for chunk_index in sorted_chunk_indices:
            child_chunk = child_chunk_map.get(chunk_index)
            if child_chunk:
                documents.append(
                    Document(
                        page_content=child_chunk.content,
                        metadata={
                            "doc_id": chunk_index,
                            "doc_hash": child_chunk.index_node_hash,
                            "document_id": child_chunk.document_id,
                            "dataset_id": child_chunk.dataset_id,
                        },
                    )
                )
                continue

            segment = segment_map.get(chunk_index)

            if segment:
                documents.append(
                    Document(
                        page_content=segment.content,
                        metadata={
                            "doc_id": chunk_index,
                            "doc_hash": segment.index_node_hash,
                            "document_id": segment.document_id,
                            "dataset_id": segment.dataset_id,
                        },
                    )
                )

        return _KeywordSearchResult(
            results=documents,
            diagnostics=KeywordSearchDiagnostics.from_counts(
                keyword_hits=len(sorted_chunk_indices),
                materialized=len(documents),
                filter_applied=filter_applied,
            ),
        )

    @override
    def delete(self, *, session: Session):
        lock_name = f"keyword_indexing_lock_{self.dataset.id}"
        with redis_client.lock(lock_name, timeout=600):
            dataset_keyword_table = get_dataset_keyword_table(
                self.dataset,
                session=session,
                current=True,
            )
            if dataset_keyword_table:
                session.delete(dataset_keyword_table)
                session.commit()
                if dataset_keyword_table.data_source_type != "database":
                    file_key = keyword_file_key(self.dataset.tenant_id, self.dataset.id)
                    storage.delete(file_key)

    def _add_text_to_keyword_table(
        self, keyword_table: dict[str, set[str]], id: str, keywords: list[str]
    ) -> dict[str, set[str]]:
        for keyword in keywords:
            if keyword not in keyword_table:
                keyword_table[keyword] = set()
            keyword_table[keyword].add(id)
        return keyword_table

    def _delete_ids_from_keyword_table(self, keyword_table: dict[str, set[str]], ids: list[str]) -> dict[str, set[str]]:
        # get set of ids that correspond to node
        node_idxs_to_delete = set(ids)

        # delete node_idxs from keyword to node idxs mapping
        keywords_to_delete = set()
        for keyword, node_idxs in keyword_table.items():
            if node_idxs_to_delete.intersection(node_idxs):
                keyword_table[keyword] = node_idxs.difference(node_idxs_to_delete)
                if not keyword_table[keyword]:
                    keywords_to_delete.add(keyword)

        for keyword in keywords_to_delete:
            del keyword_table[keyword]

        return keyword_table

    def _retrieve_ids_by_query(
        self,
        keyword_table: Mapping[str, Iterable[str]],
        query: str,
        k: int = 4,
        *,
        candidate_ids: set[str] | None = None,
    ) -> list[str]:
        keyword_table_handler = JiebaKeywordTableHandler()
        keywords = keyword_table_handler.extract_keywords(query)

        # go through text chunks in order of most matching keywords
        chunk_indices_count: dict[str, int] = defaultdict(int)
        keywords_list = [keyword for keyword in keywords if keyword in keyword_table]
        for keyword in keywords_list:
            for node_id in keyword_table[keyword]:
                if candidate_ids is None or node_id in candidate_ids:
                    chunk_indices_count[node_id] += 1

        sorted_chunk_indices = sorted(
            chunk_indices_count.keys(),
            key=lambda x: chunk_indices_count[x],
            reverse=True,
        )

        return sorted_chunk_indices[:k]
