"""Write document embeddings without replacing a concurrent writer's cached vectors."""

import pickle
from collections.abc import Iterable
from itertools import batched

from sqlalchemy import insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.dml import Insert

from models.dataset import Embedding

# Five parameters per row, including the generated ID. Bound the statement independently of the provider batch.
_INSERT_BATCH_SIZE = 128


def _cache_insert(dialect_name: str) -> Insert:
    """Build a first-writer-wins insert for the cache key, keeping plain inserts on other dialects."""
    cache_key = [Embedding.model_name, Embedding.hash, Embedding.provider_name]
    if dialect_name == "postgresql":
        return postgresql_insert(Embedding).on_conflict_do_nothing(index_elements=cache_key)
    if dialect_name == "sqlite":
        return sqlite_insert(Embedding).on_conflict_do_nothing(index_elements=cache_key)
    if dialect_name == "mysql":
        # MySQL requires an assignment on duplicate keys. Keep the existing row, including its vector.
        return mysql_insert(Embedding).on_duplicate_key_update(id=Embedding.id)
    return insert(Embedding)


def cache_document_embeddings(
    *,
    session_factory: sessionmaker[Session],
    provider_name: str,
    model_name: str,
    entries: Iterable[tuple[str, list[float] | None]],
) -> None:
    """Store the first usable vector for each missed text hash or file ID after inference.

    Entries belong to one provider and model. None denotes a dropped vector. A concurrent
    insert keeps its row without discarding other keys. Any remaining integrity error
    rolls back only this cache write, leaving the caller's vectors usable. Other errors propagate.
    """
    pending: dict[str, list[float]] = {}
    for key, vector in entries:
        if vector is not None:
            pending.setdefault(key, vector)
    if not pending:
        return

    # Acquire overlapping keys in a consistent order without reordering the caller's vectors.
    rows = [
        {
            "model_name": model_name,
            "provider_name": provider_name,
            "hash": key,
            "embedding": pickle.dumps(pending[key], protocol=pickle.HIGHEST_PROTOCOL),
        }
        for key in sorted(pending)
    ]
    try:
        with session_factory.begin() as session:
            statement = _cache_insert(session.get_bind().dialect.name)
            for batch in batched(rows, _INSERT_BATCH_SIZE, strict=False):
                # Passing parameters separately can make drivers execute an upsert per row.
                session.execute(statement.values(batch))
    except IntegrityError:
        return
