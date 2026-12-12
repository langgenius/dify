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

import app
from configs import dify_config
from core.db.session_factory import session_factory
from models.oauth import OAuthAccessToken

logger = logging.getLogger(__name__)

DELETE_BATCH_SIZE = 500


def _delete_next_batch(candidates: ColumnElement[bool]) -> int:
    """Delete up to ``DELETE_BATCH_SIZE`` rows that match ``candidates`` in one short-lived session.

    Pre: the global session factory is configured. Post: the selected rows are deleted and committed,
    and the session is closed, so no connection or transaction stays open between batches. Returns the
    number of rows deleted; 0 means no row matched and nothing was written. On a database error the
    session rolls back on close and the error propagates.
    """
    with session_factory.create_session() as session:
        ids = session.scalars(select(OAuthAccessToken.id).where(candidates).limit(DELETE_BATCH_SIZE)).all()
        if ids:
            session.execute(delete(OAuthAccessToken).where(OAuthAccessToken.id.in_(ids)))
            session.commit()
        return len(ids)


@app.celery.task(queue="retention")
def clean_oauth_access_tokens_task():
    """Delete revoked and expired-but-never-revoked tokens older than the retention window, batch by batch.

    Post: no row revoked before the cutoff, and no unrevoked row that expired before it, is left. Each
    batch commits on its own, so a failure keeps the batches already deleted and a rerun resumes the
    cleanup. Recent and still-valid rows are kept.
    """
    click.echo(click.style("Start clean oauth_access_tokens.", fg="green"))
    retention_days = int(dify_config.OAUTH_ACCESS_TOKEN_RETENTION_DAYS)
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    start_at = time.perf_counter()

    candidates = or_(
        OAuthAccessToken.revoked_at < cutoff,
        # Zombies: expired but never re-presented, so middleware never flipped them.
        (OAuthAccessToken.revoked_at.is_(None)) & (OAuthAccessToken.expires_at < cutoff),
    )

    total = 0
    deleted = _delete_next_batch(candidates)
    while deleted:
        total += deleted
        deleted = _delete_next_batch(candidates)

    end_at = time.perf_counter()
    click.echo(
        click.style(
            f"Cleaned {total} oauth_access_tokens rows older than {retention_days}d in {end_at - start_at:.2f}s",
            fg="green",
        )
    )
