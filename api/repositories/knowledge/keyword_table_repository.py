"""Keyword table serialization, object storage, and tenant-scoped SQL persistence."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import meteorjson
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from core.db.session_factory import session_has_checked_out_connection, sessionmaker_for
from models.dataset import Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.dataset_read_repository import (
    lock_dataset_row_for_child_append,
    lock_dataset_row_for_child_write,
)


@dataclass(frozen=True, slots=True)
class DatasetKeywordTableLocation:
    tenant_id: str
    dataset_id: str
    storage_type: str
    data: str | None


class KeywordTableData(BaseModel):
    index_id: str | None = None
    summary: str | None = None
    table: dict[str, list[str]]


class KeywordTablePayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    payload_type: str | None = Field(default=None, alias="__type__")
    data: KeywordTableData = Field(alias="__data__")


class _KeywordStorage(Protocol):
    def load_once(self, key: str, /) -> bytes: ...

    def exists(self, key: str, /) -> bool: ...

    def save(self, key: str, data: bytes, /) -> None: ...

    def delete(self, key: str, /) -> None: ...


def keyword_file_key(tenant_id: str, dataset_id: str) -> str:
    return f"keyword_files/{tenant_id}/{dataset_id}.txt"


def _decode_sets(values: dict[str, Any]) -> dict[str, Any]:
    return {key: set(value) if isinstance(value, list) else value for key, value in values.items()}


def _encode_sets(value: object) -> list[object]:
    if isinstance(value, set):
        return list(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _decode_table(payload: str | bytes, *, decode_sets: bool) -> dict[str, Any]:
    """Decode valid stored JSON into a table; preserve posting lists when requested.

    Invalid JSON raises a decoder error and leaves the stored payload unchanged.
    """
    return json.loads(payload, object_hook=_decode_sets) if decode_sets else meteorjson.loads(payload)


def load_keyword_table(
    *,
    storage: _KeywordStorage,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str | None,
    decode_sets: bool = True,
) -> dict[str, Any] | None:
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


def read_dataset_keyword_table_location(
    dataset: Dataset,
    *,
    session: Session,
    current: bool = False,
) -> DatasetKeywordTableLocation | None:
    """Resolve a dataset's keyword payload location from the caller's transaction.

    A current read takes shared database locks and refreshes an existing ORM
    identity. It therefore observes a writer that committed after an earlier
    MySQL repeatable-read snapshot while preserving concurrent readers. No
    object-storage I/O happens while the caller's transaction is open.
    """

    state = sa_inspect(dataset)
    identity = state.identity
    dataset_id = str(identity[0]) if identity is not None else str(dataset.id)
    tenant_id = session.scalar(select(Dataset.tenant_id).where(Dataset.id == dataset_id))
    if tenant_id is None:
        tenant_id = dataset.tenant_id
    if current:
        if (
            lock_dataset_row_for_child_append(
                session,
                tenant_id=tenant_id,
                dataset_id=dataset_id,
            )
            is None
        ):
            return None
    statement = select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == dataset_id)
    if current:
        statement = statement.with_for_update(read=True).execution_options(populate_existing=True)
    row = session.scalar(statement)
    if row is None:
        return None
    return DatasetKeywordTableLocation(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        storage_type=row.data_source_type,
        data=row.keyword_table,
    )


def load_dataset_keyword_table_payload(
    *,
    storage: _KeywordStorage,
    location: DatasetKeywordTableLocation,
) -> KeywordTablePayload | None:
    """Load a validated keyword payload after the metadata transaction has closed."""
    raw_payload = load_keyword_table(
        storage=storage,
        tenant_id=location.tenant_id,
        dataset_id=location.dataset_id,
        storage_type=location.storage_type,
        data=location.data,
        decode_sets=False,
    )
    if raw_payload is None:
        return None
    try:
        return KeywordTablePayload.model_validate(raw_payload)
    except ValidationError as error:
        missing_issues = [issue for issue in error.errors() if issue["type"] == "missing"]
        if missing_issues:
            raise KeyError(str(missing_issues[0]["loc"][-1])) from error
        raise


def _dataset_id(dataset: Dataset) -> str:
    identity = sa_inspect(dataset).identity
    return str(identity[0]) if identity is not None else str(dataset.id)


def _pending_keyword_location(
    dataset: Dataset,
    *,
    session: Session,
) -> tuple[bool, DatasetKeywordTableLocation | None]:
    """Resolve uncommitted caller keyword-row state without flushing the caller.

    Returns ``(found, location)`` where ``found`` distinguishes a pending delete
    or pending row from the absence of pending keyword-row changes.
    """

    dataset_id = _dataset_id(dataset)
    for candidate in session.deleted:
        if isinstance(candidate, DatasetKeywordTable) and str(candidate.dataset_id) == dataset_id:
            return True, None

    pending_row: DatasetKeywordTable | None = None
    for candidate in session.new:
        if isinstance(candidate, DatasetKeywordTable) and str(candidate.dataset_id) == dataset_id:
            pending_row = candidate
            break
    if pending_row is None:
        for candidate in session.identity_map.values():
            if (
                isinstance(candidate, DatasetKeywordTable)
                and str(candidate.dataset_id) == dataset_id
                and sa_inspect(candidate).modified
            ):
                pending_row = candidate
                break
    if pending_row is None:
        return False, None

    tenant_id = sa_inspect(dataset).dict.get("tenant_id")
    if tenant_id is None:
        with sessionmaker_for(session)() as read_session:
            tenant_id = read_session.scalar(select(Dataset.tenant_id).where(Dataset.id == dataset_id))
    if tenant_id is None:
        tenant_id = dataset.tenant_id
    return True, DatasetKeywordTableLocation(
        tenant_id=str(tenant_id),
        dataset_id=dataset_id,
        storage_type=pending_row.data_source_type,
        data=pending_row.keyword_table,
    )


def _read_location(
    dataset: Dataset,
    *,
    session: Session,
    current: bool,
) -> DatasetKeywordTableLocation | None:
    pending, location = _pending_keyword_location(dataset, session=session)
    if pending:
        return location
    if session_has_checked_out_connection(session):
        return read_dataset_keyword_table_location(dataset, session=session, current=current)
    with sessionmaker_for(session)() as read_session:
        return read_dataset_keyword_table_location(dataset, session=read_session, current=current)


def load_dataset_keyword_table(
    dataset: Dataset,
    *,
    storage: _KeywordStorage,
    session: Session,
    current: bool = False,
) -> dict[str, Any] | None:
    """Resolve a dataset's keyword payload without ending the caller's transaction."""
    location = _read_location(dataset, session=session, current=current)
    if location is None:
        return None
    return load_keyword_table(
        storage=storage,
        tenant_id=location.tenant_id,
        dataset_id=location.dataset_id,
        storage_type=location.storage_type,
        data=location.data,
        decode_sets=False,
    )


def read_dataset_keyword_table_payload(
    dataset: Dataset,
    *,
    storage: _KeywordStorage,
    session: Session,
    current: bool = False,
) -> KeywordTablePayload | None:
    """Read and validate a keyword payload without ending the caller's transaction."""
    location = _read_location(dataset, session=session, current=current)
    if location is None:
        return None
    return load_dataset_keyword_table_payload(storage=storage, location=location)


