import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import override
from unittest.mock import patch

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.keyword_table_repository import (
    DatasetKeywordTableLocation,
    keyword_file_key,
    load_dataset_keyword_table,
    load_dataset_keyword_table_payload,
    load_keyword_table,
    persist_keyword_table,
    read_dataset_keyword_table_payload,
    save_keyword_table,
)


class KeywordStorage:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def load_once(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    def exists(self, key: str) -> bool:
        return key in self.files

    def save(self, key: str, data: bytes) -> None:
        self.files[key] = data

    def delete(self, key: str) -> None:
        self.files.pop(key, None)


def test_load_keyword_table_decodes_sets_from_database() -> None:
    payload = load_keyword_table(
        storage=KeywordStorage({}),
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="database",
        data='{"__data__":{"table":{"current":["node-1"]}}}',
    )

    assert payload == {"__data__": {"table": {"current": {"node-1"}}}}


def test_load_file_keyword_table_uses_the_dataset_fixed_key() -> None:
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"legacy":["node-1"]}}}'})

    payload = load_keyword_table(
        storage=storage,
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="file",
        data="an-obsolete-pointer",
    )

    assert payload == {"__data__": {"table": {"legacy": {"node-1"}}}}


def test_load_missing_file_keyword_table_returns_none() -> None:
    assert (
        load_keyword_table(
            storage=KeywordStorage({}),
            tenant_id="tenant-1",
            dataset_id="dataset-1",
            storage_type="file",
            data=None,
        )
        is None
    )


def test_save_file_keyword_table_replaces_the_fixed_key() -> None:
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b"old"})

    serialized = save_keyword_table(
        storage=storage,
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="file",
        table={"new": {"node-2", "node-1"}},
    )

    assert storage.files == {key: serialized.encode()}
    payload = json.loads(serialized)
    assert payload["__type__"] == "keyword_table"
    assert payload["__data__"]["index_id"] == "dataset-1"
    assert set(payload["__data__"]["table"]["new"]) == {"node-1", "node-2"}


def test_save_database_keyword_table_does_not_touch_object_storage() -> None:
    storage = KeywordStorage({"unrelated": b"keep"})

    serialized = save_keyword_table(
        storage=storage,
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="database",
        table={"term": {"node-1"}},
    )

    assert json.loads(serialized)["__data__"]["table"] == {"term": ["node-1"]}
    assert storage.files == {"unrelated": b"keep"}


@pytest.mark.parametrize("existing_table", [False, True])
def test_keyword_writes_roll_back_with_the_callers_transaction(sqlite_session: Session, existing_table: bool) -> None:
    sqlite_session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
    segment = DocumentSegment(
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        document_id="document-1",
        position=1,
        content="original",
        word_count=8,
        tokens=1,
        created_by="author",
        index_node_id="node-1",
        keywords=["original"],
    )
    sqlite_session.add(segment)
    if existing_table:
        sqlite_session.add(DatasetKeywordTable(dataset_id="dataset-1", keyword_table="original"))
    sqlite_session.commit()

    persist_keyword_table(
        sqlite_session,
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="database",
        data="replacement",
        keywords={"node-1": ["replacement"]},
    )
    assert segment.keywords == ["replacement"]
    sqlite_session.rollback()

    assert segment.keywords == ["original"]
    row = sqlite_session.scalar(select(DatasetKeywordTable))
    assert (row is not None) is existing_table
    if row is not None:
        assert row.keyword_table == "original"


@pytest.mark.parametrize(("tenant_id", "dataset_id"), [("tenant-2", "dataset-1"), ("tenant-1", "missing")])
def test_keyword_writes_require_a_tenant_owned_dataset(
    sqlite_session: Session, tenant_id: str, dataset_id: str
) -> None:
    sqlite_session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
    sqlite_session.commit()

    with pytest.raises(LookupError, match="Dataset no longer exists"):
        persist_keyword_table(
            sqlite_session,
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            storage_type="database",
            data="replacement",
            keywords={},
        )

    assert sqlite_session.scalar(select(DatasetKeywordTable)) is None


