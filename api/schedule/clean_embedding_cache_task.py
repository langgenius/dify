import datetime
import time

import click
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

import app
from configs import dify_config
from core.db.session_factory import session_factory
from extensions.celery_beat import CLEAN_EMBEDDING_CACHE_TASK
from models.dataset import Embedding

DELETE_BATCH_SIZE = 100


def _delete_next_batch(session_maker: sessionmaker[Session], *, cutoff: datetime.datetime, batch_size: int) -> int:
    """Delete up to ``batch_size`` embeddings created before ``cutoff`` in one short transaction.

    Pre: ``session_maker`` is bound to the database and ``batch_size`` is positive. Post: the selected
    rows are deleted and committed, and the session is closed, so no connection or transaction stays
    open between batches. Returns the number of rows deleted; 0 means no row matched and nothing was
    written. On a database error the transaction rolls back and the error propagates.
    """
    with session_maker.begin() as session:
        embedding_ids = session.scalars(
            select(Embedding.id)
            .where(Embedding.created_at < cutoff)
            .order_by(Embedding.created_at.desc())
            .limit(batch_size)
        ).all()
        for embedding_id in embedding_ids:
            session.execute(text("DELETE FROM embeddings WHERE id = :embedding_id"), {"embedding_id": embedding_id})
        return len(embedding_ids)


def clean_embedding_cache(
    session_maker: sessionmaker[Session], *, cutoff: datetime.datetime, batch_size: int = DELETE_BATCH_SIZE
) -> int:
    """Delete every embedding created before ``cutoff``, ``batch_size`` rows per transaction.

    Pre: ``session_maker`` is bound to the database and ``batch_size`` is positive. Post: no embedding
    created before ``cutoff`` is left; newer embeddings are kept. Each batch commits on its own, so a
    failure keeps the batches already deleted and a rerun resumes the cleanup. Returns the total
    number of rows deleted.
    """
    total = 0
    deleted = _delete_next_batch(session_maker, cutoff=cutoff, batch_size=batch_size)
    while deleted:
        total += deleted
        deleted = _delete_next_batch(session_maker, cutoff=cutoff, batch_size=batch_size)
    return total


@app.celery.task(name=CLEAN_EMBEDDING_CACHE_TASK.name, queue=CLEAN_EMBEDDING_CACHE_TASK.queue)
def clean_embedding_cache_task():
    """Delete cached embeddings older than ``PLAN_SANDBOX_CLEAN_DAY_SETTING`` days, batch by batch.

    Post: no embedding created before the cutoff is left; newer embeddings are kept. See
    ``clean_embedding_cache`` for the batching and failure behavior.
    """
    click.echo(click.style("Start clean embedding cache.", fg="green"))
    clean_days = int(dify_config.PLAN_SANDBOX_CLEAN_DAY_SETTING)
    start_at = time.perf_counter()
    thirty_days_ago = datetime.datetime.now() - datetime.timedelta(days=clean_days)
    clean_embedding_cache(session_factory.get_session_maker(), cutoff=thirty_days_ago)
    end_at = time.perf_counter()
    click.echo(click.style(f"Cleaned embedding cache from db success latency: {end_at - start_at}", fg="green"))
