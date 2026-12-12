import datetime
import time

import click
from sqlalchemy import select, text

import app
from configs import dify_config
from core.db.session_factory import session_factory
from models.dataset import Embedding

DELETE_BATCH_SIZE = 100


def _delete_next_batch(cutoff: datetime.datetime) -> int:
    """Delete up to ``DELETE_BATCH_SIZE`` embeddings created before ``cutoff`` in one short-lived session.

    Pre: the global session factory is configured. Post: the selected rows are deleted and committed,
    and the session is closed, so no connection or transaction stays open between batches. Returns the
    number of rows deleted; 0 means no row matched and nothing was written. On a database error the
    session rolls back on close and the error propagates.
    """
    with session_factory.create_session() as session:
        embedding_ids = session.scalars(
            select(Embedding.id)
            .where(Embedding.created_at < cutoff)
            .order_by(Embedding.created_at.desc())
            .limit(DELETE_BATCH_SIZE)
        ).all()
        if embedding_ids:
            for embedding_id in embedding_ids:
                session.execute(text("DELETE FROM embeddings WHERE id = :embedding_id"), {"embedding_id": embedding_id})
            session.commit()
        return len(embedding_ids)


@app.celery.task(queue="dataset")
def clean_embedding_cache_task():
    """Delete cached embeddings older than ``PLAN_SANDBOX_CLEAN_DAY_SETTING`` days, batch by batch.

    Post: no embedding created before the cutoff is left; newer embeddings are kept. Each batch commits
    on its own, so a failure keeps the batches already deleted and a rerun resumes the cleanup.
    """
    click.echo(click.style("Start clean embedding cache.", fg="green"))
    clean_days = int(dify_config.PLAN_SANDBOX_CLEAN_DAY_SETTING)
    start_at = time.perf_counter()
    thirty_days_ago = datetime.datetime.now() - datetime.timedelta(days=clean_days)
    deleted = _delete_next_batch(thirty_days_ago)
    while deleted:
        deleted = _delete_next_batch(thirty_days_ago)
    end_at = time.perf_counter()
    click.echo(click.style(f"Cleaned embedding cache from db success latency: {end_at - start_at}", fg="green"))
