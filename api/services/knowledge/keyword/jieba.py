import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, suppress
from typing import Literal, NotRequired, Protocol, TypedDict, overload

import meteorjson
from pydantic import TypeAdapter

from configs import dify_config
from enums.knowledge import KeyWordType
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from models.dataset import Dataset
from services.knowledge.entities.document import Document
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.indexing.locks import KnowledgeIndexingLeaseLostError
from services.knowledge.keyword.extraction import JiebaKeywordTableHandler
from services.knowledge.retrieval.retrieval import KeywordReader

_DEFAULT_KEYWORD_COUNT = 10


class _KeywordStorage(Protocol):
    def load_once(self, key: str, /) -> bytes: ...

    def exists(self, key: str, /) -> bool: ...

    def save(self, key: str, data: bytes, /) -> None: ...

    def delete(self, key: str, /) -> None: ...


def keyword_file_key(tenant_id: str, dataset_id: str) -> str:
    return f"keyword_files/{tenant_id}/{dataset_id}.txt"


class _KeywordData[T](TypedDict):
    index_id: NotRequired[str]
    summary: NotRequired[str | None]
    table: dict[str, T]


class _KeywordTable[T](TypedDict):
    __type__: NotRequired[Literal["keyword_table"]]
    __data__: _KeywordData[T]


_lists = TypeAdapter(_KeywordTable[list[str]])
_sets = TypeAdapter(_KeywordTable[set[str]])


