import pytest
from sqlalchemy import event, select
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from models.dataset import Embedding
from repositories.knowledge import embedding_cache_repository


@pytest.mark.parametrize(
    ("dialect", "conflict_clause"),
    [
        (postgresql.dialect(), "ON CONFLICT (model_name, hash, provider_name) DO NOTHING"),
        (mysql.dialect(), "ON DUPLICATE KEY UPDATE id = embeddings.id"),
    ],
)
def test_cache_insert_keeps_the_existing_vector(dialect: Dialect, conflict_clause: str) -> None:
    statement = embedding_cache_repository._cache_insert(dialect.name)
    assert str(statement.compile(dialect=dialect)).endswith(conflict_clause)


def test_cache_batches_distinct_keys_and_keeps_the_first_usable_vector(
    sqlite_session_factory: sessionmaker[Session], sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(embedding_cache_repository, "_INSERT_BATCH_SIZE", 2)
    inserts: list[bool] = []

    def record_insert(state: ORMExecuteState) -> None:
        if state.is_insert:
            inserts.append(state.is_executemany)

    event.listen(sqlite_session_factory, "do_orm_execute", record_insert)
    try:
        embedding_cache_repository.cache_document_embeddings(
            session_factory=sqlite_session_factory,
            provider_name="openai",
            model_name="text-embedding-ada-002",
            entries=[
                ("file-2", None),
                ("file-1", [1.0, 0.0]),
                ("file-2", [0.0, 1.0]),
                ("file-3", [0.6, 0.8]),
                ("file-1", [0.8, 0.6]),
                ("file-4", None),
            ],
        )
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", record_insert)

    # An executemany upsert can send one INSERT per row even when the ORM reports one call.
    assert inserts == [False, False]
    rows = sqlite_session.scalars(select(Embedding))
    assert {row.hash: row.get_embedding() for row in rows} == {
        "file-1": [1.0, 0.0],
        "file-2": [0.0, 1.0],
        "file-3": [0.6, 0.8],
    }