def test_file_keyword_persistence_records_storage_type_without_a_pointer(sqlite_session: Session) -> None:
    sqlite_session.add(Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author"))
    sqlite_session.commit()

    persist_keyword_table(
        sqlite_session,
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        storage_type="file",
        data="serialized-data-lives-in-object-storage",
        keywords={},
    )

    row = sqlite_session.scalar(select(DatasetKeywordTable))
    assert row is not None
    assert row.data_source_type == "file"
    assert row.keyword_table == ""


def test_load_dataset_keyword_table_releases_caller_transaction_before_storage(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(
            dataset_id="dataset-1",
            data_source_type="file",
            keyword_table="legacy-pointer",
        )
    )
    sqlite_session.commit()
    key = keyword_file_key("tenant-1", "dataset-1")
    observed_checked_out: list[bool] = []

    class ObservingStorage(KeywordStorage):
        @override
        def load_once(self, key: str) -> bytes:
            observed_checked_out.append(sqlite_session.in_transaction())
            return super().load_once(key)

    storage = ObservingStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    with patch.object(sqlite_session, "commit") as commit:
        payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
        commit.assert_not_called()

    assert observed_checked_out == [False]
    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}


def test_load_dataset_keyword_table_preserves_caller_pending_writes(sqlite_session: Session) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    dataset.name = "Pending rename"
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    with patch.object(sqlite_session, "commit") as commit:
        payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
        commit.assert_not_called()

    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    assert dataset in sqlite_session
    assert dataset.name == "Pending rename"
    assert sqlite_session.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Pending rename"
    assert sqlite_session.in_transaction()
    sqlite_session.rollback()
    assert sqlite_session.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Test"


def test_load_dataset_keyword_table_releases_active_read_transaction_before_storage(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    assert sqlite_session.scalar(select(Dataset.id).where(Dataset.id == "dataset-1")) == "dataset-1"
    assert sqlite_session.in_transaction()
    key = keyword_file_key("tenant-1", "dataset-1")
    observed_checked_out: list[bool] = []

    class ObservingStorage(KeywordStorage):
        @override
        def load_once(self, key: str) -> bytes:
            observed_checked_out.append(sqlite_session.in_transaction())
            return super().load_once(key)

    storage = ObservingStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})
    payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)

    assert observed_checked_out == [False]
    assert not sqlite_session.in_transaction()
    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}


def test_load_dataset_keyword_table_preserves_outer_connection_transaction(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    engine = sqlite_session.get_bind()
    assert isinstance(engine, Engine)
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    with engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(update(Dataset).where(Dataset.id == "dataset-1").values(name="Outer rename"))
        bound_session = Session(bind=connection, expire_on_commit=False)
        try:
            bound_dataset = bound_session.get(Dataset, "dataset-1")
            assert bound_dataset is not None
            payload = load_dataset_keyword_table(bound_dataset, storage=storage, session=bound_session)
            assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
            assert transaction.is_active
            assert connection.in_transaction()
            assert connection.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Outer rename"
        finally:
            bound_session.close()
            transaction.rollback()


def test_load_dataset_keyword_table_preserves_commented_sql_writes(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Original", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    sqlite_session.execute(text("/* keyword read */ UPDATE datasets SET name = 'Keep me' WHERE id = 'dataset-1'"))
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)

    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    sqlite_session.commit()
    assert sqlite_session.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Keep me"


def test_load_dataset_keyword_table_preserves_connection_sql_writes(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Original", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    sqlite_session.connection().execute(
        text("/* keyword read */ UPDATE datasets SET name = 'Keep me' WHERE id = 'dataset-1'")
    )
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)

    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    sqlite_session.commit()
    assert sqlite_session.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Keep me"


def test_load_dataset_keyword_table_keeps_unrelated_loaded_records_readable(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    other_dataset = Dataset(id="dataset-2", tenant_id="tenant-1", name="Other", created_by="author")
    sqlite_session.add_all([dataset, other_dataset])
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    loaded_other = sqlite_session.get(Dataset, "dataset-2")
    assert loaded_other is not None
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    sqlite_session.close()
    assert loaded_other.name == "Other"


def test_load_dataset_keyword_table_ignores_pending_deleted_keyword_row(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="file",
        keyword_table="legacy-pointer",
    )
    sqlite_session.add_all([dataset, row])
    sqlite_session.commit()
    loaded_row = sqlite_session.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1"))
    assert loaded_row is not None
    loaded_row.keyword_table = "modified-pointer"
    sqlite_session.delete(loaded_row)
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})

    assert load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session) is None
    assert read_dataset_keyword_table_payload(dataset, storage=storage, session=sqlite_session) is None
    sqlite_session.rollback()
    assert (
        sqlite_session.scalar(
            select(DatasetKeywordTable.keyword_table).where(DatasetKeywordTable.dataset_id == "dataset-1")
        )
        == "legacy-pointer"
    )