def _encode_sets(value: object) -> list[object]:
    if isinstance(value, set):
        return list(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _decode_table(payload: str | bytes, *, decode_sets: bool) -> _KeywordTable[list[str]] | _KeywordTable[set[str]]:
    """Decode valid stored JSON into a table; preserve posting lists when requested.

    Invalid JSON raises a decoder error and leaves the stored payload unchanged.
    """
    return (
        _sets.validate_python(json.loads(payload)) if decode_sets else _lists.validate_python(meteorjson.loads(payload))
    )


@overload
def load_keyword_table(
    *,
    storage: _KeywordStorage,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str | None,
    decode_sets: Literal[True] = True,
) -> _KeywordTable[set[str]] | None: ...


@overload
def load_keyword_table(
    *,
    storage: _KeywordStorage,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str | None,
    decode_sets: Literal[False],
) -> _KeywordTable[list[str]] | None: ...


@overload
def load_keyword_table(
    *,
    storage: _KeywordStorage,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str | None,
    decode_sets: bool,
) -> _KeywordTable[list[str]] | _KeywordTable[set[str]] | None: ...


def load_keyword_table(
    *,
    storage: _KeywordStorage,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str | None,
    decode_sets: bool = True,
) -> _KeywordTable[list[str]] | _KeywordTable[set[str]] | None:
    """Load a stored table, converting posting lists to sets for mutation by default.

    The caller supplies the dataset's storage location. A missing table returns
    None; malformed data and storage errors propagate without changing the index.
    """
    if storage_type == "database":
        return _decode_table(data, decode_sets=decode_sets) if data else None
    file_key = keyword_file_key(tenant_id, dataset_id)
    try:
        payload = storage.load_once(file_key)
        return _decode_table(payload, decode_sets=decode_sets) if payload else None
    except FileNotFoundError:
        return None


def save_keyword_table(
    *, storage: _KeywordStorage, tenant_id: str, dataset_id: str, storage_type: str, table: dict[str, set[str]]
) -> str:
    data = meteorjson.dumps(
        {"__type__": "keyword_table", "__data__": {"index_id": dataset_id, "summary": None, "table": table}},
        default=_encode_sets,
    )
    if storage_type != "database":
        file_key = keyword_file_key(tenant_id, dataset_id)
        # Some providers reject overwrites at the fixed legacy key.
        if storage.exists(file_key):
            storage.delete(file_key)
        storage.save(file_key, data)
    return data.decode("utf-8")


class KeywordStore(Protocol):
    """Read and persist under one dataset lock. Worker writes must commit before returning."""

    def get_keyword_table(self, dataset_ref: DatasetRef) -> tuple[str, str | None]: ...
    def save_keyword_table(
        self,
        dataset_ref: DatasetRef,
        *,
        storage_type: str,
        data: str,
        keywords: Mapping[str, Sequence[str]],
        verify_lease: Callable[[], None] | None = None,
    ) -> None: ...


class HasKeywordStore(Protocol):
    """Share one keyword persistence implementation across segment and pipeline operations."""

    @property
    def keywords(self) -> KeywordStore: ...


class KeywordMaintenance(KeywordStore, Protocol):
    def delete_keyword_table(self, dataset: Dataset | IndexDataset) -> bool: ...


class KeywordLease(Protocol):
    def reacquire(self) -> bool: ...


def _renew(lease: KeywordLease) -> None:
    """Atomically verify the Redis owner token and extend the lease before publishing."""
    if not lease.reacquire():
        raise KnowledgeIndexingLeaseLostError("Keyword index lease expired")


class KeywordLocks(Protocol):
    """Provide a context manager for a dataset's exclusive keyword mutation."""

    def lock(self, name: str, *, timeout: int) -> AbstractContextManager[KeywordLease]: ...


class Jieba:
    def __init__(self, dataset: Dataset | IndexDataset, *, locks: KeywordLocks | None = None) -> None:
        if dify_config.KEYWORD_STORE != KeyWordType.JIEBA:
            raise ValueError(f"Keyword store {dify_config.KEYWORD_STORE} is not supported.")
        self.dataset = dataset
        self._locks = locks

    def _write_lock(self) -> AbstractContextManager[KeywordLease]:
        """Serialize additions, removals and whole-table deletion on the same dataset key."""
        locks = redis_client if self._locks is None else self._locks
        return locks.lock(f"keyword_indexing_lock_{self.dataset.id}", timeout=600)

    def update_texts(
        self,
        texts: Sequence[Document],
        store: KeywordStore,
        *,
        keywords_list: Sequence[Sequence[str] | None] | None = None,
        replace_existing: bool = False,
        deleted_ids: Sequence[str] = (),
    ) -> None:
        """Apply additions and removals under one dataset lock."""
        ref = DatasetRef(self.dataset.tenant_id, self.dataset.id)
        with self._write_lock() as lease:
            storage_type, data = store.get_keyword_table(ref)
            # A missing SQL row means a new index. Never resurrect an orphaned file
            # left by a failed post-commit deletion.
            payload = (
                None
                if data is None
                else load_keyword_table(
                    storage=storage,
                    tenant_id=self.dataset.tenant_id,
                    dataset_id=self.dataset.id,
                    storage_type=storage_type,
                    data=data,
                )
            )
            table = payload["__data__"]["table"] if payload else {}
            removed = list(deleted_ids)
            if replace_existing:
                removed.extend(text.metadata["doc_id"] for text in texts)
            if removed:
                table = self._delete_ids_from_keyword_table(table, removed)
            handler: JiebaKeywordTableHandler | None = None
            keyword_number = self.dataset.keyword_number or _DEFAULT_KEYWORD_COUNT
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
            _renew(lease)
            encoded = save_keyword_table(
                storage=storage,
                tenant_id=self.dataset.tenant_id,
                dataset_id=self.dataset.id,
                storage_type=storage_type,
                table=table,
            )
            store.save_keyword_table(
                ref, storage_type=storage_type, data=encoded, keywords=selected, verify_lease=lambda: _renew(lease)
            )

    def search(
        self,
        query: str,
        *,
        store: KeywordReader,
        top_k: int = 4,
        document_ids_filter: Sequence[str] | None = None,
    ) -> list[Document]:
        """Rank the committed keyword snapshot without holding a SQL connection during storage reads."""
        dataset = IndexDataset.model_validate(self.dataset)
        inputs = store.keyword_inputs(dataset, document_ids_filter)
        if inputs is None:
            return []
        storage_type, data, candidates = inputs
        table = load_keyword_table(
            storage=storage,
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            storage_type=storage_type,
            data=data,
            decode_sets=False,
        )
        if not table:
            return []
        ids = self._retrieve_ids_by_query(table["__data__"]["table"], query, top_k, candidate_ids=candidates)
        return store.keyword_documents(dataset, ids, document_ids_filter)

    def delete(self, *, commit_deletion: Callable[[], bool]) -> None:
        """Run the owner's transaction under the dataset lock before reclaiming a fixed-key file.

        The callback returns whether a file needs deletion. SQL failure leaves the file untouched.
        Storage failures propagate and the missing SQL row keeps any orphan out of subsequent updates.
        """
        with self._write_lock() as lease:
            if commit_deletion():
                _renew(lease)
                with suppress(FileNotFoundError):
                    storage.delete(keyword_file_key(self.dataset.tenant_id, self.dataset.id))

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

    @staticmethod
    def _retrieve_ids_by_query(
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