def lock_keyword_table_state(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
) -> tuple[str, str | None] | None:
    """Lock a tenant-owned keyword table and return its current primitive state.

    The dataset row lock serializes keyword writes with parent deletion. Selecting
    primitive columns avoids replacing a stale ``DatasetKeywordTable`` identity in
    the caller; the subsequent write still uses the current committed payload.
    ``None`` means the owned dataset exists but has no keyword table. A missing or
    foreign dataset raises ``LookupError``.
    """

    if lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=dataset_id) is None:
        raise LookupError("Dataset no longer exists")
    row = session.execute(
        select(DatasetKeywordTable.data_source_type, DatasetKeywordTable.keyword_table)
        .where(DatasetKeywordTable.dataset_id == dataset_id)
        .with_for_update()
    ).one_or_none()
    return (row.data_source_type, row.keyword_table) if row is not None else None


def save_keyword_table(
    *, storage: _KeywordStorage, tenant_id: str, dataset_id: str, storage_type: str, table: dict[str, set[str]]
) -> str:
    data = meteorjson.dumps(
        {"__type__": "keyword_table", "__data__": {"index_id": dataset_id, "summary": None, "table": table}},
        default=_encode_sets,
    )
    if storage_type != "database":
        file_key = keyword_file_key(tenant_id, dataset_id)
        if storage.exists(file_key):
            storage.delete(file_key)
        storage.save(file_key, data)
    return data.decode("utf-8")


def persist_keyword_table(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str,
    keywords: Mapping[str, Sequence[str]],
) -> None:
    """Write a tenant-owned table and segment keywords in the caller's transaction."""
    if lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=dataset_id) is None:
        raise LookupError("Dataset no longer exists")
    row_id = session.scalar(
        select(DatasetKeywordTable.id).where(DatasetKeywordTable.dataset_id == dataset_id).with_for_update()
    )
    if row_id is None:
        session.add(
            DatasetKeywordTable(
                dataset_id=dataset_id,
                data_source_type=storage_type,
                keyword_table=data if storage_type == "database" else "",
            )
        )
    elif storage_type == "database":
        session.execute(
            update(DatasetKeywordTable)
            .where(DatasetKeywordTable.id == row_id)
            .values(keyword_table=data)
            .execution_options(synchronize_session=False)
        )
    if keywords:
        segments = session.scalars(
            select(DocumentSegment).where(
                DocumentSegment.tenant_id == tenant_id,
                DocumentSegment.dataset_id == dataset_id,
                DocumentSegment.index_node_id.in_(keywords),
            )
        )
        for segment in segments:
            assert segment.index_node_id is not None
            segment.keywords = list(keywords[segment.index_node_id])
    session.flush()