@contextmanager
def _active_database_transactions() -> Generator[Callable[[], int]]:
    active_transactions: set[int] = set()

    def after_begin(_session: Session, transaction: object, _connection: object) -> None:
        active_transactions.add(id(transaction))

    def after_transaction_end(_session: Session, transaction: object) -> None:
        active_transactions.discard(id(transaction))

    event.listen(Session, "after_begin", after_begin)
    event.listen(Session, "after_transaction_end", after_transaction_end)
    try:
        yield lambda: len(active_transactions)
    finally:
        event.remove(Session, "after_begin", after_begin)
        event.remove(Session, "after_transaction_end", after_transaction_end)


def test_load_dataset_keyword_table_keeps_lazy_explicit_transaction_untouched(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    key = keyword_file_key("tenant-1", "dataset-1")

    with _active_database_transactions() as active_transactions:
        observed_active: list[int] = []

        class ObservingStorage(KeywordStorage):
            @override
            def load_once(self, key: str) -> bytes:
                observed_active.append(active_transactions())
                return super().load_once(key)

        storage = ObservingStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})
        with sqlite_session.begin():
            payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
            assert sqlite_session.in_transaction()
            assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    assert observed_active == [0]


def test_load_dataset_keyword_table_keeps_unflushed_pending_write_untouched(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Original", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.add(
        DatasetKeywordTable(dataset_id="dataset-1", data_source_type="file", keyword_table="legacy-pointer")
    )
    sqlite_session.commit()
    dataset.name = "Keep me"
    key = keyword_file_key("tenant-1", "dataset-1")

    with _active_database_transactions() as active_transactions:
        observed_active: list[int] = []

        class ObservingStorage(KeywordStorage):
            @override
            def load_once(self, key: str) -> bytes:
                observed_active.append(active_transactions())
                return super().load_once(key)

        storage = ObservingStorage({key: b'{"__data__":{"table":{"term":["node-1"]}}}'})
        payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)

    assert observed_active == [0]
    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}
    assert dataset in sqlite_session
    assert dataset.name == "Keep me"
    sqlite_session.commit()
    assert sqlite_session.scalar(select(Dataset.name).where(Dataset.id == "dataset-1")) == "Keep me"


def test_load_dataset_keyword_table_reads_pending_keyword_row_without_database_transaction(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    sqlite_session.add(dataset)
    sqlite_session.commit()
    pending_row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="file",
        keyword_table="pending-pointer",
    )
    sqlite_session.add(pending_row)
    key = keyword_file_key("tenant-1", "dataset-1")

    with _active_database_transactions() as active_transactions:
        observed_active: list[int] = []

        class ObservingStorage(KeywordStorage):
            @override
            def load_once(self, key: str) -> bytes:
                observed_active.append(active_transactions())
                return super().load_once(key)

        storage = ObservingStorage({key: b'{"__data__":{"table":{"pending":["node-1"]}}}'})
        with patch.object(sqlite_session, "commit") as commit, patch.object(sqlite_session, "rollback") as rollback:
            payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
            commit.assert_not_called()
            rollback.assert_not_called()

    assert observed_active == [0]
    assert payload == {"__data__": {"table": {"pending": ["node-1"]}}}
    assert pending_row in sqlite_session.new
    sqlite_session.rollback()
    assert sqlite_session.scalar(select(DatasetKeywordTable)) is None


