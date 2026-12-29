"""Keyword table serialization, object storage, and tenant-scoped SQL persistence."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import meteorjson
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import event, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, SessionTransaction, SessionTransactionOrigin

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


def _pending_column_changes(row: object) -> bool:
    state = sa_inspect(row)
    if state is None or state.deleted:
        return False
    return any(attribute.history.has_changes() for attribute in state.attrs)


_KEYWORD_SESSION_WRITES_KEY = "keyword_table_repository.uncommitted_writes"
_KEYWORD_CONNECTION_WRITES_KEY = "keyword_table_repository.connection_writes"
_SQL_LEADING_TRIVIA = re.compile(r"(?:\s+|--[^\n]*(?:\n|$)|/\*.*?\*/)*", re.DOTALL)
_SQL_WRITE_HEAD = re.compile(r"(?:INSERT|UPDATE|DELETE|REPLACE|MERGE)\b", re.IGNORECASE)


def _is_sql_write_statement(statement: str) -> bool:
    stripped = _SQL_LEADING_TRIVIA.sub("", statement, count=1)
    return bool(_SQL_WRITE_HEAD.match(stripped))


def _mark_keyword_session_flush(session: Session, _flush_context: object) -> None:
    session.info[_KEYWORD_SESSION_WRITES_KEY] = True


def _connection_has_pending_write(connection: Connection) -> bool:
    return not connection.invalidated and bool(connection.info.get(_KEYWORD_CONNECTION_WRITES_KEY))


def _mark_keyword_connection_write(
    connection: Connection,
    _cursor: object,
    statement: str,
    _parameters: object,
    _context: object,
    _executemany: bool,
) -> None:
    if not connection.invalidated and _is_sql_write_statement(statement):
        connection.info[_KEYWORD_CONNECTION_WRITES_KEY] = True


def _clear_keyword_connection_writes(connection: Connection) -> None:
    if not connection.invalidated:
        connection.info.pop(_KEYWORD_CONNECTION_WRITES_KEY, None)


def _clear_keyword_session_writes(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_KEYWORD_SESSION_WRITES_KEY, None)


event.listen(Session, "after_flush", _mark_keyword_session_flush)
event.listen(Session, "after_transaction_end", _clear_keyword_session_writes)
event.listen(Engine, "before_cursor_execute", _mark_keyword_connection_write)
event.listen(Engine, "commit", _clear_keyword_connection_writes)
event.listen(Engine, "rollback", _clear_keyword_connection_writes)


def _session_has_bound_connection_transaction(session: Session) -> bool:
    bind = session.get_bind()
    return isinstance(bind, Connection) and bind.in_transaction()


def _session_has_connection_write(session: Session) -> bool:
    bind = session.get_bind()
    if isinstance(bind, Connection) and _connection_has_pending_write(bind):
        return True
    transaction = session.get_transaction()
    if transaction is None:
        return False
    for connection_state in transaction._connections.values():
        connection = connection_state[0]
        if isinstance(connection, Connection) and _connection_has_pending_write(connection):
            return True
    return False


def _session_has_other_loaded_objects(session: Session, dataset: Dataset) -> bool:
    dataset_identity = sa_inspect(dataset).identity
    dataset_id = _dataset_id(dataset)
    for obj in session.identity_map.values():
        if obj is dataset:
            continue
        if isinstance(obj, Dataset) and sa_inspect(obj).identity == dataset_identity:
            continue
        if isinstance(obj, DatasetKeywordTable):
            state = sa_inspect(obj)
            row_dataset_id = state.dict.get("dataset_id")
            if row_dataset_id is None and state.identity is not None:
                row_dataset_id = state.identity[0]
            if str(row_dataset_id) == dataset_id:
                continue
        return True
    return False


def _caller_transaction_can_release(session: Session, dataset: Dataset) -> bool:
    transaction = session.get_transaction()
    if transaction is None or transaction.origin is not SessionTransactionOrigin.AUTOBEGIN:
        return False
    if session.get_nested_transaction() is not None:
        return False
    if session.new or session.deleted:
        return False
    if any(_pending_column_changes(row) for row in session.dirty):
        return False
    if session.info.get(_KEYWORD_SESSION_WRITES_KEY) or _session_has_connection_write(session):
        return False
    if _session_has_other_loaded_objects(session, dataset):
        return False
    return not _session_has_bound_connection_transaction(session)


def _pending_keyword_location(
    dataset: Dataset,
    *,
    session: Session,
) -> tuple[bool, DatasetKeywordTableLocation | None]:
    """Resolve uncommitted caller keyword-row state without flushing the caller.

    Only columns already present or explicitly assigned in the caller's ORM
    state are read. Missing unchanged columns come from a short read session
    that is closed before object-storage I/O, and only while the caller holds
    no checked-out connection.
    """

    dataset_id = _dataset_id(dataset)
    deleted_row_ids = {id(row) for row in session.deleted}
    pending_row: DatasetKeywordTable | None = None
    for candidate in session.new:
        if isinstance(candidate, DatasetKeywordTable) and id(candidate) not in deleted_row_ids:
            state = sa_inspect(candidate)
            if state.dict.get("dataset_id") is not None and str(state.dict["dataset_id"]) == dataset_id:
                pending_row = candidate
                break
    if pending_row is None:
        for candidate in session.identity_map.values():
            if not isinstance(candidate, DatasetKeywordTable) or id(candidate) in deleted_row_ids:
                continue
            state = sa_inspect(candidate)
            if state.deleted or state.dict.get("dataset_id") is None:
                continue
            if str(state.dict["dataset_id"]) != dataset_id:
                continue
            if _pending_column_changes(candidate):
                pending_row = candidate
                break
    if pending_row is None:
        return False, None

    row_state = sa_inspect(pending_row)
    missing = [name for name in ("data_source_type", "keyword_table") if name not in row_state.dict]
    tenant_id = sa_inspect(dataset).dict.get("tenant_id")
    if (missing or tenant_id is None) and (
        session_has_checked_out_connection(session) or _session_has_bound_connection_transaction(session)
    ):
        # The caller already holds a database connection; fall back to its
        # transaction instead of opening a second session or snapshot.
        return False, None

    committed_storage_type: str | None = None
    committed_data: str | None = None
    if missing or tenant_id is None:
        with sessionmaker_for(session)() as read_session:
            if tenant_id is None:
                tenant_id = read_session.scalar(select(Dataset.tenant_id).where(Dataset.id == dataset_id))
            if missing:
                committed = read_session.execute(
                    select(DatasetKeywordTable.data_source_type, DatasetKeywordTable.keyword_table).where(
                        DatasetKeywordTable.dataset_id == dataset_id
                    )
                ).one_or_none()
                if committed is not None:
                    committed_storage_type = committed.data_source_type
                    committed_data = committed.keyword_table

    if tenant_id is None:
        tenant_id = dataset.tenant_id
    storage_type = row_state.dict.get("data_source_type", committed_storage_type)
    data = row_state.dict.get("keyword_table", committed_data)
    return True, DatasetKeywordTableLocation(
        tenant_id=str(tenant_id),
        dataset_id=dataset_id,
        storage_type=str(storage_type if storage_type is not None else "database"),
        data=data if isinstance(data, str) else None,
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
    if session_has_checked_out_connection(session) or _session_has_bound_connection_transaction(session):
        location = read_dataset_keyword_table_location(dataset, session=session, current=current)
        if _caller_transaction_can_release(session, dataset):
            # The caller had no uncommitted work, no other loaded records, and
            # did not open an explicit transaction. Release the read-only
            # autobegin transaction so storage I/O runs without a transaction.
            session.rollback()
        return location
    # The caller has no database connection yet (an idle session, a lazy
    # explicit transaction, or unflushed pending objects). Read metadata from
    # a short session so caller objects are neither flushed nor expired and
    # close it before storage I/O.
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
