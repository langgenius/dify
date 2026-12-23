"""DELETE oauth_access_tokens past retention. Revocation is UPDATE
(token_id stays for audits) so rows accumulate across re-logins, and
expired-but-never-presented rows have no hard-expire trigger — both get
pruned here. Spec: docs/specs/v1.0/server/tokens.md §Hard-expire.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import click
from sqlalchemy import ColumnElement, delete, or_, select
from sqlalchemy.orm import Session, sessionmaker

import app
from configs import dify_config
from core.db.session_factory import session_factory
from extensions.celery_beat import CLEAN_OAUTH_ACCESS_TOKENS_TASK
from models.oauth import OAuthAccessToken

logger = logging.getLogger(__name__)

DELETE_BATCH_SIZE = 500


def _delete_next_batch(session_maker: sessionmaker[Session], candidates: ColumnElement[bool], batch_size: int) -> int:
    """Delete up to ``batch_size`` rows that match ``candidates`` in one short transaction.

    Pre: ``batch_size`` is positive and ``session_maker`` is bound to the database holding the tokens.
    Post: the selected rows are deleted and committed, and the session is closed, so no connection or
    transaction stays open between batches. Returns the number of rows deleted; 0 means no row matched
    and nothing was written. On a database error the transaction rolls back and the error propagates.
    """
    with session_maker.begin() as session:
        ids = session.scalars(select(OAuthAccessToken.id).where(candidates).limit(batch_size)).all()
        if ids:
            session.execute(delete(OAuthAccessToken).where(OAuthAccessToken.id.in_(ids)))
        return len(ids)


def clean_oauth_access_tokens(
    session_maker: sessionmaker[Session], *, cutoff: datetime, batch_size: int = DELETE_BATCH_SIZE
) -> int:
    """Delete revoked and expired-but-never-revoked tokens older than ``cutoff``, batch by batch.

    Pre: ``cutoff`` is timezone-aware and ``batch_size`` is positive. Post: no row revoked before
    ``cutoff``, and no unrevoked row that expired before it, is left; recent and still-valid rows are
    kept. Each batch commits on its own, so a failure keeps the batches already deleted and a rerun
    resumes the cleanup. Returns the total number of rows deleted.
    """
    candidates = or_(
        OAuthAccessToken.revoked_at < cutoff,
        # Zombies: expired but never re-presented, so middleware never flipped them.
        (OAuthAccessToken.revoked_at.is_(None)) & (OAuthAccessToken.expires_at < cutoff),
    )

    total = 0
    deleted = _delete_next_batch(session_maker, candidates, batch_size)
    while deleted:
        total += deleted
        deleted = _delete_next_batch(session_maker, candidates, batch_size)
    return total


@app.celery.task(name=CLEAN_OAUTH_ACCESS_TOKENS_TASK.name, queue=CLEAN_OAUTH_ACCESS_TOKENS_TASK.queue)
def clean_oauth_access_tokens_task():
    """Delete revoked and expired-but-never-revoked tokens older than the retention window.

    Thin Celery wrapper: reads the retention window from config, runs ``clean_oauth_access_tokens`` on
    the global session factory and reports the result.
    """
    click.echo(click.style("Start clean oauth_access_tokens.", fg="green"))
    retention_days = int(dify_config.OAUTH_ACCESS_TOKEN_RETENTION_DAYS)
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    start_at = time.perf_counter()

    total = clean_oauth_access_tokens(session_factory.get_session_maker(), cutoff=cutoff)

    end_at = time.perf_counter()
    click.echo(
        click.style(
            f"Cleaned {total} oauth_access_tokens rows older than {retention_days}d in {end_at - start_at:.2f}s",
            fg="green",
        )
    )
