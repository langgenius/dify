"""Batched embedding cache access. No session spans an embedding provider call."""

import pickle
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.dataset import Embedding


class SQLAlchemyEmbeddingCache:
    def __init__(self, new_session: Callable[[], Session]) -> None:
        self._new_session = new_session

    def load(self, provider: str, model: str, keys: Sequence[str]) -> dict[str, list[float]]:
        if not keys:
            return {}
        with self._new_session() as session:
            rows = session.scalars(
                select(Embedding).where(
                    Embedding.provider_name == provider, Embedding.model_name == model, Embedding.hash.in_(set(keys))
                )
            )
            return {row.hash: row.get_embedding() for row in rows}

    def store(self, provider: str, model: str, vectors: Mapping[str, list[float]]) -> None:
        if not vectors:
            return
        # A competing cache fill may win the unique key after our read.
        # The generated vectors remain usable even if the cache transaction rolls back.
        with suppress(IntegrityError), self._new_session() as session, session.begin():
            session.add_all(
                Embedding(
                    provider_name=provider,
                    model_name=model,
                    hash=key,
                    embedding=pickle.dumps(vector, protocol=pickle.HIGHEST_PROTOCOL),
                )
                for key, vector in vectors.items()
            )