def test_load_dataset_keyword_table_reads_pending_row_rename_immediately_and_rolls_back(
    sqlite_session: Session,
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="database",
        keyword_table='{"__data__":{"table":{"original":["node-1"]}}}',
    )
    sqlite_session.add_all([dataset, row])
    sqlite_session.commit()
    row.data_source_type = "file"
    key = keyword_file_key("tenant-1", "dataset-1")

    with _active_database_transactions() as active_transactions:
        observed_active: list[int] = []

        class ObservingStorage(KeywordStorage):
            @override
            def load_once(self, key: str) -> bytes:
                observed_active.append(active_transactions())
                return super().load_once(key)

        storage = ObservingStorage({key: b'{"__data__":{"table":{"renamed":["node-2"]}}}'})
        with patch.object(sqlite_session, "commit") as commit, patch.object(sqlite_session, "rollback") as rollback:
            payload = load_dataset_keyword_table(dataset, storage=storage, session=sqlite_session)
            commit.assert_not_called()
            rollback.assert_not_called()

    assert observed_active == [0]
    assert payload == {"__data__": {"table": {"renamed": ["node-2"]}}}
    assert row.data_source_type == "file"
    sqlite_session.rollback()
    assert row.data_source_type == "database"


def test_load_dataset_keyword_table_handles_expired_deleted_identity(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="database",
        keyword_table='{"__data__":{"table":{}}}',
    )
    sqlite_session.add_all([dataset, row])
    sqlite_session.commit()
    loaded_row = sqlite_session.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1"))
    assert loaded_row is not None
    sqlite_session.expire(loaded_row)
    with sqlite_session_factory() as writer:
        writer_row = writer.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1"))
        assert writer_row is not None
        writer.delete(writer_row)
        writer.commit()

    assert load_dataset_keyword_table(dataset, storage=KeywordStorage({}), session=sqlite_session) is None


def test_load_dataset_keyword_table_ignores_unrelated_expired_deleted_identity(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    other_dataset = Dataset(id="dataset-2", tenant_id="tenant-1", name="Other", created_by="author")
    row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="database",
        keyword_table='{"__data__":{"table":{"term":["node-1"]}}}',
    )
    other_row = DatasetKeywordTable(
        dataset_id="dataset-2",
        data_source_type="database",
        keyword_table='{"__data__":{"table":{}}}',
    )
    sqlite_session.add_all([dataset, other_dataset, row, other_row])
    sqlite_session.commit()
    unrelated_row = sqlite_session.scalar(
        select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-2")
    )
    assert unrelated_row is not None
    sqlite_session.expire(unrelated_row)
    with sqlite_session_factory() as writer:
        writer_row = writer.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-2"))
        assert writer_row is not None
        writer.delete(writer_row)
        writer.commit()

    payload = load_dataset_keyword_table(dataset, storage=KeywordStorage({}), session=sqlite_session)
    assert payload == {"__data__": {"table": {"term": ["node-1"]}}}


def test_current_keyword_read_refreshes_stale_dirty_identity(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset = Dataset(id="dataset-1", tenant_id="tenant-1", name="Test", created_by="author")
    row = DatasetKeywordTable(
        dataset_id="dataset-1",
        data_source_type="database",
        keyword_table='{"__data__":{"table":{"original":["node-1"]}}}',
    )
    sqlite_session.add_all([dataset, row])
    sqlite_session.commit()
    loaded = sqlite_session.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1"))
    assert loaded is not None
    sqlite_session.commit()

    with sqlite_session_factory() as writer:
        writer_row = writer.scalar(select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == "dataset-1"))
        assert writer_row is not None
        writer_row.keyword_table = '{"__data__":{"table":{"renamed":["node-2"]}}}'
        writer.commit()

    loaded.keyword_table = '{"__data__":{"table":{"original":["node-1"]}}}'
    payload = read_dataset_keyword_table_payload(
        dataset,
        storage=KeywordStorage({}),
        session=sqlite_session,
        current=True,
    )

    assert payload is not None
    assert payload.data.table == {"renamed": ["node-2"]}


def test_load_dataset_keyword_table_payload_rejects_missing_table() -> None:
    key = keyword_file_key("tenant-1", "dataset-1")
    storage = KeywordStorage({key: b'{"__data__":{"index_id":"dataset-1","summary":null}}'})
    location = DatasetKeywordTableLocation(tenant_id="tenant-1", dataset_id="dataset-1", storage_type="file", data=None)

    with pytest.raises(KeyError, match="table"):
        load_dataset_keyword_table_payload(storage=storage, location=location)
